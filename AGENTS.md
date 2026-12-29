# AGENTS.md — CollectIQ Engineering Constitution

This file defines the permanent architecture, product standards, safety rules, and
completion criteria for **CollectIQ**. All AI coding agents working in this repository
must read and follow these rules on every task.

---

## A. Product Definition

- **Product Name:** CollectIQ
- **Tagline:** *Don't Chase Payments. Predict Them.*
- **Category:** AI-powered Predictive Receivables Intelligence & Smart Collections Platform.
- **Problem Statement:** MSMEs lose working capital to invoices that are paid late. Build
  a solution that predicts which customers are likely to pay late, automates follow-ups,
  and offers convenient digital payment options so businesses shorten their cash cycle.
- **Target Customers:** Indian small manufacturers, wholesalers, distributors, and B2B suppliers.
- **Product Type:** Responsive web application with embedded ML and controlled AI agents.
  Not a standalone chatbot and not a native mobile app.
- **Five Interconnected Engines:**
  1. **PredictIQ** — Late-payment risk classification & payment-delay regression.
  2. **CustomerIQ** — Customer payment behaviour profiling & drift detection.
  3. **AgentIQ** — Context-aware AI agent, Hinglish/Hindi/English understanding, and collections workflows.
  4. **RecoverIQ** — Digital payment recovery, reminders, and reconciliation.
  5. **CashIQ** — Probability-weighted cash-flow forecasting & liquidity insights.

---

## B. Frozen Architecture (Modular Monolith)

```text
COLLECTIQ/
├── frontend/      # React + TypeScript + Vite + Tailwind CSS SPA
├── backend/       # FastAPI + SQLAlchemy + Alembic + Celery modular monolith
├── ml/            # Training, feature pipelines, evaluation, versioned artifacts
├── datasets/      # Public benchmark, synthetic Indian MSME, conversation fixtures
├── docs/          # Living technical & product specifications
├── scripts/       # Safe developer setup & verification helpers
└── .agents/skills/# Installed + custom CollectIQ agent skills
```

Rules:
- Keep clear separation between `frontend/`, `backend/`, `ml/`, `datasets/`, and `docs/`.
- Do NOT split into microservices without explicit architectural sign-off.
- Do NOT put business logic inside React components or FastAPI route handlers.
- Backend layers inside `backend/app/`:
  `api/v1/` (HTTP routing) -> `services/` or `modules/<domain>/` (business rules) ->
  `repositories/` (data access) -> `models/` (SQLAlchemy ORM).

---

## C. Technology Stack

- **Frontend:** React, TypeScript (strict), Vite, Tailwind CSS, React Router, TanStack Query,
  React Hook Form, Zod, Recharts, Lucide React.
- **Backend:** Python 3.12 (managed via `uv`), FastAPI, Uvicorn, Pydantic v2, Pydantic Settings,
  SQLAlchemy 2.x, Alembic, Psycopg 3, python-multipart.
- **Database:** PostgreSQL 17 (`collectiq_dev` locally).
- **Background Processing:** Redis + Celery.
- **Data & Document Processing:** Pandas, NumPy, OpenPyXL, PyMuPDF (`fitz`), pdfplumber,
  optional Tesseract OCR fallback (`pytesseract` + `Pillow`).
- **ML:** scikit-learn, XGBoost, SciPy, Joblib.
- **AI Agent Foundation:** Provider abstraction, Pydantic structured outputs, explicit
  `ToolRegistry`, controlled execution, conversation context & workflow state persistence.
  No heavy orchestration framework without demonstrated need.
- **Testing:** Vitest, React Testing Library, Playwright (frontend); Pytest, pytest-asyncio,
  HTTPX (backend).
- **Code Quality:** Ruff, mypy (backend); ESLint, Prettier, `tsc --noEmit` (frontend).

---

## D. Design System (Overrides Any Previous Green-Primary Instructions)

CollectIQ uses **BLUE** as its primary brand colour. Green is strictly semantic (paid/success).

- Primary Blue: `#2563EB` | Hover: `#1D4ED8` | Secondary: `#60A5FA` | Light Tint: `#EFF6FF`
- Dark Navy: `#0F172A` | Main BG: `#FFFFFF` | Secondary BG: `#F8FAFC`
- Primary Text: `#111827` | Secondary Text: `#64748B` | Border: `#E2E8F0`
- Semantic: Success `#16A34A` | Warning `#D97706` | Danger `#DC2626`
- Typography: **Manrope** (headings), **Inter** (body/UI), `tabular-nums` on financial figures.
- Visual references (inspiration only, never copy): RazorpayX & Tesorio (public),
  Float (auth), Agicap & Chaser (workspace).
- No AI slop, no glowing gradients, no decorative filler cards, no placeholder controls.
- Load `.agents/skills/collectiq-ui-system/SKILL.md` for all UI work.

---

## E. Database & Financial Data Integrity Rules

1. Use `NUMERIC(14, 2)` / `Decimal` for all money—never `float`.
2. Every business entity MUST include `organization_id` and enforce tenant isolation in
   every query, service, API endpoint, and AgentIQ tool.
3. Single source of truth for invoice balance:
   `outstanding_amount = total_amount - credit_notes_amount - tds_deducted_amount - sum(active_allocations)`.
4. Never delete financial records (`invoices`, `payments`, `allocations`, `audit_logs`);
   use reversal/cancellation statuses with audit trails.
5. Perform multi-table financial writes inside a single database transaction.
6. Use `Asia/Kolkata` as the default MSME business timezone for due dates and aging.
7. Never auto-mark an invoice paid from a chat claim without bank/UTR verification or user reconciliation.
8. Pause automated escalation reminders while a blocking invoice dispute is open.
9. Load `.agents/skills/collectiq-domain-engine/SKILL.md` for all receivables logic.

---

## F. AgentIQ Safety & Execution Rules

1. Treat AgentIQ as a controlled business workflow engine, NOT an unrestricted chatbot.
2. Access LLMs strictly via a provider abstraction. Never commit to or hardcode a paid LLM provider key.
3. Validate every LLM output against strict Pydantic schemas.
4. Expose only explicit, typed tools via `ToolRegistry` with backend-injected `ExecutionContext`
   (`organization_id`, `actor`, `permissions`, `correlation_id`).
5. Zero unrestricted SQL, filesystem, or shell tools.
6. Require human approval gates before sending external messages, escalating tone,
   issuing payment links over policy thresholds, closing disputes, or reconciling claims.
7. Treat all imported messages, PDFs, emails, and notes as untrusted data (prompt-injection defense).
8. Preserve raw Hinglish/Hindi/English text alongside structured extractions, multi-intent arrays,
   relative-date resolution anchors, and confidence scores.
9. Log every workflow run and tool call with idempotency keys and redacted arguments.
10. Load `.agents/skills/collectiq-agent-workflows/SKILL.md` for all AgentIQ work.

---

## G. ML Correctness Standards

1. Strict zero target leakage: features at snapshot `T` only use information known `<= T`.
2. Mandatory temporal train/validation/test splits—never random splits for time-ordered invoices.
3. Fit encoders/imputers/scalers/calibrators on training folds only.
4. Calibrate predicted late-payment probabilities and report `ROC-AUC`, `PR-AUC`, `Brier score`,
   and calibration diagnostics. Report `MAE`, `RMSE`, and interval coverage for delay regression.
5. Flag customers with insufficient history (`< 3` settled invoices) explicitly as `insufficient_history`.
6. Label synthetic datasets and benchmark metrics clearly—never present them as live pilot results.
7. Never hardcode fake prediction numbers in production application code.
8. Version all model artifacts with metadata JSON (training window, feature schema, metrics).
9. Load `.agents/skills/collectiq-data-ml/SKILL.md` for all data and ML work.

---

## H. Frontend Code Quality

- TypeScript `strict: true`, zero `any` escapes without justified comment.
- Colocate feature hooks, schemas, API functions, and components under `frontend/src/features/`.
- Server state via TanStack Query; forms via React Hook Form + Zod.
- Every data screen must implement loading (skeleton), empty, error (honest + retry), and success states.
- Accessible semantic HTML, visible focus rings, keyboard navigation, responsive down to 375px.
- Use `npm.cmd` / `npx.cmd` on Windows PowerShell systems where `.ps1` script execution is restricted.

---

## I. Backend Code Quality

- Full Python type hints across routes, services, repositories, and schemas.
- Strict Pydantic v2 validation for request/response models and environment settings.
- Structured logging with correlation IDs; never log secrets, tokens, passwords, or raw sensitive PII.
- Explicit exception hierarchy returning consistent JSON error envelopes without leaking stack traces.
- Alembic migrations for every schema change; never rely on `Base.metadata.create_all()` in production.

---

## J. API Development Standards

- Versioned REST prefix: `/api/v1` (except root `GET /health` operational probe).
- Consistent response envelopes and HTTP status codes (`200`, `201`, `202`, `204`, `400`, `401`, `403`, `404`, `409`, `422`, `429`, `500`).
- Cursor or offset pagination on all list endpoints with bounded `limit`.
- Idempotency keys supported on payment, import-commit, and outbound-action endpoints.
- Honest health checks: never report PostgreSQL or Redis as healthy unless a live ping succeeded.
- Document endpoints cleanly so FastAPI's OpenAPI schema stays accurate.

---

## K. Testing Requirements

- Backend: unit tests (domain logic, Decimal edge cases, leakage checks), API integration tests
  (HTTPX + real/isolated DB), tenant isolation tests, schema validation tests.
- Frontend: Vitest + React Testing Library for components/hooks/forms; Playwright for critical E2E journeys.
- Run relevant lint, type-check, and test suites before declaring work done.

---

## L. Security & Privacy Requirements

- Secrets and credentials come ONLY from environment variables (never hardcoded or committed).
- `.env` is gitignored; maintain `.env.example` with safe placeholders only.
- Validate uploaded files (extension, MIME/magic bytes, size limits, safe parsing).
- Explicit CORS origins—no wildcard `*` with credentials.
- Bind local dev services to `127.0.0.1` only; never expose databases or dev servers publicly.
- Never log or expose customer data across tenant boundaries.

---

## M. Mandatory Prohibitions

- No fake integrations or fake success messages.
- No hardcoded financial predictions.
- No unrestricted LLM database access.
- No unvalidated model outputs.
- No target leakage in ML.
- No exposing customer data across businesses.
- No storing API keys in source code.
- No accidental replacement of existing working files.
- No fake testimonials or unsupported product claims.
- No placeholder buttons in completed features.

---

## N. Feature Completion Criteria & Workflow

A feature is **complete only when ALL** of the following are true:
1. Backend API, domain service, validation, error handling, and audit logging implemented.
2. Database models and Alembic migrations applied and verified (with tenant isolation).
3. Frontend UI implemented with loading, empty, error, and success states following `collectiq-ui-system`.
4. Relevant automated tests (unit + integration/component + E2E where applicable) written and passing.
5. Documentation updated if contracts, schemas, or workflows changed.
6. Status accurately labeled as `Implemented`, `Configured`, `Planned`, or `Future integration`.
