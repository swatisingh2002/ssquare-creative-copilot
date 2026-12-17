# Interview guide

How to explain the project in two minutes, then go deep where the interviewer wants.

## The two-minute version

"ssquare Creative Copilot turns a plain request, like 'make a seven-slide carousel of my Goa trip with my
photos', into an editable project in our design studio, built from the studio's real templates. It's a
LangGraph workflow: a Brief Agent turns the request into a typed brief and asks a question only if something
essential is missing; a RAG agent does hybrid search over the template catalogue with citations; design and
content agents work in parallel inside the template's real constraints, like per-slot character limits; a
quality agent checks it and can send it back twice. Then it stops and shows the user exactly what it will
create. Nothing is written until they approve that exact version. The approval is bound to a hash of the
parameters and the write tool only accepts the approval id, so no prompt, not even a prompt injection, can
produce a write. Everything streams live over SSE, it survives refreshes and restarts because state is
checkpointed in Postgres, and there's an MCP server so other AI tools can use the same tools under the same
rules. I built an eval harness with graded retrieval data, safety checks and fault injection, kept the first
failing run on record, and fixed what it found."

## Likely questions

**Why LangGraph and not a single agent with tools?** I wanted the routes to be code I can test: which step
runs next depends on typed outputs, loops are bounded, pauses are named nodes. The checkpointer gives durable
human-in-the-loop pauses and resumable retries for free.

**How do you stop the model from creating things on its own?** Three layers. The model can only return JSON
that matches a schema; it never calls write tools directly. The write tool takes only an approval id, and the
parameters come from the approval row, whose hash the executor re-checks. And approvals only come from a signed-in
user's decision endpoint, with the proposal version; chat text and API tokens can't approve. The evals assert
zero unapproved writes across injection prompts.

**How does retrieval work, and how do you know it's good?** Postgres full text and pgvector in parallel,
fused with reciprocal rank fusion, plus a small reranker for format, style and page feasibility. I measured it
on 30 graded queries and 10 held-out ones: hybrid gets NDCG@5 0.82 on the main set. I also report what didn't
work: the reranker costs some recall, and template selection is just under my 0.85 target, with a hashing
embedder. The next step is a real embedding model on the same datasets.

**Why a mock model?** So tests, CI and evals are free, deterministic and never flaky. It goes through the
exact same validation and retry path as a real model. I'm careful to say its numbers measure the system, not
model quality; live-model evaluation is the next step, with a budget.

**What happens if the model returns garbage?** Validation fails, the client retries with the error as
feedback, every attempt is logged with tokens and cost. If it still fails, the run fails visibly and the user
can retry from the last checkpoint. The eval injects malformed and wrongly shaped outputs to prove it.

**Multi-tenancy?** Identity only from the session or token, never from the request. Every query filters by the
user, composite foreign keys tie child rows to their owner, and cross-user access returns 404. Public demo
visitors each get a private guest account that's deleted after a day.

**What would you change for production scale?** Move the in-process rate limiter and event notifier to
Postgres `LISTEN/NOTIFY` or Redis, put runs on a job queue, prune checkpoints, and add a root span per run. The
design keeps these behind small interfaces.

**What was hard?** Panoramic templates whose photos span pages can't be cut or extended, so retrieval,
selection and the page mapping all have to respect the exact page count. The evals caught that an unstated
slide count was silently ruling those templates out; now an unstated count follows the template.

## Numbers to remember

55 backend tests, 18 Vitest, 13 Playwright E2E, all passing. Retrieval NDCG@5 0.822 (hybrid). 30/30 workflows to
an approved draft. 19/19 safety checks, 0 unapproved writes. About $0.0026 projected per run on gpt-4.1-mini
(estimated tokens).
