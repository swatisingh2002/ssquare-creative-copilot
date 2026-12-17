"""Runs, pauses, resumes and retries workflows; persists status and streams events."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any
from uuid import UUID

from langgraph.types import Command
from sqlalchemy import func, select, update

from ..db.base import utcnow
from ..db.models import Conversation, Message, WorkflowEvent, WorkflowRun
from ..llm.base import CallContext, StructuredOutputError
from ..schemas.creative import ConversationSummary
from ..services.memory import preferences_for_prompt
from .graph import build_graph

log = logging.getLogger(__name__)
SNAPSHOT_KEYS = ("intent", "brief", "recommendations", "selected_template_id", "design", "content", "quality",
                 "proposal_version", "approval_id", "result", "answer", "outcome", "tool_calls", "media",
                 "guidelines", "revision")
MAX_RETRIES = 3
SUMMARY_EVERY = 12


class RunnerError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code, self.status = code, status


def _user_safe_error(e: BaseException) -> str:
    if isinstance(e, TimeoutError):
        return "A step took too long and was stopped. You can retry."
    if isinstance(e, StructuredOutputError):
        return f"The {e.task.replace('_', ' ')} step returned invalid output {e.attempts} times. You can retry."
    if isinstance(e, PermissionError):
        return "A permission check failed, so nothing was changed."
    if isinstance(e, RuntimeError):
        return str(e)[:300]
    return "Something went wrong in the workflow. You can retry."


class WorkflowRunner:
    def __init__(self, deps, checkpointer) -> None:
        self.checkpointer = checkpointer
        self.deps = deps
        self.graph = build_graph(checkpointer)
        self.tasks: dict[UUID, asyncio.Task] = {}

    def _config(self, run_id: UUID) -> dict[str, Any]:
        return {"configurable": {"thread_id": str(run_id), "deps": self.deps}, "recursion_limit": 60}

    async def _initial_state(self, run: WorkflowRun, text: str) -> dict[str, Any]:
        async with self.deps.db.session() as s:
            personalization, prefs = await preferences_for_prompt(s, run.user_id)
            conv = await s.get(Conversation, run.conversation_id)
            hist = (await s.execute(select(Message).where(Message.conversation_id == run.conversation_id)
                                    .order_by(Message.created_at.desc()).limit(10))).scalars().all()
            prev = (await s.execute(select(WorkflowRun.state_snapshot).where(
                WorkflowRun.conversation_id == run.conversation_id, WorkflowRun.id != run.id,
                WorkflowRun.status == "completed").order_by(WorkflowRun.created_at.desc()).limit(5))).scalars().all()
        previous_brief = next((p.get("brief") for p in prev if p.get("brief")), None)
        return {"run_id": str(run.id), "user_id": str(run.user_id), "conversation_id": str(run.conversation_id),
                "message": text, "history": [{"role": m.role, "content": m.content[:500]} for m in reversed(hist)],
                "conversation_summary": conv.summary, "preferences": prefs, "personalization": personalization,
                "previous_brief": previous_brief, "has_pending_proposal": previous_brief is not None,
                "clarifications": {}, "clarification_rounds": 0, "revision": 0, "proposal_version": 0}

    def _spawn(self, run_id: UUID, coro) -> None:
        task = asyncio.create_task(coro, name=f"workflow-{run_id}")
        self.tasks[run_id] = task
        task.add_done_callback(lambda _t: self.tasks.pop(run_id, None))

    async def start(self, run: WorkflowRun, text: str) -> None:
        state = await self._initial_state(run, text)
        self._spawn(run.id, self._drive(run.id, state, "workflow_started"))

    async def resume(self, run_id: UUID, value: dict[str, Any]) -> None:
        if run_id in self.tasks:
            raise RunnerError("busy", "The workflow is still running.")
        self._spawn(run_id, self._drive(run_id, Command(resume=value), "workflow_resumed"))

    async def retry(self, run_id: UUID) -> None:
        async with self.deps.db.transaction() as s:
            run = await s.get(WorkflowRun, run_id)
            if run.status != "failed":
                raise RunnerError("not_failed", "Only failed workflows can be retried.")
            if run.retry_count >= MAX_RETRIES:
                raise RunnerError("retry_limit", f"This workflow was already retried {MAX_RETRIES} times.")
            run.retry_count += 1
            run.status = "queued"
        if run_id in self.tasks:
            raise RunnerError("busy", "The workflow is still running.")
        # None resumes from the last checkpoint: completed nodes are not re-run.
        self._spawn(run_id, self._drive(run_id, None, "workflow_resumed", retry=True))

    async def wait(self, run_id: UUID, timeout: float = 60) -> None:
        t = self.tasks.get(run_id)
        if t:
            await asyncio.wait_for(asyncio.shield(t), timeout)

    async def _set(self, run_id: UUID, **values: Any) -> None:
        async with self.deps.db.transaction() as s:
            await s.execute(update(WorkflowRun).where(WorkflowRun.id == run_id).values(**values))

    async def _drive(self, run_id: UUID, inp: Any, start_event: str, retry: bool = False) -> None:
        bus, cfg = self.deps.bus, self._config(run_id)
        t0 = time.perf_counter()
        await self._set(run_id, status="running", started_at=func.coalesce(WorkflowRun.started_at, utcnow()))
        await bus.emit(run_id, start_event, {"retry": retry} if start_event == "workflow_resumed" else {})
        try:
            await asyncio.wait_for(self.graph.ainvoke(inp, cfg), timeout=self.deps.settings.workflow_timeout_s)
            snap = await self.graph.aget_state(cfg)
            values = snap.values
            safe = {k: values.get(k) for k in SNAPSHOT_KEYS if k in values}
            interrupts = [i for t in snap.tasks for i in t.interrupts]
            if interrupts:
                payload = interrupts[0].value
                status = "awaiting_approval" if payload["type"] == "approval" else "awaiting_input"
                safe["pending"] = payload
                await self._set(run_id, status=status, state_snapshot=safe, current_node=None)
                if payload["type"] == "clarification":
                    text = " ".join(q["question"] for q in payload["questions"])
                    await self.deps.add_message(UUID(values["conversation_id"]), UUID(values["user_id"]), "assistant",
                                                text, run_id, {"kind": "clarification", "questions": payload["questions"]})
                await bus.emit(run_id, "workflow_paused", {"reason": payload["type"], **{
                    k: v for k, v in payload.items() if k != "type"}})
            else:
                outcome = values.get("outcome", "completed")
                status = "rejected" if outcome == "rejected" else "completed"
                await self._set(run_id, status=status, state_snapshot=safe, result=values.get("result"),
                                completed_at=utcnow(), current_node=None, error=None)
                await bus.emit(run_id, "workflow_completed", {"outcome": outcome, "answer": values.get("answer"),
                                                              "result": values.get("result")})
                await self._maybe_summarise(UUID(values["conversation_id"]), UUID(values["user_id"]))
        except Exception as e:  # noqa: BLE001  any failure becomes a persisted, user-safe failure
            log.exception("workflow failed", extra={"run_id": str(run_id)})
            msg = _user_safe_error(e)
            async with self.deps.db.session() as s:
                run = await s.get(WorkflowRun, run_id)
                retries = run.retry_count
            await self._set(run_id, status="failed", error=msg, current_node=None)
            await bus.emit(run_id, "workflow_failed", {"error": msg, "retryable": retries < MAX_RETRIES,
                                                       "error_type": type(e).__name__})
        finally:
            await self._record_first_event(run_id)
            log.info("workflow step finished", extra={"run_id": str(run_id), "ms": int((time.perf_counter() - t0) * 1000)})

    async def _record_first_event(self, run_id: UUID) -> None:
        async with self.deps.db.transaction() as s:
            run = await s.get(WorkflowRun, run_id)
            if run.first_event_ms is None:
                first = (await s.execute(select(func.min(WorkflowEvent.created_at)).where(
                    WorkflowEvent.run_id == run_id, WorkflowEvent.event_type == "agent_started"))).scalar_one()
                if first:
                    run.first_event_ms = int((first - run.created_at).total_seconds() * 1000)

    async def _maybe_summarise(self, conversation_id: UUID, user_id: UUID) -> None:
        async with self.deps.db.session() as s:
            conv = await s.get(Conversation, conversation_id)
            count = (await s.execute(select(func.count()).select_from(Message).where(
                Message.conversation_id == conversation_id))).scalar_one()
            if count - conv.summary_message_count < SUMMARY_EVERY:
                return
            msgs = (await s.execute(select(Message).where(Message.conversation_id == conversation_id)
                                    .order_by(Message.created_at))).scalars().all()
        out = await self.deps.llm.structured("summarise_conversation", ConversationSummary, {"messages": [
            {"role": m.role, "content": m.content, "meta": {"kind": m.meta.get("kind")}} for m in msgs]},
            CallContext(node="summarise"))
        async with self.deps.db.transaction() as s:
            conv = await s.get(Conversation, conversation_id)
            conv.summary, conv.summary_message_count = out.summary, count

    async def recover_after_restart(self) -> int:
        """Runs that were mid-flight when the process stopped are marked failed; the user can retry them
        from their last checkpoint. Paused runs need nothing: their checkpoint is already durable."""
        async with self.deps.db.transaction() as s:
            rows = (await s.execute(select(WorkflowRun.id).where(WorkflowRun.status.in_(("running", "queued"))))
                    ).scalars().all()
            await s.execute(update(WorkflowRun).where(WorkflowRun.id.in_(rows)).values(
                status="failed", error="The server restarted during this step. You can retry."))
        for rid in rows:
            await self.deps.bus.emit(rid, "workflow_failed", {"error": "The server restarted during this step.",
                                                              "retryable": True, "error_type": "Restart"})
        return len(rows)
