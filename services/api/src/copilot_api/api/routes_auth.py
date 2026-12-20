from __future__ import annotations

import hmac
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select, update

from ..auth.principal import Principal
from ..auth.security import hash_password, new_token, token_hash, verify_password
from ..db.base import utcnow
from ..db.models import AuthSession, LlmCall, User
from ..deps import AppDeps
from ..guardrails.limits import usage_today
from ..schemas.api import LoginIn, RegisterIn, UserOut, UserSettingsIn
from ..services.audit import audit
from .deps import SESSION_COOKIE, get_deps, get_principal, require_csrf_header, require_web

router = APIRouter(prefix="/api/v1", tags=["auth"])


def _client_ip(request: Request) -> str:
    """The caller's IP for per-IP limits. Never the leftmost X-Forwarded-For entry, which the caller can forge."""
    settings = request.app.state.deps.settings
    secret = settings.proxy_shared_secret.get_secret_value() if settings.proxy_shared_secret else ""
    sent = request.headers.get("x-copilot-proxy-secret", "")
    if secret and sent and hmac.compare_digest(sent, secret):
        ip = request.headers.get("x-copilot-client-ip", "").strip()
        if ip:
            return ip
    hops = settings.trusted_proxy_hops
    parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if hops and len(parts) >= hops:
        return parts[-hops]
    return request.client.host if request.client else "unknown"


async def _start_session(deps: AppDeps, user: User, request: Request, response: Response,
                         ttl_hours: int | None = None) -> None:
    token = new_token()
    ttl = min(ttl_hours or deps.settings.session_ttl_hours, deps.settings.session_ttl_hours)
    async with deps.db.transaction() as s:
        s.add(AuthSession(user_id=user.id, token_hash=token_hash(token),
                          expires_at=utcnow() + timedelta(hours=ttl),
                          user_agent=(request.headers.get("user-agent") or "")[:200]))
        await audit(s, user_id=user.id, action="auth.login", outcome="success")
    response.set_cookie(SESSION_COOKIE, token, httponly=True, secure=deps.settings.cookie_secure, samesite="lax",
                        max_age=ttl * 3600, path="/")


@router.post("/auth/register", response_model=UserOut, status_code=201, dependencies=[Depends(require_csrf_header)])
async def register(body: RegisterIn, request: Request, response: Response, deps: AppDeps = Depends(get_deps)):
    if not deps.settings.allow_registration:
        raise HTTPException(403, {"code": "registration_closed", "message": "Registration is closed; use a demo account."})
    ok, _ = deps.limiter.check(f"register:{_client_ip(request)}", deps.settings.registrations_per_hour_per_ip, 3600)
    if not ok:
        raise HTTPException(429, {"code": "rate_limited", "message": "Too many sign-ups from this address."})
    email = body.email.lower()
    async with deps.db.transaction() as s:
        if (await s.execute(select(User.id).where(User.email == email))).first():
            raise HTTPException(409, {"code": "email_taken", "message": "That email is already registered."})
        u = User(email=email, display_name=body.display_name.strip(), password_hash=hash_password(body.password),
                 studio_user_id="")
        s.add(u)
        await s.flush()
        u.studio_user_id = f"usr_{u.id.hex[:16]}"
        await audit(s, user_id=u.id, action="auth.register", outcome="success")
    await _start_session(deps, u, request, response)
    return u


@router.post("/auth/guest", response_model=UserOut, status_code=201, dependencies=[Depends(require_csrf_header)])
async def guest(request: Request, response: Response, deps: AppDeps = Depends(get_deps)):
    """Start a private demo session with a throwaway account (deleted after GUEST_TTL_HOURS)."""
    from ..services.guests import create_guest, purge_expired_guests

    if not deps.settings.allow_guest_sessions:
        raise HTTPException(403, {"code": "guests_closed", "message": "Guest sessions are turned off here."})
    ok, _ = deps.limiter.check(f"guest:{_client_ip(request)}", deps.settings.guests_per_hour_per_ip, 3600)
    if not ok:
        raise HTTPException(429, {"code": "rate_limited", "message": "Too many guest sessions from this address."})
    await purge_expired_guests(deps, getattr(deps.runner, "checkpointer", None))
    u = await create_guest(deps)
    await _start_session(deps, u, request, response, ttl_hours=deps.settings.guest_ttl_hours)
    return u


@router.post("/auth/login", response_model=UserOut, dependencies=[Depends(require_csrf_header)])
async def login(body: LoginIn, request: Request, response: Response, deps: AppDeps = Depends(get_deps)):
    ok, retry = deps.limiter.check(f"login:{_client_ip(request)}", 10, 60)
    if not ok:
        raise HTTPException(429, {"code": "rate_limited", "message": f"Too many attempts. Retry in {retry}s."})
    async with deps.db.session() as s:
        u = (await s.execute(select(User).where(User.email == body.email.lower()))).scalar_one_or_none()
    if not verify_password(u.password_hash if u else None, body.password) or u is None:
        async with deps.db.transaction() as s:
            await audit(s, user_id=u.id if u else None, action="auth.login", outcome="denied")
        raise HTTPException(401, {"code": "invalid_credentials", "message": "Email or password is incorrect."})
    await _start_session(deps, u, request, response)
    return u


@router.post("/auth/logout", status_code=204)
async def logout(response: Response, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    async with deps.db.transaction() as s:
        await s.execute(update(AuthSession).where(AuthSession.id == p.session_id).values(revoked_at=utcnow()))
        await audit(s, user_id=p.user_id, action="auth.logout", outcome="success")
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me", response_model=UserOut)
async def me(p: Principal = Depends(get_principal), deps: AppDeps = Depends(get_deps)):
    async with deps.db.session() as s:
        return await s.get(User, p.user_id)


@router.patch("/me", response_model=UserOut)
async def update_me(body: UserSettingsIn, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    async with deps.db.transaction() as s:
        u = await s.get(User, p.user_id)
        for k, v in body.model_dump(exclude_none=True).items():
            setattr(u, k, v)
        await audit(s, user_id=p.user_id, action="settings.update", outcome="success",
                    details=body.model_dump(exclude_none=True))
        return u


@router.get("/me/usage")
async def my_usage(p: Principal = Depends(get_principal), deps: AppDeps = Depends(get_deps)):
    async with deps.db.session() as s:
        tokens, cost = await usage_today(s, p.user_id)
        calls = (await s.execute(select(func.count()).select_from(LlmCall).where(LlmCall.user_id == p.user_id))
                 ).scalar_one()
    st = deps.settings
    return {"today": {"tokens": tokens, "cost_usd": round(cost, 6)},
            "limits": {"daily_tokens": st.daily_token_budget_per_user, "daily_cost_usd": st.daily_cost_budget_usd_per_user,
                       "messages_per_minute": st.rate_limit_per_minute,
                       "workflows_per_hour": st.workflow_rate_limit_per_hour,
                       "max_message_chars": st.max_message_chars},
            "model": {"provider": deps.llm.provider.name, "model": deps.llm.model,
                      "embedding_model": deps.embedder.model_id},
            "adapter": deps.adapter.info().model_dump(), "total_llm_calls": calls}
