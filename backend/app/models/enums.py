from enum import StrEnum


class MembershipRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    FINANCE = "finance"
    VIEWER = "viewer"


class InvoiceStatus(StrEnum):
    DRAFT = "draft"
    ISSUED = "issued"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"
    OVERDUE = "overdue"
    DISPUTED = "disputed"
    WRITTEN_OFF = "written_off"
    CANCELLED = "cancelled"


class CreditNoteStatus(StrEnum):
    ACTIVE = "active"
    REVERSED = "reversed"


class PaymentMode(StrEnum):
    UPI = "upi"
    NEFT = "neft"
    RTGS = "rtgs"
    IMPS = "imps"
    CHEQUE = "cheque"
    CASH = "cash"
    CARD = "card"
    OTHER = "other"


class PaymentStatus(StrEnum):
    RECORDED = "recorded"
    REVERSED = "reversed"


class AllocationStatus(StrEnum):
    ACTIVE = "active"
    REVERSED = "reversed"


class ImportJobStatus(StrEnum):
    UPLOADED = "uploaded"
    PREVIEW_READY = "preview_ready"
    COMMITTED = "committed"
    FAILED = "failed"
    NEEDS_OCR = "needs_ocr"


class ImportSourcePreset(StrEnum):
    GENERIC = "generic"
    TALLY = "tally"
    ZOHO = "zoho"
    PDF = "pdf"


class ActorType(StrEnum):
    USER = "user"
    AGENT = "agent"
    SYSTEM = "system"
