"""Generate clearly labeled non-monetary PDF demonstration payment receipts via PyMuPDF."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import fitz  # type: ignore[import-untyped]

IST = ZoneInfo("Asia/Kolkata")

_INR_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)


def _find_inr_font() -> str | None:
    for candidate in _INR_FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


def _fmt_indian_amount(amount: Decimal, *, use_symbol: bool) -> str:
    sign = "-" if amount < 0 else ""
    abs_amt = abs(amount).quantize(Decimal("0.01"))
    integer_str, frac_str = f"{abs_amt:.2f}".split(".")
    if len(integer_str) > 3:
        last3 = integer_str[-3:]
        rest = integer_str[:-3]
        groups: list[str] = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        grouped = ",".join(reversed(groups)) + "," + last3
    else:
        grouped = integer_str
    prefix = "₹" if use_symbol else "INR "
    return f"{sign}{prefix}{grouped}.{frac_str}"


def _fmt_ist(dt: datetime | None) -> str:
    ref = dt if dt is not None else datetime.now(UTC)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=UTC)
    return ref.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


def render_simulated_receipt_pdf(
    *,
    merchant_name: str,
    customer_name: str,
    invoice_number: str,
    receipt_number: str,
    simulation_reference: str,
    reconciliation_ref: str,
    payment_method: str,
    amount_paid: Decimal,
    remaining_after_payment: Decimal,
    paid_at: datetime | None,
    status: str = "Simulated — Reconciled",
) -> bytes:
    """Render a crisp A4 simulated payment receipt PDF with permanent demo disclaimer."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)  # A4 portrait

    font_path = _find_inr_font()
    if font_path:
        font_name = "ciq_sans"
        page.insert_font(fontname=font_name, fontfile=font_path)
        use_symbol = True
    else:
        font_name = "helv"
        use_symbol = False

    blue = (0.145, 0.388, 0.922)  # #2563EB
    navy = (0.059, 0.090, 0.165)  # #0F172A
    slate = (0.278, 0.333, 0.412)  # #475569
    muted = (0.392, 0.455, 0.545)  # #64748B
    border = (0.886, 0.910, 0.941)  # #E2E8F0
    amber_bg = (1.0, 0.984, 0.922)  # #FFFBEB
    amber_bd = (0.988, 0.827, 0.302)  # #FCD34D
    amber_tx = (0.706, 0.325, 0.035)  # #B45309
    green_bg = (0.925, 0.992, 0.961)  # #ECFDF5
    green_tx = (0.016, 0.471, 0.341)  # #047857
    surface = (0.973, 0.980, 0.988)  # #F8FAFC

    margin = 42.0
    width = 595.0 - 2 * margin

    # Top brand header band
    page.draw_rect(fitz.Rect(0, 0, 595, 6), color=blue, fill=blue)

    page.insert_text(
        fitz.Point(margin, 54),
        "CollectIQ",
        fontsize=20,
        fontname=font_name,
        color=blue,
    )
    page.insert_text(
        fitz.Point(margin, 72),
        merchant_name,
        fontsize=11,
        fontname=font_name,
        color=slate,
    )
    page.insert_text(
        fitz.Point(595 - margin - 165, 50),
        "SIMULATED PAYMENT RECEIPT",
        fontsize=10,
        fontname=font_name,
        color=amber_tx,
    )
    page.insert_text(
        fitz.Point(595 - margin - 165, 66),
        f"Receipt #: {receipt_number}",
        fontsize=9.5,
        fontname=font_name,
        color=muted,
    )

    # Prominent non-monetary banner
    banner_rect = fitz.Rect(margin, 94, margin + width, 138)
    page.draw_rect(banner_rect, color=amber_bd, fill=amber_bg, width=1.0)
    page.insert_text(
        fitz.Point(margin + 14, 113),
        "SIMULATED PAYMENT RECEIPT — DEMONSTRATION ONLY",
        fontsize=9.5,
        fontname=font_name,
        color=amber_tx,
    )
    page.insert_text(
        fitz.Point(margin + 14, 128),
        "No real money was transferred. This document is not bank or Razorpay proof of payment.",
        fontsize=8.8,
        fontname=font_name,
        color=amber_tx,
    )

    # Amount highlight card
    card_rect = fitz.Rect(margin, 158, margin + width, 242)
    page.draw_rect(card_rect, color=border, fill=surface, width=1.0)
    page.insert_text(
        fitz.Point(margin + 18, 182),
        "Amount Paid (Simulated)",
        fontsize=9.5,
        fontname=font_name,
        color=muted,
    )
    page.insert_text(
        fitz.Point(margin + 18, 218),
        _fmt_indian_amount(amount_paid, use_symbol=use_symbol),
        fontsize=24,
        fontname=font_name,
        color=navy,
    )
    badge_rect = fitz.Rect(margin + width - 178, 186, margin + width - 18, 214)
    page.draw_rect(badge_rect, color=green_tx, fill=green_bg, width=0.6)
    page.insert_text(
        fitz.Point(margin + width - 164, 204),
        status,
        fontsize=9.2,
        fontname=font_name,
        color=green_tx,
    )

    # Details table
    method_labels = {
        "upi": "UPI (Simulated)",
        "card": "Debit / Credit Card (Simulated)",
        "netbanking": "Net Banking (Simulated)",
        "bank_transfer": "Bank Transfer (Simulated)",
    }
    rows = [
        ("Merchant", merchant_name),
        ("Customer", customer_name),
        ("Invoice Reference", invoice_number),
        ("Simulated Payment Reference", simulation_reference),
        ("Reconciliation Reference", reconciliation_ref),
        ("Payment Method", method_labels.get(payment_method.lower(), payment_method)),
        ("Payment Date & Time", _fmt_ist(paid_at)),
        ("Currency", "INR"),
        ("Amount Paid", _fmt_indian_amount(amount_paid, use_symbol=use_symbol)),
        (
            "Remaining Balance After This Payment",
            _fmt_indian_amount(remaining_after_payment, use_symbol=use_symbol),
        ),
        ("Environment Provenance", "CollectIQ Demo Simulator (No real money)"),
    ]

    y = 278.0
    row_h = 31.0
    page.insert_text(
        fitz.Point(margin, y - 10),
        "Transaction Details",
        fontsize=11.5,
        fontname=font_name,
        color=navy,
    )
    table_top = y
    for idx, (label, value) in enumerate(rows):
        ry = table_top + idx * row_h
        row_rect = fitz.Rect(margin, ry, margin + width, ry + row_h)
        bg = (1, 1, 1) if idx % 2 == 0 else surface
        page.draw_rect(row_rect, color=border, fill=bg, width=0.5)
        page.insert_text(
            fitz.Point(margin + 14, ry + 20),
            label,
            fontsize=9.5,
            fontname=font_name,
            color=muted,
        )
        page.insert_text(
            fitz.Point(margin + 245, ry + 20),
            value[:48],
            fontsize=9.5,
            fontname=font_name,
            color=navy,
        )

    # Permanent footer disclaimer
    footer_y = 668.0
    page.draw_line(
        fitz.Point(margin, footer_y),
        fitz.Point(margin + width, footer_y),
        color=border,
        width=0.8,
    )
    page.insert_text(
        fitz.Point(margin, footer_y + 20),
        "Important Disclaimer",
        fontsize=9.5,
        fontname=font_name,
        color=navy,
    )
    page.insert_text(
        fitz.Point(margin, footer_y + 36),
        "This receipt was generated in a demonstration environment. No real money was transferred.",
        fontsize=8.8,
        fontname=font_name,
        color=slate,
    )
    page.insert_text(
        fitz.Point(margin, footer_y + 50),
        (
            "It is not proof of payment and must not be used for "
            "accounting tax filings or legal claims."
        ),
        fontsize=8.8,
        fontname=font_name,
        color=slate,
    )
    page.insert_text(
        fitz.Point(margin, footer_y + 72),
        f"Generated by CollectIQ Payment Simulator  |  Ref: {receipt_number}",
        fontsize=8.0,
        fontname=font_name,
        color=muted,
    )

    pdf_bytes: bytes = doc.tobytes()
    doc.close()
    return pdf_bytes
