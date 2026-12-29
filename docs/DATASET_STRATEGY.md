# Dataset & ML Validation Strategy

> **Status:** `Implemented` (Expanded v2 synthetic Indian MSME dataset, leak-free feature builder, PredictIQ temporal training/calibration pipeline, and HighRadius local benchmark adapter are implemented and verified. Real pilot data remains `Future integration`.)

## 1. Hybrid Dataset Strategy

| Track | Path | Purpose | Status |
| :--- | :--- | :--- | :--- |
| Public Historical Benchmark | `datasets/benchmark/highradius_adapter.py` | Candidate: `Hemanth9336/Invoice-Payment-Date-Prediction-Using-ML` (`H2HBABBA2708.csv`). **License audit (2026-12-23): NONE SPECIFIED.** Not downloaded/bundled by CollectIQ; adapter retained for legally obtained local copies only. | `Configured` (adapter) |
| Synthetic Indian MSME Dataset v2 | `datasets/synthetic/` | Seeded (`20261223`) probabilistic multi-sector dataset: **20 MSME businesses, 500 customers, 5,086 invoices (4,481 settled, 3,300 late), 6,488 payments, 100 obligations**, plus Tally/Zoho/payment sample CSVs. | `Implemented` |
| Communication Fixtures | `datasets/conversations/` | Hinglish, Hindi, English, multi-intent, and prompt-injection fixtures (Prompt 3). | `Planned` |
| Real Consented Pilot Data | `datasets/processed/` (gitignored) | Anonymized future pilot validation; never committed to Git. | `Future integration` |

## 2. Target & Leakage Prevention Standards

- **Classification target:** `is_late = 1` iff `full_settlement_date > due_date`, using strictly settled invoices (open invoices are never labeled on-time).
- **Regression target:** `days_late = (full_settlement_date - due_date).days` (signed offset: negative for early, `0` for on-time, positive for late).
- **Strict temporal snapshot `T = invoice_date`:** Every historical customer feature ONLY aggregates prior settled invoices with `full_settlement_date < T`.
- **Cold-start guard:** Customers with `< 3` settled prior invoices are explicitly flagged `insufficient_history = 1` and receive widened `P10–P90` intervals.

## 3. Chronological Validation & Initial Synthetic Results (`predictiq-20261223-133726`)

> **Disclaimer:** Evaluated strictly on a held-out chronological **synthetic** split (`2026-07-22` → `2026-12-06`, 897 future invoices). **Not live pilot customer accuracy.**

- **Splits:** Train `2,912` (`2025-07-28` → `2026-05-10`), Val `672` (`2026-05-10` → `2026-07-21`), Test `897` (`2026-07-22` → `2026-12-06`).
- **Selected Classifier:** `xgboost` calibrated with sigmoid Platt scaling on the validation fold (`ROC-AUC: 0.6975`, `PR-AUC: 0.8482`, `Brier: 0.1819` vs `0.1843` uncalibrated, `Precision: 0.7308`, `Recall: 0.9815`, `F1: 0.8378` at threshold `0.50`).
- **Selected Regressor:** `random_forest_reg` (`MAE: 10.83d`, `RMSE: 14.004d`, `Median AE: 8.853d`, `P10–P90` coverage: `76.7%`).
- **Baseline comparisons (validation):** Logistic Regression (`PR-AUC 0.8095`) < Random Forest (`0.8320`) < XGBoost (`0.8324`). Linear Regression (`MAE 11.852d`) > XGBoost (`11.623d`) > Random Forest (`11.618d`).
