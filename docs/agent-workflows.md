# Agent workflows

One LangGraph `StateGraph` (`services/api/src/copilot_api/agents/graph.py`) orchestrates everything. The
orchestrator is the graph itself: explicit nodes, explicit conditional edges, typed state, a Postgres
checkpointer. There is no free-running "agent loop" deciding what to do next; models fill in typed outputs at
fixed points, and code decides the route from those outputs.

```mermaid
flowchart TD
  START((start)) --> guard
  guard --> classify
  classify -->|create / revise| brief
  classify -->|list projects| list_projects
  classify -->|save preference| save_preference
  classify -->|question| answer
  classify -->|unsupported or blocked| refuse
  brief -->|essential info missing, < 2 rounds| clarify
  clarify -.->|interrupt: questions| clarify
  clarify --> brief
  brief -->|still missing after 2 rounds| answer
  brief --> retrieve
  retrieve --> design
  retrieve --> content
  design --> quality
  content --> quality
  quality -->|errors fixable by content, < 2 revisions| content
  quality -->|errors not fixable| answer
  quality -->|passed| propose
  propose --> await_approval
  await_approval -.->|interrupt: approval| await_approval
  await_approval -->|approve| execute
  await_approval -->|request changes| brief
  await_approval -->|expired, reissued| propose
  await_approval -->|reject| rejected
  execute --> handoff
  handoff & rejected & answer & refuse & list_projects & save_preference --> END((end))
```

## State

`CopilotState` (`agents/state.py`) is a `TypedDict` of JSON-serialisable values, so every checkpoint can be
stored and inspected. Each agent validates what it reads and writes with the Pydantic models in
`schemas/creative.py`: `IntentClassification`, `CreativeBrief`, `TemplateRecommendations`, `DesignPlan`,
`CarouselPlan` / `SlideContent`, `QualityReport`, `ProposedAction`, `ApprovalRequest`, `ApprovalDecision`.
Only a safe subset of the state is copied into `workflow_runs.state_snapshot` for the UI.

## Agents

| Node | Agent | Does | Model task (prompt version) |
|---|---|---|---|
| `guard` | Guardrails | Normalises input, flags injection patterns, blocks if needed | none |
| `classify` | Orchestrator | Intent: create, revise, list projects, save preference, question, unsupported | `classify_intent` (intent.v2) |
| `brief` | Brief Agent | `CreativeBrief`, assumptions, essential missing info, memory personalisation | `extract_brief` (brief.v4) |
| `clarify` | Orchestrator | Pauses with the questions; resumes with the answers | none (interrupt) |
| `retrieve` | Template RAG Agent | Hybrid search, read-only tool plan, explanations, selects a feasible template | `select_tools` (tools.v1), `explain_templates` (rag-explain.v2) |
| `design` | Design Agent | Palette, fonts and layout per page, within the template | `design_plan` (design.v2) |
| `content` | Content Agent | Slide-by-slide titles, bodies, alt text, caption, hashtags within per-slot limits | `carousel_content` (content.v3) |
| `quality` | Quality Agent | Deterministic checks plus a model review into a `QualityReport` | `quality_review` (quality.v2) |
| `propose` | Orchestrator | Builds the `ProposedAction`, the approval row and its hash | none |
| `await_approval` | Orchestrator | Pauses; on resume revalidates the decision against the database | none (interrupt) |
| `execute` | Orchestrator | Rebuilds the user's permissions, runs `create_project_draft` through the tool executor | none |
| `handoff` | Orchestrator | Writes the result message, suggests preferences to remember (never saves them itself) | none |

**Concurrency.** Design and content only depend on the brief and the selected template, so they run as
parallel branches and join at `quality`. Inside `retrieve`, template search and the tool plan run concurrently
with `asyncio.gather`.

**Bounded loops.** Clarification at most twice, quality revisions at most twice (`MAX_QUALITY_REVISIONS`),
retries of a failed run at most three times. Every node runs under a timeout (`NODE_TIMEOUT_S`), every model
call under `LLM_TIMEOUT_S`, every tool under `TOOL_TIMEOUT_S`.

## Structured outputs and retries

`LLMClient.structured(task, Schema, payload)` asks the provider for JSON, validates it with the Pydantic schema,
and on failure retries with the validation error as feedback (up to `LLM_MAX_RETRIES`). Every attempt is
recorded in `llm_calls` with the prompt version, tokens, estimated cost and latency. If all attempts fail, the
node raises, the run is marked `failed` with a user-safe message, and the user can press **Retry**, which
resumes from the last checkpoint rather than starting again. The eval suite injects malformed outputs to prove
this path works (see [evaluation strategy](evaluation-strategy.md)).

## Pausing and resuming

LangGraph's `interrupt()` stops the graph and stores the checkpoint (`thread_id` is the run id). The run is
marked `awaiting_input` (clarification) or `awaiting_approval`, and the stream emits `workflow_paused` then
ends. Resuming goes through dedicated endpoints only:

* `POST /runs/{id}/input` with answers to the clarifying questions.
* `POST /approvals/{id}/decision` with `approve`, `reject` or `request_changes` and the proposal version.
  A change request may switch template with `selected_template_id`, but only to one of the templates that
  proposal recommended; any other id is refused with 422 `template_not_offered` and the proposal stays pending.
* A chat message while a proposal is pending is treated as a change request (a new proposal version), except
  approval words ("yes", "approve it"), which are ignored with a visible note and an audit record.

Approval is never inferred from model output or chat text. On resume, `await_approval` re-reads the approval
row and checks owner, status, version, hash and expiry; `execute` rebuilds the principal from the database, so
a user whose access changed while the run was paused cannot have the write executed.

## Restart recovery

On startup, runs left in `running` by a crashed process are marked `failed` with "interrupted by a restart" and
can be retried from their last checkpoint. Paused runs need nothing: their checkpoint is in PostgreSQL.

## Revisions and versions

`request_changes` sends the note back to the Brief Agent as a change request, and the graph re-runs retrieve,
design, content and quality to produce proposal version N+1. The previous approval becomes
`changes_requested`; approving it later returns `409 stale_proposal`. Only one approval per run can be pending
(enforced by a partial unique index).
