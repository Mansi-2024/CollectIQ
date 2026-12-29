"""Razorpay Payment Links adapter (test mode default, official API v1).

Reference:
- https://razorpay.com/docs/api/payments/payment-links
- https://razorpay.com/docs/webhooks
"""

from __future__ import annotations

import hashlib
import hmac
from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Any

import httpx


def verify_razorpay_signature(raw_body: bytes, signature: str | None, webhook_secret: str) -> bool:
    if not webhook_secret or not signature or not signature.isascii():
        return False
    expected = hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def to_minor_units(amount: Decimal) -> int:
    """Convert INR Decimal rupees to integer paise strictly without binary float drift."""
    return int((amount * Decimal("100")).to_integral_exact())


class PaymentLinkProvider(ABC):
    provider_name: str

    @abstractmethod
    def create_payment_link(
        self,
        *,
        amount: Decimal,
        currency: str,
        description: str,
        reference_id: str,
        customer_name: str,
        customer_email: str | None,
        customer_phone: str | None,
        expire_by_epoch: int | None,
    ) -> dict[str, Any]:
        """Create a payment link via the connected merchant account."""

    @abstractmethod
    def cancel_payment_link(self, *, provider_link_id: str) -> dict[str, Any]:
        """Cancel an active payment link via the connected merchant account."""

    def get_payment_link(self, *, provider_link_id: str) -> dict[str, Any]:
        """Fetch an existing payment link status via the connected merchant account."""
        raise NotImplementedError("get_payment_link is not implemented by this provider.")

    def verify_credentials(self) -> bool:
        """Perform a safe, read-only authentication probe against the provider API."""
        raise NotImplementedError("verify_credentials is not implemented by this provider.")


class RazorpayProvider(PaymentLinkProvider):
    provider_name = "razorpay"

    def __init__(
        self, key_id: str, key_secret: str, *, base_url: str = "https://api.razorpay.com/v1"
    ) -> None:
        self._key_id = key_id
        self._key_secret = key_secret
        self._base_url = base_url.rstrip("/")

    def create_payment_link(
        self,
        *,
        amount: Decimal,
        currency: str,
        description: str,
        reference_id: str,
        customer_name: str,
        customer_email: str | None,
        customer_phone: str | None,
        expire_by_epoch: int | None,
    ) -> dict[str, Any]:
        customer_obj: dict[str, str] = {"name": customer_name}
        if customer_email:
            customer_obj["email"] = customer_email
        if customer_phone:
            customer_obj["contact"] = customer_phone

        payload: dict[str, Any] = {
            "amount": to_minor_units(amount),
            "currency": currency.upper(),
            "accept_partial": False,
            "description": description[:200],
            "reference_id": reference_id[:40],
            "customer": customer_obj,
            "notify": {"sms": False, "email": False},
            "reminder_enable": False,
        }
        if expire_by_epoch is not None:
            payload["expire_by"] = expire_by_epoch

        with httpx.Client(timeout=20) as client:
            res = client.post(
                f"{self._base_url}/payment_links",
                auth=(self._key_id, self._key_secret),
                json=payload,
            )
            res.raise_for_status()
            return res.json()  # type: ignore[no-any-return]

    def cancel_payment_link(self, *, provider_link_id: str) -> dict[str, Any]:
        with httpx.Client(timeout=20) as client:
            res = client.post(
                f"{self._base_url}/payment_links/{provider_link_id}/cancel",
                auth=(self._key_id, self._key_secret),
            )
            res.raise_for_status()
            return res.json()  # type: ignore[no-any-return]

    def get_payment_link(self, *, provider_link_id: str) -> dict[str, Any]:
        with httpx.Client(timeout=20) as client:
            res = client.get(
                f"{self._base_url}/payment_links/{provider_link_id}",
                auth=(self._key_id, self._key_secret),
            )
            res.raise_for_status()
            return res.json()  # type: ignore[no-any-return]

    def verify_credentials(self) -> bool:
        """Strictly read-only GET /v1/payment_links?count=1 authentication check."""
        with httpx.Client(timeout=15) as client:
            res = client.get(
                f"{self._base_url}/payment_links",
                params={"count": 1},
                auth=(self._key_id, self._key_secret),
            )
            return res.status_code == 200
