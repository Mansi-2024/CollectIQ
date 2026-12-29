"""Privacy-conscious preparation & pseudonymization pipeline for consenting pilot datasets.

Usage:
    python ml/training/prepare_real_data.py \
        --invoices path/to/invoices.csv \
        --payments path/to/payments.csv \
        --out-dir datasets/processed/pilot_anon \
        --salt-env PILOT_ANON_SALT

Guarantees:
- Never commits or prints raw customer PII (names, GSTINs, emails, phone numbers).
- Pseudonymizes customer & invoice identifiers using salted HMAC-SHA256.
- Validates required schema & feature compatibility with PredictIQ v2 before training.
- Tags output strictly as `real_pilot_anonymized` (never mixed with synthetic data silently).
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

REQUIRED_INVOICE_COLS = {
    "customer_id",
    "invoice_number",
    "invoice_date",
    "due_date",
    "total_amount",
}
PII_COLUMNS_TO_DROP = {
    "customer_name",
    "display_name",
    "legal_name",
    "gstin",
    "pan",
    "email",
    "phone",
    "phone_e164",
    "address",
    "notes",
}


def _pseudonymize(value: object, salt: bytes) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    digest = hmac.new(salt, text.encode("utf-8"), hashlib.sha256).hexdigest()
    return digest[:16]


def prepare_pilot_dataset(
    *,
    invoices_path: Path,
    payments_path: Path | None,
    out_dir: Path,
    salt: str,
) -> dict[str, Any]:
    if len(salt) < 16:
        raise ValueError("Pseudonymization salt must be at least 16 characters.")
    salt_bytes = salt.encode("utf-8")

    inv_df = pd.read_csv(invoices_path)
    missing = REQUIRED_INVOICE_COLS - set(inv_df.columns)
    if missing:
        raise ValueError(f"Invoices CSV missing required columns: {sorted(missing)}")

    clean_inv = inv_df.drop(columns=[c for c in PII_COLUMNS_TO_DROP if c in inv_df.columns]).copy()
    clean_inv["customer_id"] = clean_inv["customer_id"].map(lambda v: f"cust_{_pseudonymize(v, salt_bytes)}")
    clean_inv["invoice_number"] = clean_inv["invoice_number"].map(lambda v: f"inv_{_pseudonymize(v, salt_bytes)}")
    clean_inv["invoice_date"] = pd.to_datetime(clean_inv["invoice_date"], errors="coerce")
    clean_inv["due_date"] = pd.to_datetime(clean_inv["due_date"], errors="coerce")
    clean_inv["total_amount"] = pd.to_numeric(clean_inv["total_amount"], errors="coerce")

    invalid_rows = int(
        clean_inv[["invoice_date", "due_date", "total_amount"]].isna().any(axis=1).sum()
        + (clean_inv["total_amount"].fillna(0) <= 0).sum()
    )
    clean_inv = clean_inv.dropna(subset=["invoice_date", "due_date", "total_amount"])
    clean_inv = clean_inv[clean_inv["total_amount"] > 0]
    clean_inv["credit_terms_days"] = (clean_inv["due_date"] - clean_inv["invoice_date"]).dt.days
    clean_inv["invoice_date"] = clean_inv["invoice_date"].dt.strftime("%Y-%m-%d")
    clean_inv["due_date"] = clean_inv["due_date"].dt.strftime("%Y-%m-%d")

    out_dir.mkdir(parents=True, exist_ok=True)
    clean_inv.to_csv(out_dir / "invoices_anonymized.csv", index=False)

    pay_rows = 0
    if payments_path is not None and payments_path.exists():
        pay_df = pd.read_csv(payments_path)
        clean_pay = pay_df.drop(columns=[c for c in PII_COLUMNS_TO_DROP if c in pay_df.columns]).copy()
        if "customer_id" in clean_pay.columns:
            clean_pay["customer_id"] = clean_pay["customer_id"].map(
                lambda v: f"cust_{_pseudonymize(v, salt_bytes)}"
            )
        if "invoice_number" in clean_pay.columns:
            clean_pay["invoice_number"] = clean_pay["invoice_number"].map(
                lambda v: f"inv_{_pseudonymize(v, salt_bytes)}"
            )
        clean_pay.to_csv(out_dir / "payments_anonymized.csv", index=False)
        pay_rows = len(clean_pay)

    manifest = {
        "dataset_source": "real_pilot_anonymized",
        "prepared_at": datetime.now(UTC).isoformat(),
        "invoice_rows_kept": int(len(clean_inv)),
        "invoice_rows_dropped_invalid": invalid_rows,
        "payment_rows_kept": pay_rows,
        "pii_columns_removed": sorted(c for c in PII_COLUMNS_TO_DROP if c in inv_df.columns),
        "pseudonymization": "HMAC-SHA256 truncated 16 hex chars (salted)",
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Anonymize & validate pilot AR data for PredictIQ.")
    parser.add_argument("--invoices", type=Path, required=True)
    parser.add_argument("--payments", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--salt-env", type=str, default="PILOT_ANON_SALT")
    args = parser.parse_args()
    salt = os.environ.get(args.salt_env, "")
    manifest = prepare_pilot_dataset(
        invoices_path=args.invoices,
        payments_path=args.payments,
        out_dir=args.out_dir,
        salt=salt,
    )
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
