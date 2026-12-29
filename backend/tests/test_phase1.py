import hashlib
import hmac
import json
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select

from app.agent.orchestrator import approve_and_execute_request, create_approval_request
from app.agent.providers.base import GeminiProvider
from app.core.config import get_settings
from app.core.exceptions import CollectIQError
from app.database.session import get_session_factory
from app.main import app
from app.models import ConversationMessage, Dispute, PaymentCommitment
from app.modules.receivables.money import business_today
from app.workers.celery_app import review_collection
from tests.test_api_integration import _register_tenant


@pytest.mark.parametrize(
    ("mode", "expected"),
    [("valid", 200), ("quota", 429), ("timeout", 504), ("server", 502), ("invalid", 502)],
)
def test_gemini_boundary(monkeypatch: pytest.MonkeyPatch, mode: str, expected: int) -> None:
    key = uuid4().hex

    def send(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        assert key not in url and kwargs["headers"]["x-goog-api-key"] == key
        if mode == "timeout":
            raise httpx.ReadTimeout("private")
        content = {
            "language": "hinglish",
            "normalized_text": "Tomorrow",
            "promises": [{"amount": "100"}],
        }
        if mode == "invalid":
            content = {"private": "untrusted"}
        return httpx.Response(
            {"quota": 429, "server": 500}.get(mode, 200),
            request=httpx.Request("POST", url),
            json={"candidates": [{"content": {"parts": [{"text": json.dumps(content)}]}}]},
        )

    monkeypatch.setattr(httpx.Client, "post", send)
    try:
        a, _ = GeminiProvider(key).analyze_message(
            raw_text="kal", message_timestamp_iso=None, context_summary={}
        )
        assert expected == 200 and a.promises[0].amount == 100
    except CollectIQError as exc:
        assert (
            exc.status_code == expected and key not in exc.message and "private" not in exc.message
        )


@pytest.mark.asyncio
async def test_phase1_inbound_worker_and_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        _, h = await _register_tenant(c, "Scope")
        reg = (await c.get("/api/v1/auth/me", headers=h)).json()
        _, other = await _register_tenant(c, "Other")
        org = UUID(reg["organization"]["id"])
        actor = UUID(reg["user"]["id"])
        secret = uuid4().hex
        for name, value in dict(
            whatsapp_enabled=True,
            whatsapp_app_secret=secret,
            whatsapp_phone_number_id="fixture",
            whatsapp_business_account_id="qa",
            whatsapp_organization_id=str(org),
        ).items():
            monkeypatch.setattr(get_settings(), name, value)
        raw = json.dumps(
            {
                "entry": [
                    {
                        "id": "qa",
                        "changes": [
                            {
                                "value": {
                                    "metadata": {"phone_number_id": "fixture"},
                                    "messages": [
                                        {
                                            "id": uuid4().hex,
                                            "type": "text",
                                            "timestamp": "1750000000",
                                            "from": "fixture-sender",
                                            "text": {"body": "kal bhejunga"},
                                        }
                                    ],
                                }
                            }
                        ],
                    }
                ]
            }
        ).encode()
        path = "/api/v1/webhooks/whatsapp"
        assert (await c.post(path, content=raw)).status_code == 401
        for body, expected in [
            (raw.replace(b'"fixture"', b'"wrong"'), 403),
            (raw, 200),
            (raw, 200),
        ]:
            sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
            result = await c.post(path, content=body, headers={"X-Hub-Signature-256": sig})
            assert result.status_code == expected
        assert result.json()["messages_created"] == 0
        with get_session_factory()() as db:
            assert (
                db.scalars(
                    select(ConversationMessage).where(ConversationMessage.organization_id == org)
                )
                .one()
                .raw_text
                == "kal bhejunga"
            )
        assert (await c.get("/api/v1/agentiq/conversations", headers=other)).json() == []
        assert (await c.post("/api/v1/webhooks/razorpay", content=b"[]")).status_code == 400
        bad = await c.post("/api/v1/auth/register", json={"password": "bad"})
        assert bad.status_code == 422 and '"bad"' not in bad.text
        today = business_today()
        cid = (
            await c.post("/api/v1/customers", headers=h, json={"display_name": "Test company"})
        ).json()["id"]
        iid = (
            await c.post(
                "/api/v1/invoices",
                headers=h,
                json={
                    "invoice_number": "QA-001",
                    "customer_id": cid,
                    "total_amount": "100.01",
                    "invoice_date": today.isoformat(),
                },
            )
        ).json()["id"]
        args = {"customer_id": cid, "invoice_id": iid}
        for url, payload in [
            ("promises", {}),
            ("disputes", {"description": "check amount"}),
            ("collections/tasks", {"title": "review"}),
        ]:
            assert (
                await c.post("/api/v1/" + url, headers=other, json={**args, **payload})
            ).status_code == 404
        task = (
            await c.post(
                "/api/v1/collections/tasks",
                headers=h,
                json={**args, "title": "review", "scheduled_for": today.isoformat()},
            )
        ).json()["id"]
        with get_session_factory()() as db:
            a = create_approval_request(
                db,
                organization_id=org,
                requested_by_type="agent",
                requested_by_user_id=actor,
                action_type="draft_customer_message",
                customer_id=UUID(cid),
                invoice_id=UUID(iid),
                payload={"task_id": task, "channel": "email", "body": "Please review"},
                explanation="fixture",
            )
            db.commit()
            aid = str(a.id)

            def run() -> str:
                return str(review_collection.apply(args=(str(org), task, aid), throw=True).get())

            assert run() == "approval_required"
            approve_and_execute_request(
                db, organization_id=org, reviewer_id=actor, approval_id=a.id
            )
            assert run() == "consent_required"
            consent = await c.post(
                "/api/v1/consents",
                headers=h,
                json={"customer_id": cid, "channel": "email", "status": "granted"},
            )
            assert consent.status_code == 201
            promise = PaymentCommitment(
                organization_id=org,
                customer_id=UUID(cid),
                invoice_id=UUID(iid),
                status="confirmed",
                expected_payment_date=today,
            )
            db.add(promise)
            db.commit()
            assert run() == "promise"
            promise.status = "fulfilled"
            dispute = Dispute(
                organization_id=org,
                customer_id=UUID(cid),
                invoice_id=UUID(iid),
                category="quantity",
                description="Review",
                pause_reminders=True,
            )
            db.add(dispute)
            db.commit()
            assert run() == "dispute"
            dispute.status = "resolved"
            db.commit()
            assert run() == "manual_dispatch_required"
            assert run() == "not_due"


def test_worker_memory_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CELERY_BROKER_URL", "memory://")
    monkeypatch.setenv("CELERY_RESULT_BACKEND", "cache+memory://")
    from celery.contrib.testing.worker import start_worker

    from app.workers.celery_app import celery_app

    assert celery_app.conf.broker_url == "memory://"
    with start_worker(celery_app, perform_ping_check=False, pool="solo", concurrency=1):
        job = review_collection.delay(str(uuid4()), str(uuid4()), str(uuid4()))
        assert job.get(timeout=15) == "not_due"


def test_bad_upload_and_production_signing_config() -> None:
    from pydantic import ValidationError

    from app.core.config import Settings
    from app.modules.ingestion.service import _validate_upload

    with pytest.raises(ValidationError):
        Settings(app_env="production", secret_key="short")
    for name, body in [
        ("fake.csv", b"a\x00b"),
        ("fake.xlsx", b"PK\x03\x04garbage"),
        ("fake.pdf", b"text"),
    ]:
        with pytest.raises(CollectIQError):
            _validate_upload(name, body)


@pytest.mark.asyncio
async def test_viewer_role_change_applies_to_existing_token() -> None:
    from app.models.tenancy import Membership

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        _, headers = await _register_tenant(c, "Viewer")
        reg = (await c.get("/api/v1/auth/me", headers=headers)).json()
        with get_session_factory()() as db:
            membership = db.scalars(
                select(Membership).where(
                    Membership.organization_id == UUID(reg["organization"]["id"]),
                    Membership.user_id == UUID(reg["user"]["id"]),
                )
            ).one()
            membership.role = "viewer"
            db.commit()
            assert (await c.get("/api/v1/overview", headers=headers)).status_code == 200
            assert (
                await c.post(
                    "/api/v1/customers", headers=headers, json={"display_name": "Denied Buyer"}
                )
            ).status_code == 403
            membership.is_active = False
            db.commit()
            assert (await c.get("/api/v1/overview", headers=headers)).status_code == 401
