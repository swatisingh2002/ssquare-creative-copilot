# Known limitations

Stated plainly, so nobody has to discover them.

## Not proven yet

* **No live model has been evaluated.** Every model-dependent number (intent, brief, tool selection, slide
  content, quality loop) was measured with the deterministic mock. The OpenAI provider is implemented and
  unit-tested through the same validation path, but has not been run against the eval datasets because that
  spends money and needs a decision.
* **The real ssquare studio API does not exist yet.** `SSquareAPIAdapter` implements the proposed contract and
  is tested against stubs only. Drafts are created in the mock studio and labelled as such.
* **Not deployed to the cloud yet.** Docker images and the compose stack are verified locally; `render.yaml` and
  the deployment guide are ready, but no public URL exists until hosting accounts are set up.
* **CI has not run on GitHub yet.** The workflow file is written and each of its steps was run locally, but the
  repository has not been pushed.
* **MCP with a desktop client** (Claude Desktop, IDEs) is untested; the same stdio transport is exercised by a
  real subprocess demo.

## Quality

* Retrieval misses the 0.85 target for "selected template is a good fit" (0.833 on the main set). The hashing
  embedder is not semantic; a real embedding model is the next experiment.
* Relevance labels and expected outputs were written by one person (the developer). No inter-annotator check.
* The mock content writer produces generic, safe copy. It shows the pipeline (limits, claims, revisions), not
  good writing.
* The quality agent's "invented claims" check is a regular-expression heuristic (prices, ratings, superlatives);
  it will miss subtler fabrications.
* Prompt-injection detection is pattern-based and will miss phrasings. The approval design limits the damage
  (zero unapproved writes in all tests), but a missed injection could still distort a proposal's text, which the
  user then sees before approving.

## Scaling and operations

* Rate limits, the SSE notifier and the "active runs" count are in-process. With more than one API replica they
  become per-replica; Postgres `LISTEN/NOTIFY` (events) and a shared limiter (Postgres or Redis) would fix it.
  Events are persisted, so a client on another replica still gets them by polling history.
* Background runs live in the API process. A restart fails in-flight runs (they can be retried from their last
  checkpoint); a job queue would make them survive.
* LangGraph checkpoints of regular users are never pruned (guests are). Needs a retention job.
* Workflow spans hang off the HTTP request that started the run rather than a dedicated root span.
* Free hosting tiers sleep when idle; the first request after a pause is slow.
* `Retry-After` from the studio API is not honoured yet (retries use fixed backoff).

## Product scope

* Instagram-style carousels, posts, stories and collages only. No video, no scheduling or publishing.
* The Copilot reads media **metadata** (filenames, tags) from the adapter; it does not look at photo contents.
* English only.
* The web app has been checked at desktop widths (1440 px) and with automated E2E in Chrome only; mobile layout
  and cross-browser behaviour are not tested. No formal accessibility audit has been done, beyond labelled
  controls used by the tests.
