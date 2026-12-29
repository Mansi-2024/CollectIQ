# Product Requirements Document (PRD)

> **Status Legend:** `Implemented` | `Configured` | `Planned` | `Future integration`

## 1. Product Overview

- **Name:** CollectIQ
- **Tagline:** *Don't Chase Payments. Predict Them.*
- **Category:** AI-powered Predictive Receivables Intelligence & Smart Collections Platform.
- **Product Type:** Responsive web application with embedded ML and controlled AI agents (not a standalone chatbot and not a native mobile app).
- **Phase 1 Status:** `Configured` (engineering foundation only; business features are `Planned`).

## 2. Official Problem Statement

> MSMEs lose working capital to invoices that are paid late. Build a solution that predicts which customers are likely to pay late, automates follow-ups, and offers convenient digital payment options, so that businesses shorten their cash cycle.

## 3. Target Users

| Persona | Profile | Primary Pain |
| :--- | :--- | :--- |
| Small Manufacturer Owner | ₹2Cr–₹50Cr turnover, 30–60 day credit terms | Working capital trapped in overdue bills; awkward manual chasing |
| Wholesaler / Distributor | High invoice volume across repeat dealers | Hidden payment drift; partial payments tracked in Tally/Excel/WhatsApp |
| B2B Supplier / Accounts Lead | 1–3 person finance team | Manual reconciliation, missed promises-to-pay, unresolved disputes stalling payments |

## 4. Five Product Engines (`Planned`)

1. **PredictIQ** — Late-payment risk classification, expected delay-days regression, calibrated probabilities, and explainable top risk drivers per invoice.
2. **CustomerIQ** — Historical payment behaviour profiles, reliability indicators, and statistical drift detection for repeat customers.
3. **AgentIQ** — Context-aware collections agent with Hinglish, Hindi, and English message understanding, multi-intent extraction, commitment/dispute drafting, and human-approval-gated follow-up workflows.
4. **RecoverIQ** — Convenient digital payment options (UPI/link references), reminder scheduling, partial-payment reconciliation, and UTR/reference tracking.
5. **CashIQ** — Probability-weighted expected cash inflow forecasting and working-capital liquidity insights.

## 5. Seven Primary Features (`Planned`)

1. **Receivables Command Center** — Open receivables, aging buckets, overdue exposure, at-risk invoices, pending approvals, and cash-flow snapshot.
2. **Smart Accounting & Document Ingestion** — Tally/Zoho/generic CSV & XLSX import with auto column mapping, validation preview, digital PDF parsing, and optional OCR fallback.
3. **Invoice & Customer Ledger** — Multi-tenant customers, invoices, partial payments, allocations, credit terms, GST/TDS fields, and audit trail.
4. **Predictive Risk & Drift Intelligence** — PredictIQ invoice risk scores + CustomerIQ payment behaviour drift alerts with explicit cold-start indicators.
5. **Communication Intelligence (Hinglish/Hindi/English)** — Import WhatsApp-style, SMS, and email conversations; extract multiple intents, amounts, dates, commitments, and disputes.
6. **Human-Approved Collections Workflows** — Policy-aware reminder drafting, approval queue, quiet hours, dispute-pause rules, and agent execution audit log.
7. **Payment Recovery & Cash Forecasting** — Reconciliation workflows, payment-link abstraction (`Future integration` for live PSPs), and CashIQ inflow projections.

## 6. MVP Boundaries

### In Scope (Prompts 2–3)
- Multi-tenant authentication & organization workspace.
- Core receivables ledger with strict `Decimal` accounting and partial allocations.
- CSV/XLSX import + digital PDF parser + optional Tesseract OCR fallback.
- Seeded synthetic Indian MSME dataset + license-verified public benchmark evaluation.
- Trained PredictIQ, CustomerIQ, and CashIQ engines with temporal validation.
- Controlled AgentIQ workflows with Hinglish/Hindi/English parsing and human approval queue.
- Simulated/sandbox digital payment option workflow clearly marked as non-live.

### Out of Scope / `Future integration`
- Live official WhatsApp Business API messaging.
- Live payment gateway settlement (Razorpay/Cashfree/UPI Autopay production keys).
- Direct bidirectional TallyPrime/Zoho Books live sync agents.
- Native iOS/Android mobile apps.
- Autonomous unapproved outbound customer chasing.
