# CollectIQ 2.0 | Phase 1 stabilization and verification

29 December 2026 • Windows development workspace • Engineering review

## Executive summary

The existing modular monolith builds and the financial workflow is reproducible with isolated data. The test journey uses the existing model artifact, simulated providers and a real SQL ledger. A provider simulator does not demonstrate that an external account can deliver, settle or receive a callback. Keep production rollout and unattended collections on hold.

The supplied workspace has no Git metadata. The initial git status command could not establish a branch, commit or pre-existing diff. The changes below are an implementation inventory. No Git initialization, reset, credential replacement, existing database deletion or model retraining was performed. The previous project report and unrelated documents were left alone.

## Findings and changes, in priority order

1. **Ledger integrity.** A nested payment commit could leave a gateway payment or an imported payment recorded before its parent operation completed. Both paths now flush within the caller transaction. Standalone payment recording still commits. PostgreSQL serializes keyed retries before lookup. Reuse with conflicting payment fields or different submitted allocations returns a conflict. Allocation locks follow invoice ID order and reject currency mismatches and amounts rounded to zero. The UI reuses a key when retrying the same body on the mounted form. A fresh form or reload starts a new request.
2. **Gateway events.** Previously a bad signature could occupy the event ID and duplicate lookup ran before authentication. Invalid events now fail before persistence. Link locks serialize settlement, and the fallback event ID is deterministic. Missing currency, mismatches, explicit failed captures and inactive links go to review. Late cancellation and expiry cannot downgrade a paid link. Commitment fulfilment distributes one receipt across commitments instead of applying the entire receipt repeatedly. Unknown payment methods use Other.
3. **Tenant and approval boundaries.** Added organization/customer/invoice checks to collection writes, consents, conversations, analysis and approval execution. Scoped display joins and checked conversation ownership. Approval edits and rejection now lock the row. Edits cannot reassign the originating message. Failed execution rolls back before recording a sanitized failure. Chat analysis queues proposals and never posts a payment.
4. **Authentication and privacy.** The server checks the signed token issuer, expiry, issue time and required identifiers, then resolves current active membership. Tests demote an owner to viewer and disable the membership while reusing the same token. Staging and production reject short/default signing secrets. Validation errors omit submitted values. Gemini uses an API-key header instead of a URL parameter. Unhandled failures log the request identifier and exception class without dumping SQL parameters or provider bodies.
5. **Provider reliability.** Gemini receives the extraction schema. Nested extra fields and invalid financial amounts are rejected. Quota, timeout and invalid responses return controlled errors. Signed WhatsApp text messages require an enabled configuration, explicit organization, receiving phone number and, when configured, matching business account. Deduplication uses the provider message ID per organization. Unknown senders remain unassigned. This is a single configured destination, not multi-merchant routing.
6. **Uploads.** Bounded reads, declared MIME checks, PDF and workbook signatures, binary CSV rejection and workbook expansion limits supplement existing row validation. Scanned-document OCR remains disabled. Legacy XLS requires conversion.
7. **Workers.** The registered Celery task collectiq.review_collection takes organization, task and approval IDs. It locks a due open task, checks active balance, blocking disputes, payment commitments, a matching reviewed draft and channel consent. Eligible work pauses for manual dispatch with an audit event. Reapplying the job cannot prepare the paused task again. Operational database errors have three bounded retries with backoff and jitter. No automated dispatch, periodic reminder fan-out or live retry fault injection was performed.
8. **Frontend.** Session restoration distinguishes transient service failures from 401 responses. A network failure offers retry or sign-out without silently discarding the saved session. Tests clear global mocks and give the lazy overview route time to load. The original heading and empty-state assertions remain. The public interface and workspace navigation were preserved.

## Integration verification matrix

| Component | Evidence | Remaining boundary |
|---|---|---|
| PostgreSQL 17.12 | Verified on a new loopback test cluster. Fresh migrations and a repeat upgrade/check succeeded. | Default developer database was unreachable during the final probe. Its schema and contents are unverified. |
| Redis | Unavailable. Local PING timed out. The installed Windows Redis executable reported MSYS access denied while creating a named object. | No Redis-backed delivery or persistence claim. |
| Celery | Real solo worker with memory transport and test result backend. Direct task fixtures cover each gate and repeated execution. | Redis transport, retry timing and periodic execution require separate observation. |
| Gemini | Configured model gemini-3.1-flash-lite. Minimal synthetic analysis attempted, HTTP client ConnectError. | Provider acceptance, quota and credentials unverified. Controlled responses cover schema success, malformed output, 429, timeout and server errors. |
| Razorpay | Test mode selected. A test-key-only INR 10 link request without notifications returned ConnectError. No live transaction or customer contact. | Real sandbox link, payment, cancellation and callback remain unverified. Adapter tests cover creation/cancellation and locally signed event processing. |
| WhatsApp | No active app secret or destination in the reviewed configuration. Local signed fixtures cover invalid signatures, wrong number, accepted text, duplicate delivery and cross-tenant visibility. | Meta handshake and external delivery unverified. Non-text/status callbacks do not create messages. |
| SMTP and SMS | Disabled in local configuration. Status distinguishes configuration from a connection test. | No messages sent. SMS delivery infrastructure remains incomplete. |
| PredictIQ, CustomerIQ, CashIQ | Saved artifact inference, cold start, leakage regression, profile drift, obligations and three cash scenarios tested. | Synthetic artifact predictiq-20261223-133726 only. The saved threshold flagged 873/897 test invoices. No pilot, retuning or new performance claims. |

## End-to-end evidence

Run tests/test_intelligence_and_leakage.py::test_end_to_end_intelligence_data_hub_drift_and_cashiq from backend with the test configuration below. The journey exercises FastAPI through HTTPX plus internal services where the test adapters are injected.

1. Register two fixture organizations. Create a buyer, settle seven historical invoices, verify deteriorating behaviour and deny the other tenant access.
2. Import a Tally-style invoice CSV for the same buyer and check duplicate detection. Import a payment. The INR 40,000 invoice now has INR 25,000 outstanding.
3. Register the saved synthetic model and score that invoice. Exercise expected, optimistic and conservative forecasts, including obligations and conservation of the outstanding amount.
4. Store a synthetic Hinglish message. A deterministic test provider proposes a promise and dispute. Approve the promise through the API. Assert the confirmed commitment leaves INR 25,000 outstanding.
5. Create a simulated payment link. Reject an invalid signature without consuming the event identifier. A signed failed payment goes to manual review without changing the ledger.
6. Submit the correctly signed success fixture. Verify zero invoice balance, refresh CashIQ to zero, replay the same event and query the tenant ledger for exactly one matching payment.

The separate ledger test covers TDS, credit notes, partial and full allocation across invoices, advances, conflicting retries, cancellation before and after reversal, aging, and customer versus organization totals. Domain tests cover precision and aging boundaries.

## Database and test isolation

No new schema or migration was needed. Existing migration order is 17f44c162fc3 → 5f3c382ce5bd → 304e595a8fea. Alembic reported no new upgrade operations. URL components now handle encoded credentials and Alembic interpolation. Shutdown disposes the SQLAlchemy pool. Operational connection failures return a safe 503.

The offline suite uses a temporary in-memory SQLite schema with foreign keys. The PostgreSQL test script uses local-data/phase1-qa, port 55441 and database collectiq_test_phase1. It leaves test data in place and stops the test server. Earlier diagnostic clusters under ignored local-data were also isolated. Only use the reserved test port for this script. No existing developer database was reset. Test data is unique per run. PostgreSQL access in pytest requires explicit opt-in and a loopback database with the test prefix.

## Commands and observed results

Run from the indicated directory in PowerShell. Use a separate PowerShell process for the isolated launcher to keep test settings out of the development shell.

| Directory | Command | Result |
|---|---|---|
| Root | pwsh -NoProfile -File .\scripts\test-postgres.ps1 | 26 passed in 30.84s on PostgreSQL. All three migrations applied on first run. No schema drift on repeat. |
| backend | .\.venv\Scripts\python.exe -m pytest -q --tb=short | 26 passed in 27.27s on SQLite. |
| backend | .\.venv\Scripts\ruff.exe check . | All checks passed. |
| backend | .\.venv\Scripts\python.exe -m mypy app | No issues in 65 source files. |
| frontend | npm.cmd run typecheck | Passed |
| frontend | npm.cmd run lint | Passed |
| frontend | npm.cmd run build | TypeScript project build and Vite production bundle passed |
| frontend | npm.cmd test | Four tests passed |
| frontend | npm.cmd run test:e2e -- --workers=2 | Eight Chrome tests passed in 10.0s with Vite started separately. Public routes, legal links, auth redirect, keyboard and five responsive widths. |

The PostgreSQL tests ran through the script in PowerShell. A subsequent log read in the calling shell used the wrong relative path because the script changed directories. The log was checked from the root and the script now restores the original location. The initial Playwright run printed eight successful cases but hung during server teardown. Starting Vite separately allowed a clean rerun. Authenticated collection journeys were tested at the API/service layer, not through the browser. The default FastAPI lifespan probe returned GET /live 200 and GET /health 503 with database OperationalError and Redis TimeoutError, then shut down. Readiness fixtures cover both 200 and 503.

## Local startup

Use Windows PowerShell in the repository root with Python 3.12, uv, Node/npm, Chrome, and the existing portable PostgreSQL/Redis distribution under the local CollectIQ tools directory. Preserve the existing root .env. A new checkout needs its own private settings, database credentials and a strong signing secret. The model artifact is ignored by Git and must be provisioned separately before inference tests.

~~~powershell
Set-Location backend
uv sync --frozen --group dev
Set-Location ..\frontend
npm.cmd ci
Set-Location ..
.\scripts\dev-services.ps1 start
.\scripts\dev-services.ps1 status
Set-Location backend
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
~~~

If Redis is unavailable, use .\scripts\dev-services.ps1 start -PostgresOnly for database-backed development. Readiness will remain degraded. Alternatively, on a Docker host with the intended local volume configuration, use docker compose up -d in place of the portable services. Do not run both on the same ports. Confirm the database target and back up existing data before applying migrations to any non-test environment.

In separate terminals, each starting at the repository root, run the following. Start the worker only when Redis is available.

~~~powershell
Set-Location frontend
npm.cmd run dev
~~~

~~~powershell
Set-Location backend
.\.venv\Scripts\python.exe -m celery -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=INFO
~~~

Open http://127.0.0.1:5173 and check http://127.0.0.1:8000/live and /health. Stop each foreground process with Ctrl+C, then stop only the local services started for this session. For the dedicated test cluster the test script handles shutdown automatically. The dependency installation commands are setup instructions; the review used installed dependencies.

## Files changed

- Root configuration and helpers — .env.example, scripts/dev-services.ps1, scripts/test-postgres.ps1.
- Backend relative to backend/app — main.py, core/config.py, core/security.py, database/session.py, services/audit.py, services/scope.py, services/collection_review.py, workers/celery_app.py.
- Routes — api/v1/agentiq.py, api/v1/imports.py, api/v1/operations.py, api/v1/recoveriq.py.
- Domain and providers — modules/ingestion/service.py, modules/receivables/service.py, agent/orchestrator.py, agent/providers/base.py, agent/schemas/extraction.py, messaging/channels.py, messaging/whatsapp.py, payments/providers/razorpay.py, payments/service.py.
- Backend migration configuration and tests — backend/migrations/env.py, backend/tests/conftest.py, test_api_integration.py, test_intelligence_and_leakage.py, test_phase1.py.
- Frontend — frontend/src/features/auth/AuthContext.tsx, frontend/src/pages/PaymentsPage.tsx, frontend/tests/App.test.tsx.
- Documentation — docs/collectiq-v2/PHASE_1_REPORT.md.

## Security limits and Phase 2 decision

Hold live rollout. Verify default service availability, a real Redis worker and retry path, live sandbox reconciliation, multilingual provider parsing, messaging consent at dispatch and callbacks before enabling automation. The task deliberately stops at manual review. Review direct payment-link policy thresholds and dispute closure permissions before enabling autonomous actions. Role tests verify targeted boundaries, not every route/role combination. Other open concerns include localStorage token exposure to same-origin scripts, process-local rate limiting, untested concurrent gateway load, and retention of sensitive conversation and webhook data. Restrict logs and access to these stores. No independent penetration test or production security certification is implied.

The isolated ledger and provider-fixture baseline can support further engineering once the remaining verification gates are accepted. No Phase 2 feature work was started.
