from datetime import UTC, date, datetime
from decimal import Decimal
from statistics import mean, median, pstdev
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.agent_recovery import Dispute
from app.models.enums import AllocationStatus, InvoiceStatus
from app.models.intelligence import CustomerPaymentProfile
from app.models.receivables import Customer, Invoice, Payment, PaymentAllocation
from app.modules.promises.service import compute_promise_reliability
from app.modules.receivables.money import ZERO, to_money

COLD_START_MIN = 3
DRIFT_MIN_SETTLED = 6
DRIFT_RECENT_WINDOW = 3
DRIFT_THRESHOLD_DAYS = 7.0


def _compute_customer_settled_events(
    db: Session,
    *,
    organization_id: UUID,
    customer_id: UUID,
) -> tuple[list[dict[str, Any]], int, Decimal, date | None]:
    invoices = (
        db.execute(
            select(Invoice)
            .where(
                Invoice.organization_id == organization_id,
                Invoice.customer_id == customer_id,
            )
            .order_by(Invoice.invoice_date.asc())
        )
        .scalars()
        .all()
    )
    total_invoices = len(invoices)
    outstanding = sum(
        (
            to_money(inv.outstanding_amount)
            for inv in invoices
            if inv.status not in {InvoiceStatus.CANCELLED.value, InvoiceStatus.DRAFT.value}
        ),
        ZERO,
    )

    last_pay_date = db.execute(
        select(func.max(Payment.payment_date)).where(
            Payment.organization_id == organization_id,
            Payment.customer_id == customer_id,
        )
    ).scalar_one_or_none()

    # Fetch active allocation payment dates per invoice
    alloc_rows = db.execute(
        select(PaymentAllocation.invoice_id, Payment.payment_date)
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .where(
            PaymentAllocation.organization_id == organization_id,
            PaymentAllocation.status == AllocationStatus.ACTIVE.value,
            Payment.customer_id == customer_id,
        )
    ).all()
    dates_by_inv: dict[UUID, list[date]] = {}
    for inv_id, p_date in alloc_rows:
        dates_by_inv.setdefault(inv_id, []).append(p_date)

    settled_events: list[dict[str, Any]] = []
    for inv in invoices:
        if inv.status != InvoiceStatus.PAID.value:
            continue
        p_dates = sorted(dates_by_inv.get(inv.id, []))
        if not p_dates:
            continue
        settle_date = p_dates[-1]
        days_to_pay = (settle_date - inv.invoice_date).days
        delay_days = (settle_date - inv.due_date).days
        settled_events.append(
            {
                "invoice_id": str(inv.id),
                "invoice_number": inv.invoice_number,
                "invoice_date": inv.invoice_date.isoformat(),
                "due_date": inv.due_date.isoformat(),
                "settlement_date": settle_date.isoformat(),
                "days_to_pay": days_to_pay,
                "delay_days": delay_days,
                "is_late": delay_days > 0,
                "payment_tranches": len(p_dates),
                "is_partial_settled": len(p_dates) > 1,
                "total_amount": f"{to_money(inv.total_amount):.2f}",
            }
        )

    settled_events.sort(key=lambda e: str(e["settlement_date"]))
    return settled_events, total_invoices, outstanding, last_pay_date


def compute_and_upsert_profile(
    db: Session,
    *,
    organization_id: UUID,
    customer_id: UUID,
) -> dict[str, Any]:
    customer = db.execute(
        select(Customer).where(
            Customer.id == customer_id,
            Customer.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if customer is None:
        raise NotFoundError("Customer not found.")

    events, total_invoices, outstanding, last_pay_date = _compute_customer_settled_events(
        db, organization_id=organization_id, customer_id=customer_id
    )
    n_settled = len(events)

    avg_dtp: float | None = None
    med_dtp: float | None = None
    avg_delay: float | None = None
    on_time_rate: float | None = None
    late_rate: float | None = None
    partial_rate: float | None = None
    trend_status = "insufficient_history"
    drift_delta: float | None = None
    drift_explanation: str | None = (
        f"Only {n_settled} settled invoice(s) recorded; minimum {COLD_START_MIN} needed for "
        "baseline profiling and 6 needed for drift comparison."
    )
    baseline_avg_delay: float | None = None
    recent_avg_delay: float | None = None

    if n_settled > 0:
        dtps = [float(e["days_to_pay"]) for e in events]
        delays = [float(e["delay_days"]) for e in events]
        lates = [1.0 if e["is_late"] else 0.0 for e in events]
        partials = [1.0 if e["is_partial_settled"] else 0.0 for e in events]

        avg_dtp = round(mean(dtps), 2)
        med_dtp = round(median(dtps), 2)
        avg_delay = round(mean(delays), 2)
        late_rate = round(mean(lates), 4)
        on_time_rate = round(1.0 - late_rate, 4)
        partial_rate = round(mean(partials), 4)

    if n_settled >= DRIFT_MIN_SETTLED:
        recent = [float(e["delay_days"]) for e in events[-DRIFT_RECENT_WINDOW:]]
        baseline = [float(e["delay_days"]) for e in events[:-DRIFT_RECENT_WINDOW]]
        baseline_avg_delay = round(mean(baseline), 2)
        recent_avg_delay = round(mean(recent), 2)
        drift_delta = round(recent_avg_delay - baseline_avg_delay, 2)
        spread = pstdev(baseline) if len(baseline) > 1 else 0.0
        # Guard against single noisy invoice: require both delta threshold and consistency vs spread
        eff_threshold = max(DRIFT_THRESHOLD_DAYS, spread * 0.75)

        if drift_delta >= eff_threshold:
            trend_status = "deteriorating"
            drift_explanation = (
                f"Recent {DRIFT_RECENT_WINDOW} settled invoices averaged {recent_avg_delay:.1f}d "
                f"vs due date, compared to {baseline_avg_delay:.1f}d across {len(baseline)} "
                f"earlier invoices (+{drift_delta:.1f}d slower)."
            )
        elif drift_delta <= -eff_threshold:
            trend_status = "improving"
            drift_explanation = (
                f"Recent {DRIFT_RECENT_WINDOW} settled invoices improved to "
                f"{recent_avg_delay:.1f}d vs {baseline_avg_delay:.1f}d earlier "
                f"({drift_delta:.1f}d faster)."
            )
        else:
            trend_status = "stable"
            drift_explanation = (
                f"Payment timing remains stable (recent {recent_avg_delay:.1f}d vs "
                f"baseline {baseline_avg_delay:.1f}d)."
            )
    elif n_settled >= COLD_START_MIN:
        trend_status = "stable"
        drift_explanation = (
            f"Baseline established from {n_settled} settled invoices; "
            f"need {DRIFT_MIN_SETTLED} for rolling drift alerts."
        )

    existing = db.execute(
        select(CustomerPaymentProfile).where(
            CustomerPaymentProfile.organization_id == organization_id,
            CustomerPaymentProfile.customer_id == customer_id,
        )
    ).scalar_one_or_none()
    if existing is None:
        existing = CustomerPaymentProfile(
            organization_id=organization_id,
            customer_id=customer_id,
        )
        db.add(existing)

    existing.total_invoices = total_invoices
    existing.settled_invoices = n_settled
    existing.avg_days_to_pay = avg_dtp
    existing.median_days_to_pay = med_dtp
    existing.avg_delay_days = avg_delay
    existing.on_time_rate = on_time_rate
    existing.late_rate = late_rate
    existing.partial_payment_rate = partial_rate
    existing.trend_status = trend_status
    existing.drift_delta_days = drift_delta
    existing.drift_explanation = drift_explanation
    existing.last_payment_date = last_pay_date
    existing.computed_at = datetime.now(UTC)
    db.commit()
    db.refresh(existing)

    # Dispute frequency, resolution speed & exposure (kept distinct from payment reliability)
    all_cust_disputes = (
        db.execute(
            select(Dispute).where(
                Dispute.organization_id == organization_id,
                Dispute.customer_id == customer_id,
            )
        )
        .scalars()
        .all()
    )
    active_status_set = {
        "open",
        "needs_review",
        "waiting_for_evidence",
        "under_investigation",
        "resolution_proposed",
        "waiting_for_customer",
        "partially_resolved",
        "reopened",
    }
    total_disputes = len(all_cust_disputes)
    active_disputes = sum(1 for d in all_cust_disputes if d.status in active_status_set)
    resolved_disputes = sum(1 for d in all_cust_disputes if d.status in {"resolved", "closed"})
    res_days: list[float] = [
        max(0.0, (d.resolved_at - d.created_at).total_seconds() / 86400.0)
        for d in all_cust_disputes
        if d.resolved_at is not None and d.status in {"resolved", "closed"}
    ]
    avg_resolution_days = round(mean(res_days), 1) if res_days else None
    cat_counts: dict[str, int] = {}
    outstanding_disputed_amt = ZERO
    for d in all_cust_disputes:
        cat_counts[d.category] = cat_counts.get(d.category, 0) + 1
        if d.status in active_status_set:
            dv = (
                d.confirmed_disputed_amount
                if d.confirmed_disputed_amount is not None
                else d.disputed_amount
            )
            if dv is not None:
                outstanding_disputed_amt += to_money(dv)
    frequent_categories = sorted(cat_counts.items(), key=lambda kv: -kv[1])[:3]
    dispute_insights = {
        "total_disputes": total_disputes,
        "open_disputes": active_disputes,
        "resolved_disputes": resolved_disputes,
        "avg_resolution_days": avg_resolution_days,
        "outstanding_disputed_amount": f"{outstanding_disputed_amt:.2f}",
        "frequent_categories": [c for c, _ in frequent_categories],
        "note": (
            "Fulfilment and billing disputes are tracked separately from customer payment "
            "reliability."
        ),
    }
    org_outstanding = to_money(
        db.execute(
            select(func.coalesce(func.sum(Invoice.outstanding_amount), 0)).where(
                Invoice.organization_id == organization_id,
                Invoice.status.notin_([InvoiceStatus.CANCELLED.value, InvoiceStatus.DRAFT.value]),
            )
        ).scalar_one()
    )
    exposure_share_pct = (
        round(float(outstanding / org_outstanding) * 100.0, 2) if org_outstanding > ZERO else 0.0
    )
    promise_rel = compute_promise_reliability(
        db, organization_id=organization_id, customer_id=customer_id
    )

    suggested_reviews: list[str] = []
    if trend_status == "deteriorating":
        suggested_reviews.append(
            "Payment timing slowed meaningfully vs. historical baseline; review open invoices."
        )
    if exposure_share_pct >= 20.0:
        suggested_reviews.append(
            f"Customer holds {exposure_share_pct:.1f}% of open receivables (concentration risk)."
        )
    if active_disputes > 0:
        suggested_reviews.append(
            f"{active_disputes} active dispute(s) open; pause routine reminders on affected bills."
        )
    if promise_rel["broken_commitments"] > 0:
        suggested_reviews.append(
            f"{promise_rel['broken_commitments']} broken commitment(s) recorded; confirm schedule."
        )
    if n_settled < COLD_START_MIN:
        suggested_reviews.append(
            f"Insufficient history ({n_settled} settled bills); monitor first 3 invoices closely."
        )

    return {
        "customer_id": str(customer.id),
        "customer_name": customer.display_name,
        "credit_terms_days": customer.credit_terms_days,
        "outstanding_balance": f"{outstanding:.2f}",
        "exposure_share_pct": exposure_share_pct,
        "dispute_count": total_disputes,
        "active_dispute_count": active_disputes,
        "dispute_insights": dispute_insights,
        "promise_reliability": promise_rel,
        "data_sufficiency": (
            "insufficient"
            if n_settled < COLD_START_MIN
            else ("moderate" if n_settled < DRIFT_MIN_SETTLED else "sufficient")
        ),
        "suggested_reviews": suggested_reviews,
        "total_invoices": total_invoices,
        "settled_invoices": n_settled,
        "avg_days_to_pay": avg_dtp,
        "median_days_to_pay": med_dtp,
        "avg_delay_days": avg_delay,
        "on_time_rate": on_time_rate,
        "late_rate": late_rate,
        "partial_payment_rate": partial_rate,
        "trend_status": trend_status,
        "baseline_avg_delay_days": baseline_avg_delay,
        "recent_avg_delay_days": recent_avg_delay,
        "drift_delta_days": drift_delta,
        "drift_explanation": drift_explanation,
        "last_payment_date": last_pay_date.isoformat() if last_pay_date else None,
        "computed_at": existing.computed_at.isoformat(),
        "settled_history": events[-25:],
    }


def list_drift_alerts(
    db: Session,
    *,
    organization_id: UUID,
) -> list[dict[str, Any]]:
    customers = (
        db.execute(
            select(Customer).where(
                Customer.organization_id == organization_id,
                Customer.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )
    alerts: list[dict[str, Any]] = []
    for cust in customers:
        profile = compute_and_upsert_profile(
            db, organization_id=organization_id, customer_id=cust.id
        )
        if profile["trend_status"] == "deteriorating":
            alerts.append(
                {
                    "customer_id": profile["customer_id"],
                    "customer_name": profile["customer_name"],
                    "outstanding_balance": profile["outstanding_balance"],
                    "baseline_avg_delay_days": profile["baseline_avg_delay_days"],
                    "recent_avg_delay_days": profile["recent_avg_delay_days"],
                    "observed_change_days": profile["drift_delta_days"],
                    "supporting_settled_invoices": profile["settled_invoices"],
                    "explanation": profile["drift_explanation"],
                    "recommended_action": (
                        "Review recent invoices and confirm payment schedule proactively. "
                        "A drift signal indicates slower timing, not confirmed default."
                    ),
                    "detected_at": profile["computed_at"],
                }
            )
    alerts.sort(key=lambda a: float(a["observed_change_days"] or 0.0), reverse=True)
    return alerts
