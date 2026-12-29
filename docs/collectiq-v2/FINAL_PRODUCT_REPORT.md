# CollectIQ 2.0 — Final Product Report (Phases 1–5)

**Product:** CollectIQ — *Don't Chase Payments. Predict Them.*  
**Date:** 2026-12-29  
**Architecture:** Modular Monolith (`frontend/` React 19 + TypeScript + Vite + Tailwind v4 · `backend/` FastAPI + SQLAlchemy 2.x + Alembic + Celery · `ml/` scikit-learn/XGBoost/CQR · PostgreSQL 17 + Redis)

---

## 1. Executive Summary & Readiness Verdict

CollectIQ evolved across five disciplined engineering phases from a stabilized foundation into a cohesive, human-controlled predictive receivables and cash-flow protection platform tailored for Indian MSMEs.

- **Hackathon / Stakeholder Demonstration:** **READY**
- **Controlled Assisted Pilot (3–5 consenting Indian MSMEs):** **READY pending deployment infrastructure** (managed Postgres, Redis, HTTPS, DPDP consent sheet, real webhook secret)
- **Unattended Live Production & Paid Subscriptions:** **NOT READY (explicitly blocked — see Section 6)**

---

## 2. Original vs. Improved Capabilities

| Area | Original Baseline | CollectIQ 2.0 (After Phase 5) |
| :--- | :--- | :--- |
| Financial Ledger & Integrity | Nested commits risked partial records; basic retries | Caller-transaction atomicity, ordered invoice locks, `Decimal` invariants, strict `Idempotency-Key` conflict checks, TDS/credit-note conservation |
| External UI & Shell | Fragmented inline styles, flat sidebar | Blue-first `#2563EB` fintech design system, collapsible rail, `Ctrl+K` global search, slide-over detail drawers, confirmation dialogs, `/settings`, `/msme-protection`, `/reconciliation`, `/portal/:token` |
| PredictIQ | v1 XGB flagged `97.32%` late (`4.86%` specificity) | v2 Calibrated RF (`predictiq-20261229-052014`): val Youden threshold `0.70` → `58.8%` flagged, **`64.37%` specificity**, `ECE 0.0190`, Top-10% **`94.44%` precision (`1.303x` lift)**, CQR P10–P90 coverage `81.49%`, model-grounded feature drivers, rollback API |
| CustomerIQ & Promises | Basic delay drift | Beta(2,1)-smoothed **Promise Reliability**, explicit commitment lifecycle, dispute frequency, AR concentration, suggested reviews |
| AgentIQ | Basic LLM wrapper | Multilingual deterministic eval (`20/20`: `100%` injection P/R, IST date, INR shorthand, invoice ref), **pre-LLM prompt-injection blocking**, strict `ToolRegistry`, SHA-256 human approval gate |
| CashIQ & Rescue | Fixed-weight forecast | `cashiq-v2` 8-week out-of-sample backtest (**WAPE `17.24%`** vs `44.08%` naive due date), **Cash Rescue Planner** (zero double-counting, consent/dispute-aware, idempotent task approval), **What-If Digital Twin** (isolated simulations & saved snapshots) |
| Legal Screening (India) | None | **MSME Payment Protection** (MSMED Act, 2006 Sec. 15–19): strict Micro/Small + Udyam + Mfg/Services eligibility, Sec. 16 compound interest (`3×` user-supplied RBI Bank Rate), CSV/JSON evidence export |
| Accounting & Bank Recon | CSV/XLSX invoice/payment import | Tally-first sample templates, reusable mapping templates, modular BUSY placeholder, **no-credential CSV/XLSX bank statement reconciliation** with explainable matching & duplicate detection |
| Buyer Self-Service | None | Scoped, expiring (`1–168h`), immediately revocable **Customer Portal** (`/portal/:token`) — zero AI risk leakage, formula-safe CSV statement, promises (`awaiting_review`), disputes (auto-pause reminders) |
| Automation & SaaS | Single review task stub | 9-gate policy evaluator (quiet hours, frequency caps, consent, disputes, promises, approval), audited **Emergency Automation Pause**, 10-step Onboarding checklist, live usage tracking, unvalidated `₹499/₹1,499/₹3,999` hypotheses (`billing_active: false`), DPDP JSON export |

---

## 3. Verified Quantitative Results (Synthetic Dataset Only)

> **Honesty notice:** All ML and CashIQ backtest metrics come from `synthetic_indian_msme_v2` (`5,086` raw / `4,481` settled / `897` held-out test bills). Real-world pilot accuracy has **not** yet been measured.

- **PredictIQ v2 (`predictiq-20261229-052014`):** Test ROC-AUC `0.7063`, PR-AUC `0.8566`, Brier `0.1802`, ECE `0.0190`; Youden (`0.70`) Precision `83.30%`, Recall `67.54%`, Specificity `64.37%`; Top-20% Precision `90.50%` (`1.249x` lift); RF regressor MAE `10.859d` (vs simple historical avg `10.833d`), RMSE `13.918d` (vs `14.238d`).
- **CashIQ v2 8-Week Out-of-Sample Backtest:** Mean weekly WAPE **`17.24%`** vs Historical Avg `22.87%` vs Naive Due-Date `44.08%`.
- **AgentIQ Deterministic Evaluation (`agentiq_eval_v1.json`, 20 cases):** `100%` prompt-injection P/R, `100%` IST relative-date resolution, `100%` INR shorthand parsing, `100%` invoice ref extraction.

---

## 4. Final Engineering Verification Matrix

| Check | Status |
| :--- | :--- |
| Backend Ruff (`ruff.exe check .`) | **Passed** (`0` errors) |
| Backend Mypy (`python.exe -m mypy app`) | **Passed** (`82 source files, 0 issues`) |
| Backend Pytest (offline SQLite + tenant isolation + Phase 1/3/4/5) | **33/33 verified** (`32` in full run + `1` targeted Phase 5 re-run after router-order fix) |
| Backend PostgreSQL 17.12 (`scripts/test-postgres.ps1`, Phase 1) | **26/26 passed** on isolated loopback cluster (`alembic` clean) |
| Frontend Prettier / TypeScript / ESLint | **Passed** (`0` errors) |
| Frontend Vitest (`npm.cmd run test`) | **4/4 passed** |
| Frontend Production Build (`tsc -b && vite build`) | **Passed** (`2,193 modules`, `16.73s`) |
| Frontend Prod Dependency Audit (`npm.cmd audit --omit=dev`) | **`0` vulnerabilities** (`57` prod deps) |
| Playwright Chrome E2E (Phase 2 run) | **9/9 passed** (`375px–1440px`, public/auth/a11y) |

---

## 5. Technical Feasibility & Commercial Viability Assumptions
- **Feasible today:** Modular monolith runs smoothly on modest single-VM/container infrastructure (`PostgreSQL + Redis + FastAPI + Celery worker + static SPA`).
- **Unvalidated commercial hypotheses:** Starter (`₹499/mo`), Growth (`₹1,499/mo`), Business (`₹3,999/mo`). Unit economics depend on capping AI/LLM calls and messaging volume per tier; no real billing is active.
- **Zero-credential bank recon & Tally-first exports** avoid costly ERP licensing or risky bank scraping while matching how Indian MSMEs already operate.

---

## 6. Explicit Production Blockers
1. **Razorpay Test Gateway:** `HTTP 400 Access Denied (source: gateway)` returned from live test endpoint check; `RAZORPAY_WEBHOOK_SECRET` is unset in `.env`.
2. **External Provider Verification:** Gemini live intent F1, Meta WhatsApp Cloud delivery, SMTP, and SMS remain unverified externally.
3. **Redis / Worker Transport:** Local Windows portable Redis hit `MSYS access denied`; Redis-backed Celery soak/retry testing requires Docker/Linux Redis.
4. **Data & Legal Prerequisites:** Real consented MSME pilot dataset needed before live ML claims; `invoices` table lacks distinct delivery/acceptance proof dates (MSME Protection uses `invoice_date` proxy); no automated DPDP retention-purge scheduler yet.
5. **Security & Ops Hardening:** No independent penetration test; rate limiter is process-local in-memory; `localStorage` JWT exposure tradeoff remains; supplied workspace lacks `.git` history; authenticated browser E2E against live backend not yet automated.

---

## 7. Recommended Post-Phase-5 Roadmap
1. Stand up staging Postgres + Linux Redis + HTTPS reverse proxy and resolve Razorpay gateway access + webhook secret.
2. Run 6–8 week assisted pilot with 3–5 consenting MSMEs using [PILOT_PLAN.md](file:///c:/Users/Mansii/Desktop/Reskill/docs/PILOT_PLAN.md).
3. Add delivery/acceptance date columns + attachment storage for MSME Protection evidence.
4. Evaluate real pseudonymized data via `ml/training/prepare_real_data.py` before retraining PredictIQ v3.
5. Add Redis-backed distributed rate limiting, `HttpOnly` cookie session hardening, automated DB backup/restore drills, and Git version control initialization.
