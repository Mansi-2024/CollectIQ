"""Goal-Based Collection Planner — deterministic, explainable, Decimal-safe planning.

Safety invariants:
- Pure Decimal arithmetic (`to_money`); zero float money drift.
- Creating or comparing a plan NEVER modifies invoices, payments, balances, or cash.
- Linked existing obligations are NEVER double-counted.
- Cross-goal allocations prevent assigning the same invoice balance to two goals.
- Disputed invoices are never issued payment demands; opted-out customers are restricted.
- A goal is marked `achieved` ONLY from verified funds — never from promises alone.
- Every task creation enforces live revalidation, SHA-256 integrity, idempotency, and audit.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import CollectIQError, ConflictError, NotFoundError
from app.models.agent_recovery import (
    CollectionTask,
    CommunicationConsent,
    Dispute,
    PaymentCommitment,
)
from app.models.collection_planner import (
    CollectionGoal,
    CollectionGoalAllocation,
    CollectionPlan,
    CollectionPlanItem,
    CollectionPlanRevision,
)
from app.models.enums import InvoiceStatus
from app.models.intelligence import (
    CashflowObligation,
    CustomerPaymentProfile,
    RiskPrediction,
)
from app.models.receivables import Customer, Invoice
from app.models.tenancy import Organization
from app.modules.cashiq.service import compute_cashflow_forecast
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES
from app.services.audit import record_audit_log

PLANNER_ENGINE_VERSION = "goal-planner-v1"
VALID_STRATEGIES = (
    "balanced",
    "faster_collection",
    "fewer_customer_contacts",
    "protect_relationships",
)
VALID_PURPOSES = (
    "employee_salaries",
    "supplier_payment",
    "rent",
    "raw_material",
    "tax_payment",
    "loan_instalment",
    "emergency_expense",
    "custom",
)


def _item_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def compute_goal_funding_breakdown(
    *,
    target_amount: Decimal,
    opening_cash: Decimal | None,
    reserved_cash: Decimal = ZERO,
    minimum_cash_buffer: Decimal = ZERO,
    existing_expected_receipts: Decimal = ZERO,
    other_obligations_through_deadline: Decimal = ZERO,
    other_goals_reserved_cash: Decimal = ZERO,
) -> dict[str, Any]:
    """Pure Decimal goal funding breakdown (single source of truth)."""
    target = to_money(target_amount)
    reserved = to_money(reserved_cash)
    buffer_amt = to_money(minimum_cash_buffer)
    expected = to_money(existing_expected_receipts)
    other_obls = to_money(other_obligations_through_deadline)
    other_goals_cash = to_money(other_goals_reserved_cash)

    total_required = to_money(target + other_obls + buffer_amt)

    if opening_cash is None:
        return {
            "opening_cash": None,
            "opening_cash_status": "unknown",
            "reserved_cash": f"{reserved:.2f}",
            "other_goals_reserved_cash": f"{other_goals_cash:.2f}",
            "eligible_opening_cash": None,
            "target_amount": f"{target:.2f}",
            "other_obligations_through_deadline": f"{other_obls:.2f}",
            "minimum_cash_buffer": f"{buffer_amt:.2f}",
            "total_required_funds": f"{total_required:.2f}",
            "existing_expected_receipts": f"{expected:.2f}",
            "additional_cash_required": None,
            "note": (
                "Available cash today is not set. Enter opening cash to calculate the exact "
                "additional collection requirement."
            ),
        }

    opening = to_money(opening_cash)
    eligible_cash = max(ZERO, to_money(opening - reserved - other_goals_cash))
    additional = max(ZERO, to_money(total_required - eligible_cash - expected))

    return {
        "opening_cash": f"{opening:.2f}",
        "opening_cash_status": "provided",
        "reserved_cash": f"{reserved:.2f}",
        "other_goals_reserved_cash": f"{other_goals_cash:.2f}",
        "eligible_opening_cash": f"{eligible_cash:.2f}",
        "target_amount": f"{target:.2f}",
        "other_obligations_through_deadline": f"{other_obls:.2f}",
        "minimum_cash_buffer": f"{buffer_amt:.2f}",
        "total_required_funds": f"{total_required:.2f}",
        "existing_expected_receipts": f"{expected:.2f}",
        "additional_cash_required": f"{additional:.2f}",
        "note": (
            "Expected receipts are estimates, not secured cash. "
            "Linked existing expenses are counted once (never duplicated)."
        ),
    }


def _resolve_goal_opening_cash(db: Session, goal: CollectionGoal) -> Decimal | None:
    if goal.opening_cash_source == "custom" and goal.opening_cash_override is not None:
        return to_money(goal.opening_cash_override)
    if goal.opening_cash_source == "none":
        return None
    org_cash = db.execute(
        select(Organization.available_cash).where(Organization.id == goal.organization_id)
    ).scalar_one_or_none()
    return to_money(org_cash) if org_cash is not None else None


def _compute_baseline_expected_before_deadline(
    db: Session,
    *,
    organization_id: UUID,
    deadline: date,
    opening_cash: Decimal | None,
    linked_obligation_id: UUID | None,
    timezone_name: str,
) -> tuple[Decimal, Decimal, dict[UUID, Decimal], bool]:
    """Return `(expected_inflows, other_obligations, invoice_expected_map, early_shortfall)`.

    Uses shared CashIQ forecast service so deadline assumptions stay aligned.
    """
    today = business_today(timezone_name)
    days_to_deadline = max(1, (deadline - today).days)
    horizon_weeks = max(4, min(26, math.ceil(days_to_deadline / 7) + 1))

    fc = compute_cashflow_forecast(
        db,
        organization_id=organization_id,
        horizon_weeks=horizon_weeks,
        scenario="expected",
        opening_cash=opening_cash,
        timezone_name=timezone_name,
    )

    # Sum expected inflows strictly for periods starting before or on deadline
    expected_inflows = ZERO
    for wk in fc["weekly_forecast"]:
        w_end = date.fromisoformat(wk["week_end"])
        w_start = date.fromisoformat(wk["week_start"])
        if w_end <= deadline:
            expected_inflows = to_money(expected_inflows + to_money(Decimal(wk["expected_inflow"])))
        elif w_start <= deadline:
            # Prorate only by days inside week when deadline splits a week (Decimal exact)
            days_in = (deadline - w_start).days + 1
            share = (
                to_money(Decimal(wk["expected_inflow"])) * Decimal(days_in) / Decimal(7)
            ).quantize(Decimal("0.01"))
            expected_inflows = to_money(expected_inflows + share)

    # Obligations through deadline excluding linked_obligation_id (ZERO double-counting!)
    obls = (
        db.execute(
            select(CashflowObligation).where(
                CashflowObligation.organization_id == organization_id,
                CashflowObligation.status != "paid",
                CashflowObligation.due_date <= deadline,
            )
        )
        .scalars()
        .all()
    )
    other_obls = ZERO
    for obl in obls:
        if linked_obligation_id is not None and obl.id == linked_obligation_id:
            continue
        other_obls = to_money(other_obls + to_money(obl.amount))

    # Per-invoice baseline estimate (expected to arrive on/before deadline based on due+delay)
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
    preds = {
        rp.invoice_id: rp
        for rp in db.execute(
            select(RiskPrediction)
            .where(RiskPrediction.organization_id == organization_id)
            .order_by(RiskPrediction.predicted_at.asc())
        )
        .scalars()
        .all()
    }
    inv_expected_map: dict[UUID, Decimal] = {}
    for inv in open_invoices:
        pred = preds.get(inv.id)
        est_delay = int(round(pred.expected_delay_days)) if pred else 7
        est_arrival = max(today, inv.due_date + timedelta(days=est_delay))
        inv_expected_map[inv.id] = (
            to_money(inv.outstanding_amount) if est_arrival <= deadline else ZERO
        )

    early_shortfall = bool(
        fc["first_shortfall_date"] and date.fromisoformat(fc["first_shortfall_date"]) <= deadline
    )
    return expected_inflows, other_obls, inv_expected_map, early_shortfall


def _score_and_build_strategy_items(
    db: Session,
    *,
    organization_id: UUID,
    goal_id: UUID | None,
    deadline: date,
    strategy: str,
    target_additional: Decimal,
    excluded_customer_ids: set[UUID],
    max_customer_contacts: int | None,
    inv_expected_map: dict[UUID, Decimal],
    timezone_name: str,
) -> dict[str, Any]:
    """Deterministically rank and allocate eligible invoices for a given strategy mode."""
    today = business_today(timezone_name)
    strat = strategy if strategy in VALID_STRATEGIES else "balanced"

    # Bulk-load tenant state (zero N+1!)
    rows = db.execute(
        select(Invoice, Customer.display_name)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(
            Invoice.organization_id == organization_id,
            Invoice.outstanding_amount > ZERO,
            Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
        )
    ).all()

    disputes_by_inv: dict[UUID, list[str]] = {}
    for d_inv_id, d_cat in db.execute(
        select(Dispute.invoice_id, Dispute.category).where(
            Dispute.organization_id == organization_id,
            Dispute.invoice_id.is_not(None),
            Dispute.status.in_(["open", "under_investigation", "waiting_for_customer"]),
        )
    ).all():
        if d_inv_id is not None:
            disputes_by_inv.setdefault(d_inv_id, []).append(str(d_cat))

    opted_out: set[UUID] = {
        r[0]
        for r in db.execute(
            select(CommunicationConsent.customer_id).where(
                CommunicationConsent.organization_id == organization_id,
                CommunicationConsent.status.in_(["opted_out", "revoked", "denied"]),
            )
        ).all()
    }

    open_task_invs: set[UUID] = {
        r[0]
        for r in db.execute(
            select(CollectionTask.invoice_id).where(
                CollectionTask.organization_id == organization_id,
                CollectionTask.invoice_id.is_not(None),
                CollectionTask.status == "open",
            )
        ).all()
        if r[0] is not None
    }

    promises_by_inv: dict[UUID, list[PaymentCommitment]] = {}
    broken_count_by_cust: dict[UUID, int] = {}
    for pm in (
        db.execute(
            select(PaymentCommitment).where(
                PaymentCommitment.organization_id == organization_id,
                PaymentCommitment.status.in_(
                    ["confirmed", "pending", "broken", "partially_fulfilled"]
                ),
            )
        )
        .scalars()
        .all()
    ):
        if pm.status == "broken":
            broken_count_by_cust[pm.customer_id] = broken_count_by_cust.get(pm.customer_id, 0) + 1
        if pm.invoice_id is not None:
            promises_by_inv.setdefault(pm.invoice_id, []).append(pm)

    profiles_by_cust: dict[UUID, CustomerPaymentProfile] = {
        p.customer_id: p
        for p in db.execute(
            select(CustomerPaymentProfile).where(
                CustomerPaymentProfile.organization_id == organization_id
            )
        )
        .scalars()
        .all()
    }

    # Existing active allocations from OTHER goals (prevent cross-goal double-counting!)
    other_alloc_stmt = select(
        CollectionGoalAllocation.invoice_id,
        func.sum(CollectionGoalAllocation.allocated_amount),
    ).where(
        CollectionGoalAllocation.organization_id == organization_id,
        CollectionGoalAllocation.status == "active",
    )
    if goal_id is not None:
        other_alloc_stmt = other_alloc_stmt.where(CollectionGoalAllocation.goal_id != goal_id)
    other_alloc_by_inv: dict[UUID, Decimal] = {
        inv_id: to_money(amt or ZERO)
        for inv_id, amt in db.execute(
            other_alloc_stmt.group_by(CollectionGoalAllocation.invoice_id)
        ).all()
    }

    eligible: list[dict[str, Any]] = []
    flagged_issues: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    customer_totals: dict[UUID, Decimal] = {}

    for inv, cust_name in rows:
        bal = to_money(inv.outstanding_amount)
        already_allocated = other_alloc_by_inv.get(inv.id, ZERO)
        available_bal = max(ZERO, to_money(bal - already_allocated))
        dpd = max(0, (today - inv.due_date).days)
        is_overdue = dpd > 0
        dispute_cats = disputes_by_inv.get(inv.id, [])
        is_opted_out = inv.customer_id in opted_out
        is_cust_excluded = inv.customer_id in excluded_customer_ids
        has_open_task = inv.id in open_task_invs
        in_promises = promises_by_inv.get(inv.id, [])
        prof = profiles_by_cust.get(inv.customer_id)
        broken_cnt = broken_count_by_cust.get(inv.customer_id, 0)
        base_expected = inv_expected_map.get(inv.id, ZERO)

        flags: list[str] = []
        if is_cust_excluded:
            excluded.append(
                {
                    "invoice_id": str(inv.id),
                    "invoice_number": inv.invoice_number,
                    "customer_name": cust_name,
                    "reason": "Customer excluded by your goal settings.",
                }
            )
            continue
        if is_opted_out:
            excluded.append(
                {
                    "invoice_id": str(inv.id),
                    "invoice_number": inv.invoice_number,
                    "customer_name": cust_name,
                    "reason": "Customer opted out of automated reminders.",
                }
            )
            continue
        if available_bal <= ZERO:
            excluded.append(
                {
                    "invoice_id": str(inv.id),
                    "invoice_number": inv.invoice_number,
                    "customer_name": cust_name,
                    "reason": "Full balance is already allocated to another active goal.",
                }
            )
            continue
        if dispute_cats:
            flagged_issues.append(
                {
                    "invoice_id": str(inv.id),
                    "invoice_number": inv.invoice_number,
                    "customer_id": str(inv.customer_id),
                    "customer_name": cust_name,
                    "outstanding_amount": f"{bal:.2f}",
                    "category": dispute_cats[0],
                    "reason": (
                        f"Open {dispute_cats[0].replace('_', ' ')} blocks routine payment "
                        "reminders. Resolve issue first."
                    ),
                }
            )
            continue

        if has_open_task:
            flags.append("existing_open_task")
        if already_allocated > ZERO:
            flags.append("partially_allocated_other_goal")
        if broken_cnt > 0:
            flags.append("missed_prior_promise")

        on_time = float(prof.on_time_rate) if (prof and prof.on_time_rate is not None) else 0.5
        avg_delay = (
            float(prof.avg_delay_days) if (prof and prof.avg_delay_days is not None) else None
        )
        is_deteriorating = bool(prof and prof.trend_status == "deteriorating")
        has_future_promise = any(
            pm.status in {"confirmed", "pending"}
            and pm.expected_payment_date is not None
            and pm.expected_payment_date >= today
            for pm in in_promises
        )

        # Determine clear business action & explanation (ONLY backed by real records!)
        if any(pm.status == "broken" for pm in in_promises):
            action_type = "follow_up_missed_promise"
            reason = (
                f"Missed {broken_cnt} recent payment promise(s). "
                "Confirm a realistic date before your deadline."
            )
        elif has_future_promise:
            action_type = "confirm_promised_payment"
            pm0 = in_promises[0]
            reason = (
                f"Active payment promise for {pm0.expected_payment_date}. "
                "Send a polite confirmation check-in."
            )
        elif is_overdue and available_bal >= Decimal("50000.00"):
            action_type = "request_partial_payment"
            reason = (
                f"₹{available_bal:.2f} is {dpd} days overdue. "
                "Requesting a partial payment may help meet your deadline."
            )
        elif is_overdue:
            action_type = "schedule_follow_up"
            reason = f"{dpd} days overdue with no open payment issue."
        elif base_expected >= available_bal:
            action_type = "protect_expected_payment"
            reason = "Payment is already expected before your deadline."
        else:
            action_type = "early_settlement_request"
            reason = (
                f"Due {inv.due_date.isoformat()}; requesting partial early payment "
                "could pull cash ahead of your deadline."
            )

        if avg_delay is not None and avg_delay <= 5 and not is_overdue:
            reason += f" Usually pays within {max(0, round(avg_delay))} days of due date."
        elif is_deteriorating:
            reason += " This customer has been taking longer to pay recently."

        # Heuristic ranking score (NOT a recovery probability!)
        amt_norm = min(1.0, math.log1p(float(available_bal)) / 14.0)
        urgency_norm = 1.0 if is_overdue else (0.8 if inv.due_date <= deadline else 0.45)
        rel_norm = max(0.1, min(1.0, on_time))
        effort_pen = (
            0.15 if has_open_task else (0.05 if action_type == "request_partial_payment" else 0.0)
        )
        accel_room = max(ZERO, to_money(available_bal - base_expected))
        accel_norm = min(1.0, float(accel_room / available_bal)) if available_bal > ZERO else 0.0

        if strat == "faster_collection":
            score = (
                (0.30 * amt_norm)
                + (0.40 * urgency_norm)
                + (0.20 * rel_norm)
                + (0.10 * accel_norm)
                - effort_pen
            )
        elif strat == "fewer_customer_contacts":
            score = (
                (0.58 * amt_norm)
                + (0.20 * urgency_norm)
                + (0.15 * rel_norm)
                + (0.07 * accel_norm)
                - effort_pen
            )
        elif strat == "protect_relationships":
            rel_bonus = 0.15 if not has_open_task else -0.20
            rel_bonus -= 0.10 if has_future_promise else 0.0
            score = (0.25 * amt_norm) + (0.20 * urgency_norm) + (0.38 * rel_norm) + rel_bonus
        else:  # balanced
            score = (
                (0.35 * amt_norm)
                + (0.28 * urgency_norm)
                + (0.22 * rel_norm)
                + (0.15 * accel_norm)
                - effort_pen
            )

        # Recommended date strictly <= deadline and >= today
        rec_date = min(deadline, today + timedelta(days=1 if is_overdue else 2))
        customer_totals[inv.customer_id] = to_money(
            customer_totals.get(inv.customer_id, ZERO) + available_bal
        )

        eligible.append(
            {
                "customer_id": inv.customer_id,
                "customer_name": cust_name,
                "invoice_id": inv.id,
                "invoice_number": inv.invoice_number,
                "due_date": inv.due_date,
                "days_overdue": dpd,
                "outstanding_amount": available_bal,
                "baseline_expected_before_deadline": min(available_bal, base_expected),
                "action_type": action_type,
                "ranking_score": round(score, 4),
                "reason_text": reason,
                "recommended_date": max(today, rec_date),
                "restriction_flags": flags,
                "has_future_promise": has_future_promise,
                "reliability_label": (
                    "Consistent payer"
                    if (prof and prof.on_time_rate is not None and prof.on_time_rate >= 0.75)
                    else (
                        "Paying slower recently"
                        if is_deteriorating
                        else (
                            "More history needed"
                            if (prof is None or prof.settled_invoices < 3)
                            else "Mixed history"
                        )
                    )
                ),
            }
        )

    # Strategy-specific ordering (fewer_customer_contacts groups biggest buyers together)
    if strat == "fewer_customer_contacts":
        eligible.sort(
            key=lambda x: (
                -float(customer_totals[x["customer_id"]]),
                -float(x["ranking_score"]),
            )
        )
    else:
        eligible.sort(key=lambda x: (-float(x["ranking_score"]), -float(x["outstanding_amount"])))

    # Greedy constrained allocation up to target_additional (never exceeds eligible balance!)
    remaining_needed = max(ZERO, to_money(target_additional))
    selected: list[dict[str, Any]] = []
    seen_customers: set[UUID] = set()
    total_requested = ZERO
    total_accelerated = ZERO
    promise_dependencies = 0

    # Defect C-1 fix: only NON-baseline incremental acceleration fills the additional gap!
    for item in eligible:
        if remaining_needed <= ZERO:
            break
        cust_id: UUID = item["customer_id"]
        if (
            max_customer_contacts is not None
            and cust_id not in seen_customers
            and len(seen_customers) >= max_customer_contacts
        ):
            continue

        avail: Decimal = item["outstanding_amount"]
        base_exp: Decimal = item["baseline_expected_before_deadline"]
        accel_available = max(ZERO, to_money(avail - base_exp))

        # Skip invoices already fully expected before the deadline when looking for
        # ADDITIONAL funding (prevents double-counting baseline receipts as new cash!)
        if accel_available <= ZERO:
            continue

        # Respect partial payment suggestion in faster_collection strategy
        if strat == "faster_collection" and item["action_type"] == "request_partial_payment":
            cap = min(avail, (avail * Decimal("0.50")).quantize(Decimal("0.01")))
        else:
            cap = avail

        accel_cap = max(ZERO, to_money(cap - base_exp))
        if accel_cap <= ZERO:
            # Cap alone wouldn't beat baseline expectation; request full needed slice
            accel_cap = accel_available
            cap = avail

        # Request enough to generate min(accel_cap, remaining_needed) of NEW funding
        req_accel = min(accel_cap, remaining_needed)
        req_amt = min(cap, to_money(base_exp + req_accel))
        req_amt = to_money(req_amt)
        if req_amt <= ZERO:
            continue

        accel = max(ZERO, to_money(req_amt - base_exp))
        remaining_needed = max(ZERO, to_money(remaining_needed - accel))

        seen_customers.add(cust_id)
        total_requested = to_money(total_requested + req_amt)
        total_accelerated = to_money(total_accelerated + accel)
        if item["has_future_promise"]:
            promise_dependencies += 1

        payload_sig = _item_hash(
            {
                "invoice_id": str(item["invoice_id"]),
                "requested_amount": f"{req_amt:.2f}",
                "action_type": item["action_type"],
                "recommended_date": item["recommended_date"].isoformat(),
            }
        )
        selected.append(
            {
                **item,
                "requested_amount": req_amt,
                "potentially_accelerated_amount": accel,
                "payload_sha256": payload_sig,
            }
        )

    uncovered_gap = max(ZERO, to_money(max(ZERO, to_money(target_additional)) - total_accelerated))

    return {
        "strategy": strat,
        "engine_version": PLANNER_ENGINE_VERSION,
        "distinct_customers": len(seen_customers),
        "follow_up_count": len(selected),
        "total_requested": f"{total_requested:.2f}",
        "total_potentially_accelerated": f"{total_accelerated:.2f}",
        "remaining_funding_gap": f"{uncovered_gap:.2f}",
        "promise_dependencies": promise_dependencies,
        "issues_requiring_review": len(flagged_issues),
        "items": selected,
        "flagged_issues": flagged_issues[:20],
        "excluded": excluded[:25],
    }


def _serialize_plan_item(it: CollectionPlanItem, cust_name: str, inv_num: str) -> dict[str, Any]:
    return {
        "id": str(it.id),
        "customer_id": str(it.customer_id),
        "customer_name": cust_name,
        "invoice_id": str(it.invoice_id),
        "invoice_number": inv_num,
        "action_type": it.action_type,
        "outstanding_at_plan": f"{it.outstanding_at_plan:.2f}",
        "requested_amount": f"{it.requested_amount:.2f}",
        "baseline_expected_before_deadline": f"{it.baseline_expected_before_deadline:.2f}",
        "potentially_accelerated_amount": f"{it.potentially_accelerated_amount:.2f}",
        "recommended_date": it.recommended_date.isoformat(),
        "ranking_score": it.ranking_score,
        "reason_text": it.reason_text,
        "restriction_flags": it.restriction_flags_json,
        "status": it.status,
        "linked_task_id": str(it.linked_task_id) if it.linked_task_id else None,
        "payload_sha256": it.payload_sha256,
    }


def compute_goal_status(
    *,
    goal: CollectionGoal,
    funding: dict[str, Any],
    verified_received: Decimal,
    active_promised: Decimal,
    today: date,
) -> str:
    if goal.status in {"cancelled", "draft"}:
        return goal.status
    target_add_raw = funding.get("additional_cash_required")
    if target_add_raw is not None:
        needed = to_money(Decimal(str(target_add_raw)))
        if needed == ZERO:
            # Projected to be covered by estimated receipts is NOT achieved/verified funding!
            total_req = to_money(
                Decimal(str(funding.get("total_required_funds", goal.target_amount)))
            )
            elig_cash = to_money(Decimal(str(funding.get("eligible_opening_cash") or ZERO)))
            if elig_cash + verified_received >= total_req or verified_received >= to_money(
                goal.target_amount
            ):
                return "achieved"
            return "projected_covered"
        if verified_received >= needed:
            return "achieved"
        if goal.deadline < today:
            return "expired"
        if verified_received > ZERO:
            return "partially_funded"
        if active_promised >= needed:
            return "on_track"
        return "plan_required"
    if goal.deadline < today:
        return "expired"
    return "active"


def _sum_other_goals_reserved_cash(
    db: Session, *, organization_id: UUID, exclude_goal_id: UUID | None
) -> Decimal:
    """Return total reserved_cash held by other active goals to prevent double-counting."""
    stmt = select(func.coalesce(func.sum(CollectionGoal.reserved_cash), ZERO)).where(
        CollectionGoal.organization_id == organization_id,
        CollectionGoal.status.notin_(["cancelled", "achieved", "expired"]),
    )
    if exclude_goal_id is not None:
        stmt = stmt.where(CollectionGoal.id != exclude_goal_id)
    return to_money(db.execute(stmt).scalar_one() or ZERO)


def _persist_plan_version(
    db: Session,
    *,
    goal: CollectionGoal,
    actor_id: UUID | None,
    strategy: str,
    version: int,
    trigger_type: str,
    reason: str,
    timezone_name: str,
    from_version: int | None = None,
) -> CollectionPlan:
    today = business_today(timezone_name)
    opening_cash = _resolve_goal_opening_cash(db, goal)
    exp_in, other_obls, inv_exp_map, early_sf = _compute_baseline_expected_before_deadline(
        db,
        organization_id=goal.organization_id,
        deadline=goal.deadline,
        opening_cash=opening_cash,
        linked_obligation_id=goal.linked_obligation_id,
        timezone_name=timezone_name,
    )
    other_goals_cash = _sum_other_goals_reserved_cash(
        db, organization_id=goal.organization_id, exclude_goal_id=goal.id
    )
    funding = compute_goal_funding_breakdown(
        target_amount=goal.target_amount,
        opening_cash=opening_cash,
        reserved_cash=goal.reserved_cash,
        minimum_cash_buffer=goal.minimum_cash_buffer,
        existing_expected_receipts=exp_in,
        other_obligations_through_deadline=other_obls,
        other_goals_reserved_cash=other_goals_cash,
    )
    target_add = (
        to_money(Decimal(funding["additional_cash_required"]))
        if funding["additional_cash_required"] is not None
        else to_money(goal.target_amount)
    )
    excluded_ids = {UUID(str(x)) for x in (goal.excluded_customer_ids_json or [])}

    plan_calc = _score_and_build_strategy_items(
        db,
        organization_id=goal.organization_id,
        goal_id=goal.id,
        deadline=goal.deadline,
        strategy=strategy,
        target_additional=target_add,
        excluded_customer_ids=excluded_ids,
        max_customer_contacts=goal.max_customer_contacts,
        inv_expected_map=inv_exp_map,
        timezone_name=timezone_name,
    )

    # Supersede previous current plan
    prev_plans = (
        db.execute(
            select(CollectionPlan).where(
                CollectionPlan.goal_id == goal.id,
                CollectionPlan.organization_id == goal.organization_id,
                CollectionPlan.is_current.is_(True),
            )
        )
        .scalars()
        .all()
    )
    for pp in prev_plans:
        pp.is_current = False
        if pp.status == "proposed":
            pp.status = "superseded"

    plan = CollectionPlan(
        organization_id=goal.organization_id,
        goal_id=goal.id,
        version=version,
        strategy=plan_calc["strategy"],
        status="proposed",
        is_current=True,
        revision_reason=reason,
        created_by_user_id=actor_id,
        expires_at=datetime.now(UTC) + timedelta(days=3),
        snapshot_json={
            "engine_version": PLANNER_ENGINE_VERSION,
            "as_of_date": today.isoformat(),
            "early_shortfall_before_deadline": early_sf,
            "funding_breakdown": funding,
            "distinct_customers": plan_calc["distinct_customers"],
            "follow_up_count": plan_calc["follow_up_count"],
            "total_requested": plan_calc["total_requested"],
            "total_potentially_accelerated": plan_calc["total_potentially_accelerated"],
            "remaining_funding_gap": plan_calc["remaining_funding_gap"],
            "promise_dependencies": plan_calc["promise_dependencies"],
            "issues_requiring_review": plan_calc["issues_requiring_review"],
            "flagged_issues": plan_calc["flagged_issues"],
            "excluded": plan_calc["excluded"],
        },
    )
    db.add(plan)
    db.flush()

    for it in plan_calc["items"]:
        db.add(
            CollectionPlanItem(
                organization_id=goal.organization_id,
                plan_id=plan.id,
                customer_id=it["customer_id"],
                invoice_id=it["invoice_id"],
                action_type=it["action_type"],
                outstanding_at_plan=it["outstanding_amount"],
                requested_amount=it["requested_amount"],
                baseline_expected_before_deadline=it["baseline_expected_before_deadline"],
                potentially_accelerated_amount=it["potentially_accelerated_amount"],
                recommended_date=it["recommended_date"],
                ranking_score=it["ranking_score"],
                reason_text=it["reason_text"],
                restriction_flags_json=it["restriction_flags"],
                status="proposed",
                payload_sha256=it["payload_sha256"],
            )
        )

    db.add(
        CollectionPlanRevision(
            organization_id=goal.organization_id,
            goal_id=goal.id,
            from_version=from_version,
            to_version=version,
            trigger_type=trigger_type,
            reason=reason,
            summary_json={
                "strategy": plan.strategy,
                "total_requested": plan_calc["total_requested"],
                "remaining_funding_gap": plan_calc["remaining_funding_gap"],
            },
            created_by_user_id=actor_id,
        )
    )
    goal.active_version = version
    goal.strategy = plan.strategy
    return plan


def create_collection_goal(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    name: str,
    purpose: str,
    target_amount: Decimal,
    deadline: date,
    opening_cash_source: str = "organization",
    opening_cash_override: Decimal | None = None,
    reserved_cash: Decimal = ZERO,
    minimum_cash_buffer: Decimal = ZERO,
    linked_obligation_id: UUID | None = None,
    strategy: str = "balanced",
    excluded_customer_ids: list[UUID] | None = None,
    max_customer_contacts: int | None = None,
    notes: str | None = None,
    timezone_name: str = "Asia/Kolkata",
    request_id: str | None = None,
) -> dict[str, Any]:
    amt = to_money(target_amount)
    if amt <= ZERO:
        raise CollectIQError("Goal target amount must be greater than zero.", status_code=422)
    today = business_today(timezone_name)
    if deadline < today:
        raise CollectIQError("Goal deadline cannot be in the past.", status_code=422)
    strat = strategy if strategy in VALID_STRATEGIES else "balanced"
    purp = purpose if purpose in VALID_PURPOSES else "custom"

    if linked_obligation_id is not None:
        obl = db.execute(
            select(CashflowObligation.id).where(
                CashflowObligation.id == linked_obligation_id,
                CashflowObligation.organization_id == organization_id,
            )
        ).scalar_one_or_none()
        if obl is None:
            raise NotFoundError("Linked upcoming expense not found in this workspace.")

    valid_excluded: list[str] = []
    if excluded_customer_ids:
        found = {
            row[0]
            for row in db.execute(
                select(Customer.id).where(
                    Customer.organization_id == organization_id,
                    Customer.id.in_(excluded_customer_ids),
                )
            ).all()
        }
        valid_excluded = [str(cid) for cid in excluded_customer_ids if cid in found]

    goal = CollectionGoal(
        organization_id=organization_id,
        created_by_user_id=actor_id,
        name=name.strip(),
        purpose=purp,
        target_amount=amt,
        currency="INR",
        deadline=deadline,
        opening_cash_source=opening_cash_source,
        opening_cash_override=(
            to_money(opening_cash_override) if opening_cash_override is not None else None
        ),
        reserved_cash=to_money(reserved_cash),
        minimum_cash_buffer=to_money(minimum_cash_buffer),
        linked_obligation_id=linked_obligation_id,
        strategy=strat,
        excluded_customer_ids_json=valid_excluded,
        max_customer_contacts=max_customer_contacts,
        notes=notes,
        status="active",
        active_version=1,
    )
    db.add(goal)
    db.flush()

    _persist_plan_version(
        db,
        goal=goal,
        actor_id=actor_id,
        strategy=strat,
        version=1,
        trigger_type="initial_plan",
        reason="Initial collection plan generated for goal.",
        timezone_name=timezone_name,
    )

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="collection_goal.created",
        entity_type="collection_goal",
        entity_id=goal.id,
        request_id=request_id,
        after_summary={"name": goal.name, "target_amount": f"{amt:.2f}", "strategy": strat},
    )
    db.commit()
    return get_goal_detail(
        db, organization_id=organization_id, goal_id=goal.id, timezone_name=timezone_name
    )


def get_goal_detail(
    db: Session,
    *,
    organization_id: UUID,
    goal_id: UUID,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    today = business_today(timezone_name)
    goal = db.execute(
        select(CollectionGoal).where(
            CollectionGoal.id == goal_id,
            CollectionGoal.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if goal is None:
        raise NotFoundError("Collection goal not found.")

    plan = db.execute(
        select(CollectionPlan)
        .where(
            CollectionPlan.goal_id == goal.id,
            CollectionPlan.organization_id == organization_id,
            CollectionPlan.is_current.is_(True),
        )
        .order_by(CollectionPlan.version.desc())
        .limit(1)
    ).scalar_one_or_none()

    items_out: list[dict[str, Any]] = []
    if plan is not None:
        i_rows = db.execute(
            select(CollectionPlanItem, Customer.display_name, Invoice.invoice_number)
            .join(Customer, Customer.id == CollectionPlanItem.customer_id)
            .join(Invoice, Invoice.id == CollectionPlanItem.invoice_id)
            .where(
                CollectionPlanItem.plan_id == plan.id,
                CollectionPlanItem.organization_id == organization_id,
            )
            .order_by(CollectionPlanItem.ranking_score.desc())
        ).all()
        items_out = [_serialize_plan_item(it, cn, inum) for it, cn, inum in i_rows]

    allocs = (
        db.execute(
            select(CollectionGoalAllocation).where(
                CollectionGoalAllocation.goal_id == goal.id,
                CollectionGoalAllocation.organization_id == organization_id,
                CollectionGoalAllocation.status == "active",
            )
        )
        .scalars()
        .all()
    )
    verified_received = sum((to_money(a.verified_received_amount) for a in allocs), ZERO)
    allocated_total = sum((to_money(a.allocated_amount) for a in allocs), ZERO)

    # Sum active confirmed future promises (never counted as received!)
    planned_inv_ids = {UUID(i["invoice_id"]) for i in items_out}
    active_promised = ZERO
    if planned_inv_ids:
        for pm_amt in (
            db.execute(
                select(PaymentCommitment.promised_amount).where(
                    PaymentCommitment.organization_id == organization_id,
                    PaymentCommitment.invoice_id.in_(planned_inv_ids),
                    PaymentCommitment.status.in_(["confirmed", "pending"]),
                    PaymentCommitment.promised_amount.is_not(None),
                )
            )
            .scalars()
            .all()
        ):
            active_promised = to_money(active_promised + to_money(pm_amt or ZERO))

    funding = (plan.snapshot_json or {}).get("funding_breakdown", {}) if plan else {}
    computed_status = compute_goal_status(
        goal=goal,
        funding=funding,
        verified_received=verified_received,
        active_promised=active_promised,
        today=today,
    )

    revisions = (
        db.execute(
            select(CollectionPlanRevision)
            .where(
                CollectionPlanRevision.goal_id == goal.id,
                CollectionPlanRevision.organization_id == organization_id,
            )
            .order_by(CollectionPlanRevision.created_at.desc())
            .limit(10)
        )
        .scalars()
        .all()
    )

    return {
        "id": str(goal.id),
        "name": goal.name,
        "purpose": goal.purpose,
        "target_amount": f"{goal.target_amount:.2f}",
        "currency": goal.currency,
        "deadline": goal.deadline.isoformat(),
        "opening_cash_source": goal.opening_cash_source,
        "reserved_cash": f"{goal.reserved_cash:.2f}",
        "minimum_cash_buffer": f"{goal.minimum_cash_buffer:.2f}",
        "linked_obligation_id": str(goal.linked_obligation_id)
        if goal.linked_obligation_id
        else None,
        "strategy": goal.strategy,
        "status": computed_status,
        "active_version": goal.active_version,
        "notes": goal.notes,
        "progress": {
            "verified_received": f"{verified_received:.2f}",
            "allocated_amount": f"{allocated_total:.2f}",
            "active_promised": f"{active_promised:.2f}",
            "promised_is_not_received_note": (
                "Promises indicate expected customer intent — only verified payments count "
                "toward achieving a goal."
            ),
        },
        "current_plan": {
            "id": str(plan.id),
            "version": plan.version,
            "strategy": plan.strategy,
            "status": plan.status,
            "revision_reason": plan.revision_reason,
            "expires_at": plan.expires_at.isoformat() if plan.expires_at else None,
            "snapshot": plan.snapshot_json,
            "items": items_out,
        }
        if plan
        else None,
        "revisions": [
            {
                "id": str(r.id),
                "from_version": r.from_version,
                "to_version": r.to_version,
                "trigger_type": r.trigger_type,
                "reason": r.reason,
                "summary": r.summary_json,
                "created_at": r.created_at.isoformat(),
            }
            for r in revisions
        ],
    }


def list_collection_goals(
    db: Session, *, organization_id: UUID, timezone_name: str = "Asia/Kolkata"
) -> list[dict[str, Any]]:
    goals = (
        db.execute(
            select(CollectionGoal)
            .where(CollectionGoal.organization_id == organization_id)
            .order_by(CollectionGoal.deadline.asc(), CollectionGoal.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [
        get_goal_detail(
            db, organization_id=organization_id, goal_id=g.id, timezone_name=timezone_name
        )
        for g in goals
    ]


def compare_strategies_for_goal(
    db: Session,
    *,
    organization_id: UUID,
    goal_id: UUID,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Read-only side-by-side comparison across all 4 strategies (never mutates ledger)."""
    goal = db.execute(
        select(CollectionGoal).where(
            CollectionGoal.id == goal_id,
            CollectionGoal.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if goal is None:
        raise NotFoundError("Collection goal not found.")

    opening_cash = _resolve_goal_opening_cash(db, goal)
    exp_in, other_obls, inv_exp_map, _ = _compute_baseline_expected_before_deadline(
        db,
        organization_id=organization_id,
        deadline=goal.deadline,
        opening_cash=opening_cash,
        linked_obligation_id=goal.linked_obligation_id,
        timezone_name=timezone_name,
    )
    other_goals_cash = _sum_other_goals_reserved_cash(
        db, organization_id=goal.organization_id, exclude_goal_id=goal.id
    )
    funding = compute_goal_funding_breakdown(
        target_amount=goal.target_amount,
        opening_cash=opening_cash,
        reserved_cash=goal.reserved_cash,
        minimum_cash_buffer=goal.minimum_cash_buffer,
        existing_expected_receipts=exp_in,
        other_obligations_through_deadline=other_obls,
        other_goals_reserved_cash=other_goals_cash,
    )
    target_add = (
        to_money(Decimal(funding["additional_cash_required"]))
        if funding["additional_cash_required"] is not None
        else to_money(goal.target_amount)
    )
    excluded_ids = {UUID(str(x)) for x in (goal.excluded_customer_ids_json or [])}

    comparisons: list[dict[str, Any]] = []
    for strat in VALID_STRATEGIES:
        res = _score_and_build_strategy_items(
            db,
            organization_id=organization_id,
            goal_id=goal.id,
            deadline=goal.deadline,
            strategy=strat,
            target_additional=target_add,
            excluded_customer_ids=excluded_ids,
            max_customer_contacts=goal.max_customer_contacts,
            inv_expected_map=inv_exp_map,
            timezone_name=timezone_name,
        )
        comparisons.append(
            {
                "strategy": strat,
                "distinct_customers": res["distinct_customers"],
                "follow_up_count": res["follow_up_count"],
                "total_requested": res["total_requested"],
                "total_potentially_accelerated": res["total_potentially_accelerated"],
                "remaining_funding_gap": res["remaining_funding_gap"],
                "promise_dependencies": res["promise_dependencies"],
                "issues_requiring_review": res["issues_requiring_review"],
            }
        )
    return {
        "goal_id": str(goal.id),
        "additional_cash_required": funding["additional_cash_required"],
        "strategies": comparisons,
    }


def replan_goal(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    goal_id: UUID,
    strategy: str | None = None,
    trigger_type: str = "manual_replan",
    reason: str = "Recalculated based on updated invoices, promises, or strategy.",
    new_deadline: date | None = None,
    add_excluded_customer_id: UUID | None = None,
    timezone_name: str = "Asia/Kolkata",
    request_id: str | None = None,
) -> dict[str, Any]:
    goal = db.execute(
        select(CollectionGoal)
        .where(
            CollectionGoal.id == goal_id,
            CollectionGoal.organization_id == organization_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if goal is None:
        raise NotFoundError("Collection goal not found.")

    if new_deadline is not None:
        if new_deadline < business_today(timezone_name):
            raise CollectIQError("Deadline cannot be in the past.", status_code=422)
        goal.deadline = new_deadline
    if add_excluded_customer_id is not None:
        cur = set(goal.excluded_customer_ids_json or [])
        cur.add(str(add_excluded_customer_id))
        goal.excluded_customer_ids_json = sorted(cur)

    old_version = goal.active_version
    next_strategy = strategy if (strategy in VALID_STRATEGIES) else goal.strategy
    _persist_plan_version(
        db,
        goal=goal,
        actor_id=actor_id,
        strategy=next_strategy,
        version=old_version + 1,
        trigger_type=trigger_type,
        reason=reason,
        timezone_name=timezone_name,
        from_version=old_version,
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="collection_plan.replanned",
        entity_type="collection_goal",
        entity_id=goal.id,
        request_id=request_id,
        after_summary={
            "from_version": old_version,
            "to_version": old_version + 1,
            "reason": reason,
        },
    )
    db.commit()
    return get_goal_detail(
        db, organization_id=organization_id, goal_id=goal.id, timezone_name=timezone_name
    )


def approve_plan_items(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    goal_id: UUID,
    item_ids: list[UUID],
    adjusted_amounts: dict[str, Decimal] | None = None,
    timezone_name: str = "Asia/Kolkata",
    request_id: str | None = None,
) -> dict[str, Any]:
    """Approve selected plan items transactionally with live revalidation & idempotency."""
    goal = db.execute(
        select(CollectionGoal)
        .where(CollectionGoal.id == goal_id, CollectionGoal.organization_id == organization_id)
        .with_for_update()
    ).scalar_one_or_none()
    if goal is None:
        raise NotFoundError("Collection goal not found.")

    plan = db.execute(
        select(CollectionPlan).where(
            CollectionPlan.goal_id == goal.id,
            CollectionPlan.organization_id == organization_id,
            CollectionPlan.is_current.is_(True),
        )
    ).scalar_one_or_none()
    if plan is None:
        raise NotFoundError("No active plan found for this goal.")
    if plan.expires_at is not None:
        exp = plan.expires_at if plan.expires_at.tzinfo else plan.expires_at.replace(tzinfo=UTC)
        if datetime.now(UTC) >= exp:
            plan.status = "expired"
            db.commit()
            raise ConflictError("This plan snapshot has expired. Replan before approving.")

    items = (
        db.execute(
            select(CollectionPlanItem)
            .where(
                CollectionPlanItem.plan_id == plan.id,
                CollectionPlanItem.organization_id == organization_id,
                CollectionPlanItem.id.in_(item_ids),
            )
            .with_for_update()
        )
        .scalars()
        .all()
    )
    if not items:
        raise NotFoundError("No matching plan items found.")

    created_tasks = 0
    skipped_duplicates = 0
    invalidated: list[str] = []
    overrides = adjusted_amounts or {}

    for it in items:
        if it.status == "approved":
            skipped_duplicates += 1
            continue

        # Live revalidation of invoice balance, disputes, and consent
        inv = db.execute(
            select(Invoice).where(
                Invoice.id == it.invoice_id,
                Invoice.organization_id == organization_id,
            )
        ).scalar_one_or_none()
        if (
            inv is None
            or inv.outstanding_amount <= ZERO
            or inv.status in TERMINAL_INACTIVE_STATUSES
        ):
            it.status = "invalidated"
            invalidated.append(str(it.id))
            continue

        has_dispute = (
            db.execute(
                select(Dispute.id).where(
                    Dispute.organization_id == organization_id,
                    Dispute.invoice_id == inv.id,
                    Dispute.status.in_(["open", "under_investigation", "waiting_for_customer"]),
                )
            ).scalar_one_or_none()
            is not None
        )
        if has_dispute:
            it.status = "invalidated"
            invalidated.append(str(it.id))
            continue

        opted_out = (
            db.execute(
                select(CommunicationConsent.id).where(
                    CommunicationConsent.organization_id == organization_id,
                    CommunicationConsent.customer_id == it.customer_id,
                    CommunicationConsent.status.in_(["opted_out", "revoked", "denied"]),
                )
            ).scalar_one_or_none()
            is not None
        )
        if opted_out:
            it.status = "invalidated"
            invalidated.append(str(it.id))
            continue

        req_amt = to_money(overrides.get(str(it.id), it.requested_amount))
        req_amt = min(req_amt, to_money(inv.outstanding_amount))
        it.requested_amount = req_amt

        # Idempotent CollectionTask creation
        existing_task = db.execute(
            select(CollectionTask.id).where(
                CollectionTask.organization_id == organization_id,
                CollectionTask.invoice_id == it.invoice_id,
                CollectionTask.task_type == it.action_type,
                CollectionTask.status == "open",
            )
        ).scalar_one_or_none()
        if existing_task is not None:
            it.linked_task_id = existing_task
            it.status = "approved"
            skipped_duplicates += 1
        else:
            task = CollectionTask(
                organization_id=organization_id,
                customer_id=it.customer_id,
                invoice_id=it.invoice_id,
                task_type=it.action_type,
                title=f"Goal follow-up: {goal.name} ({inv.invoice_number})"[:200],
                description=(
                    f"Requested ₹{req_amt:.2f} by {it.recommended_date.isoformat()}. "
                    f"{it.reason_text}"
                )[:1000],
                scheduled_for=it.recommended_date,
                priority="high"
                if it.action_type in {"follow_up_missed_promise", "request_partial_payment"}
                else "medium",
                status="open",
            )
            db.add(task)
            db.flush()
            it.linked_task_id = task.id
            it.status = "approved"
            created_tasks += 1

        # Upsert goal allocation atomically (prevents cross-goal double-counting!)
        alloc = db.execute(
            select(CollectionGoalAllocation).where(
                CollectionGoalAllocation.goal_id == goal.id,
                CollectionGoalAllocation.invoice_id == it.invoice_id,
            )
        ).scalar_one_or_none()
        if alloc is None:
            db.add(
                CollectionGoalAllocation(
                    organization_id=organization_id,
                    goal_id=goal.id,
                    customer_id=it.customer_id,
                    invoice_id=it.invoice_id,
                    allocated_amount=req_amt,
                    verified_received_amount=ZERO,
                    status="active",
                )
            )
        else:
            alloc.allocated_amount = req_amt
            alloc.status = "active"

    if created_tasks > 0 or skipped_duplicates > 0:
        plan.status = "approved"

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="collection_plan.approved",
        entity_type="collection_goal",
        entity_id=goal.id,
        request_id=request_id,
        after_summary={
            "plan_version": plan.version,
            "created_tasks": created_tasks,
            "skipped_duplicates": skipped_duplicates,
            "invalidated_count": len(invalidated),
        },
    )
    db.commit()
    return {
        "goal_id": str(goal.id),
        "plan_version": plan.version,
        "created_tasks": created_tasks,
        "skipped_duplicates": skipped_duplicates,
        "invalidated_item_ids": invalidated,
        "detail": get_goal_detail(
            db, organization_id=organization_id, goal_id=goal.id, timezone_name=timezone_name
        ),
    }


def cancel_goal(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    goal_id: UUID,
    request_id: str | None = None,
) -> dict[str, Any]:
    goal = db.execute(
        select(CollectionGoal).where(
            CollectionGoal.id == goal_id, CollectionGoal.organization_id == organization_id
        )
    ).scalar_one_or_none()
    if goal is None:
        raise NotFoundError("Collection goal not found.")
    goal.status = "cancelled"
    for alloc in (
        db.execute(
            select(CollectionGoalAllocation).where(
                CollectionGoalAllocation.goal_id == goal.id,
                CollectionGoalAllocation.organization_id == organization_id,
            )
        )
        .scalars()
        .all()
    ):
        alloc.status = "released"
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="collection_goal.cancelled",
        entity_type="collection_goal",
        entity_id=goal.id,
        request_id=request_id,
    )
    db.commit()
    return {"id": str(goal.id), "status": "cancelled"}
