import io
import json
import sys
import uuid
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ml.features.builder import FEATURE_COLUMNS, build_temporal_features  # noqa: E402
from ml.inference.predictor import load_model_bundle, predict_batch  # noqa: E402

from app.database.session import get_session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.predictiq.service import register_artifact_for_org  # noqa: E402
from app.modules.receivables.money import business_today  # noqa: E402


def test_zero_target_leakage_and_cold_start_flags() -> None:
    base_rows = [
        {
            "invoice_number": "I1",
            "customer_code": "C1",
            "invoice_date": "2026-01-01",
            "due_date": "2026-01-31",
            "total_amount": 10000.0,
            "full_settlement_date": "2026-02-05",
            "days_late": 5,
            "is_late": 1,
        },
        {
            "invoice_number": "I2",
            "customer_code": "C1",
            "invoice_date": "2026-02-10",
            "due_date": "2026-03-12",
            "total_amount": 12000.0,
            "full_settlement_date": "2026-03-20",
            "days_late": 8,
            "is_late": 1,
        },
        {
            "invoice_number": "I3",
            "customer_code": "C1",
            "invoice_date": "2026-04-01",
            "due_date": "2026-05-01",
            "total_amount": 15000.0,
            "full_settlement_date": "2026-05-02",
            "days_late": 1,
            "is_late": 1,
        },
    ]
    perturbed_rows = [dict(r) for r in base_rows]
    # Perturb FUTURE invoice I3's settlement outcome massively
    perturbed_rows[2]["full_settlement_date"] = "2026-09-15"
    perturbed_rows[2]["days_late"] = 137
    perturbed_rows[2]["is_late"] = 1

    f_base = build_temporal_features(pd.DataFrame(base_rows))
    f_pert = build_temporal_features(pd.DataFrame(perturbed_rows))

    # Feature vector for I2 (snapshot 2026-02-10) AND I3 (snapshot 2026-04-01) must be IDENTICAL
    for col in FEATURE_COLUMNS:
        v1 = f_base.loc[2, col]
        v2 = f_pert.loc[2, col]
        if pd.isna(v1) and pd.isna(v2):
            continue
        assert v1 == pytest.approx(v2), f"Leakage detected in feature {col}!"

    # Cold-start checks: I1 has 0 settled prior, I2 has 1 settled prior, I3 has 2 settled prior
    assert f_base.loc[0, "insufficient_history"] == 1.0
    assert f_base.loc[1, "prior_settled_count"] == 1.0
    assert f_base.loc[2, "prior_settled_count"] == 2.0


def test_saved_predictiq_artifact_inference_contract() -> None:
    artifact_dirs = sorted((REPO_ROOT / "ml" / "artifacts").glob("predictiq-*"))
    assert artifact_dirs, "Expected at least one trained PredictIQ artifact."
    bundle = load_model_bundle(artifact_dirs[-1])

    sample = pd.DataFrame(
        [
            {
                "invoice_number": "S1",
                "customer_code": "C1",
                "invoice_date": "2026-11-10",
                "due_date": "2026-12-10",
                "total_amount": 180000.0,
                "credit_terms_days": 30,
                "full_settlement_date": "",
            }
        ]
    )
    feats = build_temporal_features(sample)
    preds = predict_batch(bundle, feats)
    assert len(preds) == 1
    p = preds[0]
    assert 0.0 <= p["late_probability"] <= 1.0
    assert p["p10_delay_days"] <= p["p50_delay_days"] <= p["p90_delay_days"]
    assert p["insufficient_history"] is True
    assert len(p["top_drivers"]) >= 1


@pytest.mark.asyncio
async def test_end_to_end_intelligence_data_hub_drift_and_cashiq(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = httpx.ASGITransport(app=app)
    today = business_today("Asia/Kolkata")

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Register Org A & Org B
        tag = uuid.uuid4().hex[:8]
        reg_a = await client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Intel Owner",
                "email": f"intel_{tag}@example.in",
                "password": "StrongPassword!123",
                "organization_name": f"Intel MSME {tag}",
            },
        )
        assert reg_a.status_code == 201
        org_a_id = uuid.UUID(reg_a.json()["organization"]["id"])
        user_a_id = uuid.UUID(reg_a.json()["user"]["id"])
        headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

        reg_b = await client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Other Owner",
                "email": f"other_{tag}@example.in",
                "password": "StrongPassword!123",
                "organization_name": f"Other MSME {tag}",
            },
        )
        headers_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

        # Create customer with 7 settled invoices (4 prompt, 3 slow -> deteriorating drift!)
        cust_resp = await client.post(
            "/api/v1/customers",
            headers=headers_a,
            json={"display_name": "Drift Test Buyer", "credit_terms_days": 30},
        )
        cust_id = cust_resp.json()["id"]

        delays = [0, 2, -1, 1, 18, 22, 25]
        for idx, delay in enumerate(delays):
            inv_d = today - timedelta(days=260 - idx * 30)
            due_d = inv_d + timedelta(days=30)
            pay_d = due_d + timedelta(days=delay)
            inv_num = f"DRIFT-{tag}-{idx}"
            inv = (
                await client.post(
                    "/api/v1/invoices",
                    headers=headers_a,
                    json={
                        "customer_id": cust_id,
                        "invoice_number": inv_num,
                        "invoice_date": inv_d.isoformat(),
                        "due_date": due_d.isoformat(),
                        "total_amount": "10000.00",
                    },
                )
            ).json()
            await client.post(
                "/api/v1/payments",
                headers=headers_a,
                json={
                    "customer_id": cust_id,
                    "payment_date": pay_d.isoformat(),
                    "amount": "10000.00",
                    "payment_mode": "neft",
                    "allocations": [{"invoice_id": inv["id"], "allocated_amount": "10000.00"}],
                },
            )

        # Verify CustomerIQ detects deteriorating behaviour!
        alerts_resp = await client.get("/api/v1/customeriq/drift-alerts", headers=headers_a)
        assert alerts_resp.status_code == 200
        alerts = alerts_resp.json()["alerts"]
        assert any(a["customer_id"] == cust_id for a in alerts)

        # Tenant isolation on CustomerIQ profile
        assert (
            await client.get(f"/api/v1/customers/{cust_id}/profile", headers=headers_b)
        ).status_code == 404

        # Open invoice + separate invoice & payment CSV imports via Data Hub
        inv_code = f"HUB-{tag}-1"
        due_str = (today + timedelta(days=30)).isoformat()
        inv_csv = (
            "Voucher No,Party Name,Date,Due On,Gross Total\n"
            f"{inv_code},Drift Test Buyer,{today.isoformat()},{due_str},40000.00\n"
        ).encode()
        up1 = await client.post(
            "/api/v1/imports/upload",
            headers=headers_a,
            data={"import_type": "invoices", "source_preset": "tally"},
            files={"file": ("hub_inv.csv", io.BytesIO(inv_csv), "text/csv")},
        )
        assert up1.status_code == 201
        job1 = up1.json()
        assert (
            await client.post(f"/api/v1/imports/{job1['id']}/commit", headers=headers_a)
        ).status_code == 200

        # Re-uploading identical file detects duplicate SHA-256 hash!
        up_dup = await client.post(
            "/api/v1/imports/upload",
            headers=headers_a,
            data={"import_type": "invoices", "source_preset": "tally"},
            files={"file": ("hub_inv.csv", io.BytesIO(inv_csv), "text/csv")},
        )
        assert up_dup.json()["is_duplicate_file"] is True

        # Separate partial payment import (₹15,000 against ₹40,000 -> leaves ₹25,000 open)
        pay_hdr = "Payment Date,Customer Name,Invoice Number,Amount Received,Payment Mode,Ref No\n"
        pay_csv = (
            pay_hdr
            + f"{today.strftime('%d-%m-%Y')},Drift Test Buyer,{inv_code},15000.00,UPI,UTR-{tag}\n"
        ).encode()
        up_pay = await client.post(
            "/api/v1/imports/upload",
            headers=headers_a,
            data={"import_type": "payments", "source_preset": "generic"},
            files={"file": ("hub_pay.csv", io.BytesIO(pay_csv), "text/csv")},
        )
        assert up_pay.status_code == 201
        commit_pay = await client.post(
            f"/api/v1/imports/{up_pay.json()['id']}/commit", headers=headers_a
        )
        assert commit_pay.status_code == 200
        assert commit_pay.json()["committed_summary"]["payments_created"] == 1
        assert commit_pay.json()["committed_summary"]["matched_allocations"] == 1

        # Register real saved PredictIQ artifact and score open invoices
        artifact_dir = sorted((REPO_ROOT / "ml" / "artifacts").glob("predictiq-*"))[-1]
        metadata = json.loads((artifact_dir / "metadata.json").read_text(encoding="utf-8"))
        db = get_session_factory()()
        try:
            register_artifact_for_org(
                db, organization_id=org_a_id, actor_id=user_a_id, metadata=metadata
            )
        finally:
            db.close()

        score_resp = await client.post("/api/v1/predictiq/score", headers=headers_a)
        assert score_resp.status_code == 200
        assert score_resp.json()["scored_count"] == 1
        scored_item = score_resp.json()["items"][0]
        assert scored_item["outstanding_amount"] == "25000.00"
        assert 0.0 <= scored_item["late_probability"] <= 1.0

        # CashIQ obligations CRUD + forecast conservation check (zero double-counting!)
        obl_resp = await client.post(
            "/api/v1/cashiq/obligations",
            headers=headers_a,
            json={
                "name": "Factory Rent",
                "category": "rent",
                "amount": "60000.00",
                "due_date": (date.today() + timedelta(days=10)).isoformat(),
                "recurrence": "monthly",
            },
        )
        assert obl_resp.status_code == 201
        obl_id = obl_resp.json()["id"]

        for scen in ("conservative", "expected", "optimistic"):
            fc_resp = await client.get(
                f"/api/v1/cashiq/forecast?horizon_weeks=12&scenario={scen}&opening_cash=0.00",
                headers=headers_a,
            )
            assert fc_resp.status_code == 200
            fc = fc_resp.json()
            assert fc["no_double_counting_verified"] is True
            assert Decimal(fc["total_outstanding_receivables"]) == Decimal("25000.00")
            assert Decimal(fc["total_upcoming_obligations"]) == Decimal("60000.00")
            assert len(fc["liquidity_warnings"]) >= 1

        # Cross-tenant obligation deletion blocked
        assert (
            await client.delete(f"/api/v1/cashiq/obligations/{obl_id}", headers=headers_b)
        ).status_code == 404
        assert (
            await client.delete(f"/api/v1/cashiq/obligations/{obl_id}", headers=headers_a)
        ).status_code == 204

        # One continuous fixture journey on the invoice imported and scored above.
        import hashlib
        import hmac
        from datetime import UTC, datetime

        from sqlalchemy import select

        from app.agent.orchestrator import analyze_message_with_provider
        from app.core.config import get_settings
        from app.models import (
            Conversation,
            ConversationMessage,
            Invoice,
            Payment,
            PaymentCommitment,
        )
        from app.payments.service import create_payment_link_for_invoice
        from tests.test_prompt3_agent_recovery import (
            _SimulatedRazorpayTestAdapter,
            _SimulatedTestLLMProvider,
        )

        with get_session_factory()() as db:
            invoice = db.scalars(
                select(Invoice).where(
                    Invoice.organization_id == org_a_id, Invoice.invoice_number == inv_code
                )
            ).one()
            iid = invoice.id
            cid = invoice.customer_id
            assert cid == uuid.UUID(cust_id)
            foreign = await client.post(
                "/api/v1/collections/tasks",
                headers=headers_b,
                json={"customer_id": str(cid), "invoice_id": str(iid), "title": "Forbidden"},
            )
            assert foreign.status_code == 404
            thread = Conversation(organization_id=org_a_id, customer_id=cid)
            db.add(thread)
            db.flush()
            msg = ConversationMessage(
                organization_id=org_a_id,
                conversation_id=thread.id,
                raw_text="Bhai 50k Friday tak transfer kar dunga, quantity issue hai bill me.",
                message_timestamp=datetime.now(UTC),
            )
            db.add(msg)
            db.commit()
            analysis = analyze_message_with_provider(
                db,
                message=msg,
                organization_id=org_a_id,
                actor_id=user_a_id,
                customer_id=cid,
                invoice_id=iid,
                provider=_SimulatedTestLLMProvider(),
            )
            assert analysis["ai_status"] == "analyzed"
            from app.models import ApprovalRequest

            requests = db.scalars(
                select(ApprovalRequest).where(
                    ApprovalRequest.organization_id == org_a_id,
                    ApprovalRequest.invoice_id == iid,
                    ApprovalRequest.action_type == "create_promise_review",
                )
            ).one()
            assert str(requests.id) in analysis["queued_approvals"]
            assert (
                await client.post(f"/api/v1/approvals/{requests.id}/approve", headers=headers_a)
            ).status_code == 200
            db.expire_all()
            assert invoice.outstanding_amount == Decimal("25000")
            promise = db.scalars(
                select(PaymentCommitment).where(
                    PaymentCommitment.organization_id == org_a_id,
                    PaymentCommitment.invoice_id == iid,
                )
            ).one()
            assert promise.confirmation_status == "confirmed"
            link = create_payment_link_for_invoice(
                db,
                organization_id=org_a_id,
                actor_id=user_a_id,
                invoice_id=iid,
                amount=Decimal("25000"),
                provider_override=_SimulatedRazorpayTestAdapter("plink_" + tag),
            )
            link_id = link.provider_link_id
        cfg = get_settings()
        secret = uuid.uuid4().hex
        monkeypatch.setattr(cfg, "razorpay_webhook_secret", secret)
        monkeypatch.setattr(cfg, "razorpay_allowed_organization_id", str(org_a_id))
        monkeypatch.setattr(cfg, "razorpay_credential_source", "env")
        raw = json.dumps(
            {
                "event": "payment_link.paid",
                "payload": {
                    "payment_link": {"entity": {"id": link_id}},
                    "payment": {
                        "entity": {"amount": 2500000, "currency": "INR", "id": "pay_" + tag}
                    },
                },
            }
        ).encode()
        wh = "/api/v1/webhooks/razorpay"
        headers = {"X-Razorpay-Event-Id": "evt_" + tag, "X-Razorpay-Signature": "invalid"}
        assert (await client.post(wh, content=raw, headers=headers)).status_code == 401
        failed = json.loads(raw)
        failed["payload"]["payment"]["entity"]["status"] = "failed"
        bad = json.dumps(failed).encode()
        failure_headers = {
            "X-Razorpay-Event-Id": "failed_" + tag,
            "X-Razorpay-Signature": hmac.new(secret.encode(), bad, hashlib.sha256).hexdigest(),
        }
        assert (await client.post(wh, content=bad, headers=failure_headers)).json()[
            "status"
        ] == "manual_review"
        assert Decimal(
            (await client.get(f"/api/v1/invoices/{iid}", headers=headers_a)).json()[
                "outstanding_amount"
            ]
        ) == Decimal("25000")
        headers["X-Razorpay-Signature"] = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        assert (await client.post(wh, content=raw, headers=headers)).json()[
            "status"
        ] == "reconciled"
        assert (
            Decimal(
                (await client.get(f"/api/v1/invoices/{iid}", headers=headers_a)).json()[
                    "outstanding_amount"
                ]
            )
            == 0
        )
        forecast = await client.get(
            "/api/v1/cashiq/forecast?horizon_weeks=12&scenario=expected", headers=headers_a
        )
        assert Decimal(forecast.json()["total_outstanding_receivables"]) == 0
        assert (await client.post(wh, content=raw, headers=headers)).json()[
            "status"
        ] == "duplicate_ignored"
        with get_session_factory()() as db:
            assert (
                len(
                    db.scalars(
                        select(Payment).where(
                            Payment.organization_id == org_a_id,
                            Payment.reference_number == "pay_" + tag,
                        )
                    ).all()
                )
                == 1
            )
