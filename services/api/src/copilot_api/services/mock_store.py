"""PostgreSQL-backed store for MockSSquareAdapter drafts (so demo drafts survive restarts)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic_core import to_jsonable_python
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ..db.base import Database, utcnow
from ..db.models import MockStudioProject


def _load(rec: dict[str, Any]) -> dict[str, Any]:
    for k in ("created_at", "updated_at"):
        if isinstance(rec.get(k), str):
            rec[k] = datetime.fromisoformat(rec[k])
    return rec


class SqlMockProjectStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def get(self, project_id: str) -> dict[str, Any] | None:
        async with self.db.session() as s:
            r = await s.get(MockStudioProject, project_id)
            return _load(dict(r.record)) if r else None

    async def put(self, record: dict[str, Any]) -> None:
        body = to_jsonable_python(record)
        async with self.db.transaction() as s:
            await s.execute(insert(MockStudioProject).values(
                id=record["id"], owner=record["owner"], idempotency_key=record["idempotency_key"], record=body,
                updated_at=utcnow()).on_conflict_do_update(index_elements=["id"],
                                                           set_={"record": body, "updated_at": utcnow()}))

    async def list_for_owner(self, owner: str, limit: int) -> list[dict[str, Any]]:
        async with self.db.session() as s:
            rows = (await s.execute(select(MockStudioProject).where(MockStudioProject.owner == owner)
                                    .order_by(MockStudioProject.updated_at.desc()).limit(limit))).scalars().all()
            return [_load(dict(r.record)) for r in rows]

    async def find_by_idempotency(self, owner: str, key: str) -> dict[str, Any] | None:
        async with self.db.session() as s:
            r = (await s.execute(select(MockStudioProject).where(
                MockStudioProject.owner == owner, MockStudioProject.idempotency_key == key))).scalar_one_or_none()
            return _load(dict(r.record)) if r else None
