# CollectIQ Backend

FastAPI modular monolith backend for CollectIQ.

> **Status:** Phase 1 foundation (`Configured`). Business schema, authentication,
> ledger workflows, ingestion, ML predictions, and AgentIQ tools are `Planned`
> for Prompts 2–3.

## Commands

```powershell
# Install isolated Python 3.12 dependencies via uv
uv sync

# Run API server (local loopback only)
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Verify database and Redis connectivity
uv run python ../scripts/verify_db.py

# Lint, type-check, and test
uv run ruff check .
uv run mypy app
uv run pytest
```
