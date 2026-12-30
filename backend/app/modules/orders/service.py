"""Pre-Invoice Payment Risk Intelligence ('Check Before Selling').

Core safety & accuracy invariants:
- Pure `Decimal` arithmetic (`ROUND_HALF_UP` for money, `ROUND_CEILING` for minimum
  required advance so requested advance strictly satisfies the configured limit).
- Advisory ONLY: never auto-approves/rejects customers or creates invoices/payments.
- Reuses existing `Customer`, `Invoice`, `Dispute`, `PaymentCommitment`, `CustomerIQ`,
  and `CashIQ` services — zero duplicate ledgers or baseline mutations.
- Clearly flags insufficient payment history (`< 3` settled invoices) instead of
  fabricating a risk score or reliability percentage.
- Never penalizes customers solely for raising legitimate quality complaints.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.providers.base import LLMNotConfiguredError, LLMProvider, get_llm_provider
from app.core.exceptions import CollectIQError, NotFoundError
from app.models.agent_recovery import Dispute, PaymentCommitment
from app.models.enums import InvoiceStatus
from app.models.intelligence import CashflowObligation
from app.models.phase_e import OrderAssessment
from app.models.receivables import Customer, Invoice
from app.models.tenancy import Organization
from app.modules.cashiq.service import compute_cashflow_forecast
from app.modules.customeriq.service import compute_and_upsert_profile
from app.modules.disputes.calculator import ACTIVE_DISPUTE_STATUSES
from app.modules.finance.cashflow_math import (
    WeeklyCashPeriodInput,
    compute_cashflow_projection,
    format_inr,
)
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES
from app.services.audit import record_audit_log

MONEY_Q = Decimal("0.01")
PCT_Q = Decimal("0.01")

CATEGORY_LABELS: dict[str, str] = {
    "within_usual_terms": "Within usual terms",
    "review_payment_terms": "Review payment terms",
    "increased_exposure": "Increased exposure",
    "exceeds_exposure_limit": "Exceeds your exposure limit",
    "insufficient_history": "Insufficient payment history",
}


def q_money(val: Decimal) -> Decimal:
    return val.quantize(MONEY_Q, rounding=ROUND_HALF_UP)


def q_pct(val: Decimal) -> Decimal:
    return val.quantize(PCT_Q, rounding=ROUND_HALF_UP)


def calculate_required_advance(
    *,
    current_outstanding: Decimal,
    proposed_order_amount: Decimal,
    exposure_limit: Decimal,
) -> dict[str, Any]:
    """Deterministic minimum advance keeping combined exposure <= exposure_limit."""
    curr = to_money(current_outstanding)
    order = to_money(proposed_order_amount)
    limit = to_money(exposure_limit)
    if order <= ZERO:
        raise CollectIQError("Proposed order value must be greater than zero.", status_code=422)
    if limit < ZERO:
        raise CollectIQError("Exposure limit cannot be negative.", status_code=422)

    combined_no_adv = q_money(curr + order)
    if curr > limit:
        return {
            "exposure_limit": f"{limit:.2f}",
            "current_outstanding": f"{curr:.2f}",
            "proposed_order_amount": f"{order:.2f}",
            "combined_exposure_without_advance": f"{combined_no_adv:.2f}",
            "minimum_required_advance": f"{order:.2f}",
            "minimum_required_advance_pct": "100.00",
            "existing_exceeds_limit": True,
            "achievable_with_advance_alone": False,
            "message": (
                f"Existing outstanding ({format_inr(curr)}) already exceeds your limit of "
                f"{format_inr(limit)}. Even a 100% advance cannot bring the existing balance "
                f"below that limit; consider collecting overdue bills before dispatch."
            ),
        }

    raw_req = max(ZERO, combined_no_adv - limit)
    # Conservative ROUND_CEILING guarantees exposure <= limit
    req_adv = raw_req.quantize(MONEY_Q, rounding=ROUND_CEILING)
    req_adv = min(order, req_adv)
    req_pct = (
        ((req_adv / order) * Decimal("100")).quantize(PCT_Q, rounding=ROUND_CEILING)
        if order > ZERO
        else ZERO
    )
    req_pct = min(Decimal("100.00"), req_pct)

    if req_adv == ZERO:
        msg = (
            f"Combined exposure ({format_inr(combined_no_adv)}) is already within your "
            f"limit of {format_inr(limit)}. No extra advance is needed for this limit."
        )
    else:
        pct_disp = (
            f"{int(req_pct)}%" if req_pct == req_pct.to_integral_value() else f"{req_pct:.2f}%"
        )
        msg = (
            f"To keep your total outstanding exposure within {format_inr(limit)}, "
            f"request an advance of at least {format_inr(req_adv)} ({pct_disp})."
        )
    return {
        "exposure_limit": f"{limit:.2f}",
        "current_outstanding": f"{curr:.2f}",
        "proposed_order_amount": f"{order:.2f}",
        "combined_exposure_without_advance": f"{combined_no_adv:.2f}",
        "minimum_required_advance": f"{req_adv:.2f}",
        "minimum_required_advance_pct": f"{req_pct:.2f}",
        "existing_exceeds_limit": False,
        "achievable_with_advance_alone": True,
        "message": msg,
    }


def _resolve_advance(
    *,
    order_amount: Decimal,
    advance_amount: Decimal | None,
    advance_pct: Decimal | None,
) -> tuple[Decimal, Decimal]:
    if advance_amount is not None:
        adv = to_money(advance_amount)
        if adv < ZERO or adv > order_amount:
            raise CollectIQError(
                "Advance amount must be between ₹0 and the proposed order value.",
                code="INVALID_ADVANCE",
                status_code=422,
            )
        pct = q_pct((adv / order_amount) * Decimal("100")) if order_amount > ZERO else ZERO
        return adv, pct
    if advance_pct is not None:
        pct = q_pct(Decimal(str(advance_pct)))
        if pct < ZERO or pct > Decimal("100.00"):
            raise CollectIQError(
                "Advance percentage must be between 0% and 100%.",
                code="INVALID_ADVANCE_PCT",
                status_code=422,
            )
        adv = q_money(order_amount * (pct / Decimal("100")))
        return adv, pct
    return ZERO, ZERO


def compute_exposure_scenarios(
    *,
    current_outstanding: Decimal,
    order_amount: Decimal,
    original_advance_amount: Decimal,
    original_terms_days: int,
    exposure_limit: Decimal | None = None,
) -> list[dict[str, Any]]:
    curr = to_money(current_outstanding)
    order = to_money(order_amount)
    orig_adv = to_money(original_advance_amount)
    orig_pct = q_pct((orig_adv / order) * Decimal("100")) if order > ZERO else ZERO

    presets: list[tuple[str, Decimal, int]] = [
        ("Original proposed terms", orig_pct, original_terms_days),
        ("15% advance", Decimal("15.00"), original_terms_days),
        ("30% advance", Decimal("30.00"), original_terms_days),
        ("50% advance", Decimal("50.00"), original_terms_days),
        ("Full advance (100%)", Decimal("100.00"), 0),
    ]
    rows: list[dict[str, Any]] = []
    for label, pct, terms in presets:
        adv = (
            orig_adv
            if label == "Original proposed terms"
            else q_money(order * pct / Decimal("100"))
        )
        unpaid = q_money(order - adv)
        combined = q_money(curr + unpaid)
        reduction = q_money(adv)
        util_pct: str | None = None
        within_limit: bool | None = None
        if exposure_limit is not None and to_money(exposure_limit) > ZERO:
            lim = to_money(exposure_limit)
            util_pct = f"{q_pct((combined / lim) * Decimal('100')):.2f}"
            within_limit = combined <= lim
        rows.append(
            {
                "label": label,
                "advance_pct": f"{pct:.2f}",
                "advance_amount": f"{adv:.2f}",
                "unpaid_order_value": f"{unpaid:.2f}",
                "combined_exposure": f"{combined:.2f}",
                "exposure_reduction": f"{reduction:.2f}",
                "payment_terms_days": terms,
                "limit_utilization_pct": util_pct,
                "within_limit": within_limit,
            }
        )
    return rows


def get_customer_evidence_snapshot(
    db: Session,
    *,
    organization_id: UUID,
    customer_id: UUID | None,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    today = business_today(timezone_name)
    if customer_id is None:
        return {
            "is_new_customer": True,
            "customer_id": None,
            "customer_name": "New prospective customer",
            "credit_terms_days": None,
            "credit_limit": None,
            "current_outstanding": "0.00",
            "current_overdue": "0.00",
            "open_invoices_count": 0,
            "total_invoices": 0,
            "settled_invoices": 0,
            "avg_delay_days": None,
            "on_time_rate": None,
            "trend_status": "insufficient_history",
            "broken_commitments": 0,
            "open_disputes_count": 0,
            "concentration_pct": 0.0,
            "insufficient_history": True,
            "supporting_message": (
                "Not enough payment history to assess this customer's usual payment behaviour."
            ),
            "supporting_invoices": [],
        }

    cust = db.execute(
        select(Customer).where(
            Customer.id == customer_id,
            Customer.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if cust is None:
        raise NotFoundError("Customer not found in this organization.")

    prof = compute_and_upsert_profile(db, organization_id=organization_id, customer_id=customer_id)
    open_invs = (
        db.execute(
            select(Invoice)
            .where(
                Invoice.organization_id == organization_id,
                Invoice.customer_id == customer_id,
                Invoice.outstanding_amount > ZERO,
                Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
            )
            .order_by(Invoice.due_date.asc())
        )
        .scalars()
        .all()
    )
    curr_out = sum((to_money(i.outstanding_amount) for i in open_invs), ZERO)
    curr_od = sum((to_money(i.outstanding_amount) for i in open_invs if i.due_date < today), ZERO)
    broken_cnt = int(
        db.execute(
            select(func.count(PaymentCommitment.id)).where(
                PaymentCommitment.organization_id == organization_id,
                PaymentCommitment.customer_id == customer_id,
                PaymentCommitment.status == "broken",
            )
        ).scalar_one()
    )
    open_disp_cnt = int(
        db.execute(
            select(func.count(Dispute.id)).where(
                Dispute.organization_id == organization_id,
                Dispute.customer_id == customer_id,
                Dispute.status.in_(ACTIVE_DISPUTE_STATUSES),
            )
        ).scalar_one()
    )
    settled = int(prof["settled_invoices"])
    insuff = settled < 3
    return {
        "is_new_customer": False,
        "customer_id": str(cust.id),
        "customer_name": cust.display_name,
        "credit_terms_days": cust.credit_terms_days,
        "credit_limit": f"{to_money(cust.credit_limit):.2f}" if cust.credit_limit else None,
        "current_outstanding": f"{curr_out:.2f}",
        "current_overdue": f"{curr_od:.2f}",
        "open_invoices_count": len(open_invs),
        "total_invoices": int(prof["total_invoices"]),
        "settled_invoices": settled,
        "avg_delay_days": prof["avg_delay_days"],
        "on_time_rate": prof["on_time_rate"],
        "trend_status": "insufficient_history" if insuff else prof["trend_status"],
        "drift_explanation": prof.get("drift_explanation"),
        "broken_commitments": broken_cnt,
        "open_disputes_count": open_disp_cnt,
        "concentration_pct": float(prof.get("exposure_share_pct") or 0.0),
        "insufficient_history": insuff,
        "supporting_message": (
            "Not enough payment history to assess this customer's usual payment behaviour."
            if insuff
            else None
        ),
        "supporting_invoices": [
            {
                "id": str(i.id),
                "invoice_number": i.invoice_number,
                "due_date": i.due_date.isoformat(),
                "outstanding_amount": f"{to_money(i.outstanding_amount):.2f}",
                "days_overdue": max(0, (today - i.due_date).days),
            }
            for i in open_invs[:10]
        ],
    }


def evaluate_order_assessment(
    db: Session,
    *,
    organization_id: UUID,
    customer_id: UUID | None,
    proposed_order_amount: Decimal,
    proposed_payment_terms_days: int,
    expected_delivery_date: date,
    advance_amount: Decimal | None = None,
    advance_pct: Decimal | None = None,
    expected_invoice_date: date | None = None,
    order_reference: str | None = None,
    estimated_fulfilment_cost: Decimal | None = None,
    fulfilment_cost_date: date | None = None,
    transportation_cost: Decimal | None = None,
    exposure_limit_amount: Decimal | None = None,
    minimum_cash_buffer: Decimal | None = None,
    notes: str | None = None,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Deterministic, non-persistent pre-invoice order assessment."""
    order_amt = to_money(proposed_order_amount)
    if order_amt <= ZERO:
        raise CollectIQError("Proposed order value must be greater than zero.", status_code=422)
    if proposed_payment_terms_days < 0 or proposed_payment_terms_days > 365:
        raise CollectIQError("Payment terms must be between 0 and 365 days.", status_code=422)

    adv_amt, adv_pct = _resolve_advance(
        order_amount=order_amt,
        advance_amount=advance_amount,
        advance_pct=advance_pct,
    )
    evidence = get_customer_evidence_snapshot(
        db,
        organization_id=organization_id,
        customer_id=customer_id,
        timezone_name=timezone_name,
    )
    curr_out = to_money(Decimal(evidence["current_outstanding"]))
    curr_od = to_money(Decimal(evidence["current_overdue"]))
    unpaid = q_money(order_amt - adv_amt)
    combined = q_money(curr_out + unpaid)

    eff_limit: Decimal | None = (
        to_money(exposure_limit_amount)
        if exposure_limit_amount is not None
        else (
            to_money(Decimal(evidence["credit_limit"]))
            if evidence.get("credit_limit") is not None
            else None
        )
    )
    limit_util_pct: str | None = None
    req_adv_info: dict[str, Any] | None = None
    if eff_limit is not None and eff_limit > ZERO:
        limit_util_pct = f"{q_pct((combined / eff_limit) * Decimal('100')):.2f}"
        req_adv_info = calculate_required_advance(
            current_outstanding=curr_out,
            proposed_order_amount=order_amt,
            exposure_limit=eff_limit,
        )

    # Explainable deterministic category (advisory only — NEVER auto-rejects!)
    reasons: list[str] = []
    if evidence["insufficient_history"]:
        category = "insufficient_history"
        reasons.append(
            "Not enough payment history to assess this customer's usual payment behaviour."
        )
    elif eff_limit is not None and eff_limit > ZERO and combined > eff_limit:
        category = "exceeds_exposure_limit"
        reasons.append(
            f"Combined exposure ({format_inr(combined)}) exceeds your limit of "
            f"{format_inr(eff_limit)}."
        )
    elif (
        evidence["trend_status"] == "deteriorating"
        or evidence["broken_commitments"] >= 2
        or curr_od > ZERO
    ):
        category = "review_payment_terms"
    elif curr_out > ZERO and unpaid > curr_out:
        category = "increased_exposure"
    else:
        category = "within_usual_terms"

    if evidence["trend_status"] == "deteriorating":
        reasons.append(
            evidence.get("drift_explanation")
            or "Recent invoices are being paid slower than earlier bills."
        )
    if evidence["avg_delay_days"] is not None and float(evidence["avg_delay_days"]) > 0:
        reasons.append(
            f"Average historical payment delay is {float(evidence['avg_delay_days']):.1f} days."
        )
    if evidence["broken_commitments"] > 0:
        reasons.append(
            f"{evidence['broken_commitments']} previous payment commitment(s) were missed."
        )
    if curr_od > ZERO:
        reasons.append(f"Customer currently has {format_inr(curr_od)} overdue.")
    if evidence["open_disputes_count"] > 0:
        reasons.append(
            f"{evidence['open_disputes_count']} active payment issue(s) open — "
            "remember legitimate quality complaints are separate from payment reliability."
        )
    if not reasons:
        reasons.append(
            f"This order would bring total exposure to {format_inr(combined)} "
            "with no overdue history flags."
        )

    inv_date = expected_invoice_date or expected_delivery_date
    base_due = inv_date + timedelta(days=proposed_payment_terms_days)
    hist_delay = int(round(float(evidence["avg_delay_days"] or 0)))
    est_pay_date = base_due + timedelta(days=max(0, hist_delay))

    scenarios = compute_exposure_scenarios(
        current_outstanding=curr_out,
        order_amount=order_amt,
        original_advance_amount=adv_amt,
        original_terms_days=proposed_payment_terms_days,
        exposure_limit=eff_limit,
    )

    return {
        "advisory_only": True,
        "ledger_modified": False,
        "as_of_date": business_today(timezone_name).isoformat(),
        "customer_id": evidence["customer_id"],
        "customer_name": evidence["customer_name"],
        "order_reference": order_reference,
        "currency": "INR",
        "proposed_order_amount": f"{order_amt:.2f}",
        "advance_amount": f"{adv_amt:.2f}",
        "advance_pct": f"{adv_pct:.2f}",
        "unpaid_order_value": f"{unpaid:.2f}",
        "proposed_payment_terms_days": proposed_payment_terms_days,
        "expected_delivery_date": expected_delivery_date.isoformat(),
        "expected_invoice_date": inv_date.isoformat(),
        "estimated_payment_date": est_pay_date.isoformat(),
        "estimated_fulfilment_cost": (
            f"{to_money(estimated_fulfilment_cost):.2f}"
            if estimated_fulfilment_cost is not None
            else None
        ),
        "fulfilment_cost_date": (
            fulfilment_cost_date.isoformat() if fulfilment_cost_date else None
        ),
        "transportation_cost": (
            f"{to_money(transportation_cost):.2f}" if transportation_cost is not None else None
        ),
        "current_outstanding": f"{curr_out:.2f}",
        "current_overdue": f"{curr_od:.2f}",
        "combined_exposure": f"{combined:.2f}",
        "increase_in_exposure": f"{unpaid:.2f}",
        "exposure_reduction_from_advance": f"{adv_amt:.2f}",
        "exposure_limit_amount": f"{eff_limit:.2f}" if eff_limit is not None else None,
        "limit_utilization_pct": limit_util_pct,
        "minimum_cash_buffer": (
            f"{to_money(minimum_cash_buffer):.2f}" if minimum_cash_buffer is not None else None
        ),
        "required_advance": req_adv_info,
        "assessment_category": category,
        "assessment_label": CATEGORY_LABELS[category],
        "reasons": reasons,
        "scenarios": scenarios,
        "evidence": evidence,
        "notes": notes,
    }


def simulate_order_cashflow(
    db: Session,
    *,
    organization_id: UUID,
    proposed_order_amount: Decimal,
    proposed_payment_terms_days: int,
    expected_delivery_date: date,
    advance_amount: Decimal | None = None,
    advance_pct: Decimal | None = None,
    expected_invoice_date: date | None = None,
    estimated_fulfilment_cost: Decimal | None = None,
    fulfilment_cost_date: date | None = None,
    transportation_cost: Decimal | None = None,
    payment_delay_days: int = 0,
    horizon_weeks: int = 12,
    minimum_cash_buffer: Decimal = ZERO,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Compare baseline CashIQ forecast vs proposed order scenario (read-only simulation)."""
    today = business_today(timezone_name)
    order_amt = to_money(proposed_order_amount)
    adv_amt, adv_pct = _resolve_advance(
        order_amount=order_amt, advance_amount=advance_amount, advance_pct=advance_pct
    )
    unpaid = q_money(order_amt - adv_amt)
    inv_date = expected_invoice_date or expected_delivery_date
    expected_receipt_date = max(
        today, inv_date + timedelta(days=proposed_payment_terms_days + max(0, payment_delay_days))
    )
    horizon_end = today + timedelta(days=horizon_weeks * 7 - 1)

    base_fc = compute_cashflow_forecast(
        db,
        organization_id=organization_id,
        horizon_weeks=horizon_weeks,
        scenario="expected",
        minimum_cash_buffer=minimum_cash_buffer,
        timezone_name=timezone_name,
    )
    org_cash = db.execute(
        select(Organization.available_cash).where(Organization.id == organization_id)
    ).scalar_one_or_none()
    opening_known = org_cash is not None
    opening_val = to_money(org_cash) if org_cash is not None else None

    # Copy baseline weekly inflows/outflows cleanly
    sim_in = [to_money(Decimal(w["expected_inflow"])) for w in base_fc["weekly_forecast"]]
    sim_out = [to_money(Decimal(w["obligations"])) for w in base_fc["weekly_forecast"]]
    beyond_horizon_order_receipt = ZERO

    # Advance receipt on delivery/order confirmation date
    if adv_amt > ZERO:
        adv_day = max(today, expected_delivery_date)
        if adv_day <= horizon_end:
            w_idx = min(horizon_weeks - 1, (adv_day - today).days // 7)
            sim_in[w_idx] = q_money(sim_in[w_idx] + adv_amt)

    # Unpaid order balance on invoice + terms + delay
    if unpaid > ZERO:
        if expected_receipt_date <= horizon_end:
            w_idx = min(horizon_weeks - 1, (expected_receipt_date - today).days // 7)
            sim_in[w_idx] = q_money(sim_in[w_idx] + unpaid)
        else:
            beyond_horizon_order_receipt = unpaid

    # Fulfilment & transport outflows ONLY when explicitly provided by the user
    f_cost = to_money(estimated_fulfilment_cost) if estimated_fulfilment_cost else ZERO
    t_cost = to_money(transportation_cost) if transportation_cost else ZERO
    total_extra_cost = q_money(f_cost + t_cost)
    if total_extra_cost > ZERO:
        cost_day = max(today, fulfilment_cost_date or expected_delivery_date)
        if cost_day <= horizon_end:
            w_idx = min(horizon_weeks - 1, (cost_day - today).days // 7)
            sim_out[w_idx] = q_money(sim_out[w_idx] + total_extra_cost)

    weekly_inputs = [
        WeeklyCashPeriodInput(
            week=w + 1,
            week_start=today + timedelta(days=w * 7),
            week_end=today + timedelta(days=w * 7 + 6),
            inflows=sim_in[w],
            outflows=sim_out[w],
        )
        for w in range(horizon_weeks)
    ]
    sim_proj = compute_cashflow_projection(
        as_of_date=today,
        opening_cash=opening_val,
        weekly_periods=weekly_inputs,
        minimum_cash_buffer=minimum_cash_buffer,
    )

    series = []
    for w in range(horizon_weeks):
        bw = base_fc["weekly_forecast"][w]
        sw = sim_proj["weekly_forecast"][w]
        series.append(
            {
                "label": bw["label"],
                "week_end": bw["week_end"],
                "baseline_balance": bw["closing_balance"] or bw["cumulative_net_cash"],
                "simulated_balance": sw["closing_balance"] or sw["cumulative_net_cash"],
                "baseline_inflow": bw["expected_inflow"],
                "simulated_inflow": sw["expected_inflow"],
            }
        )

    # Check if any existing obligation falls before receipt date for context
    next_obl_amt = db.execute(
        select(func.coalesce(func.sum(CashflowObligation.amount), 0)).where(
            CashflowObligation.organization_id == organization_id,
            CashflowObligation.status != "paid",
            CashflowObligation.due_date <= horizon_end,
        )
    ).scalar_one()
    _ = next_obl_amt

    return {
        "scenario_only": True,
        "ledger_modified": False,
        "opening_cash_status": "provided" if opening_known else "unknown",
        "horizon_weeks": horizon_weeks,
        "advance_pct": f"{adv_pct:.2f}",
        "advance_amount": f"{adv_amt:.2f}",
        "unpaid_order_value": f"{unpaid:.2f}",
        "estimated_extra_cost": f"{total_extra_cost:.2f}",
        "payment_delay_days": max(0, payment_delay_days),
        "expected_receipt_date": expected_receipt_date.isoformat(),
        "beyond_horizon_order_receipt": f"{beyond_horizon_order_receipt:.2f}",
        "baseline_min_balance": base_fc["minimum_projected_balance"],
        "simulated_min_balance": sim_proj["minimum_projected_balance"],
        "baseline_peak_shortfall": base_fc["peak_shortfall_amount"],
        "simulated_peak_shortfall": sim_proj["peak_shortfall_amount"],
        "first_shortfall_date": sim_proj["first_shortfall_date"],
        "weekly_comparison": series,
    }


def save_order_assessment(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    payload: dict[str, Any],
    request_id: str | None = None,
) -> OrderAssessment:
    evaluated = evaluate_order_assessment(db, organization_id=organization_id, **payload)
    req_adv_val = (
        to_money(Decimal(evaluated["required_advance"]["minimum_required_advance"]))
        if evaluated.get("required_advance")
        else None
    )
    rec = OrderAssessment(
        organization_id=organization_id,
        customer_id=UUID(evaluated["customer_id"]) if evaluated.get("customer_id") else None,
        customer_name_snapshot=evaluated["customer_name"],
        order_reference=evaluated.get("order_reference"),
        currency="INR",
        proposed_order_amount=to_money(Decimal(evaluated["proposed_order_amount"])),
        advance_amount=to_money(Decimal(evaluated["advance_amount"])),
        advance_pct=Decimal(evaluated["advance_pct"]),
        proposed_payment_terms_days=int(evaluated["proposed_payment_terms_days"]),
        expected_delivery_date=date.fromisoformat(evaluated["expected_delivery_date"]),
        expected_invoice_date=date.fromisoformat(evaluated["expected_invoice_date"]),
        estimated_fulfilment_cost=(
            to_money(Decimal(evaluated["estimated_fulfilment_cost"]))
            if evaluated.get("estimated_fulfilment_cost")
            else None
        ),
        fulfilment_cost_date=(
            date.fromisoformat(evaluated["fulfilment_cost_date"])
            if evaluated.get("fulfilment_cost_date")
            else None
        ),
        transportation_cost=(
            to_money(Decimal(evaluated["transportation_cost"]))
            if evaluated.get("transportation_cost")
            else None
        ),
        exposure_limit_amount=(
            to_money(Decimal(evaluated["exposure_limit_amount"]))
            if evaluated.get("exposure_limit_amount")
            else None
        ),
        minimum_cash_buffer=(
            to_money(Decimal(evaluated["minimum_cash_buffer"]))
            if evaluated.get("minimum_cash_buffer")
            else None
        ),
        current_outstanding=to_money(Decimal(evaluated["current_outstanding"])),
        current_overdue=to_money(Decimal(evaluated["current_overdue"])),
        combined_exposure=to_money(Decimal(evaluated["combined_exposure"])),
        minimum_required_advance=req_adv_val,
        assessment_category=evaluated["assessment_category"],
        summary_json=evaluated,
        scenarios_json=evaluated["scenarios"],
        evidence_json=evaluated["evidence"],
        notes=evaluated.get("notes"),
        status="saved",
        created_by_user_id=actor_id,
    )
    db.add(rec)
    db.flush()
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="order_assessment.saved",
        entity_type="order_assessment",
        entity_id=rec.id,
        request_id=request_id,
        after_summary={
            "customer_name": rec.customer_name_snapshot,
            "order_amount": f"{rec.proposed_order_amount:.2f}",
            "combined_exposure": f"{rec.combined_exposure:.2f}",
            "category": rec.assessment_category,
        },
    )
    db.commit()
    db.refresh(rec)
    return rec


def list_order_assessments(
    db: Session,
    *,
    organization_id: UUID,
    limit: int = 25,
) -> list[dict[str, Any]]:
    rows = (
        db.execute(
            select(OrderAssessment)
            .where(OrderAssessment.organization_id == organization_id)
            .order_by(OrderAssessment.created_at.desc())
            .limit(max(1, min(100, limit)))
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(r.id),
            "customer_id": str(r.customer_id) if r.customer_id else None,
            "customer_name": r.customer_name_snapshot,
            "order_reference": r.order_reference,
            "proposed_order_amount": f"{r.proposed_order_amount:.2f}",
            "advance_amount": f"{r.advance_amount:.2f}",
            "advance_pct": f"{r.advance_pct:.2f}",
            "proposed_payment_terms_days": r.proposed_payment_terms_days,
            "current_outstanding": f"{r.current_outstanding:.2f}",
            "combined_exposure": f"{r.combined_exposure:.2f}",
            "assessment_category": r.assessment_category,
            "assessment_label": CATEGORY_LABELS.get(r.assessment_category, r.assessment_category),
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


def get_order_assessment_detail(
    db: Session, *, organization_id: UUID, assessment_id: UUID
) -> dict[str, Any]:
    r = db.execute(
        select(OrderAssessment).where(
            OrderAssessment.id == assessment_id,
            OrderAssessment.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if r is None:
        raise NotFoundError("Order assessment not found.")
    return {
        "id": str(r.id),
        "status": r.status,
        "created_at": r.created_at.isoformat(),
        **r.summary_json,
    }


def cancel_order_assessment(
    db: Session, *, organization_id: UUID, actor_id: UUID, assessment_id: UUID
) -> dict[str, Any]:
    r = db.execute(
        select(OrderAssessment).where(
            OrderAssessment.id == assessment_id,
            OrderAssessment.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if r is None:
        raise NotFoundError("Order assessment not found.")
    r.status = "cancelled"
    db.commit()
    return {"id": str(r.id), "status": r.status}


def draft_payment_terms_message(
    *,
    customer_name: str,
    order_amount: Decimal,
    advance_pct: Decimal,
    payment_terms_days: int,
    language: str = "english",
    provider: LLMProvider | None = None,
) -> dict[str, Any]:
    """Draft polite payment-terms message without leaking internal risk labels."""
    llm = provider or get_llm_provider()
    if not llm.is_configured:
        return {
            "ai_status": "unavailable",
            "message": (
                "AI provider is not configured. Edit and copy your own message safely below."
            ),
            "draft": None,
        }
    try:
        resp = llm.answer_question(
            question=(
                f"Write a short polite B2B message in {language} proposing payment terms for "
                f"a new order. Do NOT mention internal risk scores, deterioration, "
                f"broken promises, or private cash forecasts. Output ONLY the message text."
            ),
            context_summary={
                "customer_name": customer_name,
                "order_amount_inr": f"{to_money(order_amount):.2f}",
                "proposed_advance_pct": f"{q_pct(advance_pct):.2f}",
                "remaining_balance_terms_days": payment_terms_days,
            },
        )
        return {
            "ai_status": "ai_drafted",
            "provider": resp.provider_name,
            "draft": resp.raw_text.strip(),
        }
    except (LLMNotConfiguredError, CollectIQError):
        return {
            "ai_status": "unavailable",
            "message": "AI provider could not draft a message right now.",
            "draft": None,
        }
