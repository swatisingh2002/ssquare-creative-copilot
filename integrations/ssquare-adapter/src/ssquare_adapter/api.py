"""SSquareAPIAdapter: HTTP client for a future authenticated ssquare studio API.

No production API exists yet. This adapter implements the contract documented in
docs/ssquare-integration.md (derived from the `/api/v1` annotations in the studio's
`lib/api/client.ts`) plus two Copilot-specific requirements: an `Idempotency-Key` header on
draft creation and `If-Match` revision checks on updates. It is exercised in tests against a
stub server; it must not be pointed at an endpoint that does not implement the contract.
"""

from __future__ import annotations

import httpx

from .base import SSquareAdapter
from .catalogue import catalogue_version
from .errors import AdapterError, Conflict, Forbidden, InvalidRequest, NotFound, Unavailable
from .models import (
    AdapterInfo,
    DraftPatch,
    MediaMetadata,
    ProjectDetail,
    ProjectDraftCreate,
    ProjectDraftResult,
    ProjectSummary,
    TemplateDetail,
    TemplateQuery,
    TemplateSummary,
    UserContext,
)


class SSquareAPIAdapter(SSquareAdapter):
    def __init__(self, base_url: str, timeout_s: float = 10.0, transport: httpx.AsyncBaseTransport | None = None):
        if not base_url.startswith("https://") and not base_url.startswith("http://localhost") \
                and not base_url.startswith("http://127.0.0.1") and not base_url.startswith("http://stub"):
            raise ValueError("SSquareAPIAdapter requires an https base URL")
        self._base = base_url.rstrip("/")
        self._client = httpx.AsyncClient(base_url=self._base + "/api/v1", timeout=timeout_s, transport=transport)

    def info(self) -> AdapterInfo:
        return AdapterInfo(name="SSquareAPIAdapter", is_mock=False, catalogue_version=catalogue_version(),
                           base_url=self._base)

    @staticmethod
    def _headers(ctx: UserContext | None, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {"Accept": "application/json", "X-Client": "ssquare-creative-copilot"}
        if ctx is not None:
            if not ctx.access_token:
                raise Forbidden("no delegated studio access token for this user")
            h["Authorization"] = f"Bearer {ctx.access_token}"
        h.update(extra or {})
        return h

    async def _request(self, method: str, path: str, ctx: UserContext | None, **kw) -> dict | list:
        headers = self._headers(ctx, kw.pop("headers", None))
        try:
            r = await self._client.request(method, path, headers=headers, **kw)
        except httpx.TimeoutException as e:
            raise Unavailable("ssquare API timed out") from e
        except httpx.TransportError as e:
            raise Unavailable("ssquare API unreachable") from e
        if r.status_code in (401, 403):
            raise Forbidden("ssquare API refused the request")
        if r.status_code == 404:
            raise NotFound("not found")
        if r.status_code in (409, 412):
            raise Conflict(r.text[:200])
        if r.status_code in (400, 422):
            raise InvalidRequest(r.text[:200])
        if r.status_code == 429 or r.status_code >= 500:
            raise Unavailable(f"ssquare API returned {r.status_code}")
        if r.status_code >= 300:
            raise AdapterError(f"unexpected status {r.status_code}")
        return r.json()

    async def search_templates(self, query: TemplateQuery) -> list[TemplateSummary]:
        params = {k: v for k, v in {"q": query.text, "category": query.category_id, "style": query.style,
                                     "format": query.project_type, "aspect": query.aspect,
                                     "limit": query.limit}.items() if v is not None}
        data = await self._request("GET", "/templates", None, params=params)
        return [TemplateSummary.model_validate(x) for x in data]

    async def get_template(self, template_id: str) -> TemplateDetail:
        return TemplateDetail.model_validate(await self._request("GET", f"/templates/{template_id}", None))

    async def list_projects(self, ctx: UserContext, limit: int = 20) -> list[ProjectSummary]:
        data = await self._request("GET", "/projects", ctx, params={"limit": limit})
        return [ProjectSummary.model_validate(x) for x in data]

    async def get_project(self, ctx: UserContext, project_id: str) -> ProjectDetail:
        return ProjectDetail.model_validate(await self._request("GET", f"/projects/{project_id}", ctx))

    async def search_media(self, ctx: UserContext, text: str | None, limit: int = 20) -> list[MediaMetadata]:
        data = await self._request("GET", "/assets", ctx, params={"q": text or "", "limit": limit})
        return [MediaMetadata.model_validate(x) for x in data]

    async def create_project_draft(self, ctx: UserContext, request: ProjectDraftCreate,
                                   idempotency_key: str) -> ProjectDraftResult:
        data = await self._request("POST", "/projects/drafts", ctx, json=request.model_dump(mode="json"),
                                   headers={"Idempotency-Key": idempotency_key})
        result = ProjectDraftResult.model_validate({**data, "is_mock": False})
        return result

    async def update_project_draft(self, ctx: UserContext, project_id: str, patch: DraftPatch,
                                   expected_revision: int) -> ProjectDraftResult:
        data = await self._request("PATCH", f"/projects/{project_id}/draft", ctx,
                                   json=patch.model_dump(mode="json", exclude_none=True),
                                   headers={"If-Match": str(expected_revision)})
        return ProjectDraftResult.model_validate({**data, "is_mock": False})

    async def aclose(self) -> None:
        await self._client.aclose()
