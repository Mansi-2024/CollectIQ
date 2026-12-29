from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, require_roles
from app.core.exceptions import NotFoundError
from app.database.session import get_db
from app.models.enums import MembershipRole
from app.models.receivables import Payment
from app.modules.receivables.service import (
    allocate_payment,
    record_payment,
    reverse_payment,
    serialize_payment,
)
from app.schemas.receivables import (
    PaginatedResponse,
    PaginationMeta,
    PaymentAllocateRequest,
    PaymentCreate,
    PaymentOut,
    ReversalRequest,
)

router = APIRouter(prefix="/payments", tags=["payments"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)


@router.get("", response_model=PaginatedResponse[PaymentOut])
def list_payments(
    customer_id: UUID | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> PaginatedResponse[PaymentOut]:
    base_query = select(Payment).where(Payment.organization_id == ctx.organization_id)
    if customer_id is not None:
        base_query = base_query.where(Payment.customer_id == customer_id)

    total = int(db.execute(select(func.count()).select_from(base_query.subquery())).scalar_one())
    payments = (
        db.execute(
            base_query.order_by(Payment.payment_date.desc(), Payment.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return PaginatedResponse(
        items=[serialize_payment(db, p) for p in payments],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )


@router.post("", response_model=PaymentOut, status_code=status.HTTP_201_CREATED)
def record_payment_route(
    payload: PaymentCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> PaymentOut:
    payment = record_payment(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        payload=payload,
        idempotency_key=idempotency_key,
        timezone_name=ctx.organization.timezone,
        request_id=ctx.request_id,
    )
    return serialize_payment(db, payment)


@router.get("/{payment_id}", response_model=PaymentOut)
def get_payment_route(
    payment_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> PaymentOut:
    payment = db.execute(
        select(Payment).where(
            Payment.id == payment_id,
            Payment.organization_id == ctx.organization_id,
        )
    ).scalar_one_or_none()
    if payment is None:
        raise NotFoundError("Payment not found.")
    return serialize_payment(db, payment)


@router.post("/{payment_id}/allocate", response_model=PaymentOut)
def allocate_payment_route(
    payment_id: UUID,
    payload: PaymentAllocateRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> PaymentOut:
    payment = allocate_payment(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        payment_id=payment_id,
        allocations=payload.allocations,
        timezone_name=ctx.organization.timezone,
        request_id=ctx.request_id,
    )
    return serialize_payment(db, payment)


@router.post("/{payment_id}/reverse", response_model=PaymentOut)
def reverse_payment_route(
    payment_id: UUID,
    payload: ReversalRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> PaymentOut:
    payment = reverse_payment(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        payment_id=payment_id,
        reason=payload.reason,
        timezone_name=ctx.organization.timezone,
        request_id=ctx.request_id,
    )
    return serialize_payment(db, payment)
