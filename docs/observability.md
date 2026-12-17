# Observability

Three layers, from cheapest to richest.

## 1. Structured logs

JSON lines (`logging_config.py`) with timestamp, level, logger, message, request id and extra fields, after
redaction. Every response carries `x-request-id`. Prompts, model outputs, passwords and tokens are never logged.

## 2. In-app trace (always on, stored in PostgreSQL)

Every run keeps its own record, user-scoped and visible at **/runs/{id}** in the web app or
`GET /api/v1/runs/{id}/trace`:

* `workflow_events`: the full event timeline (what the user saw, replayable).
* `llm_calls`: node, task, model, prompt version, input and output tokens, estimated cost, latency, attempts,
  status.
* `tool_executions`: tool, caller (agent, web or MCP), arguments (redacted), status, attempts, latency, error.
* `workflow_runs`: status, current node, prompt versions used, total tokens and cost, retries, time to first
  event.

This is what a support engineer would open first, and it needs no external service.

## 3. OpenTelemetry spans

`observability/tracing.py` sets up the OTel SDK. Spans:

| Span | Attributes |
|---|---|
| HTTP request spans (FastAPI) | route, status |
| `agent.<node>` | run id, conversation id, node, latency |
| `llm.<task>` | provider, model, prompt version, node, tokens, attempts |
| `rag.search` | mode, doc type, query length, candidates, returned |
| `tool.<name>` | tool, caller, status, replayed |

Attribute values pass through the same redaction as logs. Exporters, by configuration:

| Setting | Destination |
|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318` | Any OTLP/HTTP backend: Jaeger, Grafana Tempo, Honeycomb |
| `LANGSMITH_API_KEY` plus `OTEL_EXPORTER_OTLP_ENDPOINT=https://api.smith.langchain.com/otel` | LangSmith, through its OpenTelemetry endpoint |
| `OTEL_CONSOLE=true` | stdout |

The endpoint is a base URL; `/v1/traces` is appended (a bug where spans were posted to the bare base URL and
rejected with 404 was found during the Jaeger demo and fixed, with a test).

### Demo: Jaeger

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318 \
  docker compose -f infra/docker-compose.yml --profile observability up --build
# send a request in the app, then open http://localhost:16686 → service ssquare-copilot-api
```

A real trace captured this way (mock model, one request that pauses for approval):

```
POST /api/v1/conversations/{conversation_id}/messages  29.8 ms
  fastapi.endpoint  24.6 ms
    agent.guard  0.1 ms
    agent.classify  10.4 ms
      llm.classify_intent  6.5 ms  {'llm.model': 'mock-deterministic-v1', 'llm.prompt_version': 'intent.v2'}
    agent.brief  8.5 ms
      llm.extract_brief  5.7 ms  {'llm.prompt_version': 'brief.v4'}
    agent.retrieve  32.0 ms
      rag.search  14.1 ms  {'rag.candidates': 35, 'rag.mode': 'hybrid'}
      llm.select_tools  18.0 ms
      rag.search  3.7 ms  {'rag.candidates': 12, 'rag.mode': 'hybrid'}
      llm.explain_templates  3.1 ms
    agent.content  8.5 ms
      llm.carousel_content  5.1 ms
    agent.design  7.4 ms
      llm.design_plan  3.9 ms
    agent.quality  5.0 ms
      llm.quality_review  2.5 ms
    agent.propose  9.8 ms
    agent.await_approval  3.4 ms
```

Note that the workflow spans are children of the HTTP request that started the run, even though the run
continues in a background task after the 202 response. A dedicated root span per run, linked to the request,
would read better in long live-model runs; it is listed in the roadmap.

## Health

`GET /health` (process up) and `GET /health/ready` (database reachable; reports the number of indexed documents, the model provider and the embedding model, and "degraded" if the catalogue index is empty) are used by the
container health check, Docker Compose and the hosting platform.
