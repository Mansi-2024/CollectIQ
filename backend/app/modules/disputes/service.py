"""Operational Dispute Resolution, Evidence, Partial Recovery & Communication Service.

Design invariants:
- Reuses existing `Dispute`, `CollectionTask`, `ApprovalRequest`, `PaymentLink`, `Invoice`,
  and `Payment` models — zero duplicate financial ledgers.
- Every read and write enforces `organization_id` tenant scoping.
- Adding a dispute NEVER modifies accounting balances.
- Resolving a dispute NEVER automatically marks an invoice paid.
- Partial recovery preserves full-invoice reminder pauses while authorizing a narrowly
  scoped request for the verified undisputed amount.
- Editing an approved communication draft invalidates the previous approval immediately.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.guardrails import (
    detect_prompt_injection,
    extract_invoice_references,
    parse_inr_amounts,
    resolve_relative_date_ist,
)
from app.agent.providers.base import LLMNotConfiguredError, LLMProvider, get_llm_provider
from app.core.exceptions import CollectIQError, ConflictError, NotFoundError
from app.models.agent_recovery import (
    ApprovalRequest,
    CollectionTask,
    CommunicationConsent,
    ConversationMessage,
    Dispute,
    PaymentCommitment,
    PaymentLink,
)
from app.models.collection_planner import CollectionGoal, CollectionPlan, CollectionPlanItem
from app.models.dispute_resolution import (
    DisputeCommunication,
    DisputeEvent,
    DisputeEvidence,
    DisputeLineAllocation,
    DisputeResolutionProposal,
    InvoiceLineItem,
)
from app.models.receivables import Customer, Invoice
from app.modules.disputes.calculator import (
    ACTIVE_DISPUTE_STATUSES,
    calculate_dispute_from_db,
    compute_line_final_amount,
    normalize_dispute_category,
    q_money,
    to_qty,
)
from app.modules.disputes.recommendations import (
    build_recommendations,
    get_evidence_checklist,
)
from app.modules.disputes.storage import get_evidence_storage, validate_evidence_file
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES
from app.services.audit import record_audit_log

VALID_DISPUTE_STATUSES = (
    "open",
    "needs_review",
    "waiting_for_evidence",
    "under_investigation",
    "resolution_proposed",
    "waiting_for_customer",
    "partially_resolved",
    "resolved",
    "closed",
    "reopened",
)

VALID_TRANSITIONS: dict[str, set[str]] = {
    "open": {
        "needs_review",
        "waiting_for_evidence",
        "under_investigation",
        "resolution_proposed",
        "waiting_for_customer",
        "partially_resolved",
        "resolved",
        "closed",
    },
    "needs_review": {
        "waiting_for_evidence",
        "under_investigation",
        "resolution_proposed",
        "waiting_for_customer",
        "partially_resolved",
        "resolved",
        "closed",
    },
    "waiting_for_evidence": {
        "needs_review",
        "under_investigation",
        "resolution_proposed",
        "waiting_for_customer",
        "partially_resolved",
        "resolved",
        "closed",
    },
    "under_investigation": {
        "needs_review",
        "waiting_for_evidence",
        "resolution_proposed",
        "waiting_for_customer",
        "partially_resolved",
        "resolved",
        "closed",
    },
    "resolution_proposed": {
        "waiting_for_customer",
        "under_investigation",
        "partially_resolved",
        "resolved",
        "closed",
    },
    "waiting_for_customer": {
        "waiting_for_evidence",
        "under_investigation",
        "resolution_proposed",
        "partially_resolved",
        "resolved",
        "closed",
    },
    "partially_resolved": {
        "waiting_for_customer",
        "under_investigation",
        "resolution_proposed",
        "resolved",
        "closed",
    },
    "resolved": {"closed", "reopened"},
    "closed": {"reopened"},
    "reopened": {
        "needs_review",
        "waiting_for_evidence",
        "under_investigation",
        "resolution_proposed",
        "waiting_for_customer",
        "partially_resolved",
        "resolved",
        "closed",
    },
}

STATUS_LABELS: dict[str, str] = {
    "open": "New issue",
    "needs_review": "Needs review",
    "waiting_for_evidence": "Waiting for evidence",
    "under_investigation": "Under review",
    "resolution_proposed": "Resolution proposed",
    "waiting_for_customer": "Waiting for customer",
    "partially_resolved": "Partially resolved",
    "resolved": "Resolved",
    "closed": "Closed",
    "reopened": "Reopened",
}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _log_event(
    db: Session,
    *,
    dispute: Dispute,
    actor_type: str = "user",
    actor_id: UUID | None = None,
    actor_name: str | None = None,
    source: str = "workspace",
    event_type: str,
    summary: str,
    from_status: str | None = None,
    to_status: str | None = None,
    amount: Decimal | None = None,
    details: dict[str, Any] | None = None,
    is_customer_visible: bool = False,
    approval_request_id: UUID | None = None,
) -> DisputeEvent:
    now = datetime.now(UTC)
    ev = DisputeEvent(
        organization_id=dispute.organization_id,
        dispute_id=dispute.id,
        actor_type=actor_type,
        actor_id=actor_id,
        actor_name=actor_name,
        source=source,
        event_type=event_type,
        from_status=from_status,
        to_status=to_status,
        amount=to_money(amount) if amount is not None else None,
        summary=summary,
        details_json=details,
        is_customer_visible=is_customer_visible,
        approval_request_id=approval_request_id,
        created_at=now,
    )
    dispute.last_activity_at = now
    db.add(ev)
    return ev


def _get_dispute_for_org(db: Session, organization_id: UUID, dispute_id: UUID) -> Dispute:
    dispute = db.execute(
        select(Dispute).where(
            Dispute.id == dispute_id,
            Dispute.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if dispute is None:
        raise NotFoundError("Payment issue not found.")
    return dispute


def _flag_conflicting_links_and_plans(
    db: Session,
    *,
    dispute: Dispute,
    actor_id: UUID | None,
) -> dict[str, int]:
    """Flag full-invoice payment links and active collection plans affected by this dispute."""
    flagged_links = 0
    flagged_plans = 0
    if dispute.invoice_id is None:
        return {"flagged_links": 0, "flagged_plans": 0}

    # Flag active full-invoice payment links for review (never auto-delete!)
    links = (
        db.execute(
            select(PaymentLink).where(
                PaymentLink.organization_id == dispute.organization_id,
                PaymentLink.invoice_id == dispute.invoice_id,
                PaymentLink.status.in_(["created", "partially_paid"]),
            )
        )
        .scalars()
        .all()
    )
    inv_bal = db.execute(
        select(Invoice.outstanding_amount).where(Invoice.id == dispute.invoice_id)
    ).scalar_one_or_none()
    for pl in links:
        if inv_bal is not None and to_money(pl.amount) > (
            to_money(inv_bal) - to_money(dispute.disputed_amount or ZERO)
        ):
            pl.status = "review_required"
            pl.failure_reason = (
                f"Flagged for review due to active payment issue ({dispute.category})."
            )
            flagged_links += 1

    # Flag current collection plans referencing this invoice (never overwrite approved plans!)
    plan_items = db.execute(
        select(CollectionPlanItem, CollectionPlan, CollectionGoal)
        .join(CollectionPlan, CollectionPlan.id == CollectionPlanItem.plan_id)
        .join(CollectionGoal, CollectionGoal.id == CollectionPlan.goal_id)
        .where(
            CollectionPlanItem.organization_id == dispute.organization_id,
            CollectionPlanItem.invoice_id == dispute.invoice_id,
            CollectionGoal.status == "active",
            CollectionPlan.is_current.is_(True),
        )
    ).all()
    inv_row_info = db.execute(
        select(Invoice.invoice_number, Customer.display_name)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(Invoice.id == dispute.invoice_id)
    ).first()
    inv_num_lbl = inv_row_info[0] if inv_row_info else None
    cust_name_lbl = inv_row_info[1] if inv_row_info else None
    seen_plan_ids: set[UUID] = set()
    for item, plan, _goal in plan_items:
        flags = list(item.restriction_flags_json or [])
        if "active_dispute" not in flags:
            flags.append("active_dispute")
            item.restriction_flags_json = flags
        if plan.id not in seen_plan_ids:
            seen_plan_ids.add(plan.id)
            snap = dict(plan.snapshot_json or {})
            flagged_list = list(snap.get("dispute_flagged_items") or [])
            if str(item.invoice_id) not in {str(f.get("invoice_id")) for f in flagged_list}:
                disp_amt = dispute.confirmed_disputed_amount or dispute.disputed_amount
                flagged_list.append(
                    {
                        "dispute_id": str(dispute.id),
                        "invoice_id": str(item.invoice_id),
                        "invoice_number": inv_num_lbl,
                        "customer_name": cust_name_lbl,
                        "disputed_amount": f"{to_money(disp_amt):.2f}" if disp_amt else None,
                        "reason": (
                            f"Active payment issue ({dispute.category.replace('_', ' ')}) "
                            "requires replanning before full collection."
                        ),
                    }
                )
                snap["dispute_flagged_items"] = flagged_list
                snap["needs_replan"] = True
                plan.snapshot_json = snap
                flagged_plans += 1

    if flagged_links or flagged_plans:
        _log_event(
            db,
            dispute=dispute,
            actor_type="system",
            actor_id=actor_id,
            source="integration",
            event_type="downstream_flagged",
            summary=(
                f"Flagged {flagged_links} payment link(s) and {flagged_plans} "
                "collection plan(s) for review."
            ),
            details={"flagged_links": flagged_links, "flagged_plans": flagged_plans},
        )
    return {"flagged_links": flagged_links, "flagged_plans": flagged_plans}


def add_invoice_line_items(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
    items: list[dict[str, Any]],
    actor_id: UUID,
    request_id: str | None = None,
) -> list[dict[str, Any]]:
    inv = db.execute(
        select(Invoice).where(
            Invoice.id == invoice_id,
            Invoice.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundError("Invoice not found.")

    existing_max = int(
        db.execute(
            select(func.coalesce(func.max(InvoiceLineItem.line_number), 0)).where(
                InvoiceLineItem.organization_id == organization_id,
                InvoiceLineItem.invoice_id == invoice_id,
            )
        ).scalar_one()
    )
    created: list[dict[str, Any]] = []
    for offset, raw in enumerate(items, start=1):
        qty = to_qty(raw["quantity"])
        unit_price = to_money(Decimal(str(raw["unit_price"])))
        disc_pct = Decimal(str(raw.get("discount_pct", "0.00")))
        disc_amt_in = Decimal(str(raw.get("discount_amount", "0.00")))
        tax_pct = Decimal(str(raw.get("tax_rate_pct", "0.00")))
        tax_amt_in = Decimal(str(raw.get("tax_amount", "0.00")))
        disc_amt, tax_amt, final_amt = compute_line_final_amount(
            quantity=qty,
            unit_price=unit_price,
            discount_pct=disc_pct,
            discount_amount=disc_amt_in,
            tax_rate_pct=tax_pct,
            tax_amount=tax_amt_in,
        )
        deliv_raw = raw.get("delivered_quantity")
        li = InvoiceLineItem(
            organization_id=organization_id,
            invoice_id=invoice_id,
            line_number=int(raw.get("line_number") or (existing_max + offset)),
            description=str(raw["description"]).strip()[:240],
            quantity=qty,
            unit=str(raw.get("unit") or "pcs")[:24],
            unit_price=unit_price,
            discount_pct=disc_pct,
            discount_amount=disc_amt,
            tax_rate_pct=tax_pct,
            tax_amount=tax_amt,
            final_line_amount=final_amt,
            delivered_quantity=to_qty(str(deliv_raw)) if deliv_raw not in (None, "") else None,
        )
        db.add(li)
        db.flush()
        created.append(_serialize_line_item(li))

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="invoice.line_items_added",
        entity_type="invoice",
        entity_id=invoice_id,
        request_id=request_id,
        after_summary={"added_count": len(created)},
    )
    db.commit()
    return created


def list_invoice_line_items(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
) -> list[dict[str, Any]]:
    inv = db.execute(
        select(Invoice.id).where(
            Invoice.id == invoice_id, Invoice.organization_id == organization_id
        )
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundError("Invoice not found.")
    rows = (
        db.execute(
            select(InvoiceLineItem)
            .where(
                InvoiceLineItem.organization_id == organization_id,
                InvoiceLineItem.invoice_id == invoice_id,
            )
            .order_by(InvoiceLineItem.line_number.asc())
        )
        .scalars()
        .all()
    )
    return [_serialize_line_item(li) for li in rows]


def _serialize_line_item(li: InvoiceLineItem) -> dict[str, Any]:
    return {
        "id": str(li.id),
        "line_number": li.line_number,
        "description": li.description,
        "quantity": f"{li.quantity:.3f}",
        "unit": li.unit,
        "unit_price": f"{li.unit_price:.2f}",
        "discount_pct": f"{li.discount_pct:.2f}",
        "discount_amount": f"{li.discount_amount:.2f}",
        "tax_rate_pct": f"{li.tax_rate_pct:.2f}",
        "tax_amount": f"{li.tax_amount:.2f}",
        "final_line_amount": f"{li.final_line_amount:.2f}",
        "delivered_quantity": f"{li.delivered_quantity:.3f}"
        if li.delivered_quantity is not None
        else None,
    }


def list_disputes_paginated(
    db: Session,
    *,
    organization_id: UUID,
    timezone_name: str = "Asia/Kolkata",
    search: str | None = None,
    category: str | None = None,
    status_filter: str | None = None,
    pending_evidence: bool = False,
    pending_approval: bool = False,
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = 1,
    limit: int = 25,
) -> dict[str, Any]:
    """Paginated dispute overview with live DB KPIs (zero N+1 queries)."""
    today = business_today(timezone_name)
    safe_limit = max(1, min(100, limit))
    safe_page = max(1, page)

    rows = db.execute(
        select(Dispute, Customer.display_name, Invoice.invoice_number, Invoice.outstanding_amount)
        .join(
            Customer,
            (Customer.id == Dispute.customer_id) & (Customer.organization_id == organization_id),
        )
        .outerjoin(
            Invoice,
            (Invoice.id == Dispute.invoice_id) & (Invoice.organization_id == organization_id),
        )
        .where(Dispute.organization_id == organization_id)
        .order_by(Dispute.created_at.desc())
    ).all()

    # Bulk fetch evidence counts & pending approvals to avoid N+1
    ev_counts = dict(
        db.execute(
            select(DisputeEvidence.dispute_id, func.count(DisputeEvidence.id))
            .where(
                DisputeEvidence.organization_id == organization_id,
                DisputeEvidence.status == "active",
            )
            .group_by(DisputeEvidence.dispute_id)
        ).all()
    )
    pending_appr_disputes = {
        str(r[0])
        for r in db.execute(
            select(ApprovalRequest.related_entity_id).where(
                ApprovalRequest.organization_id == organization_id,
                ApprovalRequest.status == "pending",
                ApprovalRequest.related_entity_type == "dispute",
                ApprovalRequest.related_entity_id.is_not(None),
            )
        ).all()
    }

    open_count = 0
    waiting_cust_count = 0
    total_disputed = ZERO
    total_eligible = ZERO

    q = (search or "").strip().lower()
    cat_norm = normalize_dispute_category(category) if category else None
    filtered: list[dict[str, Any]] = []

    for d, cname, inum, inv_bal in rows:
        is_active = d.status in ACTIVE_DISPUTE_STATUSES
        disp_amt = (
            d.confirmed_disputed_amount
            if d.confirmed_disputed_amount is not None
            else d.disputed_amount
        )
        elig_amt = d.eligible_collection_amount
        if elig_amt is None and inv_bal is not None and disp_amt is not None and is_active:
            elig_amt = max(ZERO, to_money(inv_bal) - to_money(disp_amt))

        if is_active:
            open_count += 1
            if disp_amt is not None:
                total_disputed = q_money(total_disputed + to_money(disp_amt))
            if elig_amt is not None:
                total_eligible = q_money(total_eligible + to_money(elig_amt))
        if d.status in {"waiting_for_customer", "waiting_for_evidence"}:
            waiting_cust_count += 1

        # Filters
        if status_filter and d.status != status_filter:
            continue
        if cat_norm and normalize_dispute_category(d.category) != cat_norm:
            continue
        if pending_evidence and ev_counts.get(d.id, 0) > 0:
            continue
        if pending_approval and str(d.id) not in pending_appr_disputes:
            continue
        if date_from and d.created_at.date() < date_from:
            continue
        if date_to and d.created_at.date() > date_to:
            continue
        if q and not (
            q in cname.lower()
            or q in (inum or "").lower()
            or q in d.category.lower()
            or q in d.description.lower()
        ):
            continue

        filtered.append(
            {
                "id": str(d.id),
                "customer_id": str(d.customer_id),
                "customer_name": cname,
                "invoice_id": str(d.invoice_id) if d.invoice_id else None,
                "invoice_number": inum,
                "invoice_outstanding": f"{to_money(inv_bal):.2f}" if inv_bal is not None else None,
                "category": d.category,
                "categories": d.dispute_categories_json or [normalize_dispute_category(d.category)],
                "description": d.description,
                "disputed_amount": f"{to_money(disp_amt):.2f}" if disp_amt is not None else None,
                "confirmed_disputed_amount": (
                    f"{to_money(d.confirmed_disputed_amount):.2f}"
                    if d.confirmed_disputed_amount is not None
                    else None
                ),
                "eligible_collection_amount": (
                    f"{to_money(elig_amt):.2f}" if elig_amt is not None else None
                ),
                "disputed_quantity": (
                    f"{d.disputed_quantity:.3f}" if d.disputed_quantity is not None else None
                ),
                "priority": d.priority,
                "status": d.status,
                "status_label": STATUS_LABELS.get(d.status, d.status.replace("_", " ").title()),
                "pause_reminders": d.pause_reminders,
                "partial_recovery_authorized": d.partial_recovery_authorized,
                "evidence_count": int(ev_counts.get(d.id, 0)),
                "has_pending_approval": str(d.id) in pending_appr_disputes,
                "age_days": max(0, (today - d.created_at.date()).days),
                "resolution_notes": d.resolution_notes,
                "last_activity_at": (
                    d.last_activity_at or d.updated_at or d.created_at
                ).isoformat(),
                "created_at": d.created_at.isoformat(),
            }
        )

    total_items = len(filtered)
    start = (safe_page - 1) * safe_limit
    page_items = filtered[start : start + safe_limit]

    return {
        "summary": {
            "open_issues_count": open_count,
            "amount_under_dispute": f"{total_disputed:.2f}",
            "eligible_for_recovery": f"{total_eligible:.2f}",
            "waiting_for_customer_count": waiting_cust_count,
        },
        "total": total_items,
        "page": safe_page,
        "limit": safe_limit,
        "items": page_items,
    }


def create_dispute(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID | None,
    customer_id: UUID,
    invoice_id: UUID | None,
    category: str,
    description: str,
    disputed_amount: Decimal | None = None,
    disputed_quantity: Decimal | None = None,
    requested_resolution: str | None = None,
    categories: list[str] | None = None,
    priority: str = "medium",
    pause_reminders: bool = True,
    source_channel: str = "manual",
    message_id: UUID | None = None,
    line_allocations: list[dict[str, Any]] | None = None,
    full_invoice_disputed: bool = False,
    request_id: str | None = None,
) -> Dispute:
    cust = db.execute(
        select(Customer).where(
            Customer.id == customer_id,
            Customer.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if cust is None:
        raise NotFoundError("Customer not found.")

    inv: Invoice | None = None
    if invoice_id is not None:
        inv = db.execute(
            select(Invoice).where(
                Invoice.id == invoice_id,
                Invoice.organization_id == organization_id,
                Invoice.customer_id == customer_id,
            )
        ).scalar_one_or_none()
        if inv is None:
            raise NotFoundError("Invoice not found for this customer.")
        if inv.status in TERMINAL_INACTIVE_STATUSES:
            raise ConflictError("Cannot raise a dispute on a cancelled or voided invoice.")

    # Duplicate prevention when originating from same conversation message
    if message_id is not None:
        dup = db.execute(
            select(Dispute).where(
                Dispute.organization_id == organization_id,
                Dispute.message_id == message_id,
                Dispute.status.in_(ACTIVE_DISPUTE_STATUSES),
            )
        ).scalar_one_or_none()
        if dup is not None:
            return dup

    norm_cat = normalize_dispute_category(category)
    norm_cats = [normalize_dispute_category(c) for c in (categories or [norm_cat])]

    dispute = Dispute(
        organization_id=organization_id,
        customer_id=customer_id,
        invoice_id=invoice_id,
        message_id=message_id,
        category=norm_cat,
        dispute_categories_json=list(dict.fromkeys(norm_cats)),
        description=description.strip(),
        disputed_amount=to_money(disputed_amount) if disputed_amount is not None else None,
        disputed_quantity=to_qty(disputed_quantity) if disputed_quantity is not None else None,
        requested_resolution=requested_resolution,
        priority=priority,
        status="open",
        pause_reminders=pause_reminders,
        source_channel=source_channel,
        last_activity_at=datetime.now(UTC),
    )
    db.add(dispute)
    db.flush()

    # Calculate deterministic breakdown when invoice exists
    if inv is not None:
        calc = calculate_dispute_from_db(
            db,
            organization_id=organization_id,
            dispute=dispute,
            invoice=inv,
            proposed_allocations=line_allocations,
            manual_disputed_amount=disputed_amount,
            full_invoice_disputed=full_invoice_disputed,
        )
        dispute.calculation_basis = calc["calculation_basis"]
        dispute.calculation_summary_json = calc
        if calc["claimed_disputed_amount"] is not None:
            dispute.disputed_amount = to_money(Decimal(calc["claimed_disputed_amount"]))
        if calc["potentially_undisputed_amount"] is not None:
            dispute.eligible_collection_amount = to_money(
                Decimal(calc["potentially_undisputed_amount"])
            )
        if calc["disputed_quantity"] is not None:
            dispute.disputed_quantity = to_qty(calc["disputed_quantity"])

        # Save line allocations if supplied
        if line_allocations:
            detail_by_line = {
                str(ld.get("line_id")): ld
                for ld in calc.get("line_details", [])
                if ld.get("line_id")
            }
            for pa in line_allocations:
                lid = (
                    UUID(str(pa["invoice_line_item_id"]))
                    if pa.get("invoice_line_item_id")
                    else None
                )
                det = detail_by_line.get(str(lid), {}) if lid else {}
                db.add(
                    DisputeLineAllocation(
                        organization_id=organization_id,
                        dispute_id=dispute.id,
                        invoice_id=inv.id,
                        invoice_line_item_id=lid,
                        disputed_quantity=(
                            to_qty(pa["disputed_quantity"])
                            if pa.get("disputed_quantity") not in (None, "")
                            else None
                        ),
                        claimed_unit_price=(
                            to_money(Decimal(str(pa["claimed_unit_price"])))
                            if pa.get("claimed_unit_price") not in (None, "")
                            else None
                        ),
                        claimed_amount=(
                            to_money(Decimal(det["claimed_amount"]))
                            if det.get("claimed_amount")
                            else None
                        ),
                        allocation_basis=str(det.get("basis") or calc["calculation_basis"]),
                        status="active",
                    )
                )

        # Default safety gate: pause open collection tasks for THIS invoice only
        if dispute.pause_reminders:
            open_tasks = (
                db.execute(
                    select(CollectionTask).where(
                        CollectionTask.organization_id == organization_id,
                        CollectionTask.invoice_id == inv.id,
                        CollectionTask.status == "open",
                    )
                )
                .scalars()
                .all()
            )
            for t in open_tasks:
                t.status = "paused"
                t.paused_reason = (
                    f"Paused due to buyer portal dispute ({dispute.category})"
                    if source_channel == "customer_portal"
                    else f"Paused due to open payment issue ({dispute.category})"
                )

        _flag_conflicting_links_and_plans(db, dispute=dispute, actor_id=actor_id)

    _log_event(
        db,
        dispute=dispute,
        actor_type="customer" if source_channel == "customer_portal" else "user",
        actor_id=actor_id,
        source=source_channel,
        event_type="dispute_created",
        to_status="open",
        amount=dispute.disputed_amount,
        summary=f"Payment issue reported: {norm_cat.replace('_', ' ')}.",
        details={"description": dispute.description[:300]},
        is_customer_visible=True,
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="dispute.created",
        entity_type="dispute",
        entity_id=dispute.id,
        request_id=request_id,
        after_summary={
            "category": dispute.category,
            "disputed_amount": f"{dispute.disputed_amount:.2f}"
            if dispute.disputed_amount
            else None,
            "pause_reminders": dispute.pause_reminders,
        },
    )
    db.commit()
    db.refresh(dispute)
    return dispute


def get_dispute_detail(
    db: Session,
    *,
    organization_id: UUID,
    dispute_id: UUID,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    d = _get_dispute_for_org(db, organization_id, dispute_id)
    cust = db.execute(select(Customer).where(Customer.id == d.customer_id)).scalar_one()
    inv = (
        db.execute(select(Invoice).where(Invoice.id == d.invoice_id)).scalar_one_or_none()
        if d.invoice_id
        else None
    )
    today = business_today(timezone_name)

    inv_lines = (
        [
            _serialize_line_item(li)
            for li in db.execute(
                select(InvoiceLineItem)
                .where(
                    InvoiceLineItem.organization_id == organization_id,
                    InvoiceLineItem.invoice_id == inv.id,
                )
                .order_by(InvoiceLineItem.line_number.asc())
            )
            .scalars()
            .all()
        ]
        if inv
        else []
    )
    allocs = [
        {
            "id": str(a.id),
            "invoice_line_item_id": str(a.invoice_line_item_id) if a.invoice_line_item_id else None,
            "disputed_quantity": f"{a.disputed_quantity:.3f}"
            if a.disputed_quantity is not None
            else None,
            "claimed_unit_price": f"{a.claimed_unit_price:.2f}"
            if a.claimed_unit_price is not None
            else None,
            "claimed_amount": f"{a.claimed_amount:.2f}" if a.claimed_amount is not None else None,
            "confirmed_amount": f"{a.confirmed_amount:.2f}"
            if a.confirmed_amount is not None
            else None,
            "allocation_basis": a.allocation_basis,
            "status": a.status,
        }
        for a in db.execute(
            select(DisputeLineAllocation).where(
                DisputeLineAllocation.organization_id == organization_id,
                DisputeLineAllocation.dispute_id == d.id,
            )
        )
        .scalars()
        .all()
    ]

    ev_rows = (
        db.execute(
            select(DisputeEvidence)
            .where(
                DisputeEvidence.organization_id == organization_id,
                DisputeEvidence.dispute_id == d.id,
                DisputeEvidence.status == "active",
            )
            .order_by(DisputeEvidence.created_at.desc())
        )
        .scalars()
        .all()
    )
    received_keys = {e.checklist_key for e in ev_rows}
    checklist = get_evidence_checklist(d.category, received_keys)
    storage = get_evidence_storage()

    calc = calculate_dispute_from_db(db, organization_id=organization_id, dispute=d, invoice=inv)
    has_promise = (
        db.execute(
            select(PaymentCommitment.id).where(
                PaymentCommitment.organization_id == organization_id,
                PaymentCommitment.invoice_id == d.invoice_id,
                PaymentCommitment.status.in_(["confirmed", "pending", "awaiting_review"]),
            )
        ).first()
        is not None
        if d.invoice_id
        else False
    )

    recommendations = build_recommendations(
        category=d.category,
        outstanding_amount=inv.outstanding_amount if inv else None,
        disputed_amount=(
            Decimal(calc["claimed_disputed_amount"])
            if calc.get("claimed_disputed_amount")
            else None
        ),
        undisputed_amount=(
            Decimal(calc["potentially_undisputed_amount"])
            if calc.get("potentially_undisputed_amount")
            else None
        ),
        received_evidence_keys=received_keys,
        has_active_promise=has_promise,
    )

    proposals = [
        {
            "id": str(p.id),
            "option_type": p.option_type,
            "title": p.title,
            "proposed_immediate_payment": (
                f"{p.proposed_immediate_payment:.2f}"
                if p.proposed_immediate_payment is not None
                else None
            ),
            "estimated_replacement_cost": (
                f"{p.estimated_replacement_cost:.2f}"
                if p.estimated_replacement_cost is not None
                else None
            ),
            "estimated_transport_cost": (
                f"{p.estimated_transport_cost:.2f}"
                if p.estimated_transport_cost is not None
                else None
            ),
            "estimated_inspection_cost": (
                f"{p.estimated_inspection_cost:.2f}"
                if p.estimated_inspection_cost is not None
                else None
            ),
            "proposed_adjustment_amount": (
                f"{p.proposed_adjustment_amount:.2f}"
                if p.proposed_adjustment_amount is not None
                else None
            ),
            "expected_resolution_date": (
                p.expected_resolution_date.isoformat() if p.expected_resolution_date else None
            ),
            "customer_agreed_payment_date": (
                p.customer_agreed_payment_date.isoformat()
                if p.customer_agreed_payment_date
                else None
            ),
            "rationale": p.rationale,
            "status": p.status,
            "is_customer_visible": p.is_customer_visible,
            "customer_response_note": p.customer_response_note,
            "version": p.version,
            "created_at": p.created_at.isoformat(),
        }
        for p in db.execute(
            select(DisputeResolutionProposal)
            .where(
                DisputeResolutionProposal.organization_id == organization_id,
                DisputeResolutionProposal.dispute_id == d.id,
            )
            .order_by(DisputeResolutionProposal.created_at.desc())
        )
        .scalars()
        .all()
    ]

    comms = [
        {
            "id": str(c.id),
            "language": c.language,
            "tone": c.tone,
            "subject": c.subject,
            "body_text": c.body_text,
            "provider_name": c.provider_name,
            "status": c.status,
            "approval_request_id": str(c.approval_request_id) if c.approval_request_id else None,
            "created_at": c.created_at.isoformat(),
        }
        for c in db.execute(
            select(DisputeCommunication)
            .where(
                DisputeCommunication.organization_id == organization_id,
                DisputeCommunication.dispute_id == d.id,
            )
            .order_by(DisputeCommunication.created_at.desc())
        )
        .scalars()
        .all()
    ]

    events = list_dispute_timeline(db, organization_id=organization_id, dispute_id=d.id)

    # Check source customer message text if linked
    source_msg = None
    if d.message_id is not None:
        msg_obj = db.execute(
            select(ConversationMessage).where(ConversationMessage.id == d.message_id)
        ).scalar_one_or_none()
        if msg_obj is not None:
            source_msg = {
                "id": str(msg_obj.id),
                "raw_text": msg_obj.raw_text,
                "language": msg_obj.language,
                "message_timestamp": (
                    msg_obj.message_timestamp.isoformat() if msg_obj.message_timestamp else None
                ),
            }

    return {
        "id": str(d.id),
        "customer_id": str(d.customer_id),
        "customer_name": cust.display_name,
        "invoice_id": str(inv.id) if inv else None,
        "invoice_number": inv.invoice_number if inv else None,
        "invoice_status": inv.status if inv else None,
        "invoice_due_date": inv.due_date.isoformat() if inv else None,
        "invoice_days_overdue": max(0, (today - inv.due_date).days) if inv else 0,
        "category": d.category,
        "categories": d.dispute_categories_json or [normalize_dispute_category(d.category)],
        "description": d.description,
        "priority": d.priority,
        "status": d.status,
        "status_label": STATUS_LABELS.get(d.status, d.status.replace("_", " ").title()),
        "requested_resolution": d.requested_resolution,
        "source_channel": d.source_channel,
        "source_message": source_msg,
        "pause_reminders": d.pause_reminders,
        "partial_recovery_authorized": d.partial_recovery_authorized,
        "partial_recovery_authorized_amount": (
            f"{d.partial_recovery_authorized_amount:.2f}"
            if d.partial_recovery_authorized_amount is not None
            else None
        ),
        "partial_recovery_authorized_at": (
            d.partial_recovery_authorized_at.isoformat()
            if d.partial_recovery_authorized_at
            else None
        ),
        "disputed_amount": f"{d.disputed_amount:.2f}" if d.disputed_amount is not None else None,
        "confirmed_disputed_amount": (
            f"{d.confirmed_disputed_amount:.2f}"
            if d.confirmed_disputed_amount is not None
            else None
        ),
        "eligible_collection_amount": (
            f"{d.eligible_collection_amount:.2f}"
            if d.eligible_collection_amount is not None
            else None
        ),
        "resolution_notes": d.resolution_notes,
        "reopened_count": d.reopened_count,
        "age_days": max(0, (today - d.created_at.date()).days),
        "created_at": d.created_at.isoformat(),
        "resolved_at": d.resolved_at.isoformat() if d.resolved_at else None,
        "financial_summary": calc,
        "invoice_line_items": inv_lines,
        "allocations": allocs,
        "evidence_storage_configured": storage.is_configured(),
        "evidence_storage_backend": storage.backend_name,
        "evidence_checklist": checklist,
        "evidence": [
            {
                "id": str(e.id),
                "checklist_key": e.checklist_key,
                "original_filename": e.original_filename,
                "mime_type": e.mime_type,
                "file_size_bytes": e.file_size_bytes,
                "uploaded_by_type": e.uploaded_by_type,
                "description": e.description,
                "is_customer_visible": e.is_customer_visible,
                "is_synthetic": e.is_synthetic,
                "created_at": e.created_at.isoformat(),
            }
            for e in ev_rows
        ],
        "recommendations": recommendations,
        "proposals": proposals,
        "communications": comms,
        "timeline": events,
    }


def list_dispute_timeline(
    db: Session,
    *,
    organization_id: UUID,
    dispute_id: UUID,
    customer_visible_only: bool = False,
) -> list[dict[str, Any]]:
    _get_dispute_for_org(db, organization_id, dispute_id)
    stmt = select(DisputeEvent).where(
        DisputeEvent.organization_id == organization_id,
        DisputeEvent.dispute_id == dispute_id,
    )
    if customer_visible_only:
        stmt = stmt.where(DisputeEvent.is_customer_visible.is_(True))
    rows = db.execute(stmt.order_by(DisputeEvent.created_at.asc())).scalars().all()
    return [
        {
            "id": str(ev.id),
            "actor_type": ev.actor_type,
            "actor_name": ev.actor_name or ev.actor_type.title(),
            "source": ev.source,
            "event_type": ev.event_type,
            "from_status": ev.from_status,
            "to_status": ev.to_status,
            "amount": f"{ev.amount:.2f}" if ev.amount is not None else None,
            "summary": ev.summary,
            "is_customer_visible": ev.is_customer_visible,
            "created_at": ev.created_at.isoformat(),
        }
        for ev in rows
    ]


def update_dispute_status(
    db: Session,
    *,
    organization_id: UUID,
    dispute_id: UUID,
    actor_id: UUID,
    new_status: str | None = None,
    priority: str | None = None,
    resolution_notes: str | None = None,
    pause_reminders: bool | None = None,
    request_id: str | None = None,
) -> Dispute:
    d = _get_dispute_for_org(db, organization_id, dispute_id)
    prev = d.status
    if new_status is not None and new_status != prev:
        if new_status not in VALID_DISPUTE_STATUSES:
            raise CollectIQError(f"Unknown dispute status '{new_status}'.", status_code=422)
        allowed = VALID_TRANSITIONS.get(prev, set())
        if new_status not in allowed:
            raise ConflictError(f"Cannot transition payment issue from '{prev}' to '{new_status}'.")
        d.status = new_status
        if new_status in {"resolved", "closed"}:
            d.resolved_at = datetime.now(UTC)
            d.resolved_by_user_id = actor_id
            d.pause_reminders = False
        elif new_status == "reopened":
            d.reopened_count += 1
            d.pause_reminders = True
            d.resolved_at = None
        d.version += 1
        _log_event(
            db,
            dispute=d,
            actor_id=actor_id,
            event_type="status_changed",
            from_status=prev,
            to_status=new_status,
            summary=(
                f"Status updated from {STATUS_LABELS.get(prev, prev)} "
                f"to {STATUS_LABELS.get(new_status, new_status)}."
            ),
            details={"resolution_notes": resolution_notes} if resolution_notes else None,
            is_customer_visible=True,
        )
    if priority is not None:
        d.priority = priority
    if resolution_notes is not None:
        d.resolution_notes = resolution_notes
    if pause_reminders is not None:
        d.pause_reminders = pause_reminders

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="dispute.updated",
        entity_type="dispute",
        entity_id=d.id,
        request_id=request_id,
        after_summary={"status": d.status, "pause_reminders": d.pause_reminders},
    )
    db.commit()
    db.refresh(d)
    return d


def recalculate_and_save_dispute(
    db: Session,
    *,
    organization_id: UUID,
    dispute_id: UUID,
    actor_id: UUID,
    line_allocations: list[dict[str, Any]] | None = None,
    manual_disputed_amount: Decimal | None = None,
    confirm_amounts: bool = False,
    full_invoice_disputed: bool = False,
    payment_allocation_ambiguous: bool = False,
    request_id: str | None = None,
) -> dict[str, Any]:
    d = _get_dispute_for_org(db, organization_id, dispute_id)
    calc = calculate_dispute_from_db(
        db,
        organization_id=organization_id,
        dispute=d,
        proposed_allocations=line_allocations,
        manual_disputed_amount=manual_disputed_amount,
        full_invoice_disputed=full_invoice_disputed,
        payment_allocation_ambiguous=payment_allocation_ambiguous,
    )
    d.calculation_basis = calc["calculation_basis"]
    d.calculation_summary_json = calc
    if calc.get("claimed_disputed_amount") is not None:
        d.disputed_amount = to_money(Decimal(calc["claimed_disputed_amount"]))
        if confirm_amounts:
            d.confirmed_disputed_amount = d.disputed_amount
    if calc.get("potentially_undisputed_amount") is not None:
        d.eligible_collection_amount = to_money(Decimal(calc["potentially_undisputed_amount"]))
    if calc.get("disputed_quantity") is not None:
        d.disputed_quantity = to_qty(calc["disputed_quantity"])

    if line_allocations is not None and d.invoice_id is not None:
        # Mark prior allocations superseded (never silently delete history)
        prev_allocs = (
            db.execute(
                select(DisputeLineAllocation).where(
                    DisputeLineAllocation.organization_id == organization_id,
                    DisputeLineAllocation.dispute_id == d.id,
                    DisputeLineAllocation.status == "active",
                )
            )
            .scalars()
            .all()
        )
        for pa_old in prev_allocs:
            pa_old.status = "superseded"
        detail_map = {
            str(ld.get("line_id")): ld for ld in calc.get("line_details", []) if ld.get("line_id")
        }
        for pa in line_allocations:
            lid = UUID(str(pa["invoice_line_item_id"])) if pa.get("invoice_line_item_id") else None
            det = detail_map.get(str(lid), {}) if lid else {}
            c_amt = to_money(Decimal(det["claimed_amount"])) if det.get("claimed_amount") else None
            db.add(
                DisputeLineAllocation(
                    organization_id=organization_id,
                    dispute_id=d.id,
                    invoice_id=d.invoice_id,
                    invoice_line_item_id=lid,
                    disputed_quantity=(
                        to_qty(pa["disputed_quantity"])
                        if pa.get("disputed_quantity") not in (None, "")
                        else None
                    ),
                    claimed_unit_price=(
                        to_money(Decimal(str(pa["claimed_unit_price"])))
                        if pa.get("claimed_unit_price") not in (None, "")
                        else None
                    ),
                    claimed_amount=c_amt,
                    confirmed_amount=c_amt if confirm_amounts else None,
                    allocation_basis=str(det.get("basis") or calc["calculation_basis"]),
                    status="active",
                )
            )

    # Invalidate stale partial recovery authorization if undisputed amount dropped below it
    if (
        d.partial_recovery_authorized
        and d.partial_recovery_authorized_amount is not None
        and (
            d.eligible_collection_amount is None
            or d.eligible_collection_amount < d.partial_recovery_authorized_amount
        )
    ):
        d.partial_recovery_authorized = False
        d.partial_recovery_authorized_amount = None

    d.version += 1
    _log_event(
        db,
        dispute=d,
        actor_id=actor_id,
        event_type="calculation_updated",
        amount=d.disputed_amount,
        summary=(
            f"Calculation updated ({calc['calculation_basis'].replace('_', ' ')}): "
            f"disputed {calc['claimed_disputed_amount'] or 'unknown'}, "
            f"undisputed {calc['potentially_undisputed_amount'] or 'review needed'}."
        ),
    )
    db.commit()
    return calc


def upload_dispute_evidence(
    db: Session,
    *,
    organization_id: UUID,
    dispute_id: UUID,
    filename: str,
    content: bytes,
    checklist_key: str = "other",
    description: str | None = None,
    uploaded_by_type: str = "user",
    uploaded_by_user_id: UUID | None = None,
    is_customer_visible: bool = True,
    is_synthetic: bool = False,
) -> dict[str, Any]:
    d = _get_dispute_for_org(db, organization_id, dispute_id)
    safe_name, mime_type, sha256_hash = validate_evidence_file(filename, content)

    # Duplicate check per dispute
    existing = db.execute(
        select(DisputeEvidence).where(
            DisputeEvidence.organization_id == organization_id,
            DisputeEvidence.dispute_id == d.id,
            DisputeEvidence.sha256_hash == sha256_hash,
            DisputeEvidence.status == "active",
        )
    ).scalar_one_or_none()
    if existing is not None:
        return {
            "id": str(existing.id),
            "original_filename": existing.original_filename,
            "duplicate": True,
            "message": "This exact document is already attached to this payment issue.",
        }

    storage = get_evidence_storage()
    ext = Path(safe_name).suffix.lower()
    storage_key = storage.put_bytes(organization_id=organization_id, extension=ext, content=content)

    ev = DisputeEvidence(
        organization_id=organization_id,
        dispute_id=d.id,
        invoice_id=d.invoice_id,
        checklist_key=checklist_key.strip()[:64] or "other",
        original_filename=safe_name,
        storage_key=storage_key,
        storage_backend=storage.backend_name,
        mime_type=mime_type,
        file_size_bytes=len(content),
        sha256_hash=sha256_hash,
        uploaded_by_type=uploaded_by_type,
        uploaded_by_user_id=uploaded_by_user_id,
        description=(description or "").strip()[:500] or None,
        is_customer_visible=is_customer_visible,
        is_synthetic=is_synthetic,
        status="active",
    )
    db.add(ev)
    db.flush()
    _log_event(
        db,
        dispute=d,
        actor_type="customer" if uploaded_by_type == "customer_portal" else "user",
        actor_id=uploaded_by_user_id,
        source=uploaded_by_type,
        event_type="evidence_uploaded",
        summary=f"Supporting document uploaded: {safe_name}.",
        details={"checklist_key": ev.checklist_key, "size_bytes": ev.file_size_bytes},
        is_customer_visible=is_customer_visible,
    )
    db.commit()
    return {
        "id": str(ev.id),
        "checklist_key": ev.checklist_key,
        "original_filename": ev.original_filename,
        "mime_type": ev.mime_type,
        "file_size_bytes": ev.file_size_bytes,
        "storage_backend": ev.storage_backend,
        "duplicate": False,
        "created_at": ev.created_at.isoformat(),
    }


def download_dispute_evidence(
    db: Session,
    *,
    organization_id: UUID,
    dispute_id: UUID,
    evidence_id: UUID,
) -> tuple[DisputeEvidence, bytes]:
    ev = db.execute(
        select(DisputeEvidence).where(
            DisputeEvidence.id == evidence_id,
            DisputeEvidence.dispute_id == dispute_id,
            DisputeEvidence.organization_id == organization_id,
            DisputeEvidence.status == "active",
        )
    ).scalar_one_or_none()
    if ev is None:
        raise NotFoundError("Evidence document not found.")
    storage = get_evidence_storage()
    data = storage.get_bytes(organization_id=organization_id, storage_key=ev.storage_key)
    return ev, data


def save_resolution_proposal(
    db: Session,
    *,
    organization_id: UUID,
    dispute_id: UUID,
    actor_id: UUID,
    option_type: str,
    title: str,
    proposed_immediate_payment: Decimal | None = None,
    estimated_replacement_cost: Decimal | None = None,
    estimated_transport_cost: Decimal | None = None,
    estimated_inspection_cost: Decimal | None = None,
    proposed_adjustment_amount: Decimal | None = None,
    expected_resolution_date: date | None = None,
    customer_agreed_payment_date: date | None = None,
    rationale: str | None = None,
    is_customer_visible: bool = False,
) -> DisputeResolutionProposal:
    d = _get_dispute_for_org(db, organization_id, dispute_id)
    prev_ver = int(
        db.execute(
            select(func.coalesce(func.max(DisputeResolutionProposal.version), 0)).where(
                DisputeResolutionProposal.organization_id == organization_id,
                DisputeResolutionProposal.dispute_id == d.id,
            )
        ).scalar_one()
    )
    prop = DisputeResolutionProposal(
        organization_id=organization_id,
        dispute_id=d.id,
        option_type=option_type.strip()[:64],
        title=title.strip()[:180],
        proposed_immediate_payment=to_money(proposed_immediate_payment)
        if proposed_immediate_payment is not None
        else None,
        estimated_replacement_cost=to_money(estimated_replacement_cost)
        if estimated_replacement_cost is not None
        else None,
        estimated_transport_cost=to_money(estimated_transport_cost)
        if estimated_transport_cost is not None
        else None,
        estimated_inspection_cost=to_money(estimated_inspection_cost)
        if estimated_inspection_cost is not None
        else None,
        proposed_adjustment_amount=to_money(proposed_adjustment_amount)
        if proposed_adjustment_amount is not None
        else None,
        expected_resolution_date=expected_resolution_date,
        customer_agreed_payment_date=customer_agreed_payment_date,
        rationale=(rationale or "").strip() or None,
        status="draft",
        is_customer_visible=is_customer_visible,
        version=prev_ver + 1,
        created_by_user_id=actor_id,
    )
    db.add(prop)
    db.flush()
    _log_event(
        db,
        dispute=d,
        actor_id=actor_id,
        event_type="proposal_created",
        amount=prop.proposed_immediate_payment,
        summary=f"Resolution proposal drafted: {prop.title}.",
        is_customer_visible=is_customer_visible,
    )
    db.commit()
    db.refresh(prop)
    return prop


def authorize_partial_recovery(
    db: Session,
    *,
    organization_id: UUID,
    dispute_id: UUID,
    actor_id: UUID,
    authorized_amount: Decimal,
    notes: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Narrowly scoped authorization to collect ONLY the verified undisputed amount."""
    d = _get_dispute_for_org(db, organization_id, dispute_id)
    if d.invoice_id is None:
        raise CollectIQError(
            "Link an invoice before authorizing partial recovery.", status_code=422
        )
    inv = db.execute(
        select(Invoice).where(
            Invoice.id == d.invoice_id,
            Invoice.organization_id == organization_id,
        )
    ).scalar_one()
    calc = calculate_dispute_from_db(db, organization_id=organization_id, dispute=d, invoice=inv)
    undisputed_raw = calc.get("potentially_undisputed_amount")
    if undisputed_raw is None:
        raise CollectIQError(
            "Confirm the disputed amount before authorizing partial payment collection.",
            code="DISPUTED_AMOUNT_UNKNOWN",
            status_code=422,
        )
    undisputed = to_money(Decimal(undisputed_raw))
    amt = to_money(authorized_amount)
    if amt <= ZERO:
        raise CollectIQError("Authorized amount must be greater than zero.", status_code=422)
    if amt > undisputed:
        raise CollectIQError(
            f"Authorized amount (₹{amt:.2f}) exceeds undisputed eligible balance "
            f"(₹{undisputed:.2f}).",
            code="EXCEEDS_UNDISPUTED_BALANCE",
            status_code=422,
        )

    # Confirm customer has not opted out
    opted_out = (
        db.execute(
            select(CommunicationConsent.id).where(
                CommunicationConsent.organization_id == organization_id,
                CommunicationConsent.customer_id == d.customer_id,
                CommunicationConsent.status.in_(["opted_out", "revoked", "denied"]),
            )
        ).first()
        is not None
    )

    d.partial_recovery_authorized = True
    d.partial_recovery_authorized_amount = amt
    d.partial_recovery_authorized_by_user_id = actor_id
    d.partial_recovery_authorized_at = datetime.now(UTC)
    d.eligible_collection_amount = undisputed
    if d.confirmed_disputed_amount is None and calc.get("claimed_disputed_amount"):
        d.confirmed_disputed_amount = to_money(Decimal(calc["claimed_disputed_amount"]))
    # Routine full-invoice reminders remain strictly PAUSED!
    d.pause_reminders = True
    d.version += 1

    # Idempotent partial-payment follow-up task (only if not opted out)
    task_id: str | None = None
    if not opted_out:
        existing_task = db.execute(
            select(CollectionTask).where(
                CollectionTask.organization_id == organization_id,
                CollectionTask.invoice_id == inv.id,
                CollectionTask.task_type == "partial_undisputed_recovery",
                CollectionTask.status == "open",
            )
        ).scalar_one_or_none()
        if existing_task is None:
            t = CollectionTask(
                organization_id=organization_id,
                customer_id=d.customer_id,
                invoice_id=inv.id,
                task_type="partial_undisputed_recovery",
                title=f"Follow up on undisputed ₹{amt:.2f} for {inv.invoice_number}",
                description=(
                    f"Authorized partial collection only. Disputed portion remains protected. "
                    f"{notes or ''}"
                ).strip(),
                scheduled_for=business_today(),
                priority="high",
                status="open",
            )
            db.add(t)
            db.flush()
            task_id = str(t.id)
        else:
            task_id = str(existing_task.id)

    _log_event(
        db,
        dispute=d,
        actor_id=actor_id,
        event_type="partial_recovery_authorized",
        amount=amt,
        summary=(
            f"Approved partial payment request for ₹{amt:.2f} undisputed balance. "
            "Full-invoice reminders remain paused."
        ),
        is_customer_visible=False,
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="dispute.partial_recovery_authorized",
        entity_type="dispute",
        entity_id=d.id,
        request_id=request_id,
        after_summary={"authorized_amount": f"{amt:.2f}", "full_reminders_paused": True},
    )
    db.commit()
    return {
        "dispute_id": str(d.id),
        "partial_recovery_authorized": True,
        "authorized_amount": f"{amt:.2f}",
        "full_invoice_reminders_paused": True,
        "follow_up_task_id": task_id,
        "customer_opted_out": opted_out,
    }


def draft_dispute_message(
    db: Session,
    *,
    organization_id: UUID,
    dispute_id: UUID,
    actor_id: UUID,
    language: str = "english",
    tone: str = "professional",
    manual_body: str | None = None,
    subject: str | None = None,
    provider: LLMProvider | None = None,
) -> dict[str, Any]:
    """Generate an AI communication draft when configured, or save a manual draft honestly."""
    d = _get_dispute_for_org(db, organization_id, dispute_id)
    cust = db.execute(select(Customer).where(Customer.id == d.customer_id)).scalar_one()
    inv = (
        db.execute(select(Invoice).where(Invoice.id == d.invoice_id)).scalar_one_or_none()
        if d.invoice_id
        else None
    )

    if manual_body is not None and manual_body.strip():
        body_text = manual_body.strip()
        prov_name = "manual"
        model_name: str | None = None
        ai_status = "manual"
    else:
        llm = provider or get_llm_provider()
        if not llm.is_configured:
            return {
                "ai_status": "unavailable",
                "message": (
                    "AI drafting is currently unavailable because no AI provider is configured. "
                    "You can write and save a manual response below."
                ),
                "communication": None,
            }
        calc = calculate_dispute_from_db(
            db, organization_id=organization_id, dispute=d, invoice=inv
        )
        ctx_payload = {
            "customer_name": cust.display_name,
            "invoice_number": inv.invoice_number if inv else None,
            "category": d.category,
            "dispute_description": d.description[:400],
            "outstanding_balance": calc.get("outstanding_balance"),
            "disputed_amount": calc.get("claimed_disputed_amount"),
            "eligible_undisputed_amount": calc.get("potentially_undisputed_amount"),
            "language": language,
            "tone": tone,
        }
        try:
            resp = llm.answer_question(
                question=(
                    f"Draft a concise B2B collections & dispute-resolution reply in {language} "
                    f"with a {tone} tone. Ask for any missing evidence and politely ask if the "
                    f"verified undisputed balance can be confirmed. NEVER promise replacements, "
                    f"credits, refunds, or discounts without authorization. "
                    f"Output ONLY the message body text."
                ),
                context_summary=ctx_payload,
            )
            body_text = resp.raw_text.strip()
            prov_name = resp.provider_name
            model_name = resp.model_name
            ai_status = "ai_drafted"
        except (LLMNotConfiguredError, CollectIQError):
            return {
                "ai_status": "unavailable",
                "message": (
                    "AI provider could not generate a draft right now. Write a manual reply below."
                ),
                "communication": None,
            }

    comm = DisputeCommunication(
        organization_id=organization_id,
        dispute_id=d.id,
        language=language.strip().lower()[:24],
        tone=tone.strip().lower()[:32],
        subject=(subject or f"Regarding {inv.invoice_number if inv else 'your invoice'}")[:200],
        body_text=body_text,
        provider_name=prov_name,
        model_name=model_name,
        payload_sha256=_sha256_text(body_text),
        status="draft",
        created_by_user_id=actor_id,
    )
    db.add(comm)
    db.flush()
    _log_event(
        db,
        dispute=d,
        actor_id=actor_id,
        event_type="communication_drafted",
        summary=f"Communication draft prepared ({language}, {tone}, {prov_name}).",
    )
    db.commit()
    return {
        "ai_status": ai_status,
        "communication": {
            "id": str(comm.id),
            "language": comm.language,
            "tone": comm.tone,
            "subject": comm.subject,
            "body_text": comm.body_text,
            "provider_name": comm.provider_name,
            "status": comm.status,
            "created_at": comm.created_at.isoformat(),
        },
    }


def update_dispute_communication(
    db: Session,
    *,
    organization_id: UUID,
    dispute_id: UUID,
    comm_id: UUID,
    actor_id: UUID,
    body_text: str,
) -> dict[str, Any]:
    """Edit draft; strictly INVALIDATES prior approval if content changed!"""
    comm = db.execute(
        select(DisputeCommunication).where(
            DisputeCommunication.id == comm_id,
            DisputeCommunication.dispute_id == dispute_id,
            DisputeCommunication.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if comm is None:
        raise NotFoundError("Communication draft not found.")
    new_text = body_text.strip()
    new_hash = _sha256_text(new_text)
    invalidated = False
    if new_hash != comm.payload_sha256 and comm.status in {"approved", "pending_approval"}:
        invalidated = True
        if comm.approval_request_id is not None:
            appr = db.execute(
                select(ApprovalRequest).where(ApprovalRequest.id == comm.approval_request_id)
            ).scalar_one_or_none()
            if appr is not None and appr.status in {"pending", "completed"}:
                appr.status = "cancelled"
                appr.failure_reason = "Communication draft edited after submission/approval."
        comm.status = "draft"
    comm.body_text = new_text
    comm.payload_sha256 = new_hash
    db.commit()
    return {
        "id": str(comm.id),
        "body_text": comm.body_text,
        "status": comm.status,
        "approval_invalidated": invalidated,
    }


def submit_dispute_for_approval(
    db: Session,
    *,
    organization_id: UUID,
    dispute_id: UUID,
    actor_id: UUID,
    action_type: str,
    payload: dict[str, Any],
    explanation: str,
    request_id: str | None = None,
) -> ApprovalRequest:
    from app.agent.orchestrator import create_approval_request

    d = _get_dispute_for_org(db, organization_id, dispute_id)
    appr = create_approval_request(
        db,
        organization_id=organization_id,
        requested_by_type="user",
        requested_by_user_id=actor_id,
        action_type=action_type,
        customer_id=d.customer_id,
        invoice_id=d.invoice_id,
        related_entity_type="dispute",
        related_entity_id=str(d.id),
        payload=payload,
        explanation=explanation,
        risk_level="high",
        request_id=request_id,
    )
    if action_type == "draft_customer_message" and payload.get("communication_id"):
        comm = db.execute(
            select(DisputeCommunication).where(
                DisputeCommunication.id == UUID(str(payload["communication_id"])),
                DisputeCommunication.organization_id == organization_id,
            )
        ).scalar_one_or_none()
        if comm is not None:
            comm.approval_request_id = appr.id
            comm.status = "pending_approval"
    _log_event(
        db,
        dispute=d,
        actor_id=actor_id,
        event_type="approval_requested",
        summary=f"Submitted for manager approval: {explanation}",
        approval_request_id=appr.id,
    )
    db.commit()
    return appr


def get_dispute_financial_impact(
    db: Session,
    *,
    organization_id: UUID,
    dispute_id: UUID,
) -> dict[str, Any]:
    """Return cash-flow & Collection Planner impact summary without mutating any ledger rows."""
    d = _get_dispute_for_org(db, organization_id, dispute_id)
    inv = (
        db.execute(select(Invoice).where(Invoice.id == d.invoice_id)).scalar_one_or_none()
        if d.invoice_id
        else None
    )
    calc = calculate_dispute_from_db(db, organization_id=organization_id, dispute=d, invoice=inv)

    affected_goals: list[dict[str, Any]] = []
    if inv is not None:
        plan_rows = db.execute(
            select(CollectionGoal, CollectionPlan, CollectionPlanItem)
            .join(CollectionPlan, CollectionPlan.goal_id == CollectionGoal.id)
            .join(CollectionPlanItem, CollectionPlanItem.plan_id == CollectionPlan.id)
            .where(
                CollectionGoal.organization_id == organization_id,
                CollectionGoal.status == "active",
                CollectionPlan.is_current.is_(True),
                CollectionPlanItem.invoice_id == inv.id,
            )
        ).all()
        disp_val = (
            to_money(Decimal(calc["claimed_disputed_amount"]))
            if calc.get("claimed_disputed_amount")
            else ZERO
        )
        undisp_val = (
            to_money(Decimal(calc["potentially_undisputed_amount"]))
            if calc.get("potentially_undisputed_amount")
            else None
        )
        for goal, plan, item in plan_rows:
            prev_req = to_money(item.requested_amount)
            new_elig = min(prev_req, undisp_val) if undisp_val is not None else ZERO
            affected_goals.append(
                {
                    "goal_id": str(goal.id),
                    "goal_name": goal.name,
                    "plan_version": plan.version,
                    "previously_planned_amount": f"{prev_req:.2f}",
                    "eligible_after_dispute": f"{new_elig:.2f}",
                    "potential_additional_gap": f"{max(ZERO, prev_req - new_elig):.2f}",
                    "disputed_amount": f"{disp_val:.2f}",
                    "needs_replan": True,
                }
            )

    return {
        "dispute_id": str(d.id),
        "invoice_number": inv.invoice_number if inv else None,
        "financial_breakdown": calc,
        "affected_collection_goals": affected_goals,
        "cash_flow_note": (
            "Undisputed amounts are eligible for follow-up once verified, but are NOT treated "
            "as guaranteed incoming cash in forecasts."
        ),
    }


def analyse_dispute_message(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    raw_text: str,
    customer_id: UUID | None = None,
    invoice_id: UUID | None = None,
    message_timestamp: datetime | None = None,
    provider: LLMProvider | None = None,
) -> dict[str, Any]:
    """Extract detailed dispute + promise info safely (NEVER lets LLM invent balances)."""
    inj = detect_prompt_injection(raw_text)
    if inj["flagged"]:
        return {
            "ai_status": "blocked_untrusted_instruction",
            "prompt_injection_guard": inj,
            "requires_human_review": True,
            "message": (
                "Customer message contained instruction-like patterns and was blocked "
                "from autonomous actions."
            ),
            "extraction": None,
            "calculated_financials": None,
        }

    # Resolve matching invoice from explicit ID or invoice references inside text
    matched_inv: Invoice | None = None
    if invoice_id is not None:
        matched_inv = db.execute(
            select(Invoice).where(
                Invoice.id == invoice_id,
                Invoice.organization_id == organization_id,
            )
        ).scalar_one_or_none()
    if matched_inv is None:
        refs = extract_invoice_references(raw_text)
        if refs:
            matched_inv = db.execute(
                select(Invoice).where(
                    Invoice.organization_id == organization_id,
                    Invoice.invoice_number.in_(refs),
                )
            ).scalar_one_or_none()

    llm = provider or get_llm_provider()
    if not llm.is_configured:
        return {
            "ai_status": "unavailable",
            "message": (
                "AI provider is not configured. Use the manual payment issue form to enter "
                "disputed quantity, category, and amounts directly."
            ),
            "explicit_amounts_detected": [f"{a:.2f}" for a in parse_inr_amounts(raw_text)],
            "invoice_references_detected": extract_invoice_references(raw_text),
            "matched_invoice_id": str(matched_inv.id) if matched_inv else None,
            "matched_invoice_number": matched_inv.invoice_number if matched_inv else None,
            "extraction": None,
            "calculated_financials": None,
        }

    ts = message_timestamp or datetime.now(UTC)
    ctx_summary: dict[str, Any] = {
        "as_of_timestamp": ts.isoformat(),
        "matched_invoice_number": matched_inv.invoice_number if matched_inv else None,
    }
    try:
        analysis, resp = llm.analyze_message(
            raw_text=raw_text,
            message_timestamp_iso=ts.isoformat(),
            context_summary=ctx_summary,
        )
    except LLMNotConfiguredError:
        return {
            "ai_status": "unavailable",
            "message": "AI provider is not configured. Proceed with manual entry.",
            "extraction": None,
            "calculated_financials": None,
        }

    # Deterministically verify relative dates & explicit amounts (never trust LLM math!)
    explicit_amounts = {q_money(a) for a in parse_inr_amounts(raw_text)}
    disputes_out: list[dict[str, Any]] = []
    for dx in analysis.disputes:
        exp_amt = dx.explicit_disputed_amount or dx.disputed_amount
        if exp_amt is not None and q_money(exp_amt) not in explicit_amounts:
            exp_amt = None
        cats = [normalize_dispute_category(c) for c in (dx.categories or [dx.category])]
        disputes_out.append(
            {
                "category": normalize_dispute_category(dx.category),
                "categories": list(dict.fromkeys(cats)),
                "explanation": dx.explanation,
                "disputed_quantity": str(dx.disputed_quantity) if dx.disputed_quantity else None,
                "total_quantity_mentioned": (
                    str(dx.total_quantity_mentioned) if dx.total_quantity_mentioned else None
                ),
                "explicit_disputed_amount": f"{exp_amt:.2f}" if exp_amt is not None else None,
                "requested_resolution": dx.requested_resolution,
                "evidence_provided": dx.evidence_provided,
                "supporting_text": dx.supporting_text or raw_text[:400],
            }
        )

    promises_out: list[dict[str, Any]] = []
    for px in analysis.promises:
        p_amt = (
            px.amount
            if (px.amount is not None and q_money(px.amount) in explicit_amounts)
            else None
        )
        r_date, r_note = (
            resolve_relative_date_ist(px.raw_date_phrase, ts)
            if px.raw_date_phrase
            else (None, "No payment date stated.")
        )
        promises_out.append(
            {
                "explicit_promised_amount": f"{p_amt:.2f}" if p_amt is not None else None,
                "promise_expression": px.promise_expression,
                "relative_payment_date": px.raw_date_phrase,
                "resolved_payment_date": r_date.isoformat() if r_date else None,
                "date_derivation_note": r_note,
                "is_conditional": px.is_conditional,
            }
        )

    # Calculate authoritative disputed/undisputed amounts using DB line items when possible!
    calc_result: dict[str, Any] | None = None
    if matched_inv is not None:
        inv_lines = (
            db.execute(
                select(InvoiceLineItem)
                .where(
                    InvoiceLineItem.organization_id == organization_id,
                    InvoiceLineItem.invoice_id == matched_inv.id,
                )
                .order_by(InvoiceLineItem.line_number.asc())
            )
            .scalars()
            .all()
        )
        dummy_disp = Dispute(
            organization_id=organization_id,
            customer_id=matched_inv.customer_id,
            invoice_id=matched_inv.id,
            category=disputes_out[0]["category"] if disputes_out else "other",
            description=raw_text[:200],
        )
        first_qty = disputes_out[0]["disputed_quantity"] if disputes_out else None
        first_exp_amt = (
            Decimal(disputes_out[0]["explicit_disputed_amount"])
            if disputes_out and disputes_out[0]["explicit_disputed_amount"]
            else None
        )
        if len(inv_lines) == 1 and first_qty is not None:
            calc_result = calculate_dispute_from_db(
                db,
                organization_id=organization_id,
                dispute=dummy_disp,
                invoice=matched_inv,
                proposed_allocations=[
                    {
                        "invoice_line_item_id": str(inv_lines[0].id),
                        "disputed_quantity": first_qty,
                    }
                ],
            )
        elif first_exp_amt is not None:
            calc_result = calculate_dispute_from_db(
                db,
                organization_id=organization_id,
                dispute=dummy_disp,
                invoice=matched_inv,
                manual_disputed_amount=first_exp_amt,
            )
        else:
            calc_result = calculate_dispute_from_db(
                db,
                organization_id=organization_id,
                dispute=dummy_disp,
                invoice=matched_inv,
            )

    return {
        "ai_status": "analyzed",
        "provider": resp.provider_name,
        "model": resp.model_name,
        "matched_invoice_id": str(matched_inv.id) if matched_inv else None,
        "matched_invoice_number": matched_inv.invoice_number if matched_inv else None,
        "matched_customer_id": str(matched_inv.customer_id) if matched_inv else None,
        "requires_human_review": True,
        "ledger_impact": "No automatic change",
        "extraction": {
            "language": analysis.language,
            "intents": [i.model_dump(mode="json") for i in analysis.intents],
            "disputes": disputes_out,
            "promises": promises_out,
            "uncertainty_notes": analysis.uncertainty_notes,
            "recommended_next_action": analysis.recommended_next_action,
            "raw_message": raw_text,
        },
        "calculated_financials": calc_result,
    }


def record_payment_on_disputed_invoice(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
    amount: Decimal,
    is_reversal: bool = False,
    actor_id: UUID | None = None,
) -> None:
    """Keep active dispute eligible balances & timeline synchronized on payment/reversal."""
    active_disputes = (
        db.execute(
            select(Dispute).where(
                Dispute.organization_id == organization_id,
                Dispute.invoice_id == invoice_id,
                Dispute.status.in_(ACTIVE_DISPUTE_STATUSES),
            )
        )
        .scalars()
        .all()
    )
    if not active_disputes:
        return
    inv = db.execute(select(Invoice).where(Invoice.id == invoice_id)).scalar_one_or_none()
    if inv is None:
        return
    for d in active_disputes:
        calc = calculate_dispute_from_db(
            db, organization_id=organization_id, dispute=d, invoice=inv
        )
        if calc.get("potentially_undisputed_amount") is not None:
            new_elig = to_money(Decimal(calc["potentially_undisputed_amount"]))
            d.eligible_collection_amount = new_elig
            if (
                d.partial_recovery_authorized
                and d.partial_recovery_authorized_amount is not None
                and new_elig < d.partial_recovery_authorized_amount
            ):
                d.partial_recovery_authorized_amount = new_elig if new_elig > ZERO else None
                if new_elig == ZERO:
                    d.partial_recovery_authorized = False
        verb = "reversed" if is_reversal else "verified"
        _log_event(
            db,
            dispute=d,
            actor_type="system",
            actor_id=actor_id,
            source="payments",
            event_type="payment_reversed" if is_reversal else "payment_verified",
            amount=amount,
            summary=f"Payment of ₹{to_money(amount):.2f} {verb} on this invoice.",
            is_customer_visible=True,
        )
