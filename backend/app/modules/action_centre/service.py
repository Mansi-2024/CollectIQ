"""Intelligent Action Centre — unified, deduplicated operational queue across all engines.

Aggregates actionable signals from:
- Disputes requiring review (suppresses duplicate reminder recommendations for same invoice!)
- Pending human approvals
- Broken / past-due commitments
- Projected CashIQ cash shortages
- CustomerIQ deteriorating behaviour drift alerts
- PredictIQ high-risk undisputed invoices
- Open scheduled collection tasks
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent_recovery import (
    ApprovalRequest,
    CollectionTask,
    Dispute,
    PaymentCommitment,
)
from app.models.enums import InvoiceStatus
from app.models.intelligence import ModelVersion, RiskPrediction
from app.models.receivables import Customer, Invoice
from app.modules.customeriq.service import list_drift_alerts
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES
from app.modules.rescue.service import generate_cash_rescue_plan
from app.services.audit import record_audit_log

PRIORITY_WEIGHT = {"critical": 4, "high": 3, "medium": 2, "low": 1}


def list_unified_actions(
    db: Session,
    *,
    organization_id: UUID,
    category: str | None = None,
    priority: str | None = None,
    search: str | None = None,
    opening_cash_hint: str | None = None,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    today = business_today(timezone_name)
    items: list[dict[str, Any]] = []
    seen_invoice_actions: set[str] = set()
    disputed_invoice_ids: set[UUID] = set()

    # 1. Disputes (highest precedence — suppresses contradictory reminder proposals!)
    dispute_rows = db.execute(
        select(Dispute, Customer.display_name, Invoice.invoice_number, Invoice.outstanding_amount)
        .join(Customer, Customer.id == Dispute.customer_id)
        .outerjoin(Invoice, Invoice.id == Dispute.invoice_id)
        .where(
            Dispute.organization_id == organization_id,
            Dispute.status.in_(["open", "under_investigation", "waiting_for_customer"]),
        )
    ).all()
    for d, cname, inum, inv_bal in dispute_rows:
        if d.invoice_id is not None:
            disputed_invoice_ids.add(d.invoice_id)
            seen_invoice_actions.add(str(d.invoice_id))
        amt = d.disputed_amount if d.disputed_amount is not None else inv_bal
        items.append(
            {
                "id": f"dispute:{d.id}",
                "action_type": "dispute_review",
                "source_engine": "Disputes",
                "priority": "high" if d.priority in {"high", "medium"} else "medium",
                "customer_id": str(d.customer_id),
                "customer_name": cname,
                "invoice_id": str(d.invoice_id) if d.invoice_id else None,
                "invoice_number": inum,
                "amount": f"{to_money(amt):.2f}" if amt is not None else "0.00",
                "reason": f"Open dispute ({d.category.replace('_', ' ')}): {d.description[:120]}",
                "recommended_next_step": "Investigate & resolve dispute; routine reminders paused.",
                "due_date": today.isoformat(),
                "status": d.status,
                "requires_approval": False,
                "target_route": "/disputes",
            }
        )

    # 2. Pending Human Approvals
    appr_rows = db.execute(
        select(ApprovalRequest, Customer.display_name, Invoice.invoice_number)
        .outerjoin(Customer, Customer.id == ApprovalRequest.customer_id)
        .outerjoin(Invoice, Invoice.id == ApprovalRequest.invoice_id)
        .where(
            ApprovalRequest.organization_id == organization_id,
            ApprovalRequest.status == "pending",
        )
    ).all()
    for a, cname, inum in appr_rows:
        items.append(
            {
                "id": f"approval:{a.id}",
                "action_type": "approval_review",
                "source_engine": "AgentIQ",
                "priority": "critical" if a.risk_level == "high" else "high",
                "customer_id": str(a.customer_id) if a.customer_id else None,
                "customer_name": cname or "Organization",
                "invoice_id": str(a.invoice_id) if a.invoice_id else None,
                "invoice_number": inum,
                "amount": "0.00",
                "reason": a.explanation,
                "recommended_next_step": (
                    f"Review and approve/reject {a.action_type.replace('_', ' ')}."
                ),
                "due_date": a.created_at.date().isoformat(),
                "status": "pending",
                "requires_approval": True,
                "target_route": "/approvals",
            }
        )

    # 3. Broken Commitments
    promise_rows = db.execute(
        select(PaymentCommitment, Customer.display_name, Invoice.invoice_number)
        .join(Customer, Customer.id == PaymentCommitment.customer_id)
        .outerjoin(Invoice, Invoice.id == PaymentCommitment.invoice_id)
        .where(
            PaymentCommitment.organization_id == organization_id,
            PaymentCommitment.status.in_(["broken", "confirmed", "pending"]),
        )
    ).all()
    for p, cname, inum in promise_rows:
        is_past_due = (
            p.status in {"confirmed", "pending"}
            and p.expected_payment_date is not None
            and p.expected_payment_date < today
        )
        if p.status != "broken" and not is_past_due:
            continue
        if p.invoice_id is not None:
            seen_invoice_actions.add(str(p.invoice_id))
        items.append(
            {
                "id": f"promise:{p.id}",
                "action_type": "broken_promise",
                "source_engine": "Promises",
                "priority": "high",
                "customer_id": str(p.customer_id),
                "customer_name": cname,
                "invoice_id": str(p.invoice_id) if p.invoice_id else None,
                "invoice_number": inum,
                "amount": f"{to_money(p.promised_amount or ZERO):.2f}",
                "reason": (
                    f"Commitment due {p.expected_payment_date or 'earlier'} was not fulfilled."
                ),
                "recommended_next_step": "Follow up with buyer for revised payment date.",
                "due_date": (p.expected_payment_date or today).isoformat(),
                "status": "broken",
                "requires_approval": True,
                "target_route": "/promises",
            }
        )

    # 4. Open Scheduled Collection Tasks
    task_rows = db.execute(
        select(CollectionTask, Customer.display_name, Invoice.invoice_number)
        .join(Customer, Customer.id == CollectionTask.customer_id)
        .outerjoin(Invoice, Invoice.id == CollectionTask.invoice_id)
        .where(
            CollectionTask.organization_id == organization_id,
            CollectionTask.status == "open",
        )
    ).all()
    for t, cname, inum in task_rows:
        if t.invoice_id is not None:
            seen_invoice_actions.add(str(t.invoice_id))
        items.append(
            {
                "id": f"task:{t.id}",
                "raw_task_id": str(t.id),
                "action_type": "open_task",
                "source_engine": "RecoverIQ",
                "priority": t.priority if t.priority in PRIORITY_WEIGHT else "medium",
                "customer_id": str(t.customer_id),
                "customer_name": cname,
                "invoice_id": str(t.invoice_id) if t.invoice_id else None,
                "invoice_number": inum,
                "amount": "0.00",
                "reason": t.title,
                "recommended_next_step": t.description or "Complete scheduled follow-up task.",
                "due_date": (t.scheduled_for or today).isoformat(),
                "status": t.status,
                "requires_approval": False,
                "target_route": "/collections",
            }
        )

    # 5. CustomerIQ Drift Alerts
    for alert in list_drift_alerts(db, organization_id=organization_id)[:10]:
        items.append(
            {
                "id": f"drift:{alert['customer_id']}",
                "action_type": "behaviour_drift",
                "source_engine": "CustomerIQ",
                "priority": "medium",
                "customer_id": alert["customer_id"],
                "customer_name": alert["customer_name"],
                "invoice_id": None,
                "invoice_number": None,
                "amount": alert["outstanding_balance"],
                "reason": alert["explanation"],
                "recommended_next_step": alert["recommended_action"],
                "due_date": today.isoformat(),
                "status": "open",
                "requires_approval": False,
                "target_route": f"/customers?customer={alert['customer_id']}",
            }
        )

    # 6. PredictIQ High-Risk Undisputed Invoices (deduplicated against disputes/promises/tasks!)
    active_model = db.execute(
        select(ModelVersion)
        .where(
            ModelVersion.organization_id == organization_id,
            ModelVersion.is_active.is_(True),
        )
        .limit(1)
    ).scalar_one_or_none()
    if active_model is not None:
        pred_rows = db.execute(
            select(RiskPrediction, Invoice, Customer.display_name)
            .join(Invoice, Invoice.id == RiskPrediction.invoice_id)
            .join(Customer, Customer.id == Invoice.customer_id)
            .where(
                RiskPrediction.organization_id == organization_id,
                RiskPrediction.model_version_id == active_model.id,
                RiskPrediction.risk_tier == "high",
                Invoice.outstanding_amount > ZERO,
                Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
            )
            .order_by(RiskPrediction.late_probability.desc())
            .limit(15)
        ).all()
        for rp, inv, cname in pred_rows:
            if inv.id in disputed_invoice_ids or str(inv.id) in seen_invoice_actions:
                continue
            seen_invoice_actions.add(str(inv.id))
            items.append(
                {
                    "id": f"risk:{inv.id}",
                    "action_type": "high_risk_invoice",
                    "source_engine": "PredictIQ",
                    "priority": "high" if rp.late_probability >= 0.85 else "medium",
                    "customer_id": str(inv.customer_id),
                    "customer_name": cname,
                    "invoice_id": str(inv.id),
                    "invoice_number": inv.invoice_number,
                    "amount": f"{to_money(inv.outstanding_amount):.2f}",
                    "reason": (
                        f"Calibrated late risk {(rp.late_probability * 100):.1f}% "
                        f"(exp. +{rp.expected_delay_days:.0f}d)."
                    ),
                    "recommended_next_step": "Review in Cash Rescue Planner or schedule outreach.",
                    "due_date": inv.due_date.isoformat(),
                    "status": "open",
                    "requires_approval": True,
                    "target_route": f"/invoices?invoice={inv.id}",
                }
            )

    # 7. CashIQ Shortfall Indicator (uses exact shared opening_cash; skips if unknown)
    from decimal import Decimal

    resolved_opening: Decimal | None = (
        to_money(Decimal(opening_cash_hint))
        if opening_cash_hint is not None and opening_cash_hint.strip() != ""
        else None
    )
    rescue = generate_cash_rescue_plan(
        db,
        organization_id=organization_id,
        opening_cash=resolved_opening,
        horizon_weeks=8,
        max_actions=1,
        timezone_name=timezone_name,
    )
    if rescue["shortfalls"]:
        from app.modules.finance.cashflow_math import format_display_date, format_inr

        sf = rescue["shortfalls"][0]
        first_date_iso = sf.get("first_shortfall_date") or sf["deadline_date"]
        first_amt_str = sf.get("first_shortfall_amount") or sf["shortfall_amount"]
        peak_date_iso = sf.get("peak_shortfall_date") or first_date_iso
        peak_amt_str = sf["shortfall_amount"]
        first_amt = to_money(Decimal(str(first_amt_str)))
        peak_amt = to_money(Decimal(str(peak_amt_str)))
        first_d_lbl = format_display_date(date.fromisoformat(first_date_iso))
        peak_d_lbl = format_display_date(date.fromisoformat(peak_date_iso))
        if peak_date_iso > first_date_iso and peak_amt > first_amt:
            reason_txt = (
                f"You need {format_inr(first_amt)} by {first_d_lbl} to avoid your first cash "
                f"shortage. Projected shortage could reach {format_inr(peak_amt)} by {peak_d_lbl}."
            )
        else:
            reason_txt = (
                f"You need {format_inr(first_amt)} by {first_d_lbl} to cover upcoming expenses."
            )
        target_route = (
            f"/cashiq?tab=planner&target_amount={first_amt:.2f}"
            f"&deadline={first_date_iso}&purpose=cash_shortfall&is_net_gap=true"
        )
        items.append(
            {
                "id": f"shortfall:{sf['week']}",
                "action_type": "cash_shortage",
                "source_engine": "Cash Flow",
                "priority": "critical",
                "customer_id": None,
                "customer_name": "Upcoming cash shortage",
                "invoice_id": None,
                "invoice_number": None,
                "amount": f"{first_amt:.2f}",
                "first_shortfall_amount": f"{first_amt:.2f}",
                "first_shortfall_date": first_date_iso,
                "peak_shortfall_amount": f"{peak_amt:.2f}",
                "peak_shortfall_date": peak_date_iso,
                "period_end_date": sf.get("period_end_date"),
                "reason": reason_txt,
                "recommended_next_step": (
                    "Open Collection Planner to plan targeted follow-ups before the deadline."
                ),
                "due_date": first_date_iso,
                "status": "open",
                "requires_approval": True,
                "target_route": target_route,
            }
        )

    # Filter & sort
    q = (search or "").strip().lower()
    filtered = [
        it
        for it in items
        if (not category or it["action_type"] == category)
        and (not priority or it["priority"] == priority)
        and (
            not q
            or q in str(it["customer_name"]).lower()
            or q in str(it["invoice_number"] or "").lower()
            or q in str(it["reason"]).lower()
        )
    ]
    filtered.sort(
        key=lambda it: (
            -PRIORITY_WEIGHT.get(str(it["priority"]), 1),
            -float(it["amount"] or 0),
            date.fromisoformat(str(it["due_date"])),
        )
    )

    counts_by_type: dict[str, int] = {}
    for it in items:
        action_kind = str(it["action_type"])
        counts_by_type[action_kind] = counts_by_type.get(action_kind, 0) + 1

    return {
        "as_of_date": today.isoformat(),
        "total_actions": len(filtered),
        "counts_by_type": counts_by_type,
        "items": filtered,
    }


def complete_collection_task(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    task_id: UUID,
    completion_notes: str = "",
    request_id: str | None = None,
) -> dict[str, Any]:
    task = db.execute(
        select(CollectionTask).where(
            CollectionTask.id == task_id,
            CollectionTask.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if task is None:
        from app.core.exceptions import NotFoundError

        raise NotFoundError("Collection task not found.")
    task.status = "completed"
    task.completion_notes = completion_notes.strip() or "Completed in Action Centre."
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="collection_task.completed",
        entity_type="collection_task",
        entity_id=task.id,
        request_id=request_id,
        after_summary={"status": "completed"},
    )
    db.commit()
    return {"id": str(task.id), "status": task.status}
