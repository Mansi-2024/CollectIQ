"""Promise Reliability Intelligence service (shared by CustomerIQ, AgentIQ & CashIQ).

Explicit lifecycle rules:
- Never marks a commitment broken BEFORE its expected payment date has passed.
- Uses ONLY verified/recorded `fulfilled_amount` backed by payment allocations (never chat claims).
- Uses Empirical Bayes Beta smoothing (`alpha=2.0, beta=1.0` around a cautious prior of ~0.67)
  so a single kept promise never falsely reports 100% reliability.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent_recovery import PaymentCommitment
from app.modules.receivables.money import ZERO, business_today, to_money

PRIOR_ALPHA = 2.0
PRIOR_BETA = 1.0


def _confidence_label(resolved_count: int) -> str:
    if resolved_count < 2:
        return "insufficient"
    if resolved_count < 5:
        return "low"
    if resolved_count < 10:
        return "moderate"
    return "high"


def compute_promise_reliability(
    db: Session,
    *,
    organization_id: UUID,
    customer_id: UUID | None = None,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Compute transparent commitment counts, lifecycle classification, and smoothed score."""
    today = business_today(timezone_name)
    stmt = select(PaymentCommitment).where(PaymentCommitment.organization_id == organization_id)
    if customer_id is not None:
        stmt = stmt.where(PaymentCommitment.customer_id == customer_id)
    rows = db.execute(stmt.order_by(PaymentCommitment.created_at.asc())).scalars().all()

    total = len(rows)
    fulfilled_on_time = 0
    fulfilled_late = 0
    partially_fulfilled = 0
    broken = 0
    pending = 0
    committed_amount = ZERO
    received_amount = ZERO

    for c in rows:
        p_amt = to_money(c.promised_amount) if c.promised_amount is not None else ZERO
        f_amt = to_money(c.fulfilled_amount)
        committed_amount += p_amt
        received_amount += f_amt

        if c.status == "cancelled":
            continue
        if c.status == "fulfilled":
            # Compare latest update date against expected date when available
            updated_d = c.updated_at.date() if c.updated_at else today
            if c.expected_payment_date is not None and updated_d > c.expected_payment_date:
                fulfilled_late += 1
            else:
                fulfilled_on_time += 1
        elif c.status == "partially_fulfilled" or (p_amt > ZERO and ZERO < f_amt < p_amt):
            partially_fulfilled += 1
        elif c.status == "broken":
            broken += 1
        elif (
            c.status in {"confirmed", "pending"}
            and c.expected_payment_date is not None
            and c.expected_payment_date < today
        ):
            # Strictly past due date without fulfilment -> counted as broken
            broken += 1
        else:
            # Future or awaiting_review/ambiguous -> NEVER counted as broken early!
            pending += 1

    resolved = fulfilled_on_time + fulfilled_late + partially_fulfilled + broken
    raw_rate = (
        round((fulfilled_on_time + fulfilled_late) / resolved, 4) if resolved > 0 else None
    )
    # Weighted credit: on-time=1.0, late=0.5, partial=0.25, broken=0.0
    weighted_hits = fulfilled_on_time * 1.0 + fulfilled_late * 0.5 + partially_fulfilled * 0.25
    smoothed_score = round((weighted_hits + PRIOR_ALPHA) / (resolved + PRIOR_ALPHA + PRIOR_BETA), 4)

    return {
        "total_commitments": total,
        "resolved_commitments": resolved,
        "fulfilled_on_time": fulfilled_on_time,
        "fulfilled_late": fulfilled_late,
        "partially_fulfilled": partially_fulfilled,
        "broken_commitments": broken,
        "pending_commitments": pending,
        "committed_amount": f"{committed_amount:.2f}",
        "received_amount": f"{received_amount:.2f}",
        "raw_fulfilment_rate": raw_rate,
        "reliability_score": smoothed_score,
        "prior_smoothing": f"Beta(alpha={PRIOR_ALPHA}, beta={PRIOR_BETA})",
        "sample_size": resolved,
        "confidence": _confidence_label(resolved),
        "note": (
            "Reliability uses Beta-smoothed weighted outcomes strictly from verified receipts. "
            "Future commitments are never marked broken before their due date."
        ),
    }


def get_active_commitments_by_invoice(
    db: Session,
    *,
    organization_id: UUID,
    timezone_name: str = "Asia/Kolkata",
) -> dict[UUID, list[PaymentCommitment]]:
    """Return active non-cancelled, non-broken future/due commitments keyed by invoice_id."""
    today = business_today(timezone_name)
    rows = (
        db.execute(
            select(PaymentCommitment).where(
                PaymentCommitment.organization_id == organization_id,
                PaymentCommitment.invoice_id.is_not(None),
                PaymentCommitment.status.in_(["confirmed", "pending", "partially_fulfilled"]),
            )
        )
        .scalars()
        .all()
    )
    out: dict[UUID, list[PaymentCommitment]] = {}
    for c in rows:
        if c.invoice_id is None or c.expected_payment_date is None:
            continue
        if c.expected_payment_date < today:
            continue
        p_amt = to_money(c.promised_amount) if c.promised_amount is not None else ZERO
        f_amt = to_money(c.fulfilled_amount)
        if p_amt <= f_amt:
            continue
        out.setdefault(c.invoice_id, []).append(c)
    return out
