# Database Schema Specification

> **Status:** `Planned` (Database engine, SQLAlchemy 2.x, and Alembic are `Configured` in Phase 1. Business tables and migrations will be implemented in Prompt 2.)

## 1. Design Principles

- **Primary Keys:** UUID (`uuid4`) across all core tables to prevent sequential ID enumeration across tenants.
- **Tenant Isolation:** Every business table includes non-null `organization_id UUID REFERENCES organizations(id)`.
- **Monetary Precision:** `NUMERIC(14, 2)` exclusively—never `FLOAT`/`DOUBLE`. Default currency `INR`.
- **Timestamps:** `TIMESTAMPTZ` stored in UTC; business due-date and aging calculations evaluated in the organization timezone (default `Asia/Kolkata`).
- **Immutability:** Financial ledger rows (`invoices`, `payments`, `payment_allocations`, `audit_logs`) are never hard-deleted; use reversal/cancellation states.

## 2. Planned Core Entities

| Entity | Purpose | Key Relationships |
| :--- | :--- | :--- |
| `organizations` | MSME tenant profile, GSTIN, default timezone, reminder policy settings | Root tenant entity |
| `users` | Login identity, hashed password, status | Belongs to tenant(s) via `memberships` |
| `memberships` | `user_id` + `organization_id` + role (`owner`, `admin`, `finance`, `viewer`) | Enforces RBAC & tenant scoping |
| `customers` | B2B buyers with optional GSTIN, PAN, contact channels, credit terms, credit limit | Many-to-one `organizations` |
| `invoices` | Issued invoices, GST/tax breakdown, TDS, due date, status, source reference | Belongs to `organizations` & `customers` |
| `credit_notes` | Adjustments reducing invoice collectible amount | Belongs to `invoices` & `organizations` |
| `payments` | Incoming remittances (UPI/NEFT/RTGS/IMPS/Cheque/Cash), UTR, unallocated advance | Belongs to `organizations` & `customers` |
| `payment_allocations` | Join table linking `payments` <-> `invoices` with `allocated_amount` and status | Supports partial & multi-invoice settlements |
| `import_jobs` | Upload metadata, source type (Tally/Zoho/CSV/PDF), column mapping, row errors | Tracks staged ingestion |
| `communications` | Raw WhatsApp/SMS/email text (preserved verbatim), direction, channel, timestamp | Belongs to `customers` & optional `invoices` |
| `communication_extractions` | Structured intents, entities, amounts, resolved dates, language, confidence | Linked to `communications` |
| `payment_commitments` | Promises-to-pay (`promised_amount`, `promised_date`, `status`) | Linked to `customers`, optional `invoices` & `communications` |
| `disputes` | Category, description, blocking flag, resolution status | Linked to `invoices` & `customers` |
| `invoice_predictions` | PredictIQ output: calibrated late prob, expected delay, quantiles, version, drivers | Linked to `invoices` & `model_registry` |
| `customer_risk_profiles` | CustomerIQ snapshot: baseline stats, recent window, drift score, cold-start flag | Linked to `customers` |
| `model_registry` | Versioned ML artifacts, training window, metrics JSON, calibration method | Referenced by predictions |
| `follow_up_tasks` | Drafted reminders, approval status, scheduled time, channel, pause reason | Linked to `customers` & `invoices` |
| `agent_runs` | AgentIQ state machine records with idempotency key | Belongs to `organizations` |
| `agent_tool_calls` | Redacted args, output summary, status, latency for every tool invocation | Belongs to `agent_runs` |
| `audit_logs` | Immutable record of user/agent/system actions across financial & workflow entities | Belongs to `organizations` |

## 3. Financial Integrity Rules

1. **Balance Invariant:**
   `outstanding_amount = total_amount - credit_notes_amount - tds_deducted_amount - sum(active payment_allocations)`
2. **Allocation Caps (enforced transactionally with row locking):**
   - `sum(active allocations for payment) <= payment.amount`
   - `sum(active allocations for invoice) <= invoice.outstanding_before_allocation`
3. **Uniqueness Constraints:**
   - `(organization_id, invoice_number)` unique on `invoices` (excluding voided import drafts as specified).
   - `(organization_id, idempotency_key)` unique on payment creation and agent outbound actions.
   - `(organization_id, gstin)` unique where `gstin IS NOT NULL`.
4. **Indexes:** Composite indexes prefixed with `organization_id` (e.g., `(organization_id, status, due_date)`, `(organization_id, customer_id, invoice_date)`).
