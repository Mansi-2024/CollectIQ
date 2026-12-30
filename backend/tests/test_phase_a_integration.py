"""Phase A integration tests: Forecast/Rescue parity, ML lifecycle, diagnostics, RBAC."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.database.session import get_session_factory
from app.main import app
from app.models.enums import MembershipRole
from app.models.intelligence import RiskPrediction
from app.models.tenancy import Membership, Organization, User
from app.modules.predictiq.service import ensure_model_and_scores_for_org
from app.modules.receivables.money import business_today


def _register_org(client: TestClient, suffix: str) -> tuple[dict[str, str], str]:
    email = f"phase-a-{suffix}-{uuid4().hex[:6]}@example.com"
    res = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Phase A Owner",
            "email": email,
            "password": "StrongPassword!123",
            "organization_name": f"PhaseA Mfg {suffix}",
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["organization"]["id"]


def test_forecast_and_rescue_parity_and_no_double_counting() -> None:
    client = TestClient(app)
    headers, org_id = _register_org(client, "parity")
    today = business_today("Asia/Kolkata")

    # Set recorded opening cash = ₹3,20,000.00
    with get_session_factory()() as db:
        org = db.get(Organization, UUID(org_id))
        assert org is not None
        org.available_cash = Decimal("320000.00")
        db.commit()

    # Create customer & two invoices (₹2,00,000 + ₹1,00,000 = ₹3,00,000)
    c_res = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"display_name": "Precision Gears Pvt Ltd"},
    )
    assert c_res.status_code == 201, c_res.text
    cid = c_res.json()["id"]

    inv1 = client.post(
        "/api/v1/invoices",
        headers=headers,
        json={
            "customer_id": cid,
            "invoice_number": f"PA-INV-{uuid4().hex[:5]}",
            "invoice_date": (today - timedelta(days=20)).isoformat(),
            "due_date": (today + timedelta(days=10)).isoformat(),
            "total_amount": "200000.00",
        },
    )
    assert inv1.status_code == 201, inv1.text
    inv1_id = inv1.json()["id"]

    # Add upcoming obligation ₹5,00,000 in 14 days
    obl = client.post(
        "/api/v1/cashiq/obligations",
        headers=headers,
        json={
            "name": "Staff Salaries",
            "category": "salaries",
            "amount": "500000.00",
            "due_date": (today + timedelta(days=14)).isoformat(),
            "recurrence": "monthly",
        },
    )
    assert obl.status_code == 201, obl.text

    # Forecast & Rescue MUST report identical numbers using org.available_cash
    fc = client.get("/api/v1/cashiq/forecast?horizon_weeks=8", headers=headers).json()
    rp = client.get("/api/v1/cashiq/rescue-plan?horizon_weeks=8", headers=headers).json()

    assert fc["opening_cash"] == "320000.00"
    assert fc["opening_cash_status"] == "provided"
    assert rp["opening_cash"] == fc["opening_cash"]
    assert rp["base_expected_inflow"] == fc["total_expected_inflow"]
    assert rp["total_upcoming_obligations"] == fc["total_upcoming_obligations"]
    assert rp["peak_shortfall_amount"] == fc["peak_shortfall_amount"]
    assert rp["projected_closing_balance"] == fc["projected_closing_balance"]
    assert fc["no_double_counting_verified"] is True
    assert fc["reconciliation_verified"] is True

    # Partial payment reduces balance once (₹50,000 paid -> ₹1,50,000 open)
    pay = client.post(
        "/api/v1/payments",
        headers=headers,
        json={
            "customer_id": cid,
            "payment_date": today.isoformat(),
            "amount": "50000.00",
            "payment_mode": "neft",
            "reference_number": f"UTR-{uuid4().hex[:8]}",
            "allocations": [{"invoice_id": inv1_id, "allocated_amount": "50000.00"}],
        },
    )
    assert pay.status_code == 201, pay.text

    fc_after = client.get("/api/v1/cashiq/forecast?horizon_weeks=8", headers=headers).json()
    assert fc_after["total_outstanding_receivables"] == "150000.00"
    assert fc_after["no_double_counting_verified"] is True

    # Full settlement removes invoice completely from future inflows
    pay2 = client.post(
        "/api/v1/payments",
        headers=headers,
        json={
            "customer_id": cid,
            "payment_date": today.isoformat(),
            "amount": "150000.00",
            "payment_mode": "rtgs",
            "reference_number": f"UTR-{uuid4().hex[:8]}",
            "allocations": [{"invoice_id": inv1_id, "allocated_amount": "150000.00"}],
        },
    )
    assert pay2.status_code == 201, pay2.text

    fc_zero = client.get("/api/v1/cashiq/forecast?horizon_weeks=8", headers=headers).json()
    assert fc_zero["total_outstanding_receivables"] == "0.00"
    assert fc_zero["total_expected_inflow"] == "0.00"


def test_ml_lifecycle_idempotent_and_overdue_eligibility() -> None:
    client = TestClient(app)
    headers, org_id = _register_org(client, "ml")
    today = business_today("Asia/Kolkata")

    c_res = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"display_name": "Kaveri Components"},
    )
    cid = c_res.json()["id"]

    # Overdue invoice
    inv_overdue = client.post(
        "/api/v1/invoices",
        headers=headers,
        json={
            "customer_id": cid,
            "invoice_number": f"OVD-{uuid4().hex[:5]}",
            "invoice_date": (today - timedelta(days=48)).isoformat(),
            "due_date": (today - timedelta(days=18)).isoformat(),
            "total_amount": "150000.00",
        },
    )
    assert inv_overdue.status_code == 201

    # Upcoming invoice
    inv_future = client.post(
        "/api/v1/invoices",
        headers=headers,
        json={
            "customer_id": cid,
            "invoice_number": f"FUT-{uuid4().hex[:5]}",
            "invoice_date": today.isoformat(),
            "due_date": (today + timedelta(days=30)).isoformat(),
            "total_amount": "75000.00",
        },
    )
    assert inv_future.status_code == 201

    # Calling risk auto-registers trusted artifact & scores eligible invoices
    r1 = client.get("/api/v1/predictiq/risk", headers=headers)
    assert r1.status_code == 200, r1.text
    b1 = r1.json()
    assert b1["has_active_model"] is True
    assert b1["availability"]["status"] == "available"
    assert b1["already_overdue_count"] == 1
    assert len(b1["items"]) == 2

    by_id = {i["invoice_id"]: i for i in b1["items"]}
    ovd = by_id[inv_overdue.json()["id"]]
    fut = by_id[inv_future.json()["id"]]
    assert ovd["is_already_overdue"] is True
    assert ovd["prediction_scope"] == "overdue_remaining_delay"
    assert ovd["days_past_due"] == 18
    assert fut["is_already_overdue"] is False
    assert fut["prediction_scope"] == "pre_due_late_risk"

    with get_session_factory()() as db:
        ensure_model_and_scores_for_org(
            db, organization_id=UUID(org_id), score_missing_only=True
        )
        preds = (
            db.query(RiskPrediction)
            .filter(RiskPrediction.organization_id == UUID(org_id))
            .all()
        )
        assert len(preds) == 2


def test_integrations_status_and_demo_disabled_and_admin_verify_rbac() -> None:
    client = TestClient(app)
    headers, org_id = _register_org(client, "diag")

    # Standard org returns all 11 diagnostics honestly
    res = client.get("/api/v1/integrations/status", headers=headers)
    assert res.status_code == 200, res.text
    diag = res.json()["diagnostics"]
    expected_keys = {
        "postgresql",
        "redis",
        "celery_worker",
        "gemini",
        "payment_risk_model",
        "razorpay_test_mode",
        "razorpay_webhook",
        "whatsapp",
        "smtp",
        "sms",
        "ocr",
    }
    assert expected_keys.issubset(set(diag.keys()))
    assert diag["celery_worker"]["status"] == "unverified"

    # Mark org as demo -> Razorpay & webhook explicitly disabled_in_demo
    with get_session_factory()() as db:
        org = db.get(Organization, UUID(org_id))
        assert org is not None
        org.is_demo = True
        db.commit()

    demo_diag = client.get("/api/v1/integrations/status", headers=headers).json()["diagnostics"]
    assert demo_diag["razorpay_test_mode"]["status"] == "disabled_in_demo"
    assert demo_diag["razorpay_webhook"]["status"] == "disabled_in_demo"

    # Non-admin member cannot call live ?verify=true
    viewer_email = f"viewer-{uuid4().hex[:6]}@example.com"
    with get_session_factory()() as db:
        viewer = User(
            email=viewer_email,
            full_name="Viewer User",
            password_hash=hash_password("ViewerPassword!123"),
            is_active=True,
        )
        db.add(viewer)
        db.flush()
        db.add(
            Membership(
                organization_id=UUID(org_id),
                user_id=viewer.id,
                role=MembershipRole.VIEWER.value,
                is_active=True,
            )
        )
        db.commit()

    login_v = client.post(
        "/api/v1/auth/login",
        json={"email": viewer_email, "password": "ViewerPassword!123"},
    )
    assert login_v.status_code == 200
    v_headers = {"Authorization": f"Bearer {login_v.json()['access_token']}"}
    v_verify = client.get("/api/v1/agentiq/status?verify=true", headers=v_headers)
    assert v_verify.status_code == 403

    # Anonymous GET /api/v1/agentiq/status exposes minimal availability only (no internals)
    anon = client.get("/api/v1/agentiq/status")
    assert anon.status_code == 200
    anon_body = anon.json()
    assert set(anon_body.keys()) == {"configured", "status"}
    assert "provider" not in anon_body
    assert "model" not in anon_body
    assert "registered_tools" not in anon_body
