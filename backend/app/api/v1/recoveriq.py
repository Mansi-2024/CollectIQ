import hashlib
import json
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, require_roles
from app.core.exceptions import CollectIQError
from app.database.session import get_db
from app.messaging.whatsapp import (
    receive_messages,
    verify_webhook_handshake,
    verify_whatsapp_signature,
)
from app.models.agent_recovery import PaymentLink, WebhookEvent
from app.models.enums import MembershipRole
from app.models.receivables import Customer, Invoice
from app.payments.service import (
    cancel_payment_link_for_org,
    create_payment_link_for_invoice,
    get_merchant_config_status,
    get_payment_link_for_org,
    process_razorpay_webhook,
    save_merchant_config,
)

router = APIRouter(tags=["recoveriq"])

ADMIN_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN)
WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)


class MerchantConfigRequest(BaseModel):
    provider: str = "razorpay"
    mode: str = "test"
    key_id: str = Field(min_length=4, max_length=120)
    key_secret: str = Field(min_length=4, max_length=160)
    webhook_secret: str | None = Field(default=None, max_length=160)


class PaymentLinkCreateRequest(BaseModel):
    invoice_id: UUID
    amount: Decimal = Field(gt=Decimal("0"))
    expires_in_hours: int = Field(default=168, ge=1, le=720)


@router.get("/recoveriq/config")
def get_merchant_config_route(
    verify: bool = Query(default=False),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return get_merchant_config_status(
        db, organization_id=ctx.organization_id, verify_connectivity=verify
    )


@router.put("/recoveriq/config")
def save_merchant_config_route(
    payload: MerchantConfigRequest,
    ctx: AuthContext = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return save_merchant_config(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        provider=payload.provider,
        mode=payload.mode,
        key_id=payload.key_id,
        key_secret=payload.key_secret,
        webhook_secret=payload.webhook_secret,
        request_id=ctx.request_id,
    )


@router.get("/recoveriq/payment-links")
def list_payment_links_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = db.execute(
        select(PaymentLink, Customer.display_name, Invoice.invoice_number)
        .join(Customer, Customer.id == PaymentLink.customer_id)
        .join(Invoice, Invoice.id == PaymentLink.invoice_id)
        .where(PaymentLink.organization_id == ctx.organization_id)
        .order_by(PaymentLink.created_at.desc())
    ).all()
    return [
        {
            "id": str(link.id),
            "customer_name": cname,
            "invoice_number": inum,
            "provider": link.provider,
            "mode": link.mode,
            "provider_link_id": link.provider_link_id,
            "short_url": link.short_url,
            "amount": f"{link.amount:.2f}",
            "currency": link.currency,
            "status": link.status,
            "expires_at": link.expires_at.isoformat() if link.expires_at else None,
            "payment_id": str(link.payment_id) if link.payment_id else None,
            "created_at": link.created_at.isoformat(),
        }
        for link, cname, inum in rows
    ]


@router.post("/recoveriq/payment-links", status_code=status.HTTP_201_CREATED)
def create_payment_link_route(
    payload: PaymentLinkCreateRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    link = create_payment_link_for_invoice(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        invoice_id=payload.invoice_id,
        amount=payload.amount,
        expires_in_hours=payload.expires_in_hours,
        request_id=ctx.request_id,
    )
    return {
        "id": str(link.id),
        "provider_link_id": link.provider_link_id,
        "short_url": link.short_url,
        "amount": f"{link.amount:.2f}",
        "status": link.status,
        "mode": link.mode,
    }


@router.get("/recoveriq/payment-links/{link_id}")
def get_payment_link_route(
    link_id: UUID,
    refresh: bool = Query(default=False),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    link = get_payment_link_for_org(
        db,
        organization_id=ctx.organization_id,
        link_id=link_id,
        refresh_from_provider=refresh,
    )
    return {
        "id": str(link.id),
        "provider": link.provider,
        "mode": link.mode,
        "provider_link_id": link.provider_link_id,
        "short_url": link.short_url,
        "amount": f"{link.amount:.2f}",
        "currency": link.currency,
        "status": link.status,
        "expires_at": link.expires_at.isoformat() if link.expires_at else None,
        "payment_id": str(link.payment_id) if link.payment_id else None,
        "created_at": link.created_at.isoformat(),
    }


@router.post("/recoveriq/payment-links/{link_id}/cancel")
def cancel_payment_link_route(
    link_id: UUID,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    link = cancel_payment_link_for_org(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        link_id=link_id,
        request_id=ctx.request_id,
    )
    return {"id": str(link.id), "status": link.status}


@router.get("/recoveriq/reconciliation-queue")
def list_reconciliation_events_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    events = (
        db.execute(
            select(WebhookEvent)
            .where(WebhookEvent.organization_id == ctx.organization_id)
            .order_by(WebhookEvent.received_at.desc())
            .limit(100)
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(e.id),
            "provider": e.provider,
            "event_id": e.event_id,
            "event_type": e.event_type,
            "signature_valid": e.signature_valid,
            "processing_status": e.processing_status,
            "error_message": e.error_message,
            "received_at": e.received_at.isoformat(),
        }
        for e in events
    ]


# --- Public Webhook Endpoints (signature-verified, idempotent) ---


@router.post("/webhooks/razorpay")
async def razorpay_webhook_route(
    request: Request,
    x_razorpay_signature: str | None = Header(default=None, alias="X-Razorpay-Signature"),
    x_razorpay_event_id: str | None = Header(default=None, alias="X-Razorpay-Event-Id"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    raw_body = await bounded_body(request)
    payload = parse_event(raw_body)
    event_id = x_razorpay_event_id or str(payload.get("id") or hashlib.sha256(raw_body).hexdigest())
    return process_razorpay_webhook(
        db,
        raw_body=raw_body,
        signature_header=x_razorpay_signature,
        event_id=event_id,
        payload=payload,
    )


@router.get("/webhooks/whatsapp")
def whatsapp_webhook_verify_route(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
) -> Response:
    challenge = verify_webhook_handshake(hub_mode, hub_verify_token, hub_challenge)
    if challenge is None:
        raise CollectIQError("Webhook verification failed.", code="FORBIDDEN", status_code=403)
    return Response(content=challenge, media_type="text/plain")


@router.post("/webhooks/whatsapp")
async def whatsapp_webhook_receive_route(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None, alias="X-Hub-Signature-256"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    raw_body = await bounded_body(request)
    if not verify_whatsapp_signature(raw_body, x_hub_signature_256):
        raise CollectIQError(
            "Invalid WhatsApp webhook signature.", code="INVALID_SIGNATURE", status_code=401
        )
    return receive_messages(db, parse_event(raw_body))


def parse_event(raw: bytes) -> dict[str, Any]:
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError()
        details = data.get("payload", {})
        for name in ("payment", "payment_link"):
            if not isinstance(details.get(name, {}).get("entity", {}), dict):
                raise ValueError()
        return data
    except (AttributeError, ValueError, RecursionError):
        raise CollectIQError("Malformed webhook.", status_code=400) from None


async def bounded_body(request: Request) -> bytes:
    body = bytearray()
    async for part in request.stream():
        if len(body) + len(part) > 1048576:
            raise CollectIQError("Webhook too large.", status_code=413)
        body.extend(part)
    return bytes(body)
