import smtplib
from email.message import EmailMessage
from typing import Any

from app.core.config import get_settings


def get_email_sms_status() -> dict[str, Any]:
    s = get_settings()
    email_ok = bool(s.email_enabled and s.email_host and s.email_from_address)
    sms_ok = bool(s.sms_enabled and s.sms_provider)
    return {
        "email": {
            "configured": email_ok,
            "status": "configured" if email_ok else "disconnected",
            "provider": s.email_provider or ("smtp" if s.email_host else None),
        },
        "sms": {
            "configured": sms_ok,
            "status": "configured" if sms_ok else "disconnected",
            "provider": s.sms_provider or None,
        },
    }


def send_email_smtp(
    *,
    to_address: str,
    subject: str,
    body_text: str,
) -> dict[str, Any]:
    s = get_settings()
    if not (s.email_enabled and s.email_host and s.email_from_address):
        return {
            "sent": False,
            "delivery_status": "provider_disconnected",
            "provider_name": "smtp",
            "failure_reason": "Email SMTP provider is not configured.",
        }
    msg = EmailMessage()
    msg["From"] = s.email_from_address
    msg["To"] = to_address
    msg["Subject"] = subject
    msg.set_content(body_text)

    with smtplib.SMTP(s.email_host, s.email_port, timeout=15) as server:
        server.starttls()
        if s.email_username and s.email_password:
            server.login(s.email_username, s.email_password)
        server.send_message(msg)

    return {
        "sent": True,
        "delivery_status": "accepted",
        "provider_name": s.email_provider or "smtp",
    }
