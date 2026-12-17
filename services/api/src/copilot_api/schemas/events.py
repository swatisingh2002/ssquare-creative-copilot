"""Versioned workflow events streamed over SSE. Payloads are user-safe: no chain-of-thought."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

EVENT_SCHEMA_VERSION = 1
EventType = Literal[
    "workflow_started", "agent_started", "agent_progress", "tool_requested", "tool_completed",
    "approval_required", "workflow_paused", "workflow_resumed", "workflow_completed", "workflow_failed",
]
EVENT_TYPES: tuple[str, ...] = EventType.__args__  # type: ignore[attr-defined]


class WorkflowEvent(BaseModel):
    id: str = Field(description="<run_id>:<seq>, used as the SSE id for reconnection")
    run_id: str
    seq: int
    type: EventType
    v: int = EVENT_SCHEMA_VERSION
    ts: str
    data: dict[str, Any]
