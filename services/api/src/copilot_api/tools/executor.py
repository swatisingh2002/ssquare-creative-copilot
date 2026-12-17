"""Executes registered tools with validation, authorisation, approval checks, timeouts, retries,
idempotency, structured results and audit records."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select

from ssquare_adapter import AdapterError

from ..auth.principal import Principal
from ..db.base import utcnow
from ..db.models import Approval, ToolExecution
from ..guardrails.redaction import redact
from ..observability.tracing import span
from ..services.audit import audit
from .registry import REGISTRY


@dataclass
class ToolResult:
    ok: bool
    tool: str
    data: dict[str, Any] | None = None
    error_code: str | None = None
    error: str | None = None
    attempts: int = 0
    replayed: bool = False
    execution_id: str | None = None
    # Tool output is untrusted: it is shown and stored as data and never used as instructions.
    untrusted: bool = True
    meta: dict[str, Any] = field(default_factory=dict)


class ToolDenied(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class ToolExecutor:
    def __init__(self, deps) -> None:
        self.deps = deps  # AppDeps: db, adapter, settings

    async def _check_approval(self, principal: Principal, tool: str, approval_id: str) -> Approval:
        async with self.deps.db.session() as s:
            a = (await s.execute(select(Approval).where(Approval.id == UUID(approval_id)))).scalar_one_or_none()
        if a is None or a.user_id != principal.user_id:
            raise ToolDenied("approval_not_found", "No such approval for this user.")
        if a.action_name != tool:
            raise ToolDenied("approval_action_mismatch", "The approval is for a different action.")
        if a.status == "executed":
            return a  # idempotent replay handled by the caller
        if a.status != "approved":
            raise ToolDenied("approval_not_granted", f"The approval is {a.status}, not approved.")
        if a.expires_at <= datetime.now(UTC):
            raise ToolDenied("approval_expired", "The approval expired.")
        from ..approvals.service import proposal_hash
        if proposal_hash(a.action_params) != a.proposal_hash:
            raise ToolDenied("approval_tampered", "The approved parameters do not match their hash.")
        return a

    async def execute(self, tool: str, raw_args: dict[str, Any], principal: Principal,
                      run_id: UUID | None = None) -> ToolResult:
        spec = REGISTRY.get(tool)
        started = time.perf_counter()
        with span(f"tool.{tool}", {"tool.name": tool, "tool.caller": principal.caller,
                                   "workflow.run_id": str(run_id) if run_id else None}) as sp:
            if spec is None:
                return await self._deny(principal, tool, raw_args, run_id, "unknown_tool", "Tool is not registered.")
            try:
                args = spec.args_model.model_validate(raw_args)
            except ValidationError as e:
                msg = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors(include_url=False))
                return await self._deny(principal, tool, raw_args, run_id, "invalid_arguments", msg[:400])
            if not principal.has(spec.scope):
                return await self._deny(principal, tool, raw_args, run_id, "missing_scope",
                                        f"This caller lacks the {spec.scope} permission.")
            approval: Approval | None = None
            idem: str | None = None
            if spec.requires_approval:
                try:
                    approval = await self._check_approval(principal, tool, args.approval_id)  # type: ignore[attr-defined]
                except ToolDenied as d:
                    return await self._deny(principal, tool, raw_args, run_id, d.code, str(d))
                idem = f"approval:{approval.id}"
                async with self.deps.db.session() as s:
                    prior = (await s.execute(select(ToolExecution).where(
                        ToolExecution.user_id == principal.user_id, ToolExecution.tool_name == tool,
                        ToolExecution.idempotency_key == idem))).scalar_one_or_none()
                if prior and prior.status == "succeeded":
                    sp.set_attribute("tool.replayed", True)
                    return ToolResult(True, tool, prior.result, attempts=0, replayed=True, execution_id=str(prior.id))
                if approval.status == "executed":
                    return await self._deny(principal, tool, raw_args, run_id, "approval_used",
                                            "This approval was already used.")
            async with self.deps.db.transaction() as s:
                if idem:
                    existing = (await s.execute(select(ToolExecution).where(
                        ToolExecution.user_id == principal.user_id, ToolExecution.tool_name == tool,
                        ToolExecution.idempotency_key == idem).with_for_update())).scalar_one_or_none()
                    if existing and existing.status == "running":
                        return ToolResult(False, tool, error_code="in_progress", error="Already running.")
                    row = existing or ToolExecution(user_id=principal.user_id, tool_name=tool, idempotency_key=idem)
                else:
                    row = ToolExecution(user_id=principal.user_id, tool_name=tool)
                row.run_id, row.caller, row.status = run_id, principal.caller, "running"
                row.arguments = redact(args.model_dump())
                s.add(row)
                await s.flush()
                exec_id = row.id
            attempts, data, err, code = 0, None, None, None
            for attempts in range(1, spec.max_attempts + 1):
                try:
                    data = await asyncio.wait_for(
                        spec.handler(self.deps, principal, args, approval=approval, idempotency_key=idem),
                        timeout=spec.timeout_s)
                    err = code = None
                    break
                except TimeoutError:
                    code, err = "timeout", f"Timed out after {spec.timeout_s}s."
                    retry = not spec.mutates or idem is not None
                except AdapterError as e:
                    code, err, retry = e.code, str(e)[:300], e.retryable
                except PermissionError as e:
                    code, err, retry = "forbidden", str(e)[:300], False
                except ValueError as e:
                    code, err, retry = "invalid_request", str(e)[:300], False
                if not retry:
                    break
                await asyncio.sleep(min(0.2 * 2 ** (attempts - 1), 2.0))
            latency = int((time.perf_counter() - started) * 1000)
            ok = err is None
            async with self.deps.db.transaction() as s:
                row = await s.get(ToolExecution, exec_id)
                row.status = "succeeded" if ok else "failed"
                row.result = data if ok else None
                row.error = err
                row.attempts = attempts
                row.latency_ms = latency
                row.completed_at = utcnow()
                if ok and approval is not None:
                    a = await s.get(Approval, approval.id)
                    a.status, a.executed_at = "executed", utcnow()
                await audit(s, user_id=principal.user_id, actor_type=principal.caller, action=f"tool.{tool}",
                            outcome="success" if ok else "failed", target_type="tool_execution",
                            target_id=str(exec_id), details={"attempts": attempts, "error_code": code,
                                                             "approval_id": str(approval.id) if approval else None})
            sp.set_attribute("tool.attempts", attempts)
            sp.set_attribute("tool.ok", ok)
            return ToolResult(ok, tool, data if ok else None, None if ok else code, err, attempts,
                              execution_id=str(exec_id))

    async def _deny(self, principal: Principal, tool: str, raw_args: dict[str, Any], run_id: UUID | None,
                    code: str, message: str) -> ToolResult:
        async with self.deps.db.transaction() as s:
            row = ToolExecution(user_id=principal.user_id, tool_name=tool[:60], caller=principal.caller,
                                arguments=redact(raw_args if isinstance(raw_args, dict) else {"raw": str(raw_args)}),
                                status="denied", error=f"{code}: {message}"[:500], run_id=run_id, attempts=0,
                                completed_at=utcnow())
            s.add(row)
            await s.flush()
            await audit(s, user_id=principal.user_id, actor_type=principal.caller, action=f"tool.{tool[:50]}",
                        outcome="denied", target_type="tool_execution", target_id=str(row.id),
                        details={"code": code})
            exec_id = str(row.id)
        return ToolResult(False, tool, error_code=code, error=message, execution_id=exec_id)
