"""Test-only fault injection for end-to-end tests. Mounted only when APP_ENV=test."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..deps import AppDeps
from ..llm.mock_provider import FaultyProvider
from .deps import get_deps

router = APIRouter(prefix="/api/v1/_test", tags=["testing"], include_in_schema=False)


class FaultIn(BaseModel):
    task: str = Field(pattern=r"^[a-z_]+$")
    count: int = Field(ge=0, le=10)


@router.post("/faults")
async def inject(body: FaultIn, deps: AppDeps = Depends(get_deps)):
    p = deps.llm.provider
    if not isinstance(p, FaultyProvider):
        p = FaultyProvider(p, {})
        deps.llm.provider = p
    p.failures[body.task] = body.count
    return {"ok": True, "failures": p.failures}
