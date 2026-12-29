# CollectIQ 2.0 | Phase 3 — AI, ML, Explainability & Financial Intelligence Report

**Date:** 29 December 2026
**Scope:** PredictIQ v2 (data audit, baselines, threshold optimization, Top-K ranking, CQR intervals, model-grounded explainability, rollback), Promise Reliability Intelligence, CustomerIQ enhancements, AgentIQ multilingual evaluation & prompt-injection blocking, CashIQ v2 forecasting & historical backtest, real-data pseudonymization pipeline, and frontend intelligence integration.
**Important disclaimer:** All quantitative model and backtest metrics below are evaluated on the **synthetic Indian MSME v2 dataset** (`datasets/synthetic/`). No live pilot customer performance is claimed.

---

## 1. Existing Baseline vs. PredictIQ v2 (`predictiq-20261229-052014`)

Baseline artifact verified directly from [metadata.json](file:///c:/Users/Mansii/Desktop/Reskill/ml/artifacts/predictiq-20261223-133726/metadata.json):
- `4,481` settled invoices (`train=2,912`, `val=672`, `test=897`), test positive rate `72.46%` (`650` late, `247` on-time).
- Calibrated XGBoost at default `threshold=0.50` flagged **`873/897 = 97.32%`** as late: Accuracy `72.46%`, Precision `73.08%`, Recall `98.15%`, Specificity **`4.86%`**, ROC-AUC `0.6975`, PR-AUC `0.8482`, Brier `0.1819`, Regressor MAE `10.83d`, RMSE `14.004d`, P10–P90 coverage `76.70%`.

### Data Audit Findings (`synthetic_indian_msme_v2`)
- Raw invoices: `5,086` | Settled used for supervised learning: `4,481` | Open excluded: `605`.
- Duplicate invoice numbers: `0`.
- Overall late rate: `73.64%` | Cold-start rows (`< 3` prior settled): `1,774` (`39.59%`).
- Delay distribution (days vs. due date): min `-15.0`, P10 `-6.0`, median `9.0`, mean `11.12`, P90 `33.0`, max `82.0`, IQR `21.0`.
- Missing `prior_*` features: `821` rows (strictly genuine first-time buyers with `0` settled bills prior to `snapshot_date`, imputed via training-fold medians only).
- Added 2 strictly leak-free v2 features in [builder.py](file:///c:/Users/Mansii/Desktop/Reskill/ml/features/builder.py): `prior_delay_iqr_days` and `prior_ewma_delay_days` (alpha=`0.45`).

### Chronological Test Split — Baseline & Model Comparison (`n=897`)

| Model / Rule | Split Selection | Threshold | ROC-AUC | PR-AUC | Brier | Precision | Recall | Specificity | Flagged % |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Majority-Class Baseline | — | 0.50 | 0.5000 | 0.7246 | 0.1998 | 0.7246 | 1.0000 | 0.0000 | 100.0% |
| Invoice Aging Rules | — | 0.50 | 0.5136 | 0.7207 | 0.3020 | 0.7315 | 0.3354 | 0.6761 | 33.2% |
| Smoothed Customer Late Rate | Beta prior m=3 | 0.50 | 0.6657 | 0.8281 | 0.1876 | 0.7519 | 0.9369 | 0.1862 | 90.3% |
| **Previous Artifact (XGBoost, v1)** | Val PR-AUC | 0.50 | 0.6975 | 0.8482 | 0.1819 | 0.7308 | 0.9815 | 0.0486 | 97.3% |
| **PredictIQ v2 (RF, Calibrated)** | Val PR-AUC (`0.8385`) | 0.50 (unopt) | **0.7063** | **0.8566** | **0.1802** | 0.7258 | 0.9938 | 0.0121 | 99.1% |
| **PredictIQ v2 (RF, Youden Val)** | Val Youden-J | **0.70** | **0.7063** | **0.8566** | **0.1802** | **0.8330** | 0.6754 | **0.6437** | **58.8%** |
| **PredictIQ v2 (RF, Top-20% Val)** | Val Q80 | **0.8506** | **0.7063** | **0.8566** | **0.1802** | **0.9231** | 0.2215 | **0.9514** | **17.4%** |

*Calibration diagnostics (test, 5 bins):* **ECE = `0.0190`** (`0.4–0.6`: pred `0.552` vs obs `0.477`; `0.6–0.8`: pred `0.704` vs obs `0.705`; `0.8–1.0`: pred `0.861` vs obs `0.887`).

### Top-K Operational Review Performance (Untouched Test Set)

| Review Budget | PredictIQ v2 Prec@K | PredictIQ v2 Rec@K | PredictIQ v2 Lift@K | Aging Rules Lift@K | Smoothed Hist Lift@K |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **Top 10%** (`90` bills) | **94.44%** (`85/90`) | 13.08% | **1.303x** | 0.874x | 1.242x |
| **Top 20%** (`179` bills) | **90.50%** (`162/179`) | 24.92% | **1.249x** | 0.979x | 1.210x |
| **Top 30%** (`269` bills) | **87.73%** (`236/269`) | 36.31% | **1.211x** | 0.985x | 1.195x |

### Delay Regression & CQR Uncertainty Diagnostics

- **Test overall:** `random_forest_reg` MAE **`10.859d`**, RMSE **`13.918d`**, Median AE **`8.632d`**.
- **Honest baseline comparison:** Simple `historical_avg_delay_regressor` achieved MAE `10.833d`, RMSE `14.238d`, Median AE `8.444d`. The RF regressor is virtually tied on point MAE while improving RMSE and producing calibrated uncertainty intervals.
- **Conformalized Quantile Regression (CQR, validation pad `+1.526d`):** Raw P10–P90 test coverage `77.59%` → **Calibrated `81.49%`** (cold-start `<3`: `85.7%`, moderate `3–5`: `78.6%`, established `>=6`: `81.5%`; small/med/large: `81.1%` / `83.0%` / `80.4%`; terms `<=30d` / `31–45d` / `>45d`: `79.2%` / `83.0%` / `85.1%`).

---

## 2. Explainability, Ranking & Model Rollback

- **Explainability ([predictor.py](file:///c:/Users/Mansii/Desktop/Reskill/ml/inference/predictor.py)):** Computes exact native **TreeSHAP** (`pred_contribs=True`) for XGBoost, exact standardized `coef_ * x` log-odds for Logistic Regression, and **local median-perturbation Δ log-odds** for RandomForest (zero extra heavy dependency; `shap` package not required). Every driver returns feature value, direction (`increases_risk` / `reduces_risk`), numeric contribution, `explanation_method`, and deterministic plain-English business wording.
- **Operational ranking & rollback ([predictiq.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/api/v1/predictiq.py)):** `GET /api/v1/predictiq/risk` now supports `review_capacity` and `sort_by=priority|probability|exposure|delay`, explicitly distinguishing `late_probability`, `collection_priority_score` (`probability × log1p(outstanding)`), and `eventual_recovery_note` (never inferred from late-payment risk). Added `POST /api/v1/predictiq/models/{version_tag}/activate` for audited rollback.

---

## 3. Promise Reliability Intelligence & CustomerIQ

Created [promises/service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/promises/service.py):
- Explicit lifecycle: `fulfilled_on_time`, `fulfilled_late`, `partially_fulfilled`, `broken` (ONLY when past `expected_payment_date` or explicitly marked broken — never before due date!), and `pending`.
- Empirical Bayes Beta smoothing: `(on_time + 0.5*late + 0.25*partial + 2.0) / (resolved + 3.0)` with sample-size confidence tiers (`insufficient` `<2`, `low` `2–4`, `moderate` `5–9`, `high` `>=10`).
- Integrated into:
  - **Promises API** (`/api/v1/promises` now returns `reliability` object alongside `analytics`).
  - **CustomerIQ** ([customeriq/service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/customeriq/service.py)): adds `promise_reliability`, `dispute_count`, `active_dispute_count`, `exposure_share_pct` (AR concentration), `data_sufficiency`, and evidence-backed `suggested_reviews` (no arbitrary credit score).
  - **AgentIQ** context (`build_org_agent_context` includes customer `promise_reliability` and `active_dispute_count`).
  - **CashIQ v2** (shifts only the reliability-weighted committed slice to the promised date; remainder stays on base timing — zero double-counting).

---

## 4. AgentIQ Multilingual Eval & Prompt-Injection Blocking

- Added deterministic guardrails in [guardrails.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/agent/guardrails.py): prompt-injection detector, IST relative-date resolver anchored strictly to `message_timestamp` (returns `None` if timestamp missing), Indian shorthand INR parser (`50k`, `1.5L`, `2 lakh`, `₹45,000`), and invoice-reference extractor.
- Updated [orchestrator.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/agent/orchestrator.py) so prompt-injection checks run **before** LLM calls (even when disconnected), block autonomous analysis/tool proposals, set `ai_analysis_status="flagged_injection"`, and write `agentiq.prompt_injection_flagged` audit entries.
- Created 20-case synthetic multilingual fixture [agentiq_eval_v1.json](file:///c:/Users/Mansii/Desktop/Reskill/datasets/conversations/agentiq_eval_v1.json) and runner [evaluation.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/agent/evaluation.py):
  - Prompt-injection detection: **Precision `100%`, Recall `100%`** (`3/3` adversarial caught, `0/17` false positives).
  - IST relative-date resolution (incl. missing-timestamp ambiguity): **`11/11` (`100%`)**.
  - Indian currency shorthand parsing: **`10/10` (`100%`)**.
  - Invoice reference extraction (after fixing `INV-512` regex capture): **`6/6` (`100%`)** (initial run was `5/6`, fixed and verified in pytest).
  - *Note:* Live LLM intent F1 was not measured because external Gemini connectivity remains blocked per Phase 1.

---

## 5. CashIQ v2 Forecasting & Out-of-Sample Backtest

Enhanced [cashiq/service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/cashiq/service.py):
- Tagged `forecast_version: "cashiq-v2"` with explicit `assumptions` list.
- Explicitly distinguishes `in_horizon_probability` (share of open AR landing within horizon) from `eventual_recovery_probability: null` (never inferred from late-payment classifier).
- Incorporates active confirmed promises (Beta-reliability-weighted, zero double-counting verified by `Decimal` conservation) and conservative dispute delays (`+7d` / `+14d` / `+21d`).

**Chronological 8-week Historical Backtest** ([backtest_cashiq.py](file:///c:/Users/Mansii/Desktop/Reskill/ml/evaluation/backtest_cashiq.py), 3 out-of-sample anchors `2026-08-01`, `2026-09-01`, `2026-10-01`, ~550–591 open bills per snapshot, zero future data leaked):

| Method | Mean Weekly MAE (INR) | Mean WAPE | Mean 8w Cumulative Error |
| :--- | ---: | ---: | ---: |
| Naive Due-Date Baseline | ₹41,57,709.60 | 44.08% | 17.27% |
| Historical Avg Delay Baseline | ₹21,51,197.97 | 22.87% | 5.05% |
| **PredictIQ Expected Delay** | **₹16,23,093.62** | **17.24%** | **4.00%** |

*Result:* PredictIQ cuts weekly forecast WAPE by **60.9%** vs. naive due date and **24.6%** vs. historical customer average across every backtest anchor.

---

## 6. Real-Data Readiness

Created [prepare_real_data.py](file:///c:/Users/Mansii/Desktop/Reskill/ml/training/prepare_real_data.py) for consenting pilot exports: drops PII columns (`gstin`, `pan`, `email`, `phone`, `address`, `notes`, names), pseudonymizes IDs using salted HMAC-SHA256 from an env var (`>=16` chars), validates schema compatibility with PredictIQ v2, and tags outputs strictly as `real_pilot_anonymized`.

---

## 7. Frontend Integration (Preserving Phase 2 Design System)

- [PredictIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/PredictIQPage.tsx): Added `Specificity` & `ECE` to evaluation strip, **Top-K Operational Review Lift** card, and signed model-grounded feature contribution badges inside the invoice detail drawer.
- [CustomerIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/CustomerIQPage.tsx): Added Beta-smoothed Promise Reliability (with sample size & confidence), Dispute Frequency, AR Concentration Risk share, and Evidence-Backed Review Suggestions panel.
- [CashIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/CashIQPage.tsx): Added `cashiq-v2` methodology panel, `in_horizon_probability`, explicit **Eventual recovery probability: Not estimated**, promise-adjusted & dispute-delayed counts, and transparent assumptions list.

---

## 8. Actual Test & Build Results

| Suite | Command | Result |
| :--- | :--- | :--- |
| Backend Lint | `ruff check .` | **All checks passed** (0 errors) |
| Backend Types | `python -m mypy app` | **Success: no issues found in 69 source files** |
| Backend Tests | `python -m pytest -q --tb=short` | **29 passed in 30.69s** (includes new [test_phase3_intelligence.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/tests/test_phase3_intelligence.py) verifying eval 20/20, zero leakage, Top-K >1.0x lift, explanation contract, Promise lifecycle, CashIQ v2 conservation, and prompt-injection blocking) |
| Frontend Format / Types / Lint | `npm.cmd run format && typecheck && lint` | **Passed** (0 errors) |
| Frontend Unit Tests | `npm.cmd run test` | **4 passed** (`tests/App.test.tsx`) |
| Frontend Build | `npm.cmd run build` | **Passed** (`tsc -b && vite build`, 2,190 modules) |

---

## 9. Remaining Limitations & Blockers

- **Synthetic data only:** All ML and CashIQ backtest results come from `synthetic_indian_msme_v2`; real MSME pilot evaluation has not occurred.
- **No write-off/default labels:** Eventual recovery probability remains intentionally `null` / `"Not estimated"`.
- **External providers:** Gemini, Razorpay sandbox, WhatsApp Business Cloud, SMTP, and SMS remain subject to Phase 1 environment blockers; live LLM intent F1 requires external provider access.
- **Regression point MAE:** Random Forest Regressor matches rather than beats simple historical mean on point MAE (`10.859d` vs `10.833d`), though it improves RMSE (`13.918d` vs `14.238d`) and powers calibrated CQR intervals and CashIQ timing backtest gains.
- **Phase 4 boundary:** No optimization engine or autonomous collection execution was started.
