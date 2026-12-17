"""Explicitly registered, typed tools. Nothing else is callable by an agent or an MCP client."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

ID = r"^[A-Za-z0-9_\-]{1,80}$"


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchTemplatesArgs(_Args):
    query: str = Field(min_length=1, max_length=300)
    project_type: str | None = Field(default=None, pattern=r"^(design|carousel|collage|photo)$")
    style: str | None = Field(default=None, pattern=r"^[a-z]{3,12}$")
    limit: int = Field(default=5, ge=1, le=10)


class TemplateIdArgs(_Args):
    template_id: str = Field(pattern=r"^tpl_[a-z0-9_]{1,60}$")


class ListProjectsArgs(_Args):
    limit: int = Field(default=10, ge=1, le=50)


class ProjectIdArgs(_Args):
    project_id: str = Field(pattern=ID)


class SearchMediaArgs(_Args):
    query: str | None = Field(default=None, max_length=200)
    limit: int = Field(default=10, ge=1, le=30)


class ApprovedActionArgs(_Args):
    """Writes take only an approval id. The exact parameters come from the approval record, so a caller
    (model, MCP client or tampered request) cannot change what the user approved."""

    approval_id: str = Field(pattern=r"^[0-9a-f\-]{36}$")


class ProposeDraftArgs(_Args):
    name: str = Field(min_length=1, max_length=120)
    template_id: str = Field(pattern=r"^tpl_[a-z0-9_]{1,60}$")
    slides: list[dict[str, str]] = Field(min_length=1, max_length=10)


class ProposeDraftUpdateArgs(_Args):
    project_id: str = Field(pattern=ID)
    expected_revision: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    text_updates: dict[str, str] | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[_Args]
    scope: str
    mutates: bool
    requires_approval: bool
    timeout_s: float
    max_attempts: int
    handler: Callable[..., Awaitable[dict[str, Any]]]


REGISTRY: dict[str, ToolSpec] = {}


def register(spec: ToolSpec) -> ToolSpec:
    if spec.name in REGISTRY:
        raise ValueError(f"tool {spec.name} already registered")
    if spec.mutates and not spec.requires_approval:
        raise ValueError("mutating tools must require approval")
    REGISTRY[spec.name] = spec
    return spec
