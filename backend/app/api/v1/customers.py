from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, require_roles
from app.core.exceptions import NotFoundError
from app.database.session import get_db
from app.models.enums import MembershipRole
from app.models.receivables import Customer
from app.modules.receivables.service import (
    create_customer,
    serialize_customer,
    update_customer,
)
from app.schemas.receivables import (
    CustomerCreate,
    CustomerOut,
    CustomerUpdate,
    PaginatedResponse,
    PaginationMeta,
)

router = APIRouter(prefix="/customers", tags=["customers"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)


@router.get("", response_model=PaginatedResponse[CustomerOut])
def list_customers(
    search: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> PaginatedResponse[CustomerOut]:
    base_query = select(Customer).where(Customer.organization_id == ctx.organization_id)
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        base_query = base_query.where(
            or_(
                Customer.display_name.ilike(pattern),
                Customer.gstin.ilike(pattern),
                Customer.email.ilike(pattern),
            )
        )

    total = int(db.execute(select(func.count()).select_from(base_query.subquery())).scalar_one())
    customers = (
        db.execute(base_query.order_by(Customer.display_name.asc()).limit(limit).offset(offset))
        .scalars()
        .all()
    )
    return PaginatedResponse(
        items=[
            serialize_customer(db, c, timezone_name=ctx.organization.timezone) for c in customers
        ],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )


@router.post("", response_model=CustomerOut, status_code=status.HTTP_201_CREATED)
def create_customer_route(
    payload: CustomerCreate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> CustomerOut:
    customer = create_customer(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        payload=payload,
        request_id=ctx.request_id,
    )
    return serialize_customer(db, customer, timezone_name=ctx.organization.timezone)


@router.get("/{customer_id}", response_model=CustomerOut)
def get_customer_route(
    customer_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> CustomerOut:
    customer = db.execute(
        select(Customer).where(
            Customer.id == customer_id,
            Customer.organization_id == ctx.organization_id,
        )
    ).scalar_one_or_none()
    if customer is None:
        raise NotFoundError("Customer not found.")
    return serialize_customer(db, customer, timezone_name=ctx.organization.timezone)


@router.patch("/{customer_id}", response_model=CustomerOut)
def update_customer_route(
    customer_id: UUID,
    payload: CustomerUpdate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> CustomerOut:
    customer = update_customer(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        customer_id=customer_id,
        payload=payload,
        request_id=ctx.request_id,
    )
    return serialize_customer(db, customer, timezone_name=ctx.organization.timezone)
