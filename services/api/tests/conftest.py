from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from copilot_api import aio
from copilot_api.config import Settings
from copilot_api.deps import build_deps
from copilot_api.main import create_app
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://copilot:copilot@localhost:5432/copilot_test")
API_DIR = Path(__file__).resolve().parents[1]
KEEP = {"alembic_version", "template_documents", "template_embeddings", "checkpoint_migrations"}
CSRF = {"x-requested-with": "ssquare-copilot"}

if aio.loop_factory() is not None:
    # Windows: run every async test and fixture on the loop psycopg supports (see copilot_api.aio).
    def pytest_asyncio_loop_factories(config, item):
        return {"selector": aio.loop_factory()}


def make_settings(**over) -> Settings:
    # The tests always run on the mock model, whatever LLM_PROVIDER a developer's .env selects for manual testing.
    base = dict(app_env="test", database_url=TEST_DB, llm_provider="mock", embedding_provider="hash",
                rate_limit_per_minute=1000, workflow_rate_limit_per_hour=1000,
                daily_token_budget_per_user=10_000_000, daily_cost_budget_usd_per_user=100.0,
                max_concurrent_workflows_per_user=10, seed_demo_users=True, node_timeout_s=10,
                workflow_timeout_s=30, llm_timeout_s=2)
    base.update(over)
    return Settings(**base)


@pytest.fixture(scope="session", autouse=True)
def migrated() -> None:
    env = {**os.environ, "DATABASE_URL": TEST_DB}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=API_DIR, env=env, check=True,
                   capture_output=True)


async def truncate() -> None:
    eng = create_async_engine(TEST_DB)
    async with eng.begin() as c:
        rows = (await c.execute(text("select tablename from pg_tables where schemaname='public'"))).scalars().all()
        tables = [t for t in rows if t not in KEEP]
        if tables:
            await c.execute(text("truncate " + ", ".join(f'"{t}"' for t in tables) + " restart identity cascade"))
    await eng.dispose()


@asynccontextmanager
async def make_client(settings: Settings | None = None, **deps_kw) -> AsyncIterator[httpx.AsyncClient]:
    await truncate()
    settings = settings or make_settings()
    deps = build_deps(settings, **deps_kw)
    app = create_app(settings, deps)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=CSRF) as c:
            c.app = app  # type: ignore[attr-defined]
            c.deps = deps  # type: ignore[attr-defined]
            yield c
            pending = list(deps.runner.tasks.values())
            if pending:
                await asyncio.wait(pending, timeout=20)


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async with make_client() as c:
        yield c


async def login(c: httpx.AsyncClient, email: str = "demo@ssquare.studio") -> None:
    r = await c.post("/api/v1/auth/login", json={"email": email, "password": "copilot-demo-2026"})
    assert r.status_code == 200, r.text


async def new_conversation(c: httpx.AsyncClient) -> str:
    r = await c.post("/api/v1/conversations", json={})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def send(c: httpx.AsyncClient, cid: str, text_: str, wait: bool = True) -> dict:
    r = await c.post(f"/api/v1/conversations/{cid}/messages", json={"content": text_})
    assert r.status_code == 202, r.text
    run = r.json()["run"]
    if wait:
        await wait_run(c, run["id"])
    return (await c.get(f"/api/v1/runs/{run['id']}")).json()


async def wait_run(c: httpx.AsyncClient, run_id: str, timeout: float = 30) -> dict:
    from uuid import UUID

    for _ in range(int(timeout * 20)):
        t = c.deps.runner.tasks.get(UUID(run_id))  # type: ignore[attr-defined]
        if t is None:
            break
        await asyncio.wait([t], timeout=0.05)
    return (await c.get(f"/api/v1/runs/{run_id}")).json()


async def pending_approval(c: httpx.AsyncClient) -> dict:
    r = await c.get("/api/v1/approvals", params={"status": "pending"})
    assert r.status_code == 200 and r.json(), r.text
    return r.json()[0]


async def decide(c: httpx.AsyncClient, approval: dict, decision: str, **extra) -> httpx.Response:
    return await c.post(f"/api/v1/approvals/{approval['approval_id']}/decision",
                        json={"decision": decision, "proposal_version": approval["proposal_version"], **extra})


GOA = ("I visited Goa with my friends. Help me create a seven-slide Instagram carousel using my photos. "
       "I want a relaxed travel-diary aesthetic.")
