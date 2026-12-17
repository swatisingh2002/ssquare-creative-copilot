from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select

from ..auth.principal import Principal
from ..db.models import UserMemory
from ..deps import AppDeps
from ..schemas.api import MemoryIn, MemoryOut
from ..services.audit import audit
from ..services.memory import list_memories, upsert_memory
from .deps import as_uuid, get_deps, require_web

router = APIRouter(prefix="/api/v1/memories", tags=["memory"])


@router.get("", response_model=list[MemoryOut])
async def list_(p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    async with deps.db.transaction() as s:
        return await list_memories(s, p.user_id)


@router.put("", response_model=MemoryOut)
async def upsert(body: MemoryIn, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    try:
        async with deps.db.transaction() as s:
            m = await upsert_memory(s, p.user_id, body.category, body.key, body.value, "confirmed_suggestion"
                                    if body.key.startswith("preferred_") else "explicit")
            await audit(s, user_id=p.user_id, action="memory.upsert", outcome="success", target_type="memory",
                        target_id=str(m.id))
            return m
    except ValueError as e:
        raise HTTPException(422, {"code": "memory_limit", "message": str(e)}) from e


@router.delete("/{memory_id}", status_code=204)
async def delete_one(memory_id: str, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    async with deps.db.transaction() as s:
        res = await s.execute(delete(UserMemory).where(UserMemory.id == as_uuid(memory_id),
                                                       UserMemory.user_id == p.user_id))
        if not res.rowcount:
            raise HTTPException(404, {"code": "not_found", "message": "Memory not found."})
        await audit(s, user_id=p.user_id, action="memory.delete", outcome="success", target_type="memory",
                    target_id=memory_id)


@router.delete("", status_code=204)
async def delete_all(p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    async with deps.db.transaction() as s:
        await s.execute(delete(UserMemory).where(UserMemory.user_id == p.user_id))
        await audit(s, user_id=p.user_id, action="memory.delete_all", outcome="success")


_ = select
