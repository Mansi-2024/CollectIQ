# System Architecture

> **Status Legend:** `Implemented` | `Configured` | `Planned` | `Future integration`

## 1. Architectural Style: Modular Monolith

CollectIQ uses a clean **modular monolith** to minimize operational complexity while preserving strict domain boundaries across frontend, backend API, background workers, ML pipelines, and AgentIQ.

```mermaid
flowchart LR
  User["MSME Owner / Finance User"] --> FE["Frontend SPA\nReact + TS + Vite + Tailwind"]
  FE -->|"REST /api/v1 (JSON)"| API["Backend API\nFastAPI + Pydantic v2"]
  API --> Modules["Domain Modules\n(Ledger, Import, AgentIQ, PredictIQ, CashIQ)"]
  Modules --> PG[("PostgreSQL 17\ncollectiq_dev")]
  Modules --> Redis[("Redis\nBroker & Cache")]
  Redis --> Worker["Celery Worker (Planned)\nImports, ML Batch, Workflows"]
  Worker --> PG
  Worker --> ML["ML Engine (ml/)\nscikit-learn / XGBoost / Joblib"]
  Modules --> LLM["LLMProvider Abstraction\n(Future integration / Pluggable)"]
  Modules --> OCR["PDF / OCR Pipeline\nPyMuPDF + pdfplumber + optional Tesseract"]
```

## 2. Layer Responsibilities

| Component | Path | Status | Responsibility |
| :--- | :--- | :--- | :--- |
| Frontend SPA | `frontend/` | `Configured` | Blue-first fintech UI, routing, server state (TanStack Query), forms (RHF + Zod), Recharts |
| API Layer | `backend/app/api/v1/` | `Configured` | HTTP routing, auth dependency, Pydantic I/O validation, error mapping |
| Core & Config | `backend/app/core/` | `Configured` | Settings (`pydantic-settings`), structured logging, security helpers, exceptions |
| Database Layer | `backend/app/database/` | `Configured` | SQLAlchemy 2.x engine/session, Alembic migration wiring, connectivity check |
| Domain Modules | `backend/app/modules/` | `Planned` | Business rules for invoices, payments, ingestion, AgentIQ, PredictIQ, CustomerIQ, RecoverIQ, CashIQ |
| Repositories | `backend/app/repositories/` | `Planned` | Tenant-scoped SQLAlchemy data access |
| Background Workers | `backend/app/workers/` | `Planned` | Celery tasks for large imports, PDF/OCR parsing, batch predictions, scheduled checks |
| ML Workspace | `ml/` | `Configured` (layout) | Dataset prep, leak-free features, temporal training, calibration, evaluation, versioned artifacts |
| External Integrations | Adapters | `Future integration` | Live WhatsApp Business API, live payment gateways, live LLM provider credentials |

## 3. Dependency Flow (Strict One-Way)

```text
API Route -> Domain Service / Module -> Repository -> ORM Model -> PostgreSQL
```

- React components never contain accounting or risk-scoring business logic.
- FastAPI routes never execute raw business calculations or ad-hoc SQL.
- Celery workers reuse the exact same domain services as the HTTP API.

## 4. Security Boundaries

- **Network:** Local development services bind strictly to `127.0.0.1`.
- **Tenant Isolation:** Every business query enforces `organization_id` from authenticated context.
- **AgentIQ Boundary:** LLM outputs are Pydantic-validated data; tools run only through `ToolRegistry` with backend-injected `ExecutionContext`.
- **Secrets:** Environment variables only (`.env` gitignored; `.env.example` committed with placeholders).
- **File Uploads:** Extension allowlist, size limit, magic-byte checks, safe parsing (no macro execution).

## 5. Local Runtime Modes

1. **Docker Compose (`docker-compose.yml`):** Recommended when Docker Desktop + WSL2 is available (`postgres:17-alpine` + `redis:7-alpine`).
2. **Portable Windows User-Space Services (`scripts/dev-services.ps1`):** Non-admin fallback running official EDB PostgreSQL 17.12 and Redis 8.12 locally on `127.0.0.1`.
