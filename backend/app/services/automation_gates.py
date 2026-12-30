"""Pre-dispatch collection automation policy evaluator & emergency pause controls.

Never dispatches external messages directly — evaluates all safety gates honestly
so both manual review and Redis/Celery workers respect consent, disputes, promises,
frequency caps, quiet hours (IST), emergency pause, and provider availability.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.agent.orchestrator import get_or_create_policy
from app.core.exceptions import NotFoundError
from app.messaging.channels import get_email_sms_status
from app.messaging.whatsapp import get_whatsapp_status
from app.models.agent_recovery import (
    ApprovalRequest,
    CollectionTask,
    CommunicationConsent,
    Dispute,
    OutboundMessage,
    PaymentCommitment,
)
from app.models.enums import InvoiceStatus
from app.models.operations import AuditLog
from app.models.receivables import Invoice
from app.modules.receivables.money import ZERO, business_today
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES
from app.services.audit import record_audit_log
from app.services.demo_guard import is_demo_organization


def is_automation_paused(db: Session, *, organization_id: UUID) -> tuple[bool, str | None]:
    row = db.execute(
        select(AuditLog)
        .where(
            AuditLog.organization_id == organization_id,
            AuditLog.action == "automation.pause_changed",
        )
        .order_by(AuditLog.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None or not row.after_summary:
        return False, None
    return bool(row.after_summary.get("paused", False)), row.after_summary.get("reason")


def set_automation_pause(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    paused: bool,
    reason: str = "",
    request_id: str | None = None,
) -> dict[str, Any]:
    clean_reason = reason.strip()[:240] or (
        "Emergency pause enabled by administrator." if paused else "Automation pause lifted."
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="automation.pause_changed",
        entity_type="collection_policy",
        entity_id=organization_id,
        request_id=request_id,
        after_summary={"paused": bool(paused), "reason": clean_reason},
    )
    db.commit()
    return {"paused": bool(paused), "reason": clean_reason}


def _in_quiet_hours(tz_name: str, start_hhmm: str, end_hhmm: str) -> bool:
    try:
        local_now = datetime.now(ZoneInfo(tz_name)).strftime("%H:%M")
    except Exception:
        local_now = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%H:%M")
    if start_hhmm <= end_hhmm:
        return start_hhmm <= local_now < end_hhmm
    # Wraps midnight (e.g., 19:00 -> 09:00)
    return local_now >= start_hhmm or local_now < end_hhmm


def _provider_ready(channel: str) -> bool:
    if channel == "whatsapp":
        return get_whatsapp_status().get("status") in {"configured", "connected"}
    integ = get_email_sms_status()
    return integ.get(channel, {}).get("status") in {"configured", "connected"}


def evaluate_dispatch_gates(
    db: Session,
    *,
    organization_id: UUID,
    task_id: UUID,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Dry-run evaluation of every safety gate before any collection message dispatch."""
    today = business_today(timezone_name)
    paused, pause_reason = is_automation_paused(db, organization_id=organization_id)
    policy = get_or_create_policy(db, organization_id=organization_id)

    task = db.execute(
        select(CollectionTask).where(
            CollectionTask.id == task_id,
            CollectionTask.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if task is None:
        raise NotFoundError("Collection task not found in this organization.")

    inv = (
        db.execute(
            select(Invoice).where(
                Invoice.id == task.invoice_id,
                Invoice.organization_id == organization_id,
            )
        ).scalar_one_or_none()
        if task.invoice_id
        else None
    )
    balance_ok = (
        inv is not None
        and inv.outstanding_amount > ZERO
        and inv.status not in (TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value})
    )

    has_dispute = bool(
        db.execute(
            select(Dispute.id).where(
                Dispute.organization_id == organization_id,
                Dispute.customer_id == task.customer_id,
                or_(Dispute.invoice_id == task.invoice_id, Dispute.invoice_id.is_(None)),
                Dispute.pause_reminders.is_(True),
                Dispute.status.notin_(["closed", "resolved", "rejected"]),
            )
        ).scalar_one_or_none()
    )

    has_active_promise = bool(
        db.execute(
            select(PaymentCommitment.id).where(
                PaymentCommitment.organization_id == organization_id,
                PaymentCommitment.customer_id == task.customer_id,
                or_(
                    PaymentCommitment.invoice_id == task.invoice_id,
                    PaymentCommitment.invoice_id.is_(None),
                ),
                PaymentCommitment.status.in_(["confirmed", "pending", "partially_fulfilled"]),
                or_(
                    PaymentCommitment.expected_payment_date.is_(None),
                    PaymentCommitment.expected_payment_date >= today,
                ),
            )
        ).scalar_one_or_none()
    )

    channel = policy.preferred_channel
    has_consent = bool(
        db.execute(
            select(CommunicationConsent.id).where(
                CommunicationConsent.organization_id == organization_id,
                CommunicationConsent.customer_id == task.customer_id,
                CommunicationConsent.channel == channel,
                CommunicationConsent.purpose == "collections",
                CommunicationConsent.status == "granted",
                CommunicationConsent.opted_out_at.is_(None),
                CommunicationConsent.consented_at.is_not(None),
            )
        ).scalar_one_or_none()
    )

    has_approval = bool(
        db.execute(
            select(ApprovalRequest.id).where(
                ApprovalRequest.organization_id == organization_id,
                ApprovalRequest.customer_id == task.customer_id,
                ApprovalRequest.action_type == "draft_customer_message",
                or_(
                    ApprovalRequest.invoice_id == task.invoice_id,
                    ApprovalRequest.invoice_id.is_(None),
                ),
                ApprovalRequest.status.in_(["approved", "completed"]),
                ApprovalRequest.reviewed_by_user_id.is_not(None),
                or_(
                    ApprovalRequest.expires_at.is_(None),
                    ApprovalRequest.expires_at > datetime.now(UTC),
                ),
            )
        ).scalar_one_or_none()
    )

    week_ago = datetime.now(UTC) - timedelta(days=7)
    recent_msgs = int(
        db.execute(
            select(func.count(OutboundMessage.id)).where(
                OutboundMessage.organization_id == organization_id,
                OutboundMessage.customer_id == task.customer_id,
                OutboundMessage.created_at >= week_ago,
                OutboundMessage.delivery_status.notin_(["failed", "cancelled"]),
            )
        ).scalar_one()
    )

    quiet_now = _in_quiet_hours(timezone_name, policy.quiet_hours_start, policy.quiet_hours_end)
    provider_ok = _provider_ready(channel)
    demo_org = is_demo_organization(db, organization_id)

    gates = [
        {
            "gate": "not_demo_workspace",
            "passed": not demo_org,
            "detail": (
                "Demo workspace: external communication disabled"
                if demo_org
                else "Production/live workspace"
            ),
        },
        {
            "gate": "emergency_pause_clear",
            "passed": not paused,
            "detail": pause_reason or "Automation active",
        },
        {"gate": "invoice_active_balance", "passed": balance_ok, "detail": "Open balance required"},
        {
            "gate": "no_blocking_dispute",
            "passed": not (policy.auto_pause_on_dispute and has_dispute),
            "detail": "Dispute open — reminders paused" if has_dispute else "No blocking dispute",
        },
        {
            "gate": "no_active_future_commitment",
            "passed": not has_active_promise,
            "detail": "Promise active" if has_active_promise else "No active future promise",
        },
        {
            "gate": "channel_consent_granted",
            "passed": has_consent,
            "detail": f"Consent checked for '{channel}'",
        },
        {
            "gate": "human_approval_present",
            "passed": has_approval or not policy.require_approval_for_all_actions,
            "detail": "Human approval gate enforced",
        },
        {
            "gate": "weekly_frequency_cap",
            "passed": recent_msgs < policy.max_reminders_per_week,
            "detail": f"{recent_msgs}/{policy.max_reminders_per_week} sent last 7d",
        },
        {
            "gate": "outside_quiet_hours",
            "passed": not quiet_now,
            "detail": f"Quiet hours {policy.quiet_hours_start}–{policy.quiet_hours_end} IST",
        },
        {
            "gate": "provider_configured",
            "passed": provider_ok,
            "detail": f"Provider status checked for '{channel}'",
        },
    ]
    return {
        "task_id": str(task_id),
        "channel": channel,
        "dry_run": True,
        "eligible_for_manual_dispatch": all(g["passed"] for g in gates),
        "gates": gates,
    }
