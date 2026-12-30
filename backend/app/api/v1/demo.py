"""API routes for the environment-controlled Hackathon Demonstration Workspace."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context
from app.core.config import get_settings
from app.core.exceptions import CollectIQError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import create_access_token
from app.database.session import get_db
from app.models.enums import MembershipRole
from app.modules.demo.service import (
    DOWNLOADABLE_DEMO_FILES,
    find_user_demo_org,
    get_demo_file_path,
    provision_demo_workspace,
)
from app.schemas.auth import AuthResponse, OrganizationSummary, UserSummary
from app.services.demo_guard import assert_demo_access, is_user_allowed_for_demo

router = APIRouter(prefix="/demo", tags=["demo_workspace"])

# Per-user abuse protection against repeated workspace generation / resets
_demo_provision_limiter = SlidingWindowRateLimiter(max_requests=6, window_seconds=600)
_demo_reset_limiter = SlidingWindowRateLimiter(max_requests=3, window_seconds=600)


def _check_demo_rate_limit(limiter: SlidingWindowRateLimiter, key: str, message: str) -> None:
    if get_settings().app_env == "test":
        return
    if not limiter.allow(key):
        raise CollectIQError(message, code="RATE_LIMITED", status_code=429)


class DemoResetRequest(BaseModel):
    confirm: bool = False


class DemoWorkspaceResponse(BaseModel):
    created: bool
    auth: AuthResponse
    summary: dict[str, Any]


@router.get("/status")
def get_demo_status_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Report honest feature-flag and authorization state for the current user."""
    settings = get_settings()
    enabled = bool(settings.enable_hackathon_demo)
    allowlist_configured = bool(settings.demo_allowed_emails_set)
    is_allowed = is_user_allowed_for_demo(ctx.user.email)
    existing = find_user_demo_org(db, ctx.user_id) if is_allowed else None
    return {
        "enabled": enabled,
        "access_mode": settings.demo_access_mode,
        "allowlist_configured": allowlist_configured,
        "is_allowed": is_allowed,
        "is_current_org_demo": bool(ctx.organization.is_demo),
        "has_demo_workspace": existing is not None,
        "demo_organization_id": str(existing.id) if existing else None,
        "demo_organization_name": existing.name if existing else None,
        "files": DOWNLOADABLE_DEMO_FILES,
    }


@router.post("/workspace", response_model=DemoWorkspaceResponse, status_code=status.HTTP_200_OK)
def load_or_create_demo_workspace_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> DemoWorkspaceResponse:
    """Create (idempotently) or switch into the authorized user's isolated synthetic demo org."""
    assert_demo_access(ctx.user.email)
    _check_demo_rate_limit(
        _demo_provision_limiter,
        f"demo_ws:{ctx.user_id}",
        "Too many demo workspace requests. Please wait a few minutes and try again.",
    )
    org, created, summary = provision_demo_workspace(
        db,
        owner_user=ctx.user,
        reset=False,
        request_id=ctx.request_id,
    )
    token = create_access_token(
        user_id=ctx.user_id,
        organization_id=org.id,
        role=MembershipRole.OWNER.value,
    )
    return DemoWorkspaceResponse(
        created=created,
        auth=AuthResponse(
            access_token=token,
            user=UserSummary.model_validate(ctx.user),
            organization=OrganizationSummary.model_validate(org),
            role=MembershipRole.OWNER.value,
        ),
        summary=summary,
    )


@router.post("/reset", response_model=DemoWorkspaceResponse, status_code=status.HTTP_200_OK)
def reset_demo_workspace_route(
    payload: DemoResetRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> DemoWorkspaceResponse:
    """Reset ONLY the authenticated authorized user's synthetic Sahyadri demo workspace."""
    assert_demo_access(ctx.user.email)
    _check_demo_rate_limit(
        _demo_reset_limiter,
        f"demo_reset:{ctx.user_id}",
        "Too many demo reset requests. Please wait a few minutes and try again.",
    )
    if not payload.confirm:
        raise CollectIQError(
            "Explicit confirmation is required to reset the synthetic demo workspace.",
            code="CONFIRMATION_REQUIRED",
            status_code=422,
        )
    org, created, summary = provision_demo_workspace(
        db,
        owner_user=ctx.user,
        reset=True,
        request_id=ctx.request_id,
    )
    token = create_access_token(
        user_id=ctx.user_id,
        organization_id=org.id,
        role=MembershipRole.OWNER.value,
    )
    return DemoWorkspaceResponse(
        created=created,
        auth=AuthResponse(
            access_token=token,
            user=UserSummary.model_validate(ctx.user),
            organization=OrganizationSummary.model_validate(org),
            role=MembershipRole.OWNER.value,
        ),
        summary=summary,
    )


@router.get("/files")
def list_demo_files_route(
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """List allowlisted downloadable synthetic sample import files."""
    _ = ctx
    return {"files": DOWNLOADABLE_DEMO_FILES}


@router.get("/files/{filename}")
def download_demo_file_route(
    filename: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> Response:
    """Serve an allowlisted downloadable sample import file cleanly."""
    _ = ctx
    path, entry = get_demo_file_path(filename)
    return Response(
        content=path.read_bytes(),
        media_type=entry["media_type"],
        headers={"Content-Disposition": f'attachment; filename="{entry["filename"]}"'},
    )
