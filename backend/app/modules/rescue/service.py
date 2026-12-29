"""Cash Rescue Engine & Collection Digital Twin (What-If Simulator).

Core safety invariants:
- Strictly uses Decimal arithmetic (`to_money`); zero float money drift.
- Never mutates invoices, payments, allocations, or obligations during simulation.
- Never invents intervention success probabilities or assumes reminders guarantee payment.
- Enforces dispute suppression, consent opt-outs, existing commitment respect, and
  duplicate-task prevention.
- Distinguishes base forecast inflows, targeted exposure, hypothetical incremental shifts,
  and actual confirmed receipts (zero double-counting).
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent_recovery import (
    CollectionTask,
    CommunicationConsent,
    Dispute,
    PaymentCommitment,
)
from app.models.enums import InvoiceStatus
from app.models.intelligence import CashflowObligation, ForecastRun, RiskPrediction
from app.models.receivables import Customer, Invoice
from app.modules.cashiq.service import ARRIVAL_KERNEL, compute_cashflow_forecast
from app.modules.promises.service import compute_promise_reliability
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES
from app.services.audit import record_audit_log

PLANNER_VERSION = "cash-rescue-v1"
SIMULATOR_VERSION = "digital-twin-v1"

ACTION_EFFORT_SCORE = {
    "gentle_payment_reminder": 1,
    "prepare_payment_link": 1,
    "request_confirmed_payment_date": 2,
    "follow_up_broken_commitment": 2,
    "request_early_settlement": 2,
    "negotiate_partial_payment": 3,
    "resolve_invoice_dispute": 4,
    "schedule_human_follow_up": 3,
    "escalate_internal_review": 4,
}


def generate_cash_rescue_plan(
    db: Session,
    *,
    organization_id: UUID,
    opening_cash: Decimal = ZERO,
    horizon_weeks: int = 8,
    max_actions: int = 12,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Build an explainable, constraint-aware Cash Rescue Plan tied to real shortages."""
    today = business_today(timezone_name)
    opening = to_money(opening_cash)
    base_fc = compute_cashflow_forecast(
        db,
        organization_id=organization_id,
        horizon_weeks=horizon_weeks,
        scenario="expected",
        timezone_name=timezone_name,
    )

    # Detect projected cash shortages including opening_cash
    running = opening
    shortfalls: list[dict[str, Any]] = []
    min_balance = opening
    min_balance_date = today.isoformat()
    for wk in base_fc["weekly_forecast"]:
        inflow = to_money(Decimal(str(wk["expected_inflow"])))
        outflow = to_money(Decimal(str(wk["obligations"])))
        running = running + inflow - outflow
        if running < min_balance:
            min_balance = running
            min_balance_date = str(wk["week_end"])
        if running < ZERO:
            shortfalls.append(
                {
                    "week": wk["week"],
                    "label": wk["label"],
                    "deadline_date": wk["week_end"],
                    "projected_balance": f"{running:.2f}",
                    "shortfall_amount": f"{abs(running):.2f}",
                    "obligations_due": f"{outflow:.2f}",
                }
            )

    primary_shortfall = shortfalls[0] if shortfalls else None
    shortfall_deadline = (
        date.fromisoformat(primary_shortfall["deadline_date"])
        if primary_shortfall
        else today + timedelta(days=horizon_weeks * 7)
    )
    peak_shortfall_amt = abs(min_balance) if min_balance < ZERO else ZERO

    # Load tenant records
    open_invoices = db.execute(
        select(Invoice, Customer.display_name)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(
            Invoice.organization_id == organization_id,
            Invoice.outstanding_amount > ZERO,
            Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
        )
    ).all()

    disputes_by_inv: dict[UUID, list[Dispute]] = {}
    for d in (
        db.execute(
            select(Dispute).where(
                Dispute.organization_id == organization_id,
                Dispute.invoice_id.is_not(None),
                Dispute.status.in_(["open", "under_investigation", "waiting_for_customer"]),
            )
        )
        .scalars()
        .all()
    ):
        if d.invoice_id is not None:
            disputes_by_inv.setdefault(d.invoice_id, []).append(d)

    opted_out_customers: set[UUID] = {
        row[0]
        for row in db.execute(
            select(CommunicationConsent.customer_id).where(
                CommunicationConsent.organization_id == organization_id,
                CommunicationConsent.status.in_(["opted_out", "revoked", "denied"]),
            )
        ).all()
    }

    open_task_inv_ids: set[UUID] = {
        row[0]
        for row in db.execute(
            select(CollectionTask.invoice_id).where(
                CollectionTask.organization_id == organization_id,
                CollectionTask.invoice_id.is_not(None),
                CollectionTask.status == "open",
            )
        ).all()
        if row[0] is not None
    }

    commitments_by_inv: dict[UUID, list[PaymentCommitment]] = {}
    for c in (
        db.execute(
            select(PaymentCommitment).where(
                PaymentCommitment.organization_id == organization_id,
                PaymentCommitment.invoice_id.is_not(None),
                PaymentCommitment.status.in_(
                    ["confirmed", "pending", "broken", "partially_fulfilled"]
                ),
            )
        )
        .scalars()
        .all()
    ):
        if c.invoice_id is not None:
            commitments_by_inv.setdefault(c.invoice_id, []).append(c)

    latest_risk: dict[UUID, RiskPrediction] = {}
    for rp in (
        db.execute(
            select(RiskPrediction)
            .where(RiskPrediction.organization_id == organization_id)
            .order_by(RiskPrediction.predicted_at.asc())
        )
        .scalars()
        .all()
    ):
        latest_risk[rp.invoice_id] = rp

    rel_cache: dict[UUID, dict[str, Any]] = {}
    candidates: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []

    for inv, cust_name in open_invoices:
        bal = to_money(inv.outstanding_amount)
        is_overdue = inv.due_date < today
        dpd = max(0, (today - inv.due_date).days)
        days_to_shortfall = (shortfall_deadline - today).days
        disputes = disputes_by_inv.get(inv.id, [])
        commits = commitments_by_inv.get(inv.id, [])
        has_opt_out = inv.customer_id in opted_out_customers
        has_open_task = inv.id in open_task_inv_ids
        risk = latest_risk.get(inv.id)

        if inv.customer_id not in rel_cache:
            rel_cache[inv.customer_id] = compute_promise_reliability(
                db,
                organization_id=organization_id,
                customer_id=inv.customer_id,
                timezone_name=timezone_name,
            )
        rel = rel_cache[inv.customer_id]
        rel_score = float(rel["reliability_score"])

        # Hard constraint: skip duplicate task proposals unless dispute escalation
        if has_open_task and not disputes:
            excluded.append(
                {
                    "invoice_id": str(inv.id),
                    "invoice_number": inv.invoice_number,
                    "customer_name": cust_name,
                    "reason": "An open follow-up task already exists for this invoice.",
                }
            )
            continue

        # Classify candidate action respecting dispute, consent & commitment rules
        action_type = "gentle_payment_reminder"
        rationale = ""
        requires_approval = True
        consent_blocked = False

        if disputes:
            action_type = "resolve_invoice_dispute"
            rationale = (
                f"Active dispute ({disputes[0].category.replace('_', ' ')}) blocks routine "
                "reminders. Resolving it unlocks collection on this balance."
            )
        elif has_opt_out:
            action_type = "escalate_internal_review"
            consent_blocked = True
            rationale = (
                "Customer has opted out of automated outreach. External reminders prohibited; "
                "route to internal relationship manager review only."
            )
            excluded.append(
                {
                    "invoice_id": str(inv.id),
                    "invoice_number": inv.invoice_number,
                    "customer_name": cust_name,
                    "reason": "Automated communication prohibited (consent opted_out/revoked).",
                }
            )
        else:
            broken_c = next(
                (
                    c
                    for c in commits
                    if c.status == "broken"
                    or (
                        c.status in {"confirmed", "pending"}
                        and c.expected_payment_date is not None
                        and c.expected_payment_date < today
                    )
                ),
                None,
            )
            future_c = next(
                (
                    c
                    for c in commits
                    if c.status in {"confirmed", "pending"}
                    and c.expected_payment_date is not None
                    and c.expected_payment_date >= today
                ),
                None,
            )
            if broken_c is not None:
                action_type = "follow_up_broken_commitment"
                rationale = (
                    f"Prior commitment due {broken_c.expected_payment_date} remains unfulfilled. "
                    "Confirm revised transfer date before shortfall deadline."
                )
            elif future_c is not None:
                action_type = "request_confirmed_payment_date"
                rationale = (
                    f"Active promise exists for {future_c.expected_payment_date}. "
                    "Send polite confirmation rather than aggressive chasing."
                )
            elif is_overdue and bal >= Decimal("50000.00"):
                action_type = "negotiate_partial_payment"
                rationale = (
                    f"Large overdue balance ({dpd}d past due). Offering a structured partial "
                    "tranche before the shortfall deadline may improve cash timing."
                )
            elif is_overdue:
                action_type = "prepare_payment_link"
                rationale = (
                    f"Undisputed overdue bill ({dpd}d past due). Preparing a convenient payment "
                    "link lowers friction once approved."
                )
            elif inv.due_date <= shortfall_deadline:
                action_type = "gentle_payment_reminder"
                rationale = (
                    f"Due {inv.due_date.isoformat()} (within {max(0, days_to_shortfall)}d "
                    "shortfall window). Proactive reminder protects liquidity."
                )
            else:
                action_type = "request_early_settlement"
                rationale = (
                    f"Due after shortfall window ({inv.due_date.isoformat()}). Consider optional "
                    "early-settlement discussion with buyer."
                )

        if consent_blocked:
            continue

        # Transparent deterministic ranking score (NOT a fabricated probability of payment!)
        amount_component = math.log1p(float(bal)) / 14.0  # ~0..1 normalized log INR
        deadline_component = (
            1.0
            if is_overdue
            else (0.85 if inv.due_date <= shortfall_deadline else 0.45)
        )
        risk_component = float(risk.late_probability) if risk else 0.55
        effort_penalty = ACTION_EFFORT_SCORE.get(action_type, 2) * 0.04
        priority_score = round(
            (0.38 * amount_component)
            + (0.32 * deadline_component)
            + (0.18 * rel_score)
            + (0.12 * risk_component)
            - effort_penalty,
            4,
        )

        # Conservative target amount never exceeds outstanding balance
        suggested_target = (
            (bal * Decimal("0.50")).quantize(Decimal("0.01"))
            if action_type == "negotiate_partial_payment"
            else bal
        )

        candidates.append(
            {
                "action_key": f"{inv.id}:{action_type}",
                "action_type": action_type,
                "invoice_id": str(inv.id),
                "invoice_number": inv.invoice_number,
                "customer_id": str(inv.customer_id),
                "customer_name": cust_name,
                "due_date": inv.due_date.isoformat(),
                "days_past_due": dpd,
                "outstanding_amount": f"{bal:.2f}",
                "target_amount": f"{suggested_target:.2f}",
                "priority_score": priority_score,
                "effort_level": ACTION_EFFORT_SCORE.get(action_type, 2),
                "customer_reliability": rel_score,
                "reliability_confidence": rel["confidence"],
                "late_probability": risk.late_probability if risk else None,
                "has_active_dispute": bool(disputes),
                "requires_approval": requires_approval,
                "rationale": rationale,
                "uncertainty_note": (
                    "Target reflects collectible exposure ceiling — contacting a customer "
                    "does NOT guarantee payment receipt."
                ),
            }
        )

    candidates.sort(key=lambda r: float(r["priority_score"]), reverse=True)
    selected = candidates[:max_actions]
    for rank, item in enumerate(selected, start=1):
        item["rank"] = rank

    targeted_exposure = sum((to_money(Decimal(i["target_amount"])) for i in selected), ZERO)
    # Do NOT assume contacting guarantees cash -> incremental receipt defaults strictly to 0.00!
    remaining_after_base = peak_shortfall_amt

    return {
        "planner_version": PLANNER_VERSION,
        "as_of_date": today.isoformat(),
        "horizon_weeks": horizon_weeks,
        "opening_cash": f"{opening:.2f}",
        "minimum_projected_balance": f"{min_balance:.2f}",
        "minimum_balance_date": min_balance_date,
        "peak_shortfall_amount": f"{peak_shortfall_amt:.2f}",
        "shortfalls": shortfalls,
        "base_expected_inflow": base_fc["total_expected_inflow"],
        "total_upcoming_obligations": base_fc["total_upcoming_obligations"],
        "targeted_action_exposure": f"{targeted_exposure:.2f}",
        "assumed_incremental_receipts": "0.00",
        "remaining_projected_shortfall": f"{remaining_after_base:.2f}",
        "double_counting_note": (
            "Targeted exposure represents open balances already accounted for in the base "
            "forecast. No unverified incremental cash lift is added automatically."
        ),
        "recommended_actions": selected,
        "excluded_actions": excluded[:25],
        "weekly_baseline": base_fc["weekly_forecast"],
    }


def approve_rescue_actions(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    actions: list[dict[str, Any]],
    request_id: str | None = None,
) -> dict[str, Any]:
    """Create approved CollectionTasks idempotently — never mutates invoice balances."""
    created_ids: list[str] = []
    skipped_duplicates = 0
    today = business_today()

    for act in actions:
        cust_id = UUID(str(act["customer_id"]))
        inv_id = UUID(str(act["invoice_id"])) if act.get("invoice_id") else None
        action_type = str(act.get("action_type", "follow_up"))
        title = str(act.get("title") or action_type.replace("_", " ").title())[:200]
        target_amt = act.get("target_amount", "0.00")

        # Tenant validation
        cust_ok = db.execute(
            select(Customer.id).where(
                Customer.id == cust_id,
                Customer.organization_id == organization_id,
            )
        ).scalar_one_or_none()
        if cust_ok is None:
            continue

        # Duplicate prevention: skip identical open task on same invoice
        existing = db.execute(
            select(CollectionTask.id).where(
                CollectionTask.organization_id == organization_id,
                CollectionTask.customer_id == cust_id,
                CollectionTask.invoice_id == inv_id,
                CollectionTask.task_type == action_type,
                CollectionTask.status == "open",
            )
        ).scalar_one_or_none()
        if existing is not None:
            skipped_duplicates += 1
            continue

        task = CollectionTask(
            organization_id=organization_id,
            customer_id=cust_id,
            invoice_id=inv_id,
            task_type=action_type,
            title=title,
            description=(
                f"Cash Rescue target: ₹{target_amt}. {act.get('rationale', '')}"
            )[:1000],
            scheduled_for=today,
            priority=(
                "high"
                if action_type in {"resolve_invoice_dispute", "follow_up_broken_commitment"}
                else "medium"
            ),
            status="open",
        )
        db.add(task)
        db.flush()
        created_ids.append(str(task.id))

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="cash_rescue.actions_approved",
        entity_type="collection_task",
        entity_id=None,
        request_id=request_id,
        after_summary={
            "created_count": len(created_ids),
            "skipped_duplicates": skipped_duplicates,
        },
    )
    db.commit()
    return {
        "created_task_ids": created_ids,
        "created_count": len(created_ids),
        "skipped_duplicates": skipped_duplicates,
    }


def simulate_digital_twin(
    db: Session,
    *,
    organization_id: UUID,
    scenario_name: str,
    opening_cash: Decimal = ZERO,
    horizon_weeks: int = 12,
    invoice_overrides: list[dict[str, Any]] | None = None,
    extra_obligations: list[dict[str, Any]] | None = None,
    collection_capacity_pct: int = 100,
    save_scenario: bool = False,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Isolated What-If financial simulator — NEVER modifies ledger or obligation rows."""
    today = business_today(timezone_name)
    opening = to_money(opening_cash)
    horizon_end = today + timedelta(days=horizon_weeks * 7)
    overrides_map = {str(o["invoice_id"]): o for o in (invoice_overrides or [])}
    cap_factor = max(0.25, min(1.0, collection_capacity_pct / 100.0))

    base_fc = compute_cashflow_forecast(
        db,
        organization_id=organization_id,
        horizon_weeks=horizon_weeks,
        scenario="expected",
        timezone_name=timezone_name,
    )

    open_invoices = (
        db.execute(
            select(Invoice).where(
                Invoice.organization_id == organization_id,
                Invoice.outstanding_amount > ZERO,
                Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
            )
        )
        .scalars()
        .all()
    )
    latest_preds = {
        pr.invoice_id: pr
        for pr in db.execute(
            select(RiskPrediction)
            .where(RiskPrediction.organization_id == organization_id)
            .order_by(RiskPrediction.predicted_at.asc())
        )
        .scalars()
        .all()
    }

    sim_inflows: list[Decimal] = [ZERO] * horizon_weeks
    sim_outflows: list[Decimal] = [ZERO] * horizon_weeks
    sim_beyond = ZERO
    total_ar = ZERO

    # Reduced collection capacity shifts base arrival conservatively rather than erasing cash
    capacity_delay_days = int(round((1.0 - cap_factor) * 28))

    for inv in open_invoices:
        bal = to_money(inv.outstanding_amount)
        total_ar += bal
        ov = overrides_map.get(str(inv.id))
        pred = latest_preds.get(inv.id)
        base_delay = int(round(pred.expected_delay_days)) if pred else 7

        effective_bal = bal
        delay_days = base_delay + capacity_delay_days
        if ov is not None:
            if ov.get("delay_shift_days") is not None:
                delay_days += int(ov["delay_shift_days"])
            if ov.get("override_amount") is not None:
                effective_bal = min(bal, max(ZERO, to_money(Decimal(str(ov["override_amount"])))))

        anchor = max(today, inv.due_date + timedelta(days=delay_days))
        deferred_bal = bal - effective_bal

        def _spread(amount: Decimal, arr: date) -> None:
            nonlocal sim_beyond
            if amount <= ZERO:
                return
            allocated = ZERO
            for idx, (off, wt) in enumerate(ARRIVAL_KERNEL):
                part = (
                    (amount - allocated)
                    if idx == len(ARRIVAL_KERNEL) - 1
                    else (amount * wt).quantize(Decimal("0.01"))
                )
                allocated += part
                t_d = max(today, arr + timedelta(days=off))
                w_idx = (t_d - today).days // 7
                if 0 <= w_idx < horizon_weeks:
                    sim_inflows[w_idx] += part
                else:
                    sim_beyond += part

        _spread(effective_bal, anchor)
        # Unpaid remainder in partial scenario shifts +30d conservatively (zero vanishing money)
        if deferred_bal > ZERO:
            _spread(deferred_bal, anchor + timedelta(days=30))

    # Existing real obligations (read-only)
    real_obls = (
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
    for obl in real_obls:
        amt = to_money(obl.amount)
        w_idx = (
            0
            if obl.due_date < today
            else min(horizon_weeks - 1, (obl.due_date - today).days // 7)
        )
        sim_outflows[w_idx] += amt

    # Hypothetical extra obligations (NEVER persisted to cashflow_obligations!)
    for extra in extra_obligations or []:
        amt = to_money(Decimal(str(extra["amount"])))
        e_date = date.fromisoformat(str(extra["due_date"]))
        if e_date <= horizon_end:
            w_idx = 0 if e_date < today else min(horizon_weeks - 1, (e_date - today).days // 7)
            sim_outflows[w_idx] += amt

    base_running = opening
    sim_running = opening
    comparison: list[dict[str, Any]] = []
    shortfall_dates: list[str] = []
    min_sim_balance = opening

    for w in range(horizon_weeks):
        bw = base_fc["weekly_forecast"][w]
        b_in = to_money(Decimal(str(bw["expected_inflow"])))
        b_out = to_money(Decimal(str(bw["obligations"])))
        base_running = base_running + b_in - b_out

        s_in = to_money(sim_inflows[w])
        s_out = to_money(sim_outflows[w])
        sim_running = sim_running + s_in - s_out
        if sim_running < min_sim_balance:
            min_sim_balance = sim_running
        if sim_running < ZERO:
            shortfall_dates.append(str(bw["week_end"]))

        comparison.append(
            {
                "week": w + 1,
                "label": bw["label"],
                "week_end": bw["week_end"],
                "baseline_balance": f"{base_running:.2f}",
                "simulated_balance": f"{sim_running:.2f}",
                "delta_balance": f"{(sim_running - base_running):.2f}",
                "simulated_inflow": f"{s_in:.2f}",
                "simulated_outflow": f"{s_out:.2f}",
            }
        )

    result: dict[str, Any] = {
        "simulator_version": SIMULATOR_VERSION,
        "scenario_name": scenario_name.strip() or "Custom Scenario",
        "hypothetical_only": True,
        "ledger_modified": False,
        "opening_cash": f"{opening:.2f}",
        "horizon_weeks": horizon_weeks,
        "collection_capacity_pct": collection_capacity_pct,
        "baseline_ending_balance": f"{base_running:.2f}",
        "simulated_ending_balance": f"{sim_running:.2f}",
        "balance_difference": f"{(sim_running - base_running):.2f}",
        "minimum_projected_balance": f"{min_sim_balance:.2f}",
        "shortfall_dates": shortfall_dates,
        "beyond_horizon_inflow": f"{to_money(sim_beyond):.2f}",
        "weekly_comparison": comparison,
        "saved": False,
    }

    if save_scenario:
        run = ForecastRun(
            organization_id=organization_id,
            as_of_date=today,
            horizon_weeks=horizon_weeks,
            scenario=f"twin:{result['scenario_name'][:16]}",
            used_model_version=SIMULATOR_VERSION,
            summary_json={
                "scenario_name": result["scenario_name"],
                "opening_cash": result["opening_cash"],
                "baseline_ending_balance": result["baseline_ending_balance"],
                "simulated_ending_balance": result["simulated_ending_balance"],
                "balance_difference": result["balance_difference"],
                "minimum_projected_balance": result["minimum_projected_balance"],
                "shortfall_count": len(shortfall_dates),
                "collection_capacity_pct": collection_capacity_pct,
            },
        )
        db.add(run)
        db.commit()
        result["saved"] = True
        result["scenario_id"] = str(run.id)

    return result


def list_saved_scenarios(db: Session, *, organization_id: UUID) -> list[dict[str, Any]]:
    rows = (
        db.execute(
            select(ForecastRun)
            .where(
                ForecastRun.organization_id == organization_id,
                ForecastRun.scenario.like("twin:%"),
            )
            .order_by(ForecastRun.created_at.desc())
            .limit(20)
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(r.id),
            "as_of_date": r.as_of_date.isoformat(),
            "horizon_weeks": r.horizon_weeks,
            "created_at": r.created_at.isoformat(),
            **r.summary_json,
        }
        for r in rows
    ]
