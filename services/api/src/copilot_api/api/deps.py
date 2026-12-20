from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select

from ..auth.principal import ALL_SCOPES, Principal
from ..auth.security import token_hash
from ..db.models import ApiToken, AuthSession, User
from ..deps import AppDeps

SESSION_COOKIE = "ssq_session"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "ssquare-copilot"


def get_deps(request: Request) -> AppDeps:
    return request.app.state.deps


async def get_principal(request: Request, deps: AppDeps = Depends(get_deps)) -> Principal:
    """Identity comes only from a verified session cookie or API token, never from request fields."""
    now = datetime.now(UTC)
    auth = request.headers.get("authorization", "")
    async with deps.db.session() as s:
        if auth.lower().startswith("bearer "):
            tok = auth[7:].strip()
            row = (await s.execute(select(ApiToken, User).join(User, User.id == ApiToken.user_id).where(
                ApiToken.token_hash == token_hash(tok)))).first()
            if not row or row[0].revoked_at or row[0].expires_at <= now:
                raise HTTPException(401, {"code": "invalid_token", "message": "Invalid or expired token."})
            t, u = row
            t.last_used_at = now
            await s.commit()
            return Principal(u.id, u.studio_user_id, u.email, u.role, "mcp", frozenset(t.scopes))
        cookie = request.cookies.get(SESSION_COOKIE)
        if not cookie:
            raise HTTPException(401, {"code": "not_authenticated", "message": "Sign in first."})
        row = (await s.execute(select(AuthSession, User).join(User, User.id == AuthSession.user_id).where(
            AuthSession.token_hash == token_hash(cookie)))).first()
        if not row or row[0].revoked_at or row[0].expires_at <= now:
            raise HTTPException(401, {"code": "session_expired", "message": "Your session expired. Sign in again."})
        sess, u = row
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise HTTPException(403, {"code": "csrf", "message": "Missing CSRF header."})
    return Principal(u.id, u.studio_user_id, u.email, u.role, "web", frozenset(ALL_SCOPES), sess.id)


def require_csrf_header(request: Request) -> None:
    """For the sign-in endpoints, which run before there is a session: a cross-site form cannot set this header, so
    another site cannot sign a visitor in (or out of their own account) behind their back."""
    if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise HTTPException(403, {"code": "csrf", "message": "Missing CSRF header."})


def require_web(p: Principal = Depends(get_principal)) -> Principal:
    if p.caller != "web":
        raise HTTPException(403, {"code": "web_session_required", "message": "This action needs a signed-in user."})
    return p


def rate_limit(bucket: str, per_minute_attr: str = "rate_limit_per_minute"):
    async def dep(request: Request, p: Principal = Depends(get_principal), deps: AppDeps = Depends(get_deps)):
        limit = getattr(deps.settings, per_minute_attr)
        ok, retry = deps.limiter.check(f"{bucket}:{p.user_id}", limit, 60)
        if not ok:
            raise HTTPException(429, {"code": "rate_limited", "message": f"Too many requests. Retry in {retry}s."},
                                headers={"Retry-After": str(int(retry) + 1)})
        return p
    return dep


def as_uuid(v: str) -> UUID:
    try:
        return UUID(v)
    except ValueError as e:
        raise HTTPException(404, {"code": "not_found", "message": "Not found."}) from e
