from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import CollectIQError, ConflictError
from app.core.security import create_access_token, hash_password, verify_password
from app.models.enums import MembershipRole
from app.models.tenancy import Membership, Organization, User
from app.schemas.auth import (
    AuthResponse,
    LoginRequest,
    OrganizationSummary,
    RegisterRequest,
    UserSummary,
)
from app.services.audit import record_audit_log


def register_organization_owner(
    db: Session,
    payload: RegisterRequest,
    *,
    request_id: str | None = None,
) -> AuthResponse:
    email_norm = payload.email.lower().strip()
    existing = db.execute(select(User).where(User.email == email_norm)).scalar_one_or_none()
    if existing is not None:
        raise ConflictError("An account with this email already exists.")

    organization = Organization(
        name=payload.organization_name.strip(),
        legal_name=payload.legal_name.strip() if payload.legal_name else None,
        gstin=payload.gstin,
        default_currency="INR",
        timezone="Asia/Kolkata",
        default_credit_terms_days=payload.default_credit_terms_days,
    )
    user = User(
        email=email_norm,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
    )
    db.add(organization)
    db.add(user)
    db.flush()

    membership = Membership(
        organization_id=organization.id,
        user_id=user.id,
        role=MembershipRole.OWNER.value,
    )
    db.add(membership)
    record_audit_log(
        db,
        organization_id=organization.id,
        actor_id=user.id,
        action="organization.registered",
        entity_type="organization",
        entity_id=organization.id,
        request_id=request_id,
        after_summary={"organization_name": organization.name, "owner_email": user.email},
    )
    db.commit()
    db.refresh(user)
    db.refresh(organization)

    token = create_access_token(
        user_id=user.id,
        organization_id=organization.id,
        role=membership.role,
    )
    return AuthResponse(
        access_token=token,
        user=UserSummary.model_validate(user),
        organization=OrganizationSummary.model_validate(organization),
        role=membership.role,
    )


def authenticate_user(db: Session, payload: LoginRequest) -> AuthResponse:
    email_norm = payload.email.lower().strip()
    user = db.execute(
        select(User).where(User.email == email_norm, User.is_active.is_(True))
    ).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise CollectIQError(
            "Invalid email or password.",
            code="INVALID_CREDENTIALS",
            status_code=401,
        )

    stmt = (
        select(Membership, Organization)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(
            Membership.user_id == user.id,
            Membership.is_active.is_(True),
            Organization.is_active.is_(True),
        )
        .order_by(Membership.created_at.asc())
    )
    if payload.organization_id is not None:
        stmt = stmt.where(Organization.id == payload.organization_id)

    row = db.execute(stmt).first()
    if row is None:
        raise CollectIQError(
            "No active organization membership found for this user.",
            code="MEMBERSHIP_NOT_FOUND",
            status_code=403,
        )

    membership, organization = row
    token = create_access_token(
        user_id=user.id,
        organization_id=organization.id,
        role=membership.role,
    )
    return AuthResponse(
        access_token=token,
        user=UserSummary.model_validate(user),
        organization=OrganizationSummary.model_validate(organization),
        role=membership.role,
    )


def switch_user_organization(
    db: Session,
    *,
    user: User,
    organization_id: UUID,
) -> AuthResponse:
    """Issue a token scoped to another org where the user holds active membership."""
    row = db.execute(
        select(Membership, Organization)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(
            Membership.user_id == user.id,
            Membership.organization_id == organization_id,
            Membership.is_active.is_(True),
            Organization.is_active.is_(True),
        )
    ).first()
    if row is None:
        raise CollectIQError(
            "You do not have active membership in the requested organization.",
            code="MEMBERSHIP_NOT_FOUND",
            status_code=403,
        )

    membership, organization = row
    token = create_access_token(
        user_id=user.id,
        organization_id=organization.id,
        role=membership.role,
    )
    return AuthResponse(
        access_token=token,
        user=UserSummary.model_validate(user),
        organization=OrganizationSummary.model_validate(organization),
        role=membership.role,
    )
