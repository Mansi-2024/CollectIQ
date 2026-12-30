# CollectIQ — Feature Acceptance Matrix (Phase C)

| Module / Capability | Status | Evidence & Notes |
| --- | --- | --- |
| Public homepage, outcomes, preview, Privacy & Terms | **VERIFIED LOCALLY** | `collectiq.spec.ts` (11/11), `App.test.tsx`; production HTTP 200 |
| Auth: register, login, logout, session restore, expiry | **VERIFIED LOCALLY** | `App.test.tsx`, `test_phase1.py`, Playwright E2E |
| Workspace switching & multi-tenant isolation | **VERIFIED LOCALLY** | Cross-tenant `404` verified across invoices, payments, goals, obligations, tasks, portal |
| Home dashboard: 4 KPIs, priorities, quick actions, chart, activity | **VERIFIED LOCALLY** | Org-scoped query keys, independent skeletons, `"Plan a collection goal"` CTA |
| Invoices: CRUD, partial payment, overdue filtering, credit notes | **VERIFIED LOCALLY** | `test_api_integration.py`, `test_phase_c_qa.py`, `test_receivables_domain.py` |
| Payment Risk: auto-init (`POST /predictiq/initialize`), overdue separation | **VERIFIED LOCALLY** | Clean snapshot `8.33 MB` SHA-256 bundle; `40` scored on Sahyadri 500-invoice org |
| Data Import: Tally CSV, Zoho XLSX, payments CSV, digital PDF | **VERIFIED LOCALLY** | Duplicate SHA-256 detection, row errors, post-commit prediction init |
| Scanned PDF OCR (Tesseract) | **CONFIGURATION DEPENDENT** | Graceful `needs_ocr` fallback when `OCR_ENABLED=false` |
| Customers & Payment Behaviour drift alerts | **VERIFIED LOCALLY** | `test_intelligence_and_leakage.py` |
| Customer Messages: Hinglish/Hindi/Marathi/English extraction | **VERIFIED LOCALLY** | 32-case + 10-case held-out live Gemini eval (`0` hallucinations, `100%` human review) |
| Prompt-injection guardrails & approval gates | **VERIFIED LOCALLY** | `TP=4 FP=0 FN=0 TN=28` (32-case) + `1/1` (held-out); SHA-256 payload integrity |
| Payment Promises, Broken Promises, Disputes & Reminder Pause | **VERIFIED LOCALLY** | Invoice-scoped pause verified; promises never reduce outstanding balance |
| Received Payments, Allocations, Idempotency & Reversal | **VERIFIED LOCALLY** | `Idempotency-Key` header + `pg_advisory_xact_lock`, SQL aggregate cross-check |
| Razorpay Payment Links & Signed Webhooks (test mode) | **CONFIGURATION DEPENDENT** | Live mode hard-blocked; **disabled in demo** (`403 DEMO_PAYMENT_DISABLED`) |
| Bank Reconciliation (preview, confirm, duplicate protection) | **VERIFIED LOCALLY** | `test_phase5_commercial_readiness.py` |
| Cash Flow Forecast (Conservative/Base/Optimistic) & Expenses | **VERIFIED LOCALLY** | Pure `Decimal` `cashflow_math.py`, daily actionable deadlines, `inflows_before_outflows` |
| What-If Analysis (isolated simulation sandbox) | **VERIFIED LOCALLY** | `test_phase4_differentiators.py`; never mutates ledger rows |
| **Goal-Based Collection Planner** (create, 4 strategies, compare, approve, replan, progress, cancel) | **VERIFIED LOCALLY** | `test_phase_b_planner.py`, `test_phase_c_qa.py`, `CollectionPlanner.test.tsx`, Alembic `9c4f2a7b1d05` |
| Reports & MSME Payment Rights (MMSEMD Sec 15/16) | **VERIFIED LOCALLY** | `test_phase4_differentiators.py` |
| External Customer Portal (token expiry, revocation, separation) | **VERIFIED LOCALLY** | `test_phase5_commercial_readiness.py`, Playwright E2E |
| Connected Apps diagnostics (11 components, privacy-safe) | **VERIFIED LOCALLY** | Anonymous `/agentiq/status` returns minimal `{"configured", "status"}` only |
| Celery background worker live execution | **BLOCKED / UNVERIFIED** | Redis ping healthy; separate worker execution not verified by ping |
| WhatsApp / SMTP / SMS live outbound delivery | **CONFIGURATION DEPENDENT** | Intentionally disabled by default & blocked in synthetic demo orgs |
| Demo Workspace (`Sahyadri Precision Components`) & Reset | **VERIFIED LOCALLY** | `50` customers, `500` invoices, `496` payments, `₹18.5L` AR, `₹7.8L` overdue, `₹3.2L` cash |
| Full production post-deploy verification | **PENDING** | Executed after Phase B+C push to `main` |
