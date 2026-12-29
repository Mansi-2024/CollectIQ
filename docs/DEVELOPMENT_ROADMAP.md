# CollectIQ Development Roadmap

> **Status Legend:** `Implemented` | `Configured` | `Planned` | `Future integration`

## 1. Four-Prompt Plan

| Prompt | Scope | Status |
| :--- | :--- | :--- |
| **Prompt 1** | Environment audit, dependencies, Antigravity skills, custom CollectIQ skills, `AGENTS.md`, design system tokens, modular-monolith scaffold, PostgreSQL & Redis foundation, minimal FastAPI & React shells, documentation, verification | `Configured` (Current Phase) |
| **Prompt 2** | Full PostgreSQL business schema & Alembic migrations, multi-tenant auth & RBAC, customers/invoices/payments/allocations ledger, CSV/XLSX/PDF ingestion (+ optional OCR fallback), synthetic Indian MSME dataset generator, core internal workspace UI | `Planned` |
| **Prompt 3** | PredictIQ (calibrated classification + delay regression + temporal eval), CustomerIQ (behaviour & drift detection), CashIQ (probability-weighted forecasting), AgentIQ (provider abstraction, Hinglish/Hindi/English multi-intent extraction, `ToolRegistry`, approval queue, audit logs), RecoverIQ sandbox payment workflows, public marketing site & auth polish | `Planned` |
| **Prompt 4** | Hardening, full Playwright E2E regression suite, security/tenant-isolation audit, performance checks, deployment packaging, and pilot-readiness documentation | `Planned` |

## 2. Five Development Phases

1. **Phase 1 — Foundation (`Configured`):** Verified local toolchain, skills, rules, skeleton, DB/Redis connectivity, docs.
2. **Phase 2 — Core Receivables Platform (`Planned`):** Multi-tenant auth, ledger, accounting invariants, data ingestion.
3. **Phase 3 — Predictive Intelligence (`Planned`):** Datasets, leak-free features, PredictIQ, CustomerIQ, CashIQ.
4. **Phase 4 — AgentIQ & Recovery Workflows (`Planned`):** Communication parsing (Hinglish/Hindi/English), commitments, disputes, approval-gated follow-ups, RecoverIQ.
5. **Phase 5 — Polish, Verification & Pilot Readiness (`Planned`):** E2E tests, accessibility, security checks, optional live integrations (`Future integration`).

## 3. Dependencies & External Integrations Deferred

- Live LLM API provider keys (`LLM_PROVIDER=none` until configured).
- Official WhatsApp Business API credentials.
- Live payment gateway / UPI Autopay credentials.
- Docker Desktop + WSL2 (optional on hosts without admin/WSL; portable PostgreSQL 17 + Redis 8 provided for local Windows dev).
- Tesseract OCR binary (optional; system degrades gracefully when unavailable).

## 4. Recommended Execution Order for Prompt 2

1. Finalize SQLAlchemy 2.x models (`organizations`, `users`, `memberships`, `customers`, `invoices`, `credit_notes`, `payments`, `payment_allocations`, `import_jobs`, `audit_logs`) and generate the initial Alembic migration.
2. Implement authentication, RBAC, and strict `organization_id` tenant-scoping dependencies.
3. Implement receivables domain services (`Decimal` balance invariants, transactional payment allocations, reversals, `Asia/Kolkata` aging buckets) + comprehensive unit & cross-tenant integration tests.
4. Implement staged Tally/Zoho/generic CSV/XLSX ingestion and digital PDF parsing (+ graceful Tesseract fallback).
5. Build deterministic seeded synthetic Indian MSME dataset generator under `datasets/synthetic/`.
6. Build authenticated frontend shell (Float-inspired split auth + Agicap/Chaser-inspired workspace sidebar, customers ledger, invoices table, payments reconciliation, import preview wizard).
