import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, PlainSerializer, field_validator

from app.models.enums import InvoiceStatus, PaymentMode

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]{1}$")

# Serialize Decimal cleanly as fixed-precision decimal string (never binary float)
MoneyStr = Annotated[Decimal, PlainSerializer(lambda v: f"{v:.2f}", return_type=str)]


class PaginationMeta(BaseModel):
    total: int
    limit: int
    offset: int


class PaginatedResponse[T](BaseModel):
    items: list[T]
    pagination: PaginationMeta


# --- Customers ---


class CustomerCreate(BaseModel):
    display_name: str = Field(min_length=2, max_length=200)
    legal_name: str | None = Field(default=None, max_length=220)
    gstin: str | None = Field(default=None, max_length=15)
    pan: str | None = Field(default=None, max_length=10)
    email: EmailStr | None = None
    phone_e164: str | None = Field(default=None, max_length=20)
    state_code: str | None = Field(default=None, max_length=2)
    credit_terms_days: int = Field(default=30, ge=0, le=365)
    credit_limit: Decimal | None = Field(default=None, ge=Decimal("0"))
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("gstin")
    @classmethod
    def check_gstin(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        norm = value.strip().upper()
        if not GSTIN_RE.match(norm):
            raise ValueError("Invalid GSTIN format.")
        return norm

    @field_validator("pan")
    @classmethod
    def check_pan(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        norm = value.strip().upper()
        if not PAN_RE.match(norm):
            raise ValueError("Invalid PAN format.")
        return norm


class CustomerUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=200)
    legal_name: str | None = Field(default=None, max_length=220)
    gstin: str | None = Field(default=None, max_length=15)
    pan: str | None = Field(default=None, max_length=10)
    email: EmailStr | None = None
    phone_e164: str | None = Field(default=None, max_length=20)
    state_code: str | None = Field(default=None, max_length=2)
    credit_terms_days: int | None = Field(default=None, ge=0, le=365)
    credit_limit: Decimal | None = Field(default=None, ge=Decimal("0"))
    notes: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    display_name: str
    legal_name: str | None
    gstin: str | None
    pan: str | None
    email: str | None
    phone_e164: str | None
    state_code: str | None
    credit_terms_days: int
    credit_limit: MoneyStr | None
    notes: str | None
    is_active: bool
    open_invoices_count: int = 0
    outstanding_balance: MoneyStr = Decimal("0.00")
    overdue_balance: MoneyStr = Decimal("0.00")
    created_at: datetime
    updated_at: datetime


# --- Invoices & Credit Notes ---


class InvoiceCreate(BaseModel):
    customer_id: UUID
    invoice_number: str = Field(min_length=1, max_length=80)
    invoice_date: date
    due_date: date | None = None
    currency: str = Field(default="INR", min_length=3, max_length=3)
    subtotal_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    cgst_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    sgst_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    igst_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    tax_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    total_amount: Decimal | None = Field(default=None, gt=Decimal("0"))
    tds_deducted_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    status: InvoiceStatus = InvoiceStatus.ISSUED
    external_reference: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=2000)


class CreditNoteCreate(BaseModel):
    credit_note_number: str = Field(min_length=1, max_length=80)
    credit_note_date: date
    amount: Decimal = Field(gt=Decimal("0"))
    reason: str | None = Field(default=None, max_length=1000)


class CreditNoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    invoice_id: UUID
    credit_note_number: str
    credit_note_date: date
    amount: MoneyStr
    reason: str | None
    status: str
    created_at: datetime


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    customer_id: UUID
    customer_name: str = ""
    invoice_number: str
    invoice_date: date
    due_date: date
    currency: str
    subtotal_amount: MoneyStr
    cgst_amount: MoneyStr
    sgst_amount: MoneyStr
    igst_amount: MoneyStr
    tax_amount: MoneyStr
    total_amount: MoneyStr
    credit_notes_amount: MoneyStr
    tds_deducted_amount: MoneyStr
    paid_amount: MoneyStr
    outstanding_amount: MoneyStr
    status: str
    effective_status: str = ""
    days_past_due: int = 0
    aging_bucket: str = "settled"
    source: str
    external_reference: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


# --- Payments & Allocations ---


class AllocationItemInput(BaseModel):
    invoice_id: UUID
    allocated_amount: Decimal = Field(gt=Decimal("0"))


class PaymentCreate(BaseModel):
    customer_id: UUID
    payment_date: date
    amount: Decimal = Field(gt=Decimal("0"))
    currency: str = Field(default="INR", min_length=3, max_length=3)
    payment_mode: PaymentMode = PaymentMode.NEFT
    reference_number: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=2000)
    allocations: list[AllocationItemInput] = Field(default_factory=list)


class PaymentAllocateRequest(BaseModel):
    allocations: list[AllocationItemInput] = Field(min_length=1)


class ReversalRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class PaymentAllocationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    payment_id: UUID
    invoice_id: UUID
    invoice_number: str = ""
    allocated_amount: MoneyStr
    status: str
    reversed_at: datetime | None
    reversal_reason: str | None
    created_at: datetime


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    customer_id: UUID
    customer_name: str = ""
    payment_date: date
    amount: MoneyStr
    allocated_amount: MoneyStr
    unallocated_amount: MoneyStr
    currency: str
    payment_mode: str
    reference_number: str | None
    status: str
    notes: str | None
    reversed_at: datetime | None
    reversal_reason: str | None
    allocations: list[PaymentAllocationOut] = Field(default_factory=list)
    created_at: datetime


# --- Aging & Overview Summary ---


class AgingBucketSummary(BaseModel):
    bucket: str
    label: str
    invoice_count: int
    amount: MoneyStr


class ReceivablesOverviewOut(BaseModel):
    as_of_date: date
    timezone: str
    currency: str = "INR"
    total_customers: int
    open_invoices_count: int
    overdue_invoices_count: int
    total_outstanding: MoneyStr
    total_overdue: MoneyStr
    total_collected_mtd: MoneyStr
    total_unallocated_payments: MoneyStr
    aging_buckets: list[AgingBucketSummary]
    aging_reconciled: bool
