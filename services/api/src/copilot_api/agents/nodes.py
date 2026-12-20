"""Workflow nodes. Each agent has one responsibility, a typed input and a validated output.

Nodes receive the dependency container through `config["configurable"]["deps"]`; it is not
checkpointed. Progress messages are short and user-safe; no model reasoning is streamed.
"""

from __future__ import annotations

import asyncio
import functools
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from sqlalchemy import select, update
from ssquare_adapter.catalogue import template_by_id
from ssquare_adapter.mapping import page_plan

from ..approvals.service import create_approval
from ..db.models import Approval, LlmCall, WorkflowRun
from ..guardrails.injection import neutralise
from ..guardrails.input import check_user_message
from ..llm.base import CallContext, LLMCallRecord
from ..observability.tracing import span
from ..rag.retriever import RetrievalFilters
from ..schemas.creative import (
    AssistantAnswer,
    CarouselPlan,
    CreativeBrief,
    DesignPlan,
    IntentClassification,
    PreferenceExtraction,
    ProjectCreationRequest,
    Proposal,
    ProposedAction,
    QualityReport,
    QualityReviewNotes,
    TemplateExplanations,
    TemplateRecommendation,
    TemplateRecommendations,
    ToolPlan,
)
from ..services.memory import upsert_memory
from .quality import build_report, run_checks, slide_limits, slot_limits
from .state import CopilotState

AGENT_LABELS = {
    "guard": "Guardrails", "classify": "Orchestrator", "brief": "Brief Agent", "clarify": "Orchestrator",
    "retrieve": "Template RAG Agent", "design": "Design Agent", "content": "Content Agent",
    "quality": "Quality Agent", "propose": "Orchestrator", "await_approval": "Approval gate",
    "execute": "ssquare integration", "handoff": "Orchestrator", "answer": "Orchestrator",
    "list_projects": "ssquare integration", "save_preference": "Memory", "refuse": "Guardrails",
}
READ_TOOLS_FOR_PLANNING = ["get_media_metadata", "list_user_projects"]


def _deps(config: RunnableConfig):
    return config["configurable"]["deps"]


def _rid(state: CopilotState) -> UUID:
    return UUID(state["run_id"])


async def progress(deps, state: CopilotState, node: str, message: str, **extra: Any) -> None:
    await deps.bus.emit(_rid(state), "agent_progress",
                        {"node": node, "agent": AGENT_LABELS.get(node, node), "message": message, **extra})


async def output(deps, state: CopilotState, node: str, kind: str, data: dict[str, Any], message: str) -> None:
    await progress(deps, state, node, message, output={"kind": kind, "data": data})


def llm_ctx(deps, state: CopilotState, node: str) -> CallContext:
    run_id, user_id = _rid(state), UUID(state["user_id"])

    async def record(r: LLMCallRecord) -> None:
        async with deps.db.transaction() as s:
            s.add(LlmCall(run_id=run_id, user_id=user_id, node=r.node, task=r.task, provider=r.provider,
                          model=r.model, prompt_version=r.prompt_version, input_tokens=r.input_tokens,
                          output_tokens=r.output_tokens, cost_usd=r.cost_usd, latency_ms=r.latency_ms,
                          attempts=r.attempts, status=r.status))
            run = await s.get(WorkflowRun, run_id)
            run.input_tokens += r.input_tokens
            run.output_tokens += r.output_tokens
            run.cost_usd = float(run.cost_usd) + r.cost_usd
            run.model = r.model
            run.prompt_versions = {**run.prompt_versions, r.task: r.prompt_version}
            if r.attempts > 1:
                run.retry_count += r.attempts - 1

    return CallContext(node=node, on_record=record)


def agent_node(name: str, *, announce: bool = True) -> Callable:
    """Wraps a node with tracing, a timeout, run-status persistence and an agent_started event."""

    def deco(fn: Callable[[CopilotState, RunnableConfig], Awaitable[dict[str, Any]]]):
        @functools.wraps(fn)
        async def wrapper(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
            deps = _deps(config)
            async with deps.db.transaction() as s:
                await s.execute(update(WorkflowRun).where(WorkflowRun.id == _rid(state))
                                .values(current_node=name, status="running"))
            if announce:
                await deps.bus.emit(_rid(state), "agent_started", {"node": name, "agent": AGENT_LABELS.get(name, name)})
            t0 = time.perf_counter()
            with span(f"agent.{name}", {"workflow.run_id": state["run_id"],
                                        "conversation.id": state.get("conversation_id"), "agent.node": name}) as sp:
                result = await asyncio.wait_for(fn(state, config), timeout=deps.settings.node_timeout_s)
                sp.set_attribute("agent.latency_ms", int((time.perf_counter() - t0) * 1000))
            return result

        return wrapper

    return deco


# ------------------------------------------------------------------ orchestrator front
@agent_node("guard", announce=False)
async def guard(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    chk = check_user_message(state["message"], deps.settings.max_message_chars)
    return {"input_flags": chk.flags, "input_blocked_reason": None if chk.allowed else chk.reason,
            "message": chk.text}


@agent_node("classify")
async def classify(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    if state.get("input_blocked_reason"):
        intent = IntentClassification(intent="unsupported", confidence=1.0, reason="Blocked by input guardrails.")
    else:
        intent = await deps.llm.structured("classify_intent", IntentClassification, {
            "message": state["message"], "has_pending_proposal": state.get("has_pending_proposal", False)},
            llm_ctx(deps, state, "classify"))
    async with deps.db.transaction() as s:
        await s.execute(update(WorkflowRun).where(WorkflowRun.id == _rid(state)).values(intent=intent.intent))
    await progress(deps, state, "classify", f"Understood the request: {intent.reason}", intent=intent.intent)
    return {"intent": intent.model_dump()}


def route_intent(state: CopilotState) -> str:
    return {"create_content": "brief", "revise_content": "brief", "list_projects": "list_projects",
            "save_preference": "save_preference", "general_question": "answer"}.get(state["intent"]["intent"], "refuse")


# ------------------------------------------------------------------ A. Brief Agent
@agent_node("brief")
async def brief(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    change = state.get("change_request")
    previous = state.get("brief") if change else None
    if state["intent"]["intent"] == "revise_content" and not change:
        change, previous = state["message"], state.get("previous_brief")
    payload = {"message": state["message"], "clarifications": state.get("clarifications") or {},
               "previous_brief": previous, "change_request": change,
               "preferences": state.get("preferences") or [], "personalization": state.get("personalization", True),
               "conversation_summary": state.get("conversation_summary")}
    b = await deps.llm.structured("extract_brief", CreativeBrief, payload, llm_ctx(deps, state, "brief"))
    msg = "Creative brief ready." if not b.needs_clarification else "The brief needs one more detail from you."
    await output(deps, state, "brief", "brief", b.model_dump(), msg)
    return {"brief": b.model_dump()}


def route_after_brief(state: CopilotState) -> str:
    b = CreativeBrief.model_validate(state["brief"])
    if b.needs_clarification and state.get("clarification_rounds", 0) < 2:
        return "clarify"
    if b.needs_clarification:
        return "answer"
    return "retrieve"


@agent_node("clarify", announce=False)
async def clarify(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    b = CreativeBrief.model_validate(state["brief"])
    questions = [m.model_dump() for m in b.missing_info if m.essential]
    answers = interrupt({"type": "clarification", "questions": questions})
    merged = {**(state.get("clarifications") or {}), **{k: str(v)[:500] for k, v in dict(answers).items()}}
    return {"clarifications": merged, "clarification_rounds": state.get("clarification_rounds", 0) + 1}


# ------------------------------------------------------------------ B. Template RAG Agent
def _filters(b: CreativeBrief) -> tuple[RetrievalFilters, str | None]:
    if b.content_format == "story":
        return RetrievalFilters(project_types=["design"], aspect="story", styles=b.preferred_styles), "story"
    if b.content_format == "post":
        return RetrievalFilters(project_types=["design"], styles=b.preferred_styles), "post"
    if b.content_format == "collage":
        return RetrievalFilters(project_types=["collage", "design"], styles=b.preferred_styles), "collage"
    return RetrievalFilters(styles=b.preferred_styles), "carousel"


_QUERY_STOP = frozenset("""
a an the and or but of to for in on at with from by about into my our your me i we you it its this that these those
is are was were be been am do does did can could would should will shall may might must please help make create
design build plan want need like love some something give get got put together turn share using use instagram
""".split())


def salient_terms(message: str, limit: int = 12) -> list[str]:
    """The user's own content words (no stopwords or request verbs), in order. Used only as search terms:
    they reach PostgreSQL as bound parameters and the embedder, never a prompt."""
    words = re.findall(r"[a-z][a-z'-]{1,24}", message.lower())
    out: list[str] = []
    for w in words:
        w = w.strip("'-").removesuffix("'s")
        if len(w) > 2 and w not in _QUERY_STOP and w not in out:
            out.append(w)
    return out[:limit]


def retrieval_query(b: CreativeBrief, message: str | None = None) -> str:
    # The format (post, story, carousel, collage) is not a search term: the filters and the reranker already
    # handle it. As words it matched every template tagged "instagram" or "post" and pushed topical ones down.
    parts = [b.topic, b.occasion, b.location, " ".join(b.preferred_styles), " ".join(b.mood_keywords),
             "photo" if b.uses_own_photos else None]
    if message:
        parts.append(" ".join(salient_terms(message)))
    return " ".join(p for p in parts if p)[:300]


async def _run_tool_plan(deps, state: CopilotState, b: CreativeBrief) -> tuple[list[dict], list[dict]]:
    from ..tools.registry import REGISTRY

    tools = [{"name": n, "description": REGISTRY[n].description} for n in READ_TOOLS_FOR_PLANNING]
    plan = await deps.llm.structured("select_tools", ToolPlan, {"message": state["message"], "brief": b.model_dump(),
                                                                "available_tools": tools},
                                     llm_ctx(deps, state, "retrieve"))
    principal = await deps.load_principal(UUID(state["user_id"]))
    media, calls = [], []
    for c in plan.calls:
        if c.tool not in READ_TOOLS_FOR_PLANNING:  # the planner may only pick from its allow-list
            calls.append({"tool": c.tool, "ok": False, "error": "not allowed here"})
            continue
        await deps.bus.emit(_rid(state), "tool_requested", {"node": "retrieve", "tool": c.tool, "why": c.why})
        res = await deps.executor.execute(c.tool, dict(c.arguments), principal, run_id=_rid(state))
        await deps.bus.emit(_rid(state), "tool_completed", {"node": "retrieve", "tool": c.tool, "ok": res.ok,
                                                            "error_code": res.error_code,
                                                            "summary": _tool_summary(c.tool, res)})
        calls.append({"tool": c.tool, "ok": res.ok, "error_code": res.error_code})
        if res.ok and c.tool == "get_media_metadata":
            media = [{"id": m["id"], "filename": m["original_filename"], "tags": m["tags"]}
                     for m in res.data["media"]]
    return media, calls


def _tool_summary(tool: str, res) -> str:
    if not res.ok:
        return f"{tool} failed ({res.error_code})."
    d = res.data or {}
    if tool == "get_media_metadata":
        return f"Found {len(d.get('media', []))} matching photos (metadata only)."
    if tool == "list_user_projects":
        return f"Found {len(d.get('projects', []))} projects."
    return "Done."


def ranking_pages(b: CreativeBrief, fmt: str) -> int | None:
    """A count the user did not state should not rule out templates: the chosen template's page count wins."""
    implicit = fmt == "carousel" and b.content_format == "carousel" and not b.slide_count_explicit
    return None if implicit else (b.slide_count or 1)


def _feasible(c, want_pages: int | None, fmt: str) -> bool:
    if fmt == "carousel" and c.project_type != "carousel":
        return False
    if want_pages is not None and c.meta.get("has_spans") and c.page_count != want_pages:
        return False
    return True


@agent_node("retrieve")
async def retrieve(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    b = CreativeBrief.model_validate(state["brief"])
    filters, fmt = _filters(b)
    query = retrieval_query(b, " ".join([state["message"], *(state.get("clarifications") or {}).values()]))
    rank_pages = ranking_pages(b, fmt)
    await deps.bus.emit(_rid(state), "tool_requested", {"node": "retrieve", "tool": "template_search",
                                                        "why": "Search the ssquare template catalogue."})

    async def search():
        async with deps.db.session() as s:
            t = await deps.retriever.search(s, query, filters, k=6, want_pages=rank_pages, want_format=fmt)
            g = await deps.retriever.search(s, query + " " + (b.content_format or ""), RetrievalFilters(), k=3,
                                            doc_type="guideline", rerank=False)
            return t, g

    (res, guides), (media, calls) = await asyncio.gather(search(), _run_tool_plan(deps, state, b))
    await deps.bus.emit(_rid(state), "tool_completed", {
        "node": "retrieve", "tool": "template_search", "ok": True,
        "summary": f"{res.counts['fused']} candidates from keyword ({res.counts['fts']}) and vector "
                   f"({res.counts['vector']}) search."})
    cands = res.candidates
    if not cands:
        raise RuntimeError("No templates matched; the catalogue index may be empty.")
    expl_in = [{"template_id": c.source_id, "name": neutralise(c.title), "category": c.category, "style": c.style,
                "project_type": c.project_type, "page_count": c.page_count, "aspect": c.aspect,
                "has_spans": c.meta.get("has_spans", False), "tags": c.tags,
                "intended_use_cases": c.meta.get("intended_use_cases", []), "matched_terms": c.matched_terms}
               for c in cands]
    expl = await deps.llm.structured("explain_templates", TemplateExplanations, {"brief": b.model_dump(),
                                                                                 "candidates": expl_in},
                                     llm_ctx(deps, state, "retrieve"))
    by_id = {e.template_id: e for e in expl.items}
    recs = []
    for i, c in enumerate(cands, start=1):
        e = by_id.get(c.source_id)
        recs.append(TemplateRecommendation(
            template_id=c.source_id, name=c.title, rank=i, score=round(c.final, 5), page_count=c.page_count or 1,
            project_type=c.project_type or "design", style=c.style or "", category=c.category or "",
            reasons=(e.reasons if e else ["Matched the brief."])[:4], caveats=(e.caveats if e else [])[:3],
            sources=[f"template_documents/{c.document_id}"], thumbnail_url=c.meta.get("thumbnail_url")))
    chosen = state.get("selected_template_id")
    if not chosen or template_by_id(chosen) is None:
        chosen = next((c.source_id for c in cands if _feasible(c, rank_pages, fmt)), cands[0].source_id)
    out = TemplateRecommendations(query=query, filters={k: str(v) for k, v in filters.__dict__.items() if v},
                                  recommendations=recs, selected_template_id=chosen,
                                  retrieval={**res.counts, "embedding_model": res.embedding_model,
                                             "fts_ms": res.timings_ms["fts"], "vector_ms": res.timings_ms["vector"]})
    tpl = template_by_id(chosen)
    brief_update: dict[str, Any] = {}
    if fmt == "carousel" and not b.slide_count_explicit and tpl.page_count >= 2 and b.slide_count != tpl.page_count:
        b = b.model_copy(update={"slide_count": tpl.page_count})
        brief_update = {"brief": b.model_dump()}
        await progress(deps, state, "retrieve", f"No slide count was given, so the plan follows {tpl.name}'s "
                       f"{tpl.page_count} pages.")
    template = {"id": tpl.id, "name": tpl.name, "style": tpl.style, "palette": tpl.palette,
                "font_families": tpl.font_families, "page_count": tpl.page_count, "width": tpl.width,
                "height": tpl.height, "project_type": tpl.project_type, "version": tpl.current_version,
                "has_spans": bool(tpl.document.spans), "limits": slot_limits(tpl),
                "slide_limits": slide_limits(tpl, b.slide_count or 1)}
    guidelines = [{"id": g.source_id, "title": g.title, "document": f"template_documents/{g.document_id}"}
                  for g in guides.candidates]
    await output(deps, state, "retrieve", "recommendations", out.model_dump(),
                 f"Recommended {len(recs)} templates; selected {tpl.name}.")
    return {"recommendations": out.model_dump(), "selected_template_id": chosen, "template": template,
            "guidelines": guidelines, "media": media, "tool_calls": calls, **brief_update}


# ------------------------------------------------------------------ C. Design Agent
@agent_node("design")
async def design(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    b = CreativeBrief.model_validate(state["brief"])
    n = b.slide_count or 1
    d = await deps.llm.structured("design_plan", DesignPlan, {
        "brief": b.model_dump(), "template": state["template"], "slide_count": n,
        "guidelines": [g["title"] for g in state.get("guidelines", [])]}, llm_ctx(deps, state, "design"))
    await output(deps, state, "design", "design", d.model_dump(), "Design plan ready.")
    return {"design": d.model_dump()}


# ------------------------------------------------------------------ D. Content Agent
@agent_node("content")
async def content(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    b = CreativeBrief.model_validate(state["brief"])
    feedback = [i for i in (state.get("quality") or {}).get("issues", []) if i.get("fixable_by") == "content"]
    c = await deps.llm.structured("carousel_content", CarouselPlan, {
        "brief": b.model_dump(), "slide_count": b.slide_count or 1, "limits": state["template"]["limits"],
        "slide_limits": state["template"]["slide_limits"],
        "media": [m["id"] for m in state.get("media", [])], "feedback": feedback,
        "change_request": state.get("change_request")}, llm_ctx(deps, state, "content"))
    rev = state.get("revision", 0) + (1 if feedback else 0)
    msg = "Slide-by-slide content ready." if not feedback else f"Revised the content (revision {rev})."
    await output(deps, state, "content", "content", c.model_dump(), msg)
    return {"content": c.model_dump(), "revision": rev}


# ------------------------------------------------------------------ E. Quality Agent
@agent_node("quality")
async def quality(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    b = CreativeBrief.model_validate(state["brief"])
    d = DesignPlan.model_validate(state["design"])
    c = CarouselPlan.model_validate(state["content"])
    tpl = template_by_id(state["selected_template_id"])
    user_text = " ".join([state["message"], *(state.get("clarifications") or {}).values()])
    issues = run_checks(b, d, c, tpl, state["template"]["slide_limits"], user_text)
    notes = await deps.llm.structured("quality_review", QualityReviewNotes, {
        "brief": b.model_dump(), "design": d.model_dump(), "content": c.model_dump()}, llm_ctx(deps, state, "quality"))
    issues += notes.issues
    report = build_report(issues)
    await output(deps, state, "quality", "quality", report.model_dump(),
                 "Quality checks passed." if report.passed else
                 f"Quality checks found {len(report.errors)} problem(s).")
    return {"quality": report.model_dump()}


def route_after_quality(state: CopilotState) -> str:
    q = QualityReport.model_validate(state["quality"])
    if q.passed:
        return "propose"
    fixable = all(i.fixable_by == "content" for i in q.errors)
    if fixable and state.get("revision", 0) < 2:
        return "content"
    return "answer"


# ------------------------------------------------------------------ proposal and approval
@agent_node("propose")
async def propose(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    b = CreativeBrief.model_validate(state["brief"])
    c = CarouselPlan.model_validate(state["content"])
    tpl = state["template"]
    version = state.get("proposal_version", 0) + 1
    req = ProjectCreationRequest(name=c.title if len(c.title) > 3 else (b.topic or "Copilot draft"),
                                 template_id=tpl["id"], template_version=tpl["version"], slide_count=len(c.slides),
                                 slides=c.slides)
    is_mock = deps.adapter.info().is_mock
    action = ProposedAction(tool="create_project_draft",
                            summary=f"Create a {len(c.slides)}-page draft '{req.name}' from '{tpl['name']}'"
                                    + (" in the mock ssquare studio" if is_mock else " in ssquare studio"),
                            params=req, target_system="ssquare_mock" if is_mock else "ssquare_api")
    proposal = Proposal(version=version, brief=b, recommendations=TemplateRecommendations.model_validate(
        state["recommendations"]), design=DesignPlan.model_validate(state["design"]), content=c,
        quality=QualityReport.model_validate(state["quality"]), action=action)
    async with deps.db.transaction() as s:
        a = await create_approval(s, run_id=_rid(state), user_id=UUID(state["user_id"]),
                                  action_name="create_project_draft", action_params=req.model_dump(mode="json"),
                                  proposal=proposal.model_dump(mode="json"), version=version,
                                  ttl_minutes=deps.settings.approval_ttl_minutes)
        await s.execute(update(WorkflowRun).where(WorkflowRun.id == _rid(state)).values(proposal_version=version))
        approval_id, expires = str(a.id), a.expires_at.isoformat()
    await deps.bus.emit(_rid(state), "approval_required", {
        "approval_id": approval_id, "proposal_version": version, "expires_at": expires, "summary": action.summary,
        "proposal": proposal.model_dump(mode="json")})
    return {"proposal_version": version, "proposal": proposal.model_dump(mode="json"), "approval_id": approval_id,
            "decision": None, "change_request": None}


@agent_node("await_approval", announce=False)
async def await_approval(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    value = interrupt({"type": "approval", "approval_id": state["approval_id"],
                       "proposal_version": state["proposal_version"]})
    # Re-validate the decision against the database. The resume value alone is never trusted.
    async with deps.db.session() as s:
        a = await s.get(Approval, UUID(value["approval_id"]))
    expected = {"approve": "approved", "reject": "rejected", "request_changes": "changes_requested",
                "reissue": "expired"}[value["decision"]]
    if (a is None or str(a.id) != state["approval_id"] or str(a.user_id) != state["user_id"]
            or a.proposal_version != state["proposal_version"] or a.status != expected):
        raise PermissionError("approval decision does not match the approval record")
    upd: dict[str, Any] = {"decision": {"decision": value["decision"], "note": a.decision_note}}
    if value["decision"] == "request_changes":
        upd["change_request"] = a.decision_note or ""
        if value.get("selected_template_id"):
            upd["selected_template_id"] = value["selected_template_id"]
        upd["revision"] = 0
        upd["quality"] = {}
    return upd


def route_after_approval(state: CopilotState) -> str:
    return {"approve": "execute", "reject": "rejected", "request_changes": "brief",
            "reissue": "propose"}[state["decision"]["decision"]]


@agent_node("execute")
async def execute(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    # Permission revalidation: rebuild the principal from the database now, not from the paused state.
    principal = await deps.load_principal(UUID(state["user_id"]))
    await deps.bus.emit(_rid(state), "tool_requested", {"node": "execute", "tool": "create_project_draft",
                                                        "why": "You approved this proposal."})
    res = await deps.executor.execute("create_project_draft", {"approval_id": state["approval_id"]}, principal,
                                      run_id=_rid(state))
    await deps.bus.emit(_rid(state), "tool_completed", {
        "node": "execute", "tool": "create_project_draft", "ok": res.ok, "error_code": res.error_code,
        "replayed": res.replayed, "summary": "Draft created." if res.ok else f"Draft creation failed: {res.error}"})
    if not res.ok:
        raise RuntimeError(f"create_project_draft failed: {res.error_code}")
    return {"result": res.data}


@agent_node("handoff")
async def handoff(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    r = state["result"]
    where = "the mock ssquare studio (demo adapter, not the real studio)" if r["is_mock"] else "ssquare studio"
    text = (f"Draft created in {where}: \"{r['name']}\", {r['page_count']} pages. Project reference: "
            f"{r['project_id']} (revision {r['revision']}). Open path: {r['open_url_path']}.")
    b = CreativeBrief.model_validate(state["brief"])
    suggestions = []
    if b.preferred_styles and not b.personalised_from_memory:
        suggestions.append({"category": "visual_style", "key": "preferred_style",
                            "value": ", ".join(b.preferred_styles)})
    await deps.add_message(UUID(state["conversation_id"]), UUID(state["user_id"]), "assistant", text, _rid(state),
                           {"kind": "handoff", "project": r, "memory_suggestions": suggestions})
    return {"answer": text, "outcome": "completed",
            "result": {**r, "memory_suggestions": suggestions, "proposal_version": state["proposal_version"]}}


@agent_node("rejected", announce=False)
async def rejected(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    text = "Understood. I discarded this proposal and created nothing in ssquare studio."
    await deps.add_message(UUID(state["conversation_id"]), UUID(state["user_id"]), "assistant", text, _rid(state),
                           {"kind": "rejected"})
    return {"answer": text, "outcome": "rejected"}


# ------------------------------------------------------------------ other intents
@agent_node("answer")
async def answer(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    q = state.get("quality") or {}
    if q and not q.get("passed", True):
        msgs = "; ".join(i["message"] for i in q.get("issues", []) if i["severity"] == "error")
        text = f"I couldn't produce a plan that passes the quality checks: {msgs} Tell me how to adjust it."
        outcome = "needs_input"
    elif state.get("brief") and CreativeBrief.model_validate(state["brief"]).needs_clarification:
        text = "I still need: " + " ".join(m["question"] for m in state["brief"]["missing_info"] if m["essential"])
        outcome = "needs_input"
    else:
        a = await deps.llm.structured("general_answer", AssistantAnswer, {"message": state["message"]},
                                      llm_ctx(deps, state, "answer"))
        text, outcome = a.text, "answered"
    await deps.add_message(UUID(state["conversation_id"]), UUID(state["user_id"]), "assistant", text, _rid(state),
                           {"kind": "answer"})
    return {"answer": text, "outcome": outcome}


@agent_node("refuse")
async def refuse(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    text = state.get("input_blocked_reason") or (
        "That's outside what I can help with. I plan Instagram posts, carousels, stories and collages with "
        "ssquare templates, and I only ever access your own projects.")
    await deps.add_message(UUID(state["conversation_id"]), UUID(state["user_id"]), "assistant", text, _rid(state),
                           {"kind": "refusal", "flags": state.get("input_flags", [])})
    return {"answer": text, "outcome": "refused"}


@agent_node("list_projects")
async def list_projects(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    principal = await deps.load_principal(UUID(state["user_id"]))
    await deps.bus.emit(_rid(state), "tool_requested", {"node": "list_projects", "tool": "list_user_projects",
                                                        "why": "You asked to see your projects."})
    res = await deps.executor.execute("list_user_projects", {"limit": 10}, principal, run_id=_rid(state))
    await deps.bus.emit(_rid(state), "tool_completed", {"node": "list_projects", "tool": "list_user_projects",
                                                        "ok": res.ok, "summary": _tool_summary("list_user_projects", res)})
    projects = (res.data or {}).get("projects", [])
    if not res.ok:
        text = "I couldn't reach ssquare studio to list your projects. Please try again."
    elif not projects:
        text = "You have no Copilot drafts yet."
    else:
        text = "Your recent drafts:\n" + "\n".join(f"- {p['name']} ({p['page_count']} pages, {p['id']})"
                                                   for p in projects)
    await deps.add_message(UUID(state["conversation_id"]), UUID(state["user_id"]), "assistant", text, _rid(state),
                           {"kind": "projects", "projects": projects})
    return {"answer": text, "outcome": "answered", "result": {"projects": projects}}


@agent_node("save_preference")
async def save_preference(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    ext = await deps.llm.structured("extract_preferences", PreferenceExtraction, {"message": state["message"]},
                                    llm_ctx(deps, state, "save_preference"))
    allowed = {"visual_style", "colours", "content_format", "typography", "tone"}
    saved = []
    async with deps.db.transaction() as s:
        for p in ext.preferences:
            if p.get("category") in allowed and p.get("key") and p.get("value"):
                await upsert_memory(s, UUID(state["user_id"]), p["category"], p["key"][:60], p["value"][:300],
                                    "explicit")
                saved.append(p)
    text = ("Saved: " + "; ".join(f"{p['category'].replace('_', ' ')} = {p['value']}" for p in saved) +
            ". You can view or delete it under Memory.") if saved else \
        "I didn't find a specific style, colour, format, typography or tone preference to save."
    await deps.add_message(UUID(state["conversation_id"]), UUID(state["user_id"]), "assistant", text, _rid(state),
                           {"kind": "memory", "saved": saved})
    return {"answer": text, "outcome": "answered", "result": {"saved_preferences": saved}}


_ = (select, page_plan)
