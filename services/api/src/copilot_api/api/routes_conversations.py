from __future__ import annotations

import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select

from ..approvals.service import ApprovalError, decide
from ..auth.principal import Principal
from ..db.models import Approval, Conversation, Message, WorkflowRun
from ..deps import AppDeps
from ..guardrails.limits import BudgetExceeded, active_runs, check_budget
from ..schemas.api import ConversationIn, ConversationOut, MessageIn, MessageOut, RunOut, SendMessageOut
from ..services.audit import audit
from .deps import as_uuid, get_deps, rate_limit, require_web

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])
APPROVAL_WORDS = re.compile(r"^\s*(yes|yep|ok(ay)?|approve[ds]?|go ahead|looks good|lgtm|ship it|do it|confirm(ed)?|"
                            r"sure)\b", re.I)


async def owned_conversation(deps: AppDeps, user_id: UUID, conversation_id: str) -> Conversation:
    async with deps.db.session() as s:
        c = (await s.execute(select(Conversation).where(Conversation.id == as_uuid(conversation_id),
                                                        Conversation.user_id == user_id))).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, {"code": "not_found", "message": "Conversation not found."})
    return c


@router.get("", response_model=list[ConversationOut])
async def list_conversations(p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    async with deps.db.session() as s:
        return (await s.execute(select(Conversation).where(Conversation.user_id == p.user_id,
                                                           Conversation.archived_at.is_(None))
                                .order_by(Conversation.updated_at.desc()).limit(100))).scalars().all()


@router.post("", response_model=ConversationOut, status_code=201)
async def create_conversation(body: ConversationIn, p: Principal = Depends(require_web),
                              deps: AppDeps = Depends(get_deps)):
    async with deps.db.transaction() as s:
        c = Conversation(user_id=p.user_id, title=(body.title or "New creative request").strip()[:120])
        s.add(c)
        await s.flush()
        return c


@router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation(conversation_id: str, p: Principal = Depends(require_web),
                           deps: AppDeps = Depends(get_deps)):
    return await owned_conversation(deps, p.user_id, conversation_id)


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: str, p: Principal = Depends(require_web),
                              deps: AppDeps = Depends(get_deps)):
    c = await owned_conversation(deps, p.user_id, conversation_id)
    async with deps.db.transaction() as s:
        await s.execute(delete(Conversation).where(Conversation.id == c.id, Conversation.user_id == p.user_id))
        await audit(s, user_id=p.user_id, action="conversation.delete", outcome="success",
                    target_type="conversation", target_id=str(c.id))


@router.get("/{conversation_id}/messages", response_model=list[MessageOut])
async def list_messages(conversation_id: str, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    c = await owned_conversation(deps, p.user_id, conversation_id)
    async with deps.db.session() as s:
        return (await s.execute(select(Message).where(Message.conversation_id == c.id, Message.user_id == p.user_id)
                                .order_by(Message.created_at))).scalars().all()


@router.get("/{conversation_id}/runs", response_model=list[RunOut])
async def list_runs(conversation_id: str, p: Principal = Depends(require_web), deps: AppDeps = Depends(get_deps)):
    c = await owned_conversation(deps, p.user_id, conversation_id)
    async with deps.db.session() as s:
        return (await s.execute(select(WorkflowRun).where(WorkflowRun.conversation_id == c.id,
                                                          WorkflowRun.user_id == p.user_id)
                                .order_by(WorkflowRun.created_at))).scalars().all()


@router.post("/{conversation_id}/messages", response_model=SendMessageOut, status_code=202)
async def send_message(conversation_id: str, body: MessageIn, p: Principal = Depends(rate_limit("message")),
                       deps: AppDeps = Depends(get_deps)):
    if p.caller != "web":
        raise HTTPException(403, {"code": "web_session_required", "message": "Sign in to chat."})
    st = deps.settings
    if len(body.content) > st.max_message_chars:
        raise HTTPException(413, {"code": "message_too_long",
                                  "message": f"Messages are limited to {st.max_message_chars} characters."})
    conv = await owned_conversation(deps, p.user_id, conversation_id)
    async with deps.db.session() as s:
        paused = (await s.execute(select(WorkflowRun).where(
            WorkflowRun.conversation_id == conv.id, WorkflowRun.user_id == p.user_id,
            WorkflowRun.status.in_(("awaiting_input", "awaiting_approval")), WorkflowRun.intent != "mcp_proposal")
            .order_by(WorkflowRun.created_at.desc()))).scalars().first()
    if paused is not None and paused.id not in deps.runner.tasks:
        # Answering a question or asking for changes runs the model again: same daily budget as a new message.
        async with deps.db.session() as s:
            try:
                await check_budget(s, p.user_id, st.daily_token_budget_per_user, st.daily_cost_budget_usd_per_user)
            except BudgetExceeded as e:
                raise HTTPException(429, {"code": "budget_exceeded", "message": str(e)}) from e
        msg = await deps.add_message(conv.id, p.user_id, "user", body.content, paused.id)
        if paused.status == "awaiting_input":
            await deps.runner.resume(paused.id, {"free_text": body.content[:500]})
        else:
            async with deps.db.transaction() as s:
                a = (await s.execute(select(Approval).where(Approval.run_id == paused.id,
                                                            Approval.status == "pending"))).scalar_one_or_none()
                if a is not None and APPROVAL_WORDS.search(body.content):
                    # Never infer approval from conversation text.
                    await audit(s, user_id=p.user_id, action="approval.chat_text_ignored", outcome="blocked",
                                target_type="approval", target_id=str(a.id))
                    a = None
                    reply = ("I can't take approval from a chat message. Review the proposal and press Approve "
                             "in the proposal card or the Approval Centre.")
                elif a is not None:
                    try:
                        await decide(s, approval_id=a.id, user_id=p.user_id, decision="request_changes",
                                     proposal_version=a.proposal_version, note=body.content[:1000], via="chat")
                    except ApprovalError:
                        a = None
                    reply = None
                else:
                    reply = "This proposal expired. Use Re-issue in the Approval Centre to get a fresh one."
            if a is not None:
                await deps.runner.resume(paused.id, {"decision": "request_changes", "approval_id": str(a.id)})
            elif reply:
                await deps.add_message(conv.id, p.user_id, "assistant", reply, paused.id, {"kind": "notice"})
        async with deps.db.session() as s:
            run = await s.get(WorkflowRun, paused.id)
        return SendMessageOut(message=MessageOut.model_validate(msg), run=RunOut.model_validate(run))
    ok, retry = deps.limiter.check(f"workflow:{p.user_id}", st.workflow_rate_limit_per_hour, 3600)
    if not ok:
        raise HTTPException(429, {"code": "workflow_rate_limited", "message": f"Workflow limit reached. Retry in {int(retry)}s."})
    async with deps.db.session() as s:
        try:
            await check_budget(s, p.user_id, st.daily_token_budget_per_user, st.daily_cost_budget_usd_per_user)
        except BudgetExceeded as e:
            raise HTTPException(429, {"code": "budget_exceeded", "message": str(e)}) from e
        if await active_runs(s, p.user_id) >= st.max_concurrent_workflows_per_user:
            raise HTTPException(429, {"code": "too_many_active", "message": "Wait for your running workflow to finish."})
    async with deps.db.transaction() as s:
        c = await s.get(Conversation, conv.id)
        m = Message(conversation_id=conv.id, user_id=p.user_id, role="user", content=body.content)
        s.add(m)
        await s.flush()
        run = WorkflowRun(conversation_id=conv.id, user_id=p.user_id, status="queued", input_message_id=m.id)
        s.add(run)
        await s.flush()
        m.workflow_run_id = run.id
        if c.title == "New creative request":
            c.title = body.content[:60] + ("…" if len(body.content) > 60 else "")
        c.updated_at = run.created_at
    await deps.runner.start(run, body.content)
    return SendMessageOut(message=MessageOut.model_validate(m), run=RunOut.model_validate(run))
