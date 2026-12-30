"""Only prepare an internal review. This service never contacts a customer."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.agent.orchestrator import compute_payload_hash
from app.models import (
    ApprovalRequest,
    CollectionTask,
    CommunicationConsent,
    Dispute,
    Invoice,
    PaymentCommitment,
)
from app.models.enums import ActorType
from app.modules.receivables.money import business_today
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES
from app.services.audit import record_audit_log
from app.services.automation_gates import is_automation_paused
from app.services.demo_guard import is_demo_organization


def review_task(db: Session, org: UUID, task_id: UUID, approval_id: UUID) -> str:
    if is_demo_organization(db, org):
        return "demo_workspace_blocked"
    paused, _ = is_automation_paused(db, organization_id=org)
    if paused:
        return "automation_paused"
    task = db.scalar(
        select(CollectionTask)
        .where(CollectionTask.organization_id == org, CollectionTask.id == task_id)
        .with_for_update()
    )
    today = business_today()
    if (
        not task
        or task.status != "open"
        or not task.scheduled_for
        or task.scheduled_for > today
        or not task.invoice_id
    ):
        return "not_due"
    invoice = db.scalar(
        select(Invoice).where(
            Invoice.organization_id == org,
            Invoice.id == task.invoice_id,
            Invoice.customer_id == task.customer_id,
        )
    )
    if (
        not invoice
        or invoice.status in TERMINAL_INACTIVE_STATUSES
        or invoice.outstanding_amount <= 0
    ):
        return "inactive"
    if db.scalar(
        select(Dispute.id).where(
            Dispute.organization_id == org,
            Dispute.customer_id == task.customer_id,
            or_(Dispute.invoice_id == task.invoice_id, Dispute.invoice_id.is_(None)),
            Dispute.pause_reminders.is_(True),
            Dispute.status.notin_(["closed", "resolved", "rejected"]),
        )
    ):
        return "dispute"
    if db.scalar(
        select(PaymentCommitment.id).where(
            PaymentCommitment.organization_id == org,
            PaymentCommitment.customer_id == task.customer_id,
            or_(
                PaymentCommitment.invoice_id == task.invoice_id,
                PaymentCommitment.invoice_id.is_(None),
            ),
            PaymentCommitment.status.in_(
                ["pending", "confirmed", "partially_fulfilled", "ambiguous", "awaiting_review"]
            ),
            or_(
                PaymentCommitment.expected_payment_date.is_(None),
                PaymentCommitment.expected_payment_date >= today,
            ),
        )
    ):
        return "promise"
    approval = db.scalar(
        select(ApprovalRequest)
        .where(
            ApprovalRequest.organization_id == org,
            ApprovalRequest.id == approval_id,
            ApprovalRequest.customer_id == task.customer_id,
            ApprovalRequest.invoice_id == task.invoice_id,
            ApprovalRequest.action_type == "draft_customer_message",
            ApprovalRequest.status == "completed",
            ApprovalRequest.reviewed_by_user_id.is_not(None),
            ApprovalRequest.expires_at > datetime.now(UTC),
        )
        .with_for_update()
    )
    if (
        not approval
        or approval.payload_sha256 != compute_payload_hash(approval.payload_json)
        or approval.payload_json.get("task_id") != str(task_id)
    ):
        return "approval_required"
    channel = approval.payload_json.get("channel")
    if channel not in ("email", "sms", "whatsapp") or not db.scalar(
        select(CommunicationConsent.id).where(
            CommunicationConsent.organization_id == org,
            CommunicationConsent.customer_id == task.customer_id,
            CommunicationConsent.channel == channel,
            CommunicationConsent.purpose == "collections",
            CommunicationConsent.status == "granted",
            CommunicationConsent.opted_out_at.is_(None),
            CommunicationConsent.consented_at.is_not(None),
        )
    ):
        return "consent_required"
    task.status = "paused"
    task.paused_reason = "Approved draft awaiting manual dispatch and final consent check"
    record_audit_log(
        db,
        organization_id=org,
        actor_id=None,
        actor_type=ActorType.SYSTEM,
        action="collection.reviewed",
        entity_type="collection_task",
        entity_id=task.id,
        request_id=None,
        after_summary={"approval_id": str(approval.id)},
    )
    db.commit()
    return "manual_dispatch_required"
