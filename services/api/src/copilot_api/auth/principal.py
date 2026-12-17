from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

ALL_SCOPES = ("templates:read", "projects:read", "media:read", "drafts:write", "drafts:propose")


@dataclass(frozen=True)
class Principal:
    """The authenticated caller. Built only from a verified session or token, never from request input."""

    user_id: UUID
    studio_user_id: str
    email: str
    role: str
    caller: str  # "web" | "mcp" | "agent"
    scopes: frozenset[str] = field(default_factory=lambda: frozenset(ALL_SCOPES))
    session_id: UUID | None = None

    def has(self, scope: str) -> bool:
        return scope in self.scopes

    def as_agent(self) -> Principal:
        return Principal(self.user_id, self.studio_user_id, self.email, self.role, "agent", self.scopes,
                         self.session_id)
