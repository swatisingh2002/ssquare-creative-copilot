"""User preference memory: explicit saves only, always scoped to the authenticated user."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.base import utcnow
from ..db.models import User, UserMemory

MAX_MEMORIES = 50


async def list_memories(s: AsyncSession, user_id: UUID) -> list[UserMemory]:
    await purge_expired(s, user_id)
    return list((await s.execute(select(UserMemory).where(UserMemory.user_id == user_id)
                                 .order_by(UserMemory.category, UserMemory.key))).scalars())


async def upsert_memory(s: AsyncSession, user_id: UUID, category: str, key: str, value: str, source: str,
                        source_message_id: UUID | None = None) -> UserMemory:
    user = await s.get(User, user_id)
    count = len((await s.execute(select(UserMemory.id).where(UserMemory.user_id == user_id))).all())
    exists = (await s.execute(select(UserMemory.id).where(UserMemory.user_id == user_id, UserMemory.category == category,
                                                          UserMemory.key == key))).first()
    if count >= MAX_MEMORIES and not exists:
        raise ValueError(f"You can save up to {MAX_MEMORIES} preferences.")
    expires = utcnow() + timedelta(days=user.memory_retention_days)
    stmt = insert(UserMemory).values(user_id=user_id, category=category, key=key, value=value, source=source,
                                     source_message_id=source_message_id, expires_at=expires, created_at=utcnow(),
                                     updated_at=utcnow())
    stmt = stmt.on_conflict_do_update(constraint="uq_user_memories_user_key",
                                      set_={"value": value, "source": source, "updated_at": utcnow(),
                                            "expires_at": expires}).returning(UserMemory)
    row = (await s.execute(stmt)).scalar_one()
    return row


async def purge_expired(s: AsyncSession, user_id: UUID | None = None) -> int:
    q = delete(UserMemory).where(UserMemory.expires_at <= utcnow())
    if user_id:
        q = q.where(UserMemory.user_id == user_id)
    return (await s.execute(q)).rowcount or 0


async def preferences_for_prompt(s: AsyncSession, user_id: UUID) -> tuple[bool, list[dict[str, str]]]:
    user = await s.get(User, user_id)
    if not user.personalization_enabled:
        return False, []
    rows = await list_memories(s, user_id)
    return True, [{"category": r.category, "key": r.key, "value": r.value} for r in rows]
