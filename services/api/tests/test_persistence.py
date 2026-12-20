"""Workflow state lives in PostgreSQL, so a paused or interrupted run survives an API restart."""

from __future__ import annotations

from contextlib import asynccontextmanager
from uuid import UUID

import httpx
from copilot_api.db.models import WorkflowRun
from copilot_api.deps import build_deps
from copilot_api.main import create_app
from sqlalchemy import update

from .conftest import (
    CSRF,
    GOA,
    decide,
    login,
    make_settings,
    new_conversation,
    pending_approval,
    send,
    truncate,
    wait_run,
)


@asynccontextmanager
async def api_process():
    """One API 'process': fresh dependencies and connection pools over the same database, no truncation."""
    settings = make_settings()
    deps = build_deps(settings)
    app = create_app(settings, deps)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                     headers=CSRF) as c:
            c.deps = deps  # type: ignore[attr-defined]
            yield c


async def test_paused_approval_survives_an_api_restart():
    await truncate()
    async with api_process() as c:
        await login(c)
        run = await send(c, await new_conversation(c), GOA)
        assert run["status"] == "awaiting_approval"
        cookies = dict(c.cookies)
    async with api_process() as c:
        c.cookies.update(cookies)
        assert (await c.get(f"/api/v1/runs/{run['id']}")).json()["status"] == "awaiting_approval"
        appr = await pending_approval(c)
        assert (await decide(c, appr, "approve")).status_code == 200
        done = await wait_run(c, run["id"])
        assert done["status"] == "completed"
        assert len((await c.get("/api/v1/projects")).json()["projects"]) == 1


async def test_run_interrupted_by_a_restart_is_marked_failed_and_can_be_retried():
    await truncate()
    async with api_process() as c:
        await login(c)
        run = await send(c, await new_conversation(c), GOA)
        cookies = dict(c.cookies)
        # Simulate a process that died mid-step: the row still says running.
        async with c.deps.db.transaction() as s:
            await s.execute(update(WorkflowRun).where(WorkflowRun.id == UUID(run["id"])).values(status="running"))
    async with api_process() as c:
        c.cookies.update(cookies)
        after = (await c.get(f"/api/v1/runs/{run['id']}")).json()
        assert after["status"] == "failed"
        r = await c.post(f"/api/v1/runs/{run['id']}/retry")
        assert r.status_code in (200, 202), r.text
        assert (await wait_run(c, run["id"]))["status"] == "awaiting_approval"
