from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ExtractionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class IntentType(StrEnum):
    # Payment
    PAYMENT_COMMITMENT = "payment_commitment"
    PARTIAL_PAYMENT_COMMITMENT = "partial_payment_commitment"
    PAYMENT_COMPLETED_CLAIM = "payment_completed_claim"
    PAYMENT_DELAYED = "payment_delayed"
    PAYMENT_EXTENSION_REQUEST = "payment_extension_request"
    PAYMENT_FAILURE = "payment_failure"
    PAYMENT_METHOD_QUERY = "payment_method_query"
    # Disputes
    QUANTITY_MISMATCH = "quantity_mismatch"
    PRICE_MISMATCH = "price_mismatch"
    DAMAGED_GOODS = "damaged_goods"
    MISSING_GOODS = "missing_goods"
    QUALITY_ISSUE = "quality_issue"
    GST_TAX_DISCREPANCY = "gst_tax_discrepancy"
    DUPLICATE_INVOICE = "duplicate_invoice"
    MISSING_DOCUMENTATION = "missing_documentation"
    DELIVERY_ISSUE = "delivery_issue"
    GENERAL_INVOICE_DISPUTE = "general_invoice_dispute"
    # Other
    STATEMENT_REQUEST = "statement_request"
    INVOICE_COPY_REQUEST = "invoice_copy_request"
    CLARIFICATION = "clarification"
    ACKNOWLEDGEMENT = "acknowledgement"
    UNKNOWN = "unknown"


class ExtractedIntent(ExtractionModel):
    intent: IntentType
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_span: str = ""


class PromiseExtraction(ExtractionModel):
    amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    currency: str = "INR"
    raw_date_phrase: str | None = None
    resolved_date: date | None = None
    date_derivation_note: str | None = None
    is_partial: bool | None = None
    is_conditional: bool = False
    promise_expression: str | None = None
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)
    requires_human_review: bool = True
    supporting_text: str | None = None
    amount_source: str = "explicit_text"
    calculated_balance_note: str | None = None


class DisputeExtraction(ExtractionModel):
    category: str
    categories: list[str] = Field(default_factory=list)
    explanation: str
    disputed_amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    explicit_disputed_amount: Decimal | None = Field(
        default=None, gt=0, max_digits=14, decimal_places=2
    )
    disputed_quantity: Decimal | None = Field(default=None, gt=0)
    total_quantity_mentioned: Decimal | None = Field(default=None, gt=0)
    requested_resolution: str | None = None
    evidence_provided: bool = False
    supporting_text: str | None = None
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)
    requires_human_review: bool = True


class MessageAnalysisSchema(ExtractionModel):
    """Strict Pydantic schema enforced on every LLM message-analysis output."""

    language: str = Field(description="e.g. english, hindi, marathi, hinglish, mixed")
    normalized_text: str
    invoice_references: list[str] = Field(default_factory=list)
    intents: list[ExtractedIntent] = Field(default_factory=list)
    promises: list[PromiseExtraction] = Field(default_factory=list)
    disputes: list[DisputeExtraction] = Field(default_factory=list)
    urgency: str = "medium"
    uncertainty_notes: list[str] = Field(default_factory=list)
    requires_human_review: bool = True
    recommended_next_action: str = ""


class ProviderResponse(BaseModel):
    provider_name: str
    model_name: str
    raw_text: str
    parsed_json: dict[str, Any] | None = None
    token_usage: dict[str, int] = Field(default_factory=dict)
