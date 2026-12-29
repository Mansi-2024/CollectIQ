# Razorpay Environment-Only Configuration Report

**Date:** 2026-12-23
**Status:** Implemented & Verified (test mode only; live mode disabled)

## Summary

RecoverIQ has been switched to use backend `.env` credentials as the single source of truth for the hackathon demo (`RAZORPAY_CREDENTIAL_SOURCE=env`), removing the requirement to enter merchant credentials in PostgreSQL (`merchant_payment_configs`) or via the frontend UI. The legacy per-organization encrypted storage mode (`org_db`), `MerchantPaymentConfig` model, and `app/core/crypto.py` remain preserved for future multi-merchant deployments.

## Required Backend `.env` Configuration

Add these two lines alongside your existing Razorpay test keys in `.env` (`.env` was intentionally **not** modified by this refactor; `.env.example` was updated with safe placeholders):

```env
PAYMENT_PROVIDER=razorpay
PAYMENT_MODE=test
RAZORPAY_CREDENTIAL_SOURCE=env
RAZORPAY_ALLOWED_ORGANIZATION_ID=cbb62cf2-94d4-41cb-a8e6-949ad6565cab
RAZORPAY_KEY_ID=<your existing rzp_test_... key>
RAZORPAY_KEY_SECRET=<your existing test secret>
RAZORPAY_WEBHOOK_SECRET=<set when enabling Razorpay webhooks>
```

The seeded demo organization detected in PostgreSQL is:
- **Name:** `CollectIQ Demo Manufacturing Co (SYNTHETIC)`
- **UUID:** `cbb62cf2-94d4-41cb-a8e6-949ad6565cab`

## What Changed

### 1. Backend Settings — [config.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/core/config.py)
- Added `razorpay_credential_source: Literal["env", "org_db"] = "env"`.
- Added `razorpay_allowed_organization_id: str = ""`.
- Kept `payment_provider="razorpay"`, `payment_mode="test"`, `razorpay_key_id`, `razorpay_key_secret`, and `razorpay_webhook_secret`.

### 2. Razorpay Provider Adapter — [razorpay.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/payments/providers/razorpay.py)
- Added read-only `get_payment_link(provider_link_id=...)` (`GET /v1/payment_links/{id}`).
- Added read-only `verify_credentials()` (`GET /v1/payment_links?count=1` returning `True` only on HTTP `200`).
- Kept `create_payment_link`, `cancel_payment_link`, `to_minor_units`, and `verify_razorpay_signature`.

### 3. Credential Resolution & Webhooks — [service.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/payments/service.py)
- **Single source of truth in `env` mode:** `create_payment_link_for_invoice`, `get_payment_link_for_org`, and `cancel_payment_link_for_org` resolve credentials strictly from backend settings without requiring rows in `merchant_payment_configs`.
- **Organization restriction:** Enforces that `RAZORPAY_ALLOWED_ORGANIZATION_ID` is a valid UUID matching the requesting `organization_id`; otherwise rejects with `403 RAZORPAY_ALLOWED_ORG_NOT_SET` or `403 RAZORPAY_ORG_NOT_ALLOWED`.
- **Test-mode lock:** Rejects `PAYMENT_MODE=live` (`403 LIVE_MODE_DISABLED`) and rejects non-`rzp_test_` / `rzp_live_` keys (`400 INVALID_TEST_KEY`).
- **Distinct connection statuses:**
  - `NOT CONFIGURED` (`not_configured`): missing credentials, invalid/live key, live mode enabled, missing/invalid allowed org ID, or unauthorized organization.
  - `CONFIGURED` (`configured`): env credentials and org restriction pass, before a live read-only check succeeds.
  - `CONNECTED` (`connected`): returned **only** after `GET /api/v1/recoveriq/config?verify=true` succeeds with HTTP `200` from Razorpay's API.
- **Database config writes blocked in `env` mode:** `PUT /api/v1/recoveriq/config` returns `409 ENV_CREDENTIALS_MANAGED`.
- **Webhooks (`POST /api/v1/webhooks/razorpay`):**
  - Strictly uses `RAZORPAY_WEBHOOK_SECRET` from `.env` in `env` mode.
  - Preserves raw-body HMAC-SHA256 verification, duplicate `event_id` idempotency, `Decimal` paise/currency validation, and reconciliation through `record_payment`.
  - Resolves `organization_id` and `invoice_id` strictly from the local `PaymentLink` row matched by `provider_link_id` (and flags mismatched org links as `manual_review` in `env` mode).
  - Never trusts unverified org/invoice IDs from webhook payloads.
- **Secrets safety:** Never returns or logs `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, or full `RAZORPAY_KEY_ID` (only masked `rzp_…xx` for valid test keys).

### 4. RecoverIQ API Routes — [recoveriq.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/app/api/v1/recoveriq.py)
- `GET /api/v1/recoveriq/config?verify=false|true`
- `PUT /api/v1/recoveriq/config` (returns `409 ENV_CREDENTIALS_MANAGED` in `env` mode)
- `GET /api/v1/recoveriq/payment-links`
- `GET /api/v1/recoveriq/payment-links/{link_id}?refresh=false|true`
- `POST /api/v1/recoveriq/payment-links`
- `POST /api/v1/recoveriq/payment-links/{link_id}/cancel` (now calls provider cancellation + audit log using the same configured credentials)
- `GET /api/v1/recoveriq/reconciliation-queue`
- `POST /api/v1/webhooks/razorpay`

### 5. RecoverIQ Frontend — [RecoverIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/RecoverIQPage.tsx)
- Removed the Razorpay credential entry form (no Key ID, Key Secret, or Webhook Secret inputs).
- Replaced with a read-only **Razorpay Connection Status** panel displaying:
  - Provider (`Razorpay`), Mode (`Test`), Credential Source (`Backend Environment`), Connection Status (`NOT CONFIGURED` / `CONFIGURED` / `CONNECTED`), Key ID (masked), Webhook Secret (`Configured` / `Not set`), and Live Mode (`Disabled`).
- Added a **Verify Connection** button that triggers the read-only `GET /api/v1/recoveriq/config?verify=true` check.

## Verification Results

All automated checks passed with zero real payments or payment links created:

| Check | Result |
| :--- | :--- |
| Backend `uv run ruff check .` | Passed (0 issues) |
| Backend `uv run mypy app` | Passed (63 source files, 0 issues) |
| Backend `uv run pytest` | **17 passed** in `10.50s` (run with shell-only `LLM_PROVIDER=none` override because `.env` currently has an LLM key configured; `.env` untouched) |
| Frontend `npm.cmd run format` / `typecheck` / `lint` | Passed (0 errors) |
| Frontend `npm.cmd run test` | **3 passed** (includes read-only RecoverIQ panel, no secret inputs, `CONFIGURED` → `CONNECTED` verification) |
| Frontend `npm.cmd run build` | Passed (`RecoverIQPage` chunk `8.26 kB` / `2.58 kB` gzip; entry `468.98 kB` / `144.88 kB` gzip) |

### Test Coverage Verified in [test_prompt3_agent_recovery.py](file:///c:/Users/Mansii/Desktop/Reskill/backend/tests/test_prompt3_agent_recovery.py)
1. Credentials load strictly from environment configuration.
2. Payment-link creation & cancellation work with zero rows in `merchant_payment_configs`.
3. Missing environment credentials return `not_configured` and `409 PAYMENT_PROVIDER_NOT_CONFIGURED`.
4. Unauthorized organizations receive `organization_allowed: false` and `403 RAZORPAY_ORG_NOT_ALLOWED`.
5. `rzp_live_*` keys and `PAYMENT_MODE=live` are rejected (`400 INVALID_TEST_KEY`, `403 LIVE_MODE_DISABLED`).
6. Webhook secret is read strictly from environment configuration in `env` mode.
7. Invalid webhook HMAC signatures return `401`.
8. Duplicate webhook `event_id` deliveries are ignored idempotently (`duplicate_ignored`).
9. Valid signed webhooks reconcile through `record_payment` and update invoice balance.
10. Frontend & API responses never expose secrets; `PUT /recoveriq/config` is blocked (`409`) in `env` mode; preserved `org_db` mode encryption/masking remains covered.

## Next Step for User

Set `RAZORPAY_ALLOWED_ORGANIZATION_ID=cbb62cf2-94d4-41cb-a8e6-949ad6565cab` (and `RAZORPAY_CREDENTIAL_SOURCE=env`) in your local `.env`, restart the backend API server, open **Operations → RecoverIQ** (`/recoveriq`) while signed in as `demo@collectiq.example.in`, and click **Verify Connection** to confirm `CONNECTED` status. Set `RAZORPAY_WEBHOOK_SECRET` in `.env` when ready to receive signed Razorpay webhooks at `POST /api/v1/webhooks/razorpay`.
