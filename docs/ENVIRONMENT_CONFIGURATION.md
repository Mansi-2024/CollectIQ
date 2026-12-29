# CollectIQ — Environment Configuration Reference

See [`.env.example`](../.env.example) for safe placeholders. Never commit `.env` or real keys.

| Group | Variables | Required? | Notes |
| :--- | :--- | :--- | :--- |
| App & Security | `APP_ENV`, `SECRET_KEY`, `ALLOWED_ORIGINS`, `DEFAULT_TIMEZONE` | Yes | Default timezone `Asia/Kolkata`. Use 64-char random hex for `SECRET_KEY`. |
| PostgreSQL | `POSTGRES_*`, `DATABASE_URL` | Yes | Uses `postgresql+psycopg://` (Psycopg v3). |
| Redis & Celery | `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` | Yes | Redis `8` local / Docker (`redis:8-alpine`). |
| Upload Safety | `MAX_UPLOAD_SIZE_MB`, `ALLOWED_UPLOAD_EXTENSIONS` | Optional | Default `10 MB`, `.csv,.xlsx,.xls,.pdf`. |
| OCR | `OCR_ENABLED`, `TESSERACT_CMD` | Optional | Keep `false` until Tesseract binary is installed. |
| LLM (AgentIQ) | `LLM_PROVIDER`, `LLM_MODEL`, `OPENAI_API_KEY`, `GEMINI_API_KEY` | Optional | Backend-only. Disconnected when empty. |
| WhatsApp Cloud API | `WHATSAPP_ENABLED`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_API_VERSION` | Optional | Official Meta Graph API only. |
| Email / SMS | `EMAIL_ENABLED`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USERNAME`, `EMAIL_PASSWORD`, `EMAIL_FROM_ADDRESS`, `SMS_ENABLED`, `SMS_PROVIDER` | Optional | Disconnected when empty. |
| RecoverIQ | `PAYMENT_PROVIDER`, `PAYMENT_MODE`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | Optional | Defaults to `test` mode. Org-level keys stored encrypted in DB. |
| Frontend (Vite) | `VITE_API_BASE_URL`, `VITE_APP_NAME` | Yes | Never place secrets in `VITE_*` variables. |
