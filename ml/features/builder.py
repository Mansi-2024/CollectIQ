"""Leak-free temporal feature builder for PredictIQ (v2).

INVARIANT:
For every invoice evaluated at prediction snapshot `T` (default: `invoice_date`),
historical customer features ONLY use settled invoices with
`full_settlement_date < T` (strictly earlier than `T`).
Future payment dates, future statuses, future allocations, or target values
MUST NEVER enter any feature column.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

COLD_START_MIN_SETTLED = 3

FEATURE_COLUMNS: list[str] = [
    "invoice_amount_log",
    "credit_terms_days",
    "invoice_month",
    "invoice_quarter",
    "is_quarter_end_month",
    "is_festival_month",
    "prior_settled_count",
    "insufficient_history",
    "prior_avg_delay_days",
    "prior_median_delay_days",
    "prior_std_delay_days",
    "prior_delay_iqr_days",
    "prior_ewma_delay_days",
    "prior_on_time_rate",
    "prior_late_rate",
    "recent3_avg_delay_days",
    "recent3_trend_delta",
    "prior_partial_payment_rate",
    "prior_avg_invoice_log",
    "amount_vs_hist_ratio",
]


def _safe_float(value: object, default: float = np.nan) -> float:
    if value is None or pd.isna(value):
        return default
    return float(value)


def _ewma(values: np.ndarray, alpha: float = 0.45) -> float:
    """Compute exponentially weighted average favoring recent observations."""
    acc = float(values[0])
    for v in values[1:]:
        acc = alpha * float(v) + (1.0 - alpha) * acc
    return acc


def build_temporal_features(
    invoices_df: pd.DataFrame,
    payments_df: pd.DataFrame | None = None,
    *,
    snapshot_col: str = "invoice_date",
    settled_only: bool = False,
) -> pd.DataFrame:
    """Build strictly leak-free features computed only from history settled `< snapshot_date`."""
    df = invoices_df.copy()
    df["invoice_date"] = pd.to_datetime(df["invoice_date"])
    df["due_date"] = pd.to_datetime(df["due_date"])
    df["snapshot_date"] = pd.to_datetime(df[snapshot_col])
    df["total_amount"] = pd.to_numeric(df["total_amount"], errors="coerce").fillna(0.0)
    df["credit_terms_days"] = pd.to_numeric(
        df.get("credit_terms_days", (df["due_date"] - df["invoice_date"]).dt.days),
        errors="coerce",
    ).fillna(30.0)

    if "full_settlement_date" in df.columns:
        df["full_settlement_date"] = pd.to_datetime(df["full_settlement_date"], errors="coerce")
    else:
        df["full_settlement_date"] = pd.NaT

    if "days_late" in df.columns:
        df["days_late"] = pd.to_numeric(df["days_late"], errors="coerce")
    else:
        df["days_late"] = (df["full_settlement_date"] - df["due_date"]).dt.days

    if "is_late" in df.columns:
        df["is_late"] = pd.to_numeric(df["is_late"], errors="coerce")
    else:
        df["is_late"] = np.where(
            df["full_settlement_date"].notna(),
            (df["full_settlement_date"] > df["due_date"]).astype(float),
            np.nan,
        )

    # Pre-compute payment dates per invoice strictly <= settlement date
    pay_counts: dict[str, list[pd.Timestamp]] = {}
    if payments_df is not None and not payments_df.empty:
        p_df = payments_df.copy()
        p_df["payment_date"] = pd.to_datetime(p_df["payment_date"], errors="coerce")
        for inv_num, grp in p_df.groupby("invoice_number"):
            pay_counts[str(inv_num)] = sorted(grp["payment_date"].dropna().tolist())

    cust_col = "customer_code" if "customer_code" in df.columns else "customer_id"
    hist_by_customer: dict[str, list[tuple[pd.Timestamp, float, float, float, int]]] = {}
    settled_rows = df[df["full_settlement_date"].notna()].sort_values("full_settlement_date")
    for row in settled_rows.itertuples(index=False):
        key = str(getattr(row, cust_col))
        s_date = row.full_settlement_date
        d_late = _safe_float(row.days_late, 0.0)
        is_l = _safe_float(row.is_late, 1.0 if d_late > 0 else 0.0)
        amt_log = float(np.log1p(max(0.0, float(row.total_amount))))
        n_pays = len([d for d in pay_counts.get(str(row.invoice_number), []) if d <= s_date])
        is_partial = 1 if n_pays > 1 else 0
        hist_by_customer.setdefault(key, []).append((s_date, d_late, is_l, amt_log, is_partial))

    feature_rows: list[dict[str, float]] = []
    for row in df.itertuples(index=False):
        snap = row.snapshot_date
        cust_key = str(getattr(row, cust_col))
        amt = max(0.0, float(row.total_amount))
        amt_log = float(np.log1p(amt))
        inv_date = row.invoice_date
        inv_month = int(inv_date.month)
        inv_quarter = int(inv_date.quarter)

        # STRICT temporal barrier: only settled invoices strictly before snapshot_date
        prior = [h for h in hist_by_customer.get(cust_key, []) if h[0] < snap]
        n_prior = len(prior)
        is_cold = 1.0 if n_prior < COLD_START_MIN_SETTLED else 0.0

        if n_prior > 0:
            delays = np.array([h[1] for h in prior], dtype=float)
            lates = np.array([h[2] for h in prior], dtype=float)
            amts = np.array([h[3] for h in prior], dtype=float)
            partials = np.array([h[4] for h in prior], dtype=float)

            avg_delay = float(np.mean(delays))
            med_delay = float(np.median(delays))
            std_delay = float(np.std(delays, ddof=0)) if n_prior > 1 else 0.0
            iqr_delay = (
                float(np.percentile(delays, 75) - np.percentile(delays, 25))
                if n_prior > 1
                else 0.0
            )
            ewma_delay = _ewma(delays, alpha=0.45)
            late_rate = float(np.mean(lates))
            on_time_rate = 1.0 - late_rate
            recent_slice = delays[-3:] if n_prior >= 3 else delays
            recent_avg = float(np.mean(recent_slice))
            trend_delta = recent_avg - avg_delay
            partial_rate = float(np.mean(partials))
            avg_amt_log = float(np.mean(amts))
            amt_ratio = float(amt_log / max(0.1, avg_amt_log))
        else:
            avg_delay = np.nan
            med_delay = np.nan
            std_delay = np.nan
            iqr_delay = np.nan
            ewma_delay = np.nan
            late_rate = np.nan
            on_time_rate = np.nan
            recent_avg = np.nan
            trend_delta = 0.0
            partial_rate = np.nan
            avg_amt_log = np.nan
            amt_ratio = 1.0

        feature_rows.append(
            {
                "invoice_amount_log": amt_log,
                "credit_terms_days": float(row.credit_terms_days),
                "invoice_month": float(inv_month),
                "invoice_quarter": float(inv_quarter),
                "is_quarter_end_month": 1.0 if inv_month in {3, 6, 9, 12} else 0.0,
                "is_festival_month": 1.0 if inv_month in {10, 11} else 0.0,
                "prior_settled_count": float(n_prior),
                "insufficient_history": is_cold,
                "prior_avg_delay_days": avg_delay,
                "prior_median_delay_days": med_delay,
                "prior_std_delay_days": std_delay,
                "prior_delay_iqr_days": iqr_delay,
                "prior_ewma_delay_days": ewma_delay,
                "prior_on_time_rate": on_time_rate,
                "prior_late_rate": late_rate,
                "recent3_avg_delay_days": recent_avg,
                "recent3_trend_delta": trend_delta,
                "prior_partial_payment_rate": partial_rate,
                "prior_avg_invoice_log": avg_amt_log,
                "amount_vs_hist_ratio": amt_ratio,
            }
        )

    out = df.copy()
    feat_df = pd.DataFrame(feature_rows, index=out.index)
    for col in FEATURE_COLUMNS:
        out[col] = feat_df[col]

    if settled_only:
        out = out[out["full_settlement_date"].notna()].copy()
    return out
