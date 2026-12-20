"""Checks real API payloads against the committed fixtures in packages/contracts/fixtures, which the TypeScript
contract tests validate. Ids, timestamps and timings change on every run, so the committed files are compared by
shape. Set UPDATE_CONTRACT_FIXTURES=1 to rewrite them after an intended change to the API's payloads."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .conftest import GOA, decide, login, new_conversation, pending_approval, send, wait_run

OUT = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "fixtures"
UPDATE = os.environ.get("UPDATE_CONTRACT_FIXTURES") == "1"


def shape(value: Any) -> Any:
    """Keys and value kinds, without the values themselves. Lists keep the shape of each item."""
    if isinstance(value, dict):
        return {k: shape(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [shape(v) for v in value]
    return "null" if value is None else type(value).__name__


def event_outline(events: list[dict[str, Any]]) -> list[tuple[str, list[str]]]:
    """Each event's type with its payload's top-level keys. Sorted, because Design and Content run in parallel and
    their events may interleave in either order."""
    return sorted((e["type"], sorted(e["data"])) for e in events)


async def test_contract_fixtures_match_the_api(client):
    await login(client)
    cid = await new_conversation(client)
    run = await send(client, cid, GOA)
    appr = await pending_approval(client)
    await decide(client, appr, "approve")
    await wait_run(client, run["id"])
    events = (await client.get(f"/api/v1/runs/{run['id']}/events/history")).json()
    approval = (await client.get(f"/api/v1/approvals/{appr['approval_id']}")).json()
    assert {e["type"] for e in events} >= {"workflow_started", "approval_required", "workflow_completed"}

    events_file, approval_file = OUT / "events-goa-workflow.json", OUT / "approval-goa.json"
    if UPDATE:
        OUT.mkdir(parents=True, exist_ok=True)
        events_file.write_text(json.dumps(events, indent=1, default=str))
        approval_file.write_text(json.dumps(approval, indent=1, default=str))
        return
    hint = "API payloads changed: rerun with UPDATE_CONTRACT_FIXTURES=1 and review the fixture diff."
    committed_events = json.loads(events_file.read_text())
    assert event_outline(events) == event_outline(committed_events), hint
    assert shape(approval) == shape(json.loads(approval_file.read_text())), hint
