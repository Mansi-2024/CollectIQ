"""Read-only adapter for the candidate HighRadius H2H B2B invoice-payment benchmark.

PROVENANCE & LICENSING NOTICE:
- Candidate source: https://github.com/Hemanth9336/Invoice-Payment-Date-Prediction-Using-ML
- Observed repository license: NONE SPECIFIED (checked 2026-12-23).
- File `H2HBABBA2708.csv` is NOT bundled, downloaded, or redistributed by CollectIQ.
- Use this adapter ONLY if you have legally obtained a local copy of the dataset
  and verified your right to use it for offline benchmarking.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

EXPECTED_COLUMNS = {
    "cust_number",
    "doc_id",
    "document_create_date.1",
    "due_in_date",
    "clear_date",
    "total_open_amount",
    "invoice_currency",
}


def load_local_highradius_benchmark(csv_path: Path) -> pd.DataFrame:
    """Normalize a legally obtained local HighRadius H2H CSV into CollectIQ's canonical schema."""
    if not csv_path.exists():
        raise FileNotFoundError(
            f"Local benchmark file not found at {csv_path}. "
            "CollectIQ does not automatically download datasets without an explicit open license."
        )

    df = pd.read_csv(csv_path)
    missing = sorted(EXPECTED_COLUMNS - set(df.columns))
    if missing:
        raise ValueError(f"Missing expected HighRadius benchmark columns: {missing}")

    invoice_date = pd.to_datetime(
        df["document_create_date.1"].astype(str).str.replace(r"\.0$", "", regex=True),
        format="%Y%m%d",
        errors="coerce",
    )
    due_date = pd.to_datetime(
        df["due_in_date"].astype(str).str.replace(r"\.0$", "", regex=True),
        format="%Y%m%d",
        errors="coerce",
    )
    clear_date = pd.to_datetime(df["clear_date"], errors="coerce")

    normalized = pd.DataFrame(
        {
            "dataset_source": "highradius_h2h_benchmark_local",
            "business_code": df.get("business_code", "UNKNOWN").astype(str),
            "customer_code": df["cust_number"].astype(str),
            "invoice_number": df["doc_id"].astype(str),
            "invoice_date": invoice_date.dt.strftime("%Y-%m-%d"),
            "due_date": due_date.dt.strftime("%Y-%m-%d"),
            "full_settlement_date": clear_date.dt.strftime("%Y-%m-%d"),
            "currency": df["invoice_currency"].astype(str),
            "total_amount": pd.to_numeric(df["total_open_amount"], errors="coerce"),
            "is_settled": clear_date.notna(),
        }
    )
    normalized["days_late"] = (clear_date - due_date).dt.days
    normalized["is_late"] = (clear_date > due_date).where(clear_date.notna(), pd.NA)
    return normalized


if __name__ == "__main__":
    candidate = Path(__file__).resolve().parent / "raw" / "H2HBABBA2708.csv"
    if candidate.exists():
        frame = load_local_highradius_benchmark(candidate)
        print(f"Loaded {len(frame)} rows (settled={int(frame['is_settled'].sum())}).")
    else:
        print(
            "Benchmark adapter ready. No local H2HBABBA2708.csv present "
            "(unlicensed external download intentionally skipped)."
        )
