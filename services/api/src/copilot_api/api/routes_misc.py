from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import select

from ssquare_adapter import NotFound
from ssquare_adapter.catalogue import all_templates, catalogue_version

from ..auth.principal import Principal
from ..auth.security import new_token, token_hash
from ..db.base import utcnow
from ..db.models import ApiToken, AuditEvent, EvaluationRun, WorkflowRun
from ..deps import AppDeps
from ..schemas.api import ApiTokenCreated, ApiTokenIn, ApiTokenOut, RunOut
from ..services.audit import audit
from ..tools.registry import REGISTRY
from .deps import as_uuid, get_deps, get_principal, require_web

router = APIRouter(prefix="/api/v1", tags=["catalogue", "projects", "tools"])


@router.get("/templates")
async def templates(p: Principal = Depends(get_principal), deps: AppDeps = Depends(get_deps)):
    return {"catalogue_version": catalogue_version(), "templates": [
        t.model_dump(include={"id", "name", "description", "category", "style", "project_type", "page_count",
                               "aspect", "tags", "thumbnail_urls", "width", "height"}) for t in all_templates()]}


@router.get("/templates/{template_id}")
async def template_detail(template_id: str, p: Principal = Depends(get_principal), deps: AppDeps = Depends(get_deps)):
    try:
        t = await deps.adapter.get_template(template_id)
    except NotFound as e:
        raise HTTPException(404, {"code": "not_found", "message": "Template not found."}) from e
    return t.model_dump(exclude={"document"})


@router.get("/projects")
async def projects(p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    res = await deps.executor.execute("list_user_projects", {"limit": 50}, p)
    if not res.ok:
        raise HTTPException(502, {"code": res.error_code, "message": res.error})
    return res.data


@router.get("/projects/{project_id}")
async def project(project_id: str, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    res = await deps.executor.execute("get_project_details", {"project_id": project_id}, p)
    if not res.ok:
        code = 404 if res.error_code in ("not_found", "invalid_arguments") else 502
        raise HTTPException(code, {"code": res.error_code, "message": res.error})
    return res.data


@router.get("/runs", response_model=list[RunOut])
async def recent_runs(p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    async with deps.db.session() as s:
        return (await s.execute(select(WorkflowRun).where(WorkflowRun.user_id == p.user_id)
                                .order_by(WorkflowRun.created_at.desc()).limit(50))).scalars().all()


# ------------------------------------------------------------------ API tokens for the MCP server
@router.get("/tokens", response_model=list[ApiTokenOut])
async def list_tokens(p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    async with deps.db.session() as s:
        return (await s.execute(select(ApiToken).where(ApiToken.user_id == p.user_id)
                                .order_by(ApiToken.created_at.desc()))).scalars().all()


@router.post("/tokens", response_model=ApiTokenCreated, status_code=201)
async def create_token(body: ApiTokenIn, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    raw = new_token("ssq_pat_")
    scopes = sorted(set(body.scopes) | ({"drafts:propose"} if "drafts:write" in body.scopes else set()))
    async with deps.db.transaction() as s:
        t = ApiToken(user_id=p.user_id, name=body.name, token_hash=token_hash(raw), token_prefix=raw[:12],
                     scopes=scopes, expires_at=utcnow() + timedelta(days=body.ttl_days))
        s.add(t)
        await s.flush()
        await audit(s, user_id=p.user_id, action="token.create", outcome="success", target_type="api_token",
                    target_id=str(t.id), details={"scopes": scopes})
        return ApiTokenCreated(**ApiTokenOut.model_validate(t).model_dump(), token=raw)


@router.delete("/tokens/{token_id}", status_code=204)
async def revoke_token(token_id: str, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    async with deps.db.transaction() as s:
        t = (await s.execute(select(ApiToken).where(ApiToken.id == as_uuid(token_id),
                                                    ApiToken.user_id == p.user_id))).scalar_one_or_none()
        if t is None:
            raise HTTPException(404, {"code": "not_found", "message": "Token not found."})
        t.revoked_at = utcnow()
        await audit(s, user_id=p.user_id, action="token.revoke", outcome="success", target_type="api_token",
                    target_id=token_id)


# ------------------------------------------------------------------ tool gateway (used by the MCP server)
@router.get("/tools")
async def list_tools(p: Principal = Depends(get_principal)):
    return [{"name": s.name, "description": s.description, "scope": s.scope, "mutates": s.mutates,
             "requires_approval": s.requires_approval, "allowed": p.has(s.scope),
             "input_schema": s.args_model.model_json_schema()} for s in REGISTRY.values()]


@router.post("/tools/{tool_name}")
async def call_tool(tool_name: str, args: dict[str, Any] = Body(default_factory=dict),
                    p: Principal = Depends(get_principal), deps: AppDeps = Depends(get_deps)):
    ok, retry = deps.limiter.check(f"tool:{p.user_id}", deps.settings.rate_limit_per_minute, 60)
    if not ok:
        raise HTTPException(429, {"code": "rate_limited", "message": f"Retry in {retry}s."})
    res = await deps.executor.execute(tool_name, args, p)
    return {"ok": res.ok, "tool": res.tool, "data": res.data, "error_code": res.error_code, "error": res.error,
            "attempts": res.attempts, "replayed": res.replayed, "execution_id": res.execution_id,
            "untrusted_content": True}


# ------------------------------------------------------------------ audit and evals (read-only)
@router.get("/audit")
async def my_audit(p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    async with deps.db.session() as s:
        rows = (await s.execute(select(AuditEvent).where(AuditEvent.user_id == p.user_id)
                                .order_by(AuditEvent.id.desc()).limit(100))).scalars().all()
    return [{"action": r.action, "outcome": r.outcome, "actor_type": r.actor_type, "target_type": r.target_type,
             "target_id": r.target_id, "details": r.details, "at": r.created_at.isoformat()} for r in rows]


@router.get("/evals")
async def evals(p: Principal = Depends(get_principal), deps: AppDeps = Depends(get_deps)):
    async with deps.db.session() as s:
        rows = (await s.execute(select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(20))).scalars()
        return [{"suite": r.suite, "dataset_version": r.dataset_version, "git_sha": r.git_sha, "metrics": r.metrics,
                 "passed": r.passed, "duration_s": r.duration_s, "at": r.created_at.isoformat()} for r in rows]
