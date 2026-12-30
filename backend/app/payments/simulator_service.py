"""CollectIQ Payment Simulator service & atomic financial reconciliation engine.

ARCHITECTURE & FINANCIAL INTEGRITY:
- Strictly guarded by `assert_demo_for_simulator_payment()` on every operation.
- NEVER calls Razorpay or any external payment processor.
- Reuses `record_payment()` for real PostgreSQL ledger settlement, invoice recalculation,
  collection-goal attribution, and dispute balance updates inside ONE DB transaction.
- Row-level locking (`SELECT ... FOR UPDATE`) on `PaymentLink` and `Invoice` plus unique
  constraints (`idempotency_key`, `event_id`, `attempt_ref`) prevent double settlement
  and overpayment across concurrent requests or multiple active links.
- Public checkout responses contain strictly minimal customer-facing fields (zero ML risk
  scores, zero internal notes, zero organization IDs, zero customer financial history).
"""

from __future__ import annotations

import secrets
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import CollectIQError, ConflictError, NotFoundError
from app.models.agent_recovery import (
    CollectionTask,
    Dispute,
    PaymentCommitment,
    PaymentLink,
    SimulatedPaymentAttempt,
)
from app.models.enums import InvoiceStatus, PaymentMode, PaymentStatus
from app.models.receivables import Customer, Invoice, Payment
from app.models.tenancy import Organization
from app.modules.disputes.calculator import ACTIVE_DISPUTE_STATUSES, calculate_dispute_from_db
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES, record_payment
from app.payments.providers.simulator import (
    SimulatorPaymentProvider,
    build_checkout_url,
    build_simulation_reference,
    hash_checkout_token,
)
from app.payments.receipt_pdf import render_simulated_receipt_pdf
from app.schemas.receivables import AllocationItemInput, PaymentCreate
from app.services.audit import record_audit_log
from app.services.demo_guard import assert_demo_for_simulator_payment, is_demo_organization

VALID_METHODS = ("upi", "card", "netbanking", "bank_transfer")
VALID_OUTCOMES = ("success", "failed", "pending", "cancelled")

_METHOD_TO_PAYMENT_MODE: dict[str, PaymentMode] = {
    "upi": PaymentMode.UPI,
    "card": PaymentMode.CARD,
    "netbanking": PaymentMode.NEFT,
    "bank_transfer": PaymentMode.NEFT,
}


def _fmt_indian_inr(amount: Decimal) -> str:
    val = to_money(amount)
    integer_str, frac_str = f"{abs(val):.2f}".split(".")
    if len(integer_str) > 3:
        last3 = integer_str[-3:]
        rest = integer_str[:-3]
        groups: list[str] = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        grouped = ",".join(reversed(groups)) + "," + last3
    else:
        grouped = integer_str
    sign = "-" if val < ZERO else ""
    if frac_str == "00":
        return f"{sign}₹{grouped}"
    return f"{sign}₹{grouped}.{frac_str}"


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _is_expired(link: PaymentLink, now: datetime | None = None) -> bool:
    ref = now or _now_utc()
    if link.expires_at is None:
        return False
    exp = link.expires_at if link.expires_at.tzinfo else link.expires_at.replace(tzinfo=UTC)
    return exp <= ref


def get_simulator_status(db: Session, *, organization_id: UUID) -> dict[str, Any]:
    """Return safe, secret-free simulator configuration & workspace eligibility status."""
    settings = get_settings()
    demo_org = is_demo_organization(db, organization_id)
    prov = settings.payment_provider.strip().lower()
    mode = settings.payment_mode
    enabled = bool(settings.enable_payment_simulator)

    can_create = prov == "simulator" and enabled and mode == "test" and demo_org
    if prov != "simulator":
        reason = "External payment provider mode is active."
    elif not enabled:
        reason = "Payment simulator is disabled on this server."
    elif mode != "test":
        reason = "Payment simulator is blocked outside test mode."
    elif not demo_org:
        reason = "Simulated payments are restricted to isolated demo workspaces."
    else:
        reason = "Demo payments enabled. No real money will be transferred."

    return {
        "provider": prov,
        "payment_mode": mode,
        "simulator_enabled": enabled,
        "demo_only": True,
        "is_demo_workspace": demo_org,
        "can_create_links": can_create,
        "live_mode_disabled": mode != "live",
        "status_label": "Demo payments enabled" if can_create else "Unavailable",
        "message": reason,
        "public_frontend_url": settings.public_frontend_url.rstrip("/"),
    }


def get_invoice_collectible_breakdown(
    db: Session,
    *,
    organization_id: UUID,
    invoice: Invoice,
) -> dict[str, Any]:
    """Compute authoritative outstanding, disputed, and eligible collectible amounts in Decimal."""
    total = to_money(invoice.total_amount)
    paid = to_money(invoice.paid_amount)
    outstanding = to_money(invoice.outstanding_amount)

    if invoice.status in TERMINAL_INACTIVE_STATUSES or outstanding <= ZERO:
        return {
            "total_amount": total,
            "paid_amount": paid,
            "outstanding_amount": outstanding,
            "disputed_amount": ZERO,
            "eligible_amount": ZERO,
            "has_active_dispute": False,
            "dispute_requires_review": False,
            "dispute_count": 0,
        }

    active_disputes = (
        db.execute(
            select(Dispute).where(
                Dispute.organization_id == organization_id,
                Dispute.invoice_id == invoice.id,
                Dispute.status.in_(ACTIVE_DISPUTE_STATUSES),
            )
        )
        .scalars()
        .all()
    )
    if not active_disputes:
        return {
            "total_amount": total,
            "paid_amount": paid,
            "outstanding_amount": outstanding,
            "disputed_amount": ZERO,
            "eligible_amount": outstanding,
            "has_active_dispute": False,
            "dispute_requires_review": False,
            "dispute_count": 0,
        }

    # Authoritatively compute eligible undisputed ceiling via dispute calculator
    min_eligible = outstanding
    max_disputed = ZERO
    requires_review = False
    for d in active_disputes:
        calc = calculate_dispute_from_db(
            db, organization_id=organization_id, dispute=d, invoice=invoice
        )
        undisp_raw = calc.get("potentially_undisputed_amount")
        disp_raw = calc.get("claimed_disputed_amount")
        if undisp_raw is None:
            requires_review = True
            min_eligible = ZERO
            if disp_raw is not None:
                max_disputed = max(max_disputed, to_money(Decimal(str(disp_raw))))
            else:
                max_disputed = outstanding
        else:
            undisp_dec = max(ZERO, min(outstanding, to_money(Decimal(str(undisp_raw)))))
            min_eligible = min(min_eligible, undisp_dec)
            if disp_raw is not None:
                max_disputed = max(max_disputed, to_money(Decimal(str(disp_raw))))
            else:
                max_disputed = max(max_disputed, max(ZERO, outstanding - undisp_dec))

    disputed_amt = max(ZERO, min(outstanding, max(max_disputed, outstanding - min_eligible)))
    eligible_amt = max(ZERO, min(outstanding, min_eligible))
    return {
        "total_amount": total,
        "paid_amount": paid,
        "outstanding_amount": outstanding,
        "disputed_amount": disputed_amt,
        "eligible_amount": eligible_amt,
        "has_active_dispute": True,
        "dispute_requires_review": requires_review,
        "dispute_count": len(active_disputes),
    }


def _link_remaining_amount(link: PaymentLink, eligible_amount: Decimal) -> Decimal:
    link_rem = max(ZERO, to_money(link.amount) - to_money(link.paid_amount))
    return min(link_rem, max(ZERO, to_money(eligible_amount)))


def _sync_expired_link_status(db: Session, link: PaymentLink) -> None:
    if link.status in {"created", "partially_paid"} and _is_expired(link):
        link.status = "expired"
        db.flush()


def create_simulated_payment_link(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID | None,
    invoice_id: UUID,
    amount: Decimal,
    allow_partial_payments: bool = False,
    expires_at: datetime | None = None,
    expires_in_hours: int = 168,
    description: str | None = None,
    request_id: str | None = None,
    idempotency_key: str | None = None,
    commit: bool = True,
) -> dict[str, Any]:
    """Create a non-monetary demo payment link for an eligible open invoice."""
    assert_demo_for_simulator_payment(db, organization_id)

    req_amt = to_money(amount)
    if req_amt <= ZERO:
        raise CollectIQError("Requested payment amount must be greater than zero.")

    # Optional idempotency guard against accidental double-click creation
    if idempotency_key:
        dup = db.execute(
            select(PaymentLink).where(
                PaymentLink.organization_id == organization_id,
                PaymentLink.is_simulated.is_(True),
                PaymentLink.provider_link_id == idempotency_key[:160],
            )
        ).scalar_one_or_none()
        if dup is not None:
            return get_simulated_payment_link_detail(
                db, organization_id=organization_id, link_id=dup.id
            )

    invoice = db.execute(
        select(Invoice)
        .where(Invoice.id == invoice_id, Invoice.organization_id == organization_id)
        .with_for_update()
    ).scalar_one_or_none()
    if invoice is None:
        raise NotFoundError("Invoice not found in this organization.")
    if invoice.status in TERMINAL_INACTIVE_STATUSES:
        raise ConflictError(f"Cannot create a payment link for a '{invoice.status}' invoice.")
    if invoice.status == InvoiceStatus.PAID.value or to_money(invoice.outstanding_amount) <= ZERO:
        raise ConflictError("This invoice is already fully paid.")

    breakdown = get_invoice_collectible_breakdown(
        db, organization_id=organization_id, invoice=invoice
    )
    if breakdown["eligible_amount"] <= ZERO:
        raise ConflictError(
            "This invoice has no undisputed collectible balance available right now."
        )
    if req_amt > breakdown["eligible_amount"]:
        raise ConflictError(
            f"Requested amount ({_fmt_indian_inr(req_amt)}) exceeds eligible collectible "
            f"balance ({_fmt_indian_inr(breakdown['eligible_amount'])})."
        )

    now = _now_utc()
    if expires_at is not None:
        exp = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=UTC)
        if exp <= now:
            raise CollectIQError(
                "Expiry date must be in the future.",
                code="INVALID_EXPIRY",
                status_code=422,
            )
    else:
        safe_hours = max(1, min(720, int(expires_in_hours)))
        exp = now + timedelta(hours=safe_hours)

    customer = db.execute(
        select(Customer).where(
            Customer.id == invoice.customer_id,
            Customer.organization_id == organization_id,
        )
    ).scalar_one()

    provider = SimulatorPaymentProvider()
    ref_id = f"SIM-{invoice.invoice_number[-12:]}-{secrets.token_hex(2).upper()}"
    created = provider.create_payment_link(
        amount=req_amt,
        currency=invoice.currency,
        description=(description or f"Demo payment for invoice {invoice.invoice_number}").strip(),
        reference_id=ref_id,
        customer_name=customer.display_name,
        customer_email=customer.email,
        customer_phone=customer.phone_e164,
        expire_by_epoch=int(exp.timestamp()),
    )

    link = PaymentLink(
        organization_id=organization_id,
        customer_id=customer.id,
        invoice_id=invoice.id,
        provider="simulator",
        mode="test",
        is_simulated=True,
        provider_link_id=str(created["id"]),
        short_url=str(created["short_url"]),
        checkout_token_hash=str(created["token_hash"]),
        amount=req_amt,
        paid_amount=ZERO,
        currency=invoice.currency,
        status="created",
        allow_partial_payments=bool(allow_partial_payments),
        description=(description or f"Payment for invoice {invoice.invoice_number}").strip()[:400],
        expires_at=exp,
        provider_payload_summary={
            "reference_id": ref_id,
            "is_simulated": True,
            "disputed_at_creation": f"{breakdown['disputed_amount']:.2f}",
            "eligible_at_creation": f"{breakdown['eligible_amount']:.2f}",
        },
    )
    db.add(link)
    db.flush()

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="simulator.payment_link_created",
        entity_type="payment_link",
        entity_id=link.id,
        request_id=request_id,
        after_summary={
            "invoice_number": invoice.invoice_number,
            "customer_name": customer.display_name,
            "amount": f"{req_amt:.2f}",
            "allow_partial_payments": bool(allow_partial_payments),
            "is_simulated": True,
            "expires_at": exp.isoformat(),
        },
    )
    if commit:
        db.commit()
        db.refresh(link)
    return get_simulated_payment_link_detail(db, organization_id=organization_id, link_id=link.id)


def list_simulated_payment_links(
    db: Session,
    *,
    organization_id: UUID,
    search: str | None = None,
    status_filter: str | None = None,
    payment_status: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict[str, Any]:
    """List tenant-scoped payment links with deduplicated KPI summary metrics."""
    rows = db.execute(
        select(PaymentLink, Customer.display_name, Invoice)
        .join(Customer, Customer.id == PaymentLink.customer_id)
        .join(Invoice, Invoice.id == PaymentLink.invoice_id)
        .where(PaymentLink.organization_id == organization_id)
        .order_by(PaymentLink.created_at.desc())
    ).all()

    now = _now_utc()
    status_changed = False
    for link, _, _ in rows:
        if link.status in {"created", "partially_paid"} and _is_expired(link, now):
            link.status = "expired"
            status_changed = True
    if status_changed:
        db.commit()

    # Load latest attempt per link
    link_ids = [link.id for link, _, _ in rows]
    attempts_by_link: dict[UUID, list[SimulatedPaymentAttempt]] = {}
    if link_ids:
        for att in (
            db.execute(
                select(SimulatedPaymentAttempt)
                .where(
                    SimulatedPaymentAttempt.organization_id == organization_id,
                    SimulatedPaymentAttempt.payment_link_id.in_(link_ids),
                )
                .order_by(SimulatedPaymentAttempt.created_at.desc())
            )
            .scalars()
            .all()
        ):
            attempts_by_link.setdefault(att.payment_link_id, []).append(att)

    # Deduplicated KPI calculation across all org links
    active_links = 0
    expired_links = 0
    awaiting_by_invoice: dict[UUID, Decimal] = {}
    inv_cache: dict[UUID, dict[str, Any]] = {}
    for link, _, inv in rows:
        if inv.id not in inv_cache:
            inv_cache[inv.id] = get_invoice_collectible_breakdown(
                db, organization_id=organization_id, invoice=inv
            )
        bd = inv_cache[inv.id]
        if link.status in {"created", "partially_paid"} and bd["eligible_amount"] > ZERO:
            active_links += 1
            rem = _link_remaining_amount(link, bd["eligible_amount"])
            prev = awaiting_by_invoice.get(inv.id, ZERO)
            awaiting_by_invoice[inv.id] = min(bd["eligible_amount"], max(prev, rem))
        elif link.status == "expired":
            expired_links += 1

    awaiting_total = to_money(sum(awaiting_by_invoice.values(), ZERO))

    # Payments received KPI from genuine recorded simulated payments (no double-counting)
    sim_paid_row = db.execute(
        select(
            func.coalesce(func.sum(Payment.amount), ZERO),
            func.count(Payment.id),
        ).where(
            Payment.organization_id == organization_id,
            Payment.is_simulated.is_(True),
            Payment.status == PaymentStatus.RECORDED.value,
        )
    ).one()
    payments_received_amount = to_money(sim_paid_row[0])
    payments_received_count = int(sim_paid_row[1])

    q = (search or "").strip().lower()
    st_f = (status_filter or "").strip().lower()
    ps_f = (payment_status or "").strip().lower()

    items: list[dict[str, Any]] = []
    for link, cname, inv in rows:
        if q and q not in cname.lower() and q not in inv.invoice_number.lower():
            continue
        if st_f and st_f != "all" and link.status.lower() != st_f:
            continue
        created_date = link.created_at.date()
        if date_from is not None and created_date < date_from:
            continue
        if date_to is not None and created_date > date_to:
            continue

        atts = attempts_by_link.get(link.id, [])
        latest_att = atts[0] if atts else None
        effective_pay_status = (
            latest_att.status
            if latest_att is not None
            else ("paid" if link.status == "paid" else "none")
        )
        if ps_f and ps_f != "all" and (
            (ps_f == "unpaid" and link.status == "paid")
            or (ps_f != "unpaid" and effective_pay_status.lower() != ps_f)
        ):
            continue

        bd = inv_cache[inv.id]
        rem_amt = (
            ZERO
            if link.status in {"paid", "cancelled", "expired"}
            else _link_remaining_amount(link, bd["eligible_amount"])
        )
        items.append(
            {
                "id": str(link.id),
                "invoice_id": str(inv.id),
                "customer_id": str(link.customer_id),
                "customer_name": cname,
                "invoice_number": inv.invoice_number,
                "invoice_due_date": inv.due_date.isoformat(),
                "invoice_outstanding": f"{bd['outstanding_amount']:.2f}",
                "disputed_amount": f"{bd['disputed_amount']:.2f}",
                "eligible_amount": f"{bd['eligible_amount']:.2f}",
                "provider": link.provider,
                "mode": link.mode,
                "is_simulated": bool(link.is_simulated),
                "provider_link_id": link.provider_link_id,
                "short_url": link.short_url,
                "amount": f"{to_money(link.amount):.2f}",
                "paid_amount": f"{to_money(link.paid_amount):.2f}",
                "remaining_amount": f"{rem_amt:.2f}",
                "allow_partial_payments": bool(link.allow_partial_payments),
                "currency": link.currency,
                "status": link.status,
                "last_outcome": link.last_outcome,
                "latest_attempt_status": latest_att.status if latest_att else None,
                "latest_attempt_id": str(latest_att.id) if latest_att else None,
                "receipt_number": link.receipt_number,
                "has_pending_attempt": any(a.status == "pending" for a in atts),
                "attempt_count": len(atts),
                "payment_id": str(link.payment_id) if link.payment_id else None,
                "expires_at": link.expires_at.isoformat() if link.expires_at else None,
                "created_at": link.created_at.isoformat(),
            }
        )

    return {
        "summary": {
            "active_links": active_links,
            "awaiting_payment": f"{awaiting_total:.2f}",
            "payments_received": f"{payments_received_amount:.2f}",
            "payments_received_count": payments_received_count,
            "expired_links": expired_links,
        },
        "items": items,
    }


def get_simulated_payment_link_detail(
    db: Session,
    *,
    organization_id: UUID,
    link_id: UUID,
) -> dict[str, Any]:
    """Retrieve full merchant-scoped payment link detail with attempts and timeline."""
    row = db.execute(
        select(PaymentLink, Customer, Invoice)
        .join(Customer, Customer.id == PaymentLink.customer_id)
        .join(Invoice, Invoice.id == PaymentLink.invoice_id)
        .where(
            PaymentLink.id == link_id,
            PaymentLink.organization_id == organization_id,
        )
    ).first()
    if row is None:
        raise NotFoundError("Payment link not found.")
    link, cust, inv = row
    _sync_expired_link_status(db, link)
    bd = get_invoice_collectible_breakdown(db, organization_id=organization_id, invoice=inv)

    attempts = (
        db.execute(
            select(SimulatedPaymentAttempt)
            .where(
                SimulatedPaymentAttempt.organization_id == organization_id,
                SimulatedPaymentAttempt.payment_link_id == link.id,
            )
            .order_by(SimulatedPaymentAttempt.created_at.desc())
        )
        .scalars()
        .all()
    )

    rem_amt = (
        ZERO
        if link.status in {"paid", "cancelled", "expired"}
        else _link_remaining_amount(link, bd["eligible_amount"])
    )

    timeline: list[dict[str, Any]] = [
        {
            "event": "link_created",
            "label": "Payment link created (Demo)",
            "timestamp": link.created_at.isoformat(),
            "amount": f"{to_money(link.amount):.2f}",
            "status": "created",
        }
    ]
    for att in sorted(attempts, key=lambda a: a.created_at):
        label_map = {
            "succeeded": f"Simulated payment received via {att.method.upper()}",
            "failed": f"Simulated payment failed ({att.method.upper()})",
            "pending": f"Simulated payment pending confirmation ({att.method.upper()})",
            "cancelled": f"Simulated payment cancelled ({att.method.upper()})",
        }
        timeline.append(
            {
                "event": f"attempt_{att.status}",
                "label": label_map.get(att.status, f"Payment attempt ({att.status})"),
                "timestamp": (att.reconciled_at or att.updated_at or att.created_at).isoformat(),
                "amount": f"{to_money(att.amount):.2f}",
                "status": att.status,
                "reference": att.attempt_ref,
                "receipt_number": att.receipt_number,
            }
        )
    if link.status == "cancelled":
        timeline.append(
            {
                "event": "link_cancelled",
                "label": "Payment link cancelled",
                "timestamp": link.updated_at.isoformat(),
                "amount": None,
                "status": "cancelled",
            }
        )
    elif link.status == "expired":
        timeline.append(
            {
                "event": "link_expired",
                "label": "Payment link expired",
                "timestamp": (link.expires_at or link.updated_at).isoformat(),
                "amount": None,
                "status": "expired",
            }
        )

    return {
        "id": str(link.id),
        "provider": link.provider,
        "mode": link.mode,
        "is_simulated": bool(link.is_simulated),
        "provider_link_id": link.provider_link_id,
        "short_url": link.short_url,
        "description": link.description,
        "amount": f"{to_money(link.amount):.2f}",
        "paid_amount": f"{to_money(link.paid_amount):.2f}",
        "remaining_amount": f"{rem_amt:.2f}",
        "allow_partial_payments": bool(link.allow_partial_payments),
        "currency": link.currency,
        "status": link.status,
        "last_outcome": link.last_outcome,
        "receipt_number": link.receipt_number,
        "payment_id": str(link.payment_id) if link.payment_id else None,
        "expires_at": link.expires_at.isoformat() if link.expires_at else None,
        "created_at": link.created_at.isoformat(),
        "customer": {
            "id": str(cust.id),
            "display_name": cust.display_name,
        },
        "invoice": {
            "id": str(inv.id),
            "invoice_number": inv.invoice_number,
            "invoice_date": inv.invoice_date.isoformat(),
            "due_date": inv.due_date.isoformat(),
            "total_amount": f"{bd['total_amount']:.2f}",
            "paid_amount": f"{bd['paid_amount']:.2f}",
            "outstanding_amount": f"{bd['outstanding_amount']:.2f}",
            "disputed_amount": f"{bd['disputed_amount']:.2f}",
            "eligible_amount": f"{bd['eligible_amount']:.2f}",
            "has_active_dispute": bd["has_active_dispute"],
            "status": inv.status,
        },
        "attempts": [
            {
                "id": str(a.id),
                "attempt_ref": a.attempt_ref,
                "event_id": a.event_id,
                "method": a.method,
                "amount": f"{to_money(a.amount):.2f}",
                "remaining_after_payment": (
                    f"{to_money(a.remaining_after_payment):.2f}"
                    if a.remaining_after_payment is not None
                    else None
                ),
                "status": a.status,
                "outcome": a.outcome,
                "receipt_number": a.receipt_number,
                "reconciliation_ref": a.reconciliation_ref,
                "failure_reason": a.failure_reason,
                "payment_id": str(a.payment_id) if a.payment_id else None,
                "reconciled_at": a.reconciled_at.isoformat() if a.reconciled_at else None,
                "created_at": a.created_at.isoformat(),
            }
            for a in attempts
        ],
        "timeline": timeline,
    }


def cancel_simulated_payment_link(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    link_id: UUID,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Cancel an active simulated payment link with row locking and audit logging."""
    assert_demo_for_simulator_payment(db, organization_id)
    link = db.execute(
        select(PaymentLink)
        .where(
            PaymentLink.id == link_id,
            PaymentLink.organization_id == organization_id,
            PaymentLink.is_simulated.is_(True),
        )
        .with_for_update()
    ).scalar_one_or_none()
    if link is None:
        raise NotFoundError("Simulated payment link not found.")
    if link.status in {"paid", "cancelled"}:
        raise ConflictError(f"Cannot cancel a payment link that is already '{link.status}'.")

    link.status = "cancelled"
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="simulator.payment_link_cancelled",
        entity_type="payment_link",
        entity_id=link.id,
        request_id=request_id,
        after_summary={"status": "cancelled", "is_simulated": True},
    )
    db.commit()
    return get_simulated_payment_link_detail(db, organization_id=organization_id, link_id=link.id)


def _lookup_public_link_by_token(
    db: Session,
    raw_token: str,
    *,
    for_update: bool = False,
) -> PaymentLink:
    cleaned = (raw_token or "").strip()
    if len(cleaned) < 16 or len(cleaned) > 128:
        raise NotFoundError("Payment link not found or invalid.")
    token_hash = hash_checkout_token(cleaned)
    stmt = select(PaymentLink).where(
        PaymentLink.checkout_token_hash == token_hash,
        PaymentLink.is_simulated.is_(True),
        PaymentLink.provider == "simulator",
    )
    if for_update:
        stmt = stmt.with_for_update()
    link = db.execute(stmt).scalar_one_or_none()
    if link is None:
        raise NotFoundError("Payment link not found or invalid.")
    # Always re-verify server-side simulator & demo-org safety guards
    assert_demo_for_simulator_payment(db, link.organization_id)
    return link


def get_public_checkout(db: Session, *, raw_token: str) -> dict[str, Any]:
    """Return strictly minimal public checkout DTO (zero merchant internals/ML/notes/org ID)."""
    link = _lookup_public_link_by_token(db, raw_token, for_update=False)
    _sync_expired_link_status(db, link)

    org = db.execute(
        select(Organization).where(Organization.id == link.organization_id)
    ).scalar_one()
    inv = db.execute(select(Invoice).where(Invoice.id == link.invoice_id)).scalar_one()
    bd = get_invoice_collectible_breakdown(db, organization_id=link.organization_id, invoice=inv)

    attempts = (
        db.execute(
            select(SimulatedPaymentAttempt)
            .where(
                SimulatedPaymentAttempt.organization_id == link.organization_id,
                SimulatedPaymentAttempt.payment_link_id == link.id,
            )
            .order_by(SimulatedPaymentAttempt.created_at.desc())
            .limit(10)
        )
        .scalars()
        .all()
    )

    rem_amt = (
        ZERO
        if link.status in {"paid", "cancelled", "expired"}
        else _link_remaining_amount(link, bd["eligible_amount"])
    )
    if link.status in {"created", "partially_paid"} and bd["eligible_amount"] <= ZERO:
        display_status = "paid" if bd["outstanding_amount"] <= ZERO else "on_hold"
    else:
        display_status = link.status

    latest_pending = next((a for a in attempts if a.status == "pending"), None)
    latest_succeeded = next((a for a in attempts if a.status == "succeeded"), None)

    return {
        "status": display_status,
        "is_simulated": True,
        "banner_text": "Demo checkout · No real money will be transferred.",
        "merchant_name": org.name,
        "invoice_number": inv.invoice_number,
        "invoice_date": inv.invoice_date.isoformat(),
        "due_date": inv.due_date.isoformat(),
        "description": link.description or f"Payment for invoice {inv.invoice_number}",
        "currency": link.currency,
        "requested_amount": f"{to_money(link.amount):.2f}",
        "paid_amount": f"{to_money(link.paid_amount):.2f}",
        "remaining_amount": f"{rem_amt:.2f}",
        "eligible_balance": f"{bd['eligible_amount']:.2f}",
        "has_disputed_hold": bd["disputed_amount"] > ZERO,
        "allow_partial_payments": bool(link.allow_partial_payments),
        "expires_at": link.expires_at.isoformat() if link.expires_at else None,
        "methods": [
            {"id": "upi", "label": "UPI", "subtitle": "Illustrative UPI app flow (demo only)"},
            {
                "id": "card",
                "label": "Debit or Credit Card",
                "subtitle": "Preconfigured fictional demo card",
            },
            {
                "id": "netbanking",
                "label": "Net Banking",
                "subtitle": "Fictional demo banks (no login)",
            },
            {
                "id": "bank_transfer",
                "label": "Bank Transfer",
                "subtitle": "Fictional NEFT / RTGS reference",
            },
        ],
        "pending_attempt": {
            "id": str(latest_pending.id),
            "attempt_ref": latest_pending.attempt_ref,
            "method": latest_pending.method,
            "amount": f"{to_money(latest_pending.amount):.2f}",
            "created_at": latest_pending.created_at.isoformat(),
        }
        if latest_pending is not None
        else None,
        "latest_receipt": {
            "attempt_id": str(latest_succeeded.id),
            "receipt_number": latest_succeeded.receipt_number,
            "attempt_ref": latest_succeeded.attempt_ref,
            "reconciliation_ref": latest_succeeded.reconciliation_ref,
            "method": latest_succeeded.method,
            "amount": f"{to_money(latest_succeeded.amount):.2f}",
            "remaining_after_payment": (
                f"{to_money(latest_succeeded.remaining_after_payment):.2f}"
                if latest_succeeded.remaining_after_payment is not None
                else "0.00"
            ),
            "reconciled_at": (
                latest_succeeded.reconciled_at.isoformat()
                if latest_succeeded.reconciled_at
                else None
            ),
        }
        if latest_succeeded is not None
        else None,
        "recent_attempts": [
            {
                "id": str(a.id),
                "attempt_ref": a.attempt_ref,
                "method": a.method,
                "amount": f"{to_money(a.amount):.2f}",
                "status": a.status,
                "receipt_number": a.receipt_number,
                "created_at": a.created_at.isoformat(),
            }
            for a in attempts
        ],
    }


def _settle_verified_attempt_atomic(
    db: Session,
    *,
    link: PaymentLink,
    invoice: Invoice,
    attempt: SimulatedPaymentAttempt,
    actor_id: UUID | None = None,
) -> Payment:
    """Atomically settle a simulated payment through the real `record_payment()` ledger."""
    amt = to_money(attempt.amount)
    pay_mode = _METHOD_TO_PAYMENT_MODE.get(attempt.method, PaymentMode.OTHER)
    today = business_today("Asia/Kolkata")
    receipt_no = build_simulation_reference("SIM-RCPT")
    recon_ref = build_simulation_reference("SIM-REC")

    payment = record_payment(
        db,
        organization_id=link.organization_id,
        actor_id=actor_id,
        payload=PaymentCreate(
            customer_id=link.customer_id,
            payment_date=today,
            amount=amt,
            currency=link.currency,
            payment_mode=pay_mode,
            reference_number=attempt.attempt_ref,
            notes=(
                f"Simulated payment ({attempt.method.upper()}, demo only — no real money). "
                f"Event: {attempt.event_id}"
            ),
            allocations=[AllocationItemInput(invoice_id=invoice.id, allocated_amount=amt)],
        ),
        idempotency_key=f"sim_attempt:{attempt.id}",
        commit=False,
    )
    payment.is_simulated = True
    payment.simulation_reference = attempt.attempt_ref
    db.flush()

    # Refresh locked invoice to capture exact post-settlement balance
    db.refresh(invoice)
    rem_after = to_money(invoice.outstanding_amount)

    attempt.payment_id = payment.id
    attempt.status = "succeeded"
    attempt.outcome = "success"
    attempt.receipt_number = receipt_no
    attempt.reconciliation_ref = recon_ref
    attempt.remaining_after_payment = rem_after
    attempt.reconciled_at = _now_utc()

    new_paid_on_link = to_money(link.paid_amount) + amt
    link.paid_amount = new_paid_on_link
    link.payment_id = payment.id
    link.receipt_number = receipt_no
    link.last_outcome = "success"
    if new_paid_on_link >= to_money(link.amount) or rem_after <= ZERO:
        link.status = "paid"
    else:
        link.status = "partially_paid"

    # Update linked payment commitments strictly for this invoice
    commitments = (
        db.execute(
            select(PaymentCommitment).where(
                PaymentCommitment.organization_id == link.organization_id,
                PaymentCommitment.invoice_id == invoice.id,
                PaymentCommitment.status.in_(["confirmed", "pending", "partially_fulfilled"]),
            )
        )
        .scalars()
        .all()
    )
    remaining_for_promise = amt
    for c in sorted(commitments, key=lambda item: (item.created_at, str(item.id))):
        if remaining_for_promise <= ZERO:
            break
        promised = to_money(c.promised_amount) if c.promised_amount is not None else None
        applied = (
            remaining_for_promise
            if promised is None
            else min(remaining_for_promise, max(ZERO, promised - to_money(c.fulfilled_amount)))
        )
        if applied <= ZERO:
            continue
        remaining_for_promise = to_money(remaining_for_promise - applied)
        c.fulfilled_amount = to_money(c.fulfilled_amount) + applied
        if promised is not None and c.fulfilled_amount >= promised:
            c.status = "fulfilled"
        else:
            c.status = "partially_fulfilled"

    # Complete open follow-up tasks if invoice is fully settled
    if rem_after <= ZERO:
        tasks = (
            db.execute(
                select(CollectionTask).where(
                    CollectionTask.organization_id == link.organization_id,
                    CollectionTask.invoice_id == invoice.id,
                    CollectionTask.status.in_(["open", "pending", "in_progress", "scheduled"]),
                )
            )
            .scalars()
            .all()
        )
        for task in tasks:
            task.status = "completed"

    record_audit_log(
        db,
        organization_id=link.organization_id,
        actor_id=actor_id,
        action="simulator.payment_settled",
        entity_type="payment",
        entity_id=payment.id,
        after_summary={
            "is_simulated": True,
            "payment_link_id": str(link.id),
            "attempt_ref": attempt.attempt_ref,
            "receipt_number": receipt_no,
            "reconciliation_ref": recon_ref,
            "invoice_number": invoice.invoice_number,
            "method": attempt.method,
            "amount": f"{amt:.2f}",
            "remaining_after_payment": f"{rem_after:.2f}",
        },
    )
    return payment


def _serialize_attempt_response(
    attempt: SimulatedPaymentAttempt, link: PaymentLink
) -> dict[str, Any]:
    return {
        "attempt_id": str(attempt.id),
        "attempt_ref": attempt.attempt_ref,
        "event_id": attempt.event_id,
        "provider": "simulator",
        "is_simulated": True,
        "method": attempt.method,
        "amount": f"{to_money(attempt.amount):.2f}",
        "currency": attempt.currency,
        "status": attempt.status,
        "outcome": attempt.outcome,
        "link_status": link.status,
        "receipt_number": attempt.receipt_number,
        "reconciliation_ref": attempt.reconciliation_ref,
        "remaining_after_payment": (
            f"{to_money(attempt.remaining_after_payment):.2f}"
            if attempt.remaining_after_payment is not None
            else None
        ),
        "failure_reason": attempt.failure_reason,
        "reconciled_at": attempt.reconciled_at.isoformat() if attempt.reconciled_at else None,
        "created_at": attempt.created_at.isoformat(),
    }


def simulate_checkout_payment(
    db: Session,
    *,
    raw_token: str,
    amount: Decimal,
    method: str,
    outcome: str,
    idempotency_key: str,
) -> dict[str, Any]:
    """Process a simulated checkout attempt atomically with idempotency & row locking."""
    clean_method = method.strip().lower()
    clean_outcome = outcome.strip().lower()
    clean_idem = idempotency_key.strip()

    if clean_method not in VALID_METHODS:
        raise CollectIQError(f"Unsupported simulated payment method '{method}'.", status_code=422)
    if clean_outcome not in VALID_OUTCOMES:
        raise CollectIQError(f"Unsupported simulation outcome '{outcome}'.", status_code=422)
    if len(clean_idem) < 4 or len(clean_idem) > 120:
        raise CollectIQError("Valid idempotency_key is required (4–120 chars).", status_code=422)

    req_amt = to_money(amount)
    if req_amt <= ZERO:
        raise CollectIQError("Payment amount must be greater than zero.", status_code=422)

    # Acquire row lock on link FIRST to serialize concurrent double-clicks / tabs
    link = _lookup_public_link_by_token(db, raw_token, for_update=True)

    # Serialize retries with PostgreSQL transaction advisory lock
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy import text

        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"sim:{link.organization_id}:{clean_idem}"},
        )

    # Idempotency check: repeated request with same key returns existing outcome
    existing = db.execute(
        select(SimulatedPaymentAttempt).where(
            SimulatedPaymentAttempt.organization_id == link.organization_id,
            SimulatedPaymentAttempt.idempotency_key == clean_idem,
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.payment_link_id != link.id:
            raise ConflictError("Idempotency key already used for a different payment link.")
        return {**_serialize_attempt_response(existing, link), "idempotent_replay": True}

    _sync_expired_link_status(db, link)
    if link.status == "expired":
        db.commit()
        raise ConflictError("This demonstration payment link has expired.")
    if link.status == "cancelled":
        raise ConflictError("This demonstration payment link has been cancelled.")
    if link.status == "paid":
        raise ConflictError("This demonstration payment link is already paid.")

    # Acquire row lock on invoice to guarantee exact balance & prevent cross-link overpayment
    invoice = db.execute(
        select(Invoice)
        .where(Invoice.id == link.invoice_id, Invoice.organization_id == link.organization_id)
        .with_for_update()
    ).scalar_one()

    if invoice.status in TERMINAL_INACTIVE_STATUSES:
        raise ConflictError(f"Invoice is '{invoice.status}' and cannot accept payments.")

    breakdown = get_invoice_collectible_breakdown(
        db, organization_id=link.organization_id, invoice=invoice
    )
    if breakdown["eligible_amount"] <= ZERO:
        raise ConflictError(
            "No eligible balance remains on this invoice (already paid or under dispute hold)."
        )

    remaining_link = _link_remaining_amount(link, breakdown["eligible_amount"])
    if req_amt > remaining_link:
        raise ConflictError(
            f"Amount ({_fmt_indian_inr(req_amt)}) exceeds current eligible balance "
            f"({_fmt_indian_inr(remaining_link)})."
        )
    if not link.allow_partial_payments and req_amt != remaining_link:
        raise ConflictError(
            f"Partial payments are disabled for this link. "
            f"Please pay the full eligible amount ({_fmt_indian_inr(remaining_link)})."
        )

    attempt = SimulatedPaymentAttempt(
        organization_id=link.organization_id,
        payment_link_id=link.id,
        invoice_id=invoice.id,
        customer_id=link.customer_id,
        provider="simulator",
        is_simulated=True,
        attempt_ref=build_simulation_reference("SIM-PAY"),
        event_id=f"sim_evt_{secrets.token_hex(10)}",
        idempotency_key=clean_idem,
        method=clean_method,
        amount=req_amt,
        currency=link.currency,
        status="processing",
        outcome=clean_outcome,
        metadata_json={"simulated_via": "public_checkout"},
    )
    db.add(attempt)
    db.flush()

    if clean_outcome == "success":
        _settle_verified_attempt_atomic(db, link=link, invoice=invoice, attempt=attempt)
    elif clean_outcome == "failed":
        attempt.status = "failed"
        attempt.failure_reason = "Simulated payment failure selected in demo checkout."
        link.last_outcome = "failed"
        record_audit_log(
            db,
            organization_id=link.organization_id,
            actor_id=None,
            action="simulator.payment_failed",
            entity_type="payment_link",
            entity_id=link.id,
            after_summary={
                "is_simulated": True,
                "attempt_ref": attempt.attempt_ref,
                "amount": f"{req_amt:.2f}",
                "method": clean_method,
            },
        )
    elif clean_outcome == "pending":
        attempt.status = "pending"
        link.last_outcome = "pending"
        record_audit_log(
            db,
            organization_id=link.organization_id,
            actor_id=None,
            action="simulator.payment_pending",
            entity_type="payment_link",
            entity_id=link.id,
            after_summary={
                "is_simulated": True,
                "attempt_ref": attempt.attempt_ref,
                "amount": f"{req_amt:.2f}",
                "method": clean_method,
            },
        )
    else:  # cancelled
        attempt.status = "cancelled"
        attempt.failure_reason = "Simulated payment cancelled by payer."
        link.last_outcome = "cancelled"
        record_audit_log(
            db,
            organization_id=link.organization_id,
            actor_id=None,
            action="simulator.payment_cancelled",
            entity_type="payment_link",
            entity_id=link.id,
            after_summary={
                "is_simulated": True,
                "attempt_ref": attempt.attempt_ref,
                "amount": f"{req_amt:.2f}",
            },
        )

    db.commit()
    db.refresh(attempt)
    db.refresh(link)
    return {**_serialize_attempt_response(attempt, link), "idempotent_replay": False}


def resolve_pending_attempt(
    db: Session,
    *,
    attempt_id: UUID,
    outcome: str,
    organization_id: UUID | None = None,
    raw_token: str | None = None,
    actor_id: UUID | None = None,
) -> dict[str, Any]:
    """Resolve an existing `pending` simulated attempt to `success`, `failed`, or `cancelled`."""
    clean_outcome = outcome.strip().lower()
    if clean_outcome not in {"success", "failed", "cancelled"}:
        raise CollectIQError(
            "Outcome must be 'success', 'failed', or 'cancelled'.",
            status_code=422,
        )

    if raw_token is not None:
        link = _lookup_public_link_by_token(db, raw_token, for_update=True)
        org_id = link.organization_id
        attempt = db.execute(
            select(SimulatedPaymentAttempt)
            .where(
                SimulatedPaymentAttempt.id == attempt_id,
                SimulatedPaymentAttempt.payment_link_id == link.id,
                SimulatedPaymentAttempt.organization_id == org_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
    else:
        if organization_id is None:
            raise CollectIQError("Organization scope is required.", status_code=403)
        assert_demo_for_simulator_payment(db, organization_id)
        attempt = db.execute(
            select(SimulatedPaymentAttempt)
            .where(
                SimulatedPaymentAttempt.id == attempt_id,
                SimulatedPaymentAttempt.organization_id == organization_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if attempt is None:
            raise NotFoundError("Simulated payment attempt not found.")
        link = db.execute(
            select(PaymentLink)
            .where(
                PaymentLink.id == attempt.payment_link_id,
                PaymentLink.organization_id == organization_id,
            )
            .with_for_update()
        ).scalar_one()

    if attempt is None:
        raise NotFoundError("Simulated payment attempt not found.")
    if attempt.status != "pending":
        return {**_serialize_attempt_response(attempt, link), "already_resolved": True}

    if clean_outcome == "success":
        invoice = db.execute(
            select(Invoice)
            .where(Invoice.id == link.invoice_id, Invoice.organization_id == link.organization_id)
            .with_for_update()
        ).scalar_one()
        breakdown = get_invoice_collectible_breakdown(
            db, organization_id=link.organization_id, invoice=invoice
        )
        if to_money(attempt.amount) > breakdown["eligible_amount"]:
            raise ConflictError(
                "Invoice eligible balance changed while pending; cannot settle this amount."
            )
        _settle_verified_attempt_atomic(
            db, link=link, invoice=invoice, attempt=attempt, actor_id=actor_id
        )
    elif clean_outcome == "failed":
        attempt.status = "failed"
        attempt.outcome = "failed"
        attempt.failure_reason = "Pending simulated payment marked failed."
        link.last_outcome = "failed"
    else:
        attempt.status = "cancelled"
        attempt.outcome = "cancelled"
        attempt.failure_reason = "Pending simulated payment cancelled."
        link.last_outcome = "cancelled"

    db.commit()
    db.refresh(attempt)
    db.refresh(link)
    return {**_serialize_attempt_response(attempt, link), "already_resolved": False}


def render_receipt_for_attempt(
    db: Session,
    *,
    attempt: SimulatedPaymentAttempt,
) -> tuple[bytes, str]:
    """Generate PDF receipt bytes & filename from an immutable settled simulated attempt."""
    if attempt.status != "succeeded" or not attempt.receipt_number:
        raise ConflictError("Receipt is only available for succeeded simulated payments.")
    org = db.execute(
        select(Organization).where(Organization.id == attempt.organization_id)
    ).scalar_one()
    cust = db.execute(
        select(Customer).where(Customer.id == attempt.customer_id)
    ).scalar_one()
    inv = db.execute(select(Invoice).where(Invoice.id == attempt.invoice_id)).scalar_one()

    pdf_bytes = render_simulated_receipt_pdf(
        merchant_name=org.name,
        customer_name=cust.display_name,
        invoice_number=inv.invoice_number,
        receipt_number=attempt.receipt_number,
        simulation_reference=attempt.attempt_ref,
        reconciliation_ref=attempt.reconciliation_ref or attempt.event_id,
        payment_method=attempt.method,
        amount_paid=to_money(attempt.amount),
        remaining_after_payment=to_money(
            attempt.remaining_after_payment if attempt.remaining_after_payment is not None else ZERO
        ),
        paid_at=attempt.reconciled_at or attempt.created_at,
    )
    filename = f"{attempt.receipt_number}.pdf"
    return pdf_bytes, filename


def get_receipt_pdf_for_public_checkout(
    db: Session, *, raw_token: str, attempt_id: UUID
) -> tuple[bytes, str]:
    link = _lookup_public_link_by_token(db, raw_token, for_update=False)
    attempt = db.execute(
        select(SimulatedPaymentAttempt).where(
            SimulatedPaymentAttempt.id == attempt_id,
            SimulatedPaymentAttempt.payment_link_id == link.id,
            SimulatedPaymentAttempt.organization_id == link.organization_id,
        )
    ).scalar_one_or_none()
    if attempt is None:
        raise NotFoundError("Simulated payment attempt not found.")
    return render_receipt_for_attempt(db, attempt=attempt)


def get_receipt_pdf_for_merchant_payment(
    db: Session, *, organization_id: UUID, payment_id: UUID
) -> tuple[bytes, str]:
    attempt = db.execute(
        select(SimulatedPaymentAttempt).where(
            SimulatedPaymentAttempt.organization_id == organization_id,
            SimulatedPaymentAttempt.payment_id == payment_id,
        )
    ).scalar_one_or_none()
    if attempt is None:
        raise NotFoundError("Simulated payment receipt not found for this payment.")
    return render_receipt_for_attempt(db, attempt=attempt)


def build_payment_reminder_draft(
    db: Session,
    *,
    organization_id: UUID,
    link_id: UUID,
    language: str = "english",
) -> dict[str, Any]:
    """Generate dynamic, copyable multilingual reminder text with demo disclaimer (never sends)."""
    row = db.execute(
        select(PaymentLink, Customer, Invoice, Organization)
        .join(Customer, Customer.id == PaymentLink.customer_id)
        .join(Invoice, Invoice.id == PaymentLink.invoice_id)
        .join(Organization, Organization.id == PaymentLink.organization_id)
        .where(PaymentLink.id == link_id, PaymentLink.organization_id == organization_id)
    ).first()
    if row is None:
        raise NotFoundError("Payment link not found.")
    link, cust, inv, org = row
    bd = get_invoice_collectible_breakdown(db, organization_id=organization_id, invoice=inv)
    rem = (
        _link_remaining_amount(link, bd["eligible_amount"])
        if bd["eligible_amount"] > ZERO
        else to_money(link.amount)
    )
    amt_str = _fmt_indian_inr(rem)
    due_str = inv.due_date.strftime("%d %B %Y")
    url = link.short_url or ""
    lang = language.strip().lower()

    if lang == "hindi":
        message = (
            f"नमस्ते {cust.display_name},\n\n"
            f"यह चालान {inv.invoice_number} के भुगतान हेतु अनुस्मारक है।\n\n"
            f"बकाया राशि: {amt_str}\n"
            f"नियत तिथि: {due_str}\n\n"
            f"डेमो भुगतान लिंक:\n{url}\n\n"
            f"यह केवल डेमो भुगतान लिंक है। कोई वास्तविक राशि ट्रांसफर नहीं होगी।\n\n"
            f"धन्यवाद,\n{org.name}"
        )
    elif lang == "hinglish":
        message = (
            f"Namaste {cust.display_name},\n\n"
            f"Invoice {inv.invoice_number} ke payment ke liye polite reminder hai.\n\n"
            f"Outstanding amount: {amt_str}\n"
            f"Due date: {due_str}\n\n"
            f"Demo payment link yahan dekh sakte hain:\n{url}\n\n"
            f"Note: Yeh demo payment link hai. Isse koi real paisa transfer nahi hoga.\n\n"
            f"Thank you,\n{org.name}"
        )
    elif lang == "marathi":
        message = (
            f"नमस्कार {cust.display_name},\n\n"
            f"हे चलन {inv.invoice_number} च्या पेमेंटसाठी स्मरणपत्र आहे.\n\n"
            f"बाकी रक्कम: {amt_str}\n"
            f"अंतिम तारीख: {due_str}\n\n"
            f"डेमो पेमेंट लिंक येथे पहा:\n{url}\n\n"
            f"टीप: ही डेमो पेमेंट लिंक आहे. कोणतीही प्रत्यक्ष रक्कम ट्रान्सफर होणार नाही.\n\n"
            f"धन्यवाद,\n{org.name}"
        )
    else:
        lang = "english"
        message = (
            f"Hello {cust.display_name},\n\n"
            f"This is a reminder regarding invoice {inv.invoice_number}.\n\n"
            f"Outstanding amount: {amt_str}\n"
            f"Due date: {due_str}\n\n"
            f"You can view the demonstration payment link here:\n{url}\n\n"
            f"This is a demonstration payment link. No real money will be transferred.\n\n"
            f"Thank you,\n{org.name}"
        )

    return {
        "language": lang,
        "payment_link": url,
        "customer_name": cust.display_name,
        "invoice_number": inv.invoice_number,
        "amount": f"{rem:.2f}",
        "message": message,
        "external_send_disabled": True,
    }


def seed_demo_payment_links(
    db: Session,
    *,
    org: Organization,
    owner_id: UUID,
) -> int:
    """Idempotently seed realistic sample demo payment links (zero balance drift!)."""
    if not org.is_demo:
        return 0
    existing_cnt = int(
        db.execute(
            select(func.count(PaymentLink.id)).where(
                PaymentLink.organization_id == org.id,
                PaymentLink.is_simulated.is_(True),
            )
        ).scalar_one()
    )
    if existing_cnt > 0:
        return 0

    now = _now_utc()
    invoices = (
        db.execute(
            select(Invoice)
            .where(
                Invoice.organization_id == org.id,
                Invoice.outstanding_amount > ZERO,
                Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES),
            )
            .order_by(Invoice.due_date.asc())
        )
        .scalars()
        .all()
    )
    by_suffix: dict[str, Invoice] = {}
    for inv in invoices:
        parts = inv.invoice_number.split("-")
        if parts:
            raw_s = parts[-1]
            by_suffix[raw_s] = inv
            by_suffix[raw_s.lstrip("0") or raw_s] = inv

    provider = SimulatorPaymentProvider()
    created_count = 0

    specs = [
        (
            "461",
            True,
            168,
            "Flagship overdue invoice — supports full or partial demo payment.",
            None,
        ),
        ("462", True, 168, "Overdue steel components invoice — demo checkout ready.", None),
        ("467", True, 120, "Partial balance follow-up link (prior failed demo attempt).", "failed"),
        ("469", False, -24, "Expired demonstration link for status tracking.", "expired"),
    ]
    for suffix, allow_partial, exp_hours, desc, scenario in specs:
        target_inv = by_suffix.get(suffix)
        if target_inv is None:
            continue
        bd = get_invoice_collectible_breakdown(db, organization_id=org.id, invoice=target_inv)
        if bd["eligible_amount"] <= ZERO:
            continue
        amt = bd["eligible_amount"]
        exp = now + timedelta(hours=exp_hours)
        meta = provider.create_payment_link(
            amount=amt,
            currency=target_inv.currency,
            description=desc,
            reference_id=f"DEMO-{suffix}",
            customer_name="Demo Buyer",
            customer_email=None,
            customer_phone=None,
            expire_by_epoch=int(exp.timestamp()),
        )
        link = PaymentLink(
            organization_id=org.id,
            customer_id=target_inv.customer_id,
            invoice_id=target_inv.id,
            provider="simulator",
            mode="test",
            is_simulated=True,
            provider_link_id=str(meta["id"]),
            short_url=build_checkout_url(str(meta["raw_token"])),
            checkout_token_hash=str(meta["token_hash"]),
            amount=amt,
            paid_amount=ZERO,
            currency=target_inv.currency,
            status="expired" if scenario == "expired" else "created",
            allow_partial_payments=allow_partial,
            description=desc,
            expires_at=exp,
            last_outcome="failed" if scenario == "failed" else None,
            provider_payload_summary={"is_simulated": True, "seeded_demo": True},
        )
        db.add(link)
        db.flush()

        if scenario == "failed":
            db.add(
                SimulatedPaymentAttempt(
                    organization_id=org.id,
                    payment_link_id=link.id,
                    invoice_id=target_inv.id,
                    customer_id=target_inv.customer_id,
                    provider="simulator",
                    is_simulated=True,
                    attempt_ref=build_simulation_reference("SIM-PAY"),
                    event_id=f"sim_evt_{secrets.token_hex(10)}",
                    idempotency_key=f"demo_seed_failed_{target_inv.invoice_number}",
                    method="upi",
                    amount=amt,
                    currency=target_inv.currency,
                    status="failed",
                    outcome="failed",
                    failure_reason="Simulated UPI timeout (sample failed attempt).",
                    metadata_json={"seeded_demo": True},
                )
            )
        created_count += 1

    if created_count > 0:
        record_audit_log(
            db,
            organization_id=org.id,
            actor_id=owner_id,
            action="simulator.demo_links_seeded",
            entity_type="organization",
            entity_id=org.id,
            after_summary={"seeded_links": created_count, "is_simulated": True},
        )
        db.commit()
    return created_count


# Keep unused `or_` import satisfied if SQLAlchemy query helpers evolve
_ = or_
