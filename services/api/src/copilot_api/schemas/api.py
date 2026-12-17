"""Request/response models of the HTTP API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)
    display_name: str = Field(min_length=1, max_length=80)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    display_name: str
    role: str
    is_demo: bool
    personalization_enabled: bool
    memory_retention_days: int
    created_at: datetime


class UserSettingsIn(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    personalization_enabled: bool | None = None
    memory_retention_days: int | None = Field(default=None, ge=7, le=365)


class ConversationIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    summary: str | None
    created_at: datetime
    updated_at: datetime


class MessageIn(BaseModel):
    content: str = Field(min_length=1)

    @field_validator("content")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("message is empty")
        return v


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    role: str
    content: str
    workflow_run_id: UUID | None
    created_at: datetime
    meta: dict[str, Any] = {}


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    conversation_id: UUID
    status: str
    current_node: str | None
    intent: str | None
    state_snapshot: dict[str, Any]
    result: dict[str, Any] | None
    error: str | None
    proposal_version: int
    retry_count: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    created_at: datetime
    completed_at: datetime | None


class SendMessageOut(BaseModel):
    message: MessageOut
    run: RunOut


class MemoryIn(BaseModel):
    category: Literal["visual_style", "colours", "content_format", "typography", "tone", "other"]
    key: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9_]+$")
    value: str = Field(min_length=1, max_length=300)


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    category: str
    key: str
    value: str
    source: str
    created_at: datetime
    updated_at: datetime
    expires_at: datetime | None


class ApiTokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scopes: list[Literal["templates:read", "projects:read", "media:read", "drafts:write"]] = Field(min_length=1)
    ttl_days: int = Field(default=30, ge=1, le=90)


class ApiTokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    token_prefix: str
    scopes: list[str]
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiTokenCreated(ApiTokenOut):
    token: str = Field(description="Shown once. Only a hash is stored.")
