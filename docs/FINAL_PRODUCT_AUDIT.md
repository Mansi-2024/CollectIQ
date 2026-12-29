# CollectIQ — Final Product Audit

> **Status Legend:** `IMPLEMENTED` | `TESTED` | `NOT CONFIGURED` | `BLOCKED`

| Module | Status | Notes |
| :--- | :--- | :--- |
| Public Website (`/`, `/platform`, `/pricing`, `/contact`, `/privacy`, `/terms`) | `TESTED` | Blue-first RazorpayX/Tesorio-inspired site, Early Access form persisted to `marketing_leads`, Playwright verified across desktop/tablet/mobile. |
| Authentication & RBAC (`/login`, `/register`, `/api/v1/auth/*`) | `TESTED` | Argon2id (`pwdlib`), HS256 JWT (`pyjwt`), active org membership enforcement, rate-limited endpoints. |
| Core Ledger (`customers`, `invoices`, `credit_notes`, `payments`, `allocations`) | `TESTED` | `NUMERIC(14,2)` / `Decimal` only, row locks, `Idempotency-Key`, audit-safe reversals, `Asia/Kolkata` aging reconciliation. |
| Smart Data Hub (`Data Hub`, `/api/v1/imports/*`) | `TESTED` | Tally/Zoho/Generic CSV/XLSX, separate payment import, SHA-256 duplicate detection, row error CSV export, digital PDF parsing. |
| Scanned PDF OCR (`Tesseract`) | `NOT CONFIGURED` | Python bindings installed; system Tesseract binary absent (`OCR_ENABLED=false`, honest `needs_ocr`). |
| PredictIQ | `TESTED` | Zero-leakage temporal features, calibrated XGBoost + RF regressor + P10/P50/P90 quantiles (`ml/artifacts/predictiq-20261223-133726`, synthetic evaluation). |
| CustomerIQ | `TESTED` | Settled payment profile & rolling-window drift alerts with evidence and cold-start guards. |
| CashIQ | `TESTED` | `Decimal` probability-weighted 12-week forecast (`no_double_counting_verified`), 3 scenarios, obligations CRUD. |
| AgentIQ (Framework & ToolRegistry) | `TESTED` | Provider abstraction, `<untrusted_message>` prompt delimiting, strict Pydantic outputs, unregistered tools blocked. |
| Live LLM Provider (`OpenAI` / `Gemini`) | `NOT CONFIGURED` | `LLM_PROVIDER=none`; honest disconnected UI banner, zero fake AI responses. |
| Promises-to-Pay & Disputes | `TESTED` | Payment-verified fulfillment, invoice-scoped reminder pause on open disputes. |
| Human Approval Centre | `TESTED` | Backend `payload_sha256` tamper invalidation, duplicate execution lock, immutable audit trail. |
| WhatsApp Business Cloud API | `NOT CONFIGURED` | Official Graph API adapter, HMAC signature check, 24h window & template checks implemented; credentials absent. |
| Email (SMTP) & SMS Connectors | `NOT CONFIGURED` | Adapters built; credentials absent, honestly reports disconnected. |
| RecoverIQ (Razorpay Payment Links) | `TESTED` (isolated test adapter) / `NOT CONFIGURED` (live/sandbox keys) | Per-org Fernet-encrypted credentials, test-mode default, raw-body HMAC webhook reconciliation. |
