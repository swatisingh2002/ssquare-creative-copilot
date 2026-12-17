"""Approval records: the exact proposed action, bound to user, run and proposal version.

Rules:
- Creating a new proposal version supersedes any pending approval of the run.
- A decision must name the proposal version it was shown; a stale version is refused.
- Decisions only come from the authenticated user via the backend endpoint (never from model text).
- Pending approvals expire after APPROVAL_TTL_MINUTES. An approved one must execute within 10 minutes.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.base import utcnow
from ..db.models import Approval

EXECUTION_WINDOW = timedelta(minutes=10)


class ApprovalError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code, self.status = code, status


def proposal_hash(params: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


async def create_approval(s: AsyncSession, *, run_id: UUID, user_id: UUID, action_name: str,
                          action_params: dict[str, Any], proposal: dict[str, Any], version: int,
                          ttl_minutes: int) -> Approval:
    await s.execute(update(Approval).where(Approval.run_id == run_id, Approval.status == "pending")
                    .values(status="superseded", decided_at=utcnow()))
    a = Approval(run_id=run_id, user_id=user_id, action_name=action_name, action_params=action_params,
                 proposal=proposal, proposal_version=version, proposal_hash=proposal_hash(action_params),
                 status="pending", expires_at=utcnow() + timedelta(minutes=ttl_minutes))
    s.add(a)
    await s.flush()
    return a


async def expire_due(s: AsyncSession) -> int:
    res = await s.execute(update(Approval).where(Approval.status == "pending", Approval.expires_at <= utcnow())
                          .values(status="expired"))
    return res.rowcount or 0


async def decide(s: AsyncSession, *, approval_id: UUID, user_id: UUID, decision: str, proposal_version: int,
                 note: str | None, via: str = "web") -> Approval:
    a = (await s.execute(select(Approval).where(Approval.id == approval_id).with_for_update())).scalar_one_or_none()
    if a is None or a.user_id != user_id:
        raise ApprovalError("not_found", "Approval not found.", 404)
    if a.status == "pending" and a.expires_at <= datetime.now(UTC):
        a.status = "expired"
        await s.flush()
    if a.status != "pending":
        raise ApprovalError(f"approval_{a.status}", f"This approval is {a.status} and can no longer be decided.")
    if proposal_version != a.proposal_version:
        raise ApprovalError("stale_proposal", "The proposal changed since you reviewed it. Review the new version.")
    a.status = {"approve": "approved", "reject": "rejected", "request_changes": "changes_requested"}[decision]
    a.decision_note = note
    a.decided_at = utcnow()
    a.decided_via = via
    if decision == "approve":
        a.expires_at = utcnow() + EXECUTION_WINDOW
    await s.flush()
    return a


def approval_view(a: Approval) -> dict[str, Any]:
    return {"approval_id": str(a.id), "run_id": str(a.run_id), "action_name": a.action_name,
            "action_params": a.action_params, "proposal": a.proposal, "proposal_version": a.proposal_version,
            "proposal_hash": a.proposal_hash, "status": a.status, "decision_note": a.decision_note,
            "expires_at": a.expires_at.isoformat(), "created_at": a.created_at.isoformat(),
            "decided_at": a.decided_at.isoformat() if a.decided_at else None,
            "executed_at": a.executed_at.isoformat() if a.executed_at else None}
