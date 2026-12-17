"""The tool catalogue. Read tools first; writes need an approved approval id."""

from __future__ import annotations

from typing import Any

from ssquare_adapter import DraftPatch, DraftSlide, ProjectDraftCreate, TemplateQuery, UserContext, build_document
from ssquare_adapter.models import CopilotSource

from ..auth.principal import Principal
from .registry import (
    ApprovedActionArgs,
    ListProjectsArgs,
    ProjectIdArgs,
    ProposeDraftArgs,
    SearchMediaArgs,
    SearchTemplatesArgs,
    TemplateIdArgs,
    ToolSpec,
    register,
)


def _ctx(p: Principal) -> UserContext:
    return UserContext(studio_user_id=p.studio_user_id)


async def search_templates(deps, p: Principal, a: SearchTemplatesArgs, **_) -> dict[str, Any]:
    from ..rag.retriever import RetrievalFilters

    async with deps.db.session() as s:
        res = await deps.retriever.search(s, a.query, RetrievalFilters(
            project_types=[a.project_type] if a.project_type else None, styles=[a.style] if a.style else None),
            k=a.limit, want_format="carousel" if a.project_type == "carousel" else None)
    return {"results": [{"template_id": c.source_id, "name": c.title, "category": c.category, "style": c.style,
                         "project_type": c.project_type, "page_count": c.page_count, "score": round(c.final, 5),
                         "source_document": c.document_id} for c in res.candidates],
            "embedding_model": res.embedding_model}


async def get_template_details(deps, p: Principal, a: TemplateIdArgs, **_) -> dict[str, Any]:
    t = await deps.adapter.get_template(a.template_id)
    d = t.model_dump(exclude={"document"})
    d["pages"] = [{"page_index": pg.page_index, "text_slots": [
        {"layer_id": s.layer_id, "name": s.name, "max_chars": s.max_chars} for s in pg.text_slots],
        "image_slots": [s.layer_id for s in pg.image_slots]} for pg in t.pages]
    return d


async def list_user_projects(deps, p: Principal, a: ListProjectsArgs, **_) -> dict[str, Any]:
    items = await deps.adapter.list_projects(_ctx(p), a.limit)
    return {"projects": [i.model_dump(mode="json") for i in items], "is_mock": deps.adapter.info().is_mock}


async def get_project_details(deps, p: Principal, a: ProjectIdArgs, **_) -> dict[str, Any]:
    proj = await deps.adapter.get_project(_ctx(p), a.project_id)
    d = proj.model_dump(mode="json", exclude={"document"})
    d["pages"] = [{"page_id": pg.id, "text": [la.text.content for la in pg.layers if la.text]}
                  for pg in proj.document.pages]
    d["is_mock"] = deps.adapter.info().is_mock
    return d


async def get_media_metadata(deps, p: Principal, a: SearchMediaArgs, **_) -> dict[str, Any]:
    items = await deps.adapter.search_media(_ctx(p), a.query, a.limit)
    return {"media": [i.model_dump(mode="json") for i in items]}


async def create_project_draft(deps, p: Principal, a: ApprovedActionArgs, *, approval, idempotency_key: str,
                               **_) -> dict[str, Any]:
    params = approval.action_params
    template = await deps.adapter.get_template(params["template_id"])
    if template.current_version != params["template_version"]:
        raise ValueError("the template changed since approval; please review again")
    slides = [DraftSlide(title=s["title"], body=s.get("body"), kicker=s.get("kicker"),
                         media_asset_ids=tuple(s.get("media_asset_ids") or ())) for s in params["slides"]]
    if len(slides) != params["slide_count"]:
        raise ValueError("slide count does not match the approved plan")
    document, report = build_document(template, slides)
    req = ProjectDraftCreate(name=params["name"], template_id=template.id, template_version=template.current_version,
                             document=document, source=CopilotSource(
                                 workflow_run_id=str(approval.run_id), proposal_version=approval.proposal_version,
                                 approval_id=str(approval.id)))
    result = await deps.adapter.create_project_draft(_ctx(p), req, idempotency_key)
    # Verify the response against what was approved before reporting success.
    if result.page_count != len(slides) or result.status != "draft":
        raise ValueError("ssquare returned a draft that does not match the approved plan")
    info = deps.adapter.info()
    return {"project_id": result.project_id, "revision": result.revision, "name": result.name,
            "page_count": result.page_count, "open_url_path": result.open_url_path, "is_mock": result.is_mock,
            "adapter": info.name, "created": result.created,
            "mapping": {"pages": report.pages, "defaults_kept": report.defaults_kept, "truncated": report.truncated}}


async def update_project_draft(deps, p: Principal, a: ApprovedActionArgs, *, approval, **_) -> dict[str, Any]:
    params = approval.action_params
    patch = DraftPatch(name=params.get("name"), text_updates=params.get("text_updates"))
    r = await deps.adapter.update_project_draft(_ctx(p), params["project_id"], patch, params["expected_revision"])
    return r.model_dump(mode="json")


async def propose_project_draft(deps, p: Principal, a: ProposeDraftArgs, **_) -> dict[str, Any]:
    """Creates a *pending* approval (no ssquare mutation). The user approves it in the Approval Centre."""
    from ..services.proposals import propose_external_draft

    return await propose_external_draft(deps, p, a)


T = 10.0
register(ToolSpec("search_templates", "Hybrid search over the ssquare template catalogue.", SearchTemplatesArgs,
                  "templates:read", False, False, T, 2, search_templates))
register(ToolSpec("get_template_details", "Template metadata and editable slots.", TemplateIdArgs,
                  "templates:read", False, False, T, 2, get_template_details))
register(ToolSpec("list_user_projects", "The caller's ssquare projects.", ListProjectsArgs, "projects:read",
                  False, False, T, 2, list_user_projects))
register(ToolSpec("get_project_details", "One of the caller's projects.", ProjectIdArgs, "projects:read",
                  False, False, T, 2, get_project_details))
register(ToolSpec("get_media_metadata", "Metadata of the caller's media (no binaries).", SearchMediaArgs,
                  "media:read", False, False, T, 2, get_media_metadata))
register(ToolSpec("propose_project_draft", "Ask the user to approve a new draft. Creates a pending approval only.",
                  ProposeDraftArgs, "drafts:propose", False, False, T, 1, propose_project_draft))
register(ToolSpec("create_project_draft", "Create the approved draft in ssquare studio.", ApprovedActionArgs,
                  "drafts:write", True, True, 15.0, 3, create_project_draft))
register(ToolSpec("update_project_draft", "Apply an approved update to a Copilot draft.", ApprovedActionArgs,
                  "drafts:write", True, True, 15.0, 3, update_project_draft))
