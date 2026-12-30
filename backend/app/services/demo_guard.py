"""Centralized safety guards for synthetic hackathon demonstration workspaces."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import CollectIQError
from app.models.tenancy import Organization


def is_demo_organization(db: Session, organization_id: UUID) -> bool:
    """Return True if the organization is marked as an isolated synthetic demo workspace."""
    flag = db.execute(
        select(Organization.is_demo).where(Organization.id == organization_id)
    ).scalar_one_or_none()
    return bool(flag)


def is_user_allowed_for_demo(email: str) -> bool:
    """Check server-side eligibility for hackathon demo workspace access.

    - Requires `ENABLE_HACKATHON_DEMO=true`.
    - When `DEMO_ACCESS_MODE=all_authenticated`, every authenticated user is eligible.
    - When `DEMO_ACCESS_MODE=restricted` (default), enforces `HACKATHON_DEMO_ALLOWED_EMAILS`.
    """
    settings = get_settings()
    if not settings.enable_hackathon_demo:
        return False
    if settings.demo_access_mode == "all_authenticated":
        return bool(email and email.strip())
    allowed = settings.demo_allowed_emails_set
    if not allowed:
        return False
    return email.strip().lower() in allowed


def assert_demo_access(email: str) -> None:
    """Raise an explicit 403 error unless demo mode is enabled and the user is eligible."""
    settings = get_settings()
    if not settings.enable_hackathon_demo:
        raise CollectIQError(
            "Hackathon demonstration workspace is disabled on this server "
            "(ENABLE_HACKATHON_DEMO=false).",
            code="DEMO_MODE_DISABLED",
            status_code=403,
        )
    if settings.demo_access_mode == "all_authenticated":
        if not email or not email.strip():
            raise CollectIQError(
                "An authenticated user email is required to access the demo workspace.",
                code="DEMO_ACCESS_DENIED",
                status_code=403,
            )
        return
    allowed = settings.demo_allowed_emails_set
    if not allowed:
        raise CollectIQError(
            "Hackathon demo email allowlist is empty (HACKATHON_DEMO_ALLOWED_EMAILS). "
            "Configure authorized emails before creating a demo workspace.",
            code="DEMO_ALLOWLIST_EMPTY",
            status_code=403,
        )
    if email.strip().lower() not in allowed:
        raise CollectIQError(
            "Your account is not authorized to create or reset the hackathon demo workspace.",
            code="DEMO_ACCESS_DENIED",
            status_code=403,
        )


def assert_not_demo_for_external_payment(db: Session, organization_id: UUID) -> None:
    """Strictly forbid external/live Razorpay operations inside synthetic demo workspaces."""
    if is_demo_organization(db, organization_id):
        raise CollectIQError(
            "External Razorpay payment link operations are disabled inside the "
            "synthetic demonstration workspace.",
            code="DEMO_PAYMENT_DISABLED",
            status_code=403,
        )


def assert_demo_for_simulator_payment(db: Session, organization_id: UUID) -> None:
    """Enforce strict safety guards on every payment simulator operation.

    Simulator payments are NEVER allowed:
    - when `ENABLE_PAYMENT_SIMULATOR` is false
    - when `PAYMENT_MODE` is not `test` (rejects `live`)
    - inside non-demo (real business) organizations
    """
    settings = get_settings()
    if settings.payment_provider.strip().lower() != "simulator":
        raise CollectIQError(
            "Payment simulator is not the active provider (PAYMENT_PROVIDER must be 'simulator').",
            code="SIMULATOR_PROVIDER_INACTIVE",
            status_code=403,
        )
    if not settings.enable_payment_simulator:
        raise CollectIQError(
            "Payment simulator is disabled on this server (ENABLE_PAYMENT_SIMULATOR=false).",
            code="SIMULATOR_DISABLED",
            status_code=403,
        )
    if settings.payment_mode != "test":
        raise CollectIQError(
            "Payment simulator is strictly forbidden outside test mode (PAYMENT_MODE='test').",
            code="SIMULATOR_LIVE_MODE_FORBIDDEN",
            status_code=403,
        )
    # Demo-only restriction is mandatory regardless of PAYMENT_SIMULATOR_DEMO_ONLY flag
    if not is_demo_organization(db, organization_id):
        raise CollectIQError(
            "Simulated payments are only permitted inside isolated synthetic demo workspaces.",
            code="SIMULATOR_DEMO_ONLY",
            status_code=403,
        )
