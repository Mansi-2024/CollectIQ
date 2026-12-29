# CollectIQ

**Don't Chase Payments. Predict Them.**

AI-powered predictive receivables intelligence, Cash Rescue planning, and human-controlled smart collections built for Indian MSMEs.

> **Project Status (CollectIQ 2.0 — Phases 1–5 Complete):**  
> Verified modular monolith ready for **demonstration and controlled real-business pilot preparation**. **Not** cleared for unattended production dispatch, live billing, or live payment charging (see [Production Blockers](docs/collectiq-v2/FINAL_PRODUCT_REPORT.md)).

## Core Engines & Flagship Capabilities

1. **PredictIQ** — Calibrated RandomForest late-payment classifier (Youden threshold + Top-K lift), CQR P10–P90 delay intervals, model-grounded feature drivers, and audited model rollback (`predictiq-20261229-052014`, evaluated on synthetic data).
2. **CustomerIQ** — Payment behaviour drift alerts, Beta-smoothed Promise Reliability, dispute frequency, AR concentration, and `<3` bill cold-start handling.
3. **AgentIQ** — Hinglish/Hindi/English extraction with IST relative-date anchors, pre-LLM prompt-injection blocking, strict `ToolRegistry`, and backend-enforced Human Approval Centre.
4. **RecoverIQ** — Env-only Razorpay Test payment-link adapter, raw-body HMAC webhook reconciliation, no-credential CSV/XLSX bank statement matching, and scoped expiring/revocable Buyer Self-Service Portal (`/portal/:token`).
5. **CashIQ** — Probability-weighted cash-flow forecasting (`cashiq-v2`, 8-week backtest WAPE `17.24%` vs `44.08%` naive due date), **Cash Rescue Planner**, and isolated **What-If Digital Twin**.
6. **MSME Payment Protection** — MSMED Act, 2006 (Sections 15–19) eligibility screening, indicative Section 16 monthly-compounded interest calculator, CSV/JSON evidence export, and official portal links.
7. **Unified Action Centre** — Deduplicated triage queue aggregating all engines with dispute suppression, consent opt-out enforcement, and emergency automation pause.

## Quick Start (Local Development)

1. Copy `.env.example` to `.env` and set safe local secrets (never commit `.env`).
2. Start PostgreSQL and Redis:
   - Docker: `docker compose up -d`
   - Windows portable (if Redis blocked by MSYS, use `-PostgresOnly`): `powershell -ExecutionPolicy Bypass -File scripts/dev-services.ps1 start`
3. Backend (`backend/`):
   ```powershell
   uv sync --frozen --group dev
   .\.venv\Scripts\python.exe -m alembic upgrade head
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
   Optional synthetic demo tenant: `.\.venv\Scripts\python.exe ..\scripts\seed_demo.py --reset`
4. Frontend (`frontend/`):
   ```powershell
   npm.cmd ci
   npm.cmd run dev
   ```
5. Open `http://127.0.0.1:5173`. Probes: `GET /live`, `GET /health`.

## Key Documentation

- [Final Product Report (Phases 1–5)](docs/collectiq-v2/FINAL_PRODUCT_REPORT.md)
- [Phase 5 Report](docs/collectiq-v2/PHASE_5_REPORT.md) · [Phase 4](docs/collectiq-v2/PHASE_4_REPORT.md) · [Phase 3](docs/collectiq-v2/PHASE_3_REPORT.md) · [Phase 2](docs/collectiq-v2/PHASE_2_REPORT.md) · [Phase 1](docs/collectiq-v2/PHASE_1_REPORT.md)
- [User Guide](docs/USER_GUIDE.md) · [Pilot Plan](docs/PILOT_PLAN.md) · [Competitive Positioning](docs/COMPETITIVE_POSITIONING.md)
- [System Architecture](docs/SYSTEM_ARCHITECTURE.md) · [Database Schema](docs/DATABASE_SCHEMA.md) · [API Contracts](docs/API_CONTRACTS.md)
- [Security Review](docs/SECURITY_REVIEW.md) · [Deployment Guide](docs/DEPLOYMENT_GUIDE.md) · [Environment Configuration](docs/ENVIRONMENT_CONFIGURATION.md) · [Known Limitations](docs/KNOWN_LIMITATIONS.md)
