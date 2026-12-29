from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, require_roles
from app.core.exceptions import NotFoundError
from app.database.session import get_db
from app.models.enums import InvoiceStatus, MembershipRole
from app.models.receivables import CreditNote, Customer, Invoice
from app.modules.receivables.money import ZERO, business_today
from app.modules.receivables.service import (
    TERMINAL_INACTIVE_STATUSES,
    add_credit_note,
    cancel_invoice,
    create_invoice,
    serialize_invoice,
)
from app.schemas.receivables import (
    CreditNoteCreate,
    CreditNoteOut,
    InvoiceCreate,
    InvoiceOut,
    PaginatedResponse,
    PaginationMeta,
    ReversalRequest,
)

router = APIRouter(prefix="/invoices", tags=["invoices"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)


@router.get("", response_model=PaginatedResponse[InvoiceOut])
def list_invoices(
    search: str | None = Query(default=None, max_length=120),
    status_filter: InvoiceStatus | None = Query(default=None, alias="status"),
    customer_id: UUID | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> PaginatedResponse[InvoiceOut]:
    base_query = (
        select(Invoice, Customer.display_name)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(Invoice.organization_id == ctx.organization_id)
    )
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        base_query = base_query.where(
            or_(
                Invoice.invoice_number.ilike(pattern),
                Customer.display_name.ilike(pattern),
            )
        )
    if status_filter is not None:
        base_query = base_query.where(Invoice.status == status_filter.value)
    if customer_id is not None:
        base_query = base_query.where(Invoice.customer_id == customer_id)
    if overdue_only:
        today = business_today(ctx.organization.timezone)
        base_query = base_query.where(
            Invoice.due_date < today,
            Invoice.outstanding_amount > ZERO,
            Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES),
        )

    total = int(db.execute(select(func.count()).select_from(base_query.subquery())).scalar_one())
    rows = db.execute(
        base_query.order_by(Invoice.due_date.asc(), Invoice.invoice_date.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return PaginatedResponse(
        items=[
            serialize_invoice(inv, customer_name=c_name, timezone_name=ctx.organization.timezone)
            for inv, c_name in rows
        ],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )


@router.post("", response_model=InvoiceOut, status_code=status.HTTP_201_CREATED)
def create_invoice_route(
    payload: InvoiceCreate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> InvoiceOut:
    invoice = create_invoice(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        payload=payload,
        timezone_name=ctx.organization.timezone,
        request_id=ctx.request_id,
    )
    customer_name = (
        db.execute(
            select(Customer.display_name).where(Customer.id == invoice.customer_id)
        ).scalar_one_or_none()
        or ""
    )
    return serialize_invoice(
        invoice,
        customer_name=customer_name,
        timezone_name=ctx.organization.timezone,
    )


@router.get("/{invoice_id}", response_model=InvoiceOut)
def get_invoice_route(
    invoice_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> InvoiceOut:
    row = db.execute(
        select(Invoice, Customer.display_name)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(
            Invoice.id == invoice_id,
            Invoice.organization_id == ctx.organization_id,
        )
    ).first()
    if row is None:
        raise NotFoundError("Invoice not found.")
    invoice, customer_name = row
    return serialize_invoice(
        invoice,
        customer_name=customer_name,
        timezone_name=ctx.organization.timezone,
    )


@router.post("/{invoice_id}/cancel", response_model=InvoiceOut)
def cancel_invoice_route(
    invoice_id: UUID,
    payload: ReversalRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> InvoiceOut:
    invoice = cancel_invoice(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        invoice_id=invoice_id,
        reason=payload.reason,
        request_id=ctx.request_id,
    )
    customer_name = (
        db.execute(
            select(Customer.display_name).where(Customer.id == invoice.customer_id)
        ).scalar_one_or_none()
        or ""
    )
    return serialize_invoice(
        invoice,
        customer_name=customer_name,
        timezone_name=ctx.organization.timezone,
    )


@router.post(
    "/{invoice_id}/credit-notes",
    response_model=CreditNoteOut,
    status_code=status.HTTP_201_CREATED,
)
def add_credit_note_route(
    invoice_id: UUID,
    payload: CreditNoteCreate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> CreditNoteOut:
    cn = add_credit_note(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        invoice_id=invoice_id,
        payload=payload,
        timezone_name=ctx.organization.timezone,
        request_id=ctx.request_id,
    )
    return CreditNoteOut.model_validate(cn)


@router.get("/{invoice_id}/credit-notes", response_model=list[CreditNoteOut])
def list_credit_notes_route(
    invoice_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[CreditNoteOut]:
    inv_exists = db.execute(
        select(Invoice.id).where(
            Invoice.id == invoice_id,
            Invoice.organization_id == ctx.organization_id,
        )
    ).scalar_one_or_none()
    if inv_exists is None:
        raise NotFoundError("Invoice not found.")
    notes = (
        db.execute(
            select(CreditNote)
            .where(
                CreditNote.organization_id == ctx.organization_id,
                CreditNote.invoice_id == invoice_id,
            )
            .order_by(CreditNote.credit_note_date.desc())
        )
        .scalars()
        .all()
    )
    return [CreditNoteOut.model_validate(cn) for cn in notes]
