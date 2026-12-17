"""MockSSquareAdapter: deterministic, fixture-backed stand-in for ssquare studio.

It never claims to be the real studio: every result carries `is_mock=True` and project ids
start with `mock_prj_`. Drafts live in a pluggable `MockProjectStore` (in-memory by default;
the Copilot API plugs in a PostgreSQL-backed store so drafts survive restarts).
"""

from __future__ import annotations

import copy
import hashlib
import re
from datetime import UTC, datetime
from typing import Any, Protocol

from . import catalogue
from .base import SSquareAdapter
from .errors import Conflict, Forbidden, InvalidRequest, NotFound
from .models import (
    AdapterInfo,
    DraftPatch,
    MediaMetadata,
    ProjectDetail,
    ProjectDocument,
    ProjectDraftCreate,
    ProjectDraftResult,
    ProjectSummary,
    TemplateDetail,
    TemplateQuery,
    TemplateSummary,
    UserContext,
)

# Copilot demo media: metadata only (no binaries). Shared by every demo account.
DEMO_MEDIA: list[dict[str, Any]] = [
    {"id": "ast_goa_beach_friends", "original_filename": "goa-beach-friends.jpg", "tags": ["goa", "beach", "friends", "sunset"]},
    {"id": "ast_goa_shack_lunch", "original_filename": "goa-shack-lunch.jpg", "tags": ["goa", "food", "beach shack", "friends"]},
    {"id": "ast_goa_fort_view", "original_filename": "goa-fort-aguada-view.jpg", "tags": ["goa", "fort", "sea", "view"]},
    {"id": "ast_goa_scooter_ride", "original_filename": "goa-scooter-ride.jpg", "tags": ["goa", "road trip", "friends", "scooter"]},
    {"id": "ast_goa_old_church", "original_filename": "goa-old-church.jpg", "tags": ["goa", "heritage", "architecture"]},
    {"id": "ast_goa_market", "original_filename": "goa-night-market.jpg", "tags": ["goa", "market", "night", "shopping"]},
    {"id": "ast_goa_sunset_pier", "original_filename": "goa-sunset-pier.jpg", "tags": ["goa", "sunset", "pier", "calm"]},
    {"id": "ast_birthday_cake", "original_filename": "birthday-cake-table.jpg", "tags": ["birthday", "cake", "party"]},
    {"id": "ast_cafe_latte", "original_filename": "cafe-latte-art.jpg", "tags": ["cafe", "coffee", "food"]},
]
_CREATED = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


class MockProjectStore(Protocol):
    async def get(self, project_id: str) -> dict[str, Any] | None: ...
    async def put(self, record: dict[str, Any]) -> None: ...
    async def list_for_owner(self, owner: str, limit: int) -> list[dict[str, Any]]: ...
    async def find_by_idempotency(self, owner: str, key: str) -> dict[str, Any] | None: ...


class InMemoryProjectStore:
    def __init__(self) -> None:
        self._rows: dict[str, dict[str, Any]] = {}

    async def get(self, project_id: str) -> dict[str, Any] | None:
        r = self._rows.get(project_id)
        return copy.deepcopy(r) if r else None

    async def put(self, record: dict[str, Any]) -> None:
        self._rows[record["id"]] = copy.deepcopy(record)

    async def list_for_owner(self, owner: str, limit: int) -> list[dict[str, Any]]:
        rows = [r for r in self._rows.values() if r["owner"] == owner]
        rows.sort(key=lambda r: r["updated_at"], reverse=True)
        return copy.deepcopy(rows[:limit])

    async def find_by_idempotency(self, owner: str, key: str) -> dict[str, Any] | None:
        for r in self._rows.values():
            if r["owner"] == owner and r["idempotency_key"] == key:
                return copy.deepcopy(r)
        return None


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


class MockSSquareAdapter(SSquareAdapter):
    def __init__(self, store: MockProjectStore | None = None, clock=None) -> None:
        self.store: MockProjectStore = store or InMemoryProjectStore()
        self._clock = clock or (lambda: datetime.now(UTC))

    def info(self) -> AdapterInfo:
        return AdapterInfo(name="MockSSquareAdapter", is_mock=True, catalogue_version=catalogue.catalogue_version())

    async def search_templates(self, query: TemplateQuery) -> list[TemplateSummary]:
        q = _tokens(query.text or "")
        scored = []
        for t in catalogue.all_templates():
            if query.category_id and t.category_id != query.category_id:
                continue
            if query.style and t.style != query.style:
                continue
            if query.project_type and t.project_type != query.project_type:
                continue
            if query.aspect and t.aspect != query.aspect:
                continue
            hay = _tokens(" ".join([t.name, t.description, t.category, t.style, *t.tags, *t.intended_use_cases]))
            score = len(q & hay) if q else 0
            if q and score == 0:
                continue
            scored.append((-score, -t.popularity, t.id, t))
        scored.sort(key=lambda x: x[:3])
        return [TemplateSummary(**t.model_dump(include=set(TemplateSummary.model_fields))) for *_, t in scored[: query.limit]]

    async def get_template(self, template_id: str) -> TemplateDetail:
        t = catalogue.template_by_id(template_id)
        if t is None:
            raise NotFound(f"template {template_id} not found")
        return t

    def _summary(self, r: dict[str, Any]) -> ProjectSummary:
        return ProjectSummary(**{k: r[k] for k in ProjectSummary.model_fields if k in r})

    async def list_projects(self, ctx: UserContext, limit: int = 20) -> list[ProjectSummary]:
        return [self._summary(r) for r in await self.store.list_for_owner(ctx.studio_user_id, limit)]

    async def _owned(self, ctx: UserContext, project_id: str) -> dict[str, Any]:
        r = await self.store.get(project_id)
        # Same answer for "missing" and "someone else's": never reveal that another user's project exists.
        if r is None or r["owner"] != ctx.studio_user_id:
            raise NotFound(f"project {project_id} not found")
        return r

    async def get_project(self, ctx: UserContext, project_id: str) -> ProjectDetail:
        r = await self._owned(ctx, project_id)
        return ProjectDetail(**{k: r[k] for k in ProjectDetail.model_fields if k in r})

    async def search_media(self, ctx: UserContext, text: str | None, limit: int = 20) -> list[MediaMetadata]:
        q = _tokens(text or "")
        out = []
        for i, m in enumerate(DEMO_MEDIA):
            hay = _tokens(m["original_filename"] + " " + " ".join(m["tags"]))
            if q and not (q & hay):
                continue
            out.append(MediaMetadata(id=m["id"], original_filename=m["original_filename"], mime_type="image/jpeg",
                                     width=2400, height=1600 if i % 2 else 3000, size_bytes=2_400_000 + i * 13_000,
                                     tags=m["tags"], created_at=_CREATED))
        return out[:limit]

    def _result(self, r: dict[str, Any], created: bool) -> ProjectDraftResult:
        path = "carousel" if r["project_type"] == "carousel" else "design"
        return ProjectDraftResult(project_id=r["id"], revision=r["revision"], status="draft", page_count=r["page_count"],
                                  name=r["name"], open_url_path=f"/app/{path}/{r['id']}", is_mock=True, created=created)

    async def create_project_draft(self, ctx: UserContext, request: ProjectDraftCreate, idempotency_key: str) -> ProjectDraftResult:
        if not idempotency_key or len(idempotency_key) > 128:
            raise InvalidRequest("idempotency_key is required")
        existing = await self.store.find_by_idempotency(ctx.studio_user_id, idempotency_key)
        req_hash = hashlib.sha256(request.model_dump_json().encode()).hexdigest()
        if existing:
            if existing["request_hash"] != req_hash:
                raise Conflict("idempotency key reused with a different request")
            return self._result(existing, created=False)
        if catalogue.template_by_id(request.template_id) is None:
            raise InvalidRequest(f"unknown template {request.template_id}")
        doc = request.document
        if doc.metadata is None or doc.metadata.created_from_template_id != request.template_id:
            raise InvalidRequest("document metadata does not match the template")
        allowed_media = {m["id"] for m in DEMO_MEDIA}
        template_assets = {la.asset_id for p in catalogue.template_by_id(request.template_id).document.pages
                           for la in p.layers if la.asset_id}
        for p in doc.pages:
            for la in p.layers:
                if la.asset_id and la.asset_id not in allowed_media and la.asset_id not in template_assets:
                    raise Forbidden(f"asset {la.asset_id} is not available to this user")
        now = self._clock()
        pid = "mock_prj_" + hashlib.sha256(f"{ctx.studio_user_id}:{idempotency_key}".encode()).hexdigest()[:16]
        record = {
            "id": pid, "owner": ctx.studio_user_id, "name": request.name, "project_type": doc.project_type,
            "width": doc.canvas.width, "height": doc.canvas.height, "page_count": len(doc.pages), "revision": 1,
            "status": "draft", "created_at": now, "updated_at": now,
            "created_from_template_id": request.template_id, "created_by_copilot": True,
            "document": doc.model_dump(exclude_none=True), "idempotency_key": idempotency_key,
            "request_hash": req_hash, "source": request.source.model_dump(),
        }
        await self.store.put(record)
        return self._result(record, created=True)

    async def update_project_draft(self, ctx: UserContext, project_id: str, patch: DraftPatch,
                                   expected_revision: int) -> ProjectDraftResult:
        r = await self._owned(ctx, project_id)
        if not r.get("created_by_copilot") or r["status"] != "draft":
            raise Forbidden("only Copilot-created drafts can be updated")
        if r["revision"] != expected_revision:
            raise Conflict(f"revision is {r['revision']}, expected {expected_revision}")
        doc = copy.deepcopy(r["document"])
        if patch.text_updates:
            text_layers = {la["id"]: la for p in doc["pages"] for la in p["layers"] if la["type"] == "text"}
            unknown = set(patch.text_updates) - set(text_layers)
            if unknown:
                raise InvalidRequest(f"not text layers of this draft: {sorted(unknown)}")
            for lid, text in patch.text_updates.items():
                text_layers[lid]["text"]["content"] = text
        ProjectDocument.model_validate(doc)
        r["document"] = doc
        if patch.name:
            r["name"] = " ".join(patch.name.split())
        r["revision"] += 1
        r["updated_at"] = self._clock()
        await self.store.put(r)
        return self._result(r, created=False)
