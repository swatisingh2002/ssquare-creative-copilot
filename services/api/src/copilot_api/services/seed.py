from __future__ import annotations

from sqlalchemy import select

from ..auth.security import hash_password
from ..db.models import User

DEMO_USERS = [("demo@ssquare.studio", "Demo Creator", "usr_demo_creator"),
              ("demo2@ssquare.studio", "Second Demo User", "usr_demo_second")]


async def seed_demo_users(deps) -> int:
    pw = deps.settings.demo_user_password.get_secret_value()
    created = 0
    async with deps.db.transaction() as s:
        for email, name, sid in DEMO_USERS:
            if (await s.execute(select(User.id).where(User.email == email))).first():
                continue
            s.add(User(email=email, display_name=name, password_hash=hash_password(pw), is_demo=True,
                       studio_user_id=sid))
            created += 1
    return created
