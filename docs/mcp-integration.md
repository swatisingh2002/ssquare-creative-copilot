# MCP integration

`integrations/mcp-server` exposes the Copilot's tools to any MCP client (Claude Desktop, Claude Code, IDE
agents) with the official MCP Python SDK. It is a thin process: it holds a user's personal access token and
forwards each call to the API's tool gateway (`POST /api/v1/tools/{name}`), where the same `ToolExecutor` that
the agents use validates, authorises, audits and executes it. The MCP server has no database access and no
business logic of its own, so there is exactly one enforcement point.

```mermaid
sequenceDiagram
  participant C as MCP client
  participant M as ssquare MCP server
  participant A as Copilot API (tool gateway)
  participant U as User (web app)
  C->>M: search_templates / get_template_details
  M->>A: POST /tools/... (Bearer ssq_pat_, scopes)
  A-->>M: results (untrusted_content: true)
  C->>M: propose_project_draft(name, template, slides)
  M->>A: creates a pending approval in the user's Approval centre
  C->>M: create_project_draft(approval_id)
  A-->>M: approval_not_granted
  U->>A: approves in the web app (tokens cannot approve)
  C->>M: create_project_draft(approval_id)
  A-->>M: draft created (idempotent on replay)
```

## Tools

| Tool | Kind | Scope | Notes |
|---|---|---|---|
| `search_templates` | read | `templates:read` | Hybrid search with filters |
| `get_template_details` | read | `templates:read` | Pages, text slots with character limits, photo slots |
| `list_user_projects` | read | `projects:read` | The token owner's drafts only |
| `get_project_details` | read | `projects:read` | Owner-scoped; others' ids return not found |
| `get_media_metadata` | read | `media:read` | Metadata only, never image bytes or signed URLs |
| `propose_project_draft` | proposal | `drafts:write` | Creates a pending approval for the user; writes nothing |
| `create_project_draft` | write | `drafts:write` | Takes only `approval_id`; runs exactly the approved parameters, once |
| `update_project_draft` | write | `drafts:write` | Same rules; only Copilot-created drafts |

There are no delete tools. Tool annotations mark read tools `readOnlyHint` and writes `idempotentHint`.
Results from tools are labelled untrusted so a client model treats them as data.

## Connecting a client

1. In the web app, open **Settings → API tokens**, create a token with the scopes you want, copy it (it is
   shown once).
2. Configure the client to start the server over stdio. Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "ssquare-copilot": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/ssquare-creative-copilot", "ssquare-mcp"],
      "env": {
        "SSQUARE_COPILOT_API_URL": "http://localhost:8000",
        "SSQUARE_COPILOT_TOKEN": "ssq_pat_..."
      }
    }
  }
}
```

For a remote client, run it over Streamable HTTP instead: `MCP_TRANSPORT=streamable-http MCP_HOST=127.0.0.1
MCP_PORT=8765 uv run ssquare-mcp`, behind TLS if it leaves the machine.

## Demonstrated

* `services/api/tests/test_mcp_workflow.py` drives the real API through an in-process MCP client: lists tools
  (no delete), searches, reads details, proposes, is refused before approval, the user approves through the
  web API, creates, replays idempotently, lists the new draft, and rejects an injection-shaped argument.
* `integrations/mcp-server/scripts/demo_stdio.py` launches the server as a real stdio subprocess, as a desktop
  client would. Output from a run against the local API:

```
tools: create_project_draft, get_media_metadata, get_project_details, get_template_details, list_user_projects,
       propose_project_draft, search_templates, update_project_draft
  match tpl_travel_diary  Travel diary carousel  score=0.04649
  match tpl_swipe_travel_panorama  Travel panorama carousel  score=0.04608
  match tpl_place_dump_manali  Mountain place-name dump carousel  score=0.04479
proposal: {"approval_id": "6e677628-…", "status": "pending"}
create before approval -> approval_not_granted (expected: approval_not_granted)
```

Not yet tried with a desktop client such as Claude Desktop; the stdio transport it uses is the one exercised
above.
