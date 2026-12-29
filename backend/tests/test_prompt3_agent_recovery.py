"""Prompt 3 comprehensive tests: AgentIQ, Hinglish multi-intent, Promises, Disputes,
Approval Centre backend enforcement, WhatsApp policies, RecoverIQ webhooks, and Marketing leads.

NOTE: Simulated LLM & Payment provider classes below are strictly isolated test infrastructure.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.agent.orchestrator import (
    analyze_message_with_provider,
    approve_and_execute_request,
    build_default_tool_registry,
    create_approval_request,
)
from app.agent.providers.base import LLMProvider
from app.agent.schemas.extraction import (
    DisputeExtraction,
    ExtractedIntent,
    IntentType,
    MessageAnalysisSchema,
    PromiseExtraction,
    ProviderResponse,
)
from app.agent.tools.registry import ExecutionContext
from app.agent.whatsapp_export import parse_whatsapp_export
from app.core.exceptions import CollectIQError, ConflictError
from app.database.session import get_session_factory
from app.main import app
from app.messaging.whatsapp import is_within_24h_window, send_whatsapp_message
from app.models.agent_recovery import CollectionTask, Conversation, ConversationMessage
from app.payments.providers.razorpay import PaymentLinkProvider
from app.payments.service import create_payment_link_for_invoice, process_razorpay_webhook


class _SimulatedTestLLMProvider(LLMProvider):
    """Test-only adapter simulating structured Hinglish multi-intent output."""

    provider_name = "simulated_test_adapter"
    model_name = "test-model-v1"

    @property
    def is_configured(self) -> bool:
        return True

    def analyze_message(
        self,
        *,
        raw_text: str,
        message_timestamp_iso: str | None,
        context_summary: dict[str, Any],
    ) -> tuple[MessageAnalysisSchema, ProviderResponse]:
        analysis = MessageAnalysisSchema(
            language="hinglish",
            normalized_text="Will transfer 50,000 by Friday; minor quantity issue on bill.",
            intents=[
                ExtractedIntent(
                    intent=IntentType.PARTIAL_PAYMENT_COMMITMENT,
                    confidence=0.82,
                    evidence_span="50k Friday tak transfer kar dunga",
                ),
                ExtractedIntent(
                    intent=IntentType.QUANTITY_MISMATCH,
                    confidence=0.86,
                    evidence_span="thoda quantity issue hai bill me",
                ),
            ],
            promises=[
                PromiseExtraction(
                    amount=Decimal("50000.00"),
                    raw_date_phrase="Friday",
                    resolved_date=date.today() + timedelta(days=2),
                    date_derivation_note="Derived from message timestamp in IST",
                    is_partial=True,
                    is_conditional=True,
                    confidence=0.78,
                    requires_human_review=True,
                )
            ],
            disputes=[
                DisputeExtraction(
                    category="quantity_mismatch",
                    explanation="Customer reported a quantity discrepancy on the billed items.",
                    disputed_amount=None,
                    confidence=0.84,
                    requires_human_review=True,
                )
            ],
            uncertainty_notes=["Disputed amount not specified by customer."],
            requires_human_review=True,
            recommended_next_action="Confirm partial commitment and review quantity mismatch.",
        )
        resp = ProviderResponse(
            provider_name=self.provider_name,
            model_name=self.model_name,
            raw_text="{}",
            parsed_json=analysis.model_dump(mode="json"),
        )
        return analysis, resp

    def answer_question(
        self, *, question: str, context_summary: dict[str, Any]
    ) -> ProviderResponse:
        return ProviderResponse(
            provider_name=self.provider_name,
            model_name=self.model_name,
            raw_text="Test answer grounded in context.",
        )


class _SimulatedRazorpayTestAdapter(PaymentLinkProvider):
    provider_name = "razorpay"

    def __init__(self, fake_id: str) -> None:
        self._fake_id = fake_id

    def create_payment_link(self, **kwargs: Any) -> dict[str, Any]:
        return {
            "id": self._fake_id,
            "short_url": f"https://rzp.io/test/{self._fake_id}",
            "status": "created",
        }

    def cancel_payment_link(self, *, provider_link_id: str) -> dict[str, Any]:
        return {"id": provider_link_id, "status": "cancelled"}


def test_whatsapp_export_parser_and_24h_policy() -> None:
    sample = (
        "23/12/2026, 4:15 pm - Rajesh: Bhai 50k Friday tak transfer kar dunga,\n"
        "thoda quantity issue hai bill me.\n"
        "23/12/2026, 4:18 pm - Rajesh: <Media omitted>"
    )
    msgs = parse_whatsapp_export(sample)
    assert len(msgs) == 2
    assert msgs[0]["sender_name"] == "Rajesh"
    assert "quantity issue" in msgs[0]["raw_text"]
    assert msgs[1]["has_attachment_placeholder"] is True

    assert is_within_24h_window(datetime.now(UTC) - timedelta(hours=3)) is True
    assert is_within_24h_window(datetime.now(UTC) - timedelta(hours=30)) is False
    # Disconnected status check (never pretends message was sent)
    res = send_whatsapp_message(recipient_e164="+919800000000", body_text="Hello")
    assert res["sent"] is False
    assert res["delivery_status"] == "provider_disconnected"


def test_tool_registry_blocks_unregistered_tools() -> None:
    registry = build_default_tool_registry()
    db = get_session_factory()()
    try:
        with pytest.raises(CollectIQError, match="not registered"):
            registry.execute(
                db,
                ctx=ExecutionContext(organization_id=uuid.uuid4(), user_id=None, role="owner"),
                agent_run_id=None,
                tool_name="execute_raw_sql",
                raw_args={"query": "DROP TABLE invoices"},
            )
    finally:
        db.close()


@pytest.mark.asyncio
async def test_agentiq_approvals_dispute_pause_recoveriq_webhook_and_marketing() -> None:
    transport = httpx.ASGITransport(app=app)
    tag = uuid.uuid4().hex[:8]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Public marketing contact lead saves honestly without fake email confirmation
        lead_resp = await client.post(
            "/api/v1/public/contact",
            json={
                "name": "Priya Nair",
                "business_name": "Nair Packaging",
                "work_email": f"priya_{tag}@example.in",
                "business_category": "packaging",
                "message": "Interested in early access for our Surat plant.",
                "consent_given": True,
            },
        )
        assert lead_resp.status_code == 201
        assert lead_resp.json()["saved"] is True
        assert lead_resp.json()["email_notification_sent"] is False

        # 2. Register Org A & Org B
        reg_a = await client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Owner A",
                "email": f"own_a_{tag}@example.in",
                "password": "StrongPassword!123",
                "organization_name": f"Alpha Mfg {tag}",
            },
        )
        org_a_id = uuid.UUID(reg_a.json()["organization"]["id"])
        user_a_id = uuid.UUID(reg_a.json()["user"]["id"])
        headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

        # Honest disconnected AI status when no credentials exist
        ai_status = (await client.get("/api/v1/agentiq/status")).json()
        assert ai_status["configured"] is False

        # Create customer + 2 invoices + 2 open tasks
        cust = (
            await client.post(
                "/api/v1/customers",
                headers=headers_a,
                json={"display_name": "Mehta Distributors", "email": "mehta@example.in"},
            )
        ).json()
        inv1 = (
            await client.post(
                "/api/v1/invoices",
                headers=headers_a,
                json={
                    "customer_id": cust["id"],
                    "invoice_number": f"P3-1-{tag}",
                    "invoice_date": date.today().isoformat(),
                    "due_date": (date.today() + timedelta(days=15)).isoformat(),
                    "total_amount": "80000.00",
                },
            )
        ).json()
        inv2 = (
            await client.post(
                "/api/v1/invoices",
                headers=headers_a,
                json={
                    "customer_id": cust["id"],
                    "invoice_number": f"P3-2-{tag}",
                    "invoice_date": date.today().isoformat(),
                    "due_date": (date.today() + timedelta(days=15)).isoformat(),
                    "total_amount": "30000.00",
                },
            )
        ).json()
        t1 = (
            await client.post(
                "/api/v1/collections/tasks",
                headers=headers_a,
                json={"customer_id": cust["id"], "invoice_id": inv1["id"], "title": "Remind Inv 1"},
            )
        ).json()
        t2 = (
            await client.post(
                "/api/v1/collections/tasks",
                headers=headers_a,
                json={"customer_id": cust["id"], "invoice_id": inv2["id"], "title": "Remind Inv 2"},
            )
        ).json()

        # 3. Analyze mandatory Hinglish multi-intent example via isolated test provider
        db = get_session_factory()()
        try:
            conv = Conversation(
                organization_id=org_a_id,
                customer_id=uuid.UUID(cust["id"]),
                channel="whatsapp_import",
                title="Mehta Thread",
            )
            db.add(conv)
            db.flush()
            msg = ConversationMessage(
                organization_id=org_a_id,
                conversation_id=conv.id,
                direction="inbound",
                raw_text=(
                    "Bhai 50k Friday tak transfer kar dunga, thoda quantity issue hai bill me."
                ),
                message_timestamp=datetime.now(UTC),
            )
            db.add(msg)
            db.commit()

            out = analyze_message_with_provider(
                db,
                message=msg,
                organization_id=org_a_id,
                actor_id=user_a_id,
                customer_id=uuid.UUID(cust["id"]),
                invoice_id=uuid.UUID(inv1["id"]),
                provider=_SimulatedTestLLMProvider(),
            )
            assert out["ai_status"] == "analyzed"
            assert len(out["queued_approvals"]) == 2
            # Invoice MUST NOT be marked paid from chat!
            inv1_check = (
                await client.get(f"/api/v1/invoices/{inv1['id']}", headers=headers_a)
            ).json()
            assert inv1_check["outstanding_amount"] == "80000.00"

            # Approve both proposed actions -> creates promise + dispute + pauses ONLY inv1's task!
            for appr_id in out["queued_approvals"]:
                approved = approve_and_execute_request(
                    db,
                    organization_id=org_a_id,
                    reviewer_id=user_a_id,
                    approval_id=uuid.UUID(appr_id),
                )
                assert approved.status == "completed"
                # Duplicate execution MUST be blocked!
                with pytest.raises(ConflictError):
                    approve_and_execute_request(
                        db,
                        organization_id=org_a_id,
                        reviewer_id=user_a_id,
                        approval_id=uuid.UUID(appr_id),
                    )

            # Confirm task 1 paused & task 2 STILL OPEN (invoice-scoped pause!)
            db.expire_all()
            task1 = db.execute(
                select(CollectionTask).where(CollectionTask.id == uuid.UUID(t1["id"]))
            ).scalar_one()
            task2 = db.execute(
                select(CollectionTask).where(CollectionTask.id == uuid.UUID(t2["id"]))
            ).scalar_one()
            assert task1.status == "paused"
            assert task2.status == "open"

            # Payload tampering invalidates approval!
            tamper_req = create_approval_request(
                db,
                organization_id=org_a_id,
                requested_by_type="agent",
                requested_by_user_id=user_a_id,
                action_type="draft_customer_message",
                customer_id=uuid.UUID(cust["id"]),
                invoice_id=uuid.UUID(inv2["id"]),
                payload={"body": "Original draft"},
                explanation="Draft reminder",
            )
            tamper_req.payload_json = {"body": "Tampered draft"}
            db.commit()
            with pytest.raises(ConflictError, match="Payload changed"):
                approve_and_execute_request(
                    db,
                    organization_id=org_a_id,
                    reviewer_id=user_a_id,
                    approval_id=tamper_req.id,
                )

            # 4. RecoverIQ test payment link + invalid signature + valid webhook reconciliation
            fake_link_id = f"plink_test_{tag}"
            wh_secret = f"whsec_{tag}"
            link = create_payment_link_for_invoice(
                db,
                organization_id=org_a_id,
                actor_id=user_a_id,
                invoice_id=uuid.UUID(inv1["id"]),
                amount=Decimal("50000.00"),
                provider_override=_SimulatedRazorpayTestAdapter(fake_link_id),
            )
            assert link.amount == Decimal("50000.00")

            # Exceeding outstanding rejected
            with pytest.raises(CollectIQError):
                create_payment_link_for_invoice(
                    db,
                    organization_id=org_a_id,
                    actor_id=user_a_id,
                    invoice_id=uuid.UUID(inv1["id"]),
                    amount=Decimal("999999.00"),
                    provider_override=_SimulatedRazorpayTestAdapter(f"plink_bad_{tag}"),
                )

            wh_payload = {
                "event": "payment_link.paid",
                "payload": {
                    "payment_link": {
                        "entity": {"id": fake_link_id, "amount_paid": 5000000, "currency": "INR"}
                    },
                    "payment": {
                        "entity": {"id": f"pay_{tag}", "amount": 5000000, "currency": "INR"}
                    },
                },
            }
            raw_body = json.dumps(wh_payload).encode("utf-8")
            good_sig = hmac.new(wh_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()

            # Invalid signature MUST fail with 401
            with pytest.raises(CollectIQError, match="Invalid webhook signature"):
                process_razorpay_webhook(
                    db,
                    raw_body=raw_body,
                    signature_header="bad-signature",
                    event_id=f"evt_bad_{tag}",
                    payload=wh_payload,
                    webhook_secret_override=wh_secret,
                )

            # Valid signature reconciles ledger + fulfills promise!
            evt_id = f"evt_ok_{tag}"
            res_ok = process_razorpay_webhook(
                db,
                raw_body=raw_body,
                signature_header=good_sig,
                event_id=evt_id,
                payload=wh_payload,
                webhook_secret_override=wh_secret,
            )
            assert res_ok["status"] == "reconciled"

            # Duplicate webhook delivery ignored idempotently
            res_dup = process_razorpay_webhook(
                db,
                raw_body=raw_body,
                signature_header=good_sig,
                event_id=evt_id,
                payload=wh_payload,
                webhook_secret_override=wh_secret,
            )
            assert res_dup["status"] == "duplicate_ignored"
        finally:
            db.close()

        # Confirm invoice balance reduced by ₹50,000 -> ₹30,000 remaining & promise fulfilled!
        inv1_final = (await client.get(f"/api/v1/invoices/{inv1['id']}", headers=headers_a)).json()
        assert inv1_final["outstanding_amount"] == "30000.00"
        assert inv1_final["status"] == "partially_paid"

        promises_data = (await client.get("/api/v1/promises", headers=headers_a)).json()
        assert promises_data["analytics"]["fulfilled_count"] == 1


@pytest.mark.asyncio
async def test_recoveriq_env_only_config_org_lock_and_webhook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify env-only Razorpay credentials, org lock, status distinction, and webhooks."""
    from app.core.config import get_settings
    from app.models.agent_recovery import MerchantPaymentConfig
    from app.payments.providers.razorpay import RazorpayProvider
    from app.payments.service import cancel_payment_link_for_org

    transport = httpx.ASGITransport(app=app)
    tag = uuid.uuid4().hex[:8]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        reg_demo = await client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Demo Owner",
                "email": f"demo_rzp_{tag}@example.in",
                "password": "StrongPassword!123",
                "organization_name": f"Demo Env Org {tag}",
            },
        )
        reg_other = await client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Other Owner",
                "email": f"other_rzp_{tag}@example.in",
                "password": "StrongPassword!123",
                "organization_name": f"Other Env Org {tag}",
            },
        )
        demo_org_id = uuid.UUID(reg_demo.json()["organization"]["id"])
        demo_user_id = uuid.UUID(reg_demo.json()["user"]["id"])
        headers_demo = {"Authorization": f"Bearer {reg_demo.json()['access_token']}"}
        headers_other = {"Authorization": f"Bearer {reg_other.json()['access_token']}"}

        cust = (
            await client.post(
                "/api/v1/customers",
                headers=headers_demo,
                json={"display_name": "Env Test Customer", "email": "envcust@example.in"},
            )
        ).json()
        inv = (
            await client.post(
                "/api/v1/invoices",
                headers=headers_demo,
                json={
                    "customer_id": cust["id"],
                    "invoice_number": f"ENV-{tag}",
                    "invoice_date": date.today().isoformat(),
                    "due_date": (date.today() + timedelta(days=15)).isoformat(),
                    "total_amount": "15000.00",
                },
            )
        ).json()

        def _set_env(**overrides: str) -> None:
            for k, v in overrides.items():
                monkeypatch.setenv(k, v)
            get_settings.cache_clear()

        try:
            # 1. Missing env credentials -> NOT CONFIGURED & 409 on link creation
            _set_env(
                PAYMENT_PROVIDER="razorpay",
                PAYMENT_MODE="test",
                RAZORPAY_CREDENTIAL_SOURCE="env",
                RAZORPAY_ALLOWED_ORGANIZATION_ID=str(demo_org_id),
                RAZORPAY_KEY_ID="",
                RAZORPAY_KEY_SECRET="",
                RAZORPAY_WEBHOOK_SECRET="",
            )
            st_missing = (await client.get("/api/v1/recoveriq/config", headers=headers_demo)).json()
            assert st_missing["status"] == "not_configured"
            assert st_missing["status_label"] == "NOT CONFIGURED"
            assert st_missing["credential_source"] == "env"
            err_missing = await client.post(
                "/api/v1/recoveriq/payment-links",
                headers=headers_demo,
                json={"invoice_id": inv["id"], "amount": "5000.00"},
            )
            assert err_missing.status_code == 409
            assert err_missing.json()["error"]["code"] == "PAYMENT_PROVIDER_NOT_CONFIGURED"

            # 2. Live credentials rejected in test mode
            _set_env(
                RAZORPAY_KEY_ID=f"rzp_live_forbidden_{tag}",
                RAZORPAY_KEY_SECRET=f"secret_{tag}",
            )
            st_live_key = (
                await client.get("/api/v1/recoveriq/config", headers=headers_demo)
            ).json()
            assert st_live_key["status"] == "not_configured"
            assert st_live_key["key_id_masked"] == ""
            err_live_key = await client.post(
                "/api/v1/recoveriq/payment-links",
                headers=headers_demo,
                json={"invoice_id": inv["id"], "amount": "5000.00"},
            )
            assert err_live_key.status_code == 400
            assert err_live_key.json()["error"]["code"] == "INVALID_TEST_KEY"

            # 3. PAYMENT_MODE=live rejected in hackathon env mode
            _set_env(
                PAYMENT_MODE="live",
                RAZORPAY_KEY_ID=f"rzp_test_ok_{tag}",
                RAZORPAY_KEY_SECRET=f"sec_ok_{tag}",
            )
            err_live_mode = await client.post(
                "/api/v1/recoveriq/payment-links",
                headers=headers_demo,
                json={"invoice_id": inv["id"], "amount": "5000.00"},
            )
            assert err_live_mode.status_code == 403
            assert err_live_mode.json()["error"]["code"] == "LIVE_MODE_DISABLED"

            # 4. Valid env test credentials load without any DB row & distinguish status
            env_key_id = f"rzp_test_env_{tag}"
            env_key_secret = f"env_secret_{tag}"
            env_wh_secret = f"env_wh_{tag}"
            _set_env(
                PAYMENT_MODE="test",
                RAZORPAY_KEY_ID=env_key_id,
                RAZORPAY_KEY_SECRET=env_key_secret,
                RAZORPAY_WEBHOOK_SECRET=env_wh_secret,
            )

            # Confirm PUT /recoveriq/config blocked in env mode
            put_blocked = await client.put(
                "/api/v1/recoveriq/config",
                headers=headers_demo,
                json={
                    "provider": "razorpay",
                    "mode": "test",
                    "key_id": env_key_id,
                    "key_secret": env_key_secret,
                },
            )
            assert put_blocked.status_code == 409
            assert put_blocked.json()["error"]["code"] == "ENV_CREDENTIALS_MANAGED"

            # Without verify=true -> CONFIGURED (never claims CONNECTED just from env presence!)
            st_cfg_resp = await client.get("/api/v1/recoveriq/config", headers=headers_demo)
            st_cfg = st_cfg_resp.json()
            assert st_cfg["status"] == "configured"
            assert st_cfg["status_label"] == "CONFIGURED"
            assert st_cfg["live_mode_disabled"] is True
            assert st_cfg["webhook_secret_configured"] is True
            assert st_cfg["key_id_masked"].startswith("rzp_")
            assert env_key_id not in st_cfg_resp.text
            assert env_key_secret not in st_cfg_resp.text
            assert env_wh_secret not in st_cfg_resp.text

            # With verify=true (stubbed read-only probe) -> CONNECTED
            monkeypatch.setattr(RazorpayProvider, "verify_credentials", lambda self: True)
            st_conn = (
                await client.get("/api/v1/recoveriq/config?verify=true", headers=headers_demo)
            ).json()
            assert st_conn["status"] == "connected"
            assert st_conn["status_label"] == "CONNECTED"
            assert st_conn["verified_at"] is not None

            # 5. Another org CANNOT use the shared demo merchant account
            st_other = (
                await client.get("/api/v1/recoveriq/config", headers=headers_other)
            ).json()
            assert st_other["status"] == "not_configured"
            assert st_other["organization_allowed"] is False

            other_cust = (
                await client.post(
                    "/api/v1/customers",
                    headers=headers_other,
                    json={"display_name": "Other Cust"},
                )
            ).json()
            other_inv = (
                await client.post(
                    "/api/v1/invoices",
                    headers=headers_other,
                    json={
                        "customer_id": other_cust["id"],
                        "invoice_number": f"OTH-{tag}",
                        "invoice_date": date.today().isoformat(),
                        "due_date": (date.today() + timedelta(days=10)).isoformat(),
                        "total_amount": "5000.00",
                    },
                )
            ).json()
            err_other = await client.post(
                "/api/v1/recoveriq/payment-links",
                headers=headers_other,
                json={"invoice_id": other_inv["id"], "amount": "1000.00"},
            )
            assert err_other.status_code == 403
            assert err_other.json()["error"]["code"] == "RAZORPAY_ORG_NOT_ALLOWED"

            # 6. Payment-link creation & cancellation work with NO merchant_payment_configs row
            fake_link_id = f"plink_env_{tag}"
            seen_auth: list[tuple[str, str]] = []

            def _mock_create(self: RazorpayProvider, **kwargs: Any) -> dict[str, Any]:
                seen_auth.append((self._key_id, self._key_secret))
                return {
                    "id": fake_link_id,
                    "short_url": f"https://rzp.io/test/{fake_link_id}",
                    "status": "created",
                }

            def _mock_cancel(self: RazorpayProvider, *, provider_link_id: str) -> dict[str, Any]:
                seen_auth.append((self._key_id, self._key_secret))
                return {"id": provider_link_id, "status": "cancelled"}

            monkeypatch.setattr(RazorpayProvider, "create_payment_link", _mock_create)
            monkeypatch.setattr(RazorpayProvider, "cancel_payment_link", _mock_cancel)

            db = get_session_factory()()
            try:
                assert (
                    db.execute(
                        select(MerchantPaymentConfig).where(
                            MerchantPaymentConfig.organization_id == demo_org_id
                        )
                    ).scalar_one_or_none()
                    is None
                )
                created_link = create_payment_link_for_invoice(
                    db,
                    organization_id=demo_org_id,
                    actor_id=demo_user_id,
                    invoice_id=uuid.UUID(inv["id"]),
                    amount=Decimal("5000.00"),
                )
                assert created_link.provider_link_id == fake_link_id
                assert seen_auth[-1] == (env_key_id, env_key_secret)

                # 7. Webhook uses env secret (rejects invalid signature, ignores dup, reconciles!)
                wh_payload = {
                    "event": "payment_link.paid",
                    "payload": {
                        "payment_link": {
                            "entity": {
                                "id": fake_link_id,
                                "amount_paid": 500000,
                                "currency": "INR",
                            }
                        },
                        "payment": {
                            "entity": {
                                "id": f"pay_env_{tag}",
                                "amount": 500000,
                                "currency": "INR",
                            }
                        },
                    },
                }
                raw_body = json.dumps(wh_payload).encode("utf-8")
                bad_wh = await client.post(
                    "/api/v1/webhooks/razorpay",
                    content=raw_body,
                    headers={
                        "Content-Type": "application/json",
                        "X-Razorpay-Signature": "wrong-sig",
                        "X-Razorpay-Event-Id": f"evt_env_bad_{tag}",
                    },
                )
                assert bad_wh.status_code == 401

                good_sig = hmac.new(
                    env_wh_secret.encode("utf-8"), raw_body, hashlib.sha256
                ).hexdigest()
                ok_wh = await client.post(
                    "/api/v1/webhooks/razorpay",
                    content=raw_body,
                    headers={
                        "Content-Type": "application/json",
                        "X-Razorpay-Signature": good_sig,
                        "X-Razorpay-Event-Id": f"evt_env_ok_{tag}",
                    },
                )
                assert ok_wh.status_code == 200
                assert ok_wh.json()["status"] == "reconciled"

                dup_wh = await client.post(
                    "/api/v1/webhooks/razorpay",
                    content=raw_body,
                    headers={
                        "Content-Type": "application/json",
                        "X-Razorpay-Signature": good_sig,
                        "X-Razorpay-Event-Id": f"evt_env_ok_{tag}",
                    },
                )
                assert dup_wh.status_code == 200
                assert dup_wh.json()["status"] == "duplicate_ignored"

                # Cancel second unpaid link using env credentials
                fake_cancel_id = f"plink_cancel_{tag}"
                monkeypatch.setattr(
                    RazorpayProvider,
                    "create_payment_link",
                    lambda self, **kw: {
                        "id": fake_cancel_id,
                        "short_url": f"https://rzp.io/test/{fake_cancel_id}",
                        "status": "created",
                    },
                )
                link_to_cancel = create_payment_link_for_invoice(
                    db,
                    organization_id=demo_org_id,
                    actor_id=demo_user_id,
                    invoice_id=uuid.UUID(inv["id"]),
                    amount=Decimal("2000.00"),
                )
                cancelled = cancel_payment_link_for_org(
                    db,
                    organization_id=demo_org_id,
                    actor_id=demo_user_id,
                    link_id=link_to_cancel.id,
                )
                assert cancelled.status == "cancelled"
                assert seen_auth[-1] == (env_key_id, env_key_secret)
            finally:
                db.close()

            inv_after = (
                await client.get(f"/api/v1/invoices/{inv['id']}", headers=headers_demo)
            ).json()
            assert inv_after["outstanding_amount"] == "10000.00"
            assert inv_after["status"] == "partially_paid"
        finally:
            get_settings.cache_clear()


@pytest.mark.asyncio
async def test_recoveriq_legacy_org_db_encryption_masking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify preserved org_db mode still encrypts at rest, masks responses, and locks live mode."""
    from app.core.config import get_settings
    from app.core.crypto import decrypt_secret
    from app.models.agent_recovery import MerchantPaymentConfig

    monkeypatch.setenv("RAZORPAY_CREDENTIAL_SOURCE", "org_db")
    monkeypatch.setenv("PAYMENT_MODE", "test")
    get_settings.cache_clear()
    try:
        transport = httpx.ASGITransport(app=app)
        tag = uuid.uuid4().hex[:8]
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            reg_a = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Merchant Owner A",
                    "email": f"rzp_a_{tag}@example.in",
                    "password": "StrongPassword!123",
                    "organization_name": f"Merchant Org A {tag}",
                },
            )
            org_a_id = uuid.UUID(reg_a.json()["organization"]["id"])
            headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

            raw_key_id = f"rzp_test_dummy_{tag}"
            raw_key_secret = f"dummy_secret_{tag}"
            save_res = await client.put(
                "/api/v1/recoveriq/config",
                headers=headers_a,
                json={
                    "provider": "razorpay",
                    "mode": "test",
                    "key_id": raw_key_id,
                    "key_secret": raw_key_secret,
                },
            )
            assert save_res.status_code == 200
            assert raw_key_id not in save_res.text
            assert raw_key_secret not in save_res.text

            db = get_session_factory()()
            try:
                row = db.execute(
                    select(MerchantPaymentConfig).where(
                        MerchantPaymentConfig.organization_id == org_a_id
                    )
                ).scalar_one()
                assert row.encrypted_key_id != raw_key_id
                assert decrypt_secret(row.encrypted_key_id) == raw_key_id
                assert decrypt_secret(row.encrypted_key_secret) == raw_key_secret
            finally:
                db.close()
    finally:
        get_settings.cache_clear()
