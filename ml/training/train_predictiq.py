"""Reproducible PredictIQ v2 training, baselines, threshold optimization & diagnostics.

Standards enforced:
- Chronological train (65%) / validation (15%) / test (20%) split — NEVER random.
- Imputers, scalers, calibrators, thresholds, and CQR offsets fit ONLY on train/validation.
- Compares ML models against Majority-Class, Aging Rules, and Smoothed Customer History baselines.
- Reports Top-K operational review precision/recall/lift, specificity, ECE, calibration bins,
  and slice regression error diagnostics (history depth, invoice size, credit terms).
- Test split remains strictly untouched until model & threshold selection complete.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import GradientBoostingRegressor, RandomForestClassifier, RandomForestRegressor
from sklearn.frozen import FrozenEstimator
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    median_absolute_error,
    precision_score,
    recall_score,
    roc_auc_score,
    root_mean_squared_error,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier, XGBRegressor

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ml.features.builder import FEATURE_COLUMNS, build_temporal_features  # noqa: E402

SYNTHETIC_DIR = REPO_ROOT / "datasets" / "synthetic"
ARTIFACTS_DIR = REPO_ROOT / "ml" / "artifacts"
SEED = 42


def _eval_classifier(y_true: np.ndarray, probs: np.ndarray, threshold: float = 0.5) -> dict[str, Any]:
    preds = (probs >= threshold).astype(int)
    cm = confusion_matrix(y_true, preds, labels=[0, 1])
    tn, fp, fn, tp = (int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1]))
    specificity = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    flagged_rate = float(np.mean(preds))
    return {
        "threshold": round(float(threshold), 4),
        "accuracy": round(float(accuracy_score(y_true, preds)), 4),
        "roc_auc": round(float(roc_auc_score(y_true, probs)), 4)
        if len(np.unique(y_true)) > 1
        else None,
        "pr_auc": round(float(average_precision_score(y_true, probs)), 4)
        if len(np.unique(y_true)) > 1
        else None,
        "brier_score": round(float(brier_score_loss(y_true, probs)), 4),
        "precision": round(float(precision_score(y_true, preds, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, preds, zero_division=0)), 4),
        "specificity": round(float(specificity), 4),
        "f1": round(float(f1_score(y_true, preds, zero_division=0)), 4),
        "flagged_count": int(np.sum(preds)),
        "flagged_rate": round(flagged_rate, 4),
        "confusion_matrix": [[tn, fp], [fn, tp]],
        "positive_rate": round(float(np.mean(y_true)), 4),
    }


def _eval_calibration(y_true: np.ndarray, probs: np.ndarray, n_bins: int = 5) -> dict[str, Any]:
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    bins: list[dict[str, Any]] = []
    ece = 0.0
    n = len(y_true)
    for i in range(n_bins):
        lo, hi = float(edges[i]), float(edges[i + 1])
        mask = (probs >= lo) & (probs <= hi if i == n_bins - 1 else probs < hi)
        count = int(mask.sum())
        if count == 0:
            bins.append({"range": f"{lo:.1f}-{hi:.1f}", "count": 0, "mean_pred": None, "obs_rate": None})
            continue
        mp = float(np.mean(probs[mask]))
        obs = float(np.mean(y_true[mask]))
        ece += (count / max(1, n)) * abs(obs - mp)
        bins.append(
            {
                "range": f"{lo:.1f}-{hi:.1f}",
                "count": count,
                "mean_pred": round(mp, 4),
                "obs_rate": round(obs, 4),
            }
        )
    return {"ece": round(float(ece), 4), "bins": bins}


def _eval_top_k(y_true: np.ndarray, scores: np.ndarray, fractions: tuple[float, ...] = (0.10, 0.20, 0.30)) -> dict[str, Any]:
    n = len(y_true)
    pos_total = max(1, int(np.sum(y_true)))
    base_rate = float(np.mean(y_true))
    order = np.argsort(-scores)
    out: dict[str, Any] = {}
    for frac in fractions:
        k = max(1, int(round(n * frac)))
        top_idx = order[:k]
        hits = int(np.sum(y_true[top_idx]))
        prec_k = hits / k
        rec_k = hits / pos_total
        lift_k = prec_k / base_rate if base_rate > 0 else 0.0
        cutoff = float(scores[top_idx[-1]])
        out[f"top_{int(frac * 100)}pct"] = {
            "review_count": k,
            "score_cutoff": round(cutoff, 4),
            "late_captured": hits,
            "precision_at_k": round(prec_k, 4),
            "recall_at_k": round(rec_k, 4),
            "lift_at_k": round(lift_k, 3),
        }
    return out


def _select_thresholds_on_validation(y_val: np.ndarray, probs_val: np.ndarray) -> dict[str, float]:
    """Select defensible operational thresholds strictly using the validation fold."""
    best_youden_t, best_youden = 0.5, -1.0
    best_f1_t, best_f1 = 0.5, -1.0

    for t in np.linspace(0.30, 0.90, 61):
        preds = (probs_val >= t).astype(int)
        cm = confusion_matrix(y_val, preds, labels=[0, 1])
        tn, fp, fn, tp = cm[0, 0], cm[0, 1], cm[1, 0], cm[1, 1]
        tpr = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        tnr = tn / (tn + fp) if (tn + fp) > 0 else 0.0
        youden = tpr + tnr - 1.0
        if youden > best_youden:
            best_youden = youden
            best_youden_t = float(t)
        f1 = f1_score(y_val, preds, zero_division=0)
        if f1 > best_f1:
            best_f1 = float(f1)
            best_f1_t = float(t)

    # Risk tier cutoffs derived from validation quantiles (top ~20% high, middle balanced)
    p80 = float(np.quantile(probs_val, 0.80))
    return {
        "default_0_50": 0.50,
        "youden_balanced": round(best_youden_t, 4),
        "max_f1": round(best_f1_t, 4),
        "top_20pct_cutoff": round(p80, 4),
        "low_max": round(min(best_youden_t, p80 - 0.10), 4),
        "high_min": round(max(best_youden_t + 0.05, p80), 4),
    }


def _eval_regressor(y_true: np.ndarray, preds: np.ndarray) -> dict[str, float]:
    return {
        "mae": round(float(mean_absolute_error(y_true, preds)), 3),
        "rmse": round(float(root_mean_squared_error(y_true, preds)), 3),
        "median_ae": round(float(median_absolute_error(y_true, preds)), 3),
    }


def _aging_rule_scores(df: pd.DataFrame) -> np.ndarray:
    """Simple interpretable non-ML heuristic: longer terms + festival + quarter-end + amount."""
    raw = (
        (df["credit_terms_days"].to_numpy(dtype=float) / 90.0) * 0.45
        + df["is_festival_month"].to_numpy(dtype=float) * 0.25
        + df["is_quarter_end_month"].to_numpy(dtype=float) * 0.15
        + np.clip(df["invoice_amount_log"].to_numpy(dtype=float) / 14.0, 0.0, 1.0) * 0.15
    )
    return np.clip(raw, 0.0, 1.0)


def _smoothed_hist_scores(df: pd.DataFrame, global_rate: float) -> np.ndarray:
    """Empirical Bayes historical customer late-rate baseline (prior weight m=3)."""
    m = 3.0
    n = df["prior_settled_count"].to_numpy(dtype=float)
    rate = df["prior_late_rate"].fillna(global_rate).to_numpy(dtype=float)
    return (n * rate + m * global_rate) / (n + m)


def _build_data_audit(invoices_df: pd.DataFrame, feat_df: pd.DataFrame) -> dict[str, Any]:
    delays = feat_df["days_late"].astype(float)
    missing_counts = {
        col: int(feat_df[col].isna().sum()) for col in FEATURE_COLUMNS if int(feat_df[col].isna().sum()) > 0
    }
    return {
        "total_raw_invoices": int(len(invoices_df)),
        "settled_invoices_used": int(len(feat_df)),
        "open_excluded_from_supervised": int(len(invoices_df) - len(feat_df)),
        "duplicate_invoice_numbers": int(invoices_df["invoice_number"].duplicated().sum())
        if "invoice_number" in invoices_df.columns
        else 0,
        "late_rate_overall": round(float(feat_df["is_late"].mean()), 4),
        "cold_start_rows": int((feat_df["insufficient_history"] == 1.0).sum()),
        "cold_start_share": round(float((feat_df["insufficient_history"] == 1.0).mean()), 4),
        "delay_days_summary": {
            "min": round(float(delays.min()), 2),
            "p10": round(float(delays.quantile(0.10)), 2),
            "median": round(float(delays.median()), 2),
            "mean": round(float(delays.mean()), 2),
            "p90": round(float(delays.quantile(0.90)), 2),
            "max": round(float(delays.max()), 2),
            "iqr": round(float(delays.quantile(0.75) - delays.quantile(0.25)), 2),
        },
        "feature_missing_counts": missing_counts,
        "note": (
            "Missing prior_* features occur strictly when a customer has 0 settled invoices "
            "prior to snapshot_date (genuine cold-start, imputed via training-fold median only)."
        ),
    }


def _slice_regressor_metrics(
    test_df: pd.DataFrame,
    y_true: np.ndarray,
    preds: np.ndarray,
    p10: np.ndarray,
    p90: np.ndarray,
) -> dict[str, dict[str, Any]]:
    def _stats(mask: np.ndarray) -> dict[str, Any]:
        c = int(mask.sum())
        if c == 0:
            return {"count": 0}
        return {
            "count": c,
            **_eval_regressor(y_true[mask], preds[mask]),
            "p10_p90_coverage": round(float(np.mean((y_true[mask] >= p10[mask]) & (y_true[mask] <= p90[mask]))), 4),
        }

    prior_n = test_df["prior_settled_count"].to_numpy(dtype=float)
    amt = test_df["total_amount"].to_numpy(dtype=float)
    terms = test_df["credit_terms_days"].to_numpy(dtype=float)
    q1, q2 = float(np.quantile(amt, 0.33)), float(np.quantile(amt, 0.67))

    return {
        "by_history": {
            "cold_start_lt_3": _stats(prior_n < 3),
            "moderate_3_to_5": _stats((prior_n >= 3) & (prior_n <= 5)),
            "established_ge_6": _stats(prior_n >= 6),
        },
        "by_invoice_size": {
            "small_le_p33": _stats(amt <= q1),
            "medium_p33_p67": _stats((amt > q1) & (amt <= q2)),
            "large_gt_p67": _stats(amt > q2),
        },
        "by_credit_terms": {
            "short_le_30d": _stats(terms <= 30),
            "standard_31_45d": _stats((terms > 30) & (terms <= 45)),
            "extended_gt_45d": _stats(terms > 45),
        },
    }


def train_and_evaluate(
    *,
    dataset_source: str = "synthetic_indian_msme_v2",
    invoices_csv: Path | None = None,
    payments_csv: Path | None = None,
    version_tag: str | None = None,
    seed: int = SEED,
) -> dict[str, Any]:
    inv_path = invoices_csv or (SYNTHETIC_DIR / "invoices_synthetic.csv")
    pay_path = payments_csv or (SYNTHETIC_DIR / "payments_synthetic.csv")
    if not inv_path.exists():
        raise FileNotFoundError(f"Training invoices CSV not found: {inv_path}")

    invoices_df = pd.read_csv(inv_path)
    payments_df = pd.read_csv(pay_path) if pay_path.exists() else None

    feat_df = build_temporal_features(invoices_df, payments_df, settled_only=True)
    feat_df = feat_df.sort_values("invoice_date").reset_index(drop=True)
    if len(feat_df) < 120:
        raise ValueError(f"Insufficient settled invoices ({len(feat_df)}) for reliable temporal split.")

    data_audit = _build_data_audit(invoices_df, feat_df)

    n = len(feat_df)
    train_end = int(n * 0.65)
    val_end = int(n * 0.80)

    train_df = feat_df.iloc[:train_end].copy()
    val_df = feat_df.iloc[train_end:val_end].copy()
    test_df = feat_df.iloc[val_end:].copy()

    x_train = train_df[FEATURE_COLUMNS]
    y_cls_train = train_df["is_late"].astype(int).to_numpy()
    y_reg_train = train_df["days_late"].astype(float).to_numpy()

    x_val = val_df[FEATURE_COLUMNS]
    y_cls_val = val_df["is_late"].astype(int).to_numpy()
    y_reg_val = val_df["days_late"].astype(float).to_numpy()

    x_test = test_df[FEATURE_COLUMNS]
    y_cls_test = test_df["is_late"].astype(int).to_numpy()
    y_reg_test = test_df["days_late"].astype(float).to_numpy()

    global_late_rate = float(np.mean(y_cls_train))
    global_delay_mean = float(np.mean(y_reg_train))

    # --- Non-ML Baseline Comparisons on Test ---
    maj_probs_test = np.full(len(y_cls_test), global_late_rate)
    aging_probs_test = _aging_rule_scores(test_df)
    hist_probs_test = _smoothed_hist_scores(test_df, global_late_rate)
    hist_delay_test = test_df["prior_avg_delay_days"].fillna(global_delay_mean).to_numpy(dtype=float)

    baselines_test: dict[str, Any] = {
        "majority_class": _eval_classifier(y_cls_test, maj_probs_test, threshold=0.5),
        "invoice_aging_rules": {
            **_eval_classifier(y_cls_test, aging_probs_test, threshold=0.5),
            "top_k": _eval_top_k(y_cls_test, aging_probs_test),
        },
        "smoothed_customer_late_rate": {
            **_eval_classifier(y_cls_test, hist_probs_test, threshold=0.5),
            "top_k": _eval_top_k(y_cls_test, hist_probs_test),
        },
        "historical_avg_delay_regressor": _eval_regressor(y_reg_test, hist_delay_test),
    }

    # --- Classifier Candidates (fit on train only) ---
    clf_candidates: dict[str, Pipeline] = {
        "logistic_regression": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                ("scaler", StandardScaler()),
                ("model", LogisticRegression(max_iter=1000, random_state=seed)),
            ]
        ),
        "random_forest": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                (
                    "model",
                    RandomForestClassifier(
                        n_estimators=200, max_depth=8, min_samples_leaf=5, random_state=seed, n_jobs=-1
                    ),
                ),
            ]
        ),
        "xgboost": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                (
                    "model",
                    XGBClassifier(
                        n_estimators=200,
                        max_depth=4,
                        learning_rate=0.05,
                        subsample=0.85,
                        colsample_bytree=0.85,
                        eval_metric="logloss",
                        random_state=seed,
                        n_jobs=4,
                    ),
                ),
            ]
        ),
    }

    clf_val_scores: dict[str, dict[str, Any]] = {}
    best_clf_name = ""
    best_pr_auc = -1.0
    for name, pipe in clf_candidates.items():
        pipe.fit(x_train, y_cls_train)
        val_probs = pipe.predict_proba(x_val)[:, 1]
        metrics = _eval_classifier(y_cls_val, val_probs)
        clf_val_scores[name] = metrics
        score = metrics["pr_auc"] if metrics["pr_auc"] is not None else 0.0
        if score > best_pr_auc:
            best_pr_auc = score
            best_clf_name = name

    best_base_clf = clf_candidates[best_clf_name]
    calibrated_clf = CalibratedClassifierCV(estimator=FrozenEstimator(best_base_clf), method="sigmoid")
    calibrated_clf.fit(x_val, y_cls_val)

    # Validation-based threshold selection (NEVER peek at test!)
    val_cal_probs = calibrated_clf.predict_proba(x_val)[:, 1]
    selected_thresholds = _select_thresholds_on_validation(y_cls_val, val_cal_probs)
    youden_t = selected_thresholds["youden_balanced"]
    f1_t = selected_thresholds["max_f1"]
    top20_t = selected_thresholds["top_20pct_cutoff"]

    test_raw_probs = best_base_clf.predict_proba(x_test)[:, 1]
    test_cal_probs = calibrated_clf.predict_proba(x_test)[:, 1]

    clf_test_uncal = _eval_classifier(y_cls_test, test_raw_probs, threshold=0.5)
    clf_test_cal_default = _eval_classifier(y_cls_test, test_cal_probs, threshold=0.5)
    clf_test_cal_youden = _eval_classifier(y_cls_test, test_cal_probs, threshold=youden_t)
    clf_test_cal_f1 = _eval_classifier(y_cls_test, test_cal_probs, threshold=f1_t)
    clf_test_cal_top20 = _eval_classifier(y_cls_test, test_cal_probs, threshold=top20_t)

    calibration_diag = _eval_calibration(y_cls_test, test_cal_probs)
    top_k_test = _eval_top_k(y_cls_test, test_cal_probs)

    cold_mask = (test_df["insufficient_history"] == 1.0).to_numpy()
    cold_slice_metrics: dict[str, Any] = {"count": int(cold_mask.sum())}
    if int(cold_mask.sum()) >= 10 and len(np.unique(y_cls_test[cold_mask])) > 1:
        cold_slice_metrics.update(
            _eval_classifier(y_cls_test[cold_mask], test_cal_probs[cold_mask], threshold=youden_t)
        )

    # --- Regressors ---
    reg_candidates: dict[str, Pipeline] = {
        "linear_regression": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                ("scaler", StandardScaler()),
                ("model", LinearRegression()),
            ]
        ),
        "random_forest_reg": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                (
                    "model",
                    RandomForestRegressor(
                        n_estimators=200, max_depth=8, min_samples_leaf=5, random_state=seed, n_jobs=-1
                    ),
                ),
            ]
        ),
        "xgboost_reg": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                (
                    "model",
                    XGBRegressor(
                        n_estimators=200,
                        max_depth=4,
                        learning_rate=0.05,
                        subsample=0.85,
                        colsample_bytree=0.85,
                        random_state=seed,
                        n_jobs=4,
                    ),
                ),
            ]
        ),
    }

    reg_val_scores: dict[str, dict[str, float]] = {}
    best_reg_name = ""
    best_mae = float("inf")
    for name, pipe in reg_candidates.items():
        pipe.fit(x_train, y_reg_train)
        val_preds = pipe.predict(x_val)
        metrics = _eval_regressor(y_reg_val, val_preds)
        reg_val_scores[name] = metrics
        if metrics["mae"] < best_mae:
            best_mae = metrics["mae"]
            best_reg_name = name

    best_reg = reg_candidates[best_reg_name]
    reg_test_preds = best_reg.predict(x_test)
    reg_test_metrics = _eval_regressor(y_reg_test, reg_test_preds)

    # Quantile regressors + Conformalized Quantile Regression (CQR) calibration on val fold!
    quantile_models: dict[str, Pipeline] = {}
    for q_label, alpha in [("p10", 0.10), ("p50", 0.50), ("p90", 0.90)]:
        q_pipe = Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                (
                    "model",
                    GradientBoostingRegressor(
                        loss="quantile",
                        alpha=alpha,
                        n_estimators=120,
                        max_depth=3,
                        learning_rate=0.05,
                        random_state=seed,
                    ),
                ),
            ]
        )
        q_pipe.fit(x_train, y_reg_train)
        quantile_models[q_label] = q_pipe

    p10_val = quantile_models["p10"].predict(x_val)
    p90_val = quantile_models["p90"].predict(x_val)
    # Nonconformity scores on validation fold targeting 80% coverage (alpha=0.20)
    cqr_scores = np.maximum(p10_val - y_reg_val, y_reg_val - p90_val)
    cqr_pad = float(np.quantile(cqr_scores, min(0.99, (len(y_reg_val) + 1) * 0.80 / len(y_reg_val))))
    cqr_pad = max(0.0, round(cqr_pad, 3))

    p10_test_raw = quantile_models["p10"].predict(x_test)
    p90_test_raw = quantile_models["p90"].predict(x_test)
    p10_test_cal = p10_test_raw - cqr_pad
    p90_test_cal = p90_test_raw + cqr_pad
    cov_raw = round(float(np.mean((y_reg_test >= p10_test_raw) & (y_reg_test <= p90_test_raw))), 4)
    cov_cal = round(float(np.mean((y_reg_test >= p10_test_cal) & (y_reg_test <= p90_test_cal))), 4)

    reg_slices = _slice_regressor_metrics(test_df, y_reg_test, reg_test_preds, p10_test_cal, p90_test_cal)

    train_medians = {
        col: (None if pd.isna(x_train[col].median()) else round(float(x_train[col].median()), 4))
        for col in FEATURE_COLUMNS
    }

    explanation_method = (
        "exact_treeshap_xgboost"
        if best_clf_name == "xgboost"
        else ("linear_log_odds" if best_clf_name == "logistic_regression" else "local_perturbation")
    )

    tag = version_tag or datetime.now(UTC).strftime("predictiq-%Y%m%d-%H%M%S")
    artifact_dir = ARTIFACTS_DIR / tag
    artifact_dir.mkdir(parents=True, exist_ok=True)

    bundle = {
        "version_tag": tag,
        "feature_columns": FEATURE_COLUMNS,
        "classifier": calibrated_clf,
        "base_classifier": best_base_clf,
        "classifier_algorithm": best_clf_name,
        "explanation_method": explanation_method,
        "regressor": best_reg,
        "quantiles": quantile_models,
        "cqr_interval_pad_days": cqr_pad,
        "train_medians": train_medians,
        "risk_thresholds": {
            "low_max": selected_thresholds["low_max"],
            "high_min": selected_thresholds["high_min"],
            "youden_balanced": youden_t,
            "max_f1": f1_t,
            "top_20pct_cutoff": top20_t,
        },
    }
    joblib.dump(bundle, artifact_dir / "model_bundle.joblib")

    metadata: dict[str, Any] = {
        "version_tag": tag,
        "dataset_source": dataset_source,
        "disclaimer": (
            "Metrics evaluated on held-out chronological synthetic Indian MSME split. "
            "Not verified live pilot customer performance."
        ),
        "trained_at": datetime.now(UTC).isoformat(),
        "seed": seed,
        "classifier_algorithm": best_clf_name,
        "regressor_algorithm": best_reg_name,
        "calibration_method": "sigmoid_platt_on_validation_fold",
        "explanation_method": explanation_method,
        "cqr_interval_pad_days": cqr_pad,
        "feature_columns": FEATURE_COLUMNS,
        "data_audit": data_audit,
        "splits": {
            "train_rows": len(train_df),
            "val_rows": len(val_df),
            "test_rows": len(test_df),
            "train_window_start": train_df["invoice_date"].min().strftime("%Y-%m-%d"),
            "train_window_end": train_df["invoice_date"].max().strftime("%Y-%m-%d"),
            "val_window_start": val_df["invoice_date"].min().strftime("%Y-%m-%d"),
            "val_window_end": val_df["invoice_date"].max().strftime("%Y-%m-%d"),
            "test_window_start": test_df["invoice_date"].min().strftime("%Y-%m-%d"),
            "test_window_end": test_df["invoice_date"].max().strftime("%Y-%m-%d"),
        },
        "metrics": {
            "baselines_test": baselines_test,
            "classifier_validation_comparison": clf_val_scores,
            "selected_thresholds_validation": selected_thresholds,
            "classifier_test_uncalibrated": clf_test_uncal,
            "classifier_test_calibrated": clf_test_cal_youden,
            "classifier_test_calibrated_default_0_50": clf_test_cal_default,
            "classifier_test_calibrated_youden": clf_test_cal_youden,
            "classifier_test_calibrated_max_f1": clf_test_cal_f1,
            "classifier_test_calibrated_top20": clf_test_cal_top20,
            "calibration_diagnostics": calibration_diag,
            "top_k_operational": top_k_test,
            "classifier_test_cold_start_slice": cold_slice_metrics,
            "regressor_validation_comparison": reg_val_scores,
            "regressor_test": {
                **reg_test_metrics,
                "p10_p90_interval_coverage_raw": cov_raw,
                "p10_p90_interval_coverage": cov_cal,
                "cqr_interval_pad_days": cqr_pad,
            },
            "regressor_test_slices": reg_slices,
        },
        "artifact_dir": str(artifact_dir.relative_to(REPO_ROOT)),
    }
    (artifact_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return metadata


if __name__ == "__main__":
    result = train_and_evaluate()
    print(json.dumps(result, indent=2))
