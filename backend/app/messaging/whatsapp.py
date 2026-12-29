"""Official Meta WhatsApp Business Platform Cloud API adapter.

Strictly uses the official Graph API (no WhatsApp Web scraping or unofficial automation).
Enforces:
- Webhook verification handshake and HMAC-SHA256 signature validation.
- 24-hour customer-service window (templates required outside the window).
- Honest `disconnected` status when WHATSAPP_ENABLED=false or credentials are missing.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import CollectIQError
from app.models import Conversation, ConversationMessage, Organization, WebhookEvent


def get_whatsapp_status() -> dict[str, Any]:
    s = get_settings()
    configured = bool(s.whatsapp_enabled and s.whatsapp_access_token and s.whatsapp_phone_number_id)
    missing: list[str] = []
    if not s.whatsapp_enabled:
        missing.append("WHATSAPP_ENABLED=true")
    if not s.whatsapp_access_token:
        missing.append("WHATSAPP_ACCESS_TOKEN")
    if not s.whatsapp_phone_number_id:
        missing.append("WHATSAPP_PHONE_NUMBER_ID")
    if not s.whatsapp_app_secret:
        missing.append("WHATSAPP_APP_SECRET")
    if not s.whatsapp_verify_token:
        missing.append("WHATSAPP_VERIFY_TOKEN")
    if not s.whatsapp_organization_id:
        missing.append("WHATSAPP_ORGANIZATION_ID")
    configured = configured and not missing
    return {
        "channel": "whatsapp",
        "configured": configured,
        "status": "configured" if configured else "disconnected",
        "api_version": s.whatsapp_api_version,
        "missing_requirements": missing,
    }


def verify_webhook_handshake(
    mode: str | None, verify_token: str | None, challenge: str | None
) -> str | None:
    s = get_settings()
    if (
        mode == "subscribe"
        and s.whatsapp_verify_token
        and verify_token
        and hmac.compare_digest(verify_token.encode(), s.whatsapp_verify_token.encode())
    ):
        return challenge or ""
    return None


def verify_whatsapp_signature(raw_body: bytes, signature_header: str | None) -> bool:
    s = get_settings()
    if not s.whatsapp_app_secret or not signature_header or not signature_header.isascii():
        return False
    if not signature_header.startswith("sha256="):
        return False
    expected = (
        "sha256="
        + hmac.new(
            s.whatsapp_app_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).hexdigest()
    )
    return hmac.compare_digest(expected, signature_header)


def is_within_24h_window(last_inbound_at: datetime | None, *, now: datetime | None = None) -> bool:
    if last_inbound_at is None:
        return False
    ref = now or datetime.now(UTC)
    ts = last_inbound_at if last_inbound_at.tzinfo else last_inbound_at.replace(tzinfo=UTC)
    return (ref - ts) <= timedelta(hours=24)


def send_whatsapp_message(
    *,
    recipient_e164: str,
    body_text: str,
    template_name: str | None = None,
    last_inbound_at: datetime | None = None,
) -> dict[str, Any]:
    s = get_settings()
    if not (s.whatsapp_enabled and s.whatsapp_access_token and s.whatsapp_phone_number_id):
        return {
            "sent": False,
            "delivery_status": "provider_disconnected",
            "provider_name": "whatsapp_cloud_api",
            "failure_reason": "WhatsApp Business Platform credentials are not configured.",
        }

    in_window = is_within_24h_window(last_inbound_at)
    if not in_window and not template_name:
        return {
            "sent": False,
            "delivery_status": "blocked_policy",
            "provider_name": "whatsapp_cloud_api",
            "failure_reason": (
                "Outside the 24-hour customer-service window. "
                "An approved WhatsApp message template is required."
            ),
        }

    url = (
        f"https://graph.facebook.com/{s.whatsapp_api_version}/{s.whatsapp_phone_number_id}/messages"
    )
    payload: dict[str, Any]
    if template_name:
        payload = {
            "messaging_product": "whatsapp",
            "to": recipient_e164.lstrip("+"),
            "type": "template",
            "template": {"name": template_name, "language": {"code": "en"}},
        }
    else:
        payload = {
            "messaging_product": "whatsapp",
            "to": recipient_e164.lstrip("+"),
            "type": "text",
            "text": {"body": body_text},
        }

    with httpx.Client(timeout=20) as client:
        res = client.post(
            url,
            headers={"Authorization": f"Bearer {s.whatsapp_access_token}"},
            json=payload,
        )
        res.raise_for_status()
        data = res.json()
    msg_id = str(data.get("messages", [{}])[0].get("id", "")) or None
    return {
        "sent": True,
        "delivery_status": "accepted",
        "provider_name": "whatsapp_cloud_api",
        "provider_message_id": msg_id,
    }


def receive_messages(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """One explicit phone-to-organization mapping. Never infer ownership from sender."""
    cfg = get_settings()
    try:
        org_id = UUID(cfg.whatsapp_organization_id)
    except ValueError:
        raise CollectIQError("WhatsApp organization unavailable.", status_code=503) from None
    if (
        not cfg.whatsapp_enabled
        or not cfg.whatsapp_phone_number_id
        or db.scalar(
            select(Organization.id)
            .where(Organization.id == org_id, Organization.is_active.is_(True))
            .with_for_update()
        )
        is None
    ):
        raise CollectIQError("Inbound channel unavailable.", status_code=503)
    count = 0
    try:
        for entry in payload["entry"]:
            if (
                cfg.whatsapp_business_account_id
                and entry.get("id") != cfg.whatsapp_business_account_id
            ):
                raise CollectIQError("Unknown account.", status_code=403)
            for change in entry["changes"]:
                value = change["value"]
                if value["metadata"]["phone_number_id"] != cfg.whatsapp_phone_number_id:
                    raise CollectIQError("Unknown receiving number.", status_code=403)
                for msg in value.get("messages", []):
                    if msg.get("type") != "text":
                        continue
                    mid = msg["id"]
                    sender = msg["from"]
                    body = msg["text"]["body"]
                    if not all(
                        isinstance(v, str) and v.strip() and len(v) <= limit
                        for v, limit in [(mid, 160), (sender, 160), (body, 16000)]
                    ):
                        raise ValueError()
                    key = hashlib.sha256(f"{org_id}:{mid}".encode()).hexdigest()
                    if db.scalar(
                        select(WebhookEvent.id).where(
                            WebhookEvent.organization_id == org_id,
                            WebhookEvent.provider == "whatsapp",
                            WebhookEvent.event_id == key,
                        )
                    ):
                        continue
                    conv = db.scalar(
                        select(Conversation).where(
                            Conversation.organization_id == org_id,
                            Conversation.channel == "whatsapp",
                            Conversation.external_thread_id == sender,
                        )
                    )
                    if conv is None:
                        conv = Conversation(
                            organization_id=org_id, channel="whatsapp", external_thread_id=sender
                        )
                        db.add(conv)
                        db.flush()
                    db.add(
                        ConversationMessage(
                            organization_id=org_id,
                            conversation_id=conv.id,
                            provider_message_id=mid,
                            raw_text=body,
                            sender_identifier=sender,
                            message_timestamp=datetime.fromtimestamp(int(msg["timestamp"]), UTC),
                        )
                    )
                    db.add(
                        WebhookEvent(
                            organization_id=org_id,
                            provider="whatsapp",
                            event_id=key,
                            event_type="message",
                            signature_valid=True,
                            processing_status="received",
                            payload_json={"type": "text"},
                        )
                    )
                    db.flush()
                    count += 1
    except (TypeError, ValueError, KeyError, AttributeError, OSError, OverflowError):
        raise CollectIQError("Invalid WhatsApp message.", status_code=400) from None
    db.commit()
    return {"status": "received" if count else "ignored", "messages_created": count}
