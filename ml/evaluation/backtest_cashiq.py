"""Historical CashIQ backtesting across strict point-in-time snapshot dates.

Evaluates ONLY information known `<= snapshot_date` at each backtest anchor:
- Naive Due-Date baseline (assumes payment arrives strictly on `due_date`).
- Historical Customer Avg Delay baseline (smoothed prior customer delay).
- PredictIQ-informed forecast (uses active trained artifact's `expected_delay_days`).

Measures weekly receipt MAE, WAPE, and cumulative horizon cash error against actual
realized full settlements inside each 8-week forward window (synthetic dataset only).
"""

from __future__ import annotations

import json
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ml.features.builder import build_temporal_features  # noqa: E402
from ml.inference.predictor import load_model_bundle, predict_batch  # noqa: E402

SYNTHETIC_DIR = REPO_ROOT / "datasets" / "synthetic"
ARTIFACTS_DIR = REPO_ROOT / "ml" / "artifacts"


def _latest_artifact_dir() -> Path:
    dirs = sorted(
        [d for d in ARTIFACTS_DIR.iterdir() if d.is_dir() and (d / "model_bundle.joblib").exists()]
    )
    if not dirs:
        raise FileNotFoundError("No trained PredictIQ artifact found under ml/artifacts/.")
    return dirs[-1]


def run_cashiq_backtest(
    *,
    artifact_dir: Path | None = None,
    horizon_weeks: int = 8,
    snapshot_dates: list[str] | None = None,
) -> dict[str, Any]:
    art = artifact_dir or _latest_artifact_dir()
    bundle = load_model_bundle(art)

    inv_df = pd.read_csv(SYNTHETIC_DIR / "invoices_synthetic.csv")
    pay_df = pd.read_csv(SYNTHETIC_DIR / "payments_synthetic.csv")
    inv_df["invoice_date"] = pd.to_datetime(inv_df["invoice_date"])
    inv_df["due_date"] = pd.to_datetime(inv_df["due_date"])
    inv_df["full_settlement_date"] = pd.to_datetime(inv_df["full_settlement_date"], errors="coerce")
    inv_df["total_amount"] = pd.to_numeric(inv_df["total_amount"], errors="coerce").fillna(0.0)

    # Strictly hold snapshots inside the out-of-sample test period!
    anchors = [
        pd.Timestamp(d)
        for d in (snapshot_dates or ["2026-08-01", "2026-09-01", "2026-10-01"])
    ]
    kernel = [(-7, 0.20), (0, 0.55), (7, 0.25)]

    agg: dict[str, dict[str, list[float]]] = {
        m: {"weekly_mae": [], "wape": [], "cum_err_pct": []}
        for m in ("naive_due_date", "historical_avg_delay", "predictiq_expected")
    }
    snapshot_details: list[dict[str, Any]] = []

    for snap in anchors:
        h_end = snap + timedelta(days=horizon_weeks * 7)
        # Invoices already issued <= snap AND still open at snap (settled > snap or unsettled)
        open_at_snap = inv_df[
            (inv_df["invoice_date"] <= snap)
            & (inv_df["full_settlement_date"].isna() | (inv_df["full_settlement_date"] > snap))
        ].copy()
        if open_at_snap.empty:
            continue

        # Build features using strictly history settled < snap (NO future outcomes!)
        visible_df = inv_df[inv_df["invoice_date"] <= snap].copy()
        # Mask any settlements occurring >= snap so zero leakage is possible
        visible_df.loc[visible_df["full_settlement_date"] >= snap, "full_settlement_date"] = pd.NaT
        visible_df.loc[visible_df["full_settlement_date"].isna(), "days_late"] = np.nan
        visible_df.loc[visible_df["full_settlement_date"].isna(), "is_late"] = np.nan

        feat_all = build_temporal_features(visible_df, pay_df, snapshot_col="invoice_date")
        feat_open = feat_all[feat_all["invoice_number"].isin(open_at_snap["invoice_number"])].copy()
        feat_open = feat_open.merge(
            open_at_snap[["invoice_number", "full_settlement_date"]].rename(
                columns={"full_settlement_date": "actual_settle_date"}
            ),
            on="invoice_number",
            how="left",
        )
        preds = predict_batch(bundle, feat_open)

        actual_weekly = np.zeros(horizon_weeks, dtype=float)
        for row in feat_open.itertuples(index=False):
            s_d = row.actual_settle_date
            if pd.notna(s_d) and snap < s_d <= h_end:
                w_idx = min(horizon_weeks - 1, (s_d - snap).days // 7)
                actual_weekly[w_idx] += float(row.total_amount)

        total_actual = float(np.sum(actual_weekly))
        if total_actual <= 0:
            continue

        method_results: dict[str, Any] = {}
        for method in ("naive_due_date", "historical_avg_delay", "predictiq_expected"):
            pred_weekly = np.zeros(horizon_weeks, dtype=float)
            for idx, row in enumerate(feat_open.itertuples(index=False)):
                if method == "naive_due_date":
                    delay = 0
                elif method == "historical_avg_delay":
                    avg_d = row.prior_avg_delay_days
                    delay = int(round(avg_d)) if pd.notna(avg_d) else 7
                else:
                    delay = int(round(preds[idx]["expected_delay_days"]))

                base_arr = max(snap, row.due_date + timedelta(days=delay))
                for off, wt in kernel:
                    t_d = max(snap, base_arr + timedelta(days=off))
                    diff = (t_d - snap).days
                    if 0 <= diff < horizon_weeks * 7:
                        pred_weekly[diff // 7] += float(row.total_amount) * wt

            mae = float(np.mean(np.abs(pred_weekly - actual_weekly)))
            wape = float(np.sum(np.abs(pred_weekly - actual_weekly)) / total_actual)
            cum_err_pct = float(abs(np.sum(pred_weekly) - total_actual) / total_actual)

            agg[method]["weekly_mae"].append(mae)
            agg[method]["wape"].append(wape)
            agg[method]["cum_err_pct"].append(cum_err_pct)
            method_results[method] = {
                "weekly_mae_inr": round(mae, 2),
                "wape": round(wape, 4),
                "cumulative_error_pct": round(cum_err_pct, 4),
            }

        snapshot_details.append(
            {
                "snapshot_date": snap.strftime("%Y-%m-%d"),
                "open_invoices": int(len(feat_open)),
                "actual_8w_receipts_inr": round(total_actual, 2),
                "methods": method_results,
            }
        )

    summary = {
        m: {
            "mean_weekly_mae_inr": round(float(np.mean(v["weekly_mae"])), 2),
            "mean_wape": round(float(np.mean(v["wape"])), 4),
            "mean_cumulative_error_pct": round(float(np.mean(v["cum_err_pct"])), 4),
        }
        for m, v in agg.items()
        if v["weekly_mae"]
    }
    return {
        "dataset_source": "synthetic_indian_msme_v2",
        "model_version": art.name,
        "horizon_weeks": horizon_weeks,
        "disclaimer": (
            "Chronological out-of-sample backtest on synthetic data only. "
            "Not verified live pilot cash-flow forecasting performance."
        ),
        "summary": summary,
        "snapshots": snapshot_details,
    }


if __name__ == "__main__":
    print(json.dumps(run_cashiq_backtest(), indent=2))
