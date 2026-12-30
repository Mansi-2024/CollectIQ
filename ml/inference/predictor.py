"""Versioned PredictIQ inference with model-grounded TreeSHAP/linear explanations."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb

REPO_ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS_DIR = REPO_ROOT / "ml" / "artifacts"
TRUSTED_MODELS_DIR = REPO_ROOT / "ml" / "models"
DEFAULT_TRUSTED_MODEL_DIR = TRUSTED_MODELS_DIR / "predictiq-v2-synthetic"

FEATURE_LABELS: dict[str, str] = {
    "invoice_amount_log": "Invoice amount",
    "credit_terms_days": "Credit terms (days)",
    "invoice_month": "Issue month",
    "invoice_quarter": "Issue quarter",
    "is_quarter_end_month": "Quarter-end timing",
    "is_festival_month": "Festival season (Oct–Nov)",
    "prior_settled_count": "Prior settled invoices",
    "insufficient_history": "Limited payment history",
    "prior_avg_delay_days": "Historical avg delay",
    "prior_median_delay_days": "Historical median delay",
    "prior_std_delay_days": "Delay volatility (std)",
    "prior_delay_iqr_days": "Delay spread (IQR)",
    "prior_ewma_delay_days": "Recency-weighted delay",
    "prior_on_time_rate": "Historical on-time rate",
    "prior_late_rate": "Historical late rate",
    "recent3_avg_delay_days": "Recent 3-bill avg delay",
    "recent3_trend_delta": "Recent timing drift",
    "prior_partial_payment_rate": "Partial-settlement rate",
    "prior_avg_invoice_log": "Typical buyer bill size",
    "amount_vs_hist_ratio": "Amount vs buyer baseline",
}


def normalize_artifact_dir(artifact_dir: str | Path) -> str:
    """Return a cross-platform POSIX relative path when inside REPO_ROOT."""
    raw = str(artifact_dir).replace("\\", "/")
    path = Path(raw)
    if path.is_absolute():
        try:
            return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
        except ValueError:
            return path.as_posix()
    return raw.strip("/")


def resolve_artifact_path(artifact_dir: str | Path) -> Path:
    """Resolve POSIX or legacy Windows relative artifact paths safely within REPO_ROOT."""
    normalized = str(artifact_dir).replace("\\", "/")
    path = Path(normalized)
    if path.is_absolute():
        return path
    return REPO_ROOT / normalized


def find_latest_trusted_artifact() -> Path | None:
    """Return the verified packaged model directory, or latest local artifact if present."""
    if (DEFAULT_TRUSTED_MODEL_DIR / "metadata.json").exists() and (
        DEFAULT_TRUSTED_MODEL_DIR / "model_bundle.joblib"
    ).exists():
        return DEFAULT_TRUSTED_MODEL_DIR
    candidates = sorted(ARTIFACTS_DIR.glob("predictiq-*"))
    for cand in reversed(candidates):
        if (cand / "metadata.json").exists() and (cand / "model_bundle.joblib").exists():
            return cand
    return None


def verify_artifact_integrity(path: Path) -> None:
    """Verify SHA-256 checksum recorded in metadata.json before deserializing joblib."""
    meta_path = path / "metadata.json"
    bundle_path = path / "model_bundle.joblib"
    if not bundle_path.exists():
        raise FileNotFoundError(f"Model artifact not found at {bundle_path}")
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        expected_sha = meta.get("artifact_sha256")
        if expected_sha:
            actual_sha = hashlib.sha256(bundle_path.read_bytes()).hexdigest()
            if actual_sha != expected_sha:
                raise ValueError(
                    f"Model artifact integrity check failed at {bundle_path} "
                    f"(expected {expected_sha[:12]}, got {actual_sha[:12]})."
                )


def load_model_bundle(artifact_dir: str | Path) -> dict[str, Any]:
    path = resolve_artifact_path(artifact_dir)
    if not (path / "model_bundle.joblib").exists():
        raise FileNotFoundError(f"Model artifact not found at {path / 'model_bundle.joblib'}")
    verify_artifact_integrity(path)
    bundle: dict[str, Any] = joblib.load(path / "model_bundle.joblib")
    return bundle


def load_model_metadata(artifact_dir: str | Path) -> dict[str, Any]:
    path = resolve_artifact_path(artifact_dir)
    meta_path = path / "metadata.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"Model metadata not found at {meta_path}")
    return json.loads(meta_path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _format_feature_message(col: str, value: float, contribution: float, method: str) -> str:
    label = FEATURE_LABELS.get(col, col.replace("_", " ").capitalize())
    effect = "raises" if contribution > 0 else "lowers"
    metric = "SHAP" if "shap" in method else "Δ log-odds"
    if col in {"prior_on_time_rate", "prior_late_rate", "prior_partial_payment_rate"}:
        val_txt = f"{round(value * 100)}%"
    elif col.endswith("_days") or col == "recent3_trend_delta":
        val_txt = f"{value:.1f}d"
    elif col == "prior_settled_count":
        val_txt = f"{round(value)}"
    elif col in {"is_festival_month", "is_quarter_end_month", "insufficient_history"}:
        val_txt = "yes" if value >= 0.5 else "no"
    elif col == "invoice_amount_log":
        val_txt = f"₹{np.expm1(max(0.0, value)):,.0f}"
    else:
        val_txt = f"{value:.2f}"
    return f"{label} ({val_txt}) {effect} late-payment log-odds ({metric} {contribution:+.3f})."


def _compute_contributions(
    bundle: dict[str, Any], x: pd.DataFrame, cols: list[str]
) -> tuple[np.ndarray | None, str]:
    base_pipe = bundle.get("base_classifier")
    if base_pipe is None or not hasattr(base_pipe, "named_steps"):
        return None, "rule_summary_fallback"

    steps = base_pipe.named_steps
    model = steps.get("model")
    imputer = steps.get("imputer")
    x_imp = imputer.transform(x) if imputer is not None else x.to_numpy(dtype=float)

    if isinstance(model, xgb.XGBClassifier):
        dmat = xgb.DMatrix(x_imp, feature_names=cols)
        contribs = model.get_booster().predict(dmat, pred_contribs=True)
        # Last column is bias/base value
        return np.asarray(contribs[:, :-1], dtype=float), "exact_treeshap_xgboost"

    if hasattr(model, "coef_") and "scaler" in steps:
        x_scaled = steps["scaler"].transform(x_imp)
        coefs = np.asarray(model.coef_[0], dtype=float)
        return x_scaled * coefs, "linear_log_odds"

    # Model-grounded local occlusion / median-perturbation for tree ensembles (e.g. RandomForest)
    if hasattr(model, "predict_proba"):
        medians = bundle.get("train_medians") or {}
        ref_vec = np.array(
            [
                float(medians[c]) if medians.get(c) is not None else float(np.nanmedian(x_imp[:, j]))
                for j, c in enumerate(cols)
            ],
            dtype=float,
        )
        base_probs = np.clip(model.predict_proba(x_imp)[:, 1], 1e-4, 1.0 - 1e-4)
        base_logit = np.log(base_probs / (1.0 - base_probs))
        contribs = np.zeros((len(x_imp), len(cols)), dtype=float)
        for j in range(len(cols)):
            x_occ = x_imp.copy()
            x_occ[:, j] = ref_vec[j]
            occ_probs = np.clip(model.predict_proba(x_occ)[:, 1], 1e-4, 1.0 - 1e-4)
            occ_logit = np.log(occ_probs / (1.0 - occ_probs))
            contribs[:, j] = base_logit - occ_logit
        return contribs, "local_perturbation"

    return None, "rule_summary_fallback"


def _build_drivers_from_contribs(
    row: pd.Series,
    cols: list[str],
    contribs_row: np.ndarray | None,
    method: str,
) -> list[dict[str, Any]]:
    if contribs_row is not None:
        order = np.argsort(-np.abs(contribs_row))[:5]
        drivers: list[dict[str, Any]] = []
        for fi in order:
            c = float(contribs_row[fi])
            if abs(c) < 1e-4:
                continue
            col = cols[fi]
            raw_val = row.get(col, np.nan)
            num_val = float(raw_val) if (raw_val is not None and not pd.isna(raw_val)) else 0.0
            drivers.append(
                {
                    "factor": col,
                    "label": FEATURE_LABELS.get(col, col),
                    "direction": "increases_risk" if c > 0 else "reduces_risk",
                    "contribution": round(c, 4),
                    "feature_value": None if pd.isna(raw_val) else round(num_val, 4),
                    "explanation_method": method,
                    "message": _format_feature_message(col, num_val, c, method),
                }
            )
        if drivers:
            return drivers

    # Honest fallback for legacy bundles without base_classifier contributions
    n_prior = int(row.get("prior_settled_count", 0) or 0)
    fallback: list[dict[str, Any]] = []
    if n_prior < 3:
        fallback.append(
            {
                "factor": "insufficient_history",
                "label": "Limited payment history",
                "direction": "neutral",
                "contribution": 0.0,
                "explanation_method": method,
                "message": (
                    f"Only {n_prior} prior settled invoice(s) available; "
                    "prediction relies more heavily on segment priors with wider uncertainty."
                ),
            }
        )
    else:
        late_rate = float(row.get("prior_late_rate", 0.0) or 0.0)
        fallback.append(
            {
                "factor": "prior_late_rate",
                "label": "Historical late rate",
                "direction": "increases_risk" if late_rate >= 0.5 else "reduces_risk",
                "contribution": 0.0,
                "explanation_method": method,
                "message": f"Prior late-payment rate: {round(late_rate * 100)}% across {n_prior} bills.",
            }
        )
    return fallback


def predict_batch(bundle: dict[str, Any], features_df: pd.DataFrame) -> list[dict[str, Any]]:
    cols: list[str] = bundle["feature_columns"]
    missing = [c for c in cols if c not in features_df.columns]
    if missing:
        raise ValueError(f"Feature schema mismatch; missing columns: {missing}")

    x = features_df[cols]
    probs = bundle["classifier"].predict_proba(x)[:, 1]
    exp_delays = bundle["regressor"].predict(x)
    p10 = bundle["quantiles"]["p10"].predict(x)
    p50 = bundle["quantiles"]["p50"].predict(x)
    p90 = bundle["quantiles"]["p90"].predict(x)
    cqr_pad = float(bundle.get("cqr_interval_pad_days", 0.0))
    thresholds = bundle["risk_thresholds"]

    contribs, method = _compute_contributions(bundle, x, cols)

    results: list[dict[str, Any]] = []
    for idx in range(len(features_df)):
        row = features_df.iloc[idx]
        prob = float(np.clip(probs[idx], 0.0, 1.0))
        is_cold = bool(row["insufficient_history"] == 1.0)
        if prob >= thresholds["high_min"]:
            tier = "high"
        elif prob >= thresholds["low_max"]:
            tier = "medium"
        else:
            tier = "low"

        lo, mid, hi = sorted([float(p10[idx]), float(p50[idx]), float(p90[idx])])
        lo -= cqr_pad
        hi += cqr_pad
        if is_cold:
            lo -= 3.0
            hi += 5.0

        c_row = contribs[idx] if contribs is not None else None
        results.append(
            {
                "late_probability": round(prob, 4),
                "risk_tier": tier,
                "expected_delay_days": round(float(exp_delays[idx]), 2),
                "p10_delay_days": round(lo, 2),
                "p50_delay_days": round(mid, 2),
                "p90_delay_days": round(hi, 2),
                "insufficient_history": is_cold,
                "settled_history_count": int(row["prior_settled_count"]),
                "explanation_method": method,
                "top_drivers": _build_drivers_from_contribs(row, cols, c_row, method),
            }
        )
    return results
