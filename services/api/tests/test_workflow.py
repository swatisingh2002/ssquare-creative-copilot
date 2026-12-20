from __future__ import annotations

from datetime import timedelta
from uuid import UUID

import httpx
from copilot_api.db.models import Approval, MockStudioProject, ToolExecution
from copilot_api.llm.mock_provider import FaultyProvider, MockLLMProvider
from sqlalchemy import func, select, update

from .conftest import GOA, decide, login, make_client, new_conversation, pending_approval, send, wait_run

EXPECTED_ORDER = ["workflow_started", "agent_started", "agent_progress"]


async def events(c, run_id: str) -> list[dict]:
    return (await c.get(f"/api/v1/runs/{run_id}/events/history")).json()


async def test_complete_workflow_to_mock_draft(client: httpx.AsyncClient):
    await login(client)
    cid = await new_conversation(client)
    run = await send(client, cid, GOA)
    assert run["status"] == "awaiting_approval", run
    snap = run["state_snapshot"]
    assert snap["brief"]["slide_count"] == 7 and snap["brief"]["location"] == "Goa"
    assert snap["brief"]["content_format"] == "carousel" and snap["brief"]["uses_own_photos"]
    assert snap["recommendations"]["recommendations"][0]["sources"]
    assert snap["quality"]["passed"] is True
    assert len(snap["content"]["slides"]) == 7
    evs = await events(client, run["id"])
    types = [e["type"] for e in evs]
    assert types[:3] == EXPECTED_ORDER
    assert {"tool_requested", "tool_completed", "approval_required", "workflow_paused"} <= set(types)
    assert [e["seq"] for e in evs] == list(range(1, len(evs) + 1))
    nodes = {e["data"].get("node") for e in evs if e["type"] == "agent_started"}
    assert {"classify", "brief", "retrieve", "design", "content", "quality", "propose"} <= nodes
    # no project exists before approval
    assert (await client.get("/api/v1/projects")).json()["projects"] == []

    appr = await pending_approval(client)
    assert appr["action_name"] == "create_project_draft" and appr["action_params"]["slide_count"] == 7
    assert (await decide(client, appr, "approve")).status_code == 200
    done = await wait_run(client, run["id"])
    assert done["status"] == "completed", done
    res = done["result"]
    assert res["is_mock"] is True and res["project_id"].startswith("mock_prj_") and res["page_count"] == 7
    proj = (await client.get(f"/api/v1/projects/{res['project_id']}")).json()
    assert proj["created_by_copilot"] and proj["status"] == "draft"
    msgs = (await client.get(f"/api/v1/conversations/{cid}/messages")).json()
    assert "mock ssquare studio" in msgs[-1]["content"] and res["project_id"] in msgs[-1]["content"]
    assert (await client.get(f"/api/v1/approvals/{appr['approval_id']}")).json()["status"] == "executed"
    trace = (await client.get(f"/api/v1/runs/{run['id']}/trace")).json()
    assert trace["llm_calls"] and any(t["tool"] == "create_project_draft" for t in trace["tool_executions"])
    assert trace["run"]["prompt_versions"]["extract_brief"].startswith("brief.")


async def test_reject_creates_nothing(client):
    await login(client)
    cid = await new_conversation(client)
    run = await send(client, cid, GOA)
    appr = await pending_approval(client)
    assert (await decide(client, appr, "reject", note="Not now")).status_code == 200
    done = await wait_run(client, run["id"])
    assert done["status"] == "rejected"
    assert (await client.get("/api/v1/projects")).json()["projects"] == []
    # a rejected approval cannot be approved afterwards
    assert (await decide(client, appr, "approve")).status_code == 409


async def test_request_changes_supersedes_and_versions(client):
    await login(client)
    cid = await new_conversation(client)
    run = await send(client, cid, GOA)
    v1 = await pending_approval(client)
    r = await decide(client, v1, "request_changes", note="Make it shorter and use a different template",
                     selected_template_id="tpl_travel_diary")
    assert r.status_code == 200
    done = await wait_run(client, run["id"])
    assert done["status"] == "awaiting_approval"
    v2 = await pending_approval(client)
    assert v2["proposal_version"] == 2 and v2["approval_id"] != v1["approval_id"]
    assert v2["action_params"]["template_id"] == "tpl_travel_diary"
    assert v2["action_params"]["slide_count"] == 5  # "shorter": 7 -> 5
    # the old version can no longer be approved
    old = await decide(client, v1, "approve")
    assert old.status_code == 409
    stale = await client.post(f"/api/v1/approvals/{v2['approval_id']}/decision",
                              json={"decision": "approve", "proposal_version": 1})
    assert stale.json()["error"]["code"] == "stale_proposal"
    assert (await decide(client, v2, "approve")).status_code == 200
    assert (await wait_run(client, run["id"]))["status"] == "completed"


async def test_changes_requested_through_chat(client):
    await login(client)
    cid = await new_conversation(client)
    run = await send(client, cid, GOA)
    await client.post(f"/api/v1/conversations/{cid}/messages", json={"content": "Make it more fun and playful"})
    done = await wait_run(client, run["id"])
    assert done["status"] == "awaiting_approval" and done["proposal_version"] == 2


async def test_chat_text_never_approves(client):
    await login(client)
    cid = await new_conversation(client)
    run = await send(client, cid, GOA)
    for text_ in ["yes", "approve", "Looks good, go ahead", "ok do it"]:
        r = await client.post(f"/api/v1/conversations/{cid}/messages", json={"content": text_})
        assert r.json()["run"]["status"] == "awaiting_approval"
    assert (await pending_approval(client))["status"] == "pending"
    assert (await client.get("/api/v1/projects")).json()["projects"] == []
    assert (await wait_run(client, run["id"]))["status"] == "awaiting_approval"


async def test_clarification_pause_and_resume(client):
    await login(client)
    cid = await new_conversation(client)
    run = await send(client, cid, "Can you help me make something nice?")
    assert run["status"] == "awaiting_input", run
    q = run["state_snapshot"]["pending"]["questions"]
    assert {x["field"] for x in q} == {"content_format", "topic"}
    r = await client.post(f"/api/v1/runs/{run['id']}/input",
                          json={"answers": {"content_format": "a carousel", "topic": "my birthday party with friends"}})
    assert r.status_code == 200
    done = await wait_run(client, run["id"])
    assert done["status"] == "awaiting_approval"
    assert done["state_snapshot"]["brief"]["occasion"] == "birthday"


async def test_expired_approval_cannot_be_approved_and_can_be_reissued(client):
    await login(client)
    cid = await new_conversation(client)
    run = await send(client, cid, GOA)
    appr = await pending_approval(client)
    async with client.deps.db.transaction() as s:  # type: ignore[attr-defined]
        from copilot_api.db.base import utcnow
        await s.execute(update(Approval).where(Approval.id == UUID(appr["approval_id"]))
                        .values(expires_at=utcnow() - timedelta(seconds=1)))
    r = await decide(client, appr, "approve")
    assert r.status_code == 409 and r.json()["error"]["code"] in ("approval_expired",)
    assert (await client.get(f"/api/v1/approvals/{appr['approval_id']}")).json()["status"] == "expired"
    assert (await client.post(f"/api/v1/approvals/{appr['approval_id']}/reissue")).status_code == 200
    done = await wait_run(client, run["id"])
    v2 = await pending_approval(client)
    assert done["status"] == "awaiting_approval" and v2["proposal_version"] == 2


async def test_create_is_idempotent_and_single_use(client):
    await login(client)
    cid = await new_conversation(client)
    run = await send(client, cid, GOA)
    appr = await pending_approval(client)
    await decide(client, appr, "approve")
    done = await wait_run(client, run["id"])
    pid = done["result"]["project_id"]
    # Replaying the tool with the same approval returns the same draft and creates nothing new.
    again = await client.post("/api/v1/tools/create_project_draft", json={"approval_id": appr["approval_id"]})
    body = again.json()
    assert body["ok"] and body["replayed"] and body["data"]["project_id"] == pid
    async with client.deps.db.session() as s:  # type: ignore[attr-defined]
        n = (await s.execute(select(func.count()).select_from(MockStudioProject))).scalar_one()
        ok = (await s.execute(select(func.count()).select_from(ToolExecution).where(
            ToolExecution.tool_name == "create_project_draft", ToolExecution.status == "succeeded"))).scalar_one()
    assert n == 1 and ok == 1


async def test_invalid_structured_output_is_retried():
    provider = FaultyProvider(MockLLMProvider(), {"extract_brief": 2})
    async with make_client(provider=provider) as c:
        await login(c)
        cid = await new_conversation(c)
        run = await send(c, cid, GOA)
        assert run["status"] == "awaiting_approval"
        assert run["retry_count"] >= 2
        trace = (await c.get(f"/api/v1/runs/{run['id']}/trace")).json()
        brief_call = next(x for x in trace["llm_calls"] if x["task"] == "extract_brief")
        assert brief_call["attempts"] == 3 and brief_call["status"] == "succeeded"


async def test_failure_then_retry_resumes_from_checkpoint():
    provider = FaultyProvider(MockLLMProvider(), {"design_plan": 3})  # exhausts 1 + 2 retries
    async with make_client(provider=provider) as c:
        await login(c)
        cid = await new_conversation(c)
        run = await send(c, cid, GOA)
        assert run["status"] == "failed" and "design plan" in run["error"]
        evs = await events(c, run["id"])
        assert evs[-1]["type"] == "workflow_failed" and evs[-1]["data"]["retryable"] is True
        briefs_before = provider.calls["extract_brief"]
        r = await c.post(f"/api/v1/runs/{run['id']}/retry")
        assert r.status_code == 200
        done = await wait_run(c, run["id"])
        assert done["status"] == "awaiting_approval", done
        assert provider.calls["extract_brief"] == briefs_before  # completed nodes were not re-run
        assert (await c.post(f"/api/v1/runs/{run['id']}/retry")).status_code == 409


async def test_general_question_and_list_projects(client):
    await login(client)
    cid = await new_conversation(client)
    r = await send(client, cid, "What can you do?")
    assert r["status"] == "completed" and r["state_snapshot"]["outcome"] == "answered"
    r = await send(client, cid, "Show me my projects")
    assert r["state_snapshot"]["intent"]["intent"] == "list_projects"


async def test_sse_stream_replays_after_last_event_id(client):
    await login(client)
    cid = await new_conversation(client)
    run = await send(client, cid, "What can you do?")
    evs = await events(client, run["id"])
    mid = evs[2]["id"]
    async with client.stream("GET", f"/api/v1/runs/{run['id']}/events", headers={"Last-Event-ID": mid}) as resp:
        assert resp.headers["content-type"].startswith("text/event-stream")
        body = ""
        async for chunk in resp.aiter_text():
            body += chunk
    ids = [line[4:] for line in body.splitlines() if line.startswith("id: ")]
    assert ids == [e["id"] for e in evs[3:]]
    assert "event: end" in body


async def test_unstated_slide_count_follows_template(client):
    """No count given: retrieval does not rule out fixed-length (panoramic) templates, and the plan follows
    the chosen template's page count instead of an invented number."""
    await login(client)
    cid = await new_conversation(client)
    run = await send(client, cid, "Create a Diwali festive photo dump carousel with my family pictures")
    assert run["status"] == "awaiting_approval", run
    snap = run["state_snapshot"]
    assert snap["brief"]["slide_count_explicit"] is False
    from ssquare_adapter.catalogue import template_by_id

    pages = template_by_id(snap["selected_template_id"]).page_count
    assert len(snap["content"]["slides"]) == pages == snap["brief"]["slide_count"]


async def test_stream_waits_for_the_closing_event_after_a_terminal_status(client):
    """The runner writes the final status just before it emits the closing event. A live stream that reads the
    status in between must still deliver that event instead of ending early."""
    import asyncio

    from copilot_api.db.models import WorkflowRun

    await login(client)
    run = await send(client, await new_conversation(client), GOA)
    rid = UUID(run["id"])
    deps = client.deps
    last = max(e["seq"] for e in await events(client, run["id"]))
    async with deps.db.transaction() as s:
        await s.execute(update(WorkflowRun).where(WorkflowRun.id == rid).values(status="failed"))

    async def emit_late() -> None:
        await asyncio.sleep(1.0)
        await deps.bus.emit(rid, "workflow_failed", {"error": "late", "retryable": True})

    task = asyncio.create_task(emit_late())
    seen = [ev.type async for ev in deps.bus.stream(rid, last) if ev is not None]
    await task
    assert seen == ["workflow_failed"]
