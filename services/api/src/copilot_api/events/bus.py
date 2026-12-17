"""Persisted, replayable workflow events with in-process notification for live SSE streams."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from sqlalchemy import func, select

from ..db.base import Database, utcnow
from ..db.models import WorkflowEvent as EventRow
from ..db.models import WorkflowRun
from ..guardrails.redaction import redact
from ..schemas.events import EVENT_SCHEMA_VERSION, EVENT_TYPES, WorkflowEvent

TERMINAL = {"completed", "failed", "rejected", "cancelled"}


def to_event(row: EventRow) -> WorkflowEvent:
    return WorkflowEvent(id=f"{row.run_id}:{row.seq}", run_id=str(row.run_id), seq=row.seq, type=row.event_type,
                         v=row.schema_version, ts=row.created_at.isoformat(), data=row.payload)


class EventBus:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._locks: dict[UUID, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._waiters: dict[UUID, set[asyncio.Event]] = defaultdict(set)

    async def emit(self, run_id: UUID, event_type: str, data: dict[str, Any]) -> WorkflowEvent:
        if event_type not in EVENT_TYPES:
            raise ValueError(f"unknown event type {event_type}")
        async with self._locks[run_id], self.db.transaction() as s:
            seq = (await s.execute(select(func.coalesce(func.max(EventRow.seq), 0)).where(
                EventRow.run_id == run_id))).scalar_one() + 1
            row = EventRow(run_id=run_id, seq=seq, event_type=event_type, schema_version=EVENT_SCHEMA_VERSION,
                           payload=redact(data), created_at=utcnow())
            s.add(row)
            await s.flush()
            ev = to_event(row)
        for w in list(self._waiters.get(run_id, ())):
            w.set()
        return ev

    async def history(self, run_id: UUID, after_seq: int = 0) -> list[WorkflowEvent]:
        async with self.db.session() as s:
            rows = (await s.execute(select(EventRow).where(EventRow.run_id == run_id, EventRow.seq > after_seq)
                                    .order_by(EventRow.seq))).scalars().all()
            return [to_event(r) for r in rows]

    async def stream(self, run_id: UUID, after_seq: int, heartbeat_s: float = 15.0,
                     max_idle_s: float = 300.0) -> AsyncIterator[WorkflowEvent | None]:
        """Yields events after `after_seq`; yields None as a heartbeat. Ends when the run is terminal."""
        last = after_seq
        idle = 0.0
        while True:
            waiter = asyncio.Event()
            self._waiters[run_id].add(waiter)
            try:
                events = await self.history(run_id, last)
                for ev in events:
                    last = ev.seq
                    yield ev
                if events:
                    idle = 0.0
                async with self.db.session() as s:
                    status = (await s.execute(select(WorkflowRun.status).where(WorkflowRun.id == run_id))).scalar_one()
                if status in TERMINAL and not events:
                    return
                try:
                    await asyncio.wait_for(waiter.wait(), timeout=heartbeat_s)
                except TimeoutError:
                    idle += heartbeat_s
                    if idle >= max_idle_s:
                        return
                    yield None
            finally:
                self._waiters[run_id].discard(waiter)
