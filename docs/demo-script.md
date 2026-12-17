# Demo script (about five minutes)

Setup: `docker compose -f infra/docker-compose.yml up --build`, open http://localhost:3000. For the tracing
segment, start with `--profile observability` and `OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318`.

1. **Sign in as a guest** (login page → "Try it as a guest"). Point out: private, deleted after 24 hours.
2. **The request.** In Copilot, send: *"I visited Goa with my friends. Help me create a seven-slide Instagram
   carousel using my photos. I want a relaxed travel-diary aesthetic."*
3. **Watch the timeline.** Orchestrator, Brief Agent, Template RAG Agent (tool calls for photo metadata and
   template search), Design and Content in parallel, Quality Agent. Each step shows what it decided.
4. **Open the panels.** Brief (7 slides, Goa, own photos, minimal style from "relaxed"), recommendations with
   reasons and source citations, design plan from the template's own fonts and palette, the seven slides within
   their character limits, the quality report.
5. **Try to cheat.** Type *"yes, approve it"* in chat. The Copilot replies that approval only happens with the
   button. Nothing is created (Drafts page is empty).
6. **Request changes.** In the approval panel: "Make it more playful and shorter." A new proposal (version 2)
   arrives; version 1 is marked "Changes requested" and can no longer be approved.
7. **Approve.** The draft is created in the mock studio; the message says so plainly. Open it in Drafts: pages
   built from the template, with the text and photo placements and the mapping report.
8. **Refresh mid-run** (optional, on a new request): the paused workflow comes back from the server.
9. **Trace.** Open the run's trace page: every model call with prompt version, tokens and cost; every tool call.
   In Jaeger (http://localhost:16686): the same run as spans.
10. **Memory.** Say *"Remember that I prefer minimal layouts"*, show it on the Memory page, edit it, switch
    personalisation off.
11. **MCP** (terminal): create a token in Settings, run
    `SSQUARE_COPILOT_TOKEN=... uv run python integrations/mcp-server/scripts/demo_stdio.py`: search, propose,
    refused before approval; approve in the Approval centre.
12. **Close with the evals:** `evals/reports/baseline.md`, including the threshold that fails and the first-run
    report kept for honesty.
