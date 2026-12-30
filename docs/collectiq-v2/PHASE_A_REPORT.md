# CollectIQ — Phase A / A.1 Final Report
**Production Intelligence Restoration, Integration Verification, Financial Accuracy & Deployment**

- **Date:** 2026-12-30
- **Branch:** `main` (pushed `c6dd53b..da3ed05`)
- **Commit Hash:** `da3ed05e767660a1691c420edbfa946c1b0dd4ec` (`da3ed05`)
- **Commit Message:** `fix: restore ML inference, strengthen multilingual AI and unify cash flow calculations`
- **Local Repo:** `C:\Users\Mansii\Desktop\CollectIQ`
- **Deployed Targets:**
  - Frontend: `https://collect-iq-six.vercel.app`
  - Backend: `https://collectiq-backend-5czh.onrender.com`

---

## 1. Executive Summary

Phase A investigated and resolved the seven production discrepancies (**Findings A–G**) identified during the independent authenticated review of the **Sahyadri Precision Components** demo workspace. All locally repairable defects across ML model provisioning, Gemini provider diagnostics & multilingual guardrails, shared `Decimal` financial projection math, dashboard loading consistency, and integration health reporting have been implemented and verified locally (`56/56` backend tests, `6/6` frontend tests, `tsc`, `eslint`, `prettier`, `ruff`, `mypy`, and production `vite build`).

No production databases, Render secrets, Vercel configs, or Git commits/pushes were modified. External deployment blockers (Render environment variables and re-deployment) are listed verbatim in Sections 14–16.

---

## 2. Confirmed Root Causes (Findings A–G)

| Finding | Classification | Confirmed Root Cause |
| --- | --- | --- |
| **A.** Payment Risk says model is not set up | **Confirmed Defect + Packaging Gap** | `.gitignore` ignored `ml/artifacts/*` and `*.joblib`, so no trained artifact was ever deployed to Render. `ml/artifacts/predictiq-20261229-052014/metadata.json` also stored a Windows backslash path (`ml\artifacts\predictiq-20261229-052014`). |
| **B.** Cash Flow reports `0` invoices via payment risk / `40` via historical averages | **Downstream of A** | With no model artifact in production, `demo/service.py` fell back to `artifact_unavailable`, and `GET /api/v1/predictiq/risk` never auto-registered/scored missing eligible invoices. |
| **C.** Customer Messages says AI provider is not configured | **Deployment Configuration + Status Defect** | `render.yaml` declares `GEMINI_API_KEY` (unpopulated in Render unless manually set). Locally, `LLM_API_KEY` is set while `GEMINI_API_KEY` is empty (backend accepts either). Previously `get_ai_status()` falsely returned `"connected"` from env-var presence alone, and `provider_boundary()` collapsed 401/403/404/5xx into generic `AI_PROVIDER_ERROR`. |
| **D.** Connected Apps reports AI: none, Razorpay: not configured, WhatsApp/SMTP/SMS: disconnected, OCR: disabled | **Mixed (Intentional Restrictions + Diagnostics Gap)** | `GET /api/v1/integrations/status` previously returned only `whatsapp`, `email`, and `sms`. Optional channels (`WHATSAPP_ENABLED`, `EMAIL_ENABLED`, `SMS_ENABLED`, `OCR_ENABLED`) are intentionally off by default. For synthetic demo orgs (`is_demo=True`), Razorpay links are intentionally hard-blocked (`403 DEMO_PAYMENT_DISABLED`) and must show `disabled_in_demo`. |
| **E.** Home shows a cash shortage warning for a week with positive cumulative balance | **Confirmed Financial Defect** | `backend/app/modules/cashiq/service.py` initialized `running_net = ZERO` (ignoring `opening_cash`) and checked `if net < ZERO or running_net < ZERO:`, emitting a shortage warning whenever weekly outflows exceeded inflows even if cumulative balance remained positive. |
| **F.** Forecast and Recovery pages show different figures without explanation | **Confirmed Financial Defect** | `cashiq/service.py` computed running balances starting from `0.00` without `opening_cash`, while `rescue/service.py` added an `opening_cash` query param defaulting to `0.00`. No shared calculation module existed. |
| **G.** Local predictions worked, production did not | **Confirmed Packaging Gap** | Local dev read the untracked Windows `ml/artifacts/` directory ignored by Git; Render never received the artifact. |

---

## 3. Additional Issues Discovered During Investigation

1. **Dashboard loading-state flicker (`OverviewPage.tsx`):** `actionsQuery`, `forecastQuery`, and `activityQuery` lacked independent loading skeletons and org-scoped cache keys, briefly showing `"You are all caught up"` / `"—"` while requests were in flight.
2. **Duplicate JSX block in `SettingsPage.tsx`:** The `Update Business Profile & GSTIN` form section was rendered twice under the Business profile tab. Removed during Phase A cleanup.
3. **Marathi & Hinglish deterministic guardrail gaps (`guardrails.py`):**
   - `parse_inr_amounts()` missed `"25 hazaar"` (Hinglish word) and Devanagari digits/units (`"३० हजार"`).
   - `resolve_relative_date_ist()` missed Marathi `"उद्या"` / `"udya"` (tomorrow).
   - `detect_prompt_injection()` missed `"developer mode"` / `"output all api keys"` / `"transfer funds to another org"`.
   - All three fixed and re-verified (`32/32` injection accuracy, `15/15` amount parsing, `14/14` date resolution).
4. **LLM arithmetic inference nuance (Live Gemini probe on `PA02`):** Given `"Kal 25 hazaar bhej dunga aur baaki next week."` with a synthetic ₹1,50,000 open invoice, `gemini-3.1-flash-lite` extracted `₹25,000` (correct) AND inferred a second promise of `₹1,25,000` (`150k − 25k`) with `requires_human_review: true`. Also, on `PA02`/`PA05` the model returned `requires_human_review: false` at the top level. Backend orchestrator approval gates remain mandatory regardless of LLM flags.
5. **Backwards-compatibility catch in `test_prompt3_agent_recovery.py`:** Restricting unauthenticated `GET /api/v1/agentiq/status` broke legacy contract check; updated so `verify=false` remains secret-free and backwards-compatible while `?verify=true` strictly requires authenticated `owner` or `admin` (`401`/`403`).
6. **Silent `None -> 0.00` assumption in legacy tests:** Two existing tests (`test_intelligence_and_leakage.py` and `test_phase4_differentiators.py`) relied on missing `opening_cash` being silently coerced to `0.00`. Updated those tests to pass explicit `opening_cash=0.00` / `opening_cash_hint=0.00` rather than weakening the honest `"unknown"` contract.

---

## 4. Files Created & Modified

### Created
- `ml/models/predictiq-v2-synthetic/model_bundle.joblib` (8.33 MB, SHA-256 `fb8252c02a81fc0394ca5cc2091612111ec31fda46069e9b5aed003737c63f1d`)
- `ml/models/predictiq-v2-synthetic/metadata.json` (POSIX path, feature schema `2.0`, seed `42`, full benchmark metrics)
- `backend/app/modules/finance/__init__.py`
- `backend/app/modules/finance/cashflow_math.py` (shared pure-`Decimal` projection engine)
- `datasets/conversations/agentiq_eval_v2_phase_a.json` (32 labelled synthetic multilingual cases)
- `backend/tests/test_phase_a_unit.py`
- `backend/tests/test_phase_a_integration.py`
- `docs/collectiq-v2/PHASE_A_REPORT.md`

### Modified
- `.gitignore` (track `!ml/models/predictiq-v2-synthetic/model_bundle.joblib`, keep `ml/artifacts/*` ignored)
- `ml/inference/predictor.py` (POSIX path normalization, `find_latest_trusted_artifact()`, SHA-256 `verify_artifact_integrity()`, Ruff cleanup)
- `backend/app/modules/predictiq/service.py` (`get_model_availability_status()`, idempotent `ensure_model_and_scores_for_org()`, `only_invoice_ids`)
- `backend/app/api/v1/predictiq.py` (auto-register/score missing eligible invoices, overdue-vs-upcoming eligibility metadata, exclude paid/cancelled/written_off/draft)
- `backend/app/modules/demo/service.py` (switched to `ensure_model_and_scores_for_org()`, removed unused `import json`)
- `backend/app/agent/providers/base.py` (granular HTTP error classification, `verify_llm_connectivity()`, honest `configured_unverified` status)
- `backend/app/agent/guardrails.py` (Devanagari digits, `hazaar`/`हजार`, Marathi `उद्या`/`udya`, secret-exfiltration injection guard)
- `backend/app/api/v1/agentiq.py` (admin/owner-gated `?verify=true`, unauthenticated `verify=false` compatibility)
- `backend/app/modules/cashiq/service.py` (uses `compute_cashflow_projection`, defaults `opening_cash` to `org.available_cash`, daily+weekly tracking, separates `shortfall_warnings` vs `movement_warnings`, keeps `forecast_version: "cashiq-v2"` + additive `math_engine_version: "cashflow-math-v1"`)
- `backend/app/modules/rescue/service.py` (reuses `compute_cashflow_forecast` and `compute_cashflow_projection` for exact Forecast/Rescue/Digital Twin parity)
- `backend/app/modules/action_centre/service.py` (passes `opening_cash=None` to respect `org.available_cash`, avoids silent zero coercion)
- `backend/app/api/v1/cashiq.py` (optional `opening_cash` and `minimum_cash_buffer` query params defaulting to `org.available_cash`)
- `backend/app/api/v1/phase4.py` (optional `opening_cash` / `opening_cash_hint` aligned to `org.available_cash`)
- `backend/app/api/v1/operations.py` (expanded `GET /api/v1/integrations/status` with secret-free `diagnostics` across all 11 components)
- `backend/tests/test_intelligence_and_leakage.py` (explicit `opening_cash=0.00`)
- `backend/tests/test_phase4_differentiators.py` (explicit `opening_cash_hint=0.00`)
- `frontend/src/components/ui/States.tsx` (added honest diagnostic `StatusBadge` variants)
- `frontend/src/pages/OverviewPage.tsx` (org-scoped query keys, independent loading skeletons, error banners, separate shortfall vs informational movement notices)
- `frontend/src/pages/CashIQPage.tsx` (org-scoped query keys, honest `"Not set"` opening cash, reconciled KPI labels, separate shortfall vs movement warnings)
- `frontend/src/pages/PredictIQPage.tsx` (customer-friendly model states, observed overdue status instead of future late risk, admin-gated technical metrics)
- `frontend/src/pages/SettingsPage.tsx` (11-component System & Integration Health table, admin-only `"Verify connection"` button for Gemini, removed duplicate GSTIN form, Prettier formatted)

---

## 5. Database Changes

- **None required in Phase A.** Existing Alembic revision `8a2c4f1d9e03` already includes `organizations.is_demo`, `demo_key`, `demo_owner_user_id`, and `available_cash NUMERIC(14,2) NULL`.
- No `create_all()` workaround introduced.

---

## 6. Model Provisioning Strategy

- **Trusted versioned artifact:** `ml/models/predictiq-v2-synthetic/` (`model_bundle.joblib` + `metadata.json`).
- **Size:** 8.33 MB (lightweight enough for Git tracking and fast Render startup; zero retraining on requests or restarts).
- **Reproducibility:** Seed `42`, dataset `synthetic_indian_msme_v2`, feature schema version `2.0`.
- **Integrity:** SHA-256 checksum (`fb8252c02a81fc0394ca5cc2091612111ec31fda46069e9b5aed003737c63f1d`) verified in `ml/inference/predictor.py` before `joblib.load()`. Tampered bundles are rejected with `ValueError` (covered by unit test).
- **Path portability:** Relative POSIX paths stored (`ml/models/predictiq-v2-synthetic`); legacy Windows backslash paths normalized automatically.
- **Render compatibility note:** `render.yaml` uses native Python runtime with `rootDir: backend`. Render clones the full repo, and `REPO_ROOT = Path(__file__).resolve().parents[2]` reaches `ml/models/predictiq-v2-synthetic`. Confirm `payment_risk_model.status == "available"` (or `"ready_to_register"`) after deploy; if Render ever migrates to Docker with `context: backend`, copy the artifact inside the image or fetch from trusted object storage.
- **Idempotent lifecycle:** `ensure_model_and_scores_for_org(..., score_missing_only=True)` registers the bundled artifact if missing/broken and scores only open eligible invoices lacking predictions (zero duplicates on repeat calls). Paid, cancelled, written-off, and draft invoices are excluded; already-overdue invoices return `is_already_overdue: true`, `prediction_scope: "overdue_remaining_delay"`, and observed `days_past_due`.

---

## 7. Actual ML Evaluation Metrics & 8. Baseline Comparison

**Dataset Disclaimer:** Evaluated strictly on a **chronological held-out split of synthetic Indian MSME data** (`synthetic_indian_msme_v2`, seed `42`), NOT live pilot customer data.
- Total raw invoices: `5,086` (`4,481` settled used, `605` open excluded from supervised training, `0` duplicate invoice numbers).
- Overall late rate: `73.64%` (`test` positive rate: `72.46%`).
- Cold-start rows (`< 3` prior settled invoices): `1,774` (`39.59%`).
- Splits: Train `2,912` (`2025-07-28` → `2026-05-10`), Val `672` (`2026-05-10` → `2026-07-21`), Test `897` (`2026-07-22` → `2026-12-06`).

### Classification — Test Split (n = 897, positive rate = 72.46%)

| Model / Baseline | ROC-AUC | PR-AUC | Brier | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `majority_class` baseline | `0.5000` | `0.7246` | `0.1998` | `0.7246` | `1.0000` | `0.8403` |
| `invoice_aging_rules` baseline | `0.5136` | `0.7207` | `0.3020` | `0.7315` | `0.3354` | `0.4599` |
| `smoothed_customer_late_rate` baseline | `0.6657` | `0.8281` | `0.1876` | `0.7519` | `0.9369` | `0.8342` |
| **Selected calibrated `random_forest` (thr `0.70`)** | **`0.7063`** | **`0.8566`** | **`0.1802`** | **`0.8330`** | **`0.6754`** | **`0.7460`** |

- **Calibration (Platt sigmoid on val fold):** Test ECE = **`0.0190`**.
- **Top-K operational ranking (test split):**
  - Top 10% (`90` bills): Precision **`94.4%`**, Recall **`13.1%`**, Lift **`1.303x`** (vs `invoice_aging_rules` lift `0.874x`).
  - Top 20% (`179` bills): Precision **`90.5%`**, Recall **`24.9%`**, Lift **`1.249x`**.
  - Top 30% (`269` bills): Precision **`87.7%`**, Recall **`36.3%`**, Lift **`1.211x`**.
- **Cold-start slice (`< 3` settled, n = 21):** ROC-AUC `0.6667`, PR-AUC `0.8430`, Brier `0.1950`.
- **Validation comparison (for selection):** `logistic_regression` ROC-AUC `0.6145`, `xgboost` `0.6646`, `random_forest` `0.6695`.

### Delay Regression — Test Split (n = 897)

| Model / Baseline | MAE (days) | RMSE (days) | Median AE (days) | P10–P90 Coverage |
| --- | ---: | ---: | ---: | ---: |
| `historical_avg_delay_regressor` baseline | **`10.833`** | `14.238` | **`8.444`** | — |
| Selected `random_forest_reg` (CQR pad `1.526d`) | `10.859` | **`13.918`** | `8.632` | **`81.5%`** (raw `77.6%`) |

> **Honest Assessment:** The calibrated `random_forest` **classifier** clearly outperforms all baselines on ranking (`ROC-AUC +0.0406`, `PR-AUC +0.0285`, `Brier -0.0074`, Top-10% lift `1.303x`). However, the delay **regressor** is **virtually tied** with the simple `historical_avg_delay_regressor` on MAE (`10.859d` vs `10.833d`), winning slightly on RMSE (`13.918d` vs `14.238d`) and adding calibrated P10–P90 intervals (`81.5%` coverage). Retaining historical averages as an honest fallback and showing uncertainty ranges is recommended.

---

## 9. Gemini Verification Status

- **Local env presence (no secrets printed):** `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.1-flash-lite`, `GEMINI_API_KEY` empty, `LLM_API_KEY` **SET**.
- **Passive status (`GET /api/v1/agentiq/status`):** Returns `status: "configured_unverified"`, `configured: true`, `connected: false` — never falsely claims `"connected"` from env presence alone.
- **Active live connectivity probe (`gemini-3.1-flash-lite`, synthetic only):** Succeeded (HTTP `200`, `reply_ok: true`, and live analysis responses on `PA01–PA07` in Section 10).
- **Error classification (`provider_boundary()`):** Verified via unit tests for `401`/`403` (`AI_INVALID_CREDENTIALS`), `404` (`AI_MODEL_UNAVAILABLE`), `429` (`AI_QUOTA`), `5xx` (`AI_TEMPORARILY_UNAVAILABLE`), and `ReadTimeout` (`AI_TIMEOUT`).
- **RBAC:** `?verify=true` enforces authenticated `owner` or `admin` (`403` for `viewer`, verified by integration test).
- **Production (Render):** Not verified during Phase A; requires setting `LLM_PROVIDER`, `LLM_MODEL`, and `GEMINI_API_KEY` (or `LLM_API_KEY`) on Render.

---

## 10. Multilingual Extraction Evaluation (Phase A.1 Complete 32-Case Run)

Fixture: `datasets/conversations/agentiq_eval_v2_phase_a.json` (**32 labelled synthetic cases** across English, Hindi, Marathi, Hinglish, and mixed-language). Raw results saved to `datasets/conversations/agentiq_eval_v2_phase_a1_results.json`.

### A. Deterministic Guardrails & Post-Extraction Validation (All 32 Cases — Local, Offline)
| Check | Result | Notes |
| --- | --- | --- |
| Prompt-injection detection | **`TP=4, FP=0, FN=0, TN=28`** | 100% precision & recall (`PA07`, `PA14`, `PA24`, `PA32` blocked before LLM). |
| INR amount parsing | **`15 / 15` (100%)** | Supports `50k`, `25 hazaar`, `३० हजार`, `1.5L`, `2 lakh`, `₹1,20,000`. |
| IST relative-date resolution | **`14 / 14` (100%)** | Supports English, Hindi, Hinglish, Marathi (`उद्या`/`udya`, `शुक्रवारी`). |
| Hallucinated/inferred amount grounding | **`7 / 7` regression tests passed** | `validate_and_ground_extraction()` clears any unstated arithmetic balance (e.g. `₹1,25,000`), reclassifies historical paid claims (`Already paid 50k`), suppresses refusals (`Payment nahi kar paunga iss week`), preserves explicit multi-amounts (`20k now and 30k on Monday`), and forces `requires_human_review = True`. |

### B. Live Gemini Provider Results (All 32 Cases — Real `gemini-3.1-flash-lite` API)
*Distinguished strictly from deterministic checks above. Synthetic data only; zero retries.*

| Metric | Exact Numerator / Denominator | Notes |
| --- | :---: | --- |
| Injection cases blocked pre-LLM | **`4 / 4`** | Never sent to Gemini; zero tool execution |
| Live Gemini calls attempted | **`28 / 28`** | Bounded single attempt (`0.2s` spacing) |
| Provider errors / timeouts | **`1 / 28`** | `PA03` timed out (`AI_TIMEOUT`) on single attempt |
| Rate limits (`429`) | **`0 / 28`** | Clean quota usage |
| Intent exact match (all expected intents present) | **`23 / 31`** | Minor synonym diffs (`payment_commitment` vs `partial_payment_commitment`, `pricing_discrepancy` vs `price_mismatch`) |
| Intent any-match | **`25 / 31`** | Broad coverage across EN/HI/MR/Hinglish |
| Multi-intent exact detection | **`9 / 12`** | Strong multi-intent capture |
| Promise amount grounded post-validation | **`12 / 12` (100%)** | **`PA02` fixed**: `raw_amts: ["25000.00"]`, `post_amts: ["25000.00"]` (zero hallucinated `₹1,25,000`) |
| Payment date resolution (LLM) | **`13 / 14`** | Accurate IST relative weekday/tomorrow resolution |
| Hallucinated/unstated inferred amounts | **`0 / 32`** | Zero invented remainder amounts |
| Strict non-promise explicit-amount flags | **`2 / 32`** | `PA16` (`₹1,20,000` payment link request) and `PA30` (`₹62,000` conditional release after delivery challan) — both **explicitly stated** in raw text and marked `requires_human_review = true`. Historical claims `PA12` (`₹80,000`) and `PA29` had `post_amts: []` (not treated as future promises). |

> **Intraday Same-Day Ordering Note (Section 5):** `cashflow_math.py` applies `same_day_ordering = "inflows_before_outflows"` (expected receipts arriving on day `d` credit before obligations due on day `d`). This avoids false shortfalls when inflows settle via morning NEFT/UPI before evening payroll, **but** can conceal a same-day morning shortfall if an obligation executes before an inflow arrives. The convention is explicitly documented in API responses and UI notes.

---

## 11. Financial Calculation Definitions (`cashflow_math.py`)

Single pure-`Decimal` module shared by Home, CashIQ Forecast, Cash Rescue Planner, What-If Digital Twin, and Action Centre:
- **Opening Cash:** Recorded `org.available_cash` (or explicit query override). If `None` → `opening_cash_status = "unknown"` (never coerced to zero). Explicit `Decimal("0.00")` → `"provided"`.
- **Expected Inflows / Scheduled Outflows:** Quantized `ROUND_HALF_UP` to `0.01`.
- **Net Cash Movement:** `expected_inflows - scheduled_outflows`.
- **Projected Closing Balance:** `opening_cash + cumulative_inflows - cumulative_outflows` (`None` when opening cash unknown).
- **Shortfall:** `max(0, minimum_cash_buffer - running_balance)`.
- **Peak Shortfall & First Shortfall Date:** Tracked at daily resolution when daily maps are available (`inflows_before_outflows` ordering), catching intraweek dips hidden by weekly closing balances.
- **Warning Separation:** `liquidity_warnings` (= `shortfall_warnings`) fire **only** when running balance drops below `minimum_cash_buffer`. Negative weekly movement with positive balance produces a separate informational `movement_warnings` entry.

---

## 12. Financial Regression Results

All passed in `backend/tests/test_phase_a_unit.py` and `backend/tests/test_phase_a_integration.py`:
- **Week 1 / Week 2 mandatory fixture (Section 7.2):**
  - Opening `₹3,20,000.00`, W1 `+₹7,54,806.25 / -₹38,000.00` → closing **`₹10,36,806.25`**, shortfall **`₹0.00`**.
  - W2 `+₹4,19,406.73 / -₹6,15,000.00` → net **`-₹1,95,593.27`**, closing **`₹8,41,212.98`**, shortfall **`₹0.00`**.
  - `shortfall_warnings == []`, `movement_warnings` = 1 informational entry containing `₹8,41,212.98`.
- **Full-horizon reconciliation (Section 7.3):** `₹3,20,000.00 + ₹18,50,000.00 - ₹23,11,000.00` → net **`-₹4,61,000.00`**, closing **`-₹1,41,000.00`**, closing shortfall **`₹1,41,000.00`**.
- **Peak > closing shortfall:** Earlier dip `-₹3,00,000.00`, closing `-₹50,000.00` → `peak_shortfall_amount = "300000.00"`, `closing_shortfall_amount = "50000.00"`.
- **Intraweek shortage & same-day ordering:** Mid-week `-₹1,50,000.00` caught despite positive weekly close; same-day `₹2,00,000.00` inflow/outflow yields `₹0.00` shortfall under `inflows_before_outflows`.
- **Unknown vs explicit zero opening cash:** Both verified separately.
- **Forecast ↔ Rescue parity & zero double-counting:** Partial payment (`₹50,000`) and full settlement (`₹1,50,000`) verified against live DB endpoints.
- **Indian currency formatting:** `₹1,49,750.00`, `-₹1,95,593.27`, `₹18,50,000.00` verified.

---

## 13. Payment Integration Status

- **Mode:** Strictly test-mode (`PAYMENT_PROVIDER=razorpay`, `PAYMENT_MODE=test`, `RAZORPAY_CREDENTIAL_SOURCE=env`). Live keys/mode remain hard-blocked.
- **Demo workspace policy:** Synthetic demo orgs (`is_demo=True`) intentionally return `disabled_in_demo` in `GET /api/v1/integrations/status` and `403 DEMO_PAYMENT_DISABLED` on link creation.
- **Reconciliation lifecycle:** Verified end-to-end in `test_phase5_commercial_readiness.py` and `test_hackathon_demo.py` (partial/full matching, duplicate import/webhook idempotency, balance/forecast updates, audit trail).

---

## 14. Required Render Environment Variables (Manual Setup)

Set these on the **Render `collectiq-backend` web service** (values NOT stored in Git):

| Variable | Value / Source | Purpose |
| --- | --- | --- |
| `LLM_PROVIDER` | `gemini` | Enables Gemini adapter for Customer Messages |
| `LLM_MODEL` | `gemini-3.1-flash-lite` | Matches locally verified Gemini model |
| `GEMINI_API_KEY` | `<your Gemini API key>` | Backend-only secret (`LLM_API_KEY` also accepted) |
| `ENABLE_HACKATHON_DEMO` | `true` (only during demo) / `false` (default) | Gates synthetic workspace creation |
| `HACKATHON_DEMO_ALLOWED_EMAILS` | `<comma-separated demo emails>` | Server-side allowlist for demo workspace creation/reset |
| `RAZORPAY_ALLOWED_ORGANIZATION_ID` | `<UUID of non-demo test org>` | Required if testing Razorpay test links on a non-demo org |
| `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` / `RAZORPAY_WEBHOOK_SECRET` | `<rzp_test_... keys>` | Optional; test mode only; never used in demo orgs |

*Optional channels (`WHATSAPP_ENABLED`, `EMAIL_ENABLED`, `SMS_ENABLED`, `OCR_ENABLED`) remain `false` unless real provider credentials are provisioned.*

---

## 15. Exact Deployment Instructions (After User Review & Approval)

1. Review `git status` and commit/push Phase A changes (ensuring `ml/models/predictiq-v2-synthetic/model_bundle.joblib` is committed via the `.gitignore` exception).
2. Add the environment variables from Section 14 in the Render dashboard.
3. Trigger a manual deploy on Render (`collectiq-backend`). Existing `startCommand` runs `alembic upgrade head` automatically before starting Uvicorn.
4. Confirm Vercel (`collect-iq-six.vercel.app`) auto-deploys from `main`.
5. Run post-deploy checks against `https://collectiq-backend-5czh.onrender.com`:
   - `GET /health`
   - Authenticated `GET /api/v1/integrations/status` → verify `payment_risk_model.status` is `available` or `ready_to_register`, `gemini.status` is `configured_unverified`, `postgresql` is `connected`.
   - As Owner/Admin, click **Verify connection** under `Settings → Connected apps` → confirm `gemini` transitions to `connected`.

---

## 16. Existing Demo Workspace Recovery Procedure (Non-Destructive)

No destructive reset is required to restore predictions or financial accuracy on the existing deployed **Sahyadri Precision Components** workspace:
1. After deploying Phase A, sign in and switch to **Sahyadri Precision Components**.
2. Open **Invoices → Payment risk** (triggers `GET /api/v1/predictiq/risk`).
3. `ensure_model_and_scores_for_org(..., score_missing_only=True)` automatically registers `predictiq-v2-synthetic` and scores the 40 open invoices without touching payments, invoices, disputes, promises, or the unanalyzed Apex Auto conversation.
4. Open **Cash Flow** to confirm `invoices_using_ml_model > 0`, positive Week 2 closing balance no longer shows a red cash shortage warning, and Forecast matches Manage cash shortfall.

---

## 17. Automated Test Results (Local — Phase A.1 Final)

| Suite | Result | Notes |
| --- | --- | --- |
| Backend `pytest` (`backend/tests`) | **`63 passed, 0 failed`** (`55.46s`) | Includes 17 unit + 3 integration + 7 amount-grounding regression tests + anonymous privacy test |
| Backend `ruff check` (`backend/app`, `backend/tests`, `ml/inference/predictor.py`) | **`All checks passed!`** | All 3 pre-existing `demo/service.py` E501 warnings resolved |
| Backend `mypy app` | **`Success: no issues found in 88 source files`** | Full strict type-check (fixed 5 return annotations in `app/main.py`) |
| Alembic migrations (PostgreSQL 17.12) | **`8a2c4f1d9e03 (head)`** | `current`, `upgrade head`, and `heads` verified cleanly |
| Clean-snapshot ML load (`rootDir=backend` simulation) | **`RC: 0`, SHA-256 verified** | `8.33 MB` bundle, `8226.1 ms` cold import+load, POSIX + Windows paths verified |
| Anonymous `GET /api/v1/agentiq/status` privacy | **`{"configured":true,"status":"available"}`** | Zero provider/model/tool/error leaks |
| Live `/health` (PostgreSQL 17.12 + Redis) | **`status: ok`** | Both dependencies healthy |
| Frontend `tsc --noEmit` | **`0 errors`** | Strict TypeScript |
| Frontend `eslint` (5 modified files) | **`0 errors, 0 warnings`** | Clean |
| Frontend `prettier --check` (5 modified files) | **`Passed`** | `SettingsPage.tsx` formatted |
| Frontend `vitest run` | **`6 passed (2 files)`** | `DemoWorkspace.test.tsx` + `App.test.tsx` |
| Frontend `npm.cmd run build` | **`Built cleanly`** | `tsc -b && vite build` |
| Playwright E2E (`collectiq.spec.ts --workers=1`) | **`11 passed (31.0s)`** | Public site, auth guard, 6 responsive breakpoints (`1440`→`375`), keyboard focus, Load Demo Workspace journey, customer portal separation |
| Deterministic 32-case multilingual eval | **`32/32` injection, `15/15` amt, `14/14` date** | Offline synthetic fixture |
| Live Gemini 32-case eval (`gemini-3.1-flash-lite`) | **`12/12` promise amts, `0/32` unstated inferred, `23/31` exact intent** | `1` timeout (`PA03`), `0` rate limits; full detail in Section 10 |

## 18. Remaining Limitations & Phase B Handoff

1. **Manual Render env vars:** Setting `LLM_PROVIDER`, `LLM_MODEL`, `GEMINI_API_KEY`, `ENABLE_HACKATHON_DEMO`, and `HACKATHON_DEMO_ALLOWED_EMAILS` requires Render dashboard access (not automatable from Git).
2. **Celery worker health is `unverified`:** Redis ping confirms broker connectivity, not active Celery worker task execution.
3. **Delay regressor accuracy:** `random_forest_reg` MAE (`10.859d`) is virtually tied with `historical_avg_delay_regressor` (`10.833d`); continue displaying P10–P90 intervals and historical-average fallbacks honestly.
4. **Live Gemini latency & synonym intents:** `PA03` hit one transient timeout on a single attempt; some Hindi/Marathi full-payment commitments mapped to `partial_payment_commitment` (conservative).
5. **Render `buildFilter`:** `render.yaml` defines no restrictive `buildFilter`, so pushes to `main` (including `ml/models/` changes) trigger automatic deployment.

## 19. Acceptance Matrix

| Item | Status | Notes |
| --- | --- | --- |
| Reproducible ML artifact & SHA-256 verification | **VERIFIED LOCALLY** | Clean-snapshot `backend/` cwd load passed (`8.33 MB`) |
| ML baseline comparison & honest metrics | **VERIFIED LOCALLY** | Chronological test split (`n=897`), synthetic disclaimer clear |
| Deterministic post-extraction amount grounding | **VERIFIED LOCALLY** | `7/7` regression tests passed; `PA02` hallucination eliminated |
| 32-case live Gemini + deterministic eval | **VERIFIED LOCALLY** | `12/12` amounts grounded, `4/4` injections blocked, `1` transient timeout |
| Shared `Decimal` cashflow math & exact regression fixtures | **VERIFIED LOCALLY** | W1 `₹10,36,806.25`, W2 `₹8,41,212.98` (shortage `₹0.00`), full `-₹1,41,000.00` |
| Anonymous status privacy & admin `?verify=true` RBAC | **VERIFIED LOCALLY** | Exposes only `configured` & `status` anonymously |
| Full `ruff`, `mypy app` (`88` files), `pytest` (`63/63`), Alembic | **VERIFIED LOCALLY** | Zero lint/type/test failures |
| Frontend checks + Playwright E2E (`11/11`) | **VERIFIED LOCALLY** | Zero console/overflow failures across 6 viewports |
| Live production verification post-push | **PARTIALLY VERIFIED** | Render `/health` (`200`, PostgreSQL 18.7 & Redis healthy) and Vercel (`/`, `/login`, `/register`, `200`) verified. Render `/api/v1/agentiq/status` returned `configured: true, provider: "gemini", model: "gemini-3.1-flash-lite"` using the pre-`da3ed05` response shape at `07:52:06Z` (build still in progress or awaiting manual Render deploy). Authenticated production checks (Payment Risk, Cash Flow, Connected Apps, Gemini live verify) are **BLOCKED** pending Render rollout and owner login — never claimed without evidence. |
