# CollectIQ 2.0 — User Guide

## Quick Navigation
- **Overview (`/`):** Live AR total, overdue exposure, 12-week expected receipts, cash-shortfall warnings, aging table, and actionable queue strip.
- **Action Centre (`/collections`):** Unified, deduplicated queue aggregating Disputes (suppresses contradictory reminders), Approvals, Broken Promises, Open Tasks (with **Done** button), CustomerIQ drift, PredictIQ high-risk bills, and CashIQ shortfalls.
- **Data Imports (`/imports`):** 6-step TallyPrime / Zoho Books / Generic CSV/XLSX / Digital PDF wizard. Download documented sample CSV templates directly at the bottom of the page.
- **Reconciliation (`/reconciliation`):** Upload CSV/XLSX bank statements (zero net-banking passwords required). Review suggested invoice matches with evidence and uncertainty notes; confirm valid credits to post idempotently.
- **PredictIQ (`/predictiq`):** Ranked risk queue, calibrated probabilities, Top-K lift table, and model-grounded feature drivers in each invoice drawer.
- **CustomerIQ (`/customeriq`):** Earlier-vs-recent delay drift alerts, Beta-smoothed Promise Reliability, dispute counts, and AR concentration.
- **AgentIQ (`/agentiq`):** Import WhatsApp/SMS/email text, analyze multilingual promises & disputes (when an LLM key is configured), inspect prompt-injection flags, and query grounded account context.
- **Approvals (`/approvals`), Promises (`/promises`), Disputes (`/disputes`):** Operational inboxes with audit trails, SHA-256 payload inspection, and automatic reminder pause on active disputes.
- **RecoverIQ (`/recoveriq`):** Read-only Razorpay Test connection status, payment link creation/cancellation, and webhook reconciliation queue.
- **CashIQ (`/cashiq`):** Three tabs — **Forecast & Obligations**, **Cash Rescue Planner** (obligation-aware action ranking + idempotent approval), and **What-If Digital Twin** (isolated simulations & saved snapshots).
- **MSME Protection (`/msme-protection`):** Strict MSMED Act, 2006 eligibility checklist, statutory deadline screening (`invoice_date` proxy flagged honestly), Section 16 compound-interest calculator (user-supplied RBI Bank Rate), CSV/JSON evidence export, and official portal links.
- **Buyer Portal (`/portal/:token`):** Shareable expiring, revocable link issued from **Settings → Buyer Portal**. Shows a buyer only their own invoices, payment links, statement CSV, and forms for promises, disputes, and clarifications (zero AI risk scores).
- **Settings (`/settings`):** Organization profile, DPDP JSON export, 10-step Onboarding checklist, Collection Policy, Automation Emergency Pause, Buyer Portal tokens, Integrations health, and Usage/Plan hypotheses.
