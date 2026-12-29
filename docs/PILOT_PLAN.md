# CollectIQ 2.0 — Real-Business Pilot Plan

**Status:** Ready for controlled pilot preparation (NOT live unattended production)  
**Target:** 3–5 consenting Indian MSMEs (small manufacturers, wholesalers, distributors, B2B suppliers)

## 1. Target Customer Profile
- Monthly B2B invoice volume: 50–1,000 invoices.
- Primary accounting system: TallyPrime or Zoho Books (CSV/XLSX export access).
- Open receivables pain point: delayed collections impacting monthly payroll, rent, or supplier schedules.
- Internal owner willing to review recommendations weekly and approve external actions manually.

## 2. Onboarding & Historical Data Requirements
- 6–12 months of historical invoices **with actual payment settlement dates** (separate invoice & receipt exports supported).
- At least 3 settled invoices per repeat buyer for PredictIQ/CustomerIQ historical profiling (`<3` bills explicitly flagged `insufficient_history`).
- Optional: upcoming fixed obligations (payroll, rent, EMIs, supplier payables) for CashIQ & Cash Rescue.
- Real pilot exports are pseudonymized through `ml/training/prepare_real_data.py` (drops GSTIN, PAN, email, phone, address, names; salted HMAC-SHA256 IDs) before any ML retraining.

## 3. Data Protection Procedures (DPDP Act, 2023 Alignment)
- Written consent obtained before uploading historical exports or customer message threads.
- Strict per-tenant isolation (`organization_id` on every table/query).
- No real customer messages dispatched automatically; all approvals gated by humans.
- Account data portability export available to Owners/Admins (`GET /api/v1/organization/export`).
- Deletion/retention requests handled manually with documented audit trail until automated retention purge jobs are scheduled in production.

## 4. Pilot Duration & Baseline Measurement
- **Duration:** 6–8 weeks per cohort.
- **Week 0 (Baseline):** Record historical DSO, overdue share (`>30d`/`>60d`), weekly hours spent chasing payments, baseline promise fulfillment, and 8-week cash forecast error (vs. naive due date).
- **Weeks 1–8 (Assisted Mode):** Weekly Tally/bank statement CSV uploads, Action Centre triage, Cash Rescue planning, and buyer self-service portal tests with sandbox/approved links only.
- **Weekly Check-in:** Log friction, false-positive rankings, UX confusion, and incident reports via `Settings -> Usage & Plans -> Pilot Support & Feedback`.

## 5. Evaluation Metrics & Success Criteria
Track observed metrics honestly (do **not** claim causal improvement without a matched baseline or before/after design):
- Days Sales Outstanding (DSO) trend.
- Overdue receivables percentage.
- Weekly collection workload (minutes per buyer/week).
- Promise fulfillment rate (Beta-smoothed).
- Out-of-sample weekly forecast WAPE vs. baseline.
- Bank reconciliation match acceptance rate & duplicate prevention.
- Portal adoption (share of buyers viewing statement / submitting commitments online).
- **Willingness to pay:** Test unvalidated hypotheses (`Starter ₹499/mo`, `Growth ₹1,499/mo`, `Business ₹3,999/mo`) in structured exit interviews — **never charge during pilot**.

## 6. Incident Reporting & Rollback
- Emergency pause switch: `Settings -> Automation -> Pause All Automation` (halts review tasks immediately).
- Portal link compromise: instant revocation under `Settings -> Buyer Portal -> Revoke`.
- Model degradation: roll back via `POST /api/v1/predictiq/models/{version_tag}/activate`.
