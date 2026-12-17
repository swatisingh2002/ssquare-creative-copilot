"""Private guest sessions for the public demo: each visitor gets a throwaway account of their own, so no two
visitors ever share conversations, memories or drafts. Guests and everything they own are deleted after
GUEST_TTL_HOURS (database rows cascade; mock studio projects and LangGraph checkpoints are removed here)."""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import delete, select

from ..auth.security import hash_password, new_token
from ..db.base import utcnow
from ..db.models import MockStudioProject, User, WorkflowRun

log = logging.getLogger(__name__)
GUEST_DOMAIN = "guest.ssquare.invalid"  # .invalid is reserved (RFC 2606): it can never receive mail


async def create_guest(deps) -> User:
    async with deps.db.transaction() as s:
        u = User(email=f"guest-{new_token()[:12].lower()}@{GUEST_DOMAIN}", display_name="Guest",
                 password_hash=hash_password(new_token()), is_demo=True, studio_user_id="")
        s.add(u)
        await s.flush()
        u.studio_user_id = f"usr_guest_{u.id.hex[:12]}"
    return u


async def purge_expired_guests(deps, checkpointer=None) -> int:
    cutoff = utcnow() - timedelta(hours=deps.settings.guest_ttl_hours)
    async with deps.db.transaction() as s:
        rows = (await s.execute(select(User.id, User.studio_user_id).where(
            User.email.like(f"%@{GUEST_DOMAIN}"), User.created_at < cutoff))).all()
        if not rows:
            return 0
        ids = [r.id for r in rows]
        run_ids = (await s.execute(select(WorkflowRun.id).where(WorkflowRun.user_id.in_(ids)))).scalars().all()
        await s.execute(delete(MockStudioProject).where(MockStudioProject.owner.in_([r.studio_user_id for r in rows])))
        await s.execute(delete(User).where(User.id.in_(ids)))
    if checkpointer is not None:
        for rid in run_ids:
            await checkpointer.adelete_thread(str(rid))
    log.info("purged expired guests", extra={"count": len(ids)})
    return len(ids)
