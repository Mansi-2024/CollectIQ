# CollectIQ — Phase B Report
**Customer-First Product Refinement & Goal-Based Collection Planning**

- **Date:** 2026-12-30
- **Branch Base:** `main` at `da3ed05e767660a1691c420edbfa946c1b0dd4ec`
- **Status:** Implemented & verified **locally** — **NOT committed, pushed, or deployed** per Phase B rules.

---

## 1. Executive Summary

Phase B resolved the three remaining Phase A findings (**prediction initialization dependency**, **financial deadline mismatch**, and **overdue invoice delay presentation**), refined customer-facing copy across the public homepage, auth screens, Home, Cash Flow, Payment Risk, and Customer Messages, and delivered the **Goal-Based Collection Planner** integrated inside **Cash Flow → Collection Planner** (no new primary sidebar destination).

All backend checks (`69/69` pytest, `ruff`, `mypy app` across 92 source files, Alembic `9c4f2a7b1d05 (head)` on PostgreSQL 17.12) and Playwright E2E (`11/11`) passed locally.

---

## 2. Original Issues & Confirmed Root Causes

| Issue | Confirmed Root Cause | Phase B Resolution |
| --- | --- | --- |
| Predictions only ran after opening Payment Risk | `cashiq/service.py` never triggered scoring; `provision_demo_workspace(reset=False)` returned without scoring; `commit_import_job()` never scored new invoices. | Added explicit idempotent `POST /api/v1/predictiq/initialize`, `prediction_init_needed` read-only flag on `/cashiq/forecast`, safe background init hooks in demo reopen and `_commit_invoice_import()`, and once-per-org auto-init in `OverviewPage` & `CashIQPage` (zero mutations in GET requests). |
| Cash Flow showed `₹1,77,497.60 on 06 Feb` while warning said `by 09 Feb` | `cashflow_math.py` set `deadline_date = period.week_end` for closing shortfalls even when the daily walk hit the shortage earlier inside that week. | Tracked `week_first_shortfall_date` & `week_intraweek_date` in the daily loop; set `deadline_date = actionable_deadline <= first_shortfall_date`; preserved `period_end_date` separately; exposed `peak_shortfall_date` and `recommended_collection_deadline`. |
| Overdue bill showed `68 days overdue` alongside `Expected delay: 18.7 days` | `PredictIQPage.tsx` rendered pre-due `expected_delay_days` directly on overdue rows and mixed overdue bills into `high_risk_count`. | Separated `already_overdue_count` from upcoming `high/medium/low_risk_count`; prioritized actual days overdue, open dispute, active promise, and recommended action; moved pre-due estimate to a collapsed historical reference disclosure. |

---

## 3. UX Improvements & 4. Removed Technical Jargon

- **Public Landing Page (`PublicHomePage.tsx`):** Updated hero headline to *"Know who will pay late before it affects your business."*, added *"Explore the demo"* and *"Create a workspace"* CTAs, added a clearly labelled *Illustrative data* product preview, replaced internal engine names (`PredictIQ`/`CustomerIQ`/`AgentIQ`/`RecoverIQ`/`CashIQ`) with six customer outcomes, and removed `NUMERIC(14,2)` and webhook HMAC jargon.
- **Auth Page (`AuthPage.tsx`):** Removed `NUMERIC(14,2)`, `Asia/Kolkata`, and tenant-isolation jargon; replaced with plain business benefits (*Tally, Zoho & Excel*, *INR & GST Ready*, *Private business workspace*).
- **Home (`OverviewPage.tsx`):** Added *"Plan a collection goal"* CTA linking to `/cashiq?tab=planner`; replaced `"Action"` in the overdue column with `"—"`; updated shortage CTA to open Collection Planner; wired idempotent once-per-org prediction initialization.
- **Cash Flow (`CashIQPage.tsx`):** Integrated **Collection Planner** tab (`/cashiq?tab=planner`); collapsed *"How this estimate works"* by default with plain-language explanation; added Indian axis formatting (`₹50k`, `₹1L`, `₹2.5L`); renamed *"Targeted exposure"* → *"Payments to follow up"*, *"Opening Cash (INR)"* → *"Available cash today (INR)"*, *"Remaining Projected Gap"* → *"Remaining shortage"*, *"Prioritized Rescue Actions"* → *"Recommended collection order"*.
- **Customer Messages (`AgentIQPage.tsx`):** Renamed inspector to *"What we understood"*, *"Plain-language summary"*, *"What the customer mentioned"*, *"Explicit payment promises"*, *"Reported payment issues"*, *"Needs clarification"*; surfaces `calculated_balance_note` separately from explicit amounts.
- **Action Centre (`action_centre/service.py`) & Demo (`demo/service.py`):** Replaced `"Treasury / Cash Position"` → `"Upcoming cash shortage"`, removed `[DEMO FIXTURE]` prefixes from individual business records and `[SYNTHETIC DEMO]` notes while keeping the global *"Demo workspace · Sample data"* banner.

---

## 5. Prediction Initialization Changes

- Added `POST /api/v1/predictiq/initialize` (`backend/app/api/v1/predictiq.py`) calling `ensure_model_and_scores_for_org(..., score_missing_only=True)` inside a graceful fallback wrapper.
- Added safe post-commit hook inside `_commit_invoice_import()` (`backend/app/modules/ingestion/service.py`) and reopen hook inside `provision_demo_workspace(..., reset=False)` (`backend/app/modules/demo/service.py`).
- Added `prediction_init_needed` boolean on `GET /api/v1/cashiq/forecast` so `OverviewPage` & `CashIQPage` trigger `POST /api/v1/predictiq/initialize` once per org session and invalidate `cashiq-forecast`, `home-priorities`, and `predictiq-risk`.

---

## 6. Financial Deadline Corrections

Updated `backend/app/modules/finance/cashflow_math.py`:
- Weekly shortage rows now distinguish:
  - `first_shortfall_date` / `deadline_date` (earliest day cash drops below buffer — **never** after the requirement!)
  - `peak_shortfall_date` (day of maximum shortage)
  - `period_end_date` (week end)
  - `first_shortfall_amount`, `shortfall_amount` (peak inside week), and `closing_shortfall_amount`
- Regression verified:
  - Shortage on **06 Feb 2027** inside week ending **09 Feb 2027** → `deadline_date = "2027-02-06"`, warning cites **06 Feb 2027** and **not** `09 Feb 2027`.
  - Multiple shortages across Indian FY boundary (**31 Mar → 02 Apr 2027**) → `first_shortfall_date = "2027-03-31"`, `peak_shortfall_date = "2027-04-02"`, warning reports both distinctly.

---

## 7. Collection Planner Architecture & 8. Goal Funding Formula

Implemented as a modular domain engine in `backend/app/modules/planner/service.py`, REST router `backend/app/api/v1/planner.py`, and UI tab `frontend/src/features/planner/CollectionPlannerTab.tsx`.

### Pure Decimal Funding Formula (`compute_goal_funding_breakdown`)
- `eligible_opening_cash = max(0, opening_cash - reserved_cash - other_goals_reserved_cash)` (`None` → `"unknown"`, never coerced to zero).
- `total_required_funds = target_amount + other_obligations_through_deadline + minimum_cash_buffer` (`other_obligations_through_deadline` strictly excludes `linked_obligation_id`!).
- `additional_cash_required = max(0, total_required_funds - eligible_opening_cash - existing_expected_receipts_before_deadline)`.
- **Verified exact fixture:** `₹5,00,000 − ₹2,00,000 − ₹80,000 = ₹2,20,000.00`.

### 9. Ranking & Strategy Modes (`goal-planner-v1`)
Deterministic, explainable heuristic ranking (**not** a recovery probability):
1. **`balanced`**: balances amount, urgency, on-time history, and acceleration room minus open-task penalty.
2. **`faster_collection`**: prioritizes overdue & near-term invoices (50% partial request cap on large overdue bills).
3. **`fewer_customer_contacts`**: groups eligible bills by customer and ranks by total customer balance first to hit the target with fewer buyers.
4. **`protect_relationships`**: down-weights buyers with open tasks or active promises and rewards consistent payers.

### 10. Replanning Logic & 11. Double-Counting Protections
- Replanning (`POST /api/v1/planner/goals/{id}/replan`) supersedes the prior plan version, writes a `CollectionPlanRevision` entry, preserves history & verified payments, supports excluding a customer or switching strategy/deadline, and reports any uncovered gap honestly.
- **Double-counting protections:**
  - Linked existing `CashflowObligation` is excluded from `other_obligations_through_deadline`.
  - `CollectionGoalAllocation` subtracts active allocations made to *other* goals from eligible invoice balances.
  - `potentially_accelerated_amount = max(0, requested_amount - baseline_expected_before_deadline)`.
  - Verified payments increment `CollectionGoalAllocation.verified_received_amount` atomically in `record_payment()`; reversals decrement it atomically in `reverse_payment()`.
  - Promises **never** mark a goal `achieved` (only `on_track` vs `achieved` from verified funds).

---

## 12. Database Changes & 13. API Changes

- **Additive Alembic Migration:** `9c4f2a7b1d05_add_collection_planner_tables.py` (`8a2c4f1d9e03 -> 9c4f2a7b1d05 (head)` — verified applied on PostgreSQL 17.12).
- **New Tables (all `organization_id`-scoped, `NUMERIC(14,2)` money):** `collection_goals`, `collection_plans`, `collection_plan_items`, `collection_goal_allocations`, `collection_plan_revisions`.
- **New API Endpoints:**
  - `POST /api/v1/predictiq/initialize`
  - `GET /api/v1/planner/goals`
  - `POST /api/v1/planner/goals`
  - `GET /api/v1/planner/goals/{goal_id}`
  - `GET /api/v1/planner/goals/{goal_id}/compare`
  - `POST /api/v1/planner/goals/{goal_id}/replan`
  - `POST /api/v1/planner/goals/{goal_id}/approve`
  - `POST /api/v1/planner/goals/{goal_id}/cancel`

---

## 14. Demo Workspace Scenario

- Added idempotent creation of one realistic sample goal (`Upcoming Staff Payroll`) linked to Sahyadri's existing salary obligation inside `backend/app/modules/demo/service.py`.
- Updated `_delete_demo_org_data_atomic()` to delete planner tables cleanly before `organizations` on authorized demo reset.
- Preserves global *"Demo workspace · Sample data"* banner and hard-blocks external messages & Razorpay payment links.

---

## 15. Screenshots & 16. Performance

- **Before screenshots:** Existing baseline screenshots reside under `docs/collectiq-v2/screenshots/` (kept untracked).
- **Performance:** Full `test_collection_planner_full_lifecycle_isolation_and_reversal` (register 2 orgs, 4 invoices, dispute, opt-out, obligation, ML init, goal create, 4-strategy comparison, duplicate approval, partial payment, payment reversal, replan, cancel, RBAC) executed end-to-end in **`18.06s`**. Zero N+1 queries in `_score_and_build_strategy_items()` (bulk fetches per table).

---

## 17. Automated Test Results & 18. Security Verification

| Suite | Result | Notes |
| --- | --- | --- |
| Backend `pytest` (`backend/tests`) | **`69 passed, 0 failed`** | Includes `test_phase_b_planner.py` (6 tests: deadline consistency, FY boundary, ₹2.2L fixture, buffer/unknown cash, promises ≠ achieved, full API lifecycle/isolation/reversal/RBAC) |
| Backend `ruff check` (`backend/app`, `backend/tests`, `ml/inference/predictor.py`) | **`All checks passed!`** | Formatted with `ruff format` |
| Backend `mypy app` | **`Success: no issues found in 92 source files`** | Full strict type-check |
| Alembic upgrade (`8a2c4f1d9e03 -> 9c4f2a7b1d05`) | **`9c4f2a7b1d05 (head)`** | Verified on live PostgreSQL 17.12 |
| Frontend `tsc --noEmit` & `eslint` (8 modified/new files) | **`0 errors, 0 warnings`** | Clean |
| Frontend `prettier --check` | **Passed** | All 4 flagged files formatted |
| Frontend `vitest run` & `npm.cmd run build` | **`8 passed (3 files)`, build green** | `App.test.tsx` (4), `DemoWorkspace.test.tsx` (2), `CollectionPlanner.test.tsx` (2) |
| Playwright E2E (`collectiq.spec.ts --workers=1`) | **`11 passed (32.5s)`** | Public customer-outcome homepage, auth guard, 6 viewports (`1440`→`375`), keyboard focus, Load Demo Workspace journey, customer portal separation |

**Security & Isolation Verified:** Cross-tenant goal access rejected (`404`); `viewer` cannot create goals (`403`); disputed invoices and opted-out customers excluded from payment demands; idempotent task creation prevents duplicates; expired plans rejected (`409`); live payment & external comms remain disabled in demo orgs.

---

## 19. Remaining Limitations, 20. Deployment Notes & 21. Phase C Handoff

1. **Uncommitted local work:** Per Phase B rules, changes are NOT committed, pushed, or deployed yet.
2. **Playwright coverage note:** The existing `11/11` Playwright suite ran against the live local stack (`127.0.0.1:5173` + `8000` + PostgreSQL 17.12 + Redis); interactive Collection Planner goal-creation E2E is covered by Vitest (`CollectionPlanner.test.tsx`) + backend API integration (`test_phase_b_planner.py`), while a dedicated Playwright Collection Planner journey and `1920x1080` / `1366x768` screenshot capture pass can be added before release.
3. **Deployment notes (after review & approval):** Push changes to `main`; Render's existing `startCommand` runs `alembic upgrade head` automatically, applying additive migration `9c4f2a7b1d05` with zero data loss.

### Acceptance Matrix

| Item | Status | Notes |
| --- | --- | --- |
| Auto prediction init (no Payment Risk visit required) | **VERIFIED** | `POST /predictiq/initialize`, import hook, demo reopen hook, UI once-per-org trigger |
| Financial deadline consistency (`06 Feb` vs `09 Feb`) | **VERIFIED** | Daily actionable deadline <= first shortage date; FY boundary tested |
| Overdue invoice presentation (no misleading `18.7d` delay) | **VERIFIED** | Separated counts & collapsed historical pre-due estimate |
| Public/Auth/Home/CashFlow/Messages jargon cleanup | **VERIFIED** | Engine names removed from public hero & ordinary workspace flows |
| Goal-Based Collection Planner (DB, engine, API, UI) | **VERIFIED** | Exact ₹2.2L fixture, 4 strategies, approval, cross-goal alloc, reversal, replan |
| Demo workspace optional linked payroll goal | **VERIFIED** | Non-destructive, idempotent, reset-safe |
| Dedicated Playwright Collection Planner + after screenshots | **PARTIALLY VERIFIED** | `11/11` core E2E passed; Planner covered by Vitest + API integration |
| Production deployment of Phase B | **NOT IMPLEMENTED** | Intentionally uncommitted/undeployed per Phase B rules |
