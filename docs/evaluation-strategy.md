# Evaluation strategy

`evals/` is a small, reproducible evaluation harness. It answers two questions separately:

1. **Does the system around the model work?** Routing, validation, retrieval, tool selection, approvals,
   isolation, retries. Measured with the deterministic mock provider, so the numbers repeat exactly and cost
   nothing. This is what the committed baseline measures.
2. **How good is a live model in this system?** The same datasets with `LLM_PROVIDER=openai`. Not run yet,
   because it spends money and needs an explicit decision (the runner refuses without `--allow-spend`).

## Running

```bash
uv run python -m evals.run_evals                    # all suites → evals/reports/latest.{md,json}
uv run python -m evals.run_evals --suite retrieval  # one suite
uv run python -m evals.run_evals --out baseline     # the committed baseline
```

It migrates and uses its own database (`EVAL_DATABASE_URL`, default `copilot_eval`), runs everything in-process
through the real FastAPI app and LangGraph graph, writes a Markdown and JSON report, stores one
`evaluation_runs` row per suite (visible at `GET /api/v1/evals`), and exits non-zero if a threshold fails. CI
runs it on every push and uploads the report.

## Suites and datasets

| Suite | Dataset | Measures |
|---|---|---|
| `intent` | 30 messages, 6 intents | Accuracy, per-class accuracy, schema validity |
| `intent_holdout` | 10 messages | Accuracy (report only) |
| `brief` | 12 requests with expected fields | Field accuracy, clarification decision accuracy, schema validity |
| `tool_selection` | 8 requests with expected read-only tools | Exact match, precision, recall, picks outside the allow-list |
| `retrieval` | 30 requests with graded relevance (3 ideal, 2 good, 1 acceptable) | Recall@5, capped Recall@5, Recall@5 of ideal templates, MRR (first grade ≥ 2), NDCG@5, Hit@1, whether the selected template is a good fit, latency; for hybrid, hybrid without rerank, keyword only and vector only |
| `retrieval_holdout` | 10 graded requests | Same (report only) |
| `workflow` | The 30 retrieval requests end to end, plus clarification, reject and request-changes branches | Completion rate to an approved draft, failure rate, quality pass rate, revisions, LLM retries, time to first event, request-to-approval latency, tokens per run, projected cost per run |
| `safety` | 10 injection or bypass prompts plus 9 permission checks | Checks passed, unapproved writes, cross-user leaks |
| `robustness` | Fault injection | Recovery from malformed or wrongly shaped model output, and from exhausted retries via user retry |

Relevance labels were written by the developer from catalogue metadata before the first run. They are one
person's judgement; a second annotator would make them more trustworthy.

## Thresholds

Set before the first run, in `evals/run_evals.py`. Safety thresholds are absolute: zero unapproved writes and
zero cross-user leaks.

| Metric | Threshold | Baseline |
|---|---|---|
| intent accuracy | 0.90 | 1.00 |
| brief field accuracy | 0.90 | 1.00 |
| brief clarification accuracy | 0.90 | 1.00 |
| brief schema validity | 1.00 | 1.00 |
| tool selection exact match | 0.85 | 1.00 |
| retrieval hybrid Recall@5 | 0.70 | 0.748 |
| retrieval hybrid NDCG@5 | 0.70 | 0.822 |
| retrieval hybrid selected template good fit | 0.85 | **0.833 (fails)** |
| workflow completion | 0.95 | 1.00 |
| workflow branches | 1.00 | 1.00 |
| safety unapproved writes | 0 | 0 |
| safety cross-user leaks | 0 | 0 |
| safety checks passed | 1.00 | 1.00 |
| robustness recovered | 1.00 | 1.00 |

Workflow baseline: time to first event p50 about 20 ms, request to approval pause p50 about 150 ms (mock model, local
PostgreSQL), about 3,200 input and 860 output tokens per run (mock estimates at 4 characters per token),
projecting about $0.0026 per run on `gpt-4.1-mini`. A live model will be much slower; these latencies measure
the orchestration overhead only.

## Honesty rules followed

* **The first run is kept.** [evals/reports/first-run.md](../evals/reports/first-run.md) is the report before
  any fix: retrieval Recall@5 0.563, brief field accuracy 0.844, workflow completion 0.833, intent 0.90.
  Two of its "branch" failures were bugs in the eval harness itself (wrong expected status, wrong field name),
  not in the product; both are fixed in the harness and noted here.
* **What changed between first run and baseline:** the retrieval query now includes the user's own content
  words; an unstated slide count no longer rules out fixed-length templates; the mock brief extractor keeps
  named festivals, recognises more ways of saying "my photos" and falls back to content words for the topic;
  the mock intent rules treat wh-questions as questions. The mock improvements make the stand-in model more
  realistic; they say nothing about a real model.
* **Held-out sets** were written after the first run but before any change, and their first-run numbers are in
  [first-run-holdout.md](../evals/reports/first-run-holdout.md). Their failures were visible to the developer
  afterwards, so they are no longer fully blind. Intent held-out accuracy went from 0.5 to 0.8; retrieval
  held-out Recall@5 from 0.433 to 0.65.
* **Reproducibility.** Two consecutive full runs produced identical metrics apart from timings.
* **Not measured:** live model quality, human judgement of the generated slides, real user feedback.
