"""API routes for CollectIQ Payment Simulator & Public Demo Checkout."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, require_roles
from app.core.config import get_settings
from app.core.exceptions import CollectIQError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.database.session import get_db
from app.models.enums import MembershipRole
from app.payments.simulator_service import (
    build_payment_reminder_draft,
    cancel_simulated_payment_link,
    create_simulated_payment_link,
    get_invoice_collectible_breakdown,
    get_public_checkout,
    get_receipt_pdf_for_merchant_payment,
    get_receipt_pdf_for_public_checkout,
    get_simulated_payment_link_detail,
    get_simulator_status,
    list_simulated_payment_links,
    resolve_pending_attempt,
    simulate_checkout_payment,
)

router = APIRouter(tags=["payment_simulator"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)
_checkout_limiter = SlidingWindowRateLimiter(max_requests=40, window_seconds=60)


def _enforce_checkout_rate_limit(request: Request) -> None:
    if get_settings().app_env == "test":
        return
    ip = request.client.host if request.client else "unknown"
    if not _checkout_limiter.allow(f"checkout:{ip}"):
        raise CollectIQError("Too many checkout requests. Please wait a minute.", status_code=429)


def _apply_no_store_headers(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"


# --- Request Schemas ---


class SimulatorLinkCreateRequest(BaseModel):
    invoice_id: UUID
    amount: Decimal = Field(gt=Decimal("0"))
    allow_partial_payments: bool = False
    expires_at: datetime | None = None
    expires_in_hours: int = Field(default=168, ge=1, le=720)
    description: str | None = Field(default=None, max_length=400)
    idempotency_key: str | None = Field(default=None, max_length=120)


class SimulatePaymentRequest(BaseModel):
    amount: Decimal = Field(gt=Decimal("0"))
    method: str = Field(default="upi", max_length=24)
    outcome: str = Field(default="success", max_length=24)
    idempotency_key: str = Field(min_length=4, max_length=120)


class ResolvePendingRequest(BaseModel):
    outcome: str = Field(default="success", max_length=24)


# --- Merchant Simulator Routes (Authenticated + Demo Guard) ---


@router.get("/simulator/status")
def simulator_status_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return get_simulator_status(db, organization_id=ctx.organization_id)


@router.get("/simulator/payment-links")
def list_simulator_links_route(
    search: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    payment_status: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return list_simulated_payment_links(
        db,
        organization_id=ctx.organization_id,
        search=search,
        status_filter=status_filter,
        payment_status=payment_status,
        date_from=date_from,
        date_to=date_to,
    )


@router.post("/simulator/payment-links", status_code=status.HTTP_201_CREATED)
def create_simulator_link_route(
    payload: SimulatorLinkCreateRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return create_simulated_payment_link(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        invoice_id=payload.invoice_id,
        amount=payload.amount,
        allow_partial_payments=payload.allow_partial_payments,
        expires_at=payload.expires_at,
        expires_in_hours=payload.expires_in_hours,
        description=payload.description,
        request_id=ctx.request_id,
        idempotency_key=payload.idempotency_key,
    )


@router.get("/simulator/payment-links/{link_id}")
def get_simulator_link_route(
    link_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return get_simulated_payment_link_detail(
        db, organization_id=ctx.organization_id, link_id=link_id
    )


@router.post("/simulator/payment-links/{link_id}/cancel")
def cancel_simulator_link_route(
    link_id: UUID,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return cancel_simulated_payment_link(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        link_id=link_id,
        request_id=ctx.request_id,
    )


@router.post("/simulator/attempts/{attempt_id}/resolve-pending")
def resolve_pending_merchant_route(
    attempt_id: UUID,
    payload: ResolvePendingRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return resolve_pending_attempt(
        db,
        attempt_id=attempt_id,
        outcome=payload.outcome,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
    )


@router.get("/simulator/invoices/{invoice_id}/eligible")
def invoice_eligible_breakdown_route(
    invoice_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from sqlalchemy import select

    from app.core.exceptions import NotFoundError
    from app.models.receivables import Invoice

    inv = db.execute(
        select(Invoice).where(
            Invoice.id == invoice_id, Invoice.organization_id == ctx.organization_id
        )
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundError("Invoice not found.")
    bd = get_invoice_collectible_breakdown(db, organization_id=ctx.organization_id, invoice=inv)
    return {
        "invoice_id": str(inv.id),
        "invoice_number": inv.invoice_number,
        "status": inv.status,
        "total_amount": f"{bd['total_amount']:.2f}",
        "paid_amount": f"{bd['paid_amount']:.2f}",
        "outstanding_amount": f"{bd['outstanding_amount']:.2f}",
        "disputed_amount": f"{bd['disputed_amount']:.2f}",
        "eligible_amount": f"{bd['eligible_amount']:.2f}",
        "has_active_dispute": bd["has_active_dispute"],
        "dispute_requires_review": bd["dispute_requires_review"],
    }


@router.get("/simulator/payment-links/{link_id}/reminder")
def reminder_draft_route(
    link_id: UUID,
    language: str = Query(default="english"),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return build_payment_reminder_draft(
        db,
        organization_id=ctx.organization_id,
        link_id=link_id,
        language=language,
    )


@router.get("/simulator/payments/{payment_id}/receipt.pdf")
def merchant_receipt_pdf_route(
    payment_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Response:
    pdf_bytes, filename = get_receipt_pdf_for_merchant_payment(
        db, organization_id=ctx.organization_id, payment_id=payment_id
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


# --- Public Token-Scoped Demo Checkout Routes (NO merchant internals exposed) ---


@router.get("/public/checkout/{token}")
def public_checkout_get_route(
    token: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _enforce_checkout_rate_limit(request)
    _apply_no_store_headers(response)
    return get_public_checkout(db, raw_token=token)


@router.post("/public/checkout/{token}/simulate")
def public_checkout_simulate_route(
    token: str,
    payload: SimulatePaymentRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _enforce_checkout_rate_limit(request)
    _apply_no_store_headers(response)
    return simulate_checkout_payment(
        db,
        raw_token=token,
        amount=payload.amount,
        method=payload.method,
        outcome=payload.outcome,
        idempotency_key=payload.idempotency_key,
    )


@router.post("/public/checkout/{token}/attempts/{attempt_id}/resolve")
def public_checkout_resolve_route(
    token: str,
    attempt_id: UUID,
    payload: ResolvePendingRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _enforce_checkout_rate_limit(request)
    _apply_no_store_headers(response)
    return resolve_pending_attempt(
        db,
        attempt_id=attempt_id,
        outcome=payload.outcome,
        raw_token=token,
    )


@router.get("/public/checkout/{token}/receipt/{attempt_id}.pdf")
def public_checkout_receipt_pdf_route(
    token: str,
    attempt_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    _enforce_checkout_rate_limit(request)
    pdf_bytes, filename = get_receipt_pdf_for_public_checkout(
        db, raw_token=token, attempt_id=attempt_id
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
        },
    )
