"""Deterministic Evidence Checklists, Resolution Recommendations & Option Comparison.

Zero fabricated costs or recovery probabilities:
- Additional costs (replacement, transport, inspection) are `None` ("Unknown") unless
  explicitly supplied by the user.
- Strictly separates incoming cash, replacement expenditure, receivable credit adjustments,
  and remaining unresolved balance.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.modules.disputes.calculator import normalize_dispute_category, q_money
from app.modules.receivables.money import ZERO, to_money

EVIDENCE_CHECKLISTS: dict[str, list[dict[str, Any]]] = {
    "damaged_goods": [
        {"key": "damage_photos", "label": "Damage photographs", "required": True},
        {"key": "delivery_receipt", "label": "Delivery receipt / POD", "required": True},
        {"key": "item_description", "label": "Description of affected items", "required": True},
        {"key": "inspection_report", "label": "Inspection confirmation", "required": False},
    ],
    "quantity_mismatch": [
        {"key": "delivery_challan", "label": "Delivery challan", "required": True},
        {"key": "received_qty_log", "label": "Received vs ordered quantity log", "required": True},
        {"key": "delivery_ack", "label": "Signed delivery acknowledgement", "required": True},
    ],
    "missing_items": [
        {"key": "delivery_challan", "label": "Delivery challan", "required": True},
        {"key": "packing_list", "label": "Packing list / carton count", "required": True},
        {"key": "delivery_ack", "label": "Delivery acknowledgement", "required": True},
    ],
    "pricing_mismatch": [
        {"key": "purchase_order", "label": "Purchase order (PO)", "required": True},
        {"key": "agreed_quotation", "label": "Agreed quotation / rate card", "required": True},
        {"key": "invoice_copy", "label": "Original invoice copy", "required": True},
        {"key": "price_confirmation", "label": "Written price confirmation", "required": False},
    ],
    "payment_already_made": [
        {"key": "payment_receipt", "label": "Payment receipt / UTR screenshot", "required": True},
        {"key": "bank_statement", "label": "Bank reconciliation confirmation", "required": True},
    ],
    "tax_discrepancy": [
        {"key": "invoice_copy", "label": "Tax invoice copy", "required": True},
        {"key": "gst_details", "label": "GST / HSN comparison note", "required": True},
    ],
    "missing_documents": [
        {"key": "delivery_challan", "label": "Delivery challan", "required": True},
        {"key": "invoice_copy", "label": "Signed invoice copy", "required": True},
        {"key": "purchase_order", "label": "Purchase order reference", "required": False},
    ],
    "quality_complaint": [
        {"key": "damage_photos", "label": "Product / defect photographs", "required": True},
        {"key": "inspection_report", "label": "QC / inspection report", "required": True},
        {"key": "item_description", "label": "Lot / batch details", "required": False},
    ],
}

DEFAULT_CHECKLIST: list[dict[str, Any]] = [
    {"key": "invoice_copy", "label": "Invoice copy", "required": True},
    {"key": "correspondence", "label": "Customer email or message", "required": True},
    {"key": "supporting_doc", "label": "Supporting document", "required": False},
]


def get_evidence_checklist(
    category: str,
    received_keys: set[str],
) -> dict[str, Any]:
    norm = normalize_dispute_category(category)
    spec = EVIDENCE_CHECKLISTS.get(norm, DEFAULT_CHECKLIST)
    items = []
    received_count = 0
    for entry in spec:
        is_received = entry["key"] in received_keys
        if is_received:
            received_count += 1
        items.append({**entry, "received": is_received})
    return {
        "category": norm,
        "total_items": len(items),
        "received_count": received_count,
        "progress_label": f"{received_count} of {len(items)} requested documents received.",
        "items": items,
    }


RESOLUTION_OPTIONS: dict[str, dict[str, Any]] = {
    "request_evidence": {
        "label": "Request additional evidence",
        "requires_approval": False,
        "categories": list(EVIDENCE_CHECKLISTS.keys()) + ["other"],
        "default_reason": "Collect supporting documents before deciding on a financial adjustment.",
    },
    "inspect_damage": {
        "label": "Inspect reported damage",
        "requires_approval": False,
        "categories": ["damaged_goods", "quality_complaint", "product_return_request"],
        "default_reason": (
            "Verify the condition and exact count of affected units before replacement or credit."
        ),
    },
    "replace_goods": {
        "label": "Replace damaged or missing items",
        "requires_approval": True,
        "categories": ["damaged_goods", "missing_items", "quantity_mismatch", "quality_complaint"],
        "default_reason": "Send replacement units while requesting payment for undisputed goods.",
    },
    "collect_undisputed": {
        "label": "Collect agreed undisputed amount",
        "requires_approval": True,
        "categories": [
            "damaged_goods",
            "quantity_mismatch",
            "missing_items",
            "pricing_mismatch",
            "quality_complaint",
            "tax_discrepancy",
            "discount_disagreement",
            "product_return_request",
        ],
        "default_reason": (
            "Protect the disputed portion while collecting the confirmed undisputed balance."
        ),
    },
    "review_credit_note": {
        "label": "Review a proposed credit note",
        "requires_approval": True,
        "categories": [
            "damaged_goods",
            "quantity_mismatch",
            "missing_items",
            "pricing_mismatch",
            "quality_complaint",
            "tax_discrepancy",
            "discount_disagreement",
            "incorrect_invoice",
            "duplicate_invoice",
            "product_return_request",
        ],
        "default_reason": (
            "Internal review proposal only — does not issue a statutory tax credit note."
        ),
    },
    "review_pricing_correction": {
        "label": "Review a pricing correction",
        "requires_approval": True,
        "categories": [
            "pricing_mismatch",
            "discount_disagreement",
            "tax_discrepancy",
            "incorrect_invoice",
        ],
        "default_reason": (
            "Compare billed rate against PO/quotation before proposing an adjustment."
        ),
    },
    "request_delivery_docs": {
        "label": "Request or share missing documents",
        "requires_approval": False,
        "categories": ["missing_documents", "quantity_mismatch", "missing_items", "delivery_delay"],
        "default_reason": (
            "Share challan, signed POD, or corrected invoice copy to unblock AP processing."
        ),
    },
    "verify_payment_claim": {
        "label": "Verify claimed payment",
        "requires_approval": True,
        "categories": ["payment_already_made"],
        "default_reason": (
            "Cross-check UTR against bank statement; never auto-mark invoice paid from chat."
        ),
    },
    "negotiate_payment_date": {
        "label": "Negotiate a revised payment date",
        "requires_approval": True,
        "categories": ["delivery_delay", "service_dissatisfaction", "other"],
        "default_reason": (
            "Agree on a realistic settlement date and log a trackable payment promise."
        ),
    },
    "revised_payment_schedule": {
        "label": "Arrange a revised payment schedule",
        "requires_approval": True,
        "categories": ["delivery_delay", "service_dissatisfaction", "quality_complaint", "other"],
        "default_reason": "Split eligible payment into agreed tranches with clear follow-up dates.",
    },
    "wait_for_full_resolution": {
        "label": "Wait for complete resolution",
        "requires_approval": False,
        "categories": list(EVIDENCE_CHECKLISTS.keys()) + ["other"],
        "default_reason": "Hold all collection requests until the dispute is fully resolved.",
    },
    "escalate_internal_review": {
        "label": "Escalate for manager review",
        "requires_approval": True,
        "categories": list(EVIDENCE_CHECKLISTS.keys()) + ["other"],
        "default_reason": "Route high-value or ambiguous issues to a manager before committing.",
    },
    "reject_unsupported_claim": {
        "label": "Reject unsupported claim after review",
        "requires_approval": True,
        "categories": list(EVIDENCE_CHECKLISTS.keys()) + ["other"],
        "default_reason": "Only after human verification confirms full compliant delivery/billing.",
    },
    "resolve_without_adjustment": {
        "label": "Resolve without financial adjustment",
        "requires_approval": True,
        "categories": list(EVIDENCE_CHECKLISTS.keys()) + ["other"],
        "default_reason": (
            "Close the dispute without credit note; invoice remains open until paid."
        ),
    },
}


def build_recommendations(
    *,
    category: str,
    outstanding_amount: Decimal | None,
    disputed_amount: Decimal | None,
    undisputed_amount: Decimal | None,
    received_evidence_keys: set[str],
    has_active_promise: bool = False,
) -> list[dict[str, Any]]:
    norm = normalize_dispute_category(category)
    checklist = get_evidence_checklist(norm, received_evidence_keys)
    missing_docs = [
        item["label"] for item in checklist["items"] if item["required"] and not item["received"]
    ]
    avail_docs = [item["label"] for item in checklist["items"] if item["received"]]

    out: list[dict[str, Any]] = []
    for opt_key, spec in RESOLUTION_OPTIONS.items():
        if (
            opt_key
            not in (
                "request_evidence",
                "escalate_internal_review",
                "resolve_without_adjustment",
                "reject_unsupported_claim",
            )
            and norm not in spec["categories"]
            and norm != "other"
        ):
            continue
        if opt_key == "collect_undisputed" and (
            undisputed_amount is None or undisputed_amount <= ZERO
        ):
            continue

        pot_recoverable: Decimal | None
        if opt_key == "wait_for_full_resolution":
            pot_recoverable = ZERO
        elif opt_key in (
            "collect_undisputed",
            "inspect_damage",
            "replace_goods",
            "review_credit_note",
            "review_pricing_correction",
        ):
            pot_recoverable = undisputed_amount
        else:
            pot_recoverable = undisputed_amount if undisputed_amount is not None else None

        cash_note = (
            f"Potential immediate collection: ₹{pot_recoverable:.2f} (not guaranteed)."
            if pot_recoverable is not None and pot_recoverable > ZERO
            else (
                "No immediate collection requested while full issue is resolved."
                if pot_recoverable == ZERO
                else "Confirm disputed amount first to determine eligible immediate collection."
            )
        )
        if opt_key == "review_credit_note" and disputed_amount is not None:
            cash_note += f" Proposed receivable adjustment: ₹{disputed_amount:.2f}."
        elif opt_key == "replace_goods":
            cash_note += " Replacement expenditure is unknown until supplied."

        out.append(
            {
                "option_type": opt_key,
                "label": spec["label"],
                "reason": spec["default_reason"],
                "evidence_available": avail_docs,
                "evidence_required": missing_docs,
                "potentially_recoverable_amount": (
                    f"{q_money(pot_recoverable):.2f}" if pot_recoverable is not None else None
                ),
                "estimated_resolution_timeline": None,
                "estimated_additional_cost": None,
                "cash_flow_impact_summary": cash_note,
                "requires_approval": bool(spec["requires_approval"]),
                "uncertainty_note": (
                    "Scenario estimate only. Actual payment depends on customer confirmation "
                    "and verified bank receipt."
                    + (
                        " Customer has an active promise on this invoice."
                        if has_active_promise
                        else ""
                    )
                ),
            }
        )
    return out


def compare_resolution_options(
    *,
    outstanding_amount: Decimal,
    disputed_amount: Decimal | None,
    undisputed_amount: Decimal | None,
    options: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compare user-supplied cost & timing assumptions strictly without mutating ledger.

    Clearly distinguishes:
    - incoming_cash (undisputed payment expected)
    - cash_expenditure (replacement + transport + inspection costs)
    - receivable_adjustment (proposed credit note / price reduction)
    - net_scenario_cash_effect (incoming_cash - cash_expenditure)
    - remaining_unresolved_amount (outstanding - incoming_cash - receivable_adjustment)
    """
    out_amt = to_money(outstanding_amount)
    disp_amt = to_money(disputed_amount) if disputed_amount is not None else None
    undisp_amt = to_money(undisputed_amount) if undisputed_amount is not None else None

    rows: list[dict[str, Any]] = []
    for raw in options:
        opt_type = str(raw.get("option_type", "request_evidence"))
        spec = RESOLUTION_OPTIONS.get(opt_type, {"label": opt_type.replace("_", " ").title()})

        def _opt_dec(field: str, _raw: dict[str, Any] = raw) -> Decimal | None:
            val = _raw.get(field)
            if val in (None, ""):
                return None
            return to_money(Decimal(str(val)))

        agreed_pmt = _opt_dec("customer_agreed_payment_amount")
        incoming: Decimal | None
        if agreed_pmt is not None:
            incoming = min(out_amt, max(ZERO, agreed_pmt))
        elif opt_type == "wait_for_full_resolution":
            incoming = ZERO
        else:
            incoming = undisp_amt

        rep_cost = _opt_dec("estimated_replacement_cost")
        trp_cost = _opt_dec("estimated_transport_cost")
        ins_cost = _opt_dec("estimated_inspection_cost")
        adj_amt = _opt_dec("proposed_adjustment_amount")
        if adj_amt is None and opt_type in ("review_credit_note", "review_pricing_correction"):
            adj_amt = disp_amt

        known_costs = [c for c in (rep_cost, trp_cost, ins_cost) if c is not None]
        total_expenditure: Decimal | None = q_money(sum(known_costs, ZERO)) if known_costs else None

        net_cash_effect: Decimal | None = None
        if incoming is not None:
            net_cash_effect = q_money(incoming - (total_expenditure or ZERO))

        remaining_unresolved: Decimal | None = None
        if incoming is not None:
            remaining_unresolved = max(ZERO, q_money(out_amt - incoming - (adj_amt or ZERO)))

        rows.append(
            {
                "option_type": opt_type,
                "label": spec["label"],
                "potential_immediate_payment": f"{incoming:.2f}" if incoming is not None else None,
                "estimated_replacement_cost": f"{rep_cost:.2f}" if rep_cost is not None else None,
                "estimated_transport_cost": f"{trp_cost:.2f}" if trp_cost is not None else None,
                "estimated_inspection_cost": f"{ins_cost:.2f}" if ins_cost is not None else None,
                "total_cash_expenditure": (
                    f"{total_expenditure:.2f}" if total_expenditure is not None else None
                ),
                "proposed_receivable_adjustment": f"{adj_amt:.2f}" if adj_amt is not None else None,
                "net_scenario_cash_effect": (
                    f"{net_cash_effect:.2f}" if net_cash_effect is not None else None
                ),
                "existing_outstanding_balance": f"{out_amt:.2f}",
                "remaining_unresolved_amount": (
                    f"{remaining_unresolved:.2f}" if remaining_unresolved is not None else None
                ),
                "expected_resolution_date": raw.get("expected_resolution_date"),
                "customer_agreed_payment_date": raw.get("customer_agreed_payment_date"),
                "assumptions_label": (
                    "User-supplied cost assumptions" if known_costs else "Additional costs unknown"
                ),
                "scenario_only": True,
                "ledger_modified": False,
            }
        )

    return {
        "scenario_only": True,
        "ledger_modified": False,
        "note": (
            "Financial comparisons are estimates only. Cash expenditure (e.g. replacement goods) "
            "and receivable adjustments (e.g. credit note proposal) are tracked separately. "
            "No accounting records are modified."
        ),
        "options": rows,
    }
