from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AuditEvent
from ..guardrails.redaction import redact


async def audit(session: AsyncSession, *, user_id: UUID | None, action: str, outcome: str, actor_type: str = "user",
                target_type: str | None = None, target_id: str | None = None,
                details: dict[str, Any] | None = None, request_id: str | None = None) -> None:
    session.add(AuditEvent(user_id=user_id, actor_type=actor_type, action=action, outcome=outcome,
                           target_type=target_type, target_id=target_id, details=redact(details or {}),
                           request_id=request_id))
