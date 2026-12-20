"""Templates end to end: catalogue endpoints, recommendations, the template switch and the draft it produces."""

from __future__ import annotations

import httpx
import pytest
from ssquare_adapter.catalogue import all_templates, template_by_id

from .conftest import GOA, decide, login, new_conversation, pending_approval, send, wait_run


async def _goa_proposal(c: httpx.AsyncClient) -> tuple[dict, dict]:
    await login(c)
    cid = await new_conversation(c)
    run = await send(c, cid, GOA)
    assert run["status"] == "awaiting_approval", run
    return run, await pending_approval(c)


async def _projects(c: httpx.AsyncClient) -> list[dict]:
    return (await c.get("/api/v1/projects")).json()["projects"]


async def test_catalogue_needs_sign_in_and_lists_every_template(client: httpx.AsyncClient):
    assert (await client.get("/api/v1/templates")).status_code == 401
    assert (await client.get("/api/v1/templates/tpl_travel_diary")).status_code == 401
    await login(client)
    body = (await client.get("/api/v1/templates")).json()
    listed = body["templates"]
    ids = [t["id"] for t in listed]
    assert body["catalogue_version"]
    assert len(ids) == len(set(ids)) == len(all_templates())
    assert all("document" not in t for t in listed)
    for t in listed:
        detail = await client.get(f"/api/v1/templates/{t['id']}")
        assert detail.status_code == 200, t["id"]
        d = detail.json()
        assert (d["name"], d["project_type"], d["page_count"]) == (t["name"], t["project_type"], t["page_count"])
        assert "document" not in d and d["current_version"] >= 1


@pytest.mark.parametrize("bad", ["tpl_does_not_exist", "..%2F..%2Fetc%2Fpasswd", "TPL_TRAVEL_DIARY", "%27%3B--"])
async def test_unknown_or_malformed_template_is_not_found(client: httpx.AsyncClient, bad: str):
    await login(client)
    r = await client.get(f"/api/v1/templates/{bad}")
    assert r.status_code == 404
    assert "root:" not in r.text
    if "%2F" not in bad:  # an encoded slash never reaches the template route; the router's own 404 answers it
        assert r.json()["error"]["code"] == "not_found"


async def test_recommendations_fit_the_request(client: httpx.AsyncClient):
    run, approval = await _goa_proposal(client)
    recs = run["state_snapshot"]["recommendations"]
    items = recs["recommendations"]
    ids = [r["template_id"] for r in items]
    assert len(items) >= 3 and len(ids) == len(set(ids))
    assert [r["rank"] for r in items] == list(range(1, len(items) + 1))
    assert all(template_by_id(i) is not None for i in ids)
    # a carousel request is only offered carousel templates, each with its reasons and the indexed source document
    assert {r["project_type"] for r in items} == {"carousel"}
    assert all(r["reasons"] and r["sources"][0].startswith("template_documents/") for r in items)
    assert recs["selected_template_id"] in ids
    assert run["state_snapshot"]["selected_template_id"] == recs["selected_template_id"]
    assert approval["action_params"]["template_id"] == recs["selected_template_id"]


async def test_selected_template_becomes_the_draft(client: httpx.AsyncClient):
    run, approval = await _goa_proposal(client)
    chosen = template_by_id(approval["action_params"]["template_id"])
    assert approval["action_params"]["template_version"] == chosen.current_version
    assert (await decide(client, approval, "approve")).status_code == 200
    assert (await wait_run(client, run["id"]))["status"] == "completed"
    [project] = await _projects(client)
    assert project["created_from_template_id"] == chosen.id
    assert project["project_type"] == chosen.project_type
    assert project["page_count"] == approval["action_params"]["slide_count"] == 7
    assert (project["width"], project["height"]) == (chosen.width, chosen.height)


async def test_switching_to_another_recommended_template_reaches_the_draft(client: httpx.AsyncClient):
    run, v1 = await _goa_proposal(client)
    offered = [r["template_id"] for r in run["state_snapshot"]["recommendations"]["recommendations"]]
    other = next(t for t in offered if t != v1["action_params"]["template_id"])
    assert (await decide(client, v1, "request_changes", note="Use another template",
                         selected_template_id=other)).status_code == 200
    redone = await wait_run(client, run["id"])
    assert redone["status"] == "awaiting_approval"
    v2 = await pending_approval(client)
    assert v2["proposal_version"] == 2 and v2["action_params"]["template_id"] == other
    recs = redone["state_snapshot"]["recommendations"]
    assert recs["selected_template_id"] == other and other in [r["template_id"] for r in recs["recommendations"]]
    assert (await decide(client, v2, "approve")).status_code == 200
    assert (await wait_run(client, run["id"]))["status"] == "completed"
    [project] = await _projects(client)
    assert project["created_from_template_id"] == other


@pytest.mark.parametrize("template_id", ["tpl_anniversary", "tpl_does_not_exist"])
async def test_switch_to_a_template_that_was_not_recommended_is_refused(client: httpx.AsyncClient, template_id: str):
    run, v1 = await _goa_proposal(client)
    offered = {r["template_id"] for r in run["state_snapshot"]["recommendations"]["recommendations"]}
    assert template_id not in offered
    r = await decide(client, v1, "request_changes", note="Use this one", selected_template_id=template_id)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "template_not_offered"
    # nothing moved: the same proposal is still pending and can still be approved as it was
    still = await pending_approval(client)
    assert (still["approval_id"], still["proposal_version"], still["status"]) == (v1["approval_id"], 1, "pending")
    assert (await decide(client, v1, "approve")).status_code == 200
    assert (await wait_run(client, run["id"]))["status"] == "completed"
    [project] = await _projects(client)
    assert project["created_from_template_id"] == v1["action_params"]["template_id"]


async def test_malformed_template_id_is_rejected_by_the_schema(client: httpx.AsyncClient):
    _, v1 = await _goa_proposal(client)
    r = await decide(client, v1, "request_changes", note="x", selected_template_id="../../etc/passwd")
    assert r.status_code == 422
    assert (await pending_approval(client))["approval_id"] == v1["approval_id"]


async def test_template_on_approve_is_ignored(client: httpx.AsyncClient):
    """The web app sends the dropdown value with every decision; approving keeps the proposal's own template."""
    run, v1 = await _goa_proposal(client)
    assert (await decide(client, v1, "approve", selected_template_id="tpl_anniversary")).status_code == 200
    assert (await wait_run(client, run["id"]))["status"] == "completed"
    [project] = await _projects(client)
    assert project["created_from_template_id"] == v1["action_params"]["template_id"]
