"""Pending draft proposals that come from outside a chat workflow (e.g. an MCP client)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from ssquare_adapter import InvalidRequest, NotFound, page_plan

from ..approvals.service import create_approval
from ..auth.principal import Principal
from ..db.base import utcnow
from ..db.models import Conversation, WorkflowRun
from ..schemas.creative import ProjectCreationRequest, ProposedAction, SlideContent
from ..services.audit import audit

MCP_CONVERSATION_TITLE = "Requests from connected tools (MCP)"


async def propose_external_draft(deps, p: Principal, a) -> dict[str, Any]:
    try:
        template = await deps.adapter.get_template(a.template_id)
    except NotFound as e:
        raise ValueError("unknown template") from e
    slides = [SlideContent(index=i, purpose="cover" if i == 1 else "closing" if i == len(a.slides) and i > 2
                           else "story", title=s.get("title", "")[:60] or f"Slide {i}",
                           body=(s.get("body") or None) and s["body"][:220], kicker=(s.get("kicker") or None))
              for i, s in enumerate(a.slides, start=1)]
    try:
        page_plan(template, len(slides))
    except InvalidRequest as e:
        raise ValueError(str(e)) from e
    req = ProjectCreationRequest(name=a.name, template_id=template.id, template_version=template.current_version,
                                 slide_count=len(slides), slides=slides)
    action = ProposedAction(tool="create_project_draft", summary=f"Create draft '{a.name}' from {template.name}",
                            params=req, target_system="ssquare_mock" if deps.adapter.info().is_mock else "ssquare_api")
    async with deps.db.transaction() as s:
        conv = (await s.execute(select(Conversation).where(Conversation.user_id == p.user_id,
                                                           Conversation.title == MCP_CONVERSATION_TITLE))).scalars().first()
        if conv is None:
            conv = Conversation(user_id=p.user_id, title=MCP_CONVERSATION_TITLE)
            s.add(conv)
            await s.flush()
        run = WorkflowRun(conversation_id=conv.id, user_id=p.user_id, status="awaiting_approval", intent="mcp_proposal",
                          proposal_version=1, started_at=utcnow(), model="none")
        s.add(run)
        await s.flush()
        approval = await create_approval(s, run_id=run.id, user_id=p.user_id, action_name="create_project_draft",
                                         action_params=req.model_dump(mode="json"),
                                         proposal={"action": action.model_dump(mode="json"), "origin": p.caller},
                                         version=1, ttl_minutes=deps.settings.approval_ttl_minutes)
        await audit(s, user_id=p.user_id, actor_type=p.caller, action="approval.requested", outcome="success",
                    target_type="approval", target_id=str(approval.id))
        out = {"approval_id": str(approval.id), "status": "pending", "expires_at": approval.expires_at.isoformat(),
               "next_step": "Ask the user to approve this in the Copilot Approval Centre, then call "
                            "create_project_draft with this approval_id.",
               "approval_centre_path": "/approvals"}
    await deps.bus.emit(run.id, "approval_required", {"approval_id": out["approval_id"], "proposal_version": 1,
                                                      "summary": action.summary, "origin": p.caller})
    return out
