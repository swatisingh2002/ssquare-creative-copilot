from __future__ import annotations

import json

import httpx
import pytest
from ssquare_adapter import (
    Conflict,
    DraftPatch,
    DraftSlide,
    Forbidden,
    InvalidRequest,
    MockSSquareAdapter,
    NotFound,
    ProjectDraftCreate,
    SSquareAPIAdapter,
    TemplateQuery,
    Unavailable,
    UserContext,
    build_document,
    page_plan,
)
from ssquare_adapter.catalogue import all_templates, template_by_id
from ssquare_adapter.models import CopilotSource, ProjectDocument

A = UserContext(studio_user_id="usr_a")
B = UserContext(studio_user_id="usr_b")


def _req(tid="tpl_travel_diary", n=5, name="Goa", media=()):
    t = template_by_id(tid)
    doc, _ = build_document(t, [DraftSlide(title=f"S{i}", body="b", media_asset_ids=media) for i in range(n)])
    return ProjectDraftCreate(name=name, template_id=tid, template_version=t.current_version, document=doc,
                              source=CopilotSource(workflow_run_id="r", proposal_version=1, approval_id="a"))


def test_catalogue_is_published_only_and_valid():
    ts = all_templates()
    assert len(ts) == 69
    assert all(isinstance(t.document, ProjectDocument) for t in ts)


@pytest.mark.parametrize("n,expected", [(1, [0]), (3, [0, 1, 2]), (5, [0, 1, 1, 1, 2]), (2, [0, 2])])
def test_page_plan_extends_middle_pages(n, expected):
    assert page_plan(template_by_id("tpl_travel_diary"), n) == expected


def test_panoramic_templates_need_exact_page_count():
    t = next(t for t in all_templates() if t.document.spans)
    with pytest.raises(InvalidRequest):
        page_plan(t, t.page_count + 1)
    assert page_plan(t, t.page_count) == list(range(t.page_count))


def test_every_template_maps_at_its_page_count():
    for t in all_templates():
        doc, rep = build_document(t, [DraftSlide(title="Hello", body="World")] * t.page_count)
        assert len(doc.pages) == t.page_count and len(rep.pages) == t.page_count


def test_mapping_fills_text_places_media_and_keeps_ids_unique():
    t = template_by_id("tpl_travel_diary")
    doc, rep = build_document(t, [DraftSlide(title=f"Title {i}", body="Body", media_asset_ids=("ast_goa_market",))
                                  for i in range(7)])
    ids = [layer.id for p in doc.pages for layer in p.layers]
    assert len(ids) == len(set(ids))
    texts = [la.text.content for p in doc.pages for la in p.layers if la.text]
    assert "Title 0" in texts and "Title 6" in texts
    assert any(la.asset_id == "ast_goa_market" for p in doc.pages for la in p.layers)
    assert doc.metadata.created_from_template_id == t.id


def test_document_rejects_urls_and_tokens():
    t = template_by_id("tpl_travel_diary")
    raw = t.document.model_dump()
    raw["pages"][0]["layers"][0]["name"] = "https://evil.example/x.png"
    with pytest.raises(ValueError):
        ProjectDocument.model_validate(raw)


async def test_mock_search_and_details():
    m = MockSSquareAdapter()
    res = await m.search_templates(TemplateQuery(text="travel diary", project_type="carousel"))
    assert res and all(r.project_type == "carousel" for r in res)
    with pytest.raises(NotFound):
        await m.get_template("tpl_nope")
    assert m.info().is_mock


async def test_mock_create_is_idempotent_and_owner_scoped():
    m = MockSSquareAdapter()
    r1 = await m.create_project_draft(A, _req(), "k1")
    r2 = await m.create_project_draft(A, _req(), "k1")
    assert r1.project_id == r2.project_id and r1.created and not r2.created and r1.is_mock
    with pytest.raises(Conflict):
        await m.create_project_draft(A, _req(name="Different"), "k1")
    assert len(await m.list_projects(A)) == 1 and await m.list_projects(B) == []
    with pytest.raises(NotFound):
        await m.get_project(B, r1.project_id)
    with pytest.raises(NotFound):
        await m.update_project_draft(B, r1.project_id, DraftPatch(name="x"), 1)


async def test_mock_rejects_foreign_assets_and_stale_revision():
    m = MockSSquareAdapter()
    with pytest.raises(Forbidden):
        await m.create_project_draft(A, _req(media=("ast_someone_elses",)), "k2")
    r = await m.create_project_draft(A, _req(), "k3")
    upd = await m.update_project_draft(A, r.project_id, DraftPatch(name="Renamed"), 1)
    assert upd.revision == 2
    with pytest.raises(Conflict):
        await m.update_project_draft(A, r.project_id, DraftPatch(name="Again"), 1)
    with pytest.raises(InvalidRequest):
        await m.update_project_draft(A, r.project_id, DraftPatch(text_updates={"not_a_layer": "x"}), 2)


async def test_api_adapter_contract_with_stub_server():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[request.url.path] = request
        if request.url.path == "/api/v1/projects/drafts":
            body = json.loads(request.content)
            return httpx.Response(201, json={"project_id": "prj_1", "revision": 1, "status": "draft",
                                             "page_count": len(body["document"]["pages"]), "name": body["name"],
                                             "open_url_path": "/app/carousel/prj_1", "created": True})
        if request.url.path == "/api/v1/projects/missing":
            return httpx.Response(404)
        if request.url.path == "/api/v1/projects":
            return httpx.Response(503)
        return httpx.Response(500)

    api = SSquareAPIAdapter("http://stub", transport=httpx.MockTransport(handler))
    ctx = UserContext(studio_user_id="usr_a", access_token="delegated-token")
    res = await api.create_project_draft(ctx, _req(), "idem-1")
    assert res.project_id == "prj_1" and res.is_mock is False
    sent = seen["/api/v1/projects/drafts"]
    assert sent.headers["idempotency-key"] == "idem-1" and sent.headers["authorization"] == "Bearer delegated-token"
    with pytest.raises(NotFound):
        await api.get_project(ctx, "missing")
    with pytest.raises(Unavailable):
        await api.list_projects(ctx)
    with pytest.raises(Forbidden):
        await api.list_projects(UserContext(studio_user_id="usr_a"))
    assert "delegated-token" not in repr(ctx)
    with pytest.raises(ValueError):
        SSquareAPIAdapter("http://insecure.example.com")
