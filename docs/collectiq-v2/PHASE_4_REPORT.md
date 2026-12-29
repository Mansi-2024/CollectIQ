# CollectIQ 2.0 — Phase 4 Report
## Innovation, Competitive Differentiation & Flagship Feature Development

**Status:** Completed (Phase 4 only — Phase 5 has **not** been started)  
**Date:** 2026-12-29  
**Scope:** Cash Rescue Engine, Collection Digital Twin (What-If Simulator), MSME Payment Protection Assistant, Unified Intelligent Action Centre, enhanced synthetic demo seeder, automated test suite, and UI integration preserving the Phase 2 blue-first design system and Phase 3 ML/intelligence foundations.

---

## 1. Competitive Differentiation Strategy

Existing receivables tools (e.g., CredFlow, HighRadius, Upflow) already offer invoice reminders, aging views, payment links, and risk scoring. CollectIQ does **not** claim global unprecedentedness; instead it differentiates through the tight integration of six practical capabilities tailored for Indian MSMEs:

1. **Obligation-Aware Collection Planning** — Ranks collection opportunities directly against upcoming payroll, rent, utility, and supplier deadlines rather than listing overdue bills in isolation.
2. **Explainable Financial Recommendations** — Transparent deterministic ranking formula with rationale, effort score, dispute flags, and explicit uncertainty notes (never inventing payment success probabilities).
3. **India-Specific MSME Payment Protection** — Grounded in the MSMED Act, 2006 (Sections 15–19) with strict Micro/Small + Udyam + Manufacturing/Services eligibility checks and user-supplied RBI Bank Rate calculations (never blind 45-day application).
4. **Multilingual Customer Intelligence (Phase 3 Foundation)** — Hinglish/Hindi/English extraction with IST relative-date anchors and pre-LLM prompt-injection blocking.
5. **Accessible Isolated Scenario Planning** — Collection Digital Twin allows testing customer delays, partial payments, reduced capacity, and shock expenses without mutating financial ledgers.
6. **Human-Controlled Collection Execution** — Approval gates, dispute suppression, consent opt-out enforcement, and idempotent task creation protect buyer relationships.

---

## 2. Cash Rescue Engine Architecture

**Module:** [service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/rescue/service.py) (`planner_version = "cash-rescue-v1"`)  
**Endpoints:**
- `GET /api/v1/cashiq/rescue-plan?opening_cash=&horizon_weeks=&max_actions=`
- `POST /api/v1/cashiq/rescue-plan/approve`

### Planning Methodology & Ranking Formula
1. Calls `compute_cashflow_forecast()` (`cashiq-v2`) to compute baseline weekly inflows and upcoming operating obligations.
2. Walks `running_balance = opening_cash + expected_inflow - obligations` week by week (strict `Decimal` arithmetic via `to_money`) to identify every projected shortfall, earliest deadline date, and peak shortfall amount.
3. Evaluates every open undisputed/disputed invoice against hard constraints:
   - **Duplicate task exclusion:** Skips invoices that already have an open `CollectionTask` (unless escalated for active dispute resolution).
   - **Consent opt-out exclusion:** Customers with `CommunicationConsent.status` in `{"opted_out", "revoked", "denied"}` are strictly excluded from external outreach proposals and recorded in `excluded_actions`.
   - **Dispute suppression:** Invoices with active disputes (`open`, `under_investigation`, `waiting_for_customer`) map exclusively to `resolve_invoice_dispute` — never automated chasing.
   - **Commitment-aware classification:** Broken commitments map to `follow_up_broken_commitment`; future active promises map to `request_confirmed_payment_date`; large overdue balances (`>= ₹50,000`) suggest `negotiate_partial_payment` (50% tranche target); smaller overdue bills suggest `prepare_payment_link`; due-before-shortfall bills suggest `gentle_payment_reminder`; later bills suggest `request_early_settlement`.
4. **Deterministic Ranking Score** (explicitly **not** a probability of payment):
   - `0.38 × normalized_log_amount` (`log1p(outstanding) / 14.0`)
   - `0.32 × deadline_urgency` (`1.0` overdue, `0.85` due within shortfall window, `0.45` later)
   - `0.18 × customer_promise_reliability` (`Beta(2, 1)` smoothed score from Phase 3)
   - `0.12 × predictiq_late_probability` (`0.55` neutral fallback when unscored)
   - `- 0.04 × action_effort_level` (`1..4`)
5. **Why deterministic ranking instead of OR-Tools:** With MSME portfolios typically evaluating dozens of actionable invoices per planning cycle and zero empirical intervention-uplift data, a constrained solver would invite opaque assumptions. Deterministic ranking is transparent, auditable, fast, and avoids fabricated intervention success probabilities.

### Zero Double-Counting & Approval Safety
- `assumed_incremental_receipts` is strictly `"0.00"` — contacting a buyer never guarantees receipt, and open balances are already counted inside the base forecast.
- Approving selected actions creates `CollectionTask` rows idempotently (checks existing open task with matching `organization_id`, `customer_id`, `invoice_id`, `task_type`), writes an audit log entry (`cash_rescue.actions_approved`), and never modifies invoice or payment balances.

---

## 3. Collection Digital Twin — What-If Simulator

**Module:** [service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/rescue/service.py) (`simulator_version = "digital-twin-v1"`)  
**Endpoints:**
- `POST /api/v1/cashiq/simulate`
- `GET /api/v1/cashiq/scenarios`

### Capabilities & Isolation Guarantees
- Supports adjusting: `opening_cash`, `horizon_weeks` (`4–26`), `collection_capacity_pct` (`25–100%`, shifting arrival dates up to `+21d` conservatively at 25%), per-invoice `delay_shift_days` (`-60..+180`) and partial `override_amount` (remainder shifts `+30d` so money never vanishes), and hypothetical `extra_obligations`.
- Returns `hypothetical_only: true`, `ledger_modified: false`, baseline vs. simulated weekly balance series, balance delta, minimum projected balance, shortfall dates, and beyond-horizon inflows.
- Saving a scenario persists only a lightweight JSON snapshot in the existing `forecast_runs` table (`scenario = "twin:<name>"`) — zero Alembic schema migrations required, and zero mutations to `invoices`, `payments`, or `cashflow_obligations`.

---

## 4. MSME Payment Protection Assistant

**Module:** [service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/msme/service.py)  
**Endpoints:**
- `GET /api/v1/msme/protection`
- `POST /api/v1/msme/interest-calculator`

### Authoritative Legal Sources Consulted
- **MSMED Act, 2006 (Sections 15–19)** — Verified statutory rules:
  - **Section 15:** Payment deadline capped at **45 days** from acceptance/deemed acceptance when a written agreement exists; **15 days** when no written agreement exists.
  - **Section 16:** Compound interest with **monthly rests** at **3× the notified RBI Bank Rate** (NOT the Repo Rate).
  - **Section 17–19:** Recovery of principal + interest, reference to MSEFC (conciliation → arbitration), and 75% pre-deposit for challenging an award.
- **Official Government Portals Linked Directly in UI:**
  - MSME Samadhaan: `https://samadhaan.msme.gov.in/`
  - Udyam Registration Portal: `https://udyamregistration.gov.in/`
  - Reserve Bank of India (Bank Rate): `https://www.rbi.org.in/`

### Safeguards Implemented
- Strict eligibility gate checks all 3 conditions: `enterprise_class ∈ {"micro", "small"}`, `has_udyam_registration == true`, and `activity_type ∈ {"manufacturing", "services"}`. **Medium** enterprises, **trading-only** firms, and **unregistered** suppliers are explicitly flagged `ineligible_or_unverified` with `indicative_interest = "0.00"`.
- Does **not** hardcode an RBI Bank Rate as live/authoritative — uses an explicit user-supplied rate (`6.75%` editable default) with a clear `NOT Repo Rate` hint.
- Uses `invoice_date` strictly as an **indicative proxy** because delivery/acceptance proof dates are not yet stored on core invoices (`acceptance_date_verified: false`, `needs_delivery_acceptance_proof: true`).
- Client-side **Export CSV** and **Evidence JSON** downloads package real portfolio records, statutory proxies, dispute flags, commitment counts, and conversation counts.
- Never files complaints, sends legal threats, or offers definitive legal advice.

---

## 5. Unified Intelligent Action Centre

**Module:** [service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/action_centre/service.py)  
**Endpoints:**
- `GET /api/v1/action-centre?category=&priority=&search=&opening_cash_hint=`
- `POST /api/v1/action-centre/tasks/{task_id}/complete`

Aggregates and deduplicates actionable items across all engines in priority order:
1. **Disputes** (highest precedence — marks invoice ID in `seen_invoice_actions` to suppress contradictory reminder proposals)
2. **Pending Human Approvals** (`AgentIQ`)
3. **Broken / Past-Due Commitments** (`Promises`)
4. **Open Scheduled Tasks** (`RecoverIQ`, with direct **Done** completion action writing `collection_task.completed` audit log)
5. **Behaviour Drift Alerts** (`CustomerIQ`)
6. **High-Risk Undisputed Invoices** (`PredictIQ` — skipped if already covered by a dispute, broken promise, or open task)
7. **Projected Cash Shortfalls** (`CashIQ`)

---

## 6. Cross-Engine Integration Summary

`PredictIQ (risk)` → `CustomerIQ (drift & reliability)` → `AgentIQ (intent, commitments, approvals)` → `CashIQ (forecast & obligations)` → `Cash Rescue Engine (shortfall-linked ranked actions)` → `RecoverIQ (approved tasks & Razorpay payment links)` → `Ledger (verified allocations)` → `Forecast Refresh`.

All new modules reuse existing SQLAlchemy models (`ForecastRun`, `CollectionTask`, `Dispute`, `CommunicationConsent`, `PaymentCommitment`, `ApprovalRequest`, `RiskPrediction`, `Invoice`, `Customer`) and financial helpers (`to_money`, `business_today`), requiring **zero database migrations** and preserving strict `organization_id` tenant isolation.

---

## 7. Database, API & UI Changes

### Database Changes
- **None required** (zero-migration reuse of `forecast_runs` with `scenario="twin:..."` and `collection_tasks` with audit logs).

### New Backend Files & Router Wiring
- [rescue/service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/rescue/service.py) (+ `__init__.py`)
- [msme/service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/msme/service.py) (+ `__init__.py`)
- [action_centre/service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/modules/action_centre/service.py) (+ `__init__.py`)
- [phase4.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/api/v1/phase4.py) wired into [router.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/api/v1/router.py)
- [test_phase4_differentiators.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/tests/test_phase4_differentiators.py)

### Frontend UI Enhancements (Phase 2 Blue-First Design System Preserved)
- [CashIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/CashIQPage.tsx) — Added **Cash Rescue Planner** tab (opening cash input, shortfall KPIs, no-double-counting notice, editable targets, selective approval button, excluded-actions safety log) and **What-If Digital Twin** tab (opening cash, capacity slider, invoice delay/partial override, surprise expense, save snapshot toggle, baseline-vs-simulated `LineChart`, saved scenarios table).
- [MsmeProtectionPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/MsmeProtectionPage.tsx) — New route `/msme-protection` with eligibility checklist, statutory deadline screening table, CSV/JSON evidence export, standalone Section 16 compound-interest calculator, and official government links.
- [CollectionsPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/CollectionsPage.tsx) — Upgraded **Action Centre** with default **Unified Queue** tab, category/priority/search filters, engine badges, direct **Done** task completion, and drill-down navigation alongside existing Tasks / Overdue / Approvals tabs.
- Navigation wiring in [App.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/app/App.tsx), [WorkspaceLayout.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/layouts/WorkspaceLayout.tsx) (under Operations), and [GlobalSearch.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/components/ui/GlobalSearch.tsx).

---

## 8. Demonstration Dataset Enhancements

Enhanced [seed_demo.py](file:///c:/Users/Mansii/Desktop/Reskill/scripts/seed_demo.py) (strictly blocked when `APP_ENV=production`, isolated inside `CollectIQ Demo Manufacturing Co (SYNTHETIC)`):
- 5 synthetic buyers covering prompt, deteriorating (`Bharat Steel Traders`), partial+disputed (`Narmada Packaging LLP`), cold-start (`Konkan Coatings Co`), and **opted-out consent** (`Deccan Hardware Depot`, `status="opted_out"`).
- Overdue open bills including `DEMO-BS-OLD-102` (68 days old, clearly past an indicative 45-day MSMED statutory window) and a **broken commitment** (`status="broken"`).
- Partial payment (`₹50,000` on `DEMO-NP-OPEN-201`), active dispute (`quantity_mismatch`, `pause_reminders=True`), pending approval draft, and 3 recurring obligations totaling `₹2,78,000` within 21 days to demonstrate a real projected cash shortage at `opening_cash=0`.

---

## 9. Actual Verification & Test Results

### Backend (`backend/`)
- **Ruff (`ruff.exe check .`):** `All checks passed!`
- **Mypy (`python.exe -m mypy app`):** `Success: no issues found in 76 source files`
- **Pytest (`python.exe -m pytest -q --tb=short`):** **`32 passed in 32.39s`** (offline isolated SQLite via `conftest.py`), covering:
  - Strict MSMED eligibility (Micro/Small + Udyam + Mfg/Services vs. Medium / Trading / Unregistered)
  - Section 15 (15d default vs. 45d cap on 90d written agreement) and Section 16 exact `Decimal` monthly-compounded interest (`₹1,00,000 × 20.25% / 12 = ₹1,687.50` for 1 completed monthly rest)
  - Cash Rescue shortfall detection, dispute suppression, consent opt-out exclusion, commitment-aware recommendations, zero incremental lift (`0.00`), and idempotent duplicate-task prevention on double approval
  - Digital Twin isolation (`ledger_modified: false`, real invoice & obligation rows untouched), balance delta, and saved scenario listing
  - Action Centre multi-engine aggregation, deduplication, task completion + DB state check
  - Strict multi-tenant isolation across two separate registered organizations

### Frontend (`frontend/`)
- **Prettier (`npm.cmd run format`):** Formatted cleanly
- **TypeScript (`npm.cmd run typecheck`):** Passed (`0` errors)
- **ESLint (`npm.cmd run lint`):** Passed (`0` errors)
- **Vitest (`npm.cmd run test`):** **`4 passed (4)`**
- **Production Build (`npm.cmd run build`):** **`2,191 modules transformed`**, built in **`14.54s`** (`MsmeProtectionPage` split chunk: `16.04 kB`, `CashIQPage`: `40.87 kB`)

*(Note: During initial run, `mypy` caught missing `entity_id=None` on `record_audit_log()` in `rescue/service.py`, a loop variable shadowing issue in `action_centre/service.py`, and `Decimal` bounds on FastAPI `Query` in `phase4.py`. All were fixed and all suites re-run to green.)*

---

## 10. Known Limitations & Remaining Blockers

### Known Functional Limitations
- **Delivery/Acceptance Dates:** Core `invoices` table does not yet store distinct delivery or acceptance/deemed-acceptance timestamps, so MSME Protection uses `invoice_date` strictly as an indicative proxy and flags every row `needs_delivery_acceptance_proof: true`.
- **Live RBI Bank Rate Feed:** No automated RBI scraper/feed is connected; users must confirm and enter the latest notified Bank Rate manually.
- **No Causal Intervention Uplift:** Cash Rescue never assumes sending a reminder causes payment; `assumed_incremental_receipts` intentionally remains `"0.00"` until empirical pilot outcome data exists.
- **Synthetic Demo Data:** Demo seed and ML benchmark metrics remain synthetic (`predictiq-20261229-052014`); live pilot accuracy is not yet measured.
- **Action Centre Bulk Actions:** Task completion works per item; bulk multi-select task completion is not yet added.

### Carried-Over Environment Blockers (Unchanged from Earlier Phases)
- **Razorpay Test Gateway (`HTTP 400 Access Denied`):** Environment-only credentials load cleanly in `test` mode (`RAZORPAY_ALLOWED_ORGANIZATION_ID` configured), but Razorpay's gateway previously returned `HTTP 400 Access Denied (source: gateway)` (vs. `401` on invalid key), requiring dashboard IP allowlist / test-key inspection. `RAZORPAY_WEBHOOK_SECRET` is also not yet set in `.env`.
- **Local Windows Redis Binary:** Native Windows Redis previously reported MSYS access denied; offline pytest runs cleanly without Redis, and live async workers require Docker Desktop or WSL Redis.
- **Playwright E2E:** Browser E2E was not re-run in this Phase 4 pass (Phase 2 Chrome suite previously passed `9/9`).
