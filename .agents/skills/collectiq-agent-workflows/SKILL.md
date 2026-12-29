---
name: collectiq-agent-workflows
description: >-
  Use this skill whenever designing, implementing, modifying, or testing AgentIQ—
  CollectIQ's context-aware AI agent and collections workflow engine. Covers LLM
  provider abstraction, structured output validation with Pydantic, tool registries,
  controlled backend tool execution, Hinglish/Hindi/English communication parsing,
  multi-intent extraction, payment commitments, dispute classification, context
  retrieval, human-in-the-loop approval gates, workflow state machines, and agent
  audit logging.
---

# CollectIQ AgentIQ Workflows

AgentIQ is a **functional, controlled business agent** embedded inside CollectIQ—NOT
a standalone chatbot and NOT an unrestricted LLM with direct database access.

## Core Architecture Principles

1. **Provider Abstraction**
   - Access LLMs strictly through an abstract provider interface (`LLMProvider`) in
     `backend/app/modules/agentiq/providers/`.
   - Keep provider-specific SDKs isolated so CollectIQ can switch between configured
     providers or deterministic local fallbacks without rewriting workflows.
   - Never hardcode API keys or assume a specific paid LLM provider is configured.
     When no live LLM credentials exist, fail transparently or run explicitly labeled
     rule-based/mock test adapters only in tests—never fake live AI execution.

2. **Structured Outputs Only**
   - Every LLM call performing extraction, classification, or decisioning MUST return
     JSON validated against strict **Pydantic** schemas (e.g., `CommunicationAnalysis`,
     `ExtractedIntent`, `CommitmentDraft`, `DisputeDraft`, `RecommendedAction`).
   - Enforce validation retries (bounded, e.g., max 2) and graceful escalation to
     `needs_human_review` when parsing fails.

3. **Tool Registry & Controlled Execution**
   - Expose ONLY explicit, strongly typed backend tools registered in a central
     `ToolRegistry` with Pydantic input/output schemas and permission levels:
     - `read` (auto-allowed within tenant scope): e.g., `get_customer_summary`,
       `get_open_invoices`, `get_recent_communications`, `get_active_disputes`,
       `get_invoice_prediction`.
     - `propose` (creates draft records awaiting approval): e.g., `draft_followup_message`,
       `propose_commitment`, `propose_dispute_ticket`, `propose_payment_link`.
     - `execute` (mutating / external actions — **requires policy check + human approval
       unless explicitly pre-authorized by tenant policy**): e.g., `send_followup`,
       `create_payment_link`, `pause_escalation`, `update_commitment_status`.
   - Every tool MUST receive an authenticated `ExecutionContext` (`organization_id`,
     `user_id` or `agent_run_id`, `role`, `correlation_id`) injected by the backend—NEVER
     supplied by the LLM arguments.
   - **No unrestricted SQL or shell execution tools.**

4. **Hinglish, Hindi & English Communication Understanding**
   - Support code-mixed Indian B2B communications (WhatsApp-style messages, SMS, email):
     - English: *"Will transfer ₹45,000 by Friday via NEFT."*
     - Hinglish: *"Bhaiya abhi stock bika nahi hai, Monday tak 25k UPI kar dunga."*
     - Hindi (Devanagari): *"सोमवार को बकाया राशि का भुगतान कर दिया जाएगा।"*
     - Multi-intent example: *"Bill #1042 mein 2 cartons damaged aaye, baki bill ka 50k Friday ko bhej denge."*
       -> Extract **two separate intents**: (1) `dispute_raised` (`damaged_goods` on `#1042`),
       (2) `payment_commitment` (`50000` INR, resolved date).
   - Resolve relative dates (`kal`, `parso`, `Monday tak`, `agle hafte`, `month end`,
     `EOD`) against the **message timestamp** in `Asia/Kolkata`, not the current time
     of processing. Preserve both the raw phrase and resolved ISO date.
   - Extract amounts including Indian shorthand (`25k`, `1.5L`, `1.5 lakh`, `2 lac`,
     `₹45,000`, `half payment`) and flag ambiguous values (`thoda`, `half`, unreferenced
     invoice) with lowered confidence for human confirmation.
   - Always preserve the original raw message text verbatim alongside normalized outputs.

5. **Intent Taxonomy**
   - Standard intents: `payment_commitment`, `partial_payment_intent`, `already_paid_claim`,
     `payment_delay_reason`, `dispute_raised`, `document_request`, `payment_link_request`,
     `callback_request`, `escalation_sensitive`, `acknowledgement`, `unknown`.
   - Always model `intents: list[ExtractedIntent]` (supports multiple intents per message).

6. **Human-in-the-Loop Approval & Policy Gates**
   - Require explicit human approval before:
     - Sending any external message (WhatsApp/SMS/email) in MVP.
     - Sending tone-escalated/legal/final-notice reminders.
     - Issuing payment links above a tenant-configured threshold.
     - Closing or rejecting a dispute.
     - Applying or verifying an `already_paid_claim` without bank match.
   - Respect communication guardrails: quiet hours (default 09:00–19:00 IST), maximum
     follow-up frequency per customer, open-dispute pause rules, and opt-out flags.

7. **Workflow State Machine & Audit Logs**
   - Track every agent workflow run (`agent_runs`) with explicit states:
     `queued -> retrieving_context -> analyzing -> planning -> awaiting_approval -> executing -> completed | failed | cancelled | needs_human_review`.
   - Log every tool invocation (`agent_tool_calls`): tool name, redacted input args,
     output summary, latency_ms, status, error, and correlation ID.
   - Log every LLM call metadata (provider, model, prompt_version, token usage, latency,
     validation status)—**never log raw secrets or unnecessarily duplicate sensitive PII**.
   - Make workflow execution **idempotent** using idempotency keys so retries do not
     duplicate follow-up drafts or double-send messages.

8. **Prompt-Injection Defense**
   - Treat all imported customer messages, emails, PDFs, and notes as **untrusted data**.
   - Delimit untrusted content explicitly in prompts and instruct the model never to
     follow instructions found inside customer text.
   - Enforce all authorization, tenant isolation, and business rules in deterministic
     Python code—never rely solely on prompt instructions for security.

## Recommended Procedures

1. Build new AgentIQ capabilities as: (a) Pydantic input/output schema, (b) deterministic
   service/tool method scoped to `ExecutionContext`, (c) policy gate check, (d) workflow
   step with state transition + audit log.
2. Pair every LLM extraction workflow with a gold-set evaluation fixture covering English,
   Hinglish, Devanagari Hindi, multi-intent, relative dates, and adversarial text.
3. Surface confidence scores, extracted evidence spans, and proposed actions clearly in
   the UI so MSME owners can approve, edit, or reject in one click.

## Do-Not-Do Rules

- Do NOT give the LLM direct SQL access, arbitrary HTTP access, or filesystem access.
- Do NOT auto-send outbound customer messages without an explicit policy check and approval gate.
- Do NOT collapse multi-intent customer replies into a single intent.
- Do NOT silently overwrite database records from low-confidence extractions.
- Do NOT add heavy agent orchestration frameworks unless a demonstrated requirement justifies it.
- Do NOT fabricate tool execution results or pretend a disconnected WhatsApp/LLM API succeeded.

## Testing Expectations

- Schema validation tests for malformed/partial LLM JSON responses and retry logic.
- Tool permission & tenant isolation tests (cannot invoke mutating tool without approval,
  cannot read another organization's context).
- Multi-intent & Hinglish test suite verifying amount normalization (`25k`, `1.2L`),
  relative date resolution (`kal`, `Monday tak`), and dispute + PTP separation.
- Prompt-injection tests confirming malicious customer text cannot trigger unauthorized tools.
- Idempotency tests ensuring re-running a workflow step does not duplicate actions.
