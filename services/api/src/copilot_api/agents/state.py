"""Typed workflow state. Values are JSON-serialisable so LangGraph checkpoints can store them;
each agent validates its inputs and outputs with the Pydantic schemas in schemas/creative.py."""

from __future__ import annotations

from typing import Any, TypedDict


class CopilotState(TypedDict, total=False):
    run_id: str
    user_id: str
    conversation_id: str
    message: str
    input_flags: list[str]
    input_blocked_reason: str | None
    history: list[dict[str, Any]]
    conversation_summary: str | None
    preferences: list[dict[str, str]]
    personalization: bool
    previous_brief: dict[str, Any] | None
    has_pending_proposal: bool
    intent: dict[str, Any]
    clarifications: dict[str, str]
    clarification_rounds: int
    brief: dict[str, Any]
    recommendations: dict[str, Any]
    selected_template_id: str | None
    template: dict[str, Any]
    guidelines: list[dict[str, Any]]
    media: list[dict[str, Any]]
    tool_calls: list[dict[str, Any]]
    design: dict[str, Any]
    content: dict[str, Any]
    quality: dict[str, Any]
    revision: int
    change_request: str | None
    proposal_version: int
    proposal: dict[str, Any]
    approval_id: str | None
    decision: dict[str, Any] | None
    result: dict[str, Any] | None
    answer: str | None
    outcome: str
