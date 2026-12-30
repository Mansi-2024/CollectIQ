"""RecoverIQ service: Razorpay Payment Links & verified webhook reconciliation.

Supports two credential resolution modes controlled by `RAZORPAY_CREDENTIAL_SOURCE`:
- `env` (default for hackathon setup): single source of truth from backend `.env`,
  strictly restricted to `RAZORPAY_ALLOWED_ORGANIZATION_ID` and test mode only.
- `org_db` (preserved for future multi-merchant setups): per-organization encrypted
  credentials stored in `merchant_payment_configs`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.crypto import decrypt_secret, encrypt_secret, mask_secret
from app.core.exceptions import CollectIQError, ConflictError, NotFoundError
from app.models.agent_recovery import (
    MerchantPaymentConfig,
    PaymentCommitment,
    PaymentLink,
    WebhookEvent,
)
from app.models.enums import InvoiceStatus, PaymentMode
from app.models.receivables import Customer, Invoice
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES, record_payment
from app.payments.providers.razorpay import (
    PaymentLinkProvider,
    RazorpayProvider,
    verify_razorpay_signature,
)
from app.schemas.receivables import AllocationItemInput, PaymentCreate
from app.services.audit import record_audit_log
from app.services.demo_guard import assert_not_demo_for_external_payment


def _parse_allowed_org_id(settings: Settings) -> tuple[UUID | None, str | None]:
    """Return `(allowed_uuid, error_message)` for `RAZORPAY_ALLOWED_ORGANIZATION_ID`."""
    raw = settings.razorpay_allowed_organization_id.strip()
    if not raw:
        return None, "RAZORPAY_ALLOWED_ORGANIZATION_ID is not configured on the backend."
    try:
        return UUID(raw), None
    except ValueError:
        return None, "RAZORPAY_ALLOWED_ORGANIZATION_ID is not a valid UUID."


def _validate_env_mode_and_org(
    settings: Settings,
    *,
    organization_id: UUID | None,
    require_allowed_org: bool = True,
) -> tuple[str, str, str]:
    """Validate and return `(key_id, key_secret, webhook_secret)` strictly from backend settings."""
    if settings.payment_provider.strip().lower() != "razorpay":
        raise CollectIQError(
            f"Unsupported payment provider '{settings.payment_provider}'.",
            code="UNSUPPORTED_PAYMENT_PROVIDER",
            status_code=400,
        )
    if settings.payment_mode != "test":
        raise CollectIQError(
            "Live payment mode is disabled in this configuration (PAYMENT_MODE must be 'test').",
            code="LIVE_MODE_DISABLED",
            status_code=403,
        )

    key_id = settings.razorpay_key_id.strip()
    key_secret = settings.razorpay_key_secret.strip()
    webhook_secret = settings.razorpay_webhook_secret.strip()

    if not key_id or not key_secret:
        raise CollectIQError(
            "Razorpay environment credentials are not configured on the backend "
            "(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET are required).",
            code="PAYMENT_PROVIDER_NOT_CONFIGURED",
            status_code=409,
        )
    if key_id.startswith("rzp_live_") or not key_id.startswith("rzp_test_"):
        raise CollectIQError(
            "Test mode requires a Razorpay test key starting with rzp_test_. "
            "Live keys are rejected.",
            code="INVALID_TEST_KEY",
            status_code=400,
        )

    if require_allowed_org:
        allowed_org_id, org_err = _parse_allowed_org_id(settings)
        if org_err is not None or allowed_org_id is None:
            raise CollectIQError(
                org_err or "Shared Razorpay demo organization is not configured.",
                code="RAZORPAY_ALLOWED_ORG_NOT_SET",
                status_code=403,
            )
        if organization_id is None or organization_id != allowed_org_id:
            raise CollectIQError(
                "This organization is not authorized to use the shared Razorpay test merchant.",
                code="RAZORPAY_ORG_NOT_ALLOWED",
                status_code=403,
            )

    return key_id, key_secret, webhook_secret


def _resolve_provider_for_org(
    db: Session,
    *,
    organization_id: UUID,
    provider_override: PaymentLinkProvider | None = None,
) -> tuple[PaymentLinkProvider, str]:
    """Resolve `(provider, mode)` from env settings (`env` mode) or org DB (`org_db` mode)."""
    if provider_override is not None:
        return provider_override, "test"

    assert_not_demo_for_external_payment(db, organization_id)

    settings = get_settings()
    if settings.razorpay_credential_source == "env":
        key_id, key_secret, _ = _validate_env_mode_and_org(
            settings, organization_id=organization_id, require_allowed_org=True
        )
        return RazorpayProvider(key_id, key_secret), "test"

    cfg = db.execute(
        select(MerchantPaymentConfig).where(
            MerchantPaymentConfig.organization_id == organization_id,
            MerchantPaymentConfig.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if cfg is None:
        raise CollectIQError(
            "No merchant payment account connected for this organization.",
            code="PAYMENT_PROVIDER_DISCONNECTED",
            status_code=409,
        )
    key_id = decrypt_secret(cfg.encrypted_key_id) or ""
    key_secret = decrypt_secret(cfg.encrypted_key_secret) or ""
    if not key_id or not key_secret:
        raise CollectIQError(
            "Merchant payment credentials are incomplete.",
            code="PAYMENT_PROVIDER_DISCONNECTED",
            status_code=409,
        )
    if cfg.mode == "live" and settings.payment_mode != "live":
        raise CollectIQError(
            "Live payment mode is disabled on this server.",
            code="LIVE_MODE_DISABLED",
            status_code=403,
        )
    return RazorpayProvider(key_id, key_secret), cfg.mode


def get_merchant_config_status(
    db: Session,
    *,
    organization_id: UUID,
    verify_connectivity: bool = False,
) -> dict[str, Any]:
    """Return safe, secret-free Razorpay configuration & optional live connectivity status."""
    settings = get_settings()

    if settings.razorpay_credential_source == "env":
        allowed_org_id, org_err = _parse_allowed_org_id(settings)
        allowed_org_configured = allowed_org_id is not None
        org_allowed = allowed_org_id is not None and organization_id == allowed_org_id
        raw_key_id = settings.razorpay_key_id.strip()
        raw_key_secret = settings.razorpay_key_secret.strip()
        raw_webhook_secret = settings.razorpay_webhook_secret.strip()

        is_test_key = bool(raw_key_id) and raw_key_id.startswith("rzp_test_")
        live_mode_disabled = settings.payment_mode != "live"
        key_id_masked = mask_secret(raw_key_id) if is_test_key else ""

        base_resp: dict[str, Any] = {
            "provider": settings.payment_provider.strip().lower(),
            "mode": settings.payment_mode,
            "live_mode_disabled": live_mode_disabled,
            "credential_source": "env",
            "allowed_organization_configured": allowed_org_configured,
            "organization_allowed": org_allowed,
            "key_id_masked": key_id_masked,
            "webhook_secret_configured": bool(raw_webhook_secret),
            "verified_at": None,
        }

        if not live_mode_disabled:
            return {
                **base_resp,
                "configured": False,
                "status": "not_configured",
                "status_label": "NOT CONFIGURED",
                "message": "Live payment mode is disabled in this configuration.",
            }
        if not raw_key_id or not raw_key_secret:
            return {
                **base_resp,
                "configured": False,
                "status": "not_configured",
                "status_label": "NOT CONFIGURED",
                "message": (
                    "Razorpay test credentials are missing in backend .env "
                    "(set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET)."
                ),
            }
        if not is_test_key:
            return {
                **base_resp,
                "configured": False,
                "status": "not_configured",
                "status_label": "NOT CONFIGURED",
                "message": (
                    "Configured RAZORPAY_KEY_ID is not a test key (must start with rzp_test_). "
                    "Live credentials are rejected."
                ),
            }
        if org_err is not None or not allowed_org_configured:
            return {
                **base_resp,
                "configured": False,
                "status": "not_configured",
                "status_label": "NOT CONFIGURED",
                "message": org_err or "RAZORPAY_ALLOWED_ORGANIZATION_ID is not configured.",
            }
        if not org_allowed:
            return {
                **base_resp,
                "configured": False,
                "status": "not_configured",
                "status_label": "NOT CONFIGURED",
                "message": (
                    "This organization is not authorized to use the shared Razorpay test "
                    "merchant account."
                ),
            }

        if verify_connectivity:
            provider = RazorpayProvider(raw_key_id, raw_key_secret)
            try:
                ok = provider.verify_credentials()
            except httpx.HTTPError:
                return {
                    **base_resp,
                    "configured": True,
                    "status": "configured",
                    "status_label": "CONFIGURED",
                    "message": (
                        "Backend .env credentials are configured, but the live read-only "
                        "Razorpay connectivity check failed."
                    ),
                }
            if ok:
                return {
                    **base_resp,
                    "configured": True,
                    "status": "connected",
                    "status_label": "CONNECTED",
                    "verified_at": datetime.now(UTC).isoformat(),
                    "message": (
                        "Verified read-only connection to Razorpay Test API using backend .env "
                        "credentials."
                    ),
                }
            return {
                **base_resp,
                "configured": True,
                "status": "configured",
                "status_label": "CONFIGURED",
                "message": (
                    "Backend .env credentials are present, but Razorpay rejected the read-only "
                    "authentication check."
                ),
            }

        return {
            **base_resp,
            "configured": True,
            "status": "configured",
            "status_label": "CONFIGURED",
            "message": (
                "Razorpay test credentials are configured in backend .env. Run Verify Connection "
                "to confirm live API connectivity."
            ),
        }

    # --- Legacy per-organization encrypted DB mode (`org_db`) ---
    cfg = db.execute(
        select(MerchantPaymentConfig).where(
            MerchantPaymentConfig.organization_id == organization_id
        )
    ).scalar_one_or_none()
    if cfg is None:
        return {
            "configured": False,
            "provider": settings.payment_provider,
            "mode": settings.payment_mode,
            "live_mode_disabled": settings.payment_mode != "live",
            "credential_source": "org_db",
            "allowed_organization_configured": True,
            "organization_allowed": True,
            "is_active": False,
            "key_id_masked": "",
            "webhook_secret_configured": False,
            "verified_at": None,
            "status": "not_configured",
            "status_label": "NOT CONFIGURED",
            "message": "No per-organization merchant credentials configured.",
        }
    key_id = decrypt_secret(cfg.encrypted_key_id)
    has_secret = bool(decrypt_secret(cfg.encrypted_key_secret))
    has_wh = bool(decrypt_secret(cfg.encrypted_webhook_secret))
    ok = bool(cfg.is_active and key_id and has_secret)
    status_val = "configured" if ok else "not_configured"
    if ok and verify_connectivity and key_id:
        key_secret = decrypt_secret(cfg.encrypted_key_secret) or ""
        try:
            if RazorpayProvider(key_id, key_secret).verify_credentials():
                status_val = "connected"
        except httpx.HTTPError:
            status_val = "configured"
    return {
        "configured": ok,
        "provider": cfg.provider,
        "mode": cfg.mode,
        "live_mode_disabled": settings.payment_mode != "live",
        "credential_source": "org_db",
        "allowed_organization_configured": True,
        "organization_allowed": True,
        "is_active": cfg.is_active,
        "key_id_masked": mask_secret(key_id),
        "webhook_secret_configured": has_wh,
        "verified_at": datetime.now(UTC).isoformat()
        if status_val == "connected"
        else (cfg.verified_at.isoformat() if cfg.verified_at else None),
        "status": status_val,
        "status_label": status_val.replace("_", " ").upper(),
        "message": (
            "Organization merchant credentials are configured."
            if ok
            else "Organization merchant credentials are incomplete."
        ),
    }


def save_merchant_config(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    provider: str,
    mode: str,
    key_id: str,
    key_secret: str,
    webhook_secret: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Save per-organization credentials (blocked when `RAZORPAY_CREDENTIAL_SOURCE=env`)."""
    settings = get_settings()
    if settings.razorpay_credential_source == "env":
        raise CollectIQError(
            "Razorpay credentials are managed exclusively via backend .env "
            "(RAZORPAY_CREDENTIAL_SOURCE=env). Database merchant updates are disabled.",
            code="ENV_CREDENTIALS_MANAGED",
            status_code=409,
        )

    cleaned_provider = provider.strip().lower()
    cleaned_key_id = key_id.strip()
    cleaned_key_secret = key_secret.strip()
    if mode not in {"test", "live"}:
        raise CollectIQError("Payment mode must be 'test' or 'live'.", code="INVALID_MODE")
    if mode == "live" and settings.payment_mode != "live":
        raise CollectIQError(
            "Live payment mode is disabled on this server.",
            code="LIVE_MODE_DISABLED",
            status_code=403,
        )
    if (
        cleaned_provider == "razorpay"
        and mode == "test"
        and not cleaned_key_id.startswith("rzp_test_")
    ):
        raise CollectIQError(
            "Test mode requires a Razorpay test key starting with rzp_test_.",
            code="INVALID_TEST_KEY",
        )
    if mode == "live" and not cleaned_key_id.startswith("rzp_live_"):
        raise CollectIQError(
            "Live mode requires an explicit live Razorpay merchant key (rzp_live_*).",
            code="INVALID_LIVE_KEY",
        )

    cfg = db.execute(
        select(MerchantPaymentConfig).where(
            MerchantPaymentConfig.organization_id == organization_id
        )
    ).scalar_one_or_none()
    if cfg is None:
        cfg = MerchantPaymentConfig(organization_id=organization_id)
        db.add(cfg)

    cfg.provider = cleaned_provider
    cfg.mode = mode
    cfg.encrypted_key_id = encrypt_secret(cleaned_key_id)
    cfg.encrypted_key_secret = encrypt_secret(cleaned_key_secret)
    if webhook_secret is not None:
        cfg.encrypted_webhook_secret = encrypt_secret(webhook_secret.strip())
    cfg.is_active = True
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="recoveriq.merchant_config_saved",
        entity_type="merchant_payment_config",
        entity_id=cfg.id,
        request_id=request_id,
        after_summary={
            "provider": cfg.provider,
            "mode": cfg.mode,
            "key_id_masked": mask_secret(cleaned_key_id),
        },
    )
    db.commit()
    return get_merchant_config_status(db, organization_id=organization_id)


def create_payment_link_for_invoice(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    invoice_id: UUID,
    amount: Decimal,
    expires_in_hours: int = 168,
    provider_override: PaymentLinkProvider | None = None,
    request_id: str | None = None,
) -> PaymentLink:
    invoice = db.execute(
        select(Invoice)
        .where(Invoice.id == invoice_id, Invoice.organization_id == organization_id)
        .with_for_update()
    ).scalar_one_or_none()
    if invoice is None:
        raise NotFoundError("Invoice not found.")
    if invoice.status in TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}:
        raise ConflictError(f"Cannot create a payment link for a '{invoice.status}' invoice.")

    req_amt = to_money(amount)
    if req_amt <= ZERO or req_amt > invoice.outstanding_amount:
        raise CollectIQError(
            f"Payment link amount ({req_amt}) must be > 0 "
            f"and <= outstanding ({invoice.outstanding_amount}).",
            code="INVALID_LINK_AMOUNT",
        )

    customer = db.execute(
        select(Customer).where(
            Customer.id == invoice.customer_id,
            Customer.organization_id == organization_id,
        )
    ).scalar_one()

    provider, mode = _resolve_provider_for_org(
        db, organization_id=organization_id, provider_override=provider_override
    )

    expires_at = datetime.now(UTC) + timedelta(hours=expires_in_hours)
    ref_id = f"{invoice.invoice_number}-{int(datetime.now(UTC).timestamp())}"[:40]
    provider_resp = provider.create_payment_link(
        amount=req_amt,
        currency=invoice.currency,
        description=f"Payment for Invoice {invoice.invoice_number}",
        reference_id=ref_id,
        customer_name=customer.display_name,
        customer_email=customer.email,
        customer_phone=customer.phone_e164,
        expire_by_epoch=int(expires_at.timestamp()),
    )

    link = PaymentLink(
        organization_id=organization_id,
        customer_id=customer.id,
        invoice_id=invoice.id,
        provider=provider.provider_name,
        mode=mode,
        provider_link_id=str(provider_resp.get("id", "")) or None,
        short_url=str(provider_resp.get("short_url", "")) or None,
        amount=req_amt,
        currency=invoice.currency,
        status=str(provider_resp.get("status", "created")),
        expires_at=expires_at,
        provider_payload_summary={
            "reference_id": ref_id,
            "provider_status": provider_resp.get("status"),
        },
    )
    db.add(link)
    db.flush()
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="recoveriq.payment_link_created",
        entity_type="payment_link",
        entity_id=link.id,
        request_id=request_id,
        after_summary={
            "invoice_number": invoice.invoice_number,
            "amount": f"{req_amt:.2f}",
            "mode": mode,
            "provider_link_id": link.provider_link_id,
        },
    )
    db.commit()
    db.refresh(link)
    return link


def get_payment_link_for_org(
    db: Session,
    *,
    organization_id: UUID,
    link_id: UUID,
    refresh_from_provider: bool = False,
    provider_override: PaymentLinkProvider | None = None,
) -> PaymentLink:
    """Retrieve a tenant-scoped payment link, optionally refreshing status from provider API."""
    link = db.execute(
        select(PaymentLink).where(
            PaymentLink.id == link_id,
            PaymentLink.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if link is None:
        raise NotFoundError("Payment link not found.")

    if refresh_from_provider and link.provider_link_id:
        provider, _ = _resolve_provider_for_org(
            db, organization_id=organization_id, provider_override=provider_override
        )
        remote = provider.get_payment_link(provider_link_id=link.provider_link_id)
        remote_status = str(remote.get("status", "")).strip().lower()
        if remote_status:
            link.status = remote_status
            summary = dict(link.provider_payload_summary or {})
            summary["provider_status"] = remote_status
            link.provider_payload_summary = summary
            db.commit()
            db.refresh(link)
    return link


def cancel_payment_link_for_org(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    link_id: UUID,
    provider_override: PaymentLinkProvider | None = None,
    request_id: str | None = None,
) -> PaymentLink:
    """Cancel a payment link using the configured provider credentials and record audit trail."""
    link = db.execute(
        select(PaymentLink)
        .where(PaymentLink.id == link_id, PaymentLink.organization_id == organization_id)
        .with_for_update()
    ).scalar_one_or_none()
    if link is None:
        raise NotFoundError("Payment link not found.")
    if link.status in {"paid", "cancelled"}:
        raise ConflictError(f"Cannot cancel a payment link that is already '{link.status}'.")

    if link.provider_link_id:
        provider, _ = _resolve_provider_for_org(
            db, organization_id=organization_id, provider_override=provider_override
        )
        provider.cancel_payment_link(provider_link_id=link.provider_link_id)

    link.status = "cancelled"
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="recoveriq.payment_link_cancelled",
        entity_type="payment_link",
        entity_id=link.id,
        request_id=request_id,
        after_summary={"status": link.status, "provider_link_id": link.provider_link_id},
    )
    db.commit()
    db.refresh(link)
    return link


def process_razorpay_webhook(
    db: Session,
    *,
    raw_body: bytes,
    signature_header: str | None,
    event_id: str,
    payload: dict[str, Any],
    webhook_secret_override: str | None = None,
) -> dict[str, Any]:
    """Verify raw-body signature, enforce idempotency, and reconcile verified payments."""
    settings = get_settings()
    event_type = str(payload.get("event", "unknown"))
    link_entity = payload.get("payload", {}).get("payment_link", {}).get("entity", {})
    pay_entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    provider_link_id = str(link_entity.get("id") or pay_entity.get("payment_link_id") or "")

    link: PaymentLink | None = None
    # Strictly use environment webhook secret in `env` mode
    webhook_secret = webhook_secret_override or settings.razorpay_webhook_secret.strip()
    if settings.razorpay_credential_source == "org_db" and not webhook_secret_override:
        webhook_secret = ""
    if provider_link_id:
        link = db.execute(
            select(PaymentLink)
            .where(PaymentLink.provider_link_id == provider_link_id)
            .with_for_update()
        ).scalar_one_or_none()
        if (
            link is not None
            and not webhook_secret_override
            and settings.razorpay_credential_source == "org_db"
        ):
            cfg = db.execute(
                select(MerchantPaymentConfig).where(
                    MerchantPaymentConfig.organization_id == link.organization_id
                )
            ).scalar_one_or_none()
            if cfg is not None:
                decrypted = decrypt_secret(cfg.encrypted_webhook_secret)
                if decrypted:
                    webhook_secret = decrypted

    sig_valid = verify_razorpay_signature(raw_body, signature_header, webhook_secret)
    if not sig_valid:
        raise CollectIQError(
            "Invalid webhook signature.", code="INVALID_WEBHOOK_SIGNATURE", status_code=401
        )
    if not event_id or len(event_id) > 128 or len(event_type) > 80:
        raise CollectIQError("Invalid event identifier.")
    # Authenticate first. The link lock serializes retries for this invoice.
    existing_evt = db.execute(
        select(WebhookEvent).where(
            WebhookEvent.provider == "razorpay",
            WebhookEvent.event_id == event_id,
        )
    ).scalar_one_or_none()
    if existing_evt is not None:
        return {"status": "duplicate_ignored", "event_id": event_id}

    evt = WebhookEvent(
        organization_id=link.organization_id if link else None,
        provider="razorpay",
        event_id=event_id,
        event_type=event_type,
        signature_valid=sig_valid,
        processing_status="received",
        payload_json=payload,
    )
    db.add(evt)

    if link is None:
        evt.processing_status = "manual_review"
        evt.error_message = "No matching PaymentLink found for provider_link_id."
        db.commit()
        return {"status": "manual_review", "reason": evt.error_message}

    if settings.razorpay_credential_source == "env":
        allowed_org_id, _ = _parse_allowed_org_id(settings)
        if not webhook_secret_override and link.organization_id != allowed_org_id:
            evt.processing_status = "manual_review"
            evt.error_message = (
                "Matched PaymentLink does not belong to RAZORPAY_ALLOWED_ORGANIZATION_ID."
            )
            db.commit()
            return {"status": "manual_review", "reason": evt.error_message}

    if event_type in {"payment_link.paid", "payment.captured"}:
        paid_paise = pay_entity.get("amount") or link_entity.get("amount_paid")
        currency = str(pay_entity.get("currency") or link_entity.get("currency") or "").upper()
        if (
            type(paid_paise) is not int
            or paid_paise <= 0
            or not pay_entity.get("id")
            or len(str(pay_entity.get("id"))) > 120
            or pay_entity.get("status", "captured") != "captured"
            or pay_entity.get("captured") is False
            or link_entity.get("status", "paid") != "paid"
            or link.status in {"cancelled", "expired"}
        ):
            evt.processing_status = "manual_review"
            evt.error_message = "Invalid payment details or inactive link."
            db.commit()
            return {"status": "manual_review", "reason": evt.error_message}

        paid_amount = (Decimal(str(paid_paise)) / Decimal("100")).quantize(Decimal("0.01"))
        if currency != link.currency:
            evt.processing_status = "manual_review"
            evt.error_message = f"Currency mismatch: expected {link.currency}, got {currency}."
            db.commit()
            return {"status": "manual_review", "reason": evt.error_message}
        if paid_amount != link.amount:
            evt.processing_status = "manual_review"
            evt.error_message = f"Amount mismatch: link {link.amount}, webhook {paid_amount}."
            db.commit()
            return {"status": "manual_review", "reason": evt.error_message}

        if link.status == "paid":
            evt.processing_status = "duplicate_ignored"
            evt.processed_at = datetime.now(UTC)
            db.commit()
            return {"status": "already_reconciled", "payment_link_id": str(link.id)}

        # Reuse established receivables domain service!
        payment = record_payment(
            db,
            organization_id=link.organization_id,
            actor_id=None,  # System webhook actor (no human user)
            payload=PaymentCreate(
                customer_id=link.customer_id,
                payment_date=business_today(),
                amount=paid_amount,
                currency=link.currency,
                payment_mode={"upi": PaymentMode.UPI, "card": PaymentMode.CARD}.get(
                    str(pay_entity.get("method")), PaymentMode.OTHER
                ),
                reference_number=str(pay_entity.get("id") or event_id),
                notes=f"Reconciled via verified Razorpay webhook ({event_id})",
                allocations=[
                    AllocationItemInput(invoice_id=link.invoice_id, allocated_amount=paid_amount)
                ],
            ),
            idempotency_key=f"rzp_link:{link.id}",
            commit=False,
        )
        link.status = "paid"
        link.payment_id = payment.id

        # Update linked confirmed/pending commitments from VERIFIED payment!
        commitments = (
            db.execute(
                select(PaymentCommitment).where(
                    PaymentCommitment.organization_id == link.organization_id,
                    PaymentCommitment.invoice_id == link.invoice_id,
                    PaymentCommitment.status.in_(["confirmed", "pending", "partially_fulfilled"]),
                )
            )
            .scalars()
            .all()
        )
        remaining = paid_amount
        for c in sorted(commitments, key=lambda item: (item.created_at, str(item.id))):
            if remaining <= 0:
                break
            applied = (
                remaining
                if c.promised_amount is None
                else min(remaining, max(Decimal(0), c.promised_amount - c.fulfilled_amount))
            )
            remaining -= applied
            c.fulfilled_amount = to_money(c.fulfilled_amount) + applied
            if c.promised_amount is not None and c.fulfilled_amount >= to_money(c.promised_amount):
                c.status = "fulfilled"
            else:
                c.status = "partially_fulfilled"

        evt.processing_status = "reconciled"
        evt.processed_at = datetime.now(UTC)
        db.commit()
        return {
            "status": "reconciled",
            "payment_id": str(payment.id),
            "invoice_id": str(link.invoice_id),
        }

    if link.status == "paid" and event_type in {"payment_link.cancelled", "payment_link.expired"}:
        evt.processing_status = "ignored_stale_event"
        db.commit()
        return {"status": "ignored", "event_type": event_type}
    if event_type == "payment_link.cancelled":
        link.status = "cancelled"
        evt.processing_status = "processed"
        evt.processed_at = datetime.now(UTC)
        db.commit()
        return {"status": "cancelled", "payment_link_id": str(link.id)}

    if event_type == "payment_link.expired":
        link.status = "expired"
        evt.processing_status = "processed"
        evt.processed_at = datetime.now(UTC)
        db.commit()
        return {"status": "expired", "payment_link_id": str(link.id)}

    evt.processing_status = "ignored_event_type"
    evt.processed_at = datetime.now(UTC)
    db.commit()
    return {"status": "ignored", "event_type": event_type}
