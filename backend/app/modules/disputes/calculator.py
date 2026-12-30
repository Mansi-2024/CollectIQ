"""Pure-Decimal Disputed & Undisputed Amount Calculation Engine.

Design invariants:
- Strictly `Decimal` arithmetic rounded `ROUND_HALF_UP` to `0.01` (INR paise).
- NEVER infers unit prices or product quantities from an invoice total alone.
- NEVER treats an unknown disputed amount as `0.00` (returns `None` + `requires_review=True`).
- NEVER mutates invoice ledger balances when calculating or logging a dispute.
- Validates against negative quantities, quantities exceeding line quantity,
  overlapping active dispute allocations, and disputed totals exceeding remaining balance.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import CollectIQError
from app.models.agent_recovery import Dispute
from app.models.dispute_resolution import DisputeLineAllocation, InvoiceLineItem
from app.models.receivables import Invoice
from app.modules.receivables.money import ZERO, to_money

QTY_QUANT = Decimal("0.001")
MONEY_QUANT = Decimal("0.01")

ACTIVE_DISPUTE_STATUSES = {
    "open",
    "needs_review",
    "waiting_for_evidence",
    "under_investigation",
    "resolution_proposed",
    "waiting_for_customer",
    "partially_resolved",
    "reopened",
}

DISPUTE_CATEGORIES = (
    "damaged_goods",
    "quantity_mismatch",
    "missing_items",
    "pricing_mismatch",
    "quality_complaint",
    "incorrect_invoice",
    "tax_discrepancy",
    "discount_disagreement",
    "delivery_delay",
    "duplicate_invoice",
    "payment_already_made",
    "missing_documents",
    "product_return_request",
    "service_dissatisfaction",
    "other",
)

# Backwards-compatible aliases from earlier phases
CATEGORY_ALIASES = {
    "price_mismatch": "pricing_mismatch",
    "quality_issue": "quality_complaint",
    "quality_defect": "quality_complaint",
    "gst_mismatch": "tax_discrepancy",
    "gst_discrepancy": "tax_discrepancy",
    "delivery_issue": "delivery_delay",
    "delivery_missing": "missing_documents",
    "already_paid_claim": "payment_already_made",
    "pricing_error": "pricing_mismatch",
    "general_invoice_dispute": "other",
}


def normalize_dispute_category(raw: str | None) -> str:
    if not raw:
        return "other"
    key = raw.strip().lower().replace(" ", "_").replace("-", "_")
    if key in DISPUTE_CATEGORIES:
        return key
    return CATEGORY_ALIASES.get(key, "other")


def to_qty(value: Decimal | int | str) -> Decimal:
    if isinstance(value, float):
        raise CollectIQError("Use Decimal or string for quantities, not float.", status_code=422)
    q = Decimal(str(value)).quantize(QTY_QUANT, rounding=ROUND_HALF_UP)
    if q < ZERO:
        raise CollectIQError(
            "Quantity cannot be negative.", code="INVALID_QUANTITY", status_code=422
        )
    return q


def q_money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class LineCalcInput:
    line_id: str | None
    description: str
    quantity: Decimal
    unit_price: Decimal
    discount_pct: Decimal = ZERO
    discount_amount: Decimal = ZERO
    tax_rate_pct: Decimal = ZERO
    tax_amount: Decimal = ZERO
    final_line_amount: Decimal | None = None
    disputed_quantity: Decimal | None = None
    claimed_unit_price: Decimal | None = None
    manual_claimed_amount: Decimal | None = None
    already_disputed_qty: Decimal = ZERO
    already_disputed_amount: Decimal = ZERO


def compute_line_final_amount(
    *,
    quantity: Decimal,
    unit_price: Decimal,
    discount_pct: Decimal = ZERO,
    discount_amount: Decimal = ZERO,
    tax_rate_pct: Decimal = ZERO,
    tax_amount: Decimal = ZERO,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return `(discount_amount, tax_amount, final_line_amount)` strictly with Decimal."""
    qty = to_qty(quantity)
    if qty <= ZERO:
        raise CollectIQError("Line quantity must be greater than zero.", status_code=422)
    price = to_money(unit_price)
    if price < ZERO:
        raise CollectIQError("Unit price cannot be negative.", status_code=422)
    gross = q_money(qty * price)

    disc = to_money(discount_amount)
    if disc == ZERO and discount_pct > ZERO:
        disc = q_money(gross * (Decimal(str(discount_pct)) / Decimal("100")))
    if disc > gross:
        raise CollectIQError("Line discount cannot exceed line gross value.", status_code=422)
    taxable = q_money(gross - disc)

    tax = to_money(tax_amount)
    if tax == ZERO and tax_rate_pct > ZERO:
        tax = q_money(taxable * (Decimal(str(tax_rate_pct)) / Decimal("100")))

    final_amt = q_money(taxable + tax)
    return disc, tax, final_amt


def compute_dispute_breakdown(
    *,
    invoice_total: Decimal,
    paid_amount: Decimal,
    credit_notes_amount: Decimal,
    tds_deducted_amount: Decimal = ZERO,
    other_active_disputed_amount: Decimal = ZERO,
    lines: list[LineCalcInput] | None = None,
    manual_disputed_amount: Decimal | None = None,
    full_invoice_disputed: bool = False,
    payment_allocation_ambiguous: bool = False,
) -> dict[str, Any]:
    """Calculate disputed vs potentially undisputed amounts deterministically.

    Returns exact string-encoded INR figures (never floats). If disputed amount cannot be
    determined from verified line items or explicit manual entry, returns
    `claimed_disputed_amount: None` and `eligible_collection_amount: None` with
    `requires_review: True`.
    """
    inv_total = to_money(invoice_total)
    paid = to_money(paid_amount)
    credits = to_money(credit_notes_amount)
    tds = to_money(tds_deducted_amount)
    other_disp = to_money(other_active_disputed_amount)

    outstanding = max(ZERO, q_money(inv_total - credits - tds - paid))
    remaining_unclaimed_pool = max(ZERO, q_money(outstanding - other_disp))

    flags: list[str] = []
    line_details: list[dict[str, Any]] = []
    calculation_basis = "unknown"
    claimed_disputed: Decimal | None = None
    confirmed_unit_info: str | None = None
    total_disputed_qty = ZERO
    has_pricing_claim = False

    if full_invoice_disputed:
        claimed_disputed = remaining_unclaimed_pool
        calculation_basis = "full_invoice"
        flags.append("Entire remaining invoice balance is under dispute.")
    elif lines:
        running = ZERO
        all_resolved = True
        for ln in lines:
            qty = to_qty(ln.quantity)
            if qty <= ZERO:
                raise CollectIQError("Invoice line quantity must be > 0.", status_code=422)
            final_amt = (
                to_money(ln.final_line_amount)
                if ln.final_line_amount is not None
                else compute_line_final_amount(
                    quantity=qty,
                    unit_price=ln.unit_price,
                    discount_pct=ln.discount_pct,
                    discount_amount=ln.discount_amount,
                    tax_rate_pct=ln.tax_rate_pct,
                    tax_amount=ln.tax_amount,
                )[2]
            )
            eff_final_unit = final_amt / qty

            if ln.disputed_quantity is not None:
                dq = to_qty(ln.disputed_quantity)
                avail_qty = qty - to_qty(ln.already_disputed_qty)
                if dq > qty:
                    raise CollectIQError(
                        f"Disputed quantity ({dq}) exceeds invoice quantity ({qty}) "
                        f"for '{ln.description}'.",
                        code="DISPUTED_QTY_EXCEEDS_LINE",
                        status_code=422,
                    )
                if dq > avail_qty:
                    raise CollectIQError(
                        f"Overlapping dispute quantity: only {avail_qty} units remain "
                        f"undisputed for '{ln.description}'.",
                        code="OVERLAPPING_DISPUTE_QTY",
                        status_code=422,
                    )
                line_amt = q_money(eff_final_unit * dq)
                total_disputed_qty += dq
                running = q_money(running + line_amt)
                basis = "line_item_verified"
                line_details.append(
                    {
                        "line_id": ln.line_id,
                        "description": ln.description,
                        "line_quantity": f"{qty:.3f}",
                        "final_line_amount": f"{final_amt:.2f}",
                        "effective_final_unit_price": f"{q_money(eff_final_unit):.2f}",
                        "disputed_quantity": f"{dq:.3f}",
                        "claimed_amount": f"{line_amt:.2f}",
                        "basis": basis,
                    }
                )
            elif ln.claimed_unit_price is not None:
                has_pricing_claim = True
                billed_p = to_money(ln.unit_price)
                claimed_p = to_money(ln.claimed_unit_price)
                if claimed_p < ZERO:
                    raise CollectIQError("Claimed unit price cannot be negative.", status_code=422)
                if claimed_p >= billed_p:
                    raise CollectIQError(
                        "Claimed agreed price must be lower than billed unit price.",
                        code="INVALID_PRICING_CLAIM",
                        status_code=422,
                    )
                # Pro-rate line discount & tax proportionally on the claimed unit delta
                unit_diff = billed_p - claimed_p
                base_gross = q_money(qty * billed_p)
                disc_ratio = (
                    (to_money(ln.discount_amount) / base_gross)
                    if (base_gross > ZERO and to_money(ln.discount_amount) > ZERO)
                    else (Decimal(str(ln.discount_pct)) / Decimal("100"))
                )
                net_diff = q_money(qty * unit_diff * (Decimal("1") - disc_ratio))
                tax_factor = (
                    (Decimal("1") + (Decimal(str(ln.tax_rate_pct)) / Decimal("100")))
                    if ln.tax_rate_pct > ZERO
                    else (
                        (final_amt / (base_gross - to_money(ln.discount_amount)))
                        if (base_gross - to_money(ln.discount_amount)) > ZERO
                        and to_money(ln.tax_amount) > ZERO
                        else Decimal("1")
                    )
                )
                line_amt = q_money(net_diff * tax_factor)
                running = q_money(running + line_amt)
                flags.append(
                    f"Claimed agreed price (₹{claimed_p:.2f} vs billed ₹{billed_p:.2f}) "
                    "is unverified until PO/quotation is confirmed."
                )
                line_details.append(
                    {
                        "line_id": ln.line_id,
                        "description": ln.description,
                        "line_quantity": f"{qty:.3f}",
                        "billed_unit_price": f"{billed_p:.2f}",
                        "claimed_unit_price": f"{claimed_p:.2f}",
                        "claimed_amount": f"{line_amt:.2f}",
                        "basis": "pricing_mismatch",
                    }
                )
            elif ln.manual_claimed_amount is not None:
                m_amt = to_money(ln.manual_claimed_amount)
                if m_amt > final_amt:
                    raise CollectIQError(
                        f"Claimed amount exceeds line total for '{ln.description}'.",
                        code="DISPUTED_EXCEEDS_LINE",
                        status_code=422,
                    )
                running = q_money(running + m_amt)
                line_details.append(
                    {
                        "line_id": ln.line_id,
                        "description": ln.description,
                        "line_quantity": f"{qty:.3f}",
                        "final_line_amount": f"{final_amt:.2f}",
                        "claimed_amount": f"{m_amt:.2f}",
                        "basis": "manual_line_amount",
                    }
                )
            else:
                all_resolved = False

        if running > ZERO:
            if running > remaining_unclaimed_pool:
                raise CollectIQError(
                    f"Disputed amount (₹{running:.2f}) exceeds remaining undisputed "
                    f"invoice balance (₹{remaining_unclaimed_pool:.2f}).",
                    code="DISPUTED_EXCEEDS_BALANCE",
                    status_code=422,
                )
            claimed_disputed = running
            calculation_basis = "pricing_mismatch" if has_pricing_claim else "line_item_verified"
            confirmed_unit_info = (
                "Derived from verified invoice line items (pro-rating discounts and taxes)."
                if not has_pricing_claim
                else "Derived from unit-price difference against billed line (unverified claim)."
            )
        elif not all_resolved:
            claimed_disputed = None
            calculation_basis = "unknown"
    elif manual_disputed_amount is not None:
        m_disp = to_money(manual_disputed_amount)
        if m_disp < ZERO:
            raise CollectIQError("Disputed amount cannot be negative.", status_code=422)
        if m_disp > remaining_unclaimed_pool:
            raise CollectIQError(
                f"Disputed amount (₹{m_disp:.2f}) exceeds remaining undisputed "
                f"invoice balance (₹{remaining_unclaimed_pool:.2f}).",
                code="DISPUTED_EXCEEDS_BALANCE",
                status_code=422,
            )
        claimed_disputed = m_disp
        calculation_basis = "manual_amount"
        flags.append("Manual disputed amount entered (no line-item calculation attached).")
    else:
        claimed_disputed = None
        calculation_basis = "unknown"
        flags.append(
            "Disputed amount is unknown — request details or enter verified amount before "
            "pursuing partial payment."
        )

    if paid > ZERO and payment_allocation_ambiguous:
        flags.append(
            "Partial payment already received; confirm whether it covered disputed or "
            "undisputed goods before approving follow-up."
        )

    if claimed_disputed is None:
        potentially_undisputed: Decimal | None = None
        requires_review = True
    else:
        potentially_undisputed = max(ZERO, q_money(remaining_unclaimed_pool - claimed_disputed))
        requires_review = (
            has_pricing_claim
            or payment_allocation_ambiguous
            or (calculation_basis == "manual_amount")
        )

    return {
        "invoice_total": f"{inv_total:.2f}",
        "posted_payments": f"{paid:.2f}",
        "approved_credits": f"{credits:.2f}",
        "tds_deducted": f"{tds:.2f}",
        "outstanding_balance": f"{outstanding:.2f}",
        "other_active_disputed_amount": f"{other_disp:.2f}",
        "calculation_basis": calculation_basis,
        "calculation_note": confirmed_unit_info,
        "disputed_quantity": f"{total_disputed_qty:.3f}" if total_disputed_qty > ZERO else None,
        "claimed_disputed_amount": (
            f"{claimed_disputed:.2f}" if claimed_disputed is not None else None
        ),
        "potentially_undisputed_amount": (
            f"{potentially_undisputed:.2f}" if potentially_undisputed is not None else None
        ),
        "amount_source": (
            "calculated_from_line_items"
            if calculation_basis == "line_item_verified"
            else ("calculated_from_pricing_claim" if has_pricing_claim else calculation_basis)
        ),
        "requires_review": requires_review,
        "flags": flags,
        "line_details": line_details,
        "ledger_modified": False,
    }


def calculate_dispute_from_db(
    db: Session,
    *,
    organization_id: UUID,
    dispute: Dispute,
    invoice: Invoice | None = None,
    proposed_allocations: list[dict[str, Any]] | None = None,
    manual_disputed_amount: Decimal | None = None,
    full_invoice_disputed: bool = False,
    payment_allocation_ambiguous: bool = False,
) -> dict[str, Any]:
    """Calculate authoritative dispute breakdown from real DB invoice, lines & other disputes."""
    inv = invoice
    if inv is None and dispute.invoice_id is not None:
        inv = db.execute(
            select(Invoice).where(
                Invoice.id == dispute.invoice_id,
                Invoice.organization_id == organization_id,
            )
        ).scalar_one_or_none()

    if inv is None:
        amt = (
            manual_disputed_amount
            if manual_disputed_amount is not None
            else dispute.disputed_amount
        )
        return {
            "invoice_total": None,
            "posted_payments": None,
            "approved_credits": None,
            "tds_deducted": None,
            "outstanding_balance": None,
            "other_active_disputed_amount": "0.00",
            "calculation_basis": "manual_unlinked" if amt is not None else "unknown",
            "claimed_disputed_amount": f"{to_money(amt):.2f}" if amt is not None else None,
            "potentially_undisputed_amount": None,
            "requires_review": True,
            "flags": ["No invoice is linked to this dispute yet; match an invoice to calculate."],
            "line_details": [],
            "ledger_modified": False,
        }

    # Sum OTHER active disputes on the SAME invoice to prevent overlapping allocations
    other_disputes = (
        db.execute(
            select(Dispute).where(
                Dispute.organization_id == organization_id,
                Dispute.invoice_id == inv.id,
                Dispute.id != dispute.id,
                Dispute.status.in_(ACTIVE_DISPUTE_STATUSES),
            )
        )
        .scalars()
        .all()
    )
    other_disp_amt = ZERO
    for od in other_disputes:
        val = (
            od.confirmed_disputed_amount
            if od.confirmed_disputed_amount is not None
            else od.disputed_amount
        )
        if val is not None:
            other_disp_amt = q_money(other_disp_amt + to_money(val))

    # Load existing line items for this invoice (never fabricated!)
    inv_lines = {
        str(li.id): li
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
    }

    # Already-disputed quantities on OTHER active disputes per line item
    already_qty_by_line: dict[str, Decimal] = {}
    other_allocs = (
        db.execute(
            select(DisputeLineAllocation).where(
                DisputeLineAllocation.organization_id == organization_id,
                DisputeLineAllocation.invoice_id == inv.id,
                DisputeLineAllocation.dispute_id != dispute.id,
                DisputeLineAllocation.status == "active",
            )
        )
        .scalars()
        .all()
    )
    for oa in other_allocs:
        if oa.invoice_line_item_id and oa.disputed_quantity is not None:
            k = str(oa.invoice_line_item_id)
            already_qty_by_line[k] = already_qty_by_line.get(k, ZERO) + to_qty(oa.disputed_quantity)

    # Resolve line calculation inputs from either explicit proposed_allocations or saved allocations
    calc_lines: list[LineCalcInput] = []
    if proposed_allocations is not None:
        for pa in proposed_allocations:
            lid = str(pa["invoice_line_item_id"]) if pa.get("invoice_line_item_id") else None
            li = inv_lines.get(lid) if lid else None
            if lid and li is None:
                raise CollectIQError(
                    "Referenced invoice line item does not belong to this invoice.",
                    status_code=404,
                )
            if li is not None:
                calc_lines.append(
                    LineCalcInput(
                        line_id=lid,
                        description=li.description,
                        quantity=li.quantity,
                        unit_price=li.unit_price,
                        discount_pct=li.discount_pct,
                        discount_amount=li.discount_amount,
                        tax_rate_pct=li.tax_rate_pct,
                        tax_amount=li.tax_amount,
                        final_line_amount=li.final_line_amount,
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
                        manual_claimed_amount=(
                            to_money(Decimal(str(pa["claimed_amount"])))
                            if pa.get("claimed_amount") not in (None, "")
                            else None
                        ),
                        already_disputed_qty=already_qty_by_line.get(lid, ZERO) if lid else ZERO,
                    )
                )
    else:
        existing_allocs = (
            db.execute(
                select(DisputeLineAllocation).where(
                    DisputeLineAllocation.organization_id == organization_id,
                    DisputeLineAllocation.dispute_id == dispute.id,
                    DisputeLineAllocation.status == "active",
                )
            )
            .scalars()
            .all()
        )
        for ea in existing_allocs:
            lid = str(ea.invoice_line_item_id) if ea.invoice_line_item_id else None
            li = inv_lines.get(lid) if lid else None
            if li is not None:
                calc_lines.append(
                    LineCalcInput(
                        line_id=lid,
                        description=li.description,
                        quantity=li.quantity,
                        unit_price=li.unit_price,
                        discount_pct=li.discount_pct,
                        discount_amount=li.discount_amount,
                        tax_rate_pct=li.tax_rate_pct,
                        tax_amount=li.tax_amount,
                        final_line_amount=li.final_line_amount,
                        disputed_quantity=ea.disputed_quantity,
                        claimed_unit_price=ea.claimed_unit_price,
                        manual_claimed_amount=ea.claimed_amount
                        if ea.disputed_quantity is None and ea.claimed_unit_price is None
                        else None,
                        already_disputed_qty=already_qty_by_line.get(lid, ZERO) if lid else ZERO,
                    )
                )

    eff_manual = (
        manual_disputed_amount
        if manual_disputed_amount is not None
        else (dispute.disputed_amount if not calc_lines else None)
    )
    eff_ambiguous = payment_allocation_ambiguous or (
        to_money(inv.paid_amount) > ZERO and not calc_lines and eff_manual is None
    )

    return compute_dispute_breakdown(
        invoice_total=inv.total_amount,
        paid_amount=inv.paid_amount,
        credit_notes_amount=inv.credit_notes_amount,
        tds_deducted_amount=inv.tds_deducted_amount,
        other_active_disputed_amount=other_disp_amt,
        lines=calc_lines or None,
        manual_disputed_amount=eff_manual,
        full_invoice_disputed=full_invoice_disputed,
        payment_allocation_ambiguous=eff_ambiguous,
    )
