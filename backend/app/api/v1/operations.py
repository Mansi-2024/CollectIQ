from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.orchestrator import (
    approve_and_execute_request,
    compute_payload_hash,
    get_or_create_policy,
)
from app.api.deps import AuthContext, get_auth_context, require_roles
from app.core.exceptions import ConflictError, NotFoundError
from app.database.session import get_db
from app.messaging.channels import get_email_sms_status
from app.messaging.whatsapp import get_whatsapp_status
from app.models.agent_recovery import (
    ApprovalRequest,
    CollectionTask,
    CommunicationConsent,
    Dispute,
    PaymentCommitment,
)
from app.models.enums import InvoiceStatus, MembershipRole
from app.models.receivables import Customer, Invoice
from app.modules.promises.service import compute_promise_reliability
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES
from app.services.audit import record_audit_log
from app.services.scope import check_scope

router = APIRouter(tags=["collections_operations"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)
ADMIN_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN)


# --- Schemas ---


class PromiseCreate(BaseModel):
    customer_id: UUID
    invoice_id: UUID | None = None
    promised_amount: Decimal | None = Field(default=None, gt=Decimal("0"))
    expected_payment_date: date | None = None
    is_partial: bool | None = None
    is_conditional: bool = False
    supporting_text: str | None = None
    notes: str | None = None


class PromiseStatusUpdate(BaseModel):
    status: str
    notes: str | None = None


class DisputeCreate(BaseModel):
    customer_id: UUID
    invoice_id: UUID | None = None
    category: str = Field(default="quantity_mismatch", max_length=48)
    description: str = Field(min_length=3, max_length=2000)
    disputed_amount: Decimal | None = Field(default=None, gt=Decimal("0"))
    priority: str = Field(default="medium", max_length=16)
    pause_reminders: bool = True


class DisputeUpdate(BaseModel):
    status: str | None = None
    priority: str | None = None
    resolution_notes: str | None = None
    pause_reminders: bool | None = None


class TaskCreate(BaseModel):
    customer_id: UUID
    invoice_id: UUID | None = None
    title: str = Field(min_length=2, max_length=200)
    description: str | None = None
    scheduled_for: date | None = None
    priority: str = Field(default="medium", max_length=16)


class PolicyUpdate(BaseModel):
    preferred_channel: str | None = None
    reminder_tone: str | None = None
    max_reminders_per_week: int | None = Field(default=None, ge=0, le=14)
    quiet_hours_start: str | None = None
    quiet_hours_end: str | None = None
    auto_pause_on_dispute: bool | None = None
    require_approval_for_all_actions: bool | None = None
    default_link_expiry_hours: int | None = Field(default=None, ge=1, le=720)


class ApprovalEditRequest(BaseModel):
    payload_json: dict[str, Any]
    explanation: str | None = None


class ApprovalRejectRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


class ConsentCreate(BaseModel):
    customer_id: UUID
    channel: str
    purpose: str = "collections"
    status: str = "granted"
    source: str = "manual_entry"
    reference_note: str | None = None


# --- Collections Unified Summary ---


@router.get("/collections/summary")
def collections_summary_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    today = business_today(ctx.organization.timezone)
    overdue_count = int(
        db.execute(
            select(func.count(Invoice.id)).where(
                Invoice.organization_id == ctx.organization_id,
                Invoice.due_date < today,
                Invoice.outstanding_amount > ZERO,
                Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
            )
        ).scalar_one()
    )
    open_promises = int(
        db.execute(
            select(func.count(PaymentCommitment.id)).where(
                PaymentCommitment.organization_id == ctx.organization_id,
                PaymentCommitment.status.in_(["confirmed", "pending", "awaiting_review"]),
            )
        ).scalar_one()
    )
    broken_promises = int(
        db.execute(
            select(func.count(PaymentCommitment.id)).where(
                PaymentCommitment.organization_id == ctx.organization_id,
                PaymentCommitment.status == "broken",
            )
        ).scalar_one()
    )
    open_disputes = int(
        db.execute(
            select(func.count(Dispute.id)).where(
                Dispute.organization_id == ctx.organization_id,
                Dispute.status.in_(["open", "under_investigation", "waiting_for_customer"]),
            )
        ).scalar_one()
    )
    pending_approvals = int(
        db.execute(
            select(func.count(ApprovalRequest.id)).where(
                ApprovalRequest.organization_id == ctx.organization_id,
                ApprovalRequest.status == "pending",
            )
        ).scalar_one()
    )
    open_tasks = int(
        db.execute(
            select(func.count(CollectionTask.id)).where(
                CollectionTask.organization_id == ctx.organization_id,
                CollectionTask.status == "open",
            )
        ).scalar_one()
    )
    return {
        "as_of_date": today.isoformat(),
        "overdue_invoices_count": overdue_count,
        "open_promises_count": open_promises,
        "broken_promises_count": broken_promises,
        "open_disputes_count": open_disputes,
        "pending_approvals_count": pending_approvals,
        "open_tasks_count": open_tasks,
    }


@router.get("/integrations/status")
def integrations_status_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from sqlalchemy import text

    from app.agent.providers.base import get_ai_status
    from app.core.config import get_settings
    from app.modules.predictiq.service import get_model_availability_status
    from app.payments.service import get_merchant_config_status

    settings = get_settings()
    whatsapp = get_whatsapp_status()
    email_sms = get_email_sms_status()

    # 1. PostgreSQL live ping
    try:
        db.execute(text("SELECT 1"))
        pg_status = {"status": "connected", "message": "Database responded to live ping."}
    except Exception:
        pg_status = {
            "status": "temporarily_unavailable",
            "message": "Database ping did not succeed.",
        }

    # 2. Redis live ping (distinct from Celery worker health!)
    redis_status: dict[str, Any]
    try:
        import redis as redis_lib

        r = redis_lib.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1)
        r.ping()
        redis_status = {"status": "connected", "message": "Redis responded to live ping."}
    except Exception:
        redis_status = {
            "status": "temporarily_unavailable",
            "message": "Redis is not reachable right now (core API continues running).",
        }

    # 3. Celery worker (explicitly NOT inferred from Redis ping)
    celery_status = {
        "status": "unverified",
        "message": (
            "Worker execution is not verified by a Redis ping. Check Render worker logs "
            "or run a live health task."
        ),
    }

    # 4. Gemini / LLM provider (never reports connected without live verify)
    ai_raw = get_ai_status(verify=False)
    gemini_status = {
        "status": ai_raw.get("status", "not_configured"),
        "provider": ai_raw.get("provider", "none"),
        "model": ai_raw.get("model"),
        "message": ai_raw.get("message", ""),
    }

    # 5. Payment risk ML model
    model_status = get_model_availability_status(db, organization_id=ctx.organization_id)

    # 6. Razorpay test mode (explicitly disabled_in_demo for synthetic demo workspaces)
    if getattr(ctx.organization, "is_demo", False):
        rzp_status: dict[str, Any] = {
            "status": "disabled_in_demo",
            "mode": settings.payment_mode,
            "message": (
                "External Razorpay payment links are intentionally disabled in synthetic "
                "demo workspaces. Use bank reconciliation with sample files."
            ),
        }
        webhook_status = {
            "status": "disabled_in_demo",
            "message": "Webhook settlement is disabled for synthetic demo workspaces.",
        }
    else:
        rzp_raw = get_merchant_config_status(
            db, organization_id=ctx.organization_id, verify_connectivity=False
        )
        rzp_mapped = (
            "configured_unverified"
            if rzp_raw.get("status") == "configured"
            else rzp_raw.get("status", "not_configured")
        )
        rzp_status = {
            "status": rzp_mapped,
            "mode": rzp_raw.get("mode", "test"),
            "live_mode_disabled": bool(rzp_raw.get("live_mode_disabled", True)),
            "message": rzp_raw.get("message", ""),
        }
        webhook_set = bool(rzp_raw.get("webhook_secret_configured"))
        webhook_status = {
            "status": "configured_unverified" if webhook_set else "not_configured",
            "message": (
                "Webhook signing secret is configured; delivery is verified on first signed event."
                if webhook_set
                else "RAZORPAY_WEBHOOK_SECRET is not configured."
            ),
        }

    # 7. OCR
    ocr_enabled = bool(settings.ocr_enabled)
    ocr_status = {
        "status": "configured_unverified" if ocr_enabled else "not_configured",
        "message": (
            "OCR fallback is enabled for scanned PDFs."
            if ocr_enabled
            else "OCR fallback is disabled (text-based PDF, CSV, and Excel imports work normally)."
        ),
    }

    return {
        "whatsapp": whatsapp,
        **email_sms,
        "diagnostics": {
            "postgresql": pg_status,
            "redis": redis_status,
            "celery_worker": celery_status,
            "gemini": gemini_status,
            "payment_risk_model": model_status,
            "razorpay_test_mode": rzp_status,
            "razorpay_webhook": webhook_status,
            "whatsapp": whatsapp,
            "smtp": email_sms.get("email", {"status": "not_configured"}),
            "sms": email_sms.get("sms", {"status": "not_configured"}),
            "ocr": ocr_status,
        },
    }


# --- Promises-to-Pay ---


@router.get("/promises")
def list_promises_route(
    status_filter: str | None = Query(default=None, alias="status"),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = (
        select(PaymentCommitment, Customer.display_name, Invoice.invoice_number)
        .join(
            Customer,
            (Customer.id == PaymentCommitment.customer_id)
            & (Customer.organization_id == ctx.organization_id),
        )
        .outerjoin(
            Invoice,
            (Invoice.id == PaymentCommitment.invoice_id)
            & (Invoice.organization_id == ctx.organization_id),
        )
        .where(PaymentCommitment.organization_id == ctx.organization_id)
    )
    if status_filter:
        stmt = stmt.where(PaymentCommitment.status == status_filter)
    rows = db.execute(stmt.order_by(PaymentCommitment.created_at.desc())).all()
    items = [
        {
            "id": str(c.id),
            "customer_id": str(c.customer_id),
            "customer_name": cname,
            "invoice_id": str(c.invoice_id) if c.invoice_id else None,
            "invoice_number": inum,
            "promised_amount": f"{c.promised_amount:.2f}"
            if c.promised_amount is not None
            else None,
            "fulfilled_amount": f"{c.fulfilled_amount:.2f}",
            "currency": c.currency,
            "expected_payment_date": c.expected_payment_date.isoformat()
            if c.expected_payment_date
            else None,
            "date_derivation_note": c.date_derivation_note,
            "is_partial": c.is_partial,
            "is_conditional": c.is_conditional,
            "extraction_confidence": c.extraction_confidence,
            "confirmation_status": c.confirmation_status,
            "status": c.status,
            "supporting_text": c.supporting_text,
            "notes": c.notes,
            "created_at": c.created_at.isoformat(),
        }
        for c, cname, inum in rows
    ]
    total = len(items)
    fulfilled = sum(1 for i in items if i["status"] == "fulfilled")
    broken = sum(1 for i in items if i["status"] == "broken")
    return {
        "analytics": {
            "total_promises": total,
            "fulfilled_count": fulfilled,
            "broken_count": broken,
            "fulfilment_rate": round(fulfilled / total, 4) if total else None,
        },
        "reliability": compute_promise_reliability(
            db, organization_id=ctx.organization_id, timezone_name=ctx.organization.timezone
        ),
        "items": items,
    }


@router.post("/promises", status_code=status.HTTP_201_CREATED)
def create_promise_route(
    payload: PromiseCreate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_scope(db, ctx.organization_id, payload.customer_id, payload.invoice_id)
    cust = db.execute(
        select(Customer.id).where(
            Customer.id == payload.customer_id,
            Customer.organization_id == ctx.organization_id,
        )
    ).scalar_one_or_none()
    if cust is None:
        raise NotFoundError("Customer not found.")

    item = PaymentCommitment(
        organization_id=ctx.organization_id,
        customer_id=payload.customer_id,
        invoice_id=payload.invoice_id,
        promised_amount=to_money(payload.promised_amount) if payload.promised_amount else None,
        expected_payment_date=payload.expected_payment_date,
        is_partial=payload.is_partial,
        is_conditional=payload.is_conditional,
        confirmation_status="confirmed",
        status="confirmed" if payload.expected_payment_date else "ambiguous",
        supporting_text=payload.supporting_text,
        notes=payload.notes,
        confirmed_by_user_id=ctx.user_id,
    )
    db.add(item)
    db.flush()
    record_audit_log(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        action="promise.created",
        entity_type="payment_commitment",
        entity_id=item.id,
        request_id=ctx.request_id,
        after_summary={"status": item.status},
    )
    db.commit()
    return {"id": str(item.id), "status": item.status}


@router.patch("/promises/{promise_id}")
def update_promise_route(
    promise_id: UUID,
    payload: PromiseStatusUpdate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    item = db.execute(
        select(PaymentCommitment).where(
            PaymentCommitment.id == promise_id,
            PaymentCommitment.organization_id == ctx.organization_id,
        )
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("Payment commitment not found.")
    item.status = payload.status
    if payload.notes is not None:
        item.notes = payload.notes
    db.commit()
    return {"id": str(item.id), "status": item.status}


# --- Disputes ---


@router.get("/disputes")
def list_disputes_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Dispute, Customer.display_name, Invoice.invoice_number)
        .join(
            Customer,
            (Customer.id == Dispute.customer_id)
            & (Customer.organization_id == ctx.organization_id),
        )
        .outerjoin(
            Invoice,
            (Invoice.id == Dispute.invoice_id) & (Invoice.organization_id == ctx.organization_id),
        )
        .where(Dispute.organization_id == ctx.organization_id)
        .order_by(Dispute.created_at.desc())
    ).all()
    today = business_today(ctx.organization.timezone)
    return [
        {
            "id": str(d.id),
            "customer_id": str(d.customer_id),
            "customer_name": cname,
            "invoice_id": str(d.invoice_id) if d.invoice_id else None,
            "invoice_number": inum,
            "category": d.category,
            "description": d.description,
            "disputed_amount": f"{d.disputed_amount:.2f}"
            if d.disputed_amount is not None
            else None,
            "priority": d.priority,
            "status": d.status,
            "pause_reminders": d.pause_reminders,
            "age_days": max(0, (today - d.created_at.date()).days),
            "resolution_notes": d.resolution_notes,
            "created_at": d.created_at.isoformat(),
        }
        for d, cname, inum in rows
    ]


@router.post("/disputes", status_code=status.HTTP_201_CREATED)
def create_dispute_route(
    payload: DisputeCreate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_scope(db, ctx.organization_id, payload.customer_id, payload.invoice_id)
    cust = db.execute(
        select(Customer.id).where(
            Customer.id == payload.customer_id,
            Customer.organization_id == ctx.organization_id,
        )
    ).scalar_one_or_none()
    if cust is None:
        raise NotFoundError("Customer not found.")
    dispute = Dispute(
        organization_id=ctx.organization_id,
        customer_id=payload.customer_id,
        invoice_id=payload.invoice_id,
        category=payload.category,
        description=payload.description,
        disputed_amount=to_money(payload.disputed_amount) if payload.disputed_amount else None,
        priority=payload.priority,
        status="open",
        pause_reminders=payload.pause_reminders,
    )
    db.add(dispute)
    db.flush()
    if dispute.pause_reminders and payload.invoice_id is not None:
        tasks = (
            db.execute(
                select(CollectionTask).where(
                    CollectionTask.organization_id == ctx.organization_id,
                    CollectionTask.invoice_id == payload.invoice_id,
                    CollectionTask.status == "open",
                )
            )
            .scalars()
            .all()
        )
        for t in tasks:
            t.status = "paused"
            t.paused_reason = f"Paused due to open dispute ({dispute.category})"

    record_audit_log(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        action="dispute.created",
        entity_type="dispute",
        entity_id=dispute.id,
        request_id=ctx.request_id,
        after_summary={"category": dispute.category, "pause_reminders": dispute.pause_reminders},
    )
    db.commit()
    return {
        "id": str(dispute.id),
        "status": dispute.status,
        "pause_reminders": dispute.pause_reminders,
    }


@router.patch("/disputes/{dispute_id}")
def update_dispute_route(
    dispute_id: UUID,
    payload: DisputeUpdate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    dispute = db.execute(
        select(Dispute).where(
            Dispute.id == dispute_id,
            Dispute.organization_id == ctx.organization_id,
        )
    ).scalar_one_or_none()
    if dispute is None:
        raise NotFoundError("Dispute not found.")

    if payload.status is not None:
        dispute.status = payload.status
        if payload.status in {"resolved", "rejected", "closed"}:
            dispute.resolved_at = datetime.now(UTC)
            dispute.resolved_by_user_id = ctx.user_id
            dispute.pause_reminders = False
    if payload.priority is not None:
        dispute.priority = payload.priority
    if payload.resolution_notes is not None:
        dispute.resolution_notes = payload.resolution_notes
    if payload.pause_reminders is not None:
        dispute.pause_reminders = payload.pause_reminders

    record_audit_log(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        action="dispute.updated",
        entity_type="dispute",
        entity_id=dispute.id,
        request_id=ctx.request_id,
        after_summary={"status": dispute.status, "pause_reminders": dispute.pause_reminders},
    )
    db.commit()
    return {"id": str(dispute.id), "status": dispute.status}


# --- Collection Tasks & Policies ---


@router.get("/collections/tasks")
def list_tasks_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = db.execute(
        select(CollectionTask, Customer.display_name, Invoice.invoice_number)
        .join(
            Customer,
            (Customer.id == CollectionTask.customer_id)
            & (Customer.organization_id == ctx.organization_id),
        )
        .outerjoin(
            Invoice,
            (Invoice.id == CollectionTask.invoice_id)
            & (Invoice.organization_id == ctx.organization_id),
        )
        .where(CollectionTask.organization_id == ctx.organization_id)
        .order_by(CollectionTask.created_at.desc())
    ).all()
    return [
        {
            "id": str(t.id),
            "customer_name": cname,
            "invoice_number": inum,
            "title": t.title,
            "priority": t.priority,
            "status": t.status,
            "paused_reason": t.paused_reason,
            "scheduled_for": t.scheduled_for.isoformat() if t.scheduled_for else None,
        }
        for t, cname, inum in rows
    ]


@router.post("/collections/tasks", status_code=status.HTTP_201_CREATED)
def create_task_route(
    payload: TaskCreate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_scope(db, ctx.organization_id, payload.customer_id, payload.invoice_id)
    task = CollectionTask(
        organization_id=ctx.organization_id,
        customer_id=payload.customer_id,
        invoice_id=payload.invoice_id,
        title=payload.title,
        description=payload.description,
        scheduled_for=payload.scheduled_for or business_today(ctx.organization.timezone),
        priority=payload.priority,
        status="open",
    )
    db.add(task)
    db.commit()
    return {"id": str(task.id), "status": task.status}


@router.get("/collections/policy")
def get_policy_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    p = get_or_create_policy(db, organization_id=ctx.organization_id)
    return {
        "preferred_channel": p.preferred_channel,
        "reminder_tone": p.reminder_tone,
        "max_reminders_per_week": p.max_reminders_per_week,
        "quiet_hours_start": p.quiet_hours_start,
        "quiet_hours_end": p.quiet_hours_end,
        "auto_pause_on_dispute": p.auto_pause_on_dispute,
        "require_approval_for_all_actions": p.require_approval_for_all_actions,
        "default_link_expiry_hours": p.default_link_expiry_hours,
    }


@router.patch("/collections/policy")
def update_policy_route(
    payload: PolicyUpdate,
    ctx: AuthContext = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    p = get_or_create_policy(db, organization_id=ctx.organization_id)
    for k, v in payload.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(p, k, v)
    db.commit()
    return get_policy_route(ctx=ctx, db=db)


# --- Human Approval Centre ---


@router.get("/approvals")
def list_approvals_route(
    status_filter: str | None = Query(default=None, alias="status"),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(ApprovalRequest, Customer.display_name, Invoice.invoice_number)
        .outerjoin(
            Customer,
            (Customer.id == ApprovalRequest.customer_id)
            & (Customer.organization_id == ctx.organization_id),
        )
        .outerjoin(
            Invoice,
            (Invoice.id == ApprovalRequest.invoice_id)
            & (Invoice.organization_id == ctx.organization_id),
        )
        .where(ApprovalRequest.organization_id == ctx.organization_id)
    )
    if status_filter:
        stmt = stmt.where(ApprovalRequest.status == status_filter)
    rows = db.execute(stmt.order_by(ApprovalRequest.created_at.desc())).all()
    return [
        {
            "id": str(a.id),
            "action_type": a.action_type,
            "customer_id": str(a.customer_id) if a.customer_id else None,
            "customer_name": cname,
            "invoice_id": str(a.invoice_id) if a.invoice_id else None,
            "invoice_number": inum,
            "payload_json": a.payload_json,
            "payload_sha256": a.payload_sha256,
            "explanation": a.explanation,
            "ai_rationale": a.ai_rationale,
            "risk_level": a.risk_level,
            "status": a.status,
            "execution_result": a.execution_result,
            "rejection_reason": a.rejection_reason,
            "failure_reason": a.failure_reason,
            "created_at": a.created_at.isoformat(),
            "executed_at": a.executed_at.isoformat() if a.executed_at else None,
        }
        for a, cname, inum in rows
    ]


@router.patch("/approvals/{approval_id}")
def edit_approval_payload_route(
    approval_id: UUID,
    payload: ApprovalEditRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    req = db.execute(
        select(ApprovalRequest)
        .where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.organization_id == ctx.organization_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if req is None:
        raise NotFoundError("Approval request not found.")
    if req.status != "pending":
        raise ConflictError("Only pending approvals can be edited.")
    if req.payload_json.get("message_id") != payload.payload_json.get("message_id"):
        raise ConflictError("Cannot change the source message.")
    if req.action_type in {"create_promise_review", "create_dispute_case"}:
        from decimal import InvalidOperation

        from app.core.exceptions import CollectIQError

        data = payload.payload_json
        try:
            for key in ("promised_amount", "disputed_amount"):
                if data.get(key) is not None:
                    amount = Decimal(str(data[key]))
                    if (
                        not amount.is_finite()
                        or not 0 < amount < Decimal("1000000000000")
                        or amount != amount.quantize(Decimal("0.01"))
                    ):
                        raise ValueError()
            if data.get("expected_payment_date"):
                date.fromisoformat(str(data["expected_payment_date"]))
        except (ValueError, InvalidOperation):
            raise CollectIQError("Invalid review amount or date.", status_code=422) from None
    req.payload_json = payload.payload_json
    req.payload_sha256 = compute_payload_hash(payload.payload_json)
    if payload.explanation:
        req.explanation = payload.explanation
    db.commit()
    return {"id": str(req.id), "payload_sha256": req.payload_sha256, "status": req.status}


@router.post("/approvals/{approval_id}/approve")
def approve_route(
    approval_id: UUID,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    req = approve_and_execute_request(
        db,
        organization_id=ctx.organization_id,
        reviewer_id=ctx.user_id,
        approval_id=approval_id,
        request_id=ctx.request_id,
    )
    return {"id": str(req.id), "status": req.status, "execution_result": req.execution_result}


@router.post("/approvals/{approval_id}/reject")
def reject_route(
    approval_id: UUID,
    payload: ApprovalRejectRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    req = db.execute(
        select(ApprovalRequest)
        .where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.organization_id == ctx.organization_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if req is None:
        raise NotFoundError("Approval request not found.")
    if req.status != "pending":
        raise ConflictError(f"Approval is already '{req.status}'.")
    req.status = "rejected"
    req.reviewed_by_user_id = ctx.user_id
    req.reviewed_at = datetime.now(UTC)
    req.rejection_reason = payload.reason
    record_audit_log(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        action="approval_request.rejected",
        entity_type="approval_request",
        entity_id=req.id,
        request_id=ctx.request_id,
        after_summary={"reason": payload.reason},
    )
    db.commit()
    return {"id": str(req.id), "status": req.status}


# --- Channel Consent & Opt-Out ---


@router.post("/consents", status_code=status.HTTP_201_CREATED)
def upsert_consent_route(
    payload: ConsentCreate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_scope(db, ctx.organization_id, payload.customer_id)
    existing = db.execute(
        select(CommunicationConsent).where(
            CommunicationConsent.organization_id == ctx.organization_id,
            CommunicationConsent.customer_id == payload.customer_id,
            CommunicationConsent.channel == payload.channel,
            CommunicationConsent.purpose == payload.purpose,
        )
    ).scalar_one_or_none()
    if existing is None:
        existing = CommunicationConsent(
            organization_id=ctx.organization_id,
            customer_id=payload.customer_id,
            channel=payload.channel,
            purpose=payload.purpose,
        )
        db.add(existing)
    if payload.status not in {"granted", "opted_out", "revoked", "denied"}:
        from app.core.exceptions import CollectIQError

        raise CollectIQError("Unsupported consent status.", status_code=422)
    existing.status = payload.status
    existing.source = payload.source
    existing.reference_note = payload.reference_note
    if payload.status != "granted":
        existing.opted_out_at = datetime.now(UTC)
    else:
        existing.opted_out_at = None
        existing.consented_at = datetime.now(UTC)
    db.commit()
    return {"id": str(existing.id), "status": existing.status}
