# RAG design

The Template RAG Agent recommends templates from the **existing ssquare studio catalogue** and grounds the
Copilot's design advice in a short creative-guidelines document. Everything it recommends can be traced to a
stored source document.

## Sources

| Source | Documents | Origin |
|---|---|---|
| `studio_catalogue` | 69 published templates, 2 chunks each | `integrations/ssquare-adapter/.../fixtures/studio_catalogue.json`, exported read-only from the studio prototype (commit `546b508`) by running the studio's own seed functions |
| `copilot_guidelines` | 12 sections | `rag/data/creative_guidelines.md`, written for this project |

Only these two sources are allowed (`ALLOWED_SOURCES`). Nothing is scraped. The fixture carries a
`fixture_version` and a content hash; the catalogue version is stored on every document.

## Indexing

```mermaid
flowchart LR
  F[Catalogue fixture] --> N[normalise.py<br/>template → text chunks + metadata]
  GL[Guidelines .md] --> N
  N --> S[injection scan<br/>flags stored in meta]
  S --> H{content hash<br/>changed?}
  H -->|no| skip[skip]
  H -->|yes| U[upsert template_documents<br/>new version, old inactive]
  U --> E[embed chunks<br/>template_embeddings per model]
```

* **Normalisation.** Each template becomes a main chunk (name, category, style, project type, aspect, pages,
  text and photo slots, features such as panoramic spans or vector stickers, tags, intended use cases) and a
  page-structure chunk. Guidelines are split by heading.
* **Metadata** is stored in columns (`category`, `style`, `project_type`, `aspect`, `page_count`, `tags`) for
  filtering, and in `meta` (popularity, thumbnail, intended uses, `has_spans`, injection flags).
* **Idempotent and versioned.** A document is re-written only when its content hash changes; the previous
  version is deactivated, never edited in place. Documents missing from a new export are deactivated.
  Embeddings are keyed by `(document, embedding_model)`, so switching models re-embeds without deleting the
  old vectors. Indexing runs on startup (`INDEX_ON_STARTUP`) or with `copilot-api index`.
* **Quarantine.** Any document whose text matches an injection pattern keeps its flags in `meta` and is
  excluded from every query, so it can never reach a prompt.

## Embeddings

| Provider | Model id | Dimensions | Cost |
|---|---|---|---|
| `hash` (default) | `hash-v1-384` | 384 | Free, deterministic, offline |
| `openai` | `text-embedding-3-small` | 384 (requested `dimensions`) | $0.02 per 1M tokens (checked 2026-12-17) |

The hashing embedder (blake2b feature hashing over stemmed tokens, bigrams and a small synonym table) is a
deliberate stand-in: tests, CI and evals run without any paid API, and its retrieval quality is measured,
not assumed. It is not a semantic model; see [known limitations](known-limitations.md).

## Retrieval

`HybridRetriever.search` (`rag/retriever.py`):

1. **Query.** Built from the brief (topic, occasion, location, styles, mood, format) **plus the user's own
   content words** from the request and clarification answers. Adding the user's words was a fix found by the
   evals: a lossy brief alone missed specific requests such as "monthly recap" or "customer review".
2. **Filters.** Story requests are restricted to `design` templates with a 9:16 aspect; posts to `design`;
   collages to `collage` or `design`. Style is a soft preference (reranked), not a filter.
3. **Keyword search.** PostgreSQL `to_tsquery` over OR-ed lexemes, ranked with `ts_rank_cd` on a generated
   `tsvector` (GIN index). Top 30.
4. **Vector search.** Cosine distance on pgvector (HNSW), best chunk per document. Top 30.
5. **Fusion.** Reciprocal rank fusion, `k = 60`.
6. **Rerank.** Small explainable boosts, each recorded in `rerank_notes`: format match, style match, page
   feasibility (panoramic templates cannot change length when the user stated a slide count), popularity.
7. **Selection.** The first candidate that is feasible for the requested format and length. When the user did
   not state a slide count, the plan follows the chosen template's page count rather than an invented number.

Every recommendation carries `sources: ["template_documents/<id>"]`, the matched terms and reasons, and the
UI shows them. Guideline retrieval runs the same pipeline with `doc_type = guideline` and no reranking.

## Evaluation

30 graded queries (relevance 3 = ideal, 2 = good fit, 1 = acceptable) plus 10 held-out queries written before
any tuning. Each query goes through the Brief Agent first, so the eval measures the retrieval the workflow
actually runs. Baseline (mock brief extraction, hashing embedder):

| Config | Recall@5 | NDCG@5 | MRR | Selected template is a good fit |
|---|---|---|---|---|
| hybrid (shipped) | 0.748 | 0.822 | 0.877 | 0.833 |
| hybrid, no rerank | 0.779 | 0.800 | 0.872 | 0.833 |
| keyword only | 0.764 | 0.799 | 0.848 | 0.800 |
| vector only | 0.759 | 0.810 | 0.874 | 0.833 |
| hybrid, held-out | 0.650 | 0.788 | 0.900 | 0.900 |

What this shows, honestly: hybrid has the best NDCG and selection fit on the main set, but the margins over
keyword-only or vector-only are small with a hashing embedder, and the reranker trades a little recall for
better ordering of the top results (on the held-out set it lowers Recall@5 from 0.683 to 0.65). The template
selection threshold (0.85) is not met. The next improvement is a real embedding model, measured with
`EMBEDDING_PROVIDER=openai` on the same datasets, before tuning the reranker further. Full report:
[evals/reports/baseline.md](../evals/reports/baseline.md).
