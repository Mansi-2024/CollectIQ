---
name: collectiq-data-ml
description: >-
  Use this skill whenever working on CollectIQ datasets, data ingestion pipelines,
  feature engineering, PredictIQ (late-payment classification & payment-delay
  regression), CustomerIQ (behaviour & drift detection), CashIQ (cash-flow forecasting),
  model training, evaluation, calibration, artifact versioning, or cold-start handling
  for customers with insufficient payment history.
---

# CollectIQ Data & ML Engineering

This skill protects the statistical rigor, financial integrity, and reproducibility of
CollectIQ's predictive engines (**PredictIQ**, **CustomerIQ**, and **CashIQ**).

## Hybrid Dataset Strategy

1. **Public Historical Benchmark (`datasets/benchmark/`)**
   - Verify and document the **exact license**, source URL, attribution requirements,
     schema, and limitations before using any public invoice-payment dataset.
   - Do not commit restricted or ambiguously licensed datasets to the repository.
2. **Synthetic Indian MSME Dataset (`datasets/synthetic/`)**
   - Generate realistic B2B Indian MSME scenarios using deterministic seeded generators
     (e.g., GSTIN format, INR amounts, credit terms 15/30/45/60/90 days, festival/quarter-end
     seasonality, partial payments, TDS deductions, dispute delays, drifting customers,
     cold-start customers, WhatsApp/Hinglish follow-up logs).
   - **Always label synthetic data and metrics clearly**—never present synthetic
     benchmark metrics as real-world customer production accuracy.
3. **Consented Pilot Data (`datasets/processed/` — excluded from Git)**
   - Real pilot data must remain out of version control, anonymized/pseudonymized where
     possible, and strictly tenant-isolated.

## Zero Target Leakage (Non-Negotiable)

Every feature computed for an invoice prediction at snapshot time `T` MUST only use
information **strictly known at or before time `T`**:

- Allowed at invoice issuance (`T = invoice_date`): invoice amount, credit terms,
  issue day/month/quarter/FY, customer's *prior settled* payment history strictly before
  `T` (`payment_date < T`), customer's open exposure at `T`, prior disputes opened before `T`.
- **FORBIDDEN** (direct or indirect leakage):
  - `actual_payment_date`, `days_late`, `days_to_pay`, `payment_status`, or any
    allocation created after `T`.
  - Aggregated customer features computed across the entire dataset (including future
    invoices or the target invoice itself).
  - Dispute outcomes or follow-up counts occurring after `T` (unless explicitly building
    a dynamic *in-flight* snapshot model at date `T > invoice_date`, where only events
    occurring `<= T` are included).
- Always compute rolling/expanding customer stats using strictly lagged/shifted windows.
- Always fit imputers, encoders, scalers, and calibrators **only on the training fold**.

## Validation Strategy

- **Mandatory Temporal Split**: train on earlier periods, validate on the subsequent
  period, test on the latest held-out period. NEVER use random k-fold split as the
  primary evaluation for time-ordered invoice payments.
- Optionally track group/customer-cold-start slice metrics (customers unseen in train).
- Pin random seeds across NumPy, scikit-learn, and XGBoost for reproducible runs.

## Modeling Standards

1. **PredictIQ — Late-Payment Classification**
   - Binary target defined explicitly (e.g., `is_late_gt_7d` or `is_late`, documented per
     model version and consistent across training/inference).
   - Start with an interpretable baseline (e.g., Logistic Regression / rule baseline)
     before comparing XGBoost / Gradient Boosting.
   - Apply **probability calibration** (Platt / isotonic on validation split) so predicted
     probabilities (e.g., `0.72` late risk) are trustworthy for CashIQ expected-cash
     weighting and risk tiering.
   - Report: `ROC-AUC`, `PR-AUC`, `Brier score`, calibration curve bins, precision/recall
     at operational thresholds, and slice metrics (by invoice size, credit terms,
     history depth).

2. **PredictIQ — Payment-Delay Regression**
   - Predict expected delay days (`expected_delay_days`, non-negative or signed offset
     from `due_date`, clearly documented) and ideally uncertainty bounds/quantiles
     (e.g., P10 / P50 / P90) to feed CashIQ forecasts.
   - Report: `MAE`, `RMSE`, `Median AE`, and pinball loss / interval coverage for quantiles.

3. **CustomerIQ — Payment Behaviour & Drift Detection**
   - Compare a customer's recent settled invoice window (e.g., last 3–5 invoices or 90d)
     against their historical baseline (mean/median days past due, variance, partial-pay
     ratio, broken-PTP ratio, dispute rate).
   - Use statistical checks appropriate for small samples (minimum sample guard, effect
     size, Mann-Whitney/shift indicators or z-score with floor variance) rather than
     noisy single-invoice alerts.
   - Output human-readable drift drivers (`"Average delay increased from 4 to 19 days over
     last 4 invoices"`).

4. **Cold-Start / Insufficient History Policy**
   - Customers with `< N` settled historical invoices (e.g., `< 3`) MUST be flagged as
     `insufficient_history` (`data_quality = 'limited'`).
   - Do NOT emit falsely high-confidence customer-specific predictions. Fall back to
     segment/credit-term/invoice-size priors, widen uncertainty intervals, and surface
     a clear UI indicator explaining why confidence is lower.

5. **Explainability & Artifacts**
   - Every prediction record persisted in DB must include: `model_name`, `model_version`,
     `feature_snapshot_at`, `predicted_at`, `confidence_band`, `data_sufficiency_flag`,
     and structured `top_drivers` (human-readable factor contributions).
   - Save versioned artifacts under `ml/artifacts/` with metadata JSON (training window,
     feature schema + order, metrics, library versions, calibration method).
   - Validate feature schema strictly at inference time; reject missing/corrupted
     artifacts loudly—**never fall back to hardcoded fake prediction numbers**.

## Do-Not-Do Rules

- Do NOT hardcode fake risk scores or random numbers as ML predictions in app code.
- Do NOT use random train/test splits to claim predictive accuracy.
- Do NOT include post-snapshot payment/dispute information in training features.
- Do NOT present uncalibrated model outputs as true probabilities.
- Do NOT ignore cold-start customers or pretend 1 invoice establishes a behaviour trend.
- Do NOT commit raw customer pilot data or secrets into `ml/` or `datasets/`.

## Testing Expectations

- Leakage unit test: perturbing future invoice outcomes must NOT change feature vectors
  computed at snapshot `T`.
- Feature schema contract test ensuring training and inference produce identical column
  names, types, and ordering.
- Reproducibility check: seeded run reproduces metrics within tolerance.
- Cold-start test verifying customers with 0–2 settled invoices receive explicit
  `insufficient_history` flags and wider uncertainty intervals.
- Artifact metadata validation confirming version, metrics, and temporal split windows exist.
