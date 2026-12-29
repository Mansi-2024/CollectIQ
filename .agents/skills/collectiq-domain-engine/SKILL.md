---
name: collectiq-domain-engine
description: >-
  Use this skill whenever designing, implementing, modifying, or testing CollectIQ's
  core MSME receivables domain logic: invoice lifecycles, customer records, credit
  terms, payment allocations, partial payments, outstanding balance calculations,
  due dates, payment commitments (promises-to-pay), invoice disputes, collections
  workflows, aging buckets, Tally/Zoho/CSV/XLSX/PDF ingestion mapping, and
  multi-tenant data consistency.
---

# CollectIQ Domain Engine

This skill governs the financial and receivables business rules of **CollectIQ**
("Don't Chase Payments. Predict Them."), an AI-powered predictive receivables
intelligence and smart collections platform for Indian MSMEs (small manufacturers,
wholesalers, distributors, and B2B suppliers).

## Core Domain Model Rules

1. **Multi-Tenant Isolation (Non-Negotiable)**
   - Every tenant-owned entity (`customers`, `invoices`, `payments`, `payment_allocations`,
     `communications`, `commitments`, `disputes`, `follow_up_tasks`, `agent_runs`,
     `audit_logs`, `import_jobs`, `predictions`) MUST carry a non-null `organization_id`
     (UUID) foreign key referencing `organizations.id`.
   - Every repository query, service method, API endpoint, and AgentIQ tool MUST scope
     reads and writes by the authenticated user's `organization_id`. Never trust an
     `organization_id` passed only in a client payload without verifying membership.

2. **Monetary Arithmetic & Currency**
   - Store and calculate all monetary values using fixed-precision `DECIMAL(14, 2)`
     (PostgreSQL `NUMERIC(14, 2)`) and Python `Decimal`. NEVER use binary `float` for
     invoice amounts, taxes, payments, allocations, or balances.
   - Default currency is `INR` (ISO 4217). Format display values with Indian numbering
     (`₹12,45,000.00`) in the UI while keeping API/database values as exact numeric strings
     or decimal numbers with explicit `currency`.
   - Support GST-aware fields cleanly (`subtotal_amount`, `tax_amount`, `cgst_amount`,
     `sgst_amount`, `igst_amount`, `total_amount`, `tds_deducted_amount`).

3. **Invoice Lifecycle & Status Derivation**
   - Valid statuses: `draft`, `issued`, `partially_paid`, `paid`, `overdue`, `disputed`,
     `written_off`, `cancelled`.
   - Invoice `total_amount` is immutable once issued (adjust via credit/debit notes or
     explicitly audited correction workflows; never silently overwrite historical amounts).
   - **Outstanding Balance Formula (Single Source of Truth)**:
     `outstanding_amount = total_amount - credit_notes_amount - tds_deducted_amount - sum(active_payment_allocations.allocated_amount)`
   - Always assert `outstanding_amount >= 0` (unless tracked explicitly as an unallocated
     customer advance/credit on the payment/customer ledger, never a negative invoice balance).
   - Overdue calculation uses the tenant's business timezone (`Asia/Kolkata` by default):
     an invoice with `outstanding_amount > 0` and `status NOT IN ('draft','cancelled','written_off')`
     is overdue when `current_business_date > due_date`.
   - Days Past Due (`dpd`) = `max(0, (current_business_date - due_date).days)`.

4. **Customer Records & Credit Terms**
   - Capture Indian B2B identifiers optionally and validate format when present:
     `gstin` (15-char alphanumeric), `pan` (10-char), `phone_e164` (`+91...`), `state_code`.
   - Credit terms are expressed as `credit_terms_days` (e.g., 0, 15, 30, 45, 60, 90) and
     optional `credit_limit`. Compute `due_date = invoice_date + credit_terms_days`
     when not explicitly provided on import.
   - Track customer deduplication keys per organization (normalized GSTIN, normalized
     phone/email, fuzzy name match flagged for review rather than auto-merged).

5. **Payments & Partial Allocations**
   - Payments exist independently of invoices so one payment (NEFT/RTGS/UPI/Cheque) can
     settle multiple invoices, and one invoice can receive multiple partial payments.
   - Enforce transactional integrity (`SELECT ... FOR UPDATE` or optimistic locking on
     the invoice row) when creating or reversing `payment_allocations`:
     - `sum(allocations for payment) <= payment.amount`
     - `sum(allocations for invoice) <= invoice.outstanding_before_allocation`
   - Support `unallocated_amount` (on-account advances / excess remittance) explicitly.
   - Track payment mode (`upi`, `neft`, `rtgs`, `imps`, `cheque`, `cash`, `card`, `other`)
     and reference/UTR (`reference_number`) with idempotency constraints per organization.
   - Never delete financial records; use reversal entries (`status = 'reversed'`) with
     audit trail.

6. **Aging Buckets (Standard Receivables View)**
   - `Current` (not yet due, `dpd == 0` and `due_date >= today`)
   - `1–30 Days` (`1 <= dpd <= 30`)
   - `31–60 Days` (`31 <= dpd <= 60`)
   - `61–90 Days` (`61 <= dpd <= 90`)
   - `90+ Days` (`dpd > 90`)
   - Aging totals MUST reconcile exactly to the sum of `outstanding_amount` across
     eligible open invoices.

7. **Payment Commitments (Promises-to-Pay / PTP)**
   - A commitment records: `customer_id`, optional `invoice_id` (or list of linked invoices),
     `promised_amount`, `promised_date`, `source_communication_id`, `confidence`, and
     `status` (`pending`, `kept`, `partially_kept`, `broken`, `cancelled`).
   - Commitments MUST NOT reduce `outstanding_amount` or mark an invoice as paid.
   - Evaluate commitments automatically when payments are allocated or when
     `current_business_date > promised_date`.

8. **Invoice Disputes**
   - Categories: `pricing_mismatch`, `quantity_shortage`, `damaged_goods`,
     `quality_issue`, `tax_gst_mismatch`, `missing_documents`, `already_paid_claim`,
     `other`.
   - Statuses: `open`, `investigating`, `awaiting_customer`, `resolved`, `rejected`.
   - **Rule:** An open blocking dispute pauses automated collection escalation reminders
     for the disputed invoice until explicitly resolved or overridden by a human user.

9. **Data Ingestion & Mapping**
   - Support Tally CSV/XLSX, Zoho Books CSV/XLSX, generic CSV/XLSX, digital PDF invoices
     (`PyMuPDF` / `pdfplumber`), and optional OCR fallback (`Tesseract`) for scanned PDFs.
   - Always run a staged workflow: `upload -> parse -> auto-map columns -> validate rows -> preview issues -> commit transactionally`.
   - Reject malformed/untrusted files (validate extension, MIME/magic bytes, file size cap,
     disable spreadsheet formula execution/macros).
   - Provide row-level validation errors without crashing the entire import preview.

## Recommended Procedures

1. Before adding or changing a receivables workflow, verify how it affects
   `outstanding_amount`, `status`, `aging`, `commitments`, `disputes`, and `audit_logs`.
2. Wrap all multi-table financial writes (e.g., recording a payment + allocations +
   invoice status recalculation + commitment evaluation + audit log) in a single DB transaction.
3. Keep business calculations in dedicated domain service modules under
   `backend/app/modules/`, never inside FastAPI route handlers or React components.
4. Emit structured audit log events (`actor_type`: `user`/`agent`/`system`, `actor_id`,
   `action`, `entity_type`, `entity_id`, `before_summary`, `after_summary`, `created_at`).

## Do-Not-Do Rules

- Do NOT use floating-point math for money.
- Do NOT auto-mark invoices as paid from customer chat messages ("bhej diya", "paid").
  Treat those as `already_paid_claim` requiring UTR/bank verification or user reconciliation.
- Do NOT send automated escalation reminders on invoices with active blocking disputes.
- Do NOT delete payments, invoices, or audit logs; reverse or cancel them explicitly.
- Do NOT silently merge two customers with similar names without user confirmation.
- Do NOT leak records across `organization_id` boundaries.

## Testing Expectations

- Unit tests with `Decimal` edge cases: partial payments, multi-invoice payments,
  TDS deductions, overpayments/advances, cheque bounce/payment reversal, zero-amount
  guards, timezone boundary due dates (`Asia/Kolkata`).
- Integration tests verifying transactional rollback on invalid allocations and
  cross-tenant isolation (tenant A cannot read/mutate tenant B's invoices or payments).
- Reconciliation invariant test: sum of aging buckets == sum of open invoice balances.
