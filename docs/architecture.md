# Architecture

A modular monolith: one API process (FastAPI + LangGraph), one web app (Next.js), one PostgreSQL database with
pgvector, and two thin integration packages. No queues, no microservices, no Redis: at portfolio scale PostgreSQL
carries the checkpoints, events, vectors and audit log, and every piece can be replaced behind an interface later.

## Components

```mermaid
flowchart TB
  subgraph Browser
    UI[Next.js workspace<br/>chat, timeline, approval centre,<br/>drafts, history, memory, traces]
  end
  subgraph Web["apps/web (Node)"]
    PX["/api/v1/* same-origin streaming proxy"]
  end
  subgraph API["services/api (Python)"]
    R[FastAPI routers<br/>auth, conversations, runs, approvals,<br/>memory, tools gateway, catalogue]
    MW[Middleware: request id, body limit,<br/>security headers, error envelope]
    RUN[WorkflowRunner<br/>start, resume, retry, recover]
    G[LangGraph StateGraph]
    BUS[EventBus<br/>persist + notify SSE]
    EX[ToolExecutor<br/>validate, authorise, approve,<br/>idempotency, retry, audit]
    RAG[HybridRetriever]
    LLM[LLMClient<br/>structured output, retries, usage]
  end
  subgraph Integrations
    AD[ssquare-adapter<br/>Mock or SSquareAPIAdapter]
    MCP[ssquare MCP server]
  end
  DB[(PostgreSQL 16 + pgvector<br/>app tables, checkpoints, vectors, audit)]
  UI --> PX --> R
  R --> RUN --> G
  G --> LLM & RAG & EX & BUS
  EX --> AD
  RAG --> DB
  BUS --> DB
  G -. checkpoints .-> DB
  MCP -->|Bearer ssq_pat_| R
```

**Why a same-origin proxy?** The browser only ever talks to the web origin, so the session cookie is
first-party, `SameSite=Lax`, `HttpOnly`, and CORS is not needed for the app itself. The proxy streams responses
(SSE included), forwards an allow-list of headers and passes `Set-Cookie` through.

## Request lifecycle: from message to draft

```mermaid
sequenceDiagram
  autonumber
  participant U as User (browser)
  participant API as FastAPI
  participant RUN as WorkflowRunner
  participant G as LangGraph
  participant DB as PostgreSQL
  participant AD as ssquare adapter
  U->>API: POST /conversations/{id}/messages
  API->>API: auth, CSRF, rate limit, budget, concurrency, input guard
  API->>RUN: start(run)
  API-->>U: 202 {message, run}
  U->>API: GET /runs/{id}/events (SSE)
  RUN->>G: ainvoke(state, thread_id=run_id)
  G->>DB: checkpoint after every node
  G-->>U: agent_started / agent_progress / tool_* events
  G->>G: interrupt(approval)
  G-->>U: approval_required, workflow_paused
  U->>API: POST /approvals/{id}/decision {approve, proposal_version}
  API->>DB: verify owner, version, hash, expiry, mark approved
  API->>RUN: resume(Command(resume=decision))
  RUN->>G: continue from checkpoint
  G->>AD: create_project_draft (approval_id, idempotency key)
  AD-->>G: project draft
  G-->>U: workflow_completed (draft link)
```

## Data model

| Table | Purpose | Notes |
|---|---|---|
| `users` | Accounts (Argon2id), personalisation flag, memory retention | Guests: `*@guest.ssquare.invalid`, purged after 24 h |
| `auth_sessions` | Opaque session tokens, SHA-256 stored | Revocable, expiring |
| `api_tokens` | Personal access tokens for MCP clients, with scopes | Token shown once; hash stored |
| `conversations`, `messages` | Chat history | `messages` FK on `(conversation_id, user_id)` so a row can never cross users |
| `workflow_runs` | One graph run per user message | Status, current node, safe state snapshot, tokens, cost, prompt versions |
| `workflow_events` | Versioned SSE events, `seq` per run | Replay with `Last-Event-ID` |
| `approvals` | Proposed actions | Unique `(run, version)`; partial unique index: one pending per run; `proposal_hash` |
| `tool_executions` | Every tool call, args, status, attempts | Partial unique index on idempotency key |
| `user_memories` | Explicit preferences | Category check, source check (`explicit`, `confirmed_suggestion`), expiry |
| `template_documents` | Indexed catalogue and guideline chunks | Generated `tsvector` + GIN; `content_hash` for idempotent indexing |
| `template_embeddings` | `vector(384)` per chunk per embedding model | HNSW, cosine |
| `llm_calls` | Every model call: task, prompt version, tokens, cost, latency, attempts | Never stores prompts or outputs |
| `audit_events` | Security-relevant actions | Redacted details |
| `mock_studio_projects` | The mock studio's project store | Only used by `MockSSquareAdapter` |
| `evaluation_runs` | Eval suite results | Written by `evals/run_evals.py` |
| `checkpoint*` | LangGraph checkpoints | Created by `AsyncPostgresSaver.setup()` |

Migrations: Alembic (`services/api/migrations`), run on container start under a PostgreSQL advisory lock.
`alembic check` in CI proves the models and migrations match.

## API

All routes are under `/api/v1`, return JSON, and report errors as `{"error": {"code", "message"}}`.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/register`, `POST /auth/login`, `POST /auth/guest`, `POST /auth/logout`, `GET/PATCH /me`, `GET /me/usage` |
| Conversations | `GET/POST /conversations`, `GET/DELETE /conversations/{id}`, `GET/POST /conversations/{id}/messages`, `GET /conversations/{id}/runs` |
| Runs | `GET /runs`, `GET /runs/{id}`, `GET /runs/{id}/events` (SSE), `GET /runs/{id}/events/history`, `POST /runs/{id}/input`, `POST /runs/{id}/retry`, `GET /runs/{id}/trace` |
| Approvals | `GET /approvals`, `GET /approvals/{id}`, `POST /approvals/{id}/decision`, `POST /approvals/{id}/reissue` |
| Memory | `GET/PUT/DELETE /memories`, `DELETE /memories/{id}` |
| Catalogue and drafts | `GET /templates`, `GET /templates/{id}`, `GET /projects`, `GET /projects/{id}` |
| Tools (MCP gateway) | `GET /tools`, `POST /tools/{name}` |
| Tokens | `GET/POST /tokens`, `DELETE /tokens/{id}` |
| Ops | `GET /health`, `GET /health/ready`, `GET /audit`, `GET /evals` |

Example: start a workflow and approve it.

```bash
curl -c jar -H 'content-type: application/json' -H 'x-requested-with: ssquare-copilot' \
  -d '{"email":"demo@ssquare.studio","password":"copilot-demo-2026"}' localhost:8000/api/v1/auth/login
CID=$(curl -s -b jar -H 'content-type: application/json' -H 'x-requested-with: ssquare-copilot' \
  -d '{}' localhost:8000/api/v1/conversations | jq -r .id)
curl -s -b jar -H 'content-type: application/json' -H 'x-requested-with: ssquare-copilot' \
  -d '{"content":"Make a 3 slide minimal carousel about my Jaipur trip"}' \
  localhost:8000/api/v1/conversations/$CID/messages            # 202 {message, run}
curl -N -b jar localhost:8000/api/v1/runs/$RUN/events            # SSE until paused
curl -s -b jar 'localhost:8000/api/v1/approvals?status=pending'  # approval_id, proposal_version
curl -s -b jar -H 'content-type: application/json' -H 'x-requested-with: ssquare-copilot' \
  -d '{"decision":"approve","proposal_version":1}' localhost:8000/api/v1/approvals/$APPROVAL/decision
```

### Events (SSE, schema v1)

`workflow_started`, `agent_started`, `agent_progress` (with optional typed `output`), `tool_requested`,
`tool_completed`, `approval_required`, `workflow_paused`, `workflow_resumed`, `workflow_completed`,
`workflow_failed`. Each event has `id = "<run_id>:<seq>"`, `v`, `seq`, `type`, `at`, `data`. The stream sends
heartbeats, ends with `event: end` when the run is paused or finished, and replays from `Last-Event-ID`. The
same shapes are defined in Zod (`packages/contracts`) and checked against fixtures generated by the backend
tests, so the two sides cannot drift silently.

## Frontend

Next.js 16 (App Router, React 19, Tailwind 4) with the studio's own design tokens. Server state comes from the
API; the run timeline is an idempotent reducer over events (duplicates and replays are harmless), and the SSE
client validates every event with Zod and reconnects with backoff. Pages: dashboard, Copilot workspace
(conversation list, chat with live agent timeline, brief, recommendations with citations, design, slides,
quality report, approval panel), approval centre, drafts, history, memory, settings (API tokens) and a per-run
trace view.

## Configuration

Everything is set by environment variables (`services/api/src/copilot_api/config.py`, `.env.example`). Production
mode refuses to start without a random session secret of at least 32 characters, secure cookies and explicit
CORS origins, and the `openai` provider refuses to start without a key.
