"""Filtered financial reports & formula-safe UTF-8 CSV export service.

Invariants:
- Pure `Decimal` arithmetic (`to_money`); zero floating-point drift.
- Strict `organization_id` tenant scoping on every query.
- Date filters filter `invoice_date` (for receivables) or `payment_date` (for collections)
  explicitly — never misrepresenting issue-date filters as historical as-of balances.
- CSV export neutralizes spreadsheet formula injection (`=`, `+`, `-`, `@`, tab, CR).
"""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import CollectIQError
from app.models.enums import InvoiceStatus, PaymentStatus
from app.models.receivables import Customer, Invoice, Payment
from app.models.tenancy import Organization
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES

VALID_REPORT_TYPES = ("receivables", "aging", "customers", "collections")


def _csv_safe(value: Any) -> str:
    txt = str(value if value is not None else "")
    if txt and txt[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{txt}"
    return txt


def _aging_bucket_label(due_date: date, today: date) -> tuple[str, str, int]:
    dpd = max(0, (today - due_date).days)
    if dpd == 0:
        return "current", "Not yet due", dpd
    if dpd <= 30:
        return "1_30", "1–30 days overdue", dpd
    if dpd <= 60:
        return "31_60", "31–60 days overdue", dpd
    if dpd <= 90:
        return "61_90", "61–90 days overdue", dpd
    return "90_plus", "90+ days overdue", dpd


def build_report(
    db: Session,
    *,
    organization_id: UUID,
    report_type: str = "receivables",
    customer_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    status_filter: str = "open",
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    rtype = (report_type or "receivables").strip().lower()
    if rtype not in VALID_REPORT_TYPES:
        raise CollectIQError(
            f"Unsupported report type '{report_type}'.",
            code="INVALID_REPORT_TYPE",
            status_code=422,
        )
    if date_from and date_to and date_from > date_to:
        raise CollectIQError(
            "Start date cannot be after end date.",
            code="INVALID_DATE_RANGE",
            status_code=422,
        )

    today = business_today(timezone_name)
    st = (status_filter or "open").strip().lower()

    if rtype == "collections":
        is_demo_org = bool(
            db.execute(
                select(Organization.is_demo).where(Organization.id == organization_id)
            ).scalar_one_or_none()
        )
        stmt = (
            select(Payment, Customer.display_name)
            .join(Customer, Customer.id == Payment.customer_id)
            .where(
                Payment.organization_id == organization_id,
                Payment.status != PaymentStatus.REVERSED.value,
            )
        )
        # Never mix simulated payments into real business financial reports
        if not is_demo_org:
            stmt = stmt.where(Payment.is_simulated.is_(False))
        if customer_id is not None:
            stmt = stmt.where(Payment.customer_id == customer_id)
        if date_from is not None:
            stmt = stmt.where(Payment.payment_date >= date_from)
        if date_to is not None:
            stmt = stmt.where(Payment.payment_date <= date_to)
        rows_raw = db.execute(stmt.order_by(Payment.payment_date.desc())).all()

        total_collected = ZERO
        total_unalloc = ZERO
        rows: list[dict[str, Any]] = []
        for p, cname in rows_raw:
            amt = to_money(p.amount)
            unalloc = to_money(p.unallocated_amount)
            total_collected += amt
            total_unalloc += unalloc
            rows.append(
                {
                    "id": str(p.id),
                    "payment_date": p.payment_date.isoformat(),
                    "customer_name": cname,
                    "payment_mode": p.payment_mode,
                    "reference_number": p.reference_number or "",
                    "amount": f"{amt:.2f}",
                    "unallocated_amount": f"{unalloc:.2f}",
                    "status": p.status,
                    "is_simulated": bool(p.is_simulated),
                    "source_label": "Simulated (Demo)" if p.is_simulated else "Recorded",
                }
            )
        return {
            "report_type": rtype,
            "as_of_date": today.isoformat(),
            "date_filter_basis": "payment_date",
            "filters": {
                "customer_id": str(customer_id) if customer_id else None,
                "date_from": date_from.isoformat() if date_from else None,
                "date_to": date_to.isoformat() if date_to else None,
                "status": "recorded",
            },
            "summary": {
                "record_count": len(rows),
                "total_collected": f"{total_collected:.2f}",
                "total_unallocated": f"{total_unalloc:.2f}",
                "has_simulated_records": any(r["is_simulated"] for r in rows),
            },
            "columns": [
                {"key": "payment_date", "label": "Date"},
                {"key": "customer_name", "label": "Customer"},
                {"key": "payment_mode", "label": "Method"},
                {"key": "reference_number", "label": "Reference / UTR"},
                {"key": "source_label", "label": "Source"},
                {"key": "amount", "label": "Amount (INR)"},
                {"key": "unallocated_amount", "label": "Unallocated (INR)"},
            ],
            "rows": rows,
            "buckets": [],
        }

    # Invoice-backed reports: receivables, aging, customers
    inv_stmt = (
        select(Invoice, Customer.display_name)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(Invoice.organization_id == organization_id)
    )
    if customer_id is not None:
        inv_stmt = inv_stmt.where(Invoice.customer_id == customer_id)
    if date_from is not None:
        inv_stmt = inv_stmt.where(Invoice.invoice_date >= date_from)
    if date_to is not None:
        inv_stmt = inv_stmt.where(Invoice.invoice_date <= date_to)

    if rtype in {"aging", "customers"} or st == "open":
        inv_stmt = inv_stmt.where(
            Invoice.outstanding_amount > ZERO,
            Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
        )
    elif st == "overdue":
        inv_stmt = inv_stmt.where(
            Invoice.outstanding_amount > ZERO,
            Invoice.due_date < today,
            Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
        )
    elif st == "paid":
        inv_stmt = inv_stmt.where(Invoice.status == InvoiceStatus.PAID.value)
    elif st == "cancelled":
        inv_stmt = inv_stmt.where(Invoice.status.in_(TERMINAL_INACTIVE_STATUSES))

    inv_rows = db.execute(inv_stmt.order_by(Invoice.due_date.asc())).all()

    total_billed = ZERO
    total_paid = ZERO
    total_outstanding = ZERO
    total_overdue = ZERO
    bucket_order = [
        ("current", "Not yet due"),
        ("1_30", "1–30 days overdue"),
        ("31_60", "31–60 days overdue"),
        ("61_90", "61–90 days overdue"),
        ("90_plus", "90+ days overdue"),
    ]
    bucket_map: dict[str, dict[str, Any]] = {
        k: {"bucket": k, "label": lbl, "amount": ZERO, "invoice_count": 0}
        for k, lbl in bucket_order
    }
    cust_map: dict[str, dict[str, Any]] = {}
    out_rows: list[dict[str, Any]] = []

    for inv, cname in inv_rows:
        tot = to_money(inv.total_amount)
        paid = to_money(inv.paid_amount)
        bal = to_money(inv.outstanding_amount)
        is_active_open = bal > ZERO and inv.status not in (
            TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}
        )
        b_key, b_label, dpd = _aging_bucket_label(inv.due_date, today)
        total_billed += tot
        total_paid += paid
        if is_active_open:
            total_outstanding += bal
            if dpd > 0:
                total_overdue += bal
            bucket_map[b_key]["amount"] += bal
            bucket_map[b_key]["invoice_count"] += 1

            ck = str(inv.customer_id)
            if ck not in cust_map:
                cust_map[ck] = {
                    "customer_id": ck,
                    "customer_name": cname,
                    "open_invoices": 0,
                    "overdue_invoices": 0,
                    "outstanding_amount": ZERO,
                    "overdue_amount": ZERO,
                }
            cust_map[ck]["open_invoices"] += 1
            cust_map[ck]["outstanding_amount"] += bal
            if dpd > 0:
                cust_map[ck]["overdue_invoices"] += 1
                cust_map[ck]["overdue_amount"] += bal

        out_rows.append(
            {
                "id": str(inv.id),
                "invoice_number": inv.invoice_number,
                "customer_name": cname,
                "invoice_date": inv.invoice_date.isoformat(),
                "due_date": inv.due_date.isoformat(),
                "days_overdue": dpd if is_active_open else 0,
                "aging_bucket": b_label if is_active_open else inv.status.replace("_", " "),
                "total_amount": f"{tot:.2f}",
                "paid_amount": f"{paid:.2f}",
                "outstanding_amount": f"{bal:.2f}",
                "status": inv.status,
            }
        )

    buckets_out = [
        {
            "bucket": b["bucket"],
            "label": b["label"],
            "invoice_count": b["invoice_count"],
            "amount": f"{to_money(b['amount']):.2f}",
        }
        for b in bucket_map.values()
    ]

    if rtype == "aging":
        return {
            "report_type": rtype,
            "as_of_date": today.isoformat(),
            "date_filter_basis": "invoice_date",
            "filters": {
                "customer_id": str(customer_id) if customer_id else None,
                "date_from": date_from.isoformat() if date_from else None,
                "date_to": date_to.isoformat() if date_to else None,
                "status": "open",
            },
            "summary": {
                "record_count": len(out_rows),
                "total_outstanding": f"{total_outstanding:.2f}",
                "total_overdue": f"{total_overdue:.2f}",
            },
            "columns": [
                {"key": "label", "label": "Ageing Period"},
                {"key": "invoice_count", "label": "Invoices"},
                {"key": "amount", "label": "Outstanding (INR)"},
            ],
            "rows": buckets_out,
            "buckets": buckets_out,
        }

    if rtype == "customers":
        c_rows = sorted(
            cust_map.values(),
            key=lambda x: Decimal(str(x["outstanding_amount"])),
            reverse=True,
        )
        formatted_c_rows = [
            {
                "customer_id": r["customer_id"],
                "customer_name": r["customer_name"],
                "open_invoices": r["open_invoices"],
                "overdue_invoices": r["overdue_invoices"],
                "outstanding_amount": f"{to_money(r['outstanding_amount']):.2f}",
                "overdue_amount": f"{to_money(r['overdue_amount']):.2f}",
            }
            for r in c_rows
        ]
        return {
            "report_type": rtype,
            "as_of_date": today.isoformat(),
            "date_filter_basis": "invoice_date",
            "filters": {
                "customer_id": str(customer_id) if customer_id else None,
                "date_from": date_from.isoformat() if date_from else None,
                "date_to": date_to.isoformat() if date_to else None,
                "status": "open",
            },
            "summary": {
                "record_count": len(formatted_c_rows),
                "total_outstanding": f"{total_outstanding:.2f}",
                "total_overdue": f"{total_overdue:.2f}",
            },
            "columns": [
                {"key": "customer_name", "label": "Customer"},
                {"key": "open_invoices", "label": "Open Bills"},
                {"key": "overdue_invoices", "label": "Overdue Bills"},
                {"key": "outstanding_amount", "label": "Outstanding (INR)"},
                {"key": "overdue_amount", "label": "Overdue (INR)"},
            ],
            "rows": formatted_c_rows,
            "buckets": buckets_out,
        }

    return {
        "report_type": "receivables",
        "as_of_date": today.isoformat(),
        "date_filter_basis": "invoice_date",
        "filters": {
            "customer_id": str(customer_id) if customer_id else None,
            "date_from": date_from.isoformat() if date_from else None,
            "date_to": date_to.isoformat() if date_to else None,
            "status": st,
        },
        "summary": {
            "record_count": len(out_rows),
            "total_billed": f"{total_billed:.2f}",
            "total_paid": f"{total_paid:.2f}",
            "total_outstanding": f"{total_outstanding:.2f}",
            "total_overdue": f"{total_overdue:.2f}",
        },
        "columns": [
            {"key": "invoice_number", "label": "Invoice #"},
            {"key": "customer_name", "label": "Customer"},
            {"key": "invoice_date", "label": "Invoice Date"},
            {"key": "due_date", "label": "Due Date"},
            {"key": "days_overdue", "label": "Days Overdue"},
            {"key": "total_amount", "label": "Total (INR)"},
            {"key": "paid_amount", "label": "Paid (INR)"},
            {"key": "outstanding_amount", "label": "Outstanding (INR)"},
            {"key": "status", "label": "Status"},
        ],
        "rows": out_rows,
        "buckets": buckets_out,
    }


def export_report_csv(report: dict[str, Any]) -> bytes:
    """Serialize report rows to UTF-8 BOM CSV with formula-injection neutralization."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    cols: list[dict[str, str]] = report["columns"]
    writer.writerow([_csv_safe(c["label"]) for c in cols])
    for row in report["rows"]:
        writer.writerow([_csv_safe(row.get(c["key"], "")) for c in cols])
    return buf.getvalue().encode("utf-8-sig")
