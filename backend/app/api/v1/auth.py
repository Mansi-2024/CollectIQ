from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context
from app.database.session import get_db
from app.models.tenancy import Membership, Organization
from app.schemas.auth import (
    AuthResponse,
    LoginRequest,
    MembershipSummary,
    MeResponse,
    OrganizationSummary,
    RegisterRequest,
    SwitchOrganizationRequest,
    UserSummary,
)
from app.services.auth_service import (
    authenticate_user,
    register_organization_owner,
    switch_user_organization,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthResponse:
    return register_organization_owner(
        db,
        payload,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    return authenticate_user(db, payload)


@router.post("/switch-organization", response_model=AuthResponse)
def switch_organization(
    payload: SwitchOrganizationRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> AuthResponse:
    return switch_user_organization(
        db,
        user=ctx.user,
        organization_id=payload.organization_id,
    )


@router.get("/me", response_model=MeResponse)
def get_me(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> MeResponse:
    rows = db.execute(
        select(Membership, Organization)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(
            Membership.user_id == ctx.user_id,
            Membership.is_active.is_(True),
            Organization.is_active.is_(True),
        )
        .order_by(Membership.created_at.asc())
    ).all()

    return MeResponse(
        user=UserSummary.model_validate(ctx.user),
        organization=OrganizationSummary.model_validate(ctx.organization),
        role=ctx.role,
        memberships=[
            MembershipSummary(
                organization=OrganizationSummary.model_validate(org),
                role=mem.role,
            )
            for mem, org in rows
        ],
    )
