from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import CollectIQError, ConflictError, NotFoundError
from app.models.enums import (
    AllocationStatus,
    CreditNoteStatus,
    InvoiceStatus,
    PaymentStatus,
)
from app.models.receivables import (
    CreditNote,
    Customer,
    Invoice,
    Payment,
    PaymentAllocation,
)
from app.modules.receivables.money import (
    ZERO,
    aging_bucket,
    business_today,
    calculate_dpd,
    to_money,
)
from app.schemas.receivables import (
    AgingBucketSummary,
    AllocationItemInput,
    CreditNoteCreate,
    CustomerCreate,
    CustomerOut,
    CustomerUpdate,
    InvoiceCreate,
    InvoiceOut,
    PaymentAllocationOut,
    PaymentCreate,
    PaymentOut,
    ReceivablesOverviewOut,
)
from app.services.audit import record_audit_log

TERMINAL_INACTIVE_STATUSES = {
    InvoiceStatus.DRAFT.value,
    InvoiceStatus.CANCELLED.value,
    InvoiceStatus.WRITTEN_OFF.value,
}


def compute_invoice_financials(
    db: Session,
    invoice: Invoice,
) -> tuple[Decimal, Decimal, Decimal]:
    """Single source of truth for invoice balance from ledger records."""
    cn_sum = db.execute(
        select(func.coalesce(func.sum(CreditNote.amount), ZERO)).where(
            CreditNote.organization_id == invoice.organization_id,
            CreditNote.invoice_id == invoice.id,
            CreditNote.status == CreditNoteStatus.ACTIVE.value,
        )
    ).scalar_one()
    alloc_sum = db.execute(
        select(func.coalesce(func.sum(PaymentAllocation.allocated_amount), ZERO)).where(
            PaymentAllocation.organization_id == invoice.organization_id,
            PaymentAllocation.invoice_id == invoice.id,
            PaymentAllocation.status == AllocationStatus.ACTIVE.value,
        )
    ).scalar_one()

    credit_notes_amount = to_money(cn_sum)
    paid_amount = to_money(alloc_sum)
    tds_amount = to_money(invoice.tds_deducted_amount)
    total_amount = to_money(invoice.total_amount)
    outstanding_amount = total_amount - credit_notes_amount - tds_amount - paid_amount
    if outstanding_amount < ZERO:
        raise ConflictError(
            f"Invoice {invoice.invoice_number} balance cannot be negative ({outstanding_amount})."
        )
    return credit_notes_amount, paid_amount, outstanding_amount


def derive_invoice_status(invoice: Invoice, as_of_date) -> str:  # type: ignore[no-untyped-def]
    if invoice.status in {
        InvoiceStatus.DRAFT.value,
        InvoiceStatus.CANCELLED.value,
        InvoiceStatus.WRITTEN_OFF.value,
    }:
        return invoice.status
    if invoice.outstanding_amount <= ZERO:
        return InvoiceStatus.PAID.value
    if invoice.status == InvoiceStatus.DISPUTED.value:
        return InvoiceStatus.DISPUTED.value
    if invoice.paid_amount > ZERO:
        return InvoiceStatus.PARTIALLY_PAID.value
    if as_of_date > invoice.due_date:
        return InvoiceStatus.OVERDUE.value
    return InvoiceStatus.ISSUED.value


def recalculate_invoice_and_save(
    db: Session,
    invoice: Invoice,
    *,
    timezone_name: str = "Asia/Kolkata",
) -> Invoice:
    credit_notes_amount, paid_amount, outstanding_amount = compute_invoice_financials(db, invoice)
    invoice.credit_notes_amount = credit_notes_amount
    invoice.paid_amount = paid_amount
    invoice.outstanding_amount = outstanding_amount
    invoice.status = derive_invoice_status(invoice, business_today(timezone_name))
    db.flush()
    return invoice


def serialize_invoice(
    invoice: Invoice,
    *,
    customer_name: str,
    timezone_name: str = "Asia/Kolkata",
) -> InvoiceOut:
    today = business_today(timezone_name)
    is_collectible = invoice.status not in TERMINAL_INACTIVE_STATUSES
    eff_status = derive_invoice_status(invoice, today)
    out_amt = invoice.outstanding_amount if is_collectible else ZERO
    dpd = calculate_dpd(invoice.due_date, today, out_amt)
    bucket = aging_bucket(invoice.due_date, today, out_amt)
    return InvoiceOut(
        id=invoice.id,
        organization_id=invoice.organization_id,
        customer_id=invoice.customer_id,
        customer_name=customer_name,
        invoice_number=invoice.invoice_number,
        invoice_date=invoice.invoice_date,
        due_date=invoice.due_date,
        currency=invoice.currency,
        subtotal_amount=invoice.subtotal_amount,
        cgst_amount=invoice.cgst_amount,
        sgst_amount=invoice.sgst_amount,
        igst_amount=invoice.igst_amount,
        tax_amount=invoice.tax_amount,
        total_amount=invoice.total_amount,
        credit_notes_amount=invoice.credit_notes_amount,
        tds_deducted_amount=invoice.tds_deducted_amount,
        paid_amount=invoice.paid_amount,
        outstanding_amount=invoice.outstanding_amount,
        status=invoice.status,
        effective_status=eff_status,
        days_past_due=dpd,
        aging_bucket=bucket,
        source=invoice.source,
        external_reference=invoice.external_reference,
        notes=invoice.notes,
        created_at=invoice.created_at,
        updated_at=invoice.updated_at,
    )


def serialize_customer(
    db: Session,
    customer: Customer,
    *,
    timezone_name: str = "Asia/Kolkata",
) -> CustomerOut:
    today = business_today(timezone_name)
    rows = db.execute(
        select(Invoice.outstanding_amount, Invoice.due_date, Invoice.status).where(
            Invoice.organization_id == customer.organization_id,
            Invoice.customer_id == customer.id,
            Invoice.outstanding_amount > ZERO,
            Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES),
        )
    ).all()
    open_count = len(rows)
    outstanding = sum((to_money(r[0]) for r in rows), ZERO)
    overdue = sum((to_money(r[0]) for r in rows if today > r[1]), ZERO)
    return CustomerOut(
        id=customer.id,
        organization_id=customer.organization_id,
        display_name=customer.display_name,
        legal_name=customer.legal_name,
        gstin=customer.gstin,
        pan=customer.pan,
        email=customer.email,
        phone_e164=customer.phone_e164,
        state_code=customer.state_code,
        credit_terms_days=customer.credit_terms_days,
        credit_limit=customer.credit_limit,
        notes=customer.notes,
        is_active=customer.is_active,
        open_invoices_count=open_count,
        outstanding_balance=outstanding,
        overdue_balance=overdue,
        created_at=customer.created_at,
        updated_at=customer.updated_at,
    )


# --- Customers ---


def create_customer(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    payload: CustomerCreate,
    request_id: str | None = None,
) -> Customer:
    if payload.gstin:
        dup = db.execute(
            select(Customer).where(
                Customer.organization_id == organization_id,
                Customer.gstin == payload.gstin,
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError(f"A customer with GSTIN {payload.gstin} already exists.")

    customer = Customer(
        organization_id=organization_id,
        display_name=payload.display_name.strip(),
        legal_name=payload.legal_name.strip() if payload.legal_name else None,
        gstin=payload.gstin,
        pan=payload.pan,
        email=str(payload.email).lower() if payload.email else None,
        phone_e164=payload.phone_e164.strip() if payload.phone_e164 else None,
        state_code=payload.state_code.strip().upper() if payload.state_code else None,
        credit_terms_days=payload.credit_terms_days,
        credit_limit=to_money(payload.credit_limit) if payload.credit_limit is not None else None,
        notes=payload.notes,
    )
    db.add(customer)
    db.flush()
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="customer.created",
        entity_type="customer",
        entity_id=customer.id,
        request_id=request_id,
        after_summary={"display_name": customer.display_name, "gstin": customer.gstin},
    )
    db.commit()
    db.refresh(customer)
    return customer


def update_customer(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    customer_id: UUID,
    payload: CustomerUpdate,
    request_id: str | None = None,
) -> Customer:
    customer = db.execute(
        select(Customer).where(
            Customer.id == customer_id,
            Customer.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if customer is None:
        raise NotFoundError("Customer not found.")

    updates = payload.model_dump(exclude_unset=True)
    if "credit_limit" in updates and updates["credit_limit"] is not None:
        updates["credit_limit"] = to_money(updates["credit_limit"])
    if "gstin" in updates and updates["gstin"]:
        norm_gstin = updates["gstin"].strip().upper()
        dup = db.execute(
            select(Customer).where(
                Customer.organization_id == organization_id,
                Customer.gstin == norm_gstin,
                Customer.id != customer_id,
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError(f"Another customer already uses GSTIN {norm_gstin}.")
        updates["gstin"] = norm_gstin

    before = {
        "display_name": customer.display_name,
        "credit_terms_days": customer.credit_terms_days,
    }
    for key, value in updates.items():
        setattr(customer, key, value)
    db.flush()
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="customer.updated",
        entity_type="customer",
        entity_id=customer.id,
        request_id=request_id,
        before_summary=before,
        after_summary={
            "display_name": customer.display_name,
            "credit_terms_days": customer.credit_terms_days,
        },
    )
    db.commit()
    db.refresh(customer)
    return customer


# --- Invoices ---


def create_invoice(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    payload: InvoiceCreate,
    timezone_name: str = "Asia/Kolkata",
    source: str = "manual",
    request_id: str | None = None,
    commit: bool = True,
) -> Invoice:
    customer = db.execute(
        select(Customer).where(
            Customer.id == payload.customer_id,
            Customer.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if customer is None:
        raise NotFoundError("Customer not found in this organization.")

    inv_num = payload.invoice_number.strip()
    dup = db.execute(
        select(Invoice).where(
            Invoice.organization_id == organization_id,
            Invoice.invoice_number == inv_num,
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictError(f"Invoice number '{inv_num}' already exists.")

    cgst = to_money(payload.cgst_amount)
    sgst = to_money(payload.sgst_amount)
    igst = to_money(payload.igst_amount)
    tax = to_money(payload.tax_amount) if payload.tax_amount is not None else cgst + sgst + igst
    subtotal = to_money(payload.subtotal_amount)

    if payload.total_amount is not None:
        total = to_money(payload.total_amount)
        if subtotal == ZERO and total > ZERO:
            subtotal = max(ZERO, total - tax)
    else:
        total = subtotal + tax

    if total <= ZERO:
        raise CollectIQError(
            "Invoice total amount must be greater than zero.", code="INVALID_AMOUNT"
        )

    tds = to_money(payload.tds_deducted_amount)
    if tds > total:
        raise CollectIQError(
            "TDS deducted cannot exceed invoice total amount.", code="INVALID_AMOUNT"
        )

    due_date = payload.due_date or (
        payload.invoice_date + timedelta(days=customer.credit_terms_days)
    )
    if due_date < payload.invoice_date:
        raise CollectIQError("Due date cannot be earlier than invoice date.", code="INVALID_DATE")

    outstanding = total - tds
    invoice = Invoice(
        organization_id=organization_id,
        customer_id=customer.id,
        invoice_number=inv_num,
        invoice_date=payload.invoice_date,
        due_date=due_date,
        currency=payload.currency.upper(),
        subtotal_amount=subtotal,
        cgst_amount=cgst,
        sgst_amount=sgst,
        igst_amount=igst,
        tax_amount=tax,
        total_amount=total,
        credit_notes_amount=ZERO,
        tds_deducted_amount=tds,
        paid_amount=ZERO,
        outstanding_amount=outstanding,
        status=payload.status.value,
        source=source,
        external_reference=payload.external_reference,
        notes=payload.notes,
        created_by_user_id=actor_id,
    )
    invoice.status = derive_invoice_status(invoice, business_today(timezone_name))
    db.add(invoice)
    db.flush()
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="invoice.created",
        entity_type="invoice",
        entity_id=invoice.id,
        request_id=request_id,
        after_summary={
            "invoice_number": invoice.invoice_number,
            "total_amount": str(invoice.total_amount),
            "due_date": invoice.due_date.isoformat(),
            "source": source,
        },
    )
    if commit:
        db.commit()
        db.refresh(invoice)
    return invoice


def cancel_invoice(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    invoice_id: UUID,
    reason: str,
    request_id: str | None = None,
) -> Invoice:
    invoice = db.execute(
        select(Invoice)
        .where(Invoice.id == invoice_id, Invoice.organization_id == organization_id)
        .with_for_update()
    ).scalar_one_or_none()
    if invoice is None:
        raise NotFoundError("Invoice not found.")
    if invoice.status == InvoiceStatus.CANCELLED.value:
        raise ConflictError("Invoice is already cancelled.")
    if invoice.paid_amount > ZERO:
        raise ConflictError("Reverse active payment allocations before cancelling this invoice.")

    before = {"status": invoice.status, "outstanding_amount": str(invoice.outstanding_amount)}
    invoice.status = InvoiceStatus.CANCELLED.value
    invoice.outstanding_amount = ZERO
    db.flush()
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="invoice.cancelled",
        entity_type="invoice",
        entity_id=invoice.id,
        request_id=request_id,
        before_summary=before,
        after_summary={"status": invoice.status, "reason": reason},
    )
    db.commit()
    db.refresh(invoice)
    return invoice


def add_credit_note(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    invoice_id: UUID,
    payload: CreditNoteCreate,
    timezone_name: str = "Asia/Kolkata",
    request_id: str | None = None,
) -> CreditNote:
    invoice = db.execute(
        select(Invoice)
        .where(Invoice.id == invoice_id, Invoice.organization_id == organization_id)
        .with_for_update()
    ).scalar_one_or_none()
    if invoice is None:
        raise NotFoundError("Invoice not found.")
    if invoice.status in TERMINAL_INACTIVE_STATUSES:
        raise ConflictError(f"Cannot issue credit note for {invoice.status} invoice.")

    amount = to_money(payload.amount)
    if amount > invoice.outstanding_amount:
        raise ConflictError(
            f"Credit note amount ({amount}) exceeds outstanding ({invoice.outstanding_amount})."
        )

    cn_num = payload.credit_note_number.strip()
    dup = db.execute(
        select(CreditNote).where(
            CreditNote.organization_id == organization_id,
            CreditNote.credit_note_number == cn_num,
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictError(f"Credit note number '{cn_num}' already exists.")

    credit_note = CreditNote(
        organization_id=organization_id,
        invoice_id=invoice.id,
        customer_id=invoice.customer_id,
        credit_note_number=cn_num,
        credit_note_date=payload.credit_note_date,
        amount=amount,
        reason=payload.reason,
        status=CreditNoteStatus.ACTIVE.value,
        created_by_user_id=actor_id,
    )
    db.add(credit_note)
    db.flush()
    recalculate_invoice_and_save(db, invoice, timezone_name=timezone_name)
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="credit_note.created",
        entity_type="credit_note",
        entity_id=credit_note.id,
        request_id=request_id,
        after_summary={
            "invoice_number": invoice.invoice_number,
            "amount": str(amount),
            "invoice_outstanding": str(invoice.outstanding_amount),
        },
    )
    db.commit()
    db.refresh(credit_note)
    return credit_note


# --- Payments & Transactional Allocations ---


def _apply_allocations(
    db: Session,
    *,
    payment: Payment,
    allocations: list[AllocationItemInput],
    actor_id: UUID | None,
    timezone_name: str,
) -> None:
    if payment.status != PaymentStatus.RECORDED.value:
        raise ConflictError("Cannot allocate a reversed payment.")

    seen_invoices: set[UUID] = set()
    requested_total = ZERO
    for item in allocations:
        if item.invoice_id in seen_invoices:
            raise CollectIQError(
                "Duplicate invoice ID in allocation list.", code="DUPLICATE_ALLOCATION"
            )
        seen_invoices.add(item.invoice_id)
        requested_total += to_money(item.allocated_amount)

    if requested_total > payment.unallocated_amount:
        raise ConflictError(
            f"Allocation total ({requested_total}) exceeds "
            f"payment unallocated balance ({payment.unallocated_amount})."
        )

    for item in sorted(allocations, key=lambda row: str(row.invoice_id)):
        alloc_amt = to_money(item.allocated_amount)
        if alloc_amt <= ZERO:
            raise CollectIQError("Allocation must be at least one paise.")
        invoice = db.execute(
            select(Invoice)
            .where(
                Invoice.id == item.invoice_id,
                Invoice.organization_id == payment.organization_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if invoice is None:
            raise NotFoundError(f"Invoice {item.invoice_id} not found.")
        if invoice.currency != payment.currency:
            raise ConflictError("Payment and invoice currencies must match.")
        if invoice.customer_id != payment.customer_id:
            raise ConflictError("Payment and invoice must belong to the same customer.")
        if invoice.status in TERMINAL_INACTIVE_STATUSES:
            raise ConflictError(f"Cannot allocate payment to {invoice.status} invoice.")
        if alloc_amt > invoice.outstanding_amount:
            raise ConflictError(
                f"Allocation ({alloc_amt}) exceeds invoice {invoice.invoice_number} "
                f"outstanding balance ({invoice.outstanding_amount})."
            )

        allocation = PaymentAllocation(
            organization_id=payment.organization_id,
            payment_id=payment.id,
            invoice_id=invoice.id,
            allocated_amount=alloc_amt,
            status=AllocationStatus.ACTIVE.value,
            allocated_by_user_id=actor_id,
        )
        db.add(allocation)
        db.flush()
        recalculate_invoice_and_save(db, invoice, timezone_name=timezone_name)
        from app.models.collection_planner import CollectionGoalAllocation

        goal_allocs = (
            db.execute(
                select(CollectionGoalAllocation)
                .where(
                    CollectionGoalAllocation.organization_id == payment.organization_id,
                    CollectionGoalAllocation.invoice_id == invoice.id,
                    CollectionGoalAllocation.status == "active",
                )
                .order_by(CollectionGoalAllocation.created_at.asc())
            )
            .scalars()
            .all()
        )
        rem_credit = alloc_amt
        for ga in goal_allocs:
            if rem_credit <= ZERO:
                break
            room = max(ZERO, to_money(ga.allocated_amount - ga.verified_received_amount))
            take = min(room, rem_credit)
            if take > ZERO:
                ga.verified_received_amount = to_money(ga.verified_received_amount + take)
                rem_credit = to_money(rem_credit - take)

        from app.modules.disputes.service import record_payment_on_disputed_invoice

        record_payment_on_disputed_invoice(
            db,
            organization_id=payment.organization_id,
            invoice_id=invoice.id,
            amount=alloc_amt,
            is_reversal=False,
            actor_id=actor_id,
        )

    recalculate_payment_totals(db, payment)


def recalculate_payment_totals(db: Session, payment: Payment) -> None:
    active_sum = db.execute(
        select(func.coalesce(func.sum(PaymentAllocation.allocated_amount), ZERO)).where(
            PaymentAllocation.organization_id == payment.organization_id,
            PaymentAllocation.payment_id == payment.id,
            PaymentAllocation.status == AllocationStatus.ACTIVE.value,
        )
    ).scalar_one()
    allocated = to_money(active_sum)
    amount = to_money(payment.amount)
    unallocated = amount - allocated
    if unallocated < ZERO:
        raise ConflictError("Payment allocated total exceeds payment amount.")
    payment.allocated_amount = allocated
    payment.unallocated_amount = unallocated
    db.flush()


def record_payment(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID | None,
    payload: PaymentCreate,
    commit: bool = True,
    idempotency_key: str | None = None,
    timezone_name: str = "Asia/Kolkata",
    request_id: str | None = None,
) -> Payment:
    if idempotency_key:
        # Serialize concurrent retries before querying the unique organization/key pair.
        if db.get_bind().dialect.name == "postgresql":
            from sqlalchemy import text

            db.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                {"key": f"{organization_id}:{idempotency_key}"},
            )
        existing = db.execute(
            select(Payment).where(
                Payment.organization_id == organization_id,
                Payment.idempotency_key == idempotency_key,
            )
        ).scalar_one_or_none()
        if existing is not None:
            if (
                existing.customer_id != payload.customer_id
                or existing.amount != to_money(payload.amount)
                or existing.currency != payload.currency.upper()
                or existing.payment_date != payload.payment_date
                or existing.payment_mode != payload.payment_mode.value
                or existing.reference_number
                != (payload.reference_number.strip() if payload.reference_number else None)
            ):
                raise ConflictError("Payment key already used for a different transaction.")
            if payload.allocations:
                stored = db.execute(
                    select(PaymentAllocation.invoice_id, PaymentAllocation.allocated_amount).where(
                        PaymentAllocation.organization_id == organization_id,
                        PaymentAllocation.payment_id == existing.id,
                    )
                ).all()
                if sorted((row.invoice_id, row.allocated_amount) for row in stored) != sorted(
                    (item.invoice_id, to_money(item.allocated_amount))
                    for item in payload.allocations
                ):
                    raise ConflictError("Payment key already used with different allocations.")
            return existing

    customer = db.execute(
        select(Customer).where(
            Customer.id == payload.customer_id,
            Customer.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if customer is None:
        raise NotFoundError("Customer not found in this organization.")

    amount = to_money(payload.amount)
    payment = Payment(
        organization_id=organization_id,
        customer_id=customer.id,
        payment_date=payload.payment_date,
        amount=amount,
        allocated_amount=ZERO,
        unallocated_amount=amount,
        currency=payload.currency.upper(),
        payment_mode=payload.payment_mode.value,
        reference_number=payload.reference_number.strip() if payload.reference_number else None,
        status=PaymentStatus.RECORDED.value,
        idempotency_key=idempotency_key,
        notes=payload.notes,
        recorded_by_user_id=actor_id,
    )
    db.add(payment)
    db.flush()

    if payload.allocations:
        _apply_allocations(
            db,
            payment=payment,
            allocations=payload.allocations,
            actor_id=actor_id,
            timezone_name=timezone_name,
        )

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="payment.recorded",
        entity_type="payment",
        entity_id=payment.id,
        request_id=request_id,
        after_summary={
            "amount": str(payment.amount),
            "allocated_amount": str(payment.allocated_amount),
            "unallocated_amount": str(payment.unallocated_amount),
            "mode": payment.payment_mode,
            "reference_number": payment.reference_number,
        },
    )
    if commit:
        db.commit()
        db.refresh(payment)
    else:
        db.flush()
    return payment


def allocate_payment(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    payment_id: UUID,
    allocations: list[AllocationItemInput],
    timezone_name: str = "Asia/Kolkata",
    request_id: str | None = None,
) -> Payment:
    payment = db.execute(
        select(Payment)
        .where(Payment.id == payment_id, Payment.organization_id == organization_id)
        .with_for_update()
    ).scalar_one_or_none()
    if payment is None:
        raise NotFoundError("Payment not found.")

    before = {
        "allocated_amount": str(payment.allocated_amount),
        "unallocated_amount": str(payment.unallocated_amount),
    }
    _apply_allocations(
        db,
        payment=payment,
        allocations=allocations,
        actor_id=actor_id,
        timezone_name=timezone_name,
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="payment.allocated",
        entity_type="payment",
        entity_id=payment.id,
        request_id=request_id,
        before_summary=before,
        after_summary={
            "allocated_amount": str(payment.allocated_amount),
            "unallocated_amount": str(payment.unallocated_amount),
        },
    )
    db.commit()
    db.refresh(payment)
    return payment


def reverse_payment(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    payment_id: UUID,
    reason: str,
    timezone_name: str = "Asia/Kolkata",
    request_id: str | None = None,
) -> Payment:
    payment = db.execute(
        select(Payment)
        .where(Payment.id == payment_id, Payment.organization_id == organization_id)
        .with_for_update()
    ).scalar_one_or_none()
    if payment is None:
        raise NotFoundError("Payment not found.")
    if payment.status == PaymentStatus.REVERSED.value:
        raise ConflictError("Payment is already reversed.")

    now = datetime.now(UTC)
    active_allocs = (
        db.execute(
            select(PaymentAllocation)
            .where(
                PaymentAllocation.organization_id == organization_id,
                PaymentAllocation.payment_id == payment.id,
                PaymentAllocation.status == AllocationStatus.ACTIVE.value,
            )
            .with_for_update()
        )
        .scalars()
        .all()
    )

    affected_invoice_ids: set[UUID] = set()
    reversed_by_inv: dict[UUID, Decimal] = {}
    for alloc in active_allocs:
        alloc.status = AllocationStatus.REVERSED.value
        alloc.reversed_at = now
        alloc.reversal_reason = reason
        affected_invoice_ids.add(alloc.invoice_id)
        reversed_by_inv[alloc.invoice_id] = to_money(
            reversed_by_inv.get(alloc.invoice_id, ZERO) + to_money(alloc.allocated_amount)
        )
    db.flush()

    from app.models.collection_planner import CollectionGoalAllocation

    for inv_id, rev_amt in reversed_by_inv.items():
        goal_allocs = (
            db.execute(
                select(CollectionGoalAllocation)
                .where(
                    CollectionGoalAllocation.organization_id == organization_id,
                    CollectionGoalAllocation.invoice_id == inv_id,
                    CollectionGoalAllocation.status == "active",
                )
                .order_by(CollectionGoalAllocation.created_at.desc())
            )
            .scalars()
            .all()
        )
        rem_rev = rev_amt
        for ga in goal_allocs:
            if rem_rev <= ZERO:
                break
            deduct = min(to_money(ga.verified_received_amount), rem_rev)
            if deduct > ZERO:
                ga.verified_received_amount = to_money(ga.verified_received_amount - deduct)
                rem_rev = to_money(rem_rev - deduct)

    for inv_id in affected_invoice_ids:
        inv = db.execute(
            select(Invoice)
            .where(Invoice.id == inv_id, Invoice.organization_id == organization_id)
            .with_for_update()
        ).scalar_one()
        recalculate_invoice_and_save(db, inv, timezone_name=timezone_name)
        from app.modules.disputes.service import record_payment_on_disputed_invoice

        record_payment_on_disputed_invoice(
            db,
            organization_id=organization_id,
            invoice_id=inv_id,
            amount=reversed_by_inv.get(inv_id, ZERO),
            is_reversal=True,
            actor_id=actor_id,
        )

    payment.status = PaymentStatus.REVERSED.value
    payment.allocated_amount = ZERO
    payment.unallocated_amount = ZERO
    payment.reversed_at = now
    payment.reversal_reason = reason
    db.flush()

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="payment.reversed",
        entity_type="payment",
        entity_id=payment.id,
        request_id=request_id,
        after_summary={
            "status": payment.status,
            "reason": reason,
            "reversed_allocations": len(active_allocs),
        },
    )
    db.commit()
    db.refresh(payment)
    return payment


def serialize_payment(db: Session, payment: Payment) -> PaymentOut:
    customer_name = (
        db.execute(
            select(Customer.display_name).where(
                Customer.id == payment.customer_id,
                Customer.organization_id == payment.organization_id,
            )
        ).scalar_one_or_none()
        or ""
    )
    rows = db.execute(
        select(PaymentAllocation, Invoice.invoice_number)
        .join(Invoice, Invoice.id == PaymentAllocation.invoice_id)
        .where(
            PaymentAllocation.organization_id == payment.organization_id,
            PaymentAllocation.payment_id == payment.id,
        )
        .order_by(PaymentAllocation.created_at.asc())
    ).all()
    return PaymentOut(
        id=payment.id,
        organization_id=payment.organization_id,
        customer_id=payment.customer_id,
        customer_name=customer_name,
        payment_date=payment.payment_date,
        amount=payment.amount,
        allocated_amount=payment.allocated_amount,
        unallocated_amount=payment.unallocated_amount,
        currency=payment.currency,
        payment_mode=payment.payment_mode,
        reference_number=payment.reference_number,
        status=payment.status,
        notes=payment.notes,
        reversed_at=payment.reversed_at,
        reversal_reason=payment.reversal_reason,
        allocations=[
            PaymentAllocationOut(
                id=a.id,
                payment_id=a.payment_id,
                invoice_id=a.invoice_id,
                invoice_number=inv_num,
                allocated_amount=a.allocated_amount,
                status=a.status,
                reversed_at=a.reversed_at,
                reversal_reason=a.reversal_reason,
                created_at=a.created_at,
            )
            for a, inv_num in rows
        ],
        created_at=payment.created_at,
    )


# --- Aging & Overview ---


def get_receivables_overview(
    db: Session,
    *,
    organization_id: UUID,
    timezone_name: str = "Asia/Kolkata",
) -> ReceivablesOverviewOut:
    today = business_today(timezone_name)
    month_start = today.replace(day=1)

    total_customers = int(
        db.execute(
            select(func.count(Customer.id)).where(
                Customer.organization_id == organization_id,
                Customer.is_active.is_(True),
            )
        ).scalar_one()
    )

    open_invoices = db.execute(
        select(Invoice.due_date, Invoice.outstanding_amount).where(
            Invoice.organization_id == organization_id,
            Invoice.outstanding_amount > ZERO,
            Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES),
        )
    ).all()

    buckets_order = [
        ("current", "Current (Not Due)"),
        ("1_30", "1–30 Days"),
        ("31_60", "31–60 Days"),
        ("61_90", "61–90 Days"),
        ("90_plus", "90+ Days"),
    ]
    bucket_totals: dict[str, Decimal] = {k: ZERO for k, _ in buckets_order}
    bucket_counts: dict[str, int] = {k: 0 for k, _ in buckets_order}

    total_outstanding = ZERO
    total_overdue = ZERO
    overdue_count = 0

    for due_date, outstanding_raw in open_invoices:
        amt = to_money(outstanding_raw)
        total_outstanding += amt
        b_key = aging_bucket(due_date, today, amt)
        bucket_totals[b_key] += amt
        bucket_counts[b_key] += 1
        if today > due_date:
            total_overdue += amt
            overdue_count += 1

    aging_buckets = [
        AgingBucketSummary(
            bucket=key,
            label=label,
            invoice_count=bucket_counts[key],
            amount=bucket_totals[key],
        )
        for key, label in buckets_order
    ]
    reconciled = sum((b.amount for b in aging_buckets), ZERO) == total_outstanding

    collected_mtd = to_money(
        db.execute(
            select(func.coalesce(func.sum(Payment.amount), ZERO)).where(
                Payment.organization_id == organization_id,
                Payment.status == PaymentStatus.RECORDED.value,
                Payment.payment_date >= month_start,
            )
        ).scalar_one()
    )

    unallocated = to_money(
        db.execute(
            select(func.coalesce(func.sum(Payment.unallocated_amount), ZERO)).where(
                Payment.organization_id == organization_id,
                Payment.status == PaymentStatus.RECORDED.value,
            )
        ).scalar_one()
    )

    return ReceivablesOverviewOut(
        as_of_date=today,
        timezone=timezone_name,
        total_customers=total_customers,
        open_invoices_count=len(open_invoices),
        overdue_invoices_count=overdue_count,
        total_outstanding=total_outstanding,
        total_overdue=total_overdue,
        total_collected_mtd=collected_mtd,
        total_unallocated_payments=unallocated,
        aging_buckets=aging_buckets,
        aging_reconciled=reconciled,
    )
