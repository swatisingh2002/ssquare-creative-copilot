# Technical decisions

Each entry: the decision, why, and what it costs.

**1. Modular monolith, PostgreSQL for everything.** One API process holds the graph, events, tools and RAG;
PostgreSQL stores app data, LangGraph checkpoints, vectors (pgvector), full text and the audit log. Fewer moving
parts, transactions across all of it, one backup. *Cost:* horizontal scaling needs care (in-process rate limits
and SSE notifier; see limitations). Redis was not added because nothing needed it yet.

**2. LangGraph with an explicit graph, not an autonomous agent loop.** Routes are code (`route_intent`,
`route_after_quality`, …) that read typed model outputs. Predictable, testable, and every pause point is a
named node. *Cost:* less "emergent" flexibility; new capabilities need a node and an edge.

**3. Postgres checkpointer as the pause mechanism.** `interrupt()` plus `AsyncPostgresSaver` gives durable
pauses for clarification and approval, resume after restarts and "retry from the last good step" for free.
*Cost:* checkpoint tables grow; guest purge deletes their threads, but a retention job for regular users is
still to do.

**4. Typed structured outputs everywhere.** Each model call has a Pydantic schema, validation, retries with
the error as feedback and a version-tagged prompt. The UI's Zod schemas are checked against fixtures the backend
tests generate. *Cost:* schema changes touch Python, TypeScript and prompts together (that is the point).

**5. A deterministic mock model, not recorded responses.** The mock implements every task with transparent
rules and returns JSON that goes through the same validation as a real model. Tests, CI, E2E and evals cost $0
and never flake on model variance. *Cost:* it is not a language model; all quality numbers measured with it say
nothing about a live model, and the docs say so wherever numbers appear.

**6. Approval bound to a hash, and write tools that take only an approval id.** The model cannot change what
gets written after the user saw it, and no prompt can produce a write: the parameters come from the approval
row. *Cost:* each change needs a new proposal version (a feature for the user, extra rows in the database).

**7. Hybrid retrieval with RRF and a small explainable reranker.** Keyword search catches exact template
vocabulary ("photo dump", "thali"), vectors catch paraphrase, RRF needs no score calibration, and every boost is
written into `rerank_notes`. *Cost:* the reranker's weights are hand-set; the eval shows it helps ordering but
can lower recall.

**8. A hashing embedder by default.** Free, offline, deterministic, so retrieval can be tested in CI and the
numbers repeat. *Cost:* weaker semantics than a trained model; `EMBEDDING_PROVIDER=openai` is one variable away
and embeddings are stored per model so both can coexist.

**9. Same-origin proxy in Next.js instead of cross-origin API calls.** First-party `HttpOnly` cookies,
`SameSite=Lax`, no CORS for the app, streaming SSE through the proxy. *Cost:* one extra hop; the web server must
not buffer streams.

**10. Opaque sessions, not JWTs.** Instant revocation, nothing sensitive client-side, only a hash stored.
*Cost:* a database read per request (cheap at this scale).

**11. SSE, not WebSockets.** One-way progress is all the UI needs; SSE works through proxies, reconnects with
`Last-Event-ID`, and events are persisted so a replay is exact. *Cost:* user actions go through normal POSTs.

**12. MCP server as a thin client of the API's tool gateway.** One place enforces scopes, approvals and audit
for agents, the web and MCP. Tokens cannot approve. *Cost:* an extra HTTP hop for MCP calls.

**13. Adapter interface with a mock that behaves like production.** Lets the whole product run and be tested
without the real studio backend, and makes the production API contract explicit. *Cost:* the HTTP adapter is
only tested against stubs until a real API exists.

**14. Guest sessions for the public demo.** Each visitor gets a private throwaway account instead of sharing
one demo login, so visitors never see each other's data; guests are purged after 24 hours. *Cost:* a few rows
per visitor; rate-limited per IP.

**15. pnpm and uv workspaces.** Lockfiles for both ecosystems; Docker builds and CI install exactly the locked
versions. npm was dropped after a reproducible install crash in this environment.
