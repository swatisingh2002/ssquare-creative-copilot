# Implementation roadmap

## Built (with the commit that delivered it)

| Phase | What | Commit |
|---|---|---|
| 0–1 | Repository, uv and pnpm workspaces, catalogue export from the studio (69 published templates), adapter models, mapping, mock and HTTP adapters | `95f99df` |
| 2–4 | Database schema and migrations, auth, sessions, conversations, LangGraph orchestrator and five agents, structured outputs, tools, approvals, SSE events | `95f99df` |
| 5–6 | Hybrid RAG with citations, versioned idempotent indexing, memory | `95f99df` |
| 7 | Guardrails, limits, redaction, audit; backend tests incl. adversarial | `5426d42` |
| 8–9 | Web workspace, live timeline, approval centre, drafts, history, memory, traces; Vitest; Playwright E2E | `0d39295` |
| 10 | MCP server (official SDK) over the tool gateway | `f6ac0ff` |
| 11 | Evaluation framework, datasets, baseline; fixes found by the evals | `38724cb`, `d44f0e9` |
| 12 (part) | Docker images, compose stack, Jaeger tracing, CI workflow; OTLP fix | `a9a4dd2` |
| 12 (part) | Guest sessions for a public demo, Render blueprint | `2cbb5d8` |
| 13–14 | Documentation | this commit range |

## Next, in priority order

1. **Public deployment** (Neon + Render, mock model): accounts needed; guide ready.
2. **Push to GitHub and let CI run** for the first time; fix whatever a clean runner finds.
3. **Live-model evaluation** with a capped budget: run every suite with `LLM_PROVIDER=openai`
   (`gpt-4.1-mini`) and `EMBEDDING_PROVIDER=openai`, compare to the mock baseline, decide the default model on
   measured quality per dollar.
4. **Retrieval:** with real embeddings, retune or drop the reranker based on held-out NDCG; add a second
   annotator for the labels.
5. **Multi-replica readiness:** Postgres `LISTEN/NOTIFY` for events, a shared rate limiter, a job queue for
   runs, checkpoint retention.
6. **A root span per workflow run**, linked to the request that started it.
7. **Real studio integration:** implement the proposed `/api/v1` contract in the studio backend with OAuth
   delegated tokens; run the adapter's tests against it.
8. **Human evaluation** of generated briefs and slides on a small sample, with a simple rubric.
9. Mobile layout and an accessibility pass.
