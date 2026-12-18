"""Demo: launch the ssquare MCP server as a stdio subprocess (as a desktop MCP client would) and call its tools.

Usage (API must be running, e.g. `uv run copilot-api serve`):
    SSQUARE_COPILOT_TOKEN=ssq_pat_... uv run python integrations/mcp-server/scripts/demo_stdio.py

The token is created in the web app under Settings > API tokens. It never approves anything:
the write call below is refused until a signed-in user approves the proposal in the Approval centre.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


def _data(result) -> dict:
    if getattr(result, "structured_content", None):
        return result.structured_content
    return json.loads(result.content[0].text)


async def main() -> int:
    token = os.environ.get("SSQUARE_COPILOT_TOKEN")
    if not token:
        print("Set SSQUARE_COPILOT_TOKEN (create one in Settings > API tokens).", file=sys.stderr)
        return 2
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "ssquare_mcp.server"],
        env={"SSQUARE_COPILOT_TOKEN": token,
             "SSQUARE_COPILOT_API_URL": os.environ.get("SSQUARE_COPILOT_API_URL", "http://localhost:8000"),
             "PATH": os.environ.get("PATH", ""), "LOG_LEVEL": "WARNING"})
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = (await session.list_tools()).tools
        print("tools:", ", ".join(sorted(t.name for t in tools)))
        found = _data(await session.call_tool("search_templates", {"query": "travel diary carousel",
                                                                    "project_type": "carousel"}))
        top = found["data"]["results"][:3]
        for r in top:
            print(f"  match {r['template_id']}  {r['name']}  score={r.get('score')}")
        tid = top[0]["template_id"]
        detail = _data(await session.call_tool("get_template_details", {"template_id": tid}))
        n = detail["data"]["page_count"]
        prop = _data(await session.call_tool("propose_project_draft", {
            "name": "MCP demo draft", "template_id": tid,
            "slides": [{"title": f"Slide {i + 1}", "body": "Drafted from an MCP client"} for i in range(n)]}))
        print("proposal:", json.dumps({k: prop["data"].get(k) for k in ("approval_id", "status")}))
        early = _data(await session.call_tool("create_project_draft", {"approval_id": prop["data"]["approval_id"]}))
        print("create before approval ->", early.get("error_code"), "(expected: approval_not_granted)")
        print("Approve it in the web app's Approval centre, then call create_project_draft with the same approval_id.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
