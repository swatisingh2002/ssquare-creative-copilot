"""End-to-end MCP workflow: an MCP client (official SDK, in-process) drives the real API."""

from __future__ import annotations

import json

import httpx
from mcp import Client
from ssquare_mcp.server import CopilotGateway, build_server

from .conftest import decide, login


def _data(result) -> dict:
    if getattr(result, "structured_content", None):
        return result.structured_content
    return json.loads(result.content[0].text)


async def test_mcp_search_propose_approve_create(client):
    await login(client)
    token = (await client.post("/api/v1/tokens", json={"name": "mcp", "scopes": [
        "templates:read", "projects:read", "media:read", "drafts:write"]})).json()["token"]
    gw = CopilotGateway("http://test", token, transport=httpx.ASGITransport(app=client.app))
    server = build_server(gw)
    async with Client(server) as mcp:
        names = {t.name for t in (await mcp.list_tools()).tools}
        assert names == {"search_templates", "get_template_details", "list_user_projects", "get_project_details",
                         "get_media_metadata", "propose_project_draft", "create_project_draft",
                         "update_project_draft"}
        assert not any("delete" in n for n in names)
        found = _data(await mcp.call_tool("search_templates", {"query": "travel diary carousel",
                                                               "project_type": "carousel"}))
        assert found["ok"] and found["untrusted_content"]
        tid = found["data"]["results"][0]["template_id"]
        detail = _data(await mcp.call_tool("get_template_details", {"template_id": tid}))
        n = detail["data"]["page_count"]
        prop = _data(await mcp.call_tool("propose_project_draft", {
            "name": "MCP Goa draft", "template_id": tid,
            "slides": [{"title": f"Slide {i + 1}", "body": "Written by an MCP client"} for i in range(n)]}))
        assert prop["ok"], prop
        approval_id = prop["data"]["approval_id"]
        # Before approval: the write is refused.
        early = _data(await mcp.call_tool("create_project_draft", {"approval_id": approval_id}))
        assert not early["ok"] and early["error_code"] == "approval_not_granted"
        # The signed-in user approves in the web app (tokens cannot approve).
        appr = (await client.get(f"/api/v1/approvals/{approval_id}")).json()
        assert (await decide(client, appr, "approve")).status_code == 200
        made = _data(await mcp.call_tool("create_project_draft", {"approval_id": approval_id}))
        assert made["ok"], made
        pid = made["data"]["project_id"]
        assert made["data"]["is_mock"] is True
        again = _data(await mcp.call_tool("create_project_draft", {"approval_id": approval_id}))
        assert again["ok"] and again["replayed"] and again["data"]["project_id"] == pid
        listed = _data(await mcp.call_tool("list_user_projects", {}))
        assert [p["id"] for p in listed["data"]["projects"]] == [pid]
        bad = await mcp.call_tool("get_template_details", {"template_id": "'; drop table users;--"})
        assert bad.is_error
