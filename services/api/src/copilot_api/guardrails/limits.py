"""Rate limits and usage/cost budgets."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import LlmCall, WorkflowRun


class RateLimiter:
    """Sliding-window limiter, per process. Good enough for one API instance; with more instances,
    move the windows to PostgreSQL or Redis (documented in docs/guardrails.md)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window_s: float) -> tuple[bool, float]:
        now = time.monotonic()
        q = self._hits[key]
        while q and q[0] <= now - window_s:
            q.popleft()
        if len(q) >= limit:
            return False, round(window_s - (now - q[0]), 1)
        q.append(now)
        return True, 0.0

    def reset(self) -> None:
        self._hits.clear()


class BudgetExceeded(Exception):
    pass


async def usage_today(session: AsyncSession, user_id) -> tuple[int, float]:
    since = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    row = (await session.execute(select(
        func.coalesce(func.sum(LlmCall.input_tokens + LlmCall.output_tokens), 0),
        func.coalesce(func.sum(LlmCall.cost_usd), 0)).where(LlmCall.user_id == user_id, LlmCall.created_at >= since))
    ).one()
    return int(row[0]), float(row[1])


async def check_budget(session: AsyncSession, user_id, token_budget: int, cost_budget: float) -> None:
    tokens, cost = await usage_today(session, user_id)
    if tokens >= token_budget:
        raise BudgetExceeded(f"Daily token budget reached ({tokens}/{token_budget}). It resets at 00:00 UTC.")
    if cost >= cost_budget:
        raise BudgetExceeded(f"Daily cost budget reached (${cost:.4f}/${cost_budget:.2f}).")


async def active_runs(session: AsyncSession, user_id) -> int:
    recent = datetime.now(UTC) - timedelta(minutes=10)
    return int((await session.execute(select(func.count()).select_from(WorkflowRun).where(
        WorkflowRun.user_id == user_id, WorkflowRun.status.in_(("queued", "running")),
        WorkflowRun.updated_at >= recent))).scalar_one())
