"""Application dependency container, built once at startup (and per test)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import select
from ssquare_adapter import MockSSquareAdapter, SSquareAdapter, SSquareAPIAdapter

from .auth.principal import ALL_SCOPES, Principal
from .config import Settings
from .db.base import Database
from .db.models import Message, User
from .events.bus import EventBus
from .guardrails.limits import RateLimiter
from .llm.base import LLMClient, LLMProvider
from .llm.mock_provider import MockLLMProvider
from .rag.embeddings import Embedder, HashEmbedder
from .rag.retriever import HybridRetriever
from .services.mock_store import SqlMockProjectStore


@dataclass
class AppDeps:
    settings: Settings
    db: Database
    bus: EventBus
    llm: LLMClient
    embedder: Embedder
    retriever: HybridRetriever
    adapter: SSquareAdapter
    limiter: RateLimiter = field(default_factory=RateLimiter)
    executor: Any = None
    runner: Any = None

    async def load_principal(self, user_id: UUID, caller: str = "agent") -> Principal:
        async with self.db.session() as s:
            u = (await s.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if u is None:
            raise PermissionError("user no longer exists")
        return Principal(u.id, u.studio_user_id, u.email, u.role, caller, frozenset(ALL_SCOPES))

    async def add_message(self, conversation_id: UUID, user_id: UUID, role: str, content: str,
                          run_id: UUID | None = None, meta: dict | None = None) -> Message:
        async with self.db.transaction() as s:
            m = Message(conversation_id=conversation_id, user_id=user_id, role=role, content=content,
                        workflow_run_id=run_id, meta=meta or {})
            s.add(m)
            await s.flush()
            return m


def build_deps(settings: Settings, provider: LLMProvider | None = None, embedder: Embedder | None = None,
               adapter: SSquareAdapter | None = None) -> AppDeps:
    db = Database(settings.async_database_url)
    if provider is None:
        if settings.llm_provider == "openai":
            from .llm.openai_provider import OpenAIProvider

            provider = OpenAIProvider(settings.openai_api_key.get_secret_value(), settings.openai_model,
                                      settings.llm_max_output_tokens)
        elif settings.llm_provider in ("ollama", "groq"):
            from .llm.openai_provider import free_provider

            provider = free_provider(settings)
        else:
            provider = MockLLMProvider()
    if embedder is None:
        if settings.embedding_provider == "openai":
            from .rag.embeddings import OpenAIEmbedder

            embedder = OpenAIEmbedder(settings.openai_api_key.get_secret_value(), settings.openai_embedding_model)
        else:
            embedder = HashEmbedder()
    if adapter is None:
        adapter = (SSquareAPIAdapter(settings.ssquare_api_base_url, settings.tool_timeout_s)
                   if settings.ssquare_adapter == "api" else MockSSquareAdapter(SqlMockProjectStore(db)))
    deps = AppDeps(settings=settings, db=db, bus=EventBus(db),
                   llm=LLMClient(provider, settings.llm_timeout_s, settings.llm_max_retries), embedder=embedder,
                   retriever=HybridRetriever(embedder), adapter=adapter)
    from .tools import definitions  # noqa: F401  (registers tools)
    from .tools.executor import ToolExecutor

    deps.executor = ToolExecutor(deps)
    return deps
