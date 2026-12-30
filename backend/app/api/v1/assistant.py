"""REST API routes for Ask CollectIQ (`/api/v1/assistant/*`)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.providers.base import get_ai_status
from app.api.deps import AuthContext, get_auth_context, require_roles
from app.core.exceptions import NotFoundError
from app.database.session import get_db
from app.models.enums import MembershipRole
from app.models.phase_e import AssistantConversation
from app.modules.assistant.service import (
    cancel_action_proposal,
    confirm_action_proposal,
    create_conversation,
    get_conversation_detail,
    get_suggested_prompts,
    handle_user_message,
    list_conversations,
)
from app.modules.assistant.tools import TOOL_CATALOG_METADATA

router = APIRouter(prefix="/assistant", tags=["ask_collectiq"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)


class CreateConversationInput(BaseModel):
    title: str = Field(default="New conversation", max_length=160)
    current_route: str = Field(default="/", max_length=160)


class RenameConversationInput(BaseModel):
    title: str = Field(min_length=1, max_length=160)


class SendMessageInput(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    current_route: str = Field(default="/", max_length=160)


@router.get("/status")
def assistant_status_route(
    route: str = Query(default="/"),
    _ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    ai = get_ai_status(verify=False)
    return {
        "ai_configured": bool(ai.get("configured")),
        "ai_status": ai.get("status", "not_configured"),
        "deterministic_tools_available": True,
        "tool_count": len(TOOL_CATALOG_METADATA),
        "suggested_prompts": get_suggested_prompts(route),
    }


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
def create_conversation_route(
    payload: CreateConversationInput,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    c = create_conversation(
        db,
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        title=payload.title,
        context={"route": payload.current_route},
    )
    return {"id": str(c.id), "title": c.title, "last_message_at": c.last_message_at.isoformat()}


@router.get("/conversations")
def list_conversations_route(
    limit: int = Query(default=20, ge=1, le=50),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return list_conversations(
        db, organization_id=ctx.organization_id, user_id=ctx.user_id, limit=limit
    )


@router.get("/conversations/{conversation_id}")
def get_conversation_route(
    conversation_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return get_conversation_detail(
        db,
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        conversation_id=conversation_id,
    )


@router.patch("/conversations/{conversation_id}")
def rename_conversation_route(
    conversation_id: UUID,
    payload: RenameConversationInput,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = db.execute(
        select(AssistantConversation).where(
            AssistantConversation.id == conversation_id,
            AssistantConversation.organization_id == ctx.organization_id,
            AssistantConversation.user_id == ctx.user_id,
        )
    ).scalar_one_or_none()
    if conv is None:
        raise NotFoundError("Conversation not found.")
    conv.title = payload.title.strip()[:160]
    db.commit()
    return {"id": str(conv.id), "title": conv.title}


@router.delete("/conversations/{conversation_id}")
def delete_conversation_route(
    conversation_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = db.execute(
        select(AssistantConversation).where(
            AssistantConversation.id == conversation_id,
            AssistantConversation.organization_id == ctx.organization_id,
            AssistantConversation.user_id == ctx.user_id,
        )
    ).scalar_one_or_none()
    if conv is None:
        raise NotFoundError("Conversation not found.")
    conv.is_archived = True
    db.commit()
    return {"id": str(conv.id), "status": "deleted"}


@router.post("/conversations/{conversation_id}/messages")
def send_message_route(
    conversation_id: UUID,
    payload: SendMessageInput,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return handle_user_message(
        db,
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        conversation_id=conversation_id,
        content=payload.content,
        current_route=payload.current_route,
        timezone_name=ctx.organization.timezone,
    )


@router.post("/actions/{proposal_id}/confirm")
def confirm_action_route(
    proposal_id: UUID,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return confirm_action_proposal(
        db,
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        proposal_id=proposal_id,
        timezone_name=ctx.organization.timezone,
        request_id=ctx.request_id,
    )


@router.post("/actions/{proposal_id}/cancel")
def cancel_action_route(
    proposal_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return cancel_action_proposal(
        db,
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        proposal_id=proposal_id,
    )
