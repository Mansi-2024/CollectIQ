"""Isolated non-monetary payment simulator provider for synthetic demo workspaces.

SAFETY INVARIANTS:
- NEVER contacts Razorpay or any external payment processor.
- NEVER generates real UPI URIs or money-transfer QR codes.
- Uses cryptographically secure opaque URL-safe checkout tokens (`secrets.token_urlsafe(32)`).
- Stores only SHA-256 hashes of public checkout tokens for lookup authentication.
"""

from __future__ import annotations

import hashlib
import secrets
from decimal import Decimal
from typing import Any

from app.core.config import get_settings
from app.payments.providers.razorpay import PaymentLinkProvider


def generate_checkout_token() -> tuple[str, str]:
    """Return `(raw_opaque_token, sha256_hex_digest)`."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_checkout_token(raw)


def hash_checkout_token(raw_token: str) -> str:
    """Return SHA-256 hex digest of an opaque checkout token."""
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()


def build_checkout_url(raw_token: str, base_url: str | None = None) -> str:
    """Construct shareable frontend checkout URL from `PUBLIC_FRONTEND_URL`."""
    resolved = (base_url or get_settings().public_frontend_url or "http://localhost:5173").strip()
    return f"{resolved.rstrip('/')}/pay/{raw_token}"


def build_simulation_reference(prefix: str = "SIM-PAY") -> str:
    """Return a clearly labeled non-monetary simulation reference string."""
    return f"{prefix}-{secrets.token_hex(4).upper()}"


class SimulatorPaymentProvider(PaymentLinkProvider):
    """Non-monetary payment link provider extending the existing `PaymentLinkProvider` ABC."""

    provider_name = "simulator"

    def __init__(self, *, public_frontend_url: str | None = None) -> None:
        self._public_frontend_url = (
            public_frontend_url or get_settings().public_frontend_url
        ).rstrip("/")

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
        del description, customer_name, customer_email, customer_phone, expire_by_epoch
        raw_token, token_hash = generate_checkout_token()
        provider_link_id = build_simulation_reference("sim_plink")
        return {
            "id": provider_link_id,
            "provider": self.provider_name,
            "mode": "test",
            "is_simulated": True,
            "currency": currency.upper(),
            "amount": f"{amount:.2f}",
            "reference_id": reference_id,
            "raw_token": raw_token,
            "token_hash": token_hash,
            "short_url": build_checkout_url(raw_token, self._public_frontend_url),
            "status": "created",
        }

    def cancel_payment_link(self, *, provider_link_id: str) -> dict[str, Any]:
        return {
            "id": provider_link_id,
            "provider": self.provider_name,
            "status": "cancelled",
            "is_simulated": True,
        }

    def get_payment_link(self, *, provider_link_id: str) -> dict[str, Any]:
        return {
            "id": provider_link_id,
            "provider": self.provider_name,
            "is_simulated": True,
        }

    def verify_credentials(self) -> bool:
        settings = get_settings()
        return (
            settings.payment_provider.strip().lower() == "simulator"
            and settings.enable_payment_simulator
            and settings.payment_mode == "test"
        )
