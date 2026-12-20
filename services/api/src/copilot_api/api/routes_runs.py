from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from ..agents.runner import RunnerError
from ..approvals.service import ApprovalError, approval_view, decide, expire_due
from ..auth.principal import Principal
from ..db.models import Approval, LlmCall, ToolExecution, WorkflowRun
from ..deps import AppDeps
from ..guardrails.limits import BudgetExceeded, check_budget
from ..schemas.api import RunOut
from ..schemas.creative import ApprovalDecision, ClarificationAnswer
from ..services.audit import audit
from .deps import as_uuid, get_deps, get_principal, require_web

router = APIRouter(prefix="/api/v1", tags=["workflows"])


async def ensure_budget(deps: AppDeps, p: Principal) -> None:
    """Every step that runs the model again (clarification answers, retries, requested changes) is held to the same
    daily token and cost budget as a new message."""
    st = deps.settings
    async with deps.db.session() as s:
        try:
            await check_budget(s, p.user_id, st.daily_token_budget_per_user, st.daily_cost_budget_usd_per_user)
        except BudgetExceeded as e:
            raise HTTPException(429, {"code": "budget_exceeded", "message": str(e)}) from e


async def owned_run(deps: AppDeps, p: Principal, run_id: str) -> WorkflowRun:
    async with deps.db.session() as s:
        r = (await s.execute(select(WorkflowRun).where(WorkflowRun.id == as_uuid(run_id),
                                                       WorkflowRun.user_id == p.user_id))).scalar_one_or_none()
    if r is None:
        raise HTTPException(404, {"code": "not_found", "message": "Workflow not found."})
    return r


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(run_id: str, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    return await owned_run(deps, p, run_id)


@router.get("/runs/{run_id}/events")
async def stream_events(run_id: str, request: Request, after: int | None = None,
                        p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    """Server-Sent Events. Reconnect with the Last-Event-ID header (or ?after=<seq>) to resume without gaps."""
    run = await owned_run(deps, p, run_id)
    last = request.headers.get("last-event-id")
    after_seq = after if after is not None else 0
    if last and ":" in last:
        try:
            after_seq = int(last.rsplit(":", 1)[1])
        except ValueError:
            pass

    async def gen():
        yield "retry: 2000\n\n"
        async for ev in deps.bus.stream(run.id, after_seq):
            if await request.is_disconnected():
                return
            if ev is None:
                yield ": keepalive\n\n"
                continue
            yield f"id: {ev.id}\nevent: {ev.type}\ndata: {json.dumps(ev.model_dump(), default=str)}\n\n"
        yield "event: end\ndata: {}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no",
                                      "Connection": "keep-alive"})


@router.get("/runs/{run_id}/events/history")
async def event_history(run_id: str, after: int = 0, p: Principal = Depends(require_web),
                        deps: AppDeps = Depends(get_deps)):
    run = await owned_run(deps, p, run_id)
    return [e.model_dump() for e in await deps.bus.history(run.id, after)]


@router.post("/runs/{run_id}/input", response_model=RunOut)
async def answer_clarification(run_id: str, body: ClarificationAnswer, p: Principal = Depends(require_web),
                               deps: AppDeps = Depends(get_deps)):
    run = await owned_run(deps, p, run_id)
    if run.status != "awaiting_input":
        raise HTTPException(409, {"code": "not_awaiting_input", "message": "This workflow is not waiting for input."})
    await ensure_budget(deps, p)
    await deps.add_message(run.conversation_id, p.user_id, "user", "; ".join(body.answers.values())[:2000], run.id)
    await deps.runner.resume(run.id, body.answers)
    return await owned_run(deps, p, run_id)


@router.post("/runs/{run_id}/retry", response_model=RunOut)
async def retry_run(run_id: str, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    run = await owned_run(deps, p, run_id)
    await ensure_budget(deps, p)
    try:
        await deps.runner.retry(run.id)
    except RunnerError as e:
        raise HTTPException(e.status, {"code": e.code, "message": str(e)}) from e
    return await owned_run(deps, p, run_id)


@router.get("/runs/{run_id}/trace")
async def run_trace(run_id: str, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    """In-app trace: events, LLM calls and tool executions of one run (all user-scoped, redacted)."""
    run = await owned_run(deps, p, run_id)
    async with deps.db.session() as s:
        llm = (await s.execute(select(LlmCall).where(LlmCall.run_id == run.id).order_by(LlmCall.id))).scalars().all()
        tools = (await s.execute(select(ToolExecution).where(ToolExecution.run_id == run.id)
                                 .order_by(ToolExecution.created_at))).scalars().all()
    events = await deps.bus.history(run.id)
    return {
        "run": {"id": str(run.id), "conversation_id": str(run.conversation_id), "status": run.status,
                "model": run.model, "prompt_versions": run.prompt_versions, "input_tokens": run.input_tokens,
                "output_tokens": run.output_tokens, "cost_usd": float(run.cost_usd), "retry_count": run.retry_count,
                "first_event_ms": run.first_event_ms, "created_at": run.created_at.isoformat(),
                "completed_at": run.completed_at.isoformat() if run.completed_at else None},
        "llm_calls": [{"node": c.node, "task": c.task, "model": c.model, "prompt_version": c.prompt_version,
                       "input_tokens": c.input_tokens, "output_tokens": c.output_tokens, "cost_usd": float(c.cost_usd),
                       "latency_ms": c.latency_ms, "attempts": c.attempts, "status": c.status,
                       "at": c.created_at.isoformat()} for c in llm],
        "tool_executions": [{"id": str(t.id), "tool": t.tool_name, "caller": t.caller, "status": t.status,
                             "attempts": t.attempts, "latency_ms": t.latency_ms, "error": t.error,
                             "arguments": t.arguments, "at": t.created_at.isoformat()} for t in tools],
        "events": [e.model_dump() for e in events]}


# ------------------------------------------------------------------ approvals
@router.get("/approvals")
async def list_approvals(status: str | None = None, p: Principal = Depends(require_web),
                         deps: AppDeps = Depends(get_deps)):
    async with deps.db.transaction() as s:
        await expire_due(s)
    async with deps.db.session() as s:
        q = select(Approval).where(Approval.user_id == p.user_id).order_by(Approval.created_at.desc()).limit(100)
        if status:
            q = q.where(Approval.status == status)
        return [approval_view(a) for a in (await s.execute(q)).scalars()]


@router.get("/approvals/{approval_id}")
async def get_approval(approval_id: str, p: Principal = Depends(get_principal), deps: AppDeps = Depends(get_deps)):
    async with deps.db.transaction() as s:
        await expire_due(s)
    async with deps.db.session() as s:
        a = (await s.execute(select(Approval).where(Approval.id == as_uuid(approval_id),
                                                    Approval.user_id == p.user_id))).scalar_one_or_none()
    if a is None:
        raise HTTPException(404, {"code": "not_found", "message": "Approval not found."})
    return approval_view(a)


@router.post("/approvals/{approval_id}/decision")
async def decide_approval(approval_id: str, body: ApprovalDecision, p: Principal = Depends(require_web),
                          deps: AppDeps = Depends(get_deps)):
    """The only way to approve: an authenticated user action, bound to user, action and proposal version."""
    async with deps.db.session() as s:
        a0 = (await s.execute(select(Approval).where(Approval.id == as_uuid(approval_id),
                                                     Approval.user_id == p.user_id))).scalar_one_or_none()
    if a0 is None:
        raise HTTPException(404, {"code": "not_found", "message": "Approval not found."})
    if a0.run_id in deps.runner.tasks:
        raise HTTPException(409, {"code": "busy", "message": "The workflow is still running."})
    if body.decision == "request_changes":
        # A template switch may only pick one of the templates this proposal recommended: any other id would build
        # the draft from a template that retrieval never checked against the brief (format, page count).
        offered = {r.get("template_id") for r in (a0.proposal.get("recommendations") or {}).get("recommendations", [])}
        if body.selected_template_id is not None and body.selected_template_id not in offered:
            raise HTTPException(422, {"code": "template_not_offered",
                                      "message": "Choose one of the templates recommended for this proposal."})
        await ensure_budget(deps, p)
    try:
        async with deps.db.transaction() as s:
            a = await decide(s, approval_id=a0.id, user_id=p.user_id, decision=body.decision,
                             proposal_version=body.proposal_version, note=body.note)
            await audit(s, user_id=p.user_id, action=f"approval.{body.decision}", outcome="success",
                        target_type="approval", target_id=str(a.id), details={"version": a.proposal_version})
            view = approval_view(a)
            run = await s.get(WorkflowRun, a.run_id)
    except ApprovalError as e:
        async with deps.db.transaction() as s:
            await audit(s, user_id=p.user_id, action=f"approval.{body.decision}", outcome="denied",
                        target_type="approval", target_id=approval_id, details={"code": e.code})
        raise HTTPException(e.status, {"code": e.code, "message": str(e)}) from e
    if run.intent == "mcp_proposal":
        async with deps.db.transaction() as s:
            r = await s.get(WorkflowRun, run.id)
            r.status = "completed" if body.decision == "approve" else "rejected"
        return view
    await deps.runner.resume(a.run_id, {"decision": body.decision, "approval_id": str(a.id),
                                        "selected_template_id": body.selected_template_id})
    return view


@router.post("/approvals/{approval_id}/reissue")
async def reissue(approval_id: str, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    """An expired approval cannot be approved; this asks the workflow for a fresh proposal version."""
    async with deps.db.transaction() as s:
        await expire_due(s)
    async with deps.db.session() as s:
        a = (await s.execute(select(Approval).where(Approval.id == as_uuid(approval_id),
                                                    Approval.user_id == p.user_id))).scalar_one_or_none()
    if a is None:
        raise HTTPException(404, {"code": "not_found", "message": "Approval not found."})
    if a.status != "expired":
        raise HTTPException(409, {"code": "not_expired", "message": "Only expired approvals can be re-issued."})
    run = await owned_run(deps, p, str(a.run_id))
    if run.status != "awaiting_approval" or run.intent == "mcp_proposal":
        raise HTTPException(409, {"code": "not_resumable", "message": "This workflow cannot be re-issued."})
    await deps.runner.resume(a.run_id, {"decision": "reissue", "approval_id": str(a.id)})
    return {"status": "reissuing", "run_id": str(a.run_id)}
