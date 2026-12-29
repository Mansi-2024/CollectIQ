# CollectIQ — Security Review

> Note: This is an internal engineering security review and automated verification summary, **not** an external third-party penetration test or formal certification.

## Controls Verified

1. **Authentication & Session Safety:** Argon2id password hashing (`pwdlib`), HS256 JWT with issuer verification (`collectiq-api`), active user/org/membership DB lookup on every protected request.
2. **Multi-Tenant Isolation:** All 31 tenant-owned business tables carry non-null `organization_id` FKs. Automated cross-tenant tests verify `404` isolation across customers, invoices, profiles, audit logs, and obligations.
3. **RBAC Enforcement:** `viewer` read-only; `finance`/`admin`/`owner` for ledger/import/approval mutations; `owner`/`admin` for PredictIQ training, collection policies, and merchant payment configs.
4. **HTTP Security Headers & Rate Limiting:** Added `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, production `HSTS`, and sliding-window rate limiting (`429`) on `/api/v1/auth/login`, `/api/v1/auth/register`, and `/api/v1/public/contact`.
5. **Upload Security:** Extension allowlist, size limit (`MAX_UPLOAD_SIZE_MB`), magic-byte checks (`%PDF-`, `PK\x03\x04`), safe `openpyxl(read_only=True, data_only=True)`, zero formula/macro execution.
6. **AI Safety:** `<untrusted_message>` delimiting, strict Pydantic output validation, typed `ToolRegistry` (zero raw SQL/shell/HTTP), mandatory backend-enforced Approval Centre (`payload_sha256` + row lock).
7. **Payment & Webhook Security:** Fernet encryption at rest for merchant keys, masked API responses, raw-body HMAC-SHA256 signature verification, event idempotency (`webhook_events`), amount & currency reconciliation guards.
8. **Secrets Audit:** Scanned `backend/app` and `frontend/src` — zero committed API keys; `frontend/.env` does not exist; `.env` is gitignored.

## Production Hardening Reminders (Before Live Launch)

- Replace in-memory rate limiter with Redis-backed distributed limiter when scaling beyond 1 API process.
- Rotate `SECRET_KEY` using a dedicated secrets manager (KMS/Vault) and enforce HTTPS termination.
- Disable/restrict `/docs` & `/openapi.json` in production (already gated by `app_env != "production"`).
