"""Allowlisted, tenant-scoped backend tools for Ask CollectIQ.

Zero arbitrary SQL, Python, shell, or unrestricted HTTP endpoints. Every tool enforces
`organization_id` from trusted server auth context — never from model arguments.
"""

from __future__ import annotations

import time
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.agent_recovery import CollectionTask, Dispute, PaymentCommitment
from app.models.collection_planner import CollectionGoal
from app.models.enums import InvoiceStatus
from app.models.intelligence import CashflowObligation
from app.models.operations import AuditLog
from app.models.phase_e import AssistantToolExecution
from app.models.receivables import Customer, Invoice, Payment
from app.modules.action_centre.service import list_unified_actions
from app.modules.cashiq.service import compute_cashflow_forecast, list_obligations
from app.modules.customeriq.service import list_drift_alerts
from app.modules.disputes.service import get_dispute_detail, list_disputes_paginated
from app.modules.finance.cashflow_math import format_inr
from app.modules.orders.service import (
    calculate_required_advance,
    evaluate_order_assessment,
    get_customer_evidence_snapshot,
)
from app.modules.planner.service import compute_goal_funding_breakdown, list_collection_goals
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES, get_receivables_overview

TOOL_CATALOG_METADATA: dict[str, dict[str, str]] = {
    "get_business_summary": {"level": "read", "source": "overview + cashflow + disputes"},
    "get_outstanding_summary": {"level": "read", "source": "receivables ledger"},
    "get_overdue_summary": {"level": "read", "source": "receivables ledger"},
    "get_today_priorities": {"level": "read", "source": "action centre"},
    "get_recent_activity": {"level": "read", "source": "audit log"},
    "search_customers": {"level": "read", "source": "customers"},
    "get_customer_summary": {"level": "read", "source": "customers + customeriq"},
    "get_customer_payment_behaviour": {"level": "read", "source": "customeriq drift alerts"},
    "get_customer_dispute_summary": {"level": "read", "source": "disputes"},
    "get_customer_exposure": {"level": "read", "source": "check before selling"},
    "search_invoices": {"level": "read", "source": "invoices"},
    "get_invoice_details": {"level": "read", "source": "invoices"},
    "get_overdue_invoices": {"level": "read", "source": "invoices"},
    "get_received_payments": {"level": "read", "source": "payments"},
    "get_payment_commitments": {"level": "read", "source": "payment_commitments"},
    "get_broken_promises": {"level": "read", "source": "payment_commitments"},
    "get_cashflow_forecast": {"level": "read", "source": "cashiq forecast"},
    "get_cash_shortfall": {"level": "read", "source": "cashiq forecast"},
    "get_upcoming_obligations": {"level": "read", "source": "cashflow_obligations"},
    "get_collection_goal_progress": {"level": "read", "source": "collection planner"},
    "preview_collection_goal": {"level": "preview", "source": "collection planner"},
    "get_open_disputes": {"level": "read", "source": "disputes"},
    "get_dispute_details": {"level": "read", "source": "disputes"},
    "assess_proposed_order": {"level": "preview", "source": "check before selling"},
    "calculate_required_advance": {"level": "preview", "source": "check before selling"},
    "explain_financial_term": {"level": "read", "source": "glossary"},
    "explain_current_page": {"level": "read", "source": "navigation help"},
    "propose_collection_goal": {"level": "action_proposal", "source": "collection planner"},
    "propose_collection_task": {"level": "action_proposal", "source": "collection tasks"},
}


def log_tool_execution(
    db: Session,
    *,
    organization_id: UUID,
    user_id: UUID,
    conversation_id: UUID | None,
    tool_name: str,
    args: dict[str, Any],
    summary: dict[str, Any],
    status: str = "executed",
    latency_ms: int = 0,
) -> None:
    meta = TOOL_CATALOG_METADATA.get(tool_name, {"level": "read"})
    # Never log tokens/secrets/raw sensitive fields
    safe_args = {
        k: v
        for k, v in args.items()
        if not any(s in k.lower() for s in ("password", "secret", "token", "key"))
    }
    db.add(
        AssistantToolExecution(
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conversation_id,
            tool_name=tool_name,
            permission_level=meta["level"],
            redacted_args_json=safe_args,
            output_summary_json=summary,
            status=status,
            latency_ms=latency_ms,
        )
    )


def execute_tool(
    db: Session,
    *,
    organization_id: UUID,
    user_id: UUID,
    conversation_id: UUID | None,
    timezone_name: str,
    tool_name: str,
    args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if tool_name not in TOOL_CATALOG_METADATA:
        raise ValueError(f"Tool '{tool_name}' is not in the allowlisted assistant tool catalog.")
    t0 = time.perf_counter()
    safe_args = args or {}
    today = business_today(timezone_name)
    result: dict[str, Any]

    if tool_name in {"get_outstanding_summary", "get_overdue_summary", "get_business_summary"}:
        ov = get_receivables_overview(
            db, organization_id=organization_id, timezone_name=timezone_name
        )
        top_custs = db.execute(
            select(
                Customer.id,
                Customer.display_name,
                func.coalesce(func.sum(Invoice.outstanding_amount), 0).label("bal"),
            )
            .join(Invoice, Invoice.customer_id == Customer.id)
            .where(
                Customer.organization_id == organization_id,
                Invoice.organization_id == organization_id,
                Invoice.outstanding_amount > ZERO,
                Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
            )
            .group_by(Customer.id, Customer.display_name)
            .order_by(func.sum(Invoice.outstanding_amount).desc())
            .limit(5)
        ).all()
        result = {
            "as_of_date": today.isoformat(),
            "total_outstanding": f"{ov.total_outstanding:.2f}",
            "total_overdue": f"{ov.total_overdue:.2f}",
            "open_invoices_count": ov.open_invoices_count,
            "overdue_invoices_count": ov.overdue_invoices_count,
            "aging_reconciled": ov.aging_reconciled,
            "top_customers": [
                {
                    "customer_id": str(cid),
                    "customer_name": cname,
                    "outstanding_amount": f"{to_money(bal):.2f}",
                }
                for cid, cname, bal in top_custs
            ],
        }
        if tool_name == "get_overdue_summary":
            overdue_custs = db.execute(
                select(
                    Customer.id,
                    Customer.display_name,
                    func.coalesce(func.sum(Invoice.outstanding_amount), 0).label("bal"),
                )
                .join(Invoice, Invoice.customer_id == Customer.id)
                .where(
                    Customer.organization_id == organization_id,
                    Invoice.organization_id == organization_id,
                    Invoice.outstanding_amount > ZERO,
                    Invoice.due_date < today,
                    Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
                )
                .group_by(Customer.id, Customer.display_name)
                .order_by(func.sum(Invoice.outstanding_amount).desc())
                .limit(5)
            ).all()
            result.update(
                {
                    "aging_buckets": [
                        {
                            "bucket": b.bucket,
                            "label": b.label,
                            "amount": f"{b.amount:.2f}",
                            "invoice_count": b.invoice_count,
                        }
                        for b in ov.aging_buckets
                    ],
                    "top_overdue_customers": [
                        {
                            "customer_id": str(cid),
                            "customer_name": cname,
                            "overdue_amount": f"{to_money(bal):.2f}",
                        }
                        for cid, cname, bal in overdue_custs
                    ],
                }
            )
        if tool_name == "get_business_summary":
            paid_today = to_money(
                db.execute(
                    select(func.coalesce(func.sum(Payment.amount), 0)).where(
                        Payment.organization_id == organization_id,
                        Payment.status == "recorded",
                        Payment.payment_date == today,
                    )
                ).scalar_one()
            )
            fc = compute_cashflow_forecast(
                db,
                organization_id=organization_id,
                horizon_weeks=4,
                scenario="expected",
                timezone_name=timezone_name,
            )
            actions = list_unified_actions(
                db, organization_id=organization_id, timezone_name=timezone_name
            )
            disp_sum = list_disputes_paginated(
                db, organization_id=organization_id, timezone_name=timezone_name, limit=5
            )["summary"]
            result.update(
                {
                    "payments_received_today": f"{paid_today:.2f}",
                    "expected_this_week": fc["weekly_forecast"][0]["expected_inflow"]
                    if fc["weekly_forecast"]
                    else "0.00",
                    "open_disputes_count": disp_sum["open_issues_count"],
                    "amount_under_dispute": disp_sum["amount_under_dispute"],
                    "top_priorities": actions["items"][:5],
                }
            )

    elif tool_name == "get_today_priorities":
        acts = list_unified_actions(
            db, organization_id=organization_id, timezone_name=timezone_name
        )
        result = {"as_of_date": today.isoformat(), "items": acts["items"][:5]}

    elif tool_name == "get_recent_activity":
        logs = (
            db.execute(
                select(AuditLog)
                .where(AuditLog.organization_id == organization_id)
                .order_by(AuditLog.created_at.desc())
                .limit(10)
            )
            .scalars()
            .all()
        )
        result = {
            "items": [{"action": lg.action, "created_at": lg.created_at.isoformat()} for lg in logs]
        }

    elif tool_name == "search_customers":
        q = str(safe_args.get("query") or "").strip().lower()
        rows = (
            db.execute(
                select(Customer)
                .where(Customer.organization_id == organization_id)
                .order_by(Customer.display_name.asc())
                .limit(50)
            )
            .scalars()
            .all()
        )
        matched = [
            {
                "id": str(c.id),
                "display_name": c.display_name,
                "credit_terms_days": c.credit_terms_days,
            }
            for c in rows
            if not q or q in c.display_name.lower()
        ]
        result = {"customers": matched[:10]}

    elif tool_name in {"get_customer_summary", "get_customer_exposure"}:
        cid = UUID(str(safe_args["customer_id"]))
        result = get_customer_evidence_snapshot(
            db, organization_id=organization_id, customer_id=cid, timezone_name=timezone_name
        )

    elif tool_name == "get_customer_payment_behaviour":
        alerts = list_drift_alerts(db, organization_id=organization_id)
        result = {"as_of_date": today.isoformat(), "alerts": alerts[:8]}

    elif tool_name == "get_customer_dispute_summary":
        cid = UUID(str(safe_args["customer_id"]))
        disps = (
            db.execute(
                select(Dispute).where(
                    Dispute.organization_id == organization_id,
                    Dispute.customer_id == cid,
                )
            )
            .scalars()
            .all()
        )
        result = {
            "disputes": [
                {
                    "id": str(d.id),
                    "category": d.category,
                    "status": d.status,
                    "disputed_amount": f"{to_money(d.disputed_amount):.2f}"
                    if d.disputed_amount is not None
                    else None,
                    "eligible_collection_amount": f"{to_money(d.eligible_collection_amount):.2f}"
                    if d.eligible_collection_amount is not None
                    else None,
                }
                for d in disps
            ]
        }

    elif tool_name in {"search_invoices", "get_overdue_invoices"}:
        inv_stmt = (
            select(Invoice, Customer.display_name)
            .join(Customer, Customer.id == Invoice.customer_id)
            .where(
                Invoice.organization_id == organization_id,
                Invoice.outstanding_amount > ZERO,
                Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
            )
        )
        if safe_args.get("customer_id"):
            inv_stmt = inv_stmt.where(Invoice.customer_id == UUID(str(safe_args["customer_id"])))
        if tool_name == "get_overdue_invoices":
            inv_stmt = inv_stmt.where(Invoice.due_date < today)
        q_inv = str(safe_args.get("query") or "").strip().lower()
        inv_rows = db.execute(inv_stmt.order_by(Invoice.due_date.asc()).limit(50)).all()
        matched_invs = [
            {
                "id": str(i.id),
                "invoice_number": i.invoice_number,
                "customer_name": cn,
                "due_date": i.due_date.isoformat(),
                "days_overdue": max(0, (today - i.due_date).days),
                "outstanding_amount": f"{to_money(i.outstanding_amount):.2f}",
            }
            for i, cn in inv_rows
            if not q_inv or q_inv in i.invoice_number.lower() or q_inv in cn.lower()
        ]
        result = {
            "as_of_date": today.isoformat(),
            "invoices": matched_invs[:10],
        }

    elif tool_name == "get_invoice_details":
        iid = UUID(str(safe_args["invoice_id"]))
        inv = db.execute(
            select(Invoice).where(Invoice.id == iid, Invoice.organization_id == organization_id)
        ).scalar_one_or_none()
        result = (
            {
                "id": str(inv.id),
                "invoice_number": inv.invoice_number,
                "total_amount": f"{to_money(inv.total_amount):.2f}",
                "outstanding_amount": f"{to_money(inv.outstanding_amount):.2f}",
                "due_date": inv.due_date.isoformat(),
                "status": inv.status,
            }
            if inv
            else {"error": "Invoice not found."}
        )

    elif tool_name == "get_received_payments":
        pmts = (
            db.execute(
                select(Payment)
                .where(Payment.organization_id == organization_id, Payment.status == "recorded")
                .order_by(Payment.payment_date.desc())
                .limit(10)
            )
            .scalars()
            .all()
        )
        total = sum((to_money(p.amount) for p in pmts), ZERO)
        result = {
            "recent_total": f"{total:.2f}",
            "payments": [
                {
                    "payment_date": p.payment_date.isoformat(),
                    "amount": f"{to_money(p.amount):.2f}",
                    "payment_mode": p.payment_mode,
                    "unallocated_amount": f"{to_money(p.unallocated_amount):.2f}",
                }
                for p in pmts
            ],
        }

    elif tool_name in {"get_payment_commitments", "get_broken_promises"}:
        pc_stmt = (
            select(PaymentCommitment, Customer.display_name)
            .join(Customer, Customer.id == PaymentCommitment.customer_id)
            .where(PaymentCommitment.organization_id == organization_id)
        )
        if tool_name == "get_broken_promises":
            pc_stmt = pc_stmt.where(PaymentCommitment.status == "broken")
        pc_rows = db.execute(pc_stmt.order_by(PaymentCommitment.created_at.desc()).limit(10)).all()
        result = {
            "commitments": [
                {
                    "customer_name": cn,
                    "promised_amount": f"{to_money(c.promised_amount):.2f}"
                    if c.promised_amount is not None
                    else None,
                    "expected_payment_date": c.expected_payment_date.isoformat()
                    if c.expected_payment_date
                    else None,
                    "status": c.status,
                }
                for c, cn in pc_rows
            ]
        }

    elif tool_name in {"get_cashflow_forecast", "get_cash_shortfall"}:
        horizon = int(safe_args.get("horizon_weeks") or 12)
        fc = compute_cashflow_forecast(
            db,
            organization_id=organization_id,
            horizon_weeks=horizon,
            scenario="expected",
            timezone_name=timezone_name,
        )
        result = {
            "as_of_date": fc["as_of_date"],
            "opening_cash": fc["opening_cash"],
            "opening_cash_status": fc["opening_cash_status"],
            "expected_this_week": fc["weekly_forecast"][0]["expected_inflow"]
            if fc["weekly_forecast"]
            else "0.00",
            "total_expected_inflow": fc["total_expected_inflow"],
            "total_upcoming_obligations": fc["total_upcoming_obligations"],
            "projected_closing_balance": fc["projected_closing_balance"],
            "first_shortfall_date": fc["first_shortfall_date"],
            "first_shortfall_amount": fc.get("first_shortfall_amount"),
            "peak_shortfall_date": fc["peak_shortfall_date"],
            "peak_shortfall_amount": fc["peak_shortfall_amount"],
            "recommended_collection_deadline": fc.get("recommended_collection_deadline"),
            "shortfall_warnings": fc["shortfall_warnings"][:3],
            "dispute_impact": fc.get("dispute_impact"),
        }

    elif tool_name == "get_upcoming_obligations":
        obls = list_obligations(db, organization_id=organization_id)
        result = {
            "obligations": [
                {
                    "id": str(o.id),
                    "name": o.name,
                    "category": o.category,
                    "amount": f"{to_money(o.amount):.2f}",
                    "due_date": o.due_date.isoformat(),
                    "status": o.status,
                }
                for o in obls[:10]
                if o.status != "paid"
            ]
        }

    elif tool_name == "get_collection_goal_progress":
        goals = list_collection_goals(db, organization_id=organization_id)
        result = {
            "goals": [
                {
                    "id": g["id"],
                    "name": g["name"],
                    "target_amount": g["target_amount"],
                    "deadline": g["deadline"],
                    "status": g["status"],
                    "verified_received": g["progress"]["verified_received"],
                }
                for g in goals[:5]
            ]
        }

    elif tool_name == "preview_collection_goal":
        target = to_money(Decimal(str(safe_args["target_amount"])))
        deadline = date.fromisoformat(str(safe_args["deadline"]))
        horizon_w = max(4, min(26, ((deadline - today).days // 7) + 2))
        fc = compute_cashflow_forecast(
            db,
            organization_id=organization_id,
            horizon_weeks=horizon_w,
            scenario="expected",
            timezone_name=timezone_name,
        )
        # Re-use existing payroll/matching obligation check to avoid double-counting!
        linked_obl = db.execute(
            select(CashflowObligation)
            .where(
                CashflowObligation.organization_id == organization_id,
                CashflowObligation.status != "paid",
                CashflowObligation.amount == target,
            )
            .limit(1)
        ).scalar_one_or_none()
        opening = to_money(Decimal(fc["opening_cash"])) if fc["opening_cash"] is not None else None
        expected_before = sum(
            (
                to_money(Decimal(w["expected_inflow"]))
                for w in fc["weekly_forecast"]
                if date.fromisoformat(w["week_start"]) <= deadline
            ),
            ZERO,
        )
        other_obls = sum(
            (
                to_money(o.amount)
                for o in list_obligations(db, organization_id=organization_id)
                if o.status != "paid"
                and o.due_date <= deadline
                and (linked_obl is None or o.id != linked_obl.id)
            ),
            ZERO,
        )
        bd = compute_goal_funding_breakdown(
            target_amount=target,
            opening_cash=opening,
            existing_expected_receipts=expected_before,
            other_obligations_through_deadline=other_obls,
        )
        result = {
            "target_amount": f"{target:.2f}",
            "deadline": deadline.isoformat(),
            "matched_existing_obligation": linked_obl.name if linked_obl else None,
            "breakdown": bd,
        }

    elif tool_name == "get_open_disputes":
        status_filter = str(safe_args.get("status") or "").strip() or None
        result = list_disputes_paginated(
            db,
            organization_id=organization_id,
            timezone_name=timezone_name,
            status_filter=status_filter,
            limit=10,
        )

    elif tool_name == "get_dispute_details":
        did = UUID(str(safe_args["dispute_id"]))
        result = get_dispute_detail(
            db, organization_id=organization_id, dispute_id=did, timezone_name=timezone_name
        )

    elif tool_name == "assess_proposed_order":
        order_cid = UUID(str(safe_args["customer_id"])) if safe_args.get("customer_id") else None
        result = evaluate_order_assessment(
            db,
            organization_id=organization_id,
            customer_id=order_cid,
            proposed_order_amount=to_money(Decimal(str(safe_args["proposed_order_amount"]))),
            proposed_payment_terms_days=int(safe_args.get("payment_terms_days") or 30),
            expected_delivery_date=today + timedelta(days=7),
            advance_pct=(
                Decimal(str(safe_args["advance_pct"]))
                if safe_args.get("advance_pct") is not None
                else None
            ),
            exposure_limit_amount=(
                Decimal(str(safe_args["exposure_limit"]))
                if safe_args.get("exposure_limit") is not None
                else None
            ),
            timezone_name=timezone_name,
        )

    elif tool_name == "calculate_required_advance":
        result = calculate_required_advance(
            current_outstanding=to_money(Decimal(str(safe_args["current_outstanding"]))),
            proposed_order_amount=to_money(Decimal(str(safe_args["proposed_order_amount"]))),
            exposure_limit=to_money(Decimal(str(safe_args["exposure_limit"]))),
        )

    elif tool_name == "explain_financial_term":
        term = str(safe_args.get("term") or "").lower()
        if "overdue" in term or "outstanding" in term:
            result = {
                "term": "Outstanding vs Overdue",
                "explanation": (
                    "**Outstanding** is the total unpaid balance across all open invoices "
                    "(including bills not yet due). **Overdue** is the portion whose due date "
                    "has already passed. Every overdue invoice is outstanding, but not every "
                    "outstanding invoice is overdue."
                ),
            }
        else:
            result = {
                "term": term or "Receivables",
                "explanation": (
                    "CollectIQ separates actual ledger balances (invoices and verified bank "
                    "payments) from estimated timing forecasts and unverified payment promises."
                ),
            }

    elif tool_name == "explain_current_page":
        route = str(safe_args.get("route") or "/").split("?")[0].rstrip("/") or "/"
        route_help: dict[str, str] = {
            "/": "Home shows your cash snapshot, overdue balances, and top collection priorities.",
            "/invoices": "Invoices lists all bills with balances, due dates, and credit notes.",
            "/predictiq": (
                "Payment Risk predicts which upcoming bills may be paid late using ML "
                "and customer payment history."
            ),
            "/imports": "Import Data lets you upload Tally, Zoho, CSV, Excel, or digital PDFs.",
            "/customers": "Customers shows all B2B buyers, balances, and payment history.",
            "/customeriq": "Payment Behaviour highlights customers paying slower than usual.",
            "/check-before-selling": (
                "Check Before Selling simulates order exposure and minimum required advance."
            ),
            "/collections": "Today's Tasks prioritizes who to follow up with first.",
            "/agentiq": "Customer Messages extracts promises and disputes from pasted chats.",
            "/promises": "Payment Promises tracks customer commitments against received payments.",
            "/disputes": (
                "Payment Issues manages disputed bills, evidence, partial recovery, and drafts."
            ),
            "/approvals": "Needs Approval queues sensitive actions for human review.",
            "/payments": "Received Payments records payments, allocations, and reversals.",
            "/recoveriq": "Payment Links manages Razorpay test-mode links and reconciliation.",
            "/reconciliation": "Match Bank Payments imports bank statements to match UTRs.",
            "/cashiq": "Cash Flow forecasts weekly cash, shortages, and collection plans.",
            "/reports": "Reports shows ageing summaries, payment rights, and activity logs.",
            "/msme-protection": (
                "Payment Rights tracks statutory 45-day limits and indicative MSMED interest."
            ),
            "/audit-logs": "Activity Log records workspace financial and operational events.",
            "/settings": "Settings manages business profile, connected apps, and reminder rules.",
            "/help": "Help documents CollectIQ workflows and safety boundaries.",
        }
        result = {
            "route": route,
            "summary": route_help.get(
                route,
                f"You are viewing {route} inside CollectIQ.",
            ),
        }

    elif tool_name == "propose_collection_goal":
        target = to_money(Decimal(str(safe_args.get("target_amount") or "500000.00")))
        dl_raw = safe_args.get("deadline")
        deadline = date.fromisoformat(str(dl_raw)) if dl_raw else (today + timedelta(days=7))
        purpose = str(safe_args.get("purpose") or "custom")
        name = str(safe_args.get("name") or "Collection target")[:120]
        strategy = str(safe_args.get("strategy") or "balanced")
        result = {
            "status": "proposal_ready",
            "requires_confirmation": True,
            "action_type": "create_collection_goal",
            "payload": {
                "name": name,
                "purpose": purpose,
                "target_amount": f"{target:.2f}",
                "deadline": deadline.isoformat(),
                "strategy": strategy,
            },
        }

    elif tool_name == "propose_collection_task":
        raw_cid = safe_args.get("customer_id")
        if not raw_cid:
            result = {
                "status": "needs_clarification",
                "error": "Customer is required before proposing a follow-up task.",
            }
        else:
            cid = UUID(str(raw_cid))
            cust = db.execute(
                select(Customer).where(
                    Customer.id == cid, Customer.organization_id == organization_id
                )
            ).scalar_one_or_none()
            if cust is None:
                result = {"status": "not_found", "error": "Customer not found in organization."}
            else:
                title = str(safe_args.get("title") or f"Follow up with {cust.display_name}")[:200]
                result = {
                    "status": "proposal_ready",
                    "requires_confirmation": True,
                    "action_type": "create_collection_task",
                    "payload": {
                        "customer_id": str(cust.id),
                        "customer_name": cust.display_name,
                        "title": title,
                    },
                }

    else:
        raise ValueError(f"Tool '{tool_name}' has no handler implemented.")

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    log_tool_execution(
        db,
        organization_id=organization_id,
        user_id=user_id,
        conversation_id=conversation_id,
        tool_name=tool_name,
        args=safe_args,
        summary={"keys": list(result.keys())[:10]},
        latency_ms=elapsed_ms,
    )
    return result


# Unused imports kept clean if needed by future Phase E extensions
_ = (CollectionGoal, CollectionTask, format_inr)
