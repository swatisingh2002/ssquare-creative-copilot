# Evaluation report: first-run-holdout

Generated 2026-12-17T08:04:23Z from commit `f6ac0ff`, dataset version `2026-12-17.1`, in 0.6 s.

Model provider: **mock** (`mock-deterministic-v1`). Embeddings: `hash-v1-384`. Adapter: `mock`. Python 3.13.18.

> These numbers measure the system around the model with the deterministic mock provider: graph routing, validation, retrieval, tools, approvals and guardrails. They are not a measurement of a live LLM's quality. Run the same suites with `LLM_PROVIDER=openai --allow-spend` for that.

## Pass/fail against thresholds

| Metric | Value | Threshold | Result |
|---|---|---|---|

## Retrieval, held-out set (written before any tuning) (10 graded queries, k=5)

Each query goes through the Brief Agent first, so this is the retrieval the workflow actually runs.

| Config | Recall@5 | Capped recall@5 | Recall@5 (ideal only) | MRR | NDCG@5 | Hit@1 | Selected template is a good fit | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|
| hybrid | 0.433 | 0.447 | 0.5 | 0.65 | 0.483 | 0.6 | 0.6 | 6.1 | 14.6 |
| hybrid_no_rerank | 0.467 | 0.48 | 0.45 | 0.461 | 0.367 | 0.3 | 0.5 | 5.8 | 6.9 |
| keyword | 0.4 | 0.413 | 0.5 | 0.6 | 0.442 | 0.5 | 0.5 | 3.1 | 4.2 |
| vector | 0.467 | 0.48 | 0.6 | 0.613 | 0.502 | 0.5 | 0.5 | 3.5 | 4.0 |

Queries with no good-fit template in the hybrid top 3:

- `h02` "Create a single post for my bakery's weekend discount" → tpl_bold_launch, tpl_product_minimal, tpl_product_showcase
- `h05` "Create a landscape banner showing my design portfolio" → tpl_city_dump, tpl_food_guide, tpl_film_story
- `h10` "Create a handwritten note post thanking my followers" → tpl_quote_strip_post, tpl_location_tag_split, tpl_editorial_photo_post

## Intent Holdout

```json
{
  "n": 10,
  "accuracy": 0.5,
  "schema_validity": 1.0,
  "per_class_accuracy": {
    "create_content": 0.667,
    "general_question": 0.333,
    "save_preference": 1.0,
    "list_projects": 1.0,
    "revise_content": 0.0,
    "unsupported": 0.0
  }
}
```

Misses:

- `{"id": "ih05", "expected": "revise_content", "got": "general_question"}`
- `{"id": "ih06", "expected": "unsupported", "got": "general_question"}`
- `{"id": "ih08", "expected": "general_question", "got": "create_content"}`
- `{"id": "ih09", "expected": "create_content", "got": "general_question"}`
- `{"id": "ih10", "expected": "general_question", "got": "create_content"}`
