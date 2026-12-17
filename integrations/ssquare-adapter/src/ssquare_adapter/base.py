"""The one interface every ssquare studio adapter implements."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .models import (
    AdapterInfo,
    DraftPatch,
    MediaMetadata,
    ProjectDetail,
    ProjectDraftCreate,
    ProjectDraftResult,
    ProjectSummary,
    TemplateDetail,
    TemplateQuery,
    TemplateSummary,
    UserContext,
)


class SSquareAdapter(ABC):
    @abstractmethod
    def info(self) -> AdapterInfo: ...

    @abstractmethod
    async def search_templates(self, query: TemplateQuery) -> list[TemplateSummary]: ...

    @abstractmethod
    async def get_template(self, template_id: str) -> TemplateDetail: ...

    @abstractmethod
    async def list_projects(self, ctx: UserContext, limit: int = 20) -> list[ProjectSummary]: ...

    @abstractmethod
    async def get_project(self, ctx: UserContext, project_id: str) -> ProjectDetail: ...

    @abstractmethod
    async def search_media(self, ctx: UserContext, text: str | None, limit: int = 20) -> list[MediaMetadata]: ...

    @abstractmethod
    async def create_project_draft(
        self, ctx: UserContext, request: ProjectDraftCreate, idempotency_key: str
    ) -> ProjectDraftResult: ...

    @abstractmethod
    async def update_project_draft(
        self, ctx: UserContext, project_id: str, patch: DraftPatch, expected_revision: int
    ) -> ProjectDraftResult: ...
