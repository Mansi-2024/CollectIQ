"""MSME Payment Protection Assistant grounded in MSMED Act, 2006 (Sections 15–19).

Authoritative references:
- Ministry of MSME / Samadhaan Portal: https://samadhaan.msme.gov.in/
- Udyam Registration Portal: https://udyamregistration.gov.in/
- Reserve Bank of India (Bank Rate notifications): https://www.rbi.org.in/

CRITICAL SAFEGUARDS:
- Does NOT apply the 45-day rule indiscriminately to Medium, trading-only, or unregistered firms.
- Does NOT claim a hardcoded RBI Bank Rate is live/authoritative — accepts explicit user-entered
  rate & effective date for INDICATIVE calculations only.
- Does NOT issue legal threats, file complaints, or provide definitive legal advice.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent_recovery import Conversation, Dispute, PaymentCommitment
from app.models.enums import InvoiceStatus
from app.models.receivables import Customer, Invoice
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES

OFFICIAL_RESOURCES = [
    {
        "title": "MSME Samadhaan — Delayed Payment Monitoring Portal",
        "url": "https://samadhaan.msme.gov.in/",
        "scope": "Official Ministry of MSME portal for MSE delayed-payment references.",
    },
    {
        "title": "Udyam Registration Portal",
        "url": "https://udyamregistration.gov.in/",
        "scope": (
            "Verify Micro / Small enterprise classification & activity (manufacturing/services)."
        ),
    },
    {
        "title": "Reserve Bank of India — Bank Rate",
        "url": "https://www.rbi.org.in/",
        "scope": "Verify the current notified RBI Bank Rate (NOT the Repo Rate) for Sec. 16.",
    },
]


def evaluate_eligibility(
    *,
    enterprise_class: str,
    has_udyam_registration: bool,
    activity_type: str,
) -> dict[str, Any]:
    """Check statutory MSE eligibility strictly under MSMED Act, 2006."""
    cls_norm = enterprise_class.strip().lower()
    act_norm = activity_type.strip().lower()
    checks = [
        {
            "item": "Enterprise class is Micro or Small (not Medium)",
            "passed": cls_norm in {"micro", "small"},
        },
        {
            "item": "Valid Udyam Registration held prior to supply",
            "passed": bool(has_udyam_registration),
        },
        {
            "item": "Core activity is Manufacturing or Services (not trading-only)",
            "passed": act_norm in {"manufacturing", "services"},
        },
    ]
    all_ok = all(c["passed"] for c in checks)
    return {
        "eligible_for_review": all_ok,
        "status": "eligible_indicative" if all_ok else "ineligible_or_unverified",
        "enterprise_class": cls_norm,
        "activity_type": act_norm,
        "checklist": checks,
        "note": (
            "Preliminary checklist passed for internal legal review (not legal advice)."
            if all_ok
            else (
                "MSMED Act Section 15–18 protections generally apply only to Udyam-registered "
                "Micro & Small manufacturing/service enterprises."
            )
        ),
    }


def calculate_msmed_indicative_interest(
    *,
    principal: Decimal,
    acceptance_date: date,
    agreed_credit_days: int | None,
    has_written_agreement: bool,
    as_of_date: date,
    rbi_bank_rate_annual_pct: Decimal,
    rate_effective_note: str = "User-supplied RBI Bank Rate (verify on rbi.org.in)",
) -> dict[str, Any]:
    """Indicative MSMED Act Section 15 deadline & Section 16 monthly-compounded interest."""
    p = to_money(principal)
    if has_written_agreement and agreed_credit_days is not None:
        # Section 15 caps agreed written period at 45 days from acceptance/deemed acceptance
        statutory_days = min(45, max(0, agreed_credit_days))
        rule_used = "Section 15 — written agreement (capped at 45 days from acceptance)"
    else:
        statutory_days = 15
        rule_used = "Section 15 — no written agreement (15 days from acceptance)"

    appointed_due_date = acceptance_date + timedelta(days=statutory_days)
    delay_days = max(0, (as_of_date - appointed_due_date).days)

    annual_penalty_pct = (rbi_bank_rate_annual_pct * Decimal("3")).quantize(Decimal("0.0001"))
    monthly_rate = (annual_penalty_pct / Decimal("100")) / Decimal("12")

    interest = ZERO
    full_months = 0
    rem_days = 0
    if delay_days > 0 and p > ZERO and annual_penalty_pct > ZERO:
        full_months = delay_days // 30
        rem_days = delay_days % 30
        # Compound interest with monthly rests (Section 16)
        compounded = p * ((Decimal("1") + monthly_rate) ** full_months)
        if rem_days > 0:
            prorata = monthly_rate * Decimal(rem_days) / Decimal("30")
            compounded = compounded * (Decimal("1") + prorata)
        interest = (compounded - p).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    total_indicative = (p + interest).quantize(Decimal("0.01"))
    return {
        "indicative_only": True,
        "principal": f"{p:.2f}",
        "acceptance_date": acceptance_date.isoformat(),
        "statutory_days_applied": statutory_days,
        "statutory_due_date": appointed_due_date.isoformat(),
        "rule_applied": rule_used,
        "as_of_date": as_of_date.isoformat(),
        "days_beyond_statutory_due": delay_days,
        "rbi_bank_rate_annual_pct": f"{rbi_bank_rate_annual_pct:.2f}",
        "section16_multiplier": 3,
        "effective_annual_interest_pct": f"{annual_penalty_pct:.2f}",
        "rate_effective_note": rate_effective_note,
        "completed_months_compounded": full_months,
        "remaining_days_prorata": rem_days,
        "indicative_interest": f"{interest:.2f}",
        "indicative_total_recoverable": f"{total_indicative:.2f}",
        "legal_disclaimer": (
            "INDICATIVE ESTIMATE ONLY — NOT LEGAL ADVICE. Verify acceptance date, written "
            "contract, Udyam validity, and official RBI Bank Rate with a qualified advisor "
            "before initiating any formal MSME Samadhaan / MSEFC reference."
        ),
    }


def evaluate_msme_portfolio(
    db: Session,
    *,
    organization_id: UUID,
    enterprise_class: str = "unknown",
    has_udyam_registration: bool = False,
    activity_type: str = "manufacturing",
    has_written_agreement: bool = True,
    rbi_bank_rate_annual_pct: Decimal = Decimal("6.75"),
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Review open invoices for statutory deadline indicators & evidence readiness."""
    today = business_today(timezone_name)
    eligibility = evaluate_eligibility(
        enterprise_class=enterprise_class,
        has_udyam_registration=has_udyam_registration,
        activity_type=activity_type,
    )

    open_invoices = db.execute(
        select(Invoice, Customer.display_name)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(
            Invoice.organization_id == organization_id,
            Invoice.outstanding_amount > ZERO,
            Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
        )
        .order_by(Invoice.invoice_date.asc())
    ).all()

    disputed_ids = {
        row[0]
        for row in db.execute(
            select(Dispute.invoice_id).where(
                Dispute.organization_id == organization_id,
                Dispute.invoice_id.is_not(None),
                Dispute.status.in_(["open", "under_investigation", "waiting_for_customer"]),
            )
        ).all()
        if row[0] is not None
    }
    promise_counts: dict[UUID, int] = {}
    for row in db.execute(
        select(PaymentCommitment.invoice_id).where(
            PaymentCommitment.organization_id == organization_id,
            PaymentCommitment.invoice_id.is_not(None),
        )
    ).all():
        if row[0] is not None:
            promise_counts[row[0]] = promise_counts.get(row[0], 0) + 1

    conv_counts: dict[UUID, int] = {}
    for row in db.execute(
        select(Conversation.customer_id).where(
            Conversation.organization_id == organization_id,
            Conversation.customer_id.is_not(None),
        )
    ).all():
        if row[0] is not None:
            conv_counts[row[0]] = conv_counts.get(row[0], 0) + 1

    items: list[dict[str, Any]] = []
    past_statutory_count = 0
    approaching_count = 0

    for inv, cust_name in open_invoices:
        agreed_terms = max(0, (inv.due_date - inv.invoice_date).days)
        # Note: invoice_date used strictly as indicative proxy because delivery/acceptance date
        # is not stored on the core invoice row; explicitly flagged for human verification!
        calc = calculate_msmed_indicative_interest(
            principal=to_money(inv.outstanding_amount),
            acceptance_date=inv.invoice_date,
            agreed_credit_days=agreed_terms,
            has_written_agreement=has_written_agreement,
            as_of_date=today,
            rbi_bank_rate_annual_pct=rbi_bank_rate_annual_pct,
        )
        stat_due = date.fromisoformat(calc["statutory_due_date"])
        days_left = (stat_due - today).days
        is_disputed = inv.id in disputed_ids

        if not eligibility["eligible_for_review"]:
            indicator = "eligibility_unverified"
        elif is_disputed:
            indicator = "disputed_review_required"
        elif days_left < 0:
            indicator = "past_statutory_deadline"
            past_statutory_count += 1
        elif days_left <= 10:
            indicator = "approaching_deadline"
            approaching_count += 1
        else:
            indicator = "within_window"

        items.append(
            {
                "invoice_id": str(inv.id),
                "invoice_number": inv.invoice_number,
                "customer_name": cust_name,
                "invoice_date": inv.invoice_date.isoformat(),
                "acceptance_date_verified": False,
                "contractual_due_date": inv.due_date.isoformat(),
                "indicative_statutory_due_date": calc["statutory_due_date"],
                "days_to_statutory_due": days_left,
                "outstanding_amount": f"{to_money(inv.outstanding_amount):.2f}",
                "indicative_interest": calc["indicative_interest"]
                if eligibility["eligible_for_review"]
                else "0.00",
                "indicator": indicator,
                "has_active_dispute": is_disputed,
                "evidence_summary": {
                    "commitments_logged": promise_counts.get(inv.id, 0),
                    "customer_conversations": conv_counts.get(inv.customer_id, 0),
                    "needs_delivery_acceptance_proof": True,
                },
            }
        )

    return {
        "as_of_date": today.isoformat(),
        "eligibility": eligibility,
        "rbi_bank_rate_annual_pct_assumed": f"{rbi_bank_rate_annual_pct:.2f}",
        "past_statutory_deadline_count": past_statutory_count,
        "approaching_deadline_count": approaching_count,
        "official_resources": OFFICIAL_RESOURCES,
        "disclaimer": (
            "Uses invoice_date strictly as an indicative proxy for acceptance date. Verify "
            "actual delivery/acceptance proof, written agreement, Udyam validity, and official "
            "RBI Bank Rate before any escalation. CollectIQ never issues legal threats."
        ),
        "items": items,
    }
