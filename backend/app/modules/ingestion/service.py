import csv
import hashlib
import io
import re
import shutil
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import UUID

import openpyxl
import pdfplumber
import pymupdf
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import CollectIQError, ConflictError, NotFoundError
from app.models.enums import ImportJobStatus, ImportSourcePreset, PaymentMode
from app.models.intelligence import CustomerExternalIdentifier, ImportRowError
from app.models.operations import ImportJob
from app.models.receivables import Customer, Invoice, Payment
from app.modules.receivables.money import ZERO, to_money
from app.modules.receivables.service import create_invoice, record_payment
from app.schemas.ingestion import ImportJobOut
from app.schemas.receivables import AllocationItemInput, InvoiceCreate, PaymentCreate
from app.services.audit import record_audit_log

INVOICE_FIELD_ALIASES: dict[str, list[str]] = {
    "invoice_number": [
        "invoice_number",
        "invoice number",
        "invoice no",
        "invoice no.",
        "inv no",
        "voucher no",
        "voucher no.",
        "bill no",
        "ref no",
        "invoice#",
    ],
    "customer_name": [
        "customer_name",
        "customer name",
        "party name",
        "party",
        "buyer",
        "buyer name",
        "account name",
        "customer",
        "ledger",
    ],
    "gstin": ["gstin", "gstin/uin", "customer gstin", "gst no", "gst number", "gst treatment"],
    "invoice_date": [
        "invoice_date",
        "invoice date",
        "inv date",
        "voucher date",
        "bill date",
        "date",
    ],
    "due_date": ["due_date", "due date", "payment due date", "due on"],
    "total_amount": [
        "total_amount",
        "total amount",
        "total",
        "invoice amount",
        "gross total",
        "net amount",
        "amount",
        "grand total",
        "invoice total",
    ],
    "subtotal_amount": [
        "subtotal_amount",
        "subtotal",
        "sub total",
        "taxable value",
        "taxable amount",
    ],
    "tax_amount": ["tax_amount", "tax amount", "gst amount", "total tax", "tax total", "tax"],
    "tds_deducted_amount": ["tds_deducted_amount", "tds", "tds amount", "tds deducted"],
    "email": ["email", "customer email", "email id"],
    "phone_e164": ["phone", "mobile", "phone number", "contact", "phone_e164"],
    "external_customer_id": ["customer_code", "customer id", "party code", "ledger code"],
}

PAYMENT_FIELD_ALIASES: dict[str, list[str]] = {
    "payment_date": [
        "payment_date",
        "payment date",
        "receipt date",
        "clear date",
        "cleared date",
        "transaction date",
        "date",
    ],
    "amount": [
        "amount",
        "payment_amount",
        "amount received",
        "received amount",
        "paid amount",
        "receipt amount",
    ],
    "customer_name": ["customer_name", "customer name", "party name", "party", "customer"],
    "invoice_number": [
        "invoice_number",
        "invoice number",
        "invoice no",
        "bill no",
        "voucher no",
        "reference invoice",
    ],
    "payment_mode": ["payment_mode", "payment mode", "mode", "method", "instrument"],
    "reference_number": [
        "reference_number",
        "reference number",
        "utr",
        "utr no",
        "cheque no",
        "txn ref",
        "reference",
    ],
}

INVOICE_REQUIRED_FIELDS = {"invoice_number", "customer_name", "invoice_date", "total_amount"}
PAYMENT_REQUIRED_FIELDS = {"payment_date", "amount"}

DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d.%m.%Y",
    "%d-%b-%Y",
    "%d-%b-%y",
    "%d %b %Y",
    "%Y/%m/%d",
    "%m/%d/%Y",
)

GSTIN_EXTRACT_RE = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1})\b")
INV_NUM_EXTRACT_RE = re.compile(
    r"(?:invoice\s*(?:no\.?|number|#)|bill\s*no\.?)\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-_]{2,40})",
    re.IGNORECASE,
)
TOTAL_EXTRACT_RE = re.compile(
    r"(?:grand\s*total|invoice\s*total|total\s*amount|amount\s*due)\s*[:\-]?\s*"
    r"(?:INR|Rs\.?|₹)?\s*([0-9,]+\.?[0-9]{0,2})",
    re.IGNORECASE,
)
SUBTOTAL_EXTRACT_RE = re.compile(
    r"(?:sub\s*total|taxable\s*value|taxable\s*amount)\s*[:\-]?\s*"
    r"(?:INR|Rs\.?|₹)?\s*([0-9,]+\.?[0-9]{0,2})",
    re.IGNORECASE,
)
CGST_EXTRACT_RE = re.compile(
    r"cgst\s*(?:@\s*\d+%?)?\s*[:\-]?\s*(?:INR|Rs\.?|₹)?\s*([0-9,]+\.?[0-9]{0,2})", re.I
)
SGST_EXTRACT_RE = re.compile(
    r"sgst\s*(?:@\s*\d+%?)?\s*[:\-]?\s*(?:INR|Rs\.?|₹)?\s*([0-9,]+\.?[0-9]{0,2})", re.I
)
IGST_EXTRACT_RE = re.compile(
    r"igst\s*(?:@\s*\d+%?)?\s*[:\-]?\s*(?:INR|Rs\.?|₹)?\s*([0-9,]+\.?[0-9]{0,2})", re.I
)
DATE_EXTRACT_RE = re.compile(
    r"(?:invoice\s*date|bill\s*date|date)\s*[:\-]?\s*"
    r"(\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{4}-\d{2}-\d{2})",
    re.IGNORECASE,
)
DUE_DATE_EXTRACT_RE = re.compile(
    r"(?:due\s*date|payment\s*due|due\s*on)\s*[:\-]?\s*"
    r"(\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{4}-\d{2}-\d{2})",
    re.IGNORECASE,
)
PO_EXTRACT_RE = re.compile(
    r"(?:p\.?o\.?\s*(?:no\.?|number|#)|purchase\s*order)\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-_]{2,40})",
    re.IGNORECASE,
)
BILL_TO_RE = re.compile(r"(?:bill\s*to|buyer|customer)\s*[:\-]?\s*([^\n\r]{3,120})", re.IGNORECASE)


def is_ocr_available() -> bool:
    settings = get_settings()
    if not settings.ocr_enabled:
        return False
    cmd = settings.tesseract_cmd or "tesseract"
    return shutil.which(cmd) is not None


def _validate_upload(file_name: str, content: bytes) -> str:
    settings = get_settings()
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    if not content:
        raise CollectIQError("Uploaded file is empty.", code="EMPTY_FILE", status_code=400)
    if len(content) > max_bytes:
        raise CollectIQError(
            f"File exceeds maximum allowed size of {settings.max_upload_size_mb} MB.",
            code="FILE_TOO_LARGE",
            status_code=413,
        )

    ext = Path(file_name).suffix.lower()
    if ext not in settings.allowed_extensions_set:
        allowed = ", ".join(sorted(settings.allowed_extensions_set))
        raise CollectIQError(
            f"Unsupported file type '{ext}'. Allowed: {allowed}.",
            code="UNSUPPORTED_FILE_TYPE",
            status_code=400,
        )

    if ext == ".pdf" and not content.startswith(b"%PDF-"):
        raise CollectIQError("Invalid PDF file signature.", code="INVALID_FILE_SIGNATURE")
    if ext == ".xlsx" and not content.startswith(b"PK\x03\x04"):
        raise CollectIQError("Invalid XLSX archive signature.", code="INVALID_FILE_SIGNATURE")
    if ext == ".csv" and b"\x00" in content:
        raise CollectIQError("Expected a text CSV.", code="INVALID_FILE_SIGNATURE")
    if ext == ".xlsx":
        from io import BytesIO
        from zipfile import BadZipFile, ZipFile

        try:
            with ZipFile(BytesIO(content)) as archive:
                files = archive.infolist()
                if (
                    "xl/workbook.xml" not in archive.namelist()
                    or len(files) > 2048
                    or sum(item.file_size for item in files) > 64 * 1024 * 1024
                ):
                    raise CollectIQError("Invalid or oversized workbook.", code="INVALID_WORKBOOK")
        except BadZipFile:
            raise CollectIQError("Invalid workbook archive.", code="INVALID_WORKBOOK") from None
    return ext


def _normalize_header(raw: str) -> str:
    return re.sub(r"\s+", " ", raw.strip().lower())


def auto_map_columns(
    headers: list[str],
    *,
    import_type: str = "invoices",
    requested_preset: str | None = None,
) -> tuple[dict[str, str], dict[str, str], str]:
    aliases_map = PAYMENT_FIELD_ALIASES if import_type == "payments" else INVOICE_FIELD_ALIASES
    mapping: dict[str, str] = {}
    confidence: dict[str, str] = {}
    normalized = {_normalize_header(h): h for h in headers if h.strip()}

    for target_field, aliases in aliases_map.items():
        if _normalize_header(target_field) in normalized:
            mapping[target_field] = normalized[_normalize_header(target_field)]
            confidence[target_field] = "exact"
            continue
        for alias in aliases:
            if alias in normalized:
                mapping[target_field] = normalized[alias]
                confidence[target_field] = "alias"
                break

    if requested_preset in {"tally", "zoho", "generic", "pdf"}:
        preset = requested_preset
    else:
        lower_headers = set(normalized.keys())
        if "voucher no" in lower_headers or "party name" in lower_headers:
            preset = ImportSourcePreset.TALLY.value
        elif "invoice number" in lower_headers and "customer name" in lower_headers:
            preset = ImportSourcePreset.ZOHO.value
        else:
            preset = ImportSourcePreset.GENERIC.value

    return mapping, confidence, preset


def _parse_date(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    text = str(raw).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _parse_decimal(raw: Any) -> Decimal | None:
    if raw is None or raw == "":
        return None
    cleaned = re.sub(r"[₹,\s]", "", str(raw).strip())
    cleaned = re.sub(r"^(?:INR|Rs\.?)", "", cleaned, flags=re.IGNORECASE).strip()
    if not cleaned:
        return None
    try:
        return to_money(Decimal(cleaned))
    except (InvalidOperation, ValueError):
        return None


def _parse_csv(content: bytes) -> tuple[list[str], list[dict[str, Any]]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")

    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","

    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    headers = [str(h).strip() for h in (reader.fieldnames or []) if h is not None]
    rows: list[dict[str, Any]] = []
    for raw_row in reader:
        cleaned = {
            str(k).strip(): (v.strip() if isinstance(v, str) else v)
            for k, v in raw_row.items()
            if k is not None
        }
        if any(val not in (None, "") for val in cleaned.values()):
            rows.append(cleaned)
    return headers, rows


def _parse_xlsx(
    content: bytes,
    *,
    sheet_name: str | None = None,
) -> tuple[list[str], list[dict[str, Any]], list[str], str]:
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    try:
        sheet_names = list(wb.sheetnames)
        if not sheet_names:
            return [], [], [], ""
        chosen = sheet_name if (sheet_name and sheet_name in sheet_names) else sheet_names[0]
        ws = wb[chosen]
        all_rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()

    if not all_rows:
        return [], [], sheet_names, chosen
    headers = [str(cell).strip() if cell is not None else "" for cell in all_rows[0]]
    rows: list[dict[str, Any]] = []
    for raw_row in all_rows[1:]:
        row_dict: dict[str, Any] = {}
        for idx, header in enumerate(headers):
            if not header:
                continue
            val = raw_row[idx] if idx < len(raw_row) else None
            if isinstance(val, datetime):
                row_dict[header] = val.date().isoformat()
            elif isinstance(val, date):
                row_dict[header] = val.isoformat()
            else:
                row_dict[header] = val
        if any(val not in (None, "") for val in row_dict.values()):
            rows.append(row_dict)
    return [h for h in headers if h], rows, sheet_names, chosen


def _parse_pdf(
    content: bytes,
) -> tuple[list[str], list[dict[str, Any]], dict[str, Any] | None, bool, str | None]:
    """Extract invoice fields from digital PDFs without inventing missing dates or amounts."""
    text_parts: list[str] = []
    with pymupdf.open(stream=content, filetype="pdf") as doc:
        page_count = len(doc)
        for page in doc:
            text_parts.append(page.get_text("text"))

    full_text = "\n".join(text_parts).strip()
    if len(full_text) < 20:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            plumber_parts = [p.extract_text() or "" for p in pdf.pages]
        full_text = "\n".join(plumber_parts).strip()

    if len(full_text) < 20:
        if not is_ocr_available():
            return (
                [],
                [],
                {"page_count": page_count, "ocr_available": False},
                False,
                (
                    "No selectable text found in PDF (likely a scanned invoice). "
                    "Tesseract OCR is currently disabled/unavailable on this server; "
                    "please upload a digital PDF or CSV/XLSX export."
                ),
            )
        return [], [], {"page_count": page_count}, False, "OCR pipeline awaits Tesseract setup."

    inv_match = INV_NUM_EXTRACT_RE.search(full_text)
    gstin_match = GSTIN_EXTRACT_RE.search(full_text.upper())
    total_match = TOTAL_EXTRACT_RE.search(full_text)
    subtotal_match = SUBTOTAL_EXTRACT_RE.search(full_text)
    cgst_match = CGST_EXTRACT_RE.search(full_text)
    sgst_match = SGST_EXTRACT_RE.search(full_text)
    igst_match = IGST_EXTRACT_RE.search(full_text)
    date_match = DATE_EXTRACT_RE.search(full_text)
    due_match = DUE_DATE_EXTRACT_RE.search(full_text)
    po_match = PO_EXTRACT_RE.search(full_text)
    bill_to_match = BILL_TO_RE.search(full_text)

    def _clean(m: re.Match[str] | None) -> str:
        return m.group(1).strip() if m else ""

    fields = {
        "invoice_number": _clean(inv_match),
        "customer_name": _clean(bill_to_match),
        "gstin": _clean(gstin_match).upper(),
        "invoice_date": _clean(date_match),
        "due_date": _clean(due_match),  # NEVER invented when absent
        "subtotal_amount": _clean(subtotal_match),
        "cgst_amount": _clean(cgst_match),
        "sgst_amount": _clean(sgst_match),
        "igst_amount": _clean(igst_match),
        "total_amount": _clean(total_match),
        "po_reference": _clean(po_match),
        "currency": "INR" if ("₹" in full_text or "INR" in full_text.upper()) else "",
    }
    confidence = {k: ("high" if v else "missing") for k, v in fields.items()}
    pdf_meta = {
        "page_count": page_count,
        "text_length": len(full_text),
        "fields": fields,
        "field_confidence": confidence,
    }

    headers = [
        "invoice_number",
        "customer_name",
        "gstin",
        "invoice_date",
        "due_date",
        "subtotal_amount",
        "total_amount",
    ]
    parsed_row = {h: fields[h] for h in headers}
    return headers, [parsed_row], pdf_meta, False, None


def validate_mapped_rows(
    raw_rows: list[dict[str, Any]],
    column_mapping: dict[str, str],
    *,
    import_type: str = "invoices",
    existing_invoice_numbers: set[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, int]:
    """Validate mapped invoice or payment rows into (valid, issues, duplicates, warnings)."""
    valid_records: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    duplicates = 0
    warnings = 0

    required = PAYMENT_REQUIRED_FIELDS if import_type == "payments" else INVOICE_REQUIRED_FIELDS
    missing_required = sorted(required - set(column_mapping.keys()))
    if missing_required:
        issues.append(
            {
                "row": 0,
                "severity": "error",
                "field": ", ".join(missing_required),
                "message": f"Missing required column mappings: {', '.join(missing_required)}",
            }
        )
        return valid_records, issues, duplicates, warnings

    seen_in_file: set[str] = set()

    for idx, raw_row in enumerate(raw_rows, start=1):

        def get_val(field_name: str, _row: dict[str, Any] = raw_row) -> Any:
            col = column_mapping.get(field_name)
            return _row.get(col) if col else None

        row_errors: list[dict[str, Any]] = []

        if import_type == "payments":
            pay_date = _parse_date(get_val("payment_date"))
            amount = _parse_decimal(get_val("amount"))
            inv_num = str(get_val("invoice_number") or "").strip()
            cust_name = str(get_val("customer_name") or "").strip()
            mode_raw = str(get_val("payment_mode") or "neft").strip().lower()
            ref_num = str(get_val("reference_number") or "").strip() or None

            if pay_date is None:
                row_errors.append(
                    {
                        "row": idx,
                        "severity": "error",
                        "field": "payment_date",
                        "message": "Invalid or missing payment date.",
                    }
                )
            if amount is None or amount <= ZERO:
                row_errors.append(
                    {
                        "row": idx,
                        "severity": "error",
                        "field": "amount",
                        "message": "Payment amount must be > 0.",
                    }
                )
            if not inv_num and not cust_name:
                row_errors.append(
                    {
                        "row": idx,
                        "severity": "error",
                        "field": "invoice_number",
                        "message": (
                            "Provide either invoice_number or customer_name to match the receipt."
                        ),
                    }
                )
            if row_errors:
                issues.extend(row_errors)
                continue

            valid_modes = {m.value for m in PaymentMode}
            mode = mode_raw if mode_raw in valid_modes else PaymentMode.OTHER.value
            if mode_raw not in valid_modes:
                warnings += 1
                issues.append(
                    {
                        "row": idx,
                        "severity": "warning",
                        "field": "payment_mode",
                        "message": f"Unrecognized mode '{mode_raw}', defaulting to 'other'.",
                    }
                )

            assert pay_date is not None and amount is not None
            valid_records.append(
                {
                    "row": idx,
                    "payment_date": pay_date.isoformat(),
                    "amount": f"{amount:.2f}",
                    "invoice_number": inv_num,
                    "customer_name": cust_name,
                    "payment_mode": mode,
                    "reference_number": ref_num,
                }
            )
            continue

        # Invoice row validation
        inv_num = str(get_val("invoice_number") or "").strip()
        cust_name = str(get_val("customer_name") or "").strip()
        inv_date = _parse_date(get_val("invoice_date"))
        due_date = _parse_date(get_val("due_date"))
        total_amt = _parse_decimal(get_val("total_amount"))
        subtotal_amt = _parse_decimal(get_val("subtotal_amount"))
        tax_amt = _parse_decimal(get_val("tax_amount"))
        tds_amt = _parse_decimal(get_val("tds_deducted_amount")) or ZERO
        gstin = str(get_val("gstin") or "").strip().upper() or None
        email = str(get_val("email") or "").strip().lower() or None
        phone = str(get_val("phone_e164") or "").strip() or None
        ext_cust_id = str(get_val("external_customer_id") or "").strip() or None

        if not inv_num:
            row_errors.append(
                {
                    "row": idx,
                    "severity": "error",
                    "field": "invoice_number",
                    "message": "Invoice number is required.",
                }
            )
        if not cust_name:
            row_errors.append(
                {
                    "row": idx,
                    "severity": "error",
                    "field": "customer_name",
                    "message": "Customer name is required.",
                }
            )
        if inv_date is None:
            row_errors.append(
                {
                    "row": idx,
                    "severity": "error",
                    "field": "invoice_date",
                    "message": "Invalid or missing invoice date.",
                }
            )
        if total_amt is None or total_amt <= ZERO:
            row_errors.append(
                {
                    "row": idx,
                    "severity": "error",
                    "field": "total_amount",
                    "message": "Total amount must be > 0.",
                }
            )
        if due_date is not None and inv_date is not None and due_date < inv_date:
            row_errors.append(
                {
                    "row": idx,
                    "severity": "error",
                    "field": "due_date",
                    "message": "Due date precedes invoice date.",
                }
            )
        if inv_num and inv_num in seen_in_file:
            duplicates += 1
            issues.append(
                {
                    "row": idx,
                    "severity": "warning",
                    "field": "invoice_number",
                    "message": f"Duplicate invoice '{inv_num}' within uploaded file (will skip).",
                }
            )
            continue
        if existing_invoice_numbers and inv_num in existing_invoice_numbers:
            duplicates += 1
            warnings += 1
            issues.append(
                {
                    "row": idx,
                    "severity": "warning",
                    "field": "invoice_number",
                    "message": (
                        f"Invoice '{inv_num}' already exists in ledger (will skip on commit)."
                    ),
                }
            )
        if due_date is None and not row_errors:
            warnings += 1
            issues.append(
                {
                    "row": idx,
                    "severity": "warning",
                    "field": "due_date",
                    "message": "Due date missing; will apply customer credit terms upon commit.",
                }
            )

        if row_errors:
            issues.extend(row_errors)
            continue

        seen_in_file.add(inv_num)
        assert inv_date is not None and total_amt is not None
        valid_records.append(
            {
                "row": idx,
                "invoice_number": inv_num,
                "customer_name": cust_name,
                "gstin": gstin,
                "email": email,
                "phone_e164": phone,
                "external_customer_id": ext_cust_id,
                "invoice_date": inv_date.isoformat(),
                "due_date": due_date.isoformat() if due_date else None,
                "total_amount": f"{total_amt:.2f}",
                "subtotal_amount": f"{subtotal_amt:.2f}" if subtotal_amt is not None else "0.00",
                "tax_amount": f"{tax_amt:.2f}" if tax_amt is not None else None,
                "tds_deducted_amount": f"{tds_amt:.2f}",
            }
        )

    return valid_records, issues, duplicates, warnings


def _persist_row_errors(
    db: Session,
    *,
    job: ImportJob,
    issues: list[dict[str, Any]],
    raw_rows: list[dict[str, Any]],
) -> None:
    db.query(ImportRowError).filter(
        ImportRowError.organization_id == job.organization_id,
        ImportRowError.import_job_id == job.id,
    ).delete()
    for issue in issues[:200]:
        row_num = int(issue.get("row", 0))
        raw_ref = raw_rows[row_num - 1] if 1 <= row_num <= len(raw_rows) else None
        db.add(
            ImportRowError(
                organization_id=job.organization_id,
                import_job_id=job.id,
                row_number=row_num,
                severity=str(issue.get("severity", "error")),
                field_name=str(issue.get("field", "unknown"))[:80],
                message=str(issue.get("message", "")),
                raw_row=raw_ref,
            )
        )


def create_import_job_from_upload(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    file_name: str,
    content: bytes,
    import_type: str = "invoices",
    source_preset: str | None = None,
    sheet_name: str | None = None,
    request_id: str | None = None,
) -> ImportJob:
    ext = _validate_upload(file_name, content)
    file_hash = hashlib.sha256(content).hexdigest()
    normalized_type = "payments" if import_type == "payments" else "invoices"

    ocr_used = False
    error_message: str | None = None
    sheet_names: list[str] = []
    selected_sheet: str | None = None
    extracted_pdf_fields: dict[str, Any] | None = None

    if ext == ".csv":
        headers, raw_rows = _parse_csv(content)
        mapping, confidence, preset = auto_map_columns(
            headers, import_type=normalized_type, requested_preset=source_preset
        )
    elif ext == ".xlsx":
        headers, raw_rows, sheet_names, selected_sheet = _parse_xlsx(content, sheet_name=sheet_name)
        mapping, confidence, preset = auto_map_columns(
            headers, import_type=normalized_type, requested_preset=source_preset
        )
    elif ext == ".pdf":
        headers, raw_rows, extracted_pdf_fields, ocr_used, error_message = _parse_pdf(content)
        mapping = {h: h for h in headers}
        confidence = {h: "pdf_extracted" for h in headers}
        preset = ImportSourcePreset.PDF.value
        normalized_type = "invoices"
    else:
        raise CollectIQError(
            "Legacy .xls binary spreadsheets require conversion; please save as .xlsx or .csv.",
            code="UNSUPPORTED_XLS",
            status_code=400,
        )

    existing_inv_nums: set[str] = set()
    if normalized_type == "invoices":
        existing_inv_nums = set(
            db.execute(
                select(Invoice.invoice_number).where(Invoice.organization_id == organization_id)
            )
            .scalars()
            .all()
        )

    if ext == ".pdf" and error_message:
        job_status = ImportJobStatus.NEEDS_OCR.value
        valid_rows: list[dict[str, Any]] = []
        issues: list[dict[str, Any]] = [
            {"row": 0, "severity": "error", "field": "file", "message": error_message}
        ]
        duplicates, warnings = 0, 0
    else:
        valid_rows, issues, duplicates, warnings = validate_mapped_rows(
            raw_rows,
            mapping,
            import_type=normalized_type,
            existing_invoice_numbers=existing_inv_nums,
        )
        job_status = ImportJobStatus.PREVIEW_READY.value

    job = ImportJob(
        organization_id=organization_id,
        uploaded_by_user_id=actor_id,
        file_name=Path(file_name).name[:255],
        file_type=ext.lstrip("."),
        file_hash_sha256=file_hash,
        import_type=normalized_type,
        source_preset=preset,
        status=job_status,
        sheet_names=sheet_names,
        selected_sheet=selected_sheet,
        detected_headers=headers,
        column_mapping=mapping,
        mapping_confidence=confidence,
        total_rows=len(raw_rows),
        valid_rows=len(valid_rows),
        duplicate_rows=duplicates,
        warning_rows=warnings,
        error_rows=len({e["row"] for e in issues if e["row"] > 0 and e.get("severity") == "error"}),
        parsed_rows=raw_rows[:1000],
        validation_errors=issues[:200],
        extracted_pdf_fields=extracted_pdf_fields,
        ocr_used=ocr_used,
        error_message=error_message,
    )
    db.add(job)
    db.flush()
    _persist_row_errors(db, job=job, issues=issues, raw_rows=raw_rows)
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="import_job.uploaded",
        entity_type="import_job",
        entity_id=job.id,
        request_id=request_id,
        after_summary={
            "file_name": job.file_name,
            "import_type": job.import_type,
            "source_preset": job.source_preset,
            "file_hash_sha256": file_hash[:16],
            "total_rows": job.total_rows,
            "valid_rows": job.valid_rows,
            "duplicate_rows": duplicates,
            "status": job.status,
        },
    )
    db.commit()
    db.refresh(job)
    return job


def update_import_job_mapping(
    db: Session,
    *,
    organization_id: UUID,
    job_id: UUID,
    column_mapping: dict[str, str],
) -> ImportJob:
    job = db.execute(
        select(ImportJob).where(
            ImportJob.id == job_id,
            ImportJob.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Import job not found.")
    if job.status == ImportJobStatus.COMMITTED.value:
        raise ConflictError("Cannot modify mapping of an already committed import job.")

    existing_inv_nums = (
        set(
            db.execute(
                select(Invoice.invoice_number).where(Invoice.organization_id == organization_id)
            )
            .scalars()
            .all()
        )
        if job.import_type == "invoices"
        else set()
    )

    valid_rows, issues, duplicates, warnings = validate_mapped_rows(
        job.parsed_rows,
        column_mapping,
        import_type=job.import_type,
        existing_invoice_numbers=existing_inv_nums,
    )
    job.column_mapping = column_mapping
    job.mapping_confidence = {k: "manual" for k in column_mapping}
    job.valid_rows = len(valid_rows)
    job.duplicate_rows = duplicates
    job.warning_rows = warnings
    job.error_rows = len(
        {e["row"] for e in issues if e["row"] > 0 and e.get("severity") == "error"}
    )
    job.validation_errors = issues[:200]
    job.status = ImportJobStatus.PREVIEW_READY.value
    _persist_row_errors(db, job=job, issues=issues, raw_rows=job.parsed_rows)
    db.commit()
    db.refresh(job)
    return job


def commit_import_job(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    job_id: UUID,
    timezone_name: str = "Asia/Kolkata",
    request_id: str | None = None,
) -> ImportJob:
    job = db.execute(
        select(ImportJob)
        .where(ImportJob.id == job_id, ImportJob.organization_id == organization_id)
        .with_for_update()
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Import job not found.")
    if job.status == ImportJobStatus.COMMITTED.value:
        raise ConflictError("This import job has already been committed.")
    if job.status == ImportJobStatus.NEEDS_OCR.value:
        raise ConflictError("Cannot commit a scanned PDF that requires OCR.")

    if job.import_type == "payments":
        return _commit_payment_import(
            db,
            job=job,
            organization_id=organization_id,
            actor_id=actor_id,
            timezone_name=timezone_name,
            request_id=request_id,
        )

    valid_rows, issues, _, _ = validate_mapped_rows(job.parsed_rows, job.column_mapping)
    if not valid_rows:
        raise CollectIQError(
            "No valid rows available to commit. Fix column mapping or upload a corrected file.",
            code="NO_VALID_ROWS",
        )

    customers_created = 0
    customers_matched = 0
    invoices_created = 0
    invoices_skipped_duplicate = 0
    commit_errors: list[dict[str, Any]] = []

    for row in valid_rows:
        inv_num = row["invoice_number"]
        existing_inv = db.execute(
            select(Invoice.id).where(
                Invoice.organization_id == organization_id,
                Invoice.invoice_number == inv_num,
            )
        ).scalar_one_or_none()
        if existing_inv is not None:
            invoices_skipped_duplicate += 1
            continue

        customer: Customer | None = None
        if row["gstin"]:
            customer = db.execute(
                select(Customer).where(
                    Customer.organization_id == organization_id,
                    Customer.gstin == row["gstin"],
                )
            ).scalar_one_or_none()
        if customer is None:
            customer = db.execute(
                select(Customer).where(
                    Customer.organization_id == organization_id,
                    func.lower(Customer.display_name) == row["customer_name"].lower(),
                )
            ).scalar_one_or_none()

        if customer is None:
            customer = Customer(
                organization_id=organization_id,
                display_name=row["customer_name"],
                gstin=row["gstin"],
                email=row["email"],
                phone_e164=row["phone_e164"],
                credit_terms_days=30,
            )
            db.add(customer)
            db.flush()
            customers_created += 1
        else:
            customers_matched += 1

        if row.get("external_customer_id"):
            ext_exists = db.execute(
                select(CustomerExternalIdentifier.id).where(
                    CustomerExternalIdentifier.organization_id == organization_id,
                    CustomerExternalIdentifier.source_system == job.source_preset,
                    CustomerExternalIdentifier.external_id == row["external_customer_id"],
                )
            ).scalar_one_or_none()
            if ext_exists is None:
                db.add(
                    CustomerExternalIdentifier(
                        organization_id=organization_id,
                        customer_id=customer.id,
                        source_system=job.source_preset,
                        external_id=row["external_customer_id"],
                        external_name=row["customer_name"],
                    )
                )

        try:
            create_invoice(
                db,
                organization_id=organization_id,
                actor_id=actor_id,
                payload=InvoiceCreate(
                    customer_id=customer.id,
                    invoice_number=inv_num,
                    invoice_date=date.fromisoformat(row["invoice_date"]),
                    due_date=date.fromisoformat(row["due_date"]) if row["due_date"] else None,
                    total_amount=Decimal(row["total_amount"]),
                    subtotal_amount=Decimal(row["subtotal_amount"]),
                    tax_amount=Decimal(row["tax_amount"])
                    if row["tax_amount"] is not None
                    else None,
                    tds_deducted_amount=Decimal(row["tds_deducted_amount"]),
                    external_reference=f"import_job:{job.id}",
                ),
                timezone_name=timezone_name,
                source=f"import_{job.source_preset}",
                request_id=request_id,
                commit=False,
            )
            invoices_created += 1
        except CollectIQError as exc:
            commit_errors.append(
                {"row": row["row"], "invoice_number": inv_num, "message": exc.message}
            )

    summary = {
        "import_type": "invoices",
        "customers_created": customers_created,
        "customers_matched": customers_matched,
        "invoices_created": invoices_created,
        "invoices_skipped_duplicate": invoices_skipped_duplicate,
        "validation_errors_count": len(issues),
        "commit_errors": commit_errors,
    }
    job.status = ImportJobStatus.COMMITTED.value
    job.committed_summary = summary
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="import_job.committed",
        entity_type="import_job",
        entity_id=job.id,
        request_id=request_id,
        after_summary=summary,
    )
    db.commit()
    db.refresh(job)
    if invoices_created > 0:
        try:
            from app.modules.predictiq.service import ensure_model_and_scores_for_org

            ensure_model_and_scores_for_org(
                db,
                organization_id=organization_id,
                actor_id=actor_id,
                timezone_name=timezone_name,
                score_missing_only=True,
            )
        except Exception:
            pass
    return job


def _commit_payment_import(
    db: Session,
    *,
    job: ImportJob,
    organization_id: UUID,
    actor_id: UUID,
    timezone_name: str,
    request_id: str | None,
) -> ImportJob:
    valid_rows, issues, _, _ = validate_mapped_rows(
        job.parsed_rows, job.column_mapping, import_type="payments"
    )
    if not valid_rows:
        raise CollectIQError(
            "No valid payment rows available to commit.",
            code="NO_VALID_ROWS",
        )

    payments_created = 0
    matched_allocations = 0
    manual_review_rows: list[dict[str, Any]] = []
    skipped_duplicates = 0

    for row in valid_rows:
        ref = row["reference_number"]
        idem_key = f"imp:{job.id}:row:{row['row']}"
        if ref:
            dup_pay = db.execute(
                select(Payment.id).where(
                    Payment.organization_id == organization_id,
                    Payment.reference_number == ref,
                    Payment.amount == Decimal(row["amount"]),
                )
            ).scalar_one_or_none()
            if dup_pay is not None:
                skipped_duplicates += 1
                continue

        invoice: Invoice | None = None
        customer: Customer | None = None

        if row["invoice_number"]:
            invoice = db.execute(
                select(Invoice).where(
                    Invoice.organization_id == organization_id,
                    Invoice.invoice_number == row["invoice_number"],
                )
            ).scalar_one_or_none()
            if invoice is not None:
                customer = db.execute(
                    select(Customer).where(Customer.id == invoice.customer_id)
                ).scalar_one_or_none()

        if customer is None and row["customer_name"]:
            customer = db.execute(
                select(Customer).where(
                    Customer.organization_id == organization_id,
                    func.lower(Customer.display_name) == row["customer_name"].lower(),
                )
            ).scalar_one_or_none()

        if customer is None:
            manual_review_rows.append(
                {
                    "row": row["row"],
                    "reason": "Unmatched customer/invoice reference — manual review required.",
                    "reference": ref or row["invoice_number"],
                }
            )
            continue

        pay_amount = Decimal(row["amount"])
        allocations: list[AllocationItemInput] = []
        if invoice is not None and invoice.customer_id == customer.id:
            if ZERO < pay_amount <= invoice.outstanding_amount:
                allocations = [
                    AllocationItemInput(invoice_id=invoice.id, allocated_amount=pay_amount)
                ]
                matched_allocations += 1
            elif invoice.outstanding_amount > ZERO:
                allocations = [
                    AllocationItemInput(
                        invoice_id=invoice.id, allocated_amount=invoice.outstanding_amount
                    )
                ]
                matched_allocations += 1
                manual_review_rows.append(
                    {
                        "row": row["row"],
                        "reason": "Payment exceeded invoice balance; remainder kept unallocated.",
                        "reference": ref or row["invoice_number"],
                    }
                )

        record_payment(
            db,
            organization_id=organization_id,
            actor_id=actor_id,
            payload=PaymentCreate(
                customer_id=customer.id,
                payment_date=date.fromisoformat(row["payment_date"]),
                amount=pay_amount,
                payment_mode=PaymentMode(row["payment_mode"]),
                reference_number=ref,
                notes=f"Imported via job {job.id}",
                allocations=allocations,
            ),
            idempotency_key=idem_key,
            commit=False,
            timezone_name=timezone_name,
            request_id=request_id,
        )
        payments_created += 1

    summary = {
        "import_type": "payments",
        "payments_created": payments_created,
        "matched_allocations": matched_allocations,
        "skipped_duplicates": skipped_duplicates,
        "manual_review_count": len(manual_review_rows),
        "manual_review_rows": manual_review_rows[:50],
        "validation_errors_count": len(issues),
    }
    job.status = ImportJobStatus.COMMITTED.value
    job.committed_summary = summary
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="import_job.payments_committed",
        entity_type="import_job",
        entity_id=job.id,
        request_id=request_id,
        after_summary=summary,
    )
    db.commit()
    db.refresh(job)
    return job


def export_import_errors_csv(
    db: Session,
    *,
    organization_id: UUID,
    job_id: UUID,
) -> str:
    job = db.execute(
        select(ImportJob).where(
            ImportJob.id == job_id,
            ImportJob.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Import job not found.")

    rows = (
        db.execute(
            select(ImportRowError)
            .where(
                ImportRowError.organization_id == organization_id,
                ImportRowError.import_job_id == job_id,
            )
            .order_by(ImportRowError.row_number.asc())
        )
        .scalars()
        .all()
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["row_number", "severity", "field_name", "message"])
    for r in rows:
        writer.writerow([r.row_number, r.severity, r.field_name, r.message])
    return buf.getvalue()


def serialize_import_job(db: Session, job: ImportJob) -> ImportJobOut:
    if job.status != ImportJobStatus.NEEDS_OCR.value:
        valid_rows, _, _, _ = validate_mapped_rows(
            job.parsed_rows, job.column_mapping, import_type=job.import_type
        )
    else:
        valid_rows = []

    is_dup_file = False
    if job.file_hash_sha256:
        earlier = db.execute(
            select(ImportJob.id).where(
                ImportJob.organization_id == job.organization_id,
                ImportJob.file_hash_sha256 == job.file_hash_sha256,
                ImportJob.id != job.id,
                ImportJob.status == ImportJobStatus.COMMITTED.value,
            )
        ).scalar_one_or_none()
        is_dup_file = earlier is not None

    return ImportJobOut(
        id=job.id,
        organization_id=job.organization_id,
        file_name=job.file_name,
        file_type=job.file_type,
        file_hash_sha256=job.file_hash_sha256,
        import_type=job.import_type,
        source_preset=job.source_preset,
        status=job.status,
        sheet_names=job.sheet_names or [],
        selected_sheet=job.selected_sheet,
        detected_headers=job.detected_headers,
        column_mapping=job.column_mapping,
        mapping_confidence=job.mapping_confidence or {},
        total_rows=job.total_rows,
        valid_rows=job.valid_rows,
        duplicate_rows=job.duplicate_rows,
        warning_rows=job.warning_rows,
        error_rows=job.error_rows,
        preview_rows=valid_rows[:25],
        validation_errors=job.validation_errors,
        extracted_pdf_fields=job.extracted_pdf_fields,
        committed_summary=job.committed_summary,
        ocr_used=job.ocr_used,
        ocr_available=is_ocr_available(),
        is_duplicate_file=is_dup_file,
        error_message=job.error_message,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )
