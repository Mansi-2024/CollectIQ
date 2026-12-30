from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import CollectIQError, NotFoundError
from app.models.agent_recovery import Dispute
from app.models.enums import InvoiceStatus
from app.models.intelligence import CashflowObligation, ForecastRun, RiskPrediction
from app.models.receivables import Customer, Invoice
from app.models.tenancy import Organization
from app.modules.customeriq.service import compute_and_upsert_profile
from app.modules.finance.cashflow_math import (
    WeeklyCashPeriodInput,
    compute_cashflow_projection,
)
from app.modules.promises.service import (
    compute_promise_reliability,
    get_active_commitments_by_invoice,
)
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES
from app.services.audit import record_audit_log

_USE_ORG_OPENING_CASH = object()

SCENARIO_DELAY_SHIFT = {
    "optimistic": -5,
    "expected": 0,
    "conservative": 10,
}

# Spread weight around expected arrival date (sums strictly to 1.00 — zero double-counting!)
ARRIVAL_KERNEL = [(-7, Decimal("0.20")), (0, Decimal("0.55")), (7, Decimal("0.25"))]


def list_obligations(db: Session, *, organization_id: UUID) -> list[CashflowObligation]:
    return list(
        db.execute(
            select(CashflowObligation)
            .where(CashflowObligation.organization_id == organization_id)
            .order_by(CashflowObligation.due_date.asc())
        )
        .scalars()
        .all()
    )


def create_obligation(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    name: str,
    category: str,
    amount: Decimal,
    due_date: date,
    recurrence: str = "one_time",
    status: str = "planned",
    notes: str | None = None,
    request_id: str | None = None,
) -> CashflowObligation:
    amt = to_money(amount)
    if amt <= ZERO:
        raise CollectIQError("Obligation amount must be greater than zero.", code="INVALID_AMOUNT")

    item = CashflowObligation(
        organization_id=organization_id,
        name=name.strip(),
        category=category.strip().lower(),
        amount=amt,
        currency="INR",
        due_date=due_date,
        recurrence=recurrence,
        status=status,
        notes=notes,
        created_by_user_id=actor_id,
    )
    db.add(item)
    db.flush()
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="cashflow_obligation.created",
        entity_type="cashflow_obligation",
        entity_id=item.id,
        request_id=request_id,
        after_summary={"name": item.name, "amount": f"{amt:.2f}", "due_date": due_date.isoformat()},
    )
    db.commit()
    db.refresh(item)
    return item


def update_obligation(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    obligation_id: UUID,
    updates: dict[str, Any],
    request_id: str | None = None,
) -> CashflowObligation:
    item = db.execute(
        select(CashflowObligation).where(
            CashflowObligation.id == obligation_id,
            CashflowObligation.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("Cashflow obligation not found.")

    if "amount" in updates and updates["amount"] is not None:
        amt = to_money(updates["amount"])
        if amt <= ZERO:
            raise CollectIQError("Obligation amount must be > 0.", code="INVALID_AMOUNT")
        updates["amount"] = amt

    for key, val in updates.items():
        if val is not None:
            setattr(item, key, val)

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="cashflow_obligation.updated",
        entity_type="cashflow_obligation",
        entity_id=item.id,
        request_id=request_id,
        after_summary={"name": item.name, "amount": f"{item.amount:.2f}", "status": item.status},
    )
    db.commit()
    db.refresh(item)
    return item


def delete_obligation(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    obligation_id: UUID,
    request_id: str | None = None,
) -> None:
    item = db.execute(
        select(CashflowObligation).where(
            CashflowObligation.id == obligation_id,
            CashflowObligation.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("Cashflow obligation not found.")
    summary = {"name": item.name, "amount": f"{item.amount:.2f}"}
    db.delete(item)
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="cashflow_obligation.deleted",
        entity_type="cashflow_obligation",
        entity_id=obligation_id,
        request_id=request_id,
        before_summary=summary,
    )
    db.commit()


def compute_cashflow_forecast(
    db: Session,
    *,
    organization_id: UUID,
    horizon_weeks: int = 12,
    scenario: str = "expected",
    opening_cash: Any = _USE_ORG_OPENING_CASH,
    minimum_cash_buffer: Decimal = ZERO,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Probability-weighted cash-flow forecast using Decimal arithmetic (zero double-counting)."""
    scenario_key = scenario if scenario in SCENARIO_DELAY_SHIFT else "expected"
    delay_shift = SCENARIO_DELAY_SHIFT[scenario_key]
    today = business_today(timezone_name)
    horizon_end = today + timedelta(days=horizon_weeks * 7)

    resolved_opening: Decimal | None
    if opening_cash is _USE_ORG_OPENING_CASH:
        org_cash = db.execute(
            select(Organization.available_cash).where(Organization.id == organization_id)
        ).scalar_one_or_none()
        resolved_opening = to_money(org_cash) if org_cash is not None else None
    elif opening_cash is None:
        resolved_opening = None
    else:
        resolved_opening = to_money(opening_cash)

    # Open collectible invoices only
    open_invoices = db.execute(
        select(Invoice, Customer.display_name)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(
            Invoice.organization_id == organization_id,
            Invoice.outstanding_amount > ZERO,
            Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
        )
    ).all()

    # Latest PredictIQ prediction per invoice if available
    latest_preds: dict[UUID, RiskPrediction] = {}
    pred_rows = (
        db.execute(
            select(RiskPrediction)
            .where(RiskPrediction.organization_id == organization_id)
            .order_by(RiskPrediction.predicted_at.asc())
        )
        .scalars()
        .all()
    )
    for pr in pred_rows:
        latest_preds[pr.invoice_id] = pr

    # Cache customer baseline avg delay & promise reliability for fallback/adjustments
    customer_avg_delay: dict[UUID, int] = {}
    customer_reliability: dict[UUID, float] = {}
    active_commitments = get_active_commitments_by_invoice(
        db, organization_id=organization_id, timezone_name=timezone_name
    )
    active_dispute_rows = (
        db.execute(
            select(Dispute).where(
                Dispute.organization_id == organization_id,
                Dispute.invoice_id.is_not(None),
                Dispute.status.in_(
                    [
                        "open",
                        "needs_review",
                        "waiting_for_evidence",
                        "under_investigation",
                        "resolution_proposed",
                        "waiting_for_customer",
                        "partially_resolved",
                        "reopened",
                    ]
                ),
            )
        )
        .scalars()
        .all()
    )
    disputed_invoice_ids = {d.invoice_id for d in active_dispute_rows if d.invoice_id is not None}
    disputed_by_inv: dict[UUID, Decimal] = {}
    for d_row in active_dispute_rows:
        if d_row.invoice_id is None:
            continue
        dv = (
            d_row.confirmed_disputed_amount
            if d_row.confirmed_disputed_amount is not None
            else d_row.disputed_amount
        )
        if dv is not None:
            disputed_by_inv[d_row.invoice_id] = disputed_by_inv.get(
                d_row.invoice_id, ZERO
            ) + to_money(dv)
    dispute_under_amt = ZERO
    dispute_eligible_undisp = ZERO
    dispute_pending_unknown = ZERO
    for inv_d, _cn in open_invoices:
        if inv_d.id in disputed_invoice_ids:
            bal_d = to_money(inv_d.outstanding_amount)
            claimed_d = disputed_by_inv.get(inv_d.id)
            if claimed_d is not None:
                clamped = min(bal_d, claimed_d)
                dispute_under_amt += clamped
                dispute_eligible_undisp += max(ZERO, bal_d - clamped)
            else:
                dispute_pending_unknown += bal_d
    used_model_count = 0
    promise_adjusted_count = 0
    disputed_flagged_count = 0

    weekly_inflows: list[Decimal] = [ZERO] * horizon_weeks
    weekly_outflows: list[Decimal] = [ZERO] * horizon_weeks
    daily_inflows: dict[date, Decimal] = {}
    daily_outflows: dict[date, Decimal] = {}
    beyond_horizon_inflow = ZERO
    total_outstanding = ZERO

    for inv, _cust_name in open_invoices:
        bal = to_money(inv.outstanding_amount)
        total_outstanding += bal
        is_disputed = inv.id in disputed_invoice_ids
        if is_disputed:
            disputed_flagged_count += 1

        pred = latest_preds.get(inv.id)
        if pred is not None:
            used_model_count += 1
            if scenario_key == "optimistic":
                est_delay = int(round(pred.p10_delay_days))
            elif scenario_key == "conservative":
                est_delay = int(round(pred.p90_delay_days))
            else:
                est_delay = int(round(pred.expected_delay_days))
        else:
            if inv.customer_id not in customer_avg_delay:
                prof = compute_and_upsert_profile(
                    db, organization_id=organization_id, customer_id=inv.customer_id
                )
                customer_avg_delay[inv.customer_id] = int(
                    round(prof["avg_delay_days"]) if prof["avg_delay_days"] is not None else 7
                )
                customer_reliability[inv.customer_id] = float(
                    prof["promise_reliability"]["reliability_score"]
                )
            est_delay = customer_avg_delay[inv.customer_id] + delay_shift

        # Active dispute adds explicit timing conservatism without inventing write-off probability
        if is_disputed:
            d_shift = (
                14 if scenario_key == "expected" else (21 if scenario_key == "conservative" else 7)
            )
            est_delay += d_shift

        base_arrival = max(today, inv.due_date + timedelta(days=est_delay))

        # Check active verified-future commitment for this invoice (ZERO double-counting!)
        committed_slice = ZERO
        commitment_arrival: date | None = None
        inv_commits = active_commitments.get(inv.id, [])
        if inv_commits and not is_disputed:
            c = inv_commits[0]
            if inv.customer_id not in customer_reliability:
                rel = compute_promise_reliability(
                    db,
                    organization_id=organization_id,
                    customer_id=inv.customer_id,
                    timezone_name=timezone_name,
                )
                customer_reliability[inv.customer_id] = float(rel["reliability_score"])
            rel_score = Decimal(str(customer_reliability[inv.customer_id]))
            raw_rem = to_money(c.promised_amount or ZERO) - to_money(c.fulfilled_amount)
            # Only reliability-weighted slice shifts to promised date; rest stays on base timing
            committed_slice = min(bal, (raw_rem * rel_score).quantize(Decimal("0.01")))
            if committed_slice > ZERO and c.expected_payment_date is not None:
                c_shift = (
                    0 if scenario_key == "expected" else (-2 if scenario_key == "optimistic" else 7)
                )
                commitment_arrival = max(today, c.expected_payment_date + timedelta(days=c_shift))
                promise_adjusted_count += 1

        remaining_bal = bal - committed_slice

        def _allocate_mass(amount: Decimal, anchor: date) -> None:
            nonlocal beyond_horizon_inflow
            if amount <= ZERO:
                return
            allocated = ZERO
            for idx, (offset_days, weight) in enumerate(ARRIVAL_KERNEL):
                part = (
                    (amount - allocated)
                    if idx == len(ARRIVAL_KERNEL) - 1
                    else (amount * weight).quantize(Decimal("0.01"))
                )
                allocated += part
                target_date = max(today, anchor + timedelta(days=offset_days))
                week_idx = (target_date - today).days // 7
                if 0 <= week_idx < horizon_weeks:
                    weekly_inflows[week_idx] += part
                    daily_inflows[target_date] = to_money(
                        daily_inflows.get(target_date, ZERO) + part
                    )
                else:
                    beyond_horizon_inflow += part

        if committed_slice > ZERO and commitment_arrival is not None:
            _allocate_mass(committed_slice, commitment_arrival)
        _allocate_mass(remaining_bal, base_arrival)

    # Obligations within horizon
    obligations = (
        db.execute(
            select(CashflowObligation).where(
                CashflowObligation.organization_id == organization_id,
                CashflowObligation.status != "paid",
                CashflowObligation.due_date <= horizon_end,
            )
        )
        .scalars()
        .all()
    )
    for obl in obligations:
        amt = to_money(obl.amount)
        effective_day = today if obl.due_date < today else obl.due_date
        week_idx = min(horizon_weeks - 1, (effective_day - today).days // 7)
        # Clamp day strictly inside the allocated week end so daily & weekly sums match
        max_day = today + timedelta(days=horizon_weeks * 7 - 1)
        clamped_day = min(max_day, effective_day)
        weekly_outflows[week_idx] += amt
        daily_outflows[clamped_day] = to_money(daily_outflows.get(clamped_day, ZERO) + amt)

    weekly_inputs = [
        WeeklyCashPeriodInput(
            week=w + 1,
            week_start=today + timedelta(days=w * 7),
            week_end=today + timedelta(days=w * 7 + 6),
            inflows=weekly_inflows[w],
            outflows=weekly_outflows[w],
        )
        for w in range(horizon_weeks)
    ]

    proj = compute_cashflow_projection(
        as_of_date=today,
        opening_cash=resolved_opening,
        weekly_periods=weekly_inputs,
        minimum_cash_buffer=minimum_cash_buffer,
        daily_inflows=daily_inflows,
        daily_outflows=daily_outflows,
    )

    total_expected_inflow = to_money(Decimal(proj["total_expected_inflow"]))
    conservation_check = (
        total_expected_inflow + to_money(beyond_horizon_inflow)
    ) == total_outstanding

    in_horizon_share = (
        round(float(total_expected_inflow / total_outstanding), 4)
        if total_outstanding > ZERO
        else 0.0
    )

    # Preserve backwards-compatible projected_net_position aligned to closing balance when known
    projected_net_position = (
        proj["projected_closing_balance"]
        if proj["projected_closing_balance"] is not None
        else proj["net_cash_movement"]
    )

    summary = {
        "forecast_version": "cashiq-v2",
        "math_engine_version": "cashflow-math-v1",
        "as_of_date": today.isoformat(),
        "timezone": timezone_name,
        "scenario": scenario_key,
        "horizon_weeks": horizon_weeks,
        "currency": "INR",
        "precision": proj["precision"],
        "same_day_ordering": proj["same_day_ordering"],
        "opening_cash": proj["opening_cash"],
        "opening_cash_status": proj["opening_cash_status"],
        "minimum_cash_buffer": proj["minimum_cash_buffer"],
        "disclaimer": (
            "Projected collections represent expected payment timing across scenarios "
            "(optimistic P10 / base expected / conservative P90). Eventual recovery probability "
            "is NOT inferred from the late-payment classifier."
        ),
        "assumptions": [
            (
                "Timing kernel spreads each invoice balance across "
                "-7d (20%), 0d (55%), +7d (25%) summing to 100%."
            ),
            (
                "Same-day ordering credits expected inflows before scheduled expenses "
                "(inflows_before_outflows)."
            ),
            (
                "Active confirmed promises shift only their Beta-reliability-weighted portion; "
                "remainder stays on base timing (zero double-counting)."
            ),
            (
                "Active disputed invoices add conservative delay "
                "(+7d optimistic / +14d base / +21d conservative)."
            ),
            "Scenario ordering enforces optimistic <= base <= conservative arrival delay.",
        ],
        "in_horizon_probability": in_horizon_share,
        "eventual_recovery_probability": None,
        "eventual_recovery_note": (
            "Not estimated. Requires historical default/write-off outcome labels "
            "distinct from late payment."
        ),
        "total_outstanding_receivables": f"{total_outstanding:.2f}",
        "total_expected_inflow": proj["total_expected_inflow"],
        "beyond_horizon_inflow": f"{to_money(beyond_horizon_inflow):.2f}",
        "total_upcoming_obligations": proj["total_upcoming_obligations"],
        "net_cash_movement": proj["net_cash_movement"],
        "projected_closing_balance": proj["projected_closing_balance"],
        "closing_shortfall_amount": proj["closing_shortfall_amount"],
        "minimum_projected_balance": proj["minimum_projected_balance"],
        "minimum_balance_date": proj["minimum_balance_date"],
        "peak_shortfall_date": proj["peak_shortfall_date"],
        "peak_shortfall_amount": proj["peak_shortfall_amount"],
        "first_shortfall_date": proj["first_shortfall_date"],
        "first_shortfall_amount": proj["first_shortfall_amount"],
        "recommended_collection_deadline": proj["recommended_collection_deadline"],
        "intraweek_shortfall_detected": proj["intraweek_shortfall_detected"],
        "projected_net_position": projected_net_position,
        "invoices_using_ml_model": used_model_count,
        "invoices_using_historical_baseline": len(open_invoices) - used_model_count,
        "prediction_init_needed": len(open_invoices) > 0 and used_model_count < len(open_invoices),
        "invoices_promise_adjusted": promise_adjusted_count,
        "invoices_disputed_delayed": disputed_flagged_count,
        "dispute_impact": {
            "affected_invoices_count": disputed_flagged_count,
            "under_dispute_amount": f"{dispute_under_amt:.2f}",
            "eligible_undisputed_amount": f"{dispute_eligible_undisp:.2f}",
            "pending_resolution_unknown_amount": f"{dispute_pending_unknown:.2f}",
            "note": (
                "Disputed invoices are delayed conservatively in timing forecasts. "
                "Undisputed amounts are not guaranteed incoming cash."
            ),
        },
        "no_double_counting_verified": conservation_check,
        "reconciliation_verified": proj["reconciliation_verified"],
        "weekly_forecast": proj["weekly_forecast"],
        "shortfalls": proj["shortfalls"],
        # Actual shortages ONLY (never negative weekly movement alone!)
        "liquidity_warnings": proj["shortfall_warnings"],
        "shortfall_warnings": proj["shortfall_warnings"],
        "movement_warnings": proj["movement_warnings"],
    }

    db.add(
        ForecastRun(
            organization_id=organization_id,
            as_of_date=today,
            horizon_weeks=horizon_weeks,
            scenario=scenario_key,
            used_model_version=f"{used_model_count}_ml_scored" if used_model_count else "baseline",
            summary_json={
                "opening_cash": summary["opening_cash"],
                "total_expected_inflow": summary["total_expected_inflow"],
                "total_upcoming_obligations": summary["total_upcoming_obligations"],
                "net_cash_movement": summary["net_cash_movement"],
                "projected_closing_balance": summary["projected_closing_balance"],
                "projected_net_position": summary["projected_net_position"],
                "peak_shortfall_amount": summary["peak_shortfall_amount"],
            },
        )
    )
    db.commit()
    return summary
