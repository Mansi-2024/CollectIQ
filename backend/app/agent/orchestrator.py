"""AgentIQ domain services: context builder, Approval Centre enforcement, and orchestrator."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.guardrails import detect_prompt_injection, validate_and_ground_extraction
from app.agent.providers.base import LLMNotConfiguredError, LLMProvider, get_llm_provider
from app.agent.schemas.extraction import MessageAnalysisSchema
from app.agent.tools.registry import ExecutionContext, ToolRegistry, ToolSpec
from app.core.exceptions import CollectIQError, ConflictError, NotFoundError
from app.models.agent_recovery import (
    AgentRun,
    ApprovalRequest,
    CollectionPolicy,
    CollectionTask,
    ConversationMessage,
    Dispute,
    PaymentCommitment,
)
from app.models.enums import InvoiceStatus
from app.models.receivables import Customer, Invoice
from app.modules.customeriq.service import compute_and_upsert_profile, list_drift_alerts
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES
from app.services.audit import record_audit_log


def compute_payload_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def get_or_create_policy(db: Session, *, organization_id: UUID) -> CollectionPolicy:
    policy = db.execute(
        select(CollectionPolicy).where(CollectionPolicy.organization_id == organization_id)
    ).scalar_one_or_none()
    if policy is None:
        policy = CollectionPolicy(organization_id=organization_id)
        db.add(policy)
        db.commit()
        db.refresh(policy)
    return policy


def build_org_agent_context(
    db: Session,
    *,
    organization_id: UUID,
    timezone_name: str = "Asia/Kolkata",
    customer_id: UUID | None = None,
) -> dict[str, Any]:
    """Minimal tenant-scoped business context supplied to AgentIQ (zero PII over-sharing)."""
    today = business_today(timezone_name)
    open_invs = db.execute(
        select(Invoice, Customer.display_name)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(
            Invoice.organization_id == organization_id,
            Invoice.outstanding_amount > ZERO,
            Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
        )
        .order_by(Invoice.due_date.asc())
        .limit(15)
    ).all()

    overdue_items = [
        {
            "invoice_id": str(inv.id),
            "invoice_number": inv.invoice_number,
            "customer_name": name,
            "due_date": inv.due_date.isoformat(),
            "days_past_due": max(0, (today - inv.due_date).days),
            "outstanding_amount": f"{inv.outstanding_amount:.2f}",
            "status": inv.status,
        }
        for inv, name in open_invs
    ]

    pending_approvals = int(
        db.execute(
            select(func.count(ApprovalRequest.id)).where(
                ApprovalRequest.organization_id == organization_id,
                ApprovalRequest.status == "pending",
            )
        ).scalar_one()
    )
    open_disputes = int(
        db.execute(
            select(func.count(Dispute.id)).where(
                Dispute.organization_id == organization_id,
                Dispute.status.in_(["open", "under_investigation", "awaiting_review", "detected"]),
            )
        ).scalar_one()
    )
    active_promises = int(
        db.execute(
            select(func.count(PaymentCommitment.id)).where(
                PaymentCommitment.organization_id == organization_id,
                PaymentCommitment.status.in_(
                    ["confirmed", "pending", "awaiting_review", "detected"]
                ),
            )
        ).scalar_one()
    )

    ctx: dict[str, Any] = {
        "as_of_date": today.isoformat(),
        "timezone": timezone_name,
        "pending_approvals_count": pending_approvals,
        "open_disputes_count": open_disputes,
        "active_promises_count": active_promises,
        "top_open_invoices": overdue_items,
    }
    if customer_id is not None:
        cust = db.execute(
            select(Customer).where(
                Customer.id == customer_id,
                Customer.organization_id == organization_id,
            )
        ).scalar_one_or_none()
        if cust is not None:
            prof = compute_and_upsert_profile(
                db, organization_id=organization_id, customer_id=cust.id
            )
            ctx["customer"] = {
                "customer_id": str(cust.id),
                "display_name": cust.display_name,
                "credit_terms_days": cust.credit_terms_days,
                "outstanding_balance": prof["outstanding_balance"],
                "trend_status": prof["trend_status"],
                "active_dispute_count": prof.get("active_dispute_count", 0),
                "promise_reliability": prof.get("promise_reliability"),
            }
    return ctx


# --- ToolRegistry Definitions ---


class _CustomerIdArg(BaseModel):
    customer_id: UUID


class _EmptyArg(BaseModel):
    pass


class _ProposeApprovalArg(BaseModel):
    action_type: str
    customer_id: UUID | None = None
    invoice_id: UUID | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    explanation: str
    ai_rationale: str | None = None
    risk_level: str = "medium"


def _tool_get_customer_profile(
    db: Session, ctx: ExecutionContext, args: BaseModel
) -> dict[str, Any]:
    parsed = _CustomerIdArg.model_validate(args)
    return compute_and_upsert_profile(
        db, organization_id=ctx.organization_id, customer_id=parsed.customer_id
    )


def _tool_get_drift_alerts(db: Session, ctx: ExecutionContext, _args: BaseModel) -> dict[str, Any]:
    alerts = list_drift_alerts(db, organization_id=ctx.organization_id)
    return {"alert_count": len(alerts), "alerts": alerts}


def _tool_propose_action(db: Session, ctx: ExecutionContext, args: BaseModel) -> dict[str, Any]:
    parsed = _ProposeApprovalArg.model_validate(args)
    approval = create_approval_request(
        db,
        organization_id=ctx.organization_id,
        requested_by_type="agent",
        requested_by_user_id=ctx.user_id,
        action_type=parsed.action_type,
        customer_id=parsed.customer_id,
        invoice_id=parsed.invoice_id,
        payload=parsed.payload,
        explanation=parsed.explanation,
        ai_rationale=parsed.ai_rationale,
        risk_level=parsed.risk_level,
        request_id=ctx.request_id,
    )
    return {"approval_request_id": str(approval.id), "status": approval.status}


def build_default_tool_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="get_customer_profile",
            permission_level="read",
            description="Retrieve tenant-scoped CustomerIQ payment profile.",
            args_schema=_CustomerIdArg,
            handler=_tool_get_customer_profile,
        )
    )
    registry.register(
        ToolSpec(
            name="get_drift_alerts",
            permission_level="read",
            description="List deteriorating payment behaviour drift alerts.",
            args_schema=_EmptyArg,
            handler=_tool_get_drift_alerts,
        )
    )
    registry.register(
        ToolSpec(
            name="propose_approval_action",
            permission_level="propose",
            description="Queue a proposed state-changing action in the Approval Centre.",
            args_schema=_ProposeApprovalArg,
            handler=_tool_propose_action,
        )
    )
    return registry


def create_approval_request(
    db: Session,
    *,
    organization_id: UUID,
    requested_by_type: str,
    requested_by_user_id: UUID | None,
    action_type: str,
    customer_id: UUID | None,
    invoice_id: UUID | None,
    payload: dict[str, Any],
    explanation: str,
    ai_rationale: str | None = None,
    risk_level: str = "medium",
    related_entity_type: str | None = None,
    related_entity_id: str | None = None,
    request_id: str | None = None,
    expires_hours: int = 72,
) -> ApprovalRequest:
    req = ApprovalRequest(
        organization_id=organization_id,
        requested_by_type=requested_by_type,
        requested_by_user_id=requested_by_user_id,
        action_type=action_type,
        customer_id=customer_id,
        invoice_id=invoice_id,
        related_entity_type=related_entity_type,
        related_entity_id=related_entity_id,
        payload_json=payload,
        payload_sha256=compute_payload_hash(payload),
        explanation=explanation,
        ai_rationale=ai_rationale,
        risk_level=risk_level,
        status="pending",
        expires_at=datetime.now(UTC) + timedelta(hours=expires_hours),
    )
    db.add(req)
    db.flush()
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=requested_by_user_id,
        action="approval_request.created",
        entity_type="approval_request",
        entity_id=req.id,
        request_id=request_id,
        after_summary={"action_type": action_type, "status": "pending"},
    )
    db.commit()
    db.refresh(req)
    return req


def approve_and_execute_request(
    db: Session,
    *,
    organization_id: UUID,
    reviewer_id: UUID,
    approval_id: UUID,
    expected_payload_sha256: str | None = None,
    request_id: str | None = None,
) -> ApprovalRequest:
    """Backend-enforced approval gate: prevents duplicate execution & payload tampering."""
    req = db.execute(
        select(ApprovalRequest)
        .where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.organization_id == organization_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if req is None:
        raise NotFoundError("Approval request not found.")
    if req.status != "pending":
        raise ConflictError(
            f"Approval request is already '{req.status}' and cannot be re-executed."
        )
    expiry = req.expires_at
    if expiry is not None and expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=UTC)
    if expiry is not None and datetime.now(UTC) >= expiry:
        req.status = "expired"
        db.commit()
        raise ConflictError("Approval request has expired.")

    live_hash = compute_payload_hash(req.payload_json)
    if live_hash != req.payload_sha256 or (
        expected_payload_sha256 and expected_payload_sha256 != req.payload_sha256
    ):
        req.status = "cancelled"
        req.failure_reason = "Payload hash mismatch after review; approval invalidated."
        db.commit()
        raise ConflictError(
            "Payload changed after review; approval invalidated. Submit a new request."
        )

    from app.services.scope import check_scope

    check_scope(db, organization_id, req.customer_id, req.invoice_id)
    req.status = "executing"
    req.reviewed_by_user_id = reviewer_id
    req.reviewed_at = datetime.now(UTC)
    db.flush()

    result: dict[str, Any] = {}
    try:
        payload = req.payload_json
        if req.action_type == "create_promise_review":
            if req.customer_id is None:
                raise CollectIQError(
                    "customer_id required to create promise.", code="MISSING_CUSTOMER"
                )
            amt = (
                to_money(Decimal(str(payload["promised_amount"])))
                if payload.get("promised_amount")
                else None
            )
            p_date = (
                datetime.fromisoformat(str(payload["expected_payment_date"])).date()
                if payload.get("expected_payment_date")
                else None
            )
            commitment = PaymentCommitment(
                organization_id=organization_id,
                customer_id=req.customer_id,
                invoice_id=req.invoice_id,
                message_id=UUID(payload["message_id"]) if payload.get("message_id") else None,
                promised_amount=amt,
                expected_payment_date=p_date,
                date_derivation_note=payload.get("date_derivation_note"),
                is_partial=payload.get("is_partial"),
                is_conditional=bool(payload.get("is_conditional", False)),
                extraction_confidence=payload.get("extraction_confidence"),
                confirmation_status="confirmed",
                status="confirmed" if p_date else "ambiguous",
                supporting_text=payload.get("supporting_text"),
                confirmed_by_user_id=reviewer_id,
            )
            db.add(commitment)
            db.flush()
            result = {"created_commitment_id": str(commitment.id), "status": commitment.status}

        elif req.action_type == "create_dispute_case":
            if req.customer_id is None:
                raise CollectIQError(
                    "customer_id required to create dispute.", code="MISSING_CUSTOMER"
                )
            d_amt = (
                to_money(Decimal(str(payload["disputed_amount"])))
                if payload.get("disputed_amount")
                else None
            )
            dispute = Dispute(
                organization_id=organization_id,
                customer_id=req.customer_id,
                invoice_id=req.invoice_id,
                message_id=UUID(payload["message_id"]) if payload.get("message_id") else None,
                category=str(payload.get("category", "general_invoice_dispute")),
                description=str(payload.get("description", req.explanation)),
                disputed_amount=d_amt,
                priority=str(payload.get("priority", "high")),
                status="open",
                pause_reminders=bool(payload.get("pause_reminders", True)),
            )
            db.add(dispute)
            db.flush()
            # Automatically pause open reminders on the affected invoice ONLY (not whole customer)
            if dispute.pause_reminders and req.invoice_id is not None:
                tasks = (
                    db.execute(
                        select(CollectionTask).where(
                            CollectionTask.organization_id == organization_id,
                            CollectionTask.invoice_id == req.invoice_id,
                            CollectionTask.status == "open",
                        )
                    )
                    .scalars()
                    .all()
                )
                for task in tasks:
                    task.status = "paused"
                    task.paused_reason = f"Paused due to open dispute ({dispute.category})"
            result = {
                "created_dispute_id": str(dispute.id),
                "pause_reminders": dispute.pause_reminders,
            }

        elif req.action_type == "create_collection_task":
            if req.customer_id is None:
                raise CollectIQError(
                    "customer_id required to create task.", code="MISSING_CUSTOMER"
                )
            sched = (
                datetime.fromisoformat(str(payload["scheduled_for"])).date()
                if payload.get("scheduled_for")
                else business_today()
            )
            task = CollectionTask(
                organization_id=organization_id,
                customer_id=req.customer_id,
                invoice_id=req.invoice_id,
                task_type=str(payload.get("task_type", "follow_up")),
                title=str(payload.get("title", req.explanation))[:200],
                description=payload.get("description"),
                scheduled_for=sched,
                priority=str(payload.get("priority", "medium")),
                status="open",
            )
            db.add(task)
            db.flush()
            result = {"created_task_id": str(task.id), "status": "open"}

        elif req.action_type == "draft_customer_message":
            # Drafting never falsely marks a message as sent!
            result = {
                "draft_approved": True,
                "channel": payload.get("channel", "email"),
                "delivery_status": "awaiting_provider_dispatch",
            }
        else:
            result = {"approved_action": req.action_type, "note": "Recorded as approved."}

        req.status = "completed"
        req.executed_at = datetime.now(UTC)
        req.execution_result = result
    except Exception as exc:
        db.rollback()
        db.refresh(req, with_for_update=True)
        if req.status != "pending":
            raise
        req.status = "failed"
        req.failure_reason = type(exc).__name__
        db.commit()
        raise

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=reviewer_id,
        action="approval_request.approved_and_executed",
        entity_type="approval_request",
        entity_id=req.id,
        request_id=request_id,
        after_summary={"action_type": req.action_type, "result": result},
    )
    db.commit()
    db.refresh(req)
    return req


def analyze_message_with_provider(
    db: Session,
    *,
    message: ConversationMessage,
    organization_id: UUID,
    actor_id: UUID,
    customer_id: UUID | None = None,
    invoice_id: UUID | None = None,
    provider: LLMProvider | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Run real LLM message extraction when configured; NEVER fabricate AI outputs."""
    injection_check = detect_prompt_injection(message.raw_text)
    if injection_check["flagged"]:
        message.ai_analysis_status = "flagged_injection"
        message.extraction_json = {
            "prompt_injection_guard": injection_check,
            "requires_human_review": True,
            "uncertainty_notes": [
                "Customer text contained instruction-like patterns; "
                "treated strictly as untrusted data."
            ],
        }
        record_audit_log(
            db,
            organization_id=organization_id,
            actor_id=actor_id,
            action="agentiq.prompt_injection_flagged",
            entity_type="conversation_message",
            entity_id=message.id,
            request_id=request_id,
            after_summary={"patterns": injection_check["matched_patterns"]},
        )
        db.commit()
        return {
            "ai_status": "blocked_untrusted_instruction",
            "prompt_injection_guard": injection_check,
            "message": (
                "Potential prompt-injection pattern detected in untrusted customer text. "
                "Autonomous analysis and tool proposals were blocked pending manual review."
            ),
            "analysis": None,
            "queued_approvals": [],
        }

    llm = provider or get_llm_provider()
    if not llm.is_configured:
        message.ai_analysis_status = "ai_disconnected"
        db.commit()
        return {
            "ai_status": "disconnected",
            "message": (
                "No LLM provider configured. Message stored safely for manual review "
                "without simulated AI outputs."
            ),
            "analysis": None,
            "queued_approvals": [],
        }

    ctx_summary = build_org_agent_context(
        db, organization_id=organization_id, customer_id=customer_id
    )
    ts_iso = message.message_timestamp.isoformat() if message.message_timestamp else None
    try:
        analysis: MessageAnalysisSchema
        analysis, resp = llm.analyze_message(
            raw_text=message.raw_text,
            message_timestamp_iso=ts_iso,
            context_summary=ctx_summary,
        )
    except LLMNotConfiguredError as exc:
        message.ai_analysis_status = "ai_disconnected"
        db.commit()
        return {
            "ai_status": "disconnected",
            "message": str(exc),
            "analysis": None,
            "queued_approvals": [],
        }

    invoice_outstanding: Decimal | None = None
    if invoice_id is not None:
        inv_bal = db.execute(
            select(Invoice.outstanding_amount).where(
                Invoice.id == invoice_id,
                Invoice.organization_id == organization_id,
            )
        ).scalar_one_or_none()
        if inv_bal is not None:
            invoice_outstanding = to_money(inv_bal)

    analysis, grounding_report = validate_and_ground_extraction(
        analysis,
        message.raw_text,
        invoice_outstanding=invoice_outstanding,
    )

    message.language = analysis.language
    message.ai_analysis_status = "analyzed"
    message.ai_provider = resp.provider_name
    message.ai_model = resp.model_name
    extraction_payload = analysis.model_dump(mode="json")
    extraction_payload["grounding_validation"] = grounding_report
    message.extraction_json = extraction_payload

    queued_approval_ids: list[str] = []
    # Every extracted state-changing item routes strictly to Approval Centre!
    if customer_id is not None:
        for p in analysis.promises:
            amt_label = (
                f"₹{p.amount:.2f}"
                if p.amount is not None
                else "amount unspecified (awaiting confirmation)"
            )
            appr = create_approval_request(
                db,
                organization_id=organization_id,
                requested_by_type="agent",
                requested_by_user_id=actor_id,
                action_type="create_promise_review",
                customer_id=customer_id,
                invoice_id=invoice_id,
                payload={
                    "message_id": str(message.id),
                    "promised_amount": f"{p.amount:.2f}" if p.amount is not None else None,
                    "amount_source": p.amount_source,
                    "calculated_balance_note": p.calculated_balance_note,
                    "expected_payment_date": p.resolved_date.isoformat()
                    if p.resolved_date
                    else None,
                    "date_derivation_note": p.date_derivation_note or p.raw_date_phrase,
                    "is_partial": p.is_partial,
                    "is_conditional": p.is_conditional,
                    "extraction_confidence": p.confidence,
                    "supporting_text": p.supporting_text or message.raw_text[:500],
                },
                explanation=(
                    f"Proposed payment commitment ({amt_label}) from {analysis.language} message."
                ),
                ai_rationale=analysis.recommended_next_action,
                risk_level="medium" if p.requires_human_review else "low",
                request_id=request_id,
            )
            queued_approval_ids.append(str(appr.id))

        for d in analysis.disputes:
            appr = create_approval_request(
                db,
                organization_id=organization_id,
                requested_by_type="agent",
                requested_by_user_id=actor_id,
                action_type="create_dispute_case",
                customer_id=customer_id,
                invoice_id=invoice_id,
                payload={
                    "message_id": str(message.id),
                    "category": d.category,
                    "description": d.explanation,
                    "disputed_amount": f"{d.disputed_amount:.2f}"
                    if d.disputed_amount is not None
                    else None,
                    "pause_reminders": True,
                },
                explanation=(
                    f"Proposed dispute case ({d.category}) with reminder pause on affected invoice."
                ),
                ai_rationale=analysis.recommended_next_action,
                risk_level="high",
                request_id=request_id,
            )
            queued_approval_ids.append(str(appr.id))

    run = AgentRun(
        organization_id=organization_id,
        user_id=actor_id,
        conversation_id=message.conversation_id,
        prompt_text=message.raw_text[:2000],
        status="completed",
        provider_name=resp.provider_name,
        model_name=resp.model_name,
        token_usage_json=resp.token_usage,
        response_text=analysis.recommended_next_action,
        sources_json=[{"message_id": str(message.id)}],
    )
    db.add(run)
    db.commit()
    return {
        "ai_status": "analyzed",
        "provider": resp.provider_name,
        "model": resp.model_name,
        "analysis": extraction_payload,
        "grounding_validation": grounding_report,
        "queued_approvals": queued_approval_ids,
    }
