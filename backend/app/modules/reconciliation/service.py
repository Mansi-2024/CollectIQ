"""Bank statement reconciliation engine (CSV/XLSX only — zero bank credentials).

Safety & integrity invariants:
- Never collects or stores banking usernames, passwords, PINs, OTPs, or scrape tokens.
- Validates uploaded files strictly (size cap, extension, binary checks, safe XLSX reading).
- Uses Decimal arithmetic exclusively (`to_money`).
- Suggests ranked candidate matches with explicit evidence & uncertainty bands.
- Ambiguous/partial/unmatched rows require explicit human review.
- Confirmed credits post strictly through the transactional `record_payment()` service
  with deterministic idempotency keys (preventing duplicate allocations & double-posting).
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import UUID

import openpyxl
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import CollectIQError, ConflictError
from app.models.agent_recovery import PaymentCommitment
from app.models.enums import InvoiceStatus, PaymentMode
from app.models.receivables import Customer, Invoice, Payment
from app.modules.receivables.money import ZERO, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES, record_payment
from app.schemas.receivables import AllocationItemInput, PaymentCreate
from app.services.audit import record_audit_log

DATE_HEADERS = {"date", "txn date", "transaction date", "txndate", "posting date", "tran date"}
VALUE_DATE_HEADERS = {"value date", "val date", "valuedate"}
AMOUNT_HEADERS = {"amount", "txn amount", "transaction amount", "amt"}
CREDIT_HEADERS = {"credit", "deposit", "deposit amt", "cr", "credit amount", "deposits"}
DEBIT_HEADERS = {"debit", "withdrawal", "withdrawal amt", "dr", "debit amount", "withdrawals"}
DIRECTION_HEADERS = {"direction", "type", "dr/cr", "cr/dr", "txn type"}
REF_HEADERS = {
    "reference",
    "reference number",
    "ref no",
    "utr",
    "utr no",
    "chq/ref no",
    "cheque no",
    "transaction id",
    "ref",
}
NARRATION_HEADERS = {
    "narration",
    "description",
    "particulars",
    "remarks",
    "transaction remarks",
    "details",
}
ACCOUNT_HEADERS = {"account", "account no", "account number", "account id", "acct no"}

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d/%m/%y",
    "%d-%m-%y",
    "%d %b %Y",
    "%d-%b-%Y",
)

_UTR_RE = re.compile(r"\b([A-Z0-9]{8,22})\b")
_STOP_WORDS = {"pvt", "ltd", "llp", "co", "the", "and", "enterprises", "traders", "demo", "inc"}


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", h.strip().lower().replace("_", " ").replace(".", ""))


def _parse_date(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    txt = str(raw).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(txt, fmt).date()
        except ValueError:
            continue
    return None


def _parse_decimal(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "").replace("₹", "").replace("INR", "").strip()
    if not s or s in {"-", "--", "N/A", "na"}:
        return None
    try:
        val = Decimal(s)
        if not val.is_finite():
            return None
        return to_money(abs(val))
    except (InvalidOperation, ValueError):
        return None


def _read_tabular_rows(
    file_name: str, content: bytes
) -> tuple[list[str], list[dict[str, Any]], bool]:
    max_bytes = get_settings().max_upload_size_mb * 1024 * 1024
    if len(content) == 0:
        raise CollectIQError("Bank statement file is empty.", status_code=422)
    if len(content) > max_bytes:
        raise CollectIQError(
            f"File exceeds maximum allowed size ({get_settings().max_upload_size_mb} MB).",
            status_code=413,
        )

    suffix = Path(file_name).suffix.lower()
    if suffix == ".csv":
        if b"\x00" in content:
            raise CollectIQError("Binary file rejected for CSV bank statement.", status_code=422)
        text = content.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        headers = [h.strip() for h in (reader.fieldnames or []) if h and h.strip()]
        rows = [
            {k.strip(): v for k, v in row.items() if k and k.strip()}
            for row in reader
            if any(str(v or "").strip() for v in row.values())
        ]
        truncated = len(rows) > 2000
        return headers, rows[:2000], truncated

    if suffix == ".xlsx":
        from zipfile import BadZipFile, ZipFile

        if not content.startswith(b"PK\x03\x04"):
            raise CollectIQError("Invalid XLSX archive signature.", status_code=422)
        try:
            with ZipFile(io.BytesIO(content)) as archive:
                files = archive.infolist()
                if (
                    "xl/workbook.xml" not in archive.namelist()
                    or len(files) > 2048
                    or sum(item.file_size for item in files) > 64 * 1024 * 1024
                ):
                    raise CollectIQError(
                        "Invalid or oversized workbook archive.", status_code=422
                    )
        except BadZipFile:
            raise CollectIQError("Invalid workbook archive.", status_code=422) from None
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            ws = wb.active
            if ws is None:
                raise CollectIQError("Workbook contains no readable sheet.", status_code=422)
            raw_rows = list(ws.iter_rows(values_only=True, max_row=2002))
        finally:
            wb.close()
        if not raw_rows:
            return [], [], False
        headers = [str(c or "").strip() for c in raw_rows[0]]
        rows = []
        for r in raw_rows[1:]:
            if not any(c is not None and str(c).strip() != "" for c in r):
                continue
            rows.append({headers[i]: r[i] for i in range(min(len(headers), len(r))) if headers[i]})
        truncated = len(rows) > 2000
        return [h for h in headers if h], rows[:2000], truncated

    raise CollectIQError(
        "Unsupported bank statement format. Upload a documented CSV or XLSX file.",
        status_code=422,
    )


def _match_col(headers: list[str], candidates: set[str]) -> str | None:
    for h in headers:
        if _norm(h) in candidates:
            return h
    for h in headers:
        nh = _norm(h)
        if any(c in nh for c in candidates):
            return h
    return None


def _customer_tokens(name: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", name.lower())
    return {tok for tok in cleaned.split() if len(tok) >= 4 and tok not in _STOP_WORDS}


def parse_and_match_bank_statement(
    db: Session,
    *,
    organization_id: UUID,
    file_name: str,
    content: bytes,
) -> dict[str, Any]:
    """Parse bank statement CSV/XLSX and suggest explainable invoice matches."""
    file_hash = hashlib.sha256(content).hexdigest()
    headers, raw_rows, truncated = _read_tabular_rows(file_name, content)
    if not headers:
        raise CollectIQError("No header columns detected in bank statement.", status_code=422)

    col_date = _match_col(headers, DATE_HEADERS)
    col_val_date = _match_col(headers, VALUE_DATE_HEADERS)
    col_amt = _match_col(headers, AMOUNT_HEADERS)
    col_cr = _match_col(headers, CREDIT_HEADERS)
    col_dr = _match_col(headers, DEBIT_HEADERS)
    col_dir = _match_col(headers, DIRECTION_HEADERS)
    col_ref = _match_col(headers, REF_HEADERS)
    col_nar = _match_col(headers, NARRATION_HEADERS)
    col_acc = _match_col(headers, ACCOUNT_HEADERS)

    if col_date is None or (col_amt is None and col_cr is None and col_dr is None):
        raise CollectIQError(
            "Required columns missing. Include Date and Amount (or Deposit/Withdrawal columns).",
            status_code=422,
        )

    # Load tenant open invoices, existing payment references, and active commitments
    open_invoices = db.execute(
        select(Invoice, Customer.display_name)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(
            Invoice.organization_id == organization_id,
            Invoice.outstanding_amount > ZERO,
            Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
        )
    ).all()

    existing_refs = {
        str(r[0]).strip().upper()
        for r in db.execute(
            select(Payment.reference_number).where(
                Payment.organization_id == organization_id,
                Payment.reference_number.is_not(None),
            )
        ).all()
        if r[0]
    }
    existing_pay_sigs = {
        (p.payment_date.isoformat(), f"{to_money(p.amount):.2f}")
        for p in db.execute(
            select(Payment).where(Payment.organization_id == organization_id)
        )
        .scalars()
        .all()
    }

    commitments_by_inv: dict[UUID, list[PaymentCommitment]] = {}
    for c in (
        db.execute(
            select(PaymentCommitment).where(
                PaymentCommitment.organization_id == organization_id,
                PaymentCommitment.invoice_id.is_not(None),
                PaymentCommitment.status.in_(["confirmed", "pending", "partially_fulfilled"]),
            )
        )
        .scalars()
        .all()
    ):
        if c.invoice_id is not None:
            commitments_by_inv.setdefault(c.invoice_id, []).append(c)

    transactions: list[dict[str, Any]] = []
    skipped_errors: list[dict[str, Any]] = []
    credit_count = 0
    high_conf_count = 0
    duplicate_count = 0

    for idx, row in enumerate(raw_rows, start=2):
        txn_date = _parse_date(row.get(col_date))
        if txn_date is None:
            skipped_errors.append({"row": idx, "reason": "Invalid or missing transaction date."})
            continue

        val_date = _parse_date(row.get(col_val_date)) if col_val_date else None
        direction = "credit"
        amount: Decimal | None = None

        if col_cr is not None or col_dr is not None:
            cr_val = _parse_decimal(row.get(col_cr)) if col_cr else None
            dr_val = _parse_decimal(row.get(col_dr)) if col_dr else None
            if cr_val and cr_val > ZERO:
                direction = "credit"
                amount = cr_val
            elif dr_val and dr_val > ZERO:
                direction = "debit"
                amount = dr_val
        elif col_amt is not None:
            raw_amt = row.get(col_amt)
            raw_str = str(raw_amt or "").strip()
            amount = _parse_decimal(raw_amt)
            if col_dir and row.get(col_dir):
                d_txt = str(row.get(col_dir)).strip().lower()
                direction = "debit" if d_txt in {"dr", "debit", "d", "outflow"} else "credit"
            elif raw_str.startswith("-"):
                direction = "debit"

        if amount is None or amount <= ZERO:
            skipped_errors.append({"row": idx, "reason": "Missing or zero transaction amount."})
            continue

        ref_raw = str(row.get(col_ref) or "").strip() if col_ref else ""
        narration = str(row.get(col_nar) or "").strip() if col_nar else ""
        account_id = str(row.get(col_acc) or "").strip() if col_acc else ""
        if not ref_raw and narration:
            m = _UTR_RE.search(narration.upper())
            if m:
                ref_raw = m.group(1)

        sig_key = f"{file_hash[:12]}:{idx}:{txn_date.isoformat()}:{amount:.2f}"
        # Only exact UTR/ref match (case-insensitive) is a hard duplicate; when no ref exists,
        # same (date, amount) raises a soft warning so two buyers paying same amount aren't blocked.
        ref_matches_existing = bool(ref_raw) and ref_raw.upper() in existing_refs
        same_date_amt_exists = (txn_date.isoformat(), f"{amount:.2f}") in existing_pay_sigs
        is_duplicate = ref_matches_existing
        possible_duplicate = (not ref_raw) and same_date_amt_exists
        if is_duplicate:
            duplicate_count += 1

        candidates: list[dict[str, Any]] = []
        if direction == "credit" and not is_duplicate:
            credit_count += 1
            nar_lower = narration.lower()
            ref_upper = ref_raw.upper()
            for inv, cust_name in open_invoices:
                bal = to_money(inv.outstanding_amount)
                score = 0.0
                evidence: list[str] = []

                if inv.invoice_number.lower() in nar_lower or (
                    ref_upper and inv.invoice_number.upper() in ref_upper
                ):
                    score += 0.55
                    evidence.append(f"Invoice ref '{inv.invoice_number}' found in narration/ref")

                if amount == bal:
                    score += 0.40
                    evidence.append("Exact match with open invoice balance")
                elif amount < bal:
                    commits = commitments_by_inv.get(inv.id, [])
                    matched_c = next(
                        (
                            c
                            for c in commits
                            if c.promised_amount is not None
                            and to_money(c.promised_amount) == amount
                        ),
                        None,
                    )
                    if matched_c is not None:
                        score += 0.35
                        evidence.append("Exact match with active partial payment commitment")

                toks = _customer_tokens(cust_name)
                hit_toks = [t for t in toks if t in nar_lower]
                if hit_toks:
                    score += min(0.30, 0.15 * len(hit_toks))
                    evidence.append(f"Buyer name match ({', '.join(hit_toks[:2])})")

                day_diff = abs((txn_date - inv.due_date).days)
                if day_diff <= 10:
                    score += 0.08
                    evidence.append(f"Txn date within {day_diff}d of due date")

                if score >= 0.35:
                    capped = round(min(0.99, score), 2)
                    candidates.append(
                        {
                            "invoice_id": str(inv.id),
                            "invoice_number": inv.invoice_number,
                            "customer_id": str(inv.customer_id),
                            "customer_name": cust_name,
                            "outstanding_amount": f"{bal:.2f}",
                            "suggested_allocation": f"{min(amount, bal):.2f}",
                            "match_score": capped,
                            "evidence": evidence,
                        }
                    )

            candidates.sort(key=lambda c: float(c["match_score"]), reverse=True)
            candidates = candidates[:3]
        elif direction == "credit":
            credit_count += 1

        if is_duplicate:
            band = "duplicate"
        elif direction == "debit":
            band = "debit_ignored"
        elif not candidates:
            band = "unmatched"
        elif (
            float(candidates[0]["match_score"]) >= 0.75
            and (
                len(candidates) == 1
                or float(candidates[0]["match_score"]) - float(candidates[1]["match_score"]) >= 0.20
            )
        ):
            band = "high"
            high_conf_count += 1
        elif float(candidates[0]["match_score"]) >= 0.55:
            band = "medium"
        else:
            band = "ambiguous"

        transactions.append(
            {
                "row_number": idx,
                "txn_key": sig_key,
                "transaction_date": txn_date.isoformat(),
                "value_date": val_date.isoformat() if val_date else None,
                "direction": direction,
                "amount": f"{amount:.2f}",
                "reference_number": ref_raw or None,
                "narration": narration[:240],
                "account_identifier": account_id or None,
                "is_duplicate": is_duplicate,
                "possible_duplicate": possible_duplicate,
                "match_band": band,
                "requires_review": band != "high" or possible_duplicate,
                "uncertainty_note": (
                    "Duplicate UTR/reference already recorded in ledger."
                    if is_duplicate
                    else (
                        (
                            "No UTR supplied and another payment has same date+amount "
                            "— verify carefully."
                        )
                        if possible_duplicate
                        else (
                            "Multiple close matches or partial evidence — confirm manually."
                            if band in {"ambiguous", "medium"}
                            else (
                                "No reliable match found — assign manually or leave unmatched."
                                if band == "unmatched"
                                else "Strong match evidence; still requires explicit human confirm."
                            )
                        )
                    )
                ),
                "candidates": candidates,
            }
        )

    return {
        "file_name": file_name,
        "file_hash_sha256": file_hash,
        "detected_columns": {
            "date": col_date,
            "value_date": col_val_date,
            "amount": col_amt,
            "credit": col_cr,
            "debit": col_dr,
            "direction": col_dir,
            "reference": col_ref,
            "narration": col_nar,
            "account": col_acc,
        },
        "summary": {
            "total_parsed": len(transactions),
            "truncated_at_2000_rows": truncated,
            "credits": credit_count,
            "high_confidence_matches": high_conf_count,
            "duplicates_detected": duplicate_count,
            "skipped_errors": len(skipped_errors),
        },
        "errors": skipped_errors[:50],
        "transactions": transactions,
    }


def confirm_bank_reconciliation(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    customer_id: UUID,
    invoice_id: UUID,
    payment_date: date,
    amount: Decimal,
    reference_number: str | None,
    txn_key: str,
    notes: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Post a human-confirmed bank credit through the transactional payment ledger."""
    amt = to_money(amount)
    if amt <= ZERO:
        raise CollectIQError("Reconciliation amount must be greater than zero.", status_code=422)

    inv = db.execute(
        select(Invoice).where(
            Invoice.id == invoice_id,
            Invoice.organization_id == organization_id,
            Invoice.customer_id == customer_id,
        )
    ).scalar_one_or_none()
    if inv is None:
        raise CollectIQError(
            "Invoice not found for customer in this organization.", status_code=404
        )

    if amt > to_money(inv.outstanding_amount):
        raise ConflictError(
            f"Amount ₹{amt:.2f} exceeds invoice outstanding balance "
            f"₹{to_money(inv.outstanding_amount):.2f}."
        )

    if reference_number:
        clean_ref = reference_number.strip()
        dup = db.execute(
            select(Payment.id).where(
                Payment.organization_id == organization_id,
                Payment.status == "posted",
                func.upper(Payment.reference_number) == clean_ref.upper(),
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError(f"Duplicate reference number '{clean_ref}' already posted.")

    idem_key = f"bankrecon:{hashlib.sha256(txn_key.encode()).hexdigest()[:24]}"
    # Flush payment + audit log inside ONE atomic database transaction
    payment = record_payment(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        payload=PaymentCreate(
            customer_id=customer_id,
            payment_date=payment_date,
            amount=amt,
            payment_mode=PaymentMode.NEFT,
            reference_number=reference_number.strip() if reference_number else None,
            notes=notes or f"Bank statement reconciliation ({txn_key})",
            allocations=[AllocationItemInput(invoice_id=invoice_id, allocated_amount=amt)],
        ),
        idempotency_key=idem_key,
        request_id=request_id,
        commit=False,
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="bank_reconciliation.confirmed",
        entity_type="payment",
        entity_id=payment.id,
        request_id=request_id,
        after_summary={
            "invoice_id": str(invoice_id),
            "amount": f"{amt:.2f}",
            "txn_key": txn_key,
        },
    )
    db.commit()
    return {
        "payment_id": str(payment.id),
        "invoice_id": str(invoice_id),
        "allocated_amount": f"{amt:.2f}",
        "idempotency_key": idem_key,
        "status": "reconciled",
    }
