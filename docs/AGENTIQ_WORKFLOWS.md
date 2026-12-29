# AgentIQ Workflows & Safety Architecture

> **Status:** `Planned` (Rules and skill established in Phase 1; runtime engine, provider adapters, and tools will be implemented in Prompts 2–3.)

## 1. Purpose

AgentIQ is CollectIQ's **context-aware, approval-gated collections workflow agent**—not a standalone chatbot. It transforms unstructured customer communications and invoice signals into validated commitments, disputes, and actionable follow-up drafts.

## 2. Core Components

1. **LLMProvider Abstraction (`Future integration` for live keys)**
   - Vendor-neutral interface returning structured Pydantic-validated payloads.
   - No hardcoded paid provider credentials; degrades transparently when unconfigured.
2. **Typed `ToolRegistry`**
   - Explicit permission tiers:
     - `read`: Tenant-scoped context retrieval (`get_customer_summary`, `get_open_invoices`, `get_active_disputes`, `get_invoice_prediction`).
     - `propose`: Draft creation (`draft_followup_message`, `propose_commitment`, `propose_dispute_ticket`).
     - `execute`: Mutating/external actions (`send_followup`, `create_payment_link`, `pause_escalation`) gated by policy & human approval.
   - Backend injects `ExecutionContext` (`organization_id`, `actor`, `role`, `correlation_id`). Zero SQL, shell, or arbitrary HTTP tools.
3. **Workflow State Machine**
   ```mermaid
   stateDiagram-v2
     [*] --> queued
     queued --> retrieving_context
     retrieving_context --> analyzing
     analyzing --> planning
     planning --> awaiting_approval
     planning --> needs_human_review
     awaiting_approval --> executing
     awaiting_approval --> cancelled
     executing --> completed
     executing --> failed
   ```

## 3. Hinglish, Hindi & English Communication Support

- Raw message text is stored verbatim alongside structured extraction records.
- Supports English, code-mixed Hinglish (Roman script), and Devanagari Hindi.
- Extracts **arrays of intents** (e.g., simultaneous `dispute_raised` + `payment_commitment`).
- Normalizes Indian monetary shorthand (`25k`, `1.5L`, `2 lac`, `₹45,000`) and resolves relative dates (`kal`, `parso`, `Monday tak`, `month end`) relative to the **message timestamp** in `Asia/Kolkata`.
- Low-confidence or ambiguous extractions route to `needs_human_review`.

## 4. Human Approval & Guardrails

Approval is mandatory before:
- Sending any external message (WhatsApp/SMS/email).
- Sending escalated/final-notice tones.
- Issuing payment links above tenant thresholds.
- Rejecting or closing customer disputes.
- Reconciling `already_paid_claim` messages without UTR/bank match.

Additional policy guards: quiet hours (`09:00–19:00 IST` default), follow-up frequency caps, opt-out flags, and automatic pause during open blocking disputes.

## 5. Security & Auditability

- **Prompt-Injection Defense:** Imported messages, PDFs, and emails are strictly untrusted data; authorization and tenant scoping are enforced deterministically in Python code.
- **Idempotency:** Every workflow execution carries an idempotency key.
- **Audit Log:** Every tool call logs redacted inputs, output summary, latency, status, and correlation ID.
