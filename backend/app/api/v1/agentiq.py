from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.orchestrator import (
    analyze_message_with_provider,
    build_default_tool_registry,
    build_org_agent_context,
)
from app.agent.providers.base import LLMNotConfiguredError, get_ai_status, get_llm_provider
from app.agent.whatsapp_export import parse_whatsapp_export
from app.api.deps import AuthContext, bearer_scheme, get_auth_context, require_roles
from app.core.exceptions import NotFoundError
from app.database.session import get_db
from app.models.agent_recovery import AgentRun, Conversation, ConversationMessage
from app.models.enums import MembershipRole
from app.services.scope import check_scope

router = APIRouter(prefix="/agentiq", tags=["agentiq"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)


class ConversationCreate(BaseModel):
    customer_id: UUID | None = None
    channel: str = Field(default="whatsapp_import", max_length=32)
    title: str | None = Field(default=None, max_length=200)
    raw_text: str = Field(min_length=1, max_length=20000)
    is_whatsapp_export: bool = False


class AnalyzeMessageRequest(BaseModel):
    customer_id: UUID | None = None
    invoice_id: UUID | None = None


class AskAgentRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    customer_id: UUID | None = None


@router.get("/status")
def ai_status_route(
    request: Request,
    verify: bool = Query(default=False),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.core.exceptions import CollectIQError

    if verify:
        ctx = get_auth_context(request=request, credentials=credentials, db=db)
        if ctx.role not in {MembershipRole.OWNER.value, MembershipRole.ADMIN.value}:
            raise CollectIQError(
                "Only workspace owners or admins can run live AI provider checks.",
                code="FORBIDDEN",
                status_code=403,
            )
        registry = build_default_tool_registry()
        return {
            **get_ai_status(verify=True),
            "registered_tools": registry.list_tools(),
        }

    # Authenticated non-verify calls receive workspace status without secrets.
    if credentials is not None and credentials.scheme.lower() == "bearer":
        try:
            get_auth_context(request=request, credentials=credentials, db=db)
            registry = build_default_tool_registry()
            return {
                **get_ai_status(verify=False),
                "registered_tools": registry.list_tools(),
            }
        except Exception:
            pass

    # Anonymous calls receive minimal, non-sensitive availability only.
    st = get_ai_status(verify=False)
    is_cfg = bool(st.get("configured"))
    return {
        "configured": is_cfg,
        "status": "available" if is_cfg else "not_configured",
    }


@router.get("/conversations")
def list_conversations_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    convs = (
        db.execute(
            select(Conversation)
            .where(Conversation.organization_id == ctx.organization_id)
            .order_by(Conversation.created_at.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    out: list[dict[str, Any]] = []
    for c in convs:
        msgs = (
            db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.organization_id == ctx.organization_id,
                    ConversationMessage.conversation_id == c.id,
                )
                .order_by(ConversationMessage.created_at.asc())
            )
            .scalars()
            .all()
        )
        out.append(
            {
                "id": str(c.id),
                "customer_id": str(c.customer_id) if c.customer_id else None,
                "channel": c.channel,
                "title": c.title,
                "created_at": c.created_at.isoformat(),
                "messages": [
                    {
                        "id": str(m.id),
                        "direction": m.direction,
                        "sender_name": m.sender_name,
                        "raw_text": m.raw_text,
                        "message_timestamp": m.message_timestamp.isoformat()
                        if m.message_timestamp
                        else None,
                        "language": m.language,
                        "ai_analysis_status": m.ai_analysis_status,
                        "ai_provider": m.ai_provider,
                        "extraction_json": m.extraction_json,
                    }
                    for m in msgs
                ],
            }
        )
    return out


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
def ingest_conversation_route(
    payload: ConversationCreate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_scope(db, ctx.organization_id, payload.customer_id)
    conv = Conversation(
        organization_id=ctx.organization_id,
        customer_id=payload.customer_id,
        channel=payload.channel,
        title=payload.title or f"{payload.channel.replace('_', ' ').title()} Thread",
        created_by_user_id=ctx.user_id,
    )
    db.add(conv)
    db.flush()

    parsed = (
        parse_whatsapp_export(payload.raw_text)
        if payload.is_whatsapp_export
        else [
            {"sender_name": None, "raw_text": payload.raw_text.strip(), "message_timestamp": None}
        ]
    )
    created_ids: list[str] = []
    for item in parsed[:100]:
        raw_ts = item.get("message_timestamp")
        ts_val = datetime.fromisoformat(str(raw_ts)) if raw_ts else None
        msg = ConversationMessage(
            organization_id=ctx.organization_id,
            conversation_id=conv.id,
            direction="inbound",
            sender_name=item.get("sender_name"),
            raw_text=str(item["raw_text"]),
            message_timestamp=ts_val,
            ai_analysis_status="not_analyzed",
        )
        db.add(msg)
        db.flush()
        created_ids.append(str(msg.id))

    db.commit()
    return {
        "conversation_id": str(conv.id),
        "messages_created": len(created_ids),
        "message_ids": created_ids,
        "ai_status": get_ai_status()["configured"],
    }


@router.post("/messages/{message_id}/analyze")
def analyze_message_route(
    message_id: UUID,
    payload: AnalyzeMessageRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_scope(db, ctx.organization_id, payload.customer_id, payload.invoice_id)
    msg = db.execute(
        select(ConversationMessage).where(
            ConversationMessage.id == message_id,
            ConversationMessage.organization_id == ctx.organization_id,
        )
    ).scalar_one_or_none()
    if msg is None:
        raise NotFoundError("Conversation message not found.")

    owner = db.scalar(
        select(Conversation).where(
            Conversation.organization_id == ctx.organization_id,
            Conversation.id == msg.conversation_id,
        )
    )
    if owner is None or (
        owner.customer_id and payload.customer_id and owner.customer_id != payload.customer_id
    ):
        raise NotFoundError("Conversation not found for this customer.")
    return analyze_message_with_provider(
        db,
        message=msg,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        customer_id=payload.customer_id,
        invoice_id=payload.invoice_id,
        request_id=ctx.request_id,
    )


@router.post("/ask")
def ask_agent_route(
    payload: AskAgentRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_scope(db, ctx.organization_id, payload.customer_id)
    context_summary = build_org_agent_context(
        db,
        organization_id=ctx.organization_id,
        timezone_name=ctx.organization.timezone,
        customer_id=payload.customer_id,
    )
    llm = get_llm_provider()
    if not llm.is_configured:
        return {
            "ai_status": "disconnected",
            "answer": None,
            "message": (
                "AI reasoning provider is not configured. Configure LLM_PROVIDER and a backend "
                "API key to enable natural-language responses. Live tenant context below is real."
            ),
            "context_snapshot": context_summary,
        }

    try:
        resp = llm.answer_question(question=payload.question, context_summary=context_summary)
    except LLMNotConfiguredError as exc:
        return {"ai_status": "disconnected", "answer": None, "message": str(exc)}

    run = AgentRun(
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        prompt_text=payload.question,
        status="completed",
        provider_name=resp.provider_name,
        model_name=resp.model_name,
        token_usage_json=resp.token_usage,
        response_text=resp.raw_text,
        sources_json=[{"type": "org_context", "as_of": context_summary["as_of_date"]}],
    )
    db.add(run)
    db.commit()
    return {
        "ai_status": "connected",
        "provider": resp.provider_name,
        "model": resp.model_name,
        "answer": resp.raw_text,
        "context_snapshot": context_summary,
    }
