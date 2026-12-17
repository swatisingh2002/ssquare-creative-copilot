# ssquare studio integration

The Copilot plans; ssquare studio stores and edits. They meet at one interface, `SSquareAdapter`
(`integrations/ssquare-adapter/src/ssquare_adapter/base.py`), with two implementations that pass the same
tests.

| Method | Purpose |
|---|---|
| `info()` | Adapter name, whether it is a mock, catalogue version |
| `search_templates(query)`, `get_template(id)` | Catalogue |
| `list_projects(ctx)`, `get_project(ctx, id)` | The user's projects (owner-scoped) |
| `search_media(ctx, text)` | The user's media **metadata** |
| `create_project_draft(ctx, request, idempotency_key)` | Create a draft from an approved plan |
| `update_project_draft(ctx, id, patch, idempotency_key, expected_revision)` | Update a Copilot-created draft |

No delete method exists. `ctx` (`UserContext`) carries the studio user id and, for the real API, a delegated
access token that is excluded from serialisation and `repr`.

## The two adapters

**`MockSSquareAdapter` (default).** Uses the exported catalogue fixture and a project store in PostgreSQL
(`mock_studio_projects`). Behaves like the real service where it matters: owner-scoped not-found, forbidden
for other users' assets, idempotent create (`mock_prj_` id derived from owner and key; a different request
with the same key is a conflict), updates only to Copilot-created drafts with a revision check. Every result
carries `is_mock: true`, and the UI and the handoff message say the draft lives in a mock studio. The Copilot
never claims a real project was created.

**`SSquareAPIAdapter`.** An HTTP client for the production contract below. HTTPS is required (except
localhost), every call sends `Authorization: Bearer <delegated token>`, writes send `Idempotency-Key` and
updates send `If-Match`, and HTTP statuses map to typed errors (`NotFound`, `Forbidden`, `Conflict`,
`InvalidRequest`, retryable `Unavailable`). It is covered by tests against a stub transport; no real ssquare
API exists yet to run it against.

## Source of truth for templates

The studio prototype (read-only, commit `546b508`) seeds its templates in TypeScript. The exporter
(`scripts/export-studio-catalogue.ts`) runs those seed functions with `tsx`, and `scripts/build_fixture.py` keeps
published templates only and derives what the Copilot needs: aspect, per-page editable text slots with a
character limit, image slots, intended use cases and design characteristics. The fixture includes each
template's full `ProjectDocument`. The Copilot never reads the prototype's `localStorage` or its internal
mock database.

## Data model: ProjectDocument v2

`models.py` mirrors the studio's schema strictly (Pydantic, extra fields forbidden): canvas, pages, layers
(text, image, shape, sticker), spans for panoramic images, metadata. A validator rejects values that look like
URLs, `data:` or `blob:` URIs, bearer tokens or `token=` strings anywhere in the document, and duplicate page
ids. A project JSON therefore cannot carry binaries, tokens or signed URLs; media are referenced by asset id.

## Mapping an approved plan to a draft

`mapping.py`:

* **Page plan.** One slide uses the first page. N slides use the first page as the cover, the last page as
  the closing slide (when the template has three or more pages), and cycle through the middle pages.
  Templates with panoramic spans keep their exact page sequence and require the slide count to equal their
  page count (they cannot be cut or extended); retrieval and selection respect this.
* **Cloning.** Pages are deep-copied with deterministic new ids (`<id>_c<n>`); nothing outside the declared
  slots changes.
* **Text.** Title, body and kicker go into slots by role (name hints first, then size). Text is never longer
  than the slot's `max_chars`; the content agent writes within per-slide limits, and the mapping reports any
  truncation it had to apply.
* **Media.** The user's photos are placed by asset id into image slots in order. Unknown or foreign asset ids
  are refused.
* **Metadata.** `created_from_template_id` and `created_from_template_version` on the document; the draft
  record also stores that the Copilot created it.

The result has `open_url_path` (where the studio would open the draft), page count and the mapping report.

## Production API contract (proposed)

What the real studio backend needs to expose for `SSquareAPIAdapter`. All paths under `/api/v1`, JSON, TLS.

| Method and path | Request | Response | Notes |
|---|---|---|---|
| `GET /templates?q=&project_type=&limit=` | | `TemplateSummary[]` | Public catalogue |
| `GET /templates/{id}` | | `TemplateDetail` incl. `document` | |
| `GET /projects?limit=` | | `ProjectSummary[]` | Owner from the token |
| `GET /projects/{id}` | | `ProjectDetail` | 404 if not owner |
| `GET /assets?q=&limit=` | | `MediaMetadata[]` | Metadata only |
| `POST /projects/drafts` | `ProjectDraftCreate` + `Idempotency-Key` | `ProjectDraftResult` 201 | Same key and body → same result; same key, different body → 409 |
| `PATCH /projects/{id}/draft` | `DraftPatch` + `Idempotency-Key` + `If-Match: <revision>` | `ProjectDraftResult` | 412 on stale revision; only drafts created by the Copilot |

Authentication: an OAuth 2.0 access token the studio issues to the Copilot on the user's behalf (authorization
code with PKCE, scopes mirroring the Copilot's: `templates:read projects:read media:read drafts:write`). The
Copilot stores no studio credentials in application records; it would hold the token only for the request.
Errors: `{"error": {"code", "message"}}`. The adapter maps 401/403 to `Forbidden`, 404 to `NotFound`,
409/412 to `Conflict`, 400/422 to `InvalidRequest`, and 429/5xx to retryable `Unavailable` (retried with
backoff by the tool executor; honouring `Retry-After` is not implemented yet).
