"""Writes real API payloads to packages/contracts/fixtures so the TypeScript contract tests check them."""

from __future__ import annotations

import json
from pathlib import Path

from .conftest import GOA, decide, login, new_conversation, pending_approval, send, wait_run

OUT = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "fixtures"


async def test_generate_contract_fixtures(client):
    await login(client)
    cid = await new_conversation(client)
    run = await send(client, cid, GOA)
    appr = await pending_approval(client)
    await decide(client, appr, "approve")
    await wait_run(client, run["id"])
    events = (await client.get(f"/api/v1/runs/{run['id']}/events/history")).json()
    approval = (await client.get(f"/api/v1/approvals/{appr['approval_id']}")).json()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "events-goa-workflow.json").write_text(json.dumps(events, indent=1, default=str))
    (OUT / "approval-goa.json").write_text(json.dumps(approval, indent=1, default=str))
    assert {e["type"] for e in events} >= {"workflow_started", "approval_required", "workflow_completed"}
