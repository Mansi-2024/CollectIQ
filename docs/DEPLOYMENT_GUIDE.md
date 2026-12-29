# CollectIQ — Deployment Guide (Future Production Rollout)

> No public cloud deployment or paid provisioning was performed in this phase. This guide prepares verified build & operational procedures.

## 1. Architecture Components
- **Frontend:** Static SPA build (`frontend/dist`) served via CDN / Nginx / Vercel with SPA fallback to `index.html`.
- **Backend API:** FastAPI + Uvicorn/Gunicorn workers (`backend/app/main.py`).
- **Database:** Managed PostgreSQL `17` (automated daily backups + PITR).
- **Cache & Broker:** Managed Redis `8` (AOF persistence).
- **Workers:** Celery worker reusing `backend/app/workers/celery_app.py`.

## 2. Deployment Checklist
1. Set all environment variables from `.env.example` using a secure secrets manager (never commit `.env`).
2. Set `APP_ENV=production`, `APP_DEBUG=false`, strong random 64+ hex `SECRET_KEY`, and exact HTTPS `ALLOWED_ORIGINS`.
3. Run Alembic migrations: `uv run alembic upgrade head`.
4. Verify `/live` (liveness) and `/health` (readiness reporting live PostgreSQL & Redis status).
5. Build frontend: `npm ci && npm run build` (sets `VITE_API_BASE_URL` to HTTPS API origin).
6. Configure HTTPS webhook endpoints in Razorpay (`POST /api/v1/webhooks/razorpay`) and Meta WhatsApp (`GET/POST /api/v1/webhooks/whatsapp`).
7. Keep `PAYMENT_MODE=test` until live merchant KYC and webhook tests succeed; never run `scripts/seed_demo.py` in production (`APP_ENV=production` blocks it).
