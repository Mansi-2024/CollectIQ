import re
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    organization_name: str = Field(min_length=2, max_length=160)
    legal_name: str | None = Field(default=None, max_length=200)
    gstin: str | None = Field(default=None, max_length=15)
    default_credit_terms_days: int = Field(default=30, ge=0, le=365)

    @field_validator("gstin")
    @classmethod
    def validate_gstin(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        normalized = value.strip().upper()
        if not GSTIN_RE.match(normalized):
            raise ValueError("Invalid GSTIN format (expected 15-character GSTIN).")
        return normalized


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    organization_id: UUID | None = None


class OrganizationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    legal_name: str | None
    gstin: str | None
    default_currency: str
    timezone: str
    default_credit_terms_days: int
    is_demo: bool = False
    demo_key: str | None = None
    available_cash: Decimal | None = None


class SwitchOrganizationRequest(BaseModel):
    organization_id: UUID


class UserSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    full_name: str


class MembershipSummary(BaseModel):
    organization: OrganizationSummary
    role: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserSummary
    organization: OrganizationSummary
    role: str


class MeResponse(BaseModel):
    user: UserSummary
    organization: OrganizationSummary
    role: str
    memberships: list[MembershipSummary]
