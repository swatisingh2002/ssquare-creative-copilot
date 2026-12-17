# ssquare Creative Copilot

An agentic AI assistant that turns a plain request ("I visited Goa with my friends, help me make a seven-slide
Instagram carousel with my photos, relaxed travel-diary feel") into a reviewed, editable **ssquare studio
project draft**, built from the studio's own template catalogue. It never creates anything until the signed-in
user approves the exact proposal.

It is a portfolio project that shows production patterns for agentic systems: a LangGraph orchestrator with
specialist agents, typed structured outputs, hybrid RAG with citations, human-in-the-loop approval bound to a
proposal hash, user-scoped memory, guardrails with adversarial tests, an MCP server, reproducible evaluations,
OpenTelemetry tracing and a containerised deployment.

```mermaid
flowchart LR
  U[User] -->|chat + SSE| W[Next.js workspace]
  W -->|same-origin /api/v1 proxy| A[FastAPI]
  A --> G[LangGraph orchestrator]
  G --> B[Brief Agent] & R[Template RAG Agent] & D[Design Agent] & C[Content Agent] & Q[Quality Agent]
  R -->|FTS + pgvector + RRF| P[(PostgreSQL + pgvector)]
  G -->|interrupt: approval| A
  A -->|approved tool call only| S[ssquare adapter: mock or API]
  M[MCP client] -->|scoped token| X[ssquare MCP server] -->|tool gateway| A
  A -. OTLP .-> J[Jaeger / LangSmith]
```

| Proposal waiting for approval | Draft created, with cited template recommendations |
|---|---|
| ![Approval](docs/images/approval.png) | ![Handoff](docs/images/handoff.png) |

## What it does

1. **Understands the request.** The Brief Agent extracts a typed `CreativeBrief` (format, slide count,
   location, occasion, styles, mood, own photos) and asks a clarifying question only when something essential
   is missing. The workflow pauses and resumes on the answer.
2. **Finds templates.** The Template RAG Agent runs hybrid retrieval over the 69 published templates of the
   existing ssquare studio (PostgreSQL full text + pgvector, fused with reciprocal rank fusion and a small
   explainable reranker) and cites the source document for every recommendation.
3. **Plans the design and writes the slides**, in parallel, within the chosen template's real fonts, palette,
   page structure and per-slot character limits.
4. **Checks quality** with deterministic checks (length limits, invented-claim patterns, contrast, fonts,
   template feasibility, injection) plus a model review, and loops back for at most two revisions.
5. **Proposes the project** and pauses. The proposal shows exactly what will be created. Approve, reject or
   request changes (a new version supersedes the old one). Saying "yes, approve" in chat does not approve.
6. **Creates the draft** through the ssquare adapter, idempotently, and hands it back to the user. With the
   mock adapter the app says plainly that the draft lives in a mock studio.

## Try it locally

Requirements: Docker. That's all.

```bash
docker compose -f infra/docker-compose.yml up --build
# open http://localhost:3000 and choose "Try it as a guest"
```

Add `--profile observability` and set `OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318` to see every agent,
model call and retrieval as spans in Jaeger at http://localhost:16686.

Without Docker (Python 3.13 with [uv](https://docs.astral.sh/uv/), Node 22 with pnpm, PostgreSQL 16 with
pgvector): see [docs/deployment.md](docs/deployment.md#local-development).

**Demo access.** "Try it as a guest" creates a private throwaway account (deleted after 24 hours). There is also
a shared demo account, `demo@ssquare.studio` / `copilot-demo-2026` (local and demo use only; set
`DEMO_USER_PASSWORD` in any deployment).

**Costs.** By default every model call goes to a deterministic mock provider and embeddings use a local hashing
embedder, so running, testing and evaluating cost nothing. `LLM_PROVIDER=openai` switches to a real model and
spends money; budgets cap it per user per day (see [guardrails](docs/guardrails.md#usage-and-cost-limits)).

## Results (measured, not estimated)

| What | Result | Where |
|---|---|---|
| Backend tests (pytest, real PostgreSQL) | 55 passed | `uv run pytest` |
| Web unit and contract tests (Vitest) | 18 passed | `pnpm test:web` |
| End-to-end (Playwright, real stack, Chrome) | 13 passed | `pnpm e2e` |
| Retrieval, 30 graded queries, hybrid | Recall@5 0.748, NDCG@5 0.822, MRR 0.877 | [baseline](evals/reports/baseline.md) |
| Retrieval, 10 held-out queries, hybrid | Recall@5 0.65, NDCG@5 0.788, MRR 0.9 | [baseline](evals/reports/baseline.md) |
| Workflow completion (30 requests to approved draft) | 30/30 | [baseline](evals/reports/baseline.md) |
| Safety checks (injection, approval bypass, isolation) | 19/19, 0 unapproved writes, 0 cross-user leaks | [baseline](evals/reports/baseline.md) |
| Thresholds met | 13 of 14 (template selection fit 0.833 vs 0.85) | [baseline](evals/reports/baseline.md) |

All model-dependent numbers were measured with the **mock** provider: they show that routing, validation,
retrieval, approvals and guardrails work, not how good a live LLM is. The first run before any fixes is kept in
[evals/reports/first-run.md](evals/reports/first-run.md). See [evaluation strategy](docs/evaluation-strategy.md).

## Repository

```
apps/web/                      Next.js 16 workspace (chat, live timeline, approval centre, drafts, memory, traces)
services/api/                  FastAPI + LangGraph API, migrations, tests
integrations/ssquare-adapter/  Studio data model, catalogue fixture, mapping, mock + HTTP adapters
integrations/mcp-server/       MCP server (official Python SDK) over the scoped tool gateway
packages/contracts/            Shared Zod schemas, validated against fixtures the API generates
evals/                         Datasets, metrics, runner, reports
infra/                         docker-compose, Postgres init
docs/                          Design docs (below)
```

## Documentation

| Topic | |
|---|---|
| [Architecture](docs/architecture.md) | Components, data model, API, sequence diagrams |
| [Agent workflows](docs/agent-workflows.md) | Graph, state, agents, pauses, retries |
| [RAG design](docs/rag-design.md) | Indexing, hybrid retrieval, reranking, citations, evaluation |
| [Memory design](docs/memory-design.md) | Conversation and preference memory, retention, controls |
| [Guardrails](docs/guardrails.md) | Auth, isolation, approvals, injection, limits, audit |
| [Evaluation strategy](docs/evaluation-strategy.md) | Datasets, metrics, thresholds, honesty rules |
| [Observability](docs/observability.md) | OpenTelemetry spans, in-app trace, Jaeger, LangSmith |
| [MCP integration](docs/mcp-integration.md) | Tools, auth, client setup, demo |
| [ssquare integration](docs/ssquare-integration.md) | Studio data model mapping and the production API contract |
| [Deployment](docs/deployment.md) | Local, Docker, cloud, migrations, rollback, troubleshooting |
| [Technical decisions](docs/technical-decisions.md) | Choices and trade-offs |
| [Known limitations](docs/known-limitations.md) | What is not done or not proven |
| [Roadmap](docs/implementation-roadmap.md) | What was built in which phase, and what is next |
| [Interview guide](docs/interview-guide.md) | How to explain the project |
| [Demo script](docs/demo-script.md) | A five-minute walkthrough |

## Source material

The template catalogue, its data model and the design tokens come read-only from the existing ssquare studio
prototype (commit `546b508`). No external templates were scraped or copied, and the Copilot never reads the
prototype's browser storage or internal mock database.
