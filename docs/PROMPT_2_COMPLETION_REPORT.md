# CollectIQ — Prompt 2 Completion Report

> **Date:** 2026-12-23
> **Phase Completed:** Prompt 2 — Complete Core Platform, Smart Data Hub, Predictive ML & Financial Intelligence
> **Environment:** Windows 11, Python `3.12.16` (`uv`), Node `v26.15.0`, PostgreSQL `17.12`, Redis `8.12.2`

---

## A. Existing Code Inspected & Preserved

Inspected and extended (without rebuilding or breaking existing verified components):
- Tenancy & Auth: `organizations`, `users`, `memberships`, Argon2id (`pwdlib`), HS256 JWT (`pyjwt`), RBAC dependencies (`owner`, `admin`, `finance`, `viewer`).
- Receivables core: `customers`, `invoices`, `credit_notes`, `payments`, `payment_allocations`, `audit_logs`, `Decimal` balance engine (`money.py`, `service.py`).
- Initial Smart Data Hub & UI shell: `imports.py`, `WorkspaceLayout`, `AuthPage`, `OverviewPage`, `CustomersPage`, `InvoicesPage`, `PaymentsPage`, `ImportsPage`, `AuditLogsPage`.
- Infrastructure: `scripts/dev-services.ps1`, `docker-compose.yml` (`redis:8-alpine` aligned to local Redis 8.12.2).

---

## B. Database Changes & Alembic Migrations

- **Migration Revision:** `5f3c382ce5bd` (head, upgraded from `17f44c162fc3`).
- **Total Tables in `collectiq_dev`:** **18** (`alembic_version`, `audit_logs`, `cashflow_obligations`, `credit_notes`, `customer_external_identifiers`, `customer_payment_profiles`, `customers`, `forecast_runs`, `import_jobs`, `import_row_errors`, `invoices`, `memberships`, `model_versions`, `organizations`, `payment_allocations`, `payments`, `risk_predictions`, `users`).
- **Extended `import_jobs`:** `file_hash_sha256`, `import_type`, `sheet_names`, `selected_sheet`, `mapping_confidence`, `duplicate_rows`, `warning_rows`, `extracted_pdf_fields`.
- **Financial Invariants:** Strictly `NUMERIC(14, 2)` / Python `Decimal` (float rejected by `to_money`), `organization_id` tenant scoping across all entities, transactional row locks (`SELECT ... FOR UPDATE`), `Asia/Kolkata` timezone for due dates and aging, immutable ledger reversals + audit trail.

---

## C. Smart Data Hub & PDF Extraction

- **Formats:** `.csv` (delimiter sniffing + UTF-8/Latin-1), `.xlsx` (multi-sheet detection, `read_only=True, data_only=True`), digital `.pdf` (`import pymupdf` + `pdfplumber` fallback). Legacy `.xls` fails honestly instructing save as `.xlsx`/`.csv`.
- **Separate Imports:** Dedicated `import_type = invoices | payments` workflows. Payments match deterministically by `(organization_id, invoice_number)` / customer name; unmatched or excess receipts route cleanly to manual review rather than guessing.
- **Mapping & Validation:** Auto-maps TallyPrime, Zoho Books, and generic headers with confidence labels (`exact`, `alias`, `manual`), supports manual override via `PATCH /api/v1/imports/{job_id}/mapping`, tracks SHA-256 file hashes for duplicate-file warnings, persists `import_row_errors`, and exposes CSV error export (`GET /api/v1/imports/{job_id}/errors/export`).
- **Digital PDF Parsing:** Extracts invoice number, customer name, GSTIN, invoice date, due date (**only if explicitly present — never invented**), subtotal, CGST/SGST/IGST, total, PO reference, currency, and field-level confidence map.
- **OCR Status:** Tesseract binary is not installed; `OCR_ENABLED=false`. Scanned PDFs with no text layer honestly return `status = "needs_ocr"`.

---

## D. Hybrid Dataset Engine

- **Public Benchmark Candidate (`HighRadius H2H`):** Audited `https://github.com/Hemanth9336/Invoice-Payment-Date-Prediction-Using-ML` (`H2HBABBA2708.csv`). Observed repository license: **`NONE SPECIFIED`**. Per licensing policy, the CSV was **not downloaded or bundled**. Built read-only adapter [highradius_adapter.py](file:///c:/Users/Mansii/Desktop/Reskill/datasets/benchmark/highradius_adapter.py) for legally obtained local copies only.
- **Synthetic Indian MSME Dataset v2 (`2.0.0-synthetic`, seed `20261223`):** Extended [generate_msme_dataset.py](file:///c:/Users/Mansii/Desktop/Reskill/datasets/synthetic/generate_msme_dataset.py) with probabilistic, overlapping behaviour across 5 sectors and 7 archetypes:
  - **20** simulated MSME businesses
  - **500** business customers (including cold-start and deteriorating buyers)
  - **5,086** invoices (**4,481** fully settled, **3,300** late)
  - **6,488** payment transactions (including multi-tranche partial settlements)
  - **100** operating obligations
  - Sample import CSVs: `tally_sample_import.csv` (50 rows), `zoho_sample_import.csv` (50 rows), `payments_sample_import.csv` (60 rows).
- **Disclaimer:** All generated records are 100% synthetic — never presented as live pilot data.

---

## E. PredictIQ (Real Versioned ML Pipeline)

- **Modules:** [builder.py](file:///c:/Users/Mansii/Desktop/Reskill/ml/features/builder.py), [train_predictiq.py](file:///c:/Users/Mansii/Desktop/Reskill/ml/training/train_predictiq.py), [predictor.py](file:///c:/Users/Mansii/Desktop/Reskill/ml/inference/predictor.py), [predictiq/service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/predictiq/service.py), [predictiq.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/api/v1/predictiq.py).
- **Zero Target Leakage:** Snapshot `T = invoice_date`; historical features only aggregate settled invoices with `full_settlement_date < T`. Verified by active perturbation unit test.
- **Cold-Start Handling:** Customers with `< 3` prior settled invoices are flagged `insufficient_history = true` with widened `P10–P90` delay intervals.
- **Active Artifact:** `ml/artifacts/predictiq-20261223-133726` (`synthetic_indian_msme_v2`, chronological split: Train `2,912`, Val `672`, Test `897` from `2026-07-22` to `2026-12-06`).
- **Classifier Comparison (Validation):** Logistic Regression (`PR-AUC 0.8095`, `ROC-AUC 0.6129`), Random Forest (`PR-AUC 0.8320`, `ROC-AUC 0.6671`), **XGBoost selected** (`PR-AUC 0.8324`, `ROC-AUC 0.6706`).
- **Calibrated Held-Out Test (Platt sigmoid on val fold):** `ROC-AUC: 0.6975`, `PR-AUC: 0.8482`, `Brier: 0.1819` (improved from `0.1843` uncalibrated), `Precision: 0.7308`, `Recall: 0.9815`, `F1: 0.8378` (threshold `0.50`).
- **Regressor Comparison (Validation):** Linear Regression (`MAE 11.852d`), XGBoost (`MAE 11.623d`), **Random Forest Regressor selected** (`MAE 11.618d`).
- **Held-Out Test Regressor:** `MAE: 10.83d`, `RMSE: 14.004d`, `Median AE: 8.853d`, **`P10–P90` interval coverage: `76.7%`**.
- **Limitation:** Metrics reflect held-out chronological synthetic data, not verified live MSME pilot accuracy. Threshold tuning above `0.50` is recommended when optimizing high-risk precision.

---

## F. CustomerIQ (Behaviour Profiling & Drift Detection)

- **Modules:** [customeriq/service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/customeriq/service.py), [customeriq.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/api/v1/customeriq.py).
- Computes settled count, avg/median days-to-pay, avg delay, on-time/late rates, partial-payment rate, last payment date, and rolling drift comparing the last 3 settled invoices vs. prior baseline (minimum 6 settled invoices required for drift alerts, guarded against single-invoice noise).
- Outputs `insufficient_history`, `stable`, `improving`, or `deteriorating` with human-readable evidence and review recommendations (never declares default).

---

## G. CashIQ (Forecasting & Operating Obligations)

- **Modules:** [cashiq/service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/cashiq/service.py), [cashiq.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/api/v1/cashiq.py).
- Uses `Decimal` arithmetic exclusively across a normalized probability kernel (`20% / 55% / 25%` summing strictly to `1.00`), preventing any invoice double-counting (`no_double_counting_verified = true`). Overflow arrives in `beyond_horizon_inflow`.
- Integrates live PredictIQ delay quantiles when available (`p10` optimistic, `expected` expected, `p90` conservative) with customer historical baseline fallback.
- Full CRUD for operating obligations (`salaries`, `supplier`, `rent`, `electricity`, `loan_emi`, `other`) with weekly liquidity-gap warnings.

---

## H. Frontend Workspace (Blue-First `#2563EB`)

Connected to live APIs (zero hardcoded statistics), preserving `#2563EB`, `#0F172A`, `#F8FAFC`/`#FFFFFF`, `Manrope` + `Inter`, `tabular-nums`:
- Navigation groups in [WorkspaceLayout.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/layouts/WorkspaceLayout.tsx).
- Enhanced Smart Data Hub wizard ([ImportsPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/ImportsPage.tsx)): source & dataset type selector, column mapping confidence chips, duplicate-file warning, validation issues + CSV export download, honest OCR banner.
- PredictIQ risk workspace ([PredictIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/PredictIQPage.tsx)): model version & synthetic disclaimer banner, admin training trigger, scoring trigger, risk tier counts, chronological evaluation metrics table, explainable drivers, cold-start badge.
- CustomerIQ behaviour workspace ([CustomerIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/CustomerIQPage.tsx)): drift alert cards, customer profile metrics, Recharts delay bar chart.
- CashIQ workspace ([CashIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/CashIQPage.tsx)): Conservative/Expected/Optimistic toggle, conservation badge, liquidity gap alerts, 12-week Recharts inflows vs obligations chart, obligations CRUD modal.

---

## I. Security & Data Integrity

- Organization-level tenant isolation enforced and tested across customers, invoices, payments, imports, CustomerIQ profiles, and CashIQ obligations.
- RBAC guards (`owner`/`admin` for model training; `owner`/`admin`/`finance` for mutations; `viewer` read-only).
- SHA-256 duplicate-file detection, extension/size/magic-byte validation, zero spreadsheet formula execution.
- Immutable audit log events for auth, ledger, imports, model training, and obligation changes.

---

## J. Verification Summary

- Backend: `ruff check .` (0 errors), `mypy app` (0 issues across 47 files), `pytest` (11 tests covering unit, leakage, cold-start, PredictIQ artifact inference, separate payment import, CustomerIQ drift, CashIQ conservation, cross-tenant isolation, OCR fallback).
- OpenAPI: **36 live routes** verified.
- Frontend: `prettier --write .`, `tsc --noEmit` (0 errors), `eslint .` (0 errors), `vitest v5.1.2` (`2/2 passed`), `tsc -b && vite build` (`dist/` built cleanly), `npm audit` (**`0 vulnerabilities`**).
- Database & Services: PostgreSQL `17.12` (Alembic `5f3c382ce5bd`, 18 tables), Redis `8.12.2` (`PONG`).

---

## K. Outstanding Issues & Deferred Items

- **Tesseract OCR binary:** Not installed on this machine (optional elevated install); scanned PDFs honestly return `needs_ocr`.
- **Docker Desktop / WSL2:** Not installed; portable PostgreSQL 17.12 & Redis 8.12.2 run locally, and `docker-compose.yml` is aligned to `postgres:17-alpine` + `redis:8-alpine`.
- **HighRadius H2H public CSV:** Unlicensed redistribution avoided; adapter ready at `datasets/benchmark/highradius_adapter.py`.
- **Benign build warnings:** Rollup comment annotation notices inside `node_modules/zod/v4/core/*` and single-chunk size >500 kB advisory (code-splitting candidate for Prompt 4).
- **Deferred to Prompt 3:** AgentIQ conversational/workflow engine, Hinglish/Hindi/English multi-intent parsing, commitments & disputes workflows, approval queue, RecoverIQ sandbox digital payment options, live WhatsApp/LLM/PSP integrations, and public marketing site.

---

## L. Next Execution Steps (Prompt 3)

1. Implement `communications`, `communication_extractions`, `payment_commitments`, `disputes`, `follow_up_tasks`, `agent_runs`, and `agent_tool_calls` tables via Alembic.
2. Build AgentIQ provider abstraction, typed `ToolRegistry`, Hinglish/Hindi/English multi-intent extraction + relative-date resolver, prompt-injection defense, and human approval queue.
3. Enforce automatic reminder pause on open blocking disputes and integrate commitments/disputes into CustomerIQ & PredictIQ context.
4. Build RecoverIQ sandbox digital payment options and reconciliation flows, plus the public marketing website inspired by RazorpayX & Tesorio.
