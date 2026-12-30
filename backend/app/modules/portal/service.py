"""Secure Customer Self-Service Payment Portal.

Security invariants:
- Uses dedicated HMAC-signed JWTs (`iss='collectiq-portal'`, `purpose='customer_portal'`)
  distinct from internal workspace auth tokens.
- Supports immediate server-side revocation tracked via immutable audit logs (no schema change).
- Strictly scopes every query to `(token.org_id, token.customer_id)`.
- NEVER exposes internal AI risk scores, ML probabilities, PredictIQ drivers, internal notes,
  collection strategy, or any other customer's records.
- Promises submitted via the portal enter `awaiting_review` and NEVER auto-update balances.
- Disputes raised via the portal automatically set `pause_reminders=True`.
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import jwt
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import CollectIQError, ConflictError, NotFoundError, UnauthorizedError
from app.models.agent_recovery import (
    Conversation,
    ConversationMessage,
    Dispute,
    PaymentCommitment,
    PaymentLink,
)
from app.models.enums import ActorType, InvoiceStatus, PaymentStatus
from app.models.operations import AuditLog
from app.models.receivables import Customer, Invoice, Payment, PaymentAllocation
from app.models.tenancy import Organization
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES
from app.services.audit import record_audit_log

PORTAL_ISSUER = "collectiq-portal"
PORTAL_PURPOSE = "customer_portal"
PORTAL_ALG = "HS256"


def _csv_safe(value: Any) -> str:
    """Neutralize spreadsheet formula injection (`=`, `+`, `-`, `@`)."""
    txt = str(value if value is not None else "")
    if txt and txt[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{txt}"
    return txt


def issue_portal_token(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    customer_id: UUID,
    expires_hours: int = 72,
    request_id: str | None = None,
) -> dict[str, Any]:
    cust = db.execute(
        select(Customer).where(
            Customer.id == customer_id,
            Customer.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if cust is None:
        raise NotFoundError("Customer not found in this organization.")

    safe_hours = max(1, min(168, int(expires_hours)))
    now = datetime.now(UTC)
    exp = now + timedelta(hours=safe_hours)
    jti = uuid.uuid4().hex
    token = jwt.encode(
        {
            "iss": PORTAL_ISSUER,
            "purpose": PORTAL_PURPOSE,
            "jti": jti,
            "org_id": str(organization_id),
            "customer_id": str(customer_id),
            "iat": int(now.timestamp()),
            "exp": int(exp.timestamp()),
        },
        get_settings().secret_key,
        algorithm=PORTAL_ALG,
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="portal.token_issued",
        entity_type="portal_token",
        entity_id=jti,
        request_id=request_id,
        after_summary={
            "customer_id": str(customer_id),
            "customer_name": cust.display_name,
            "expires_at": exp.isoformat(),
        },
    )
    db.commit()
    return {
        "jti": jti,
        "customer_id": str(customer_id),
        "customer_name": cust.display_name,
        "expires_at": exp.isoformat(),
        "portal_path": f"/portal/{token}",
        "token": token,
    }


def revoke_portal_token(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    jti: str,
    request_id: str | None = None,
) -> dict[str, Any]:
    issued = db.execute(
        select(AuditLog.id).where(
            AuditLog.organization_id == organization_id,
            AuditLog.action == "portal.token_issued",
            AuditLog.entity_id == jti,
        )
    ).scalar_one_or_none()
    if issued is None:
        raise NotFoundError("Portal token not found for this organization.")

    already = db.execute(
        select(AuditLog.id).where(
            AuditLog.organization_id == organization_id,
            AuditLog.action == "portal.token_revoked",
            AuditLog.entity_id == jti,
        )
    ).scalar_one_or_none()
    if already is not None:
        return {"jti": jti, "status": "revoked"}

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="portal.token_revoked",
        entity_type="portal_token",
        entity_id=jti,
        request_id=request_id,
        after_summary={"revoked": True},
    )
    db.commit()
    return {"jti": jti, "status": "revoked"}


def list_portal_tokens(db: Session, *, organization_id: UUID) -> list[dict[str, Any]]:
    issued_rows = (
        db.execute(
            select(AuditLog)
            .where(
                AuditLog.organization_id == organization_id,
                AuditLog.action == "portal.token_issued",
            )
            .order_by(AuditLog.created_at.desc())
            .limit(40)
        )
        .scalars()
        .all()
    )
    revoked_jtis = {
        str(r[0])
        for r in db.execute(
            select(AuditLog.entity_id).where(
                AuditLog.organization_id == organization_id,
                AuditLog.action == "portal.token_revoked",
            )
        ).all()
        if r[0]
    }
    now = datetime.now(UTC)
    result: list[dict[str, Any]] = []
    for row in issued_rows:
        summary = row.after_summary or {}
        exp_raw = summary.get("expires_at")
        is_expired = False
        if exp_raw:
            try:
                is_expired = datetime.fromisoformat(str(exp_raw)) < now
            except ValueError:
                is_expired = True
        jti = str(row.entity_id or "")
        status = "revoked" if jti in revoked_jtis else ("expired" if is_expired else "active")
        result.append(
            {
                "jti": jti,
                "customer_id": summary.get("customer_id"),
                "customer_name": summary.get("customer_name"),
                "issued_at": row.created_at.isoformat(),
                "expires_at": exp_raw,
                "status": status,
            }
        )
    return result


def verify_portal_token(db: Session, raw_token: str) -> tuple[UUID, UUID, str]:
    if not raw_token or len(raw_token) > 2048:
        raise UnauthorizedError("Missing or malformed portal access token.")
    try:
        claims = jwt.decode(
            raw_token,
            get_settings().secret_key,
            algorithms=[PORTAL_ALG],
            issuer=PORTAL_ISSUER,
            options={"require": ["exp", "iat", "jti", "org_id", "customer_id", "purpose"]},
        )
    except jwt.ExpiredSignatureError:
        raise UnauthorizedError("This portal link has expired. Request a new link.") from None
    except jwt.InvalidTokenError:
        raise UnauthorizedError("Invalid portal access token.") from None

    if claims.get("purpose") != PORTAL_PURPOSE:
        raise UnauthorizedError("Invalid token scope for customer portal.")

    org_id = UUID(str(claims["org_id"]))
    customer_id = UUID(str(claims["customer_id"]))
    jti = str(claims["jti"])

    revoked = db.execute(
        select(AuditLog.id).where(
            AuditLog.organization_id == org_id,
            AuditLog.action == "portal.token_revoked",
            AuditLog.entity_id == jti,
        )
    ).scalar_one_or_none()
    if revoked is not None:
        raise UnauthorizedError("This portal link has been revoked.")

    org = db.execute(
        select(Organization.id).where(Organization.id == org_id, Organization.is_active.is_(True))
    ).scalar_one_or_none()
    cust = db.execute(
        select(Customer.id).where(
            Customer.id == customer_id,
            Customer.organization_id == org_id,
        )
    ).scalar_one_or_none()
    if org is None or cust is None:
        raise UnauthorizedError("Portal account is no longer active.")

    return org_id, customer_id, jti


def get_portal_view(db: Session, *, org_id: UUID, customer_id: UUID) -> dict[str, Any]:
    org = db.execute(select(Organization).where(Organization.id == org_id)).scalar_one()
    cust = db.execute(
        select(Customer).where(Customer.id == customer_id, Customer.organization_id == org_id)
    ).scalar_one()
    today = business_today(org.timezone)

    invoices = (
        db.execute(
            select(Invoice)
            .where(
                Invoice.organization_id == org_id,
                Invoice.customer_id == customer_id,
                Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES),
            )
            .order_by(Invoice.due_date.asc())
        )
        .scalars()
        .all()
    )

    now_utc = datetime.now(UTC)
    active_links = {
        pl.invoice_id: pl
        for pl in db.execute(
            select(PaymentLink).where(
                PaymentLink.organization_id == org_id,
                PaymentLink.customer_id == customer_id,
                PaymentLink.status.in_(["created", "partially_paid"]),
                or_(PaymentLink.expires_at.is_(None), PaymentLink.expires_at > now_utc),
            )
        )
        .scalars()
        .all()
    }

    payments = (
        db.execute(
            select(Payment)
            .where(
                Payment.organization_id == org_id,
                Payment.customer_id == customer_id,
                Payment.status == PaymentStatus.RECORDED.value,
            )
            .order_by(Payment.payment_date.desc())
            .limit(30)
        )
        .scalars()
        .all()
    )

    from app.models.dispute_resolution import (
        DisputeEvent,
        DisputeResolutionProposal,
        InvoiceLineItem,
    )
    from app.modules.disputes.service import STATUS_LABELS

    inv_ids = [inv.id for inv in invoices]
    lines_by_inv: dict[UUID, list[dict[str, Any]]] = {}
    if inv_ids:
        for li in (
            db.execute(
                select(InvoiceLineItem)
                .where(
                    InvoiceLineItem.organization_id == org_id,
                    InvoiceLineItem.invoice_id.in_(inv_ids),
                )
                .order_by(InvoiceLineItem.line_number.asc())
            )
            .scalars()
            .all()
        ):
            lines_by_inv.setdefault(li.invoice_id, []).append(
                {
                    "id": str(li.id),
                    "description": li.description,
                    "quantity": f"{li.quantity:.3f}",
                    "unit": li.unit,
                    "unit_price": f"{li.unit_price:.2f}",
                    "final_line_amount": f"{li.final_line_amount:.2f}",
                }
            )

    portal_disputes = (
        db.execute(
            select(Dispute)
            .where(
                Dispute.organization_id == org_id,
                Dispute.customer_id == customer_id,
                Dispute.is_customer_visible.is_(True),
            )
            .order_by(Dispute.created_at.desc())
        )
        .scalars()
        .all()
    )
    disp_ids = [d.id for d in portal_disputes]
    shared_proposals_by_disp: dict[UUID, list[dict[str, Any]]] = {}
    visible_events_by_disp: dict[UUID, list[dict[str, Any]]] = {}
    if disp_ids:
        for prop in (
            db.execute(
                select(DisputeResolutionProposal).where(
                    DisputeResolutionProposal.organization_id == org_id,
                    DisputeResolutionProposal.dispute_id.in_(disp_ids),
                    DisputeResolutionProposal.is_customer_visible.is_(True),
                )
            )
            .scalars()
            .all()
        ):
            shared_proposals_by_disp.setdefault(prop.dispute_id, []).append(
                {
                    "id": str(prop.id),
                    "title": prop.title,
                    "proposed_immediate_payment": (
                        f"{prop.proposed_immediate_payment:.2f}"
                        if prop.proposed_immediate_payment is not None
                        else None
                    ),
                    "expected_resolution_date": (
                        prop.expected_resolution_date.isoformat()
                        if prop.expected_resolution_date
                        else None
                    ),
                    "status": prop.status,
                }
            )
        for ev in (
            db.execute(
                select(DisputeEvent)
                .where(
                    DisputeEvent.organization_id == org_id,
                    DisputeEvent.dispute_id.in_(disp_ids),
                    DisputeEvent.is_customer_visible.is_(True),
                )
                .order_by(DisputeEvent.created_at.asc())
            )
            .scalars()
            .all()
        ):
            visible_events_by_disp.setdefault(ev.dispute_id, []).append(
                {
                    "summary": ev.summary,
                    "created_at": ev.created_at.isoformat(),
                }
            )

    inv_num_map = {inv.id: inv.invoice_number for inv in invoices}
    open_total = ZERO
    inv_items: list[dict[str, Any]] = []
    for inv in invoices:
        bal = to_money(inv.outstanding_amount)
        if bal > ZERO:
            open_total += bal
        pl = active_links.get(inv.id)
        inv_items.append(
            {
                "id": str(inv.id),
                "invoice_number": inv.invoice_number,
                "invoice_date": inv.invoice_date.isoformat(),
                "due_date": inv.due_date.isoformat(),
                "total_amount": f"{to_money(inv.total_amount):.2f}",
                "outstanding_amount": f"{bal:.2f}",
                "currency": inv.currency,
                "status": "paid"
                if inv.status == InvoiceStatus.PAID.value or bal == ZERO
                else ("overdue" if inv.due_date < today else "open"),
                "line_items": lines_by_inv.get(inv.id, []),
                "payment_link": {
                    "url": pl.short_url,
                    "amount": f"{to_money(pl.amount):.2f}",
                    "mode": pl.mode,
                    "provider": pl.provider,
                    "is_simulated": bool(pl.is_simulated),
                    "expires_at": pl.expires_at.isoformat() if pl.expires_at else None,
                }
                if pl is not None
                and pl.short_url
                and pl.status != "review_required"
                and bal > ZERO
                else None,
            }
        )

    # Strictly ZERO internal AI risk scores, probabilities, costs, notes, or other customers!
    return {
        "organization_name": org.name,
        "customer_name": cust.display_name,
        "currency": org.default_currency,
        "as_of_date": today.isoformat(),
        "total_outstanding": f"{open_total:.2f}",
        "payment_mode": get_settings().payment_mode,
        "invoices": inv_items,
        "my_disputes": [
            {
                "id": str(d.id),
                "invoice_number": inv_num_map.get(d.invoice_id) if d.invoice_id else None,
                "category": d.category,
                "status": d.status,
                "status_label": STATUS_LABELS.get(d.status, d.status.replace("_", " ").title()),
                "description": d.description,
                "disputed_amount": (
                    f"{to_money(d.disputed_amount):.2f}" if d.disputed_amount is not None else None
                ),
                "created_at": d.created_at.isoformat(),
                "shared_proposals": shared_proposals_by_disp.get(d.id, []),
                "updates": visible_events_by_disp.get(d.id, []),
            }
            for d in portal_disputes
        ],
        "confirmed_payments": [
            {
                "payment_date": p.payment_date.isoformat(),
                "amount": f"{to_money(p.amount):.2f}",
                "payment_mode": p.payment_mode,
                "reference_number": p.reference_number,
                "is_simulated": bool(p.is_simulated),
            }
            for p in payments
        ],
    }


def export_portal_statement_csv(db: Session, *, org_id: UUID, customer_id: UUID) -> str:
    view = get_portal_view(db, org_id=org_id, customer_id=customer_id)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["Invoice Number", "Invoice Date", "Due Date", "Total INR", "Outstanding INR", "Status"]
    )
    for inv in view["invoices"]:
        writer.writerow(
            [
                _csv_safe(inv["invoice_number"]),
                _csv_safe(inv["invoice_date"]),
                _csv_safe(inv["due_date"]),
                _csv_safe(inv["total_amount"]),
                _csv_safe(inv["outstanding_amount"]),
                _csv_safe(inv["status"]),
            ]
        )
    return buf.getvalue()


def submit_portal_commitment(
    db: Session,
    *,
    org_id: UUID,
    customer_id: UUID,
    invoice_id: UUID,
    promised_amount: Decimal,
    expected_payment_date: date,
    notes: str = "",
) -> dict[str, Any]:
    inv = db.execute(
        select(Invoice).where(
            Invoice.id == invoice_id,
            Invoice.organization_id == org_id,
            Invoice.customer_id == customer_id,
        )
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundError("Invoice not found for this account.")
    if inv.status in (TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}):
        raise ConflictError("Cannot submit a payment commitment for a closed or paid invoice.")
    amt = to_money(promised_amount)
    if amt <= ZERO or amt > to_money(inv.outstanding_amount):
        raise CollectIQError(
            "Committed amount must be positive and cannot exceed invoice balance.",
            status_code=422,
        )
    commitment = PaymentCommitment(
        organization_id=org_id,
        customer_id=customer_id,
        invoice_id=invoice_id,
        promised_amount=amt,
        expected_payment_date=expected_payment_date,
        is_partial=amt < to_money(inv.outstanding_amount),
        is_conditional=False,
        confirmation_status="awaiting_review",
        status="awaiting_review",
        supporting_text=notes.strip()[:500] or "Submitted via Customer Self-Service Portal.",
        notes="Customer portal submission — balance unchanged until verified payment.",
    )
    db.add(commitment)
    db.flush()
    record_audit_log(
        db,
        organization_id=org_id,
        actor_id=None,
        actor_type=ActorType.SYSTEM,
        action="portal.commitment_submitted",
        entity_type="payment_commitment",
        entity_id=commitment.id,
        request_id=None,
        after_summary={
            "invoice_id": str(invoice_id),
            "promised_amount": f"{amt:.2f}",
            "expected_payment_date": expected_payment_date.isoformat(),
        },
    )
    db.commit()
    return {
        "id": str(commitment.id),
        "status": commitment.status,
        "message": "Payment commitment received for review. Invoice balance remains unchanged.",
    }


def submit_portal_dispute(
    db: Session,
    *,
    org_id: UUID,
    customer_id: UUID,
    invoice_id: UUID,
    category: str,
    description: str,
    disputed_quantity: Decimal | None = None,
    claimed_amount: Decimal | None = None,
    invoice_line_item_id: UUID | None = None,
) -> dict[str, Any]:
    from app.modules.disputes.service import create_dispute

    line_allocs = (
        [
            {
                "invoice_line_item_id": str(invoice_line_item_id),
                "disputed_quantity": str(disputed_quantity)
                if disputed_quantity is not None
                else None,
                "claimed_amount": str(claimed_amount) if claimed_amount is not None else None,
            }
        ]
        if invoice_line_item_id is not None
        else None
    )
    dispute = create_dispute(
        db,
        organization_id=org_id,
        actor_id=None,
        customer_id=customer_id,
        invoice_id=invoice_id,
        category=category.strip()[:48] or "general_invoice_dispute",
        description=description.strip()[:1000],
        disputed_amount=claimed_amount if line_allocs is None else None,
        disputed_quantity=disputed_quantity,
        priority="high",
        pause_reminders=True,
        source_channel="customer_portal",
        line_allocations=line_allocs,
    )
    return {
        "id": str(dispute.id),
        "status": dispute.status,
        "pause_reminders": True,
        "message": "Issue reported and automated reminders paused pending supplier review.",
    }


def upload_portal_dispute_evidence(
    db: Session,
    *,
    org_id: UUID,
    customer_id: UUID,
    dispute_id: UUID,
    filename: str,
    content: bytes,
    checklist_key: str = "other",
) -> dict[str, Any]:
    from app.modules.disputes.service import upload_dispute_evidence

    dispute = db.execute(
        select(Dispute).where(
            Dispute.id == dispute_id,
            Dispute.organization_id == org_id,
            Dispute.customer_id == customer_id,
        )
    ).scalar_one_or_none()
    if dispute is None:
        raise NotFoundError("Payment issue not found for this account.")
    return upload_dispute_evidence(
        db,
        organization_id=org_id,
        dispute_id=dispute_id,
        filename=filename,
        content=content,
        checklist_key=checklist_key,
        uploaded_by_type="customer_portal",
        is_customer_visible=True,
    )


def respond_portal_proposal(
    db: Session,
    *,
    org_id: UUID,
    customer_id: UUID,
    dispute_id: UUID,
    proposal_id: UUID,
    decision: str,
    note: str = "",
) -> dict[str, Any]:
    from app.models.dispute_resolution import DisputeResolutionProposal
    from app.modules.disputes.service import _log_event

    dispute = db.execute(
        select(Dispute).where(
            Dispute.id == dispute_id,
            Dispute.organization_id == org_id,
            Dispute.customer_id == customer_id,
        )
    ).scalar_one_or_none()
    if dispute is None:
        raise NotFoundError("Payment issue not found for this account.")
    prop = db.execute(
        select(DisputeResolutionProposal).where(
            DisputeResolutionProposal.id == proposal_id,
            DisputeResolutionProposal.dispute_id == dispute_id,
            DisputeResolutionProposal.organization_id == org_id,
            DisputeResolutionProposal.is_customer_visible.is_(True),
        )
    ).scalar_one_or_none()
    if prop is None:
        raise NotFoundError("Shared proposal not found.")
    if decision not in {"accept", "reject"}:
        raise CollectIQError("Decision must be 'accept' or 'reject'.", status_code=422)
    prop.status = "customer_accepted" if decision == "accept" else "customer_rejected"
    prop.customer_response_note = note.strip()[:500] or None
    _log_event(
        db,
        dispute=dispute,
        actor_type="customer",
        source="customer_portal",
        event_type=f"proposal_{prop.status}",
        summary=f"Customer {decision}ed shared proposal: {prop.title}.",
        is_customer_visible=True,
    )
    db.commit()
    return {"id": str(prop.id), "status": prop.status}


def submit_portal_clarification(
    db: Session,
    *,
    org_id: UUID,
    customer_id: UUID,
    message: str,
) -> dict[str, Any]:
    cust = db.execute(
        select(Customer).where(Customer.id == customer_id, Customer.organization_id == org_id)
    ).scalar_one()
    conv = Conversation(
        organization_id=org_id,
        customer_id=customer_id,
        channel="customer_portal",
        title=f"Portal Clarification — {cust.display_name}",
    )
    db.add(conv)
    db.flush()
    msg = ConversationMessage(
        organization_id=org_id,
        conversation_id=conv.id,
        direction="inbound",
        sender_name=cust.display_name,
        raw_text=message.strip()[:2000],
        message_timestamp=datetime.now(UTC),
        ai_analysis_status="not_analyzed",
    )
    db.add(msg)
    db.commit()
    return {"id": str(msg.id), "status": "received"}


# Keep PaymentAllocation imported check clean if unused externally
_ = PaymentAllocation
