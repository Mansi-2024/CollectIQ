"""Comprehensive Stage 2.2 payment simulator financial, security & integration tests."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import fitz  # type: ignore[import-untyped]
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.exceptions import ConflictError
from app.core.security import create_access_token
from app.database.session import get_session_factory
from app.main import app
from app.models.agent_recovery import (
    Dispute,
    PaymentCommitment,
    PaymentLink,
    SimulatedPaymentAttempt,
)
from app.models.collection_planner import CollectionGoal, CollectionGoalAllocation
from app.models.dispute_resolution import InvoiceLineItem
from app.models.enums import InvoiceStatus, MembershipRole, PaymentStatus
from app.models.receivables import Customer, Invoice, Payment
from app.models.tenancy import Membership, Organization, User
from app.modules.orders.service import compute_exposure_scenarios
from app.modules.portal.service import get_portal_view
from app.modules.receivables.money import business_today
from app.modules.receivables.service import reverse_payment
from app.modules.reports.service import build_report
from app.payments.simulator_service import (
    build_payment_reminder_draft,
    create_simulated_payment_link,
    get_receipt_pdf_for_public_checkout,
    resolve_pending_attempt,
    simulate_checkout_payment,
)


def _setup_org(*, is_demo: bool, name: str = "Demo Co") -> tuple[Organization, User, str]:
    db = get_session_factory()()
    try:
        user = User(
            email=f"sim_{uuid.uuid4().hex[:8]}@example.in",
            full_name="Test Owner",
            password_hash="hashed_pw_placeholder",
            is_active=True,
        )
        db.add(user)
        db.flush()
        org = Organization(
            name=name,
            default_currency="INR",
            timezone="Asia/Kolkata",
            is_demo=is_demo,
            demo_owner_user_id=user.id if is_demo else None,
            is_active=True,
        )
        db.add(org)
        db.flush()
        db.add(
            Membership(
                organization_id=org.id,
                user_id=user.id,
                role=MembershipRole.OWNER.value,
                is_active=True,
            )
        )
        db.commit()
        db.refresh(org)
        db.refresh(user)
        token = create_access_token(user_id=user.id, organization_id=org.id, role="owner")
        return org, user, token
    finally:
        db.close()


def _create_cust_inv(
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    cust_name: str = "Bharat Steel Traders",
    inv_num: str | None = None,
    amount: Decimal = Decimal("240000.00"),
    days_overdue: int = 10,
) -> tuple[Customer, Invoice]:
    db = get_session_factory()()
    try:
        cust = Customer(
            organization_id=org_id,
            display_name=cust_name,
            credit_terms_days=30,
            is_active=True,
        )
        db.add(cust)
        db.flush()
        today = business_today("Asia/Kolkata")
        inv = Invoice(
            organization_id=org_id,
            customer_id=cust.id,
            invoice_number=inv_num or f"INV-{uuid.uuid4().hex[:6].upper()}",
            invoice_date=today - timedelta(days=days_overdue + 30),
            due_date=today - timedelta(days=days_overdue),
            currency="INR",
            subtotal_amount=amount,
            total_amount=amount,
            paid_amount=Decimal("0.00"),
            outstanding_amount=amount,
            status=InvoiceStatus.OVERDUE.value if days_overdue > 0 else InvoiceStatus.ISSUED.value,
            created_by_user_id=user_id,
        )
        db.add(inv)
        db.commit()
        db.refresh(cust)
        db.refresh(inv)
        return cust, inv
    finally:
        db.close()


@pytest.fixture
def sim_env():
    cfg = get_settings()
    orig = (
        cfg.payment_provider,
        cfg.payment_mode,
        cfg.enable_payment_simulator,
        cfg.payment_simulator_demo_only,
        cfg.public_frontend_url,
    )
    cfg.payment_provider = "simulator"
    cfg.payment_mode = "test"
    cfg.enable_payment_simulator = True
    cfg.payment_simulator_demo_only = True
    cfg.public_frontend_url = "http://localhost:5173"
    yield cfg
    (
        cfg.payment_provider,
        cfg.payment_mode,
        cfg.enable_payment_simulator,
        cfg.payment_simulator_demo_only,
        cfg.public_frontend_url,
    ) = orig


def _extract_token(short_url: str) -> str:
    return short_url.rstrip("/").split("/pay/")[-1]


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    txt = "\n".join(page.get_text() for page in doc)
    doc.close()
    return txt.replace("\u2010", "-")


def test_scenario_1_full_payment_and_receipt_pdf(sim_env):
    org, user, _ = _setup_org(is_demo=True, name="Sahyadri Precision Components")
    cust, inv = _create_cust_inv(org.id, user.id, amount=Decimal("240000.00"))

    db = get_session_factory()()
    try:
        link = create_simulated_payment_link(
            db,
            organization_id=org.id,
            actor_id=user.id,
            invoice_id=inv.id,
            amount=Decimal("240000.00"),
            allow_partial_payments=False,
        )
        raw_token = _extract_token(link["short_url"])

        # Verify reminder draft dynamically references invoice & demo notice
        rem = build_payment_reminder_draft(
            db, organization_id=org.id, link_id=uuid.UUID(link["id"]), language="marathi"
        )
        assert inv.invoice_number in rem["message"]
        assert "डेमो" in rem["message"]
        assert rem["external_send_disabled"] is True

        # Portal exposes active demo link BEFORE settlement
        pv_before = get_portal_view(db, org_id=org.id, customer_id=cust.id)
        assert pv_before["invoices"][0]["payment_link"]["is_simulated"] is True

        res = simulate_checkout_payment(
            db,
            raw_token=raw_token,
            amount=Decimal("240000.00"),
            method="upi",
            outcome="success",
            idempotency_key="idem_full_1",
        )
        assert res["status"] == "succeeded"
        assert res["link_status"] == "paid"
        assert res["remaining_after_payment"] == "0.00"
        assert res["receipt_number"].startswith("SIM-RCPT-")

        inv_ref = db.get(Invoice, inv.id)
        assert inv_ref is not None
        assert inv_ref.outstanding_amount == Decimal("0.00")
        assert inv_ref.paid_amount == Decimal("240000.00")
        assert inv_ref.status == InvoiceStatus.PAID.value

        # Portal confirmed_payments now reflects real recorded simulated payment!
        pv_after = get_portal_view(db, org_id=org.id, customer_id=cust.id)
        assert pv_after["invoices"][0]["payment_link"] is None
        assert len(pv_after["confirmed_payments"]) == 1
        assert pv_after["confirmed_payments"][0]["is_simulated"] is True

        # PDF receipt carries prominent disclaimer & exact figures
        pdf_bytes, fname = get_receipt_pdf_for_public_checkout(
            db, raw_token=raw_token, attempt_id=uuid.UUID(res["attempt_id"])
        )
        assert fname.endswith(".pdf")
        assert pdf_bytes.startswith(b"%PDF")
        pdf_text = _extract_pdf_text(pdf_bytes)
        assert "SIMULATED PAYMENT RECEIPT" in pdf_text
        assert "No real money was transferred" in pdf_text
        assert inv.invoice_number in pdf_text
    finally:
        db.close()


def test_scenario_2_partial_payments_preserve_historical_receipt(sim_env):
    org, user, _ = _setup_org(is_demo=True)
    _, inv = _create_cust_inv(org.id, user.id, amount=Decimal("240000.00"))

    db = get_session_factory()()
    try:
        link = create_simulated_payment_link(
            db,
            organization_id=org.id,
            actor_id=user.id,
            invoice_id=inv.id,
            amount=Decimal("240000.00"),
            allow_partial_payments=True,
        )
        tok = _extract_token(link["short_url"])

        r1 = simulate_checkout_payment(
            db,
            raw_token=tok,
            amount=Decimal("100000.00"),
            method="bank_transfer",
            outcome="success",
            idempotency_key="idem_part_1",
        )
        assert r1["link_status"] == "partially_paid"
        assert r1["remaining_after_payment"] == "140000.00"

        r2 = simulate_checkout_payment(
            db,
            raw_token=tok,
            amount=Decimal("140000.00"),
            method="netbanking",
            outcome="success",
            idempotency_key="idem_part_2",
        )
        assert r2["link_status"] == "paid"
        assert r2["remaining_after_payment"] == "0.00"

        # Historical first receipt STILL reports remaining 1,40,000.00
        pdf1, _ = get_receipt_pdf_for_public_checkout(
            db, raw_token=tok, attempt_id=uuid.UUID(r1["attempt_id"])
        )
        assert "1,40,000.00" in _extract_pdf_text(pdf1)

        inv_ref = db.get(Invoice, inv.id)
        assert inv_ref is not None
        assert inv_ref.outstanding_amount == Decimal("0.00")
    finally:
        db.close()


def test_scenario_3_and_4_failed_and_pending_then_resolve(sim_env):
    org, user, _ = _setup_org(is_demo=True)
    _, inv = _create_cust_inv(org.id, user.id, amount=Decimal("100000.00"))

    db = get_session_factory()()
    try:
        link = create_simulated_payment_link(
            db,
            organization_id=org.id,
            actor_id=user.id,
            invoice_id=inv.id,
            amount=Decimal("100000.00"),
            allow_partial_payments=False,
        )
        tok = _extract_token(link["short_url"])

        # Scenario 3: Failed payment never alters balance
        rf = simulate_checkout_payment(
            db,
            raw_token=tok,
            amount=Decimal("100000.00"),
            method="card",
            outcome="failed",
            idempotency_key="idem_fail_1",
        )
        assert rf["status"] == "failed"
        inv_ref = db.get(Invoice, inv.id)
        assert inv_ref is not None
        assert inv_ref.outstanding_amount == Decimal("100000.00")

        # Scenario 4: Pending payment leaves balance unchanged until resolved
        rp = simulate_checkout_payment(
            db,
            raw_token=tok,
            amount=Decimal("100000.00"),
            method="upi",
            outcome="pending",
            idempotency_key="idem_pend_1",
        )
        assert rp["status"] == "pending"
        db.expire_all()
        inv_pend = db.get(Invoice, inv.id)
        assert inv_pend is not None
        assert inv_pend.outstanding_amount == Decimal("100000.00")

        resolved = resolve_pending_attempt(
            db, attempt_id=uuid.UUID(rp["attempt_id"]), outcome="success", raw_token=tok
        )
        assert resolved["status"] == "succeeded"
        db.expire_all()
        inv_done = db.get(Invoice, inv.id)
        assert inv_done is not None
        assert inv_done.outstanding_amount == Decimal("0.00")
    finally:
        db.close()


def test_scenario_5_idempotency_prevents_duplicate_settlement(sim_env):
    org, user, _ = _setup_org(is_demo=True)
    _, inv = _create_cust_inv(org.id, user.id, amount=Decimal("50000.00"))

    db = get_session_factory()()
    try:
        link = create_simulated_payment_link(
            db,
            organization_id=org.id,
            actor_id=user.id,
            invoice_id=inv.id,
            amount=Decimal("50000.00"),
        )
        tok = _extract_token(link["short_url"])

        r1 = simulate_checkout_payment(
            db,
            raw_token=tok,
            amount=Decimal("50000.00"),
            method="upi",
            outcome="success",
            idempotency_key="idem_dup_key_1",
        )
        r2 = simulate_checkout_payment(
            db,
            raw_token=tok,
            amount=Decimal("50000.00"),
            method="upi",
            outcome="success",
            idempotency_key="idem_dup_key_1",
        )
        assert r1["attempt_id"] == r2["attempt_id"]
        assert r2["idempotent_replay"] is True

        pay_cnt = db.execute(
            select(func.count(Payment.id)).where(Payment.organization_id == org.id)
        ).scalar_one()
        assert pay_cnt == 1
    finally:
        db.close()


def test_scenario_6_disputed_invoice_protects_disputed_amount(sim_env):
    org, user, _ = _setup_org(is_demo=True)
    cust, inv = _create_cust_inv(org.id, user.id, amount=Decimal("100000.00"))

    db = get_session_factory()()
    try:
        db.add(
            InvoiceLineItem(
                organization_id=org.id,
                invoice_id=inv.id,
                line_number=1,
                description="Damaged batch",
                quantity=Decimal("100.000"),
                unit="pcs",
                unit_price=Decimal("1000.00"),
                discount_pct=Decimal("0.00"),
                discount_amount=Decimal("0.00"),
                tax_rate_pct=Decimal("0.00"),
                tax_amount=Decimal("0.00"),
                final_line_amount=Decimal("100000.00"),
            )
        )
        dispute = Dispute(
            organization_id=org.id,
            customer_id=cust.id,
            invoice_id=inv.id,
            category="quantity_mismatch",
            description="20 pieces damaged on arrival",
            disputed_amount=Decimal("20000.00"),
            status="open",
            pause_reminders=True,
        )
        db.add(dispute)
        db.commit()

        # Requesting 1,00,000 exceeds eligible undisputed 80,000 -> rejected
        with pytest.raises(Exception) as exc:
            create_simulated_payment_link(
                db,
                organization_id=org.id,
                actor_id=user.id,
                invoice_id=inv.id,
                amount=Decimal("100000.00"),
            )
        assert "80,000" in str(exc.value)

        link = create_simulated_payment_link(
            db,
            organization_id=org.id,
            actor_id=user.id,
            invoice_id=inv.id,
            amount=Decimal("80000.00"),
        )
        tok = _extract_token(link["short_url"])
        simulate_checkout_payment(
            db,
            raw_token=tok,
            amount=Decimal("80000.00"),
            method="upi",
            outcome="success",
            idempotency_key="idem_disp_80k",
        )

        db.expire_all()
        inv_ref = db.get(Invoice, inv.id)
        disp_ref = db.get(Dispute, dispute.id)
        assert inv_ref is not None and disp_ref is not None
        assert inv_ref.outstanding_amount == Decimal("20000.00")
        assert disp_ref.status == "open"  # Never auto-closed by undisputed recovery!
    finally:
        db.close()


def test_scenario_7_check_before_selling_updates_after_payment(sim_env):
    org, user, _ = _setup_org(is_demo=True)
    cust, inv = _create_cust_inv(org.id, user.id, amount=Decimal("240000.00"))

    db = get_session_factory()()
    try:
        before = compute_exposure_scenarios(
            current_outstanding=inv.outstanding_amount,
            order_amount=Decimal("500000.00"),
            original_advance_amount=Decimal("0.00"),
            original_terms_days=30,
            exposure_limit=None,
        )
        assert before[0]["combined_exposure"] == "740000.00"

        link = create_simulated_payment_link(
            db,
            organization_id=org.id,
            actor_id=user.id,
            invoice_id=inv.id,
            amount=Decimal("240000.00"),
            allow_partial_payments=True,
        )
        simulate_checkout_payment(
            db,
            raw_token=_extract_token(link["short_url"]),
            amount=Decimal("100000.00"),
            method="upi",
            outcome="success",
            idempotency_key="idem_cbs_100k",
        )
        db.expire_all()
        inv_after = db.get(Invoice, inv.id)
        assert inv_after is not None
        after = compute_exposure_scenarios(
            current_outstanding=inv_after.outstanding_amount,
            order_amount=Decimal("500000.00"),
            original_advance_amount=Decimal("0.00"),
            original_terms_days=30,
            exposure_limit=None,
        )
        assert after[0]["combined_exposure"] == "640000.00"
    finally:
        db.close()


def test_scenario_8_payment_reversal_and_public_route_forbidden(sim_env):
    org, user, _ = _setup_org(is_demo=True)
    _, inv = _create_cust_inv(org.id, user.id, amount=Decimal("70000.00"))

    db = get_session_factory()()
    try:
        link = create_simulated_payment_link(
            db,
            organization_id=org.id,
            actor_id=user.id,
            invoice_id=inv.id,
            amount=Decimal("70000.00"),
        )
        tok = _extract_token(link["short_url"])
        res = simulate_checkout_payment(
            db,
            raw_token=tok,
            amount=Decimal("70000.00"),
            method="upi",
            outcome="success",
            idempotency_key="idem_rev_1",
        )
        att = db.execute(
            select(SimulatedPaymentAttempt).where(
                SimulatedPaymentAttempt.id == uuid.UUID(res["attempt_id"])
            )
        ).scalar_one()
        assert att.payment_id is not None

        reverse_payment(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payment_id=att.payment_id,
            reason="Demo reversal test",
        )
        db.expire_all()
        inv_ref = db.get(Invoice, inv.id)
        assert inv_ref is not None
        assert inv_ref.outstanding_amount == Decimal("70000.00")

        # Public checkout exposes NO reversal endpoint
        client = TestClient(app)
        resp = client.post(f"/api/v1/public/checkout/{tok}/reverse")
        assert resp.status_code in {404, 405}
    finally:
        db.close()


def test_scenario_9_cross_link_overpayment_blocked(sim_env):
    org, user, _ = _setup_org(is_demo=True)
    _, inv = _create_cust_inv(org.id, user.id, amount=Decimal("100000.00"))

    db = get_session_factory()()
    try:
        l1 = create_simulated_payment_link(
            db,
            organization_id=org.id,
            actor_id=user.id,
            invoice_id=inv.id,
            amount=Decimal("100000.00"),
        )
        l2 = create_simulated_payment_link(
            db,
            organization_id=org.id,
            actor_id=user.id,
            invoice_id=inv.id,
            amount=Decimal("100000.00"),
        )
        simulate_checkout_payment(
            db,
            raw_token=_extract_token(l1["short_url"]),
            amount=Decimal("100000.00"),
            method="upi",
            outcome="success",
            idempotency_key="idem_x_1",
        )
        with pytest.raises(ConflictError):
            simulate_checkout_payment(
                db,
                raw_token=_extract_token(l2["short_url"]),
                amount=Decimal("100000.00"),
                method="upi",
                outcome="success",
                idempotency_key="idem_x_2",
            )
        inv_ref = db.get(Invoice, inv.id)
        assert inv_ref is not None
        assert inv_ref.outstanding_amount == Decimal("0.00")
    finally:
        db.close()


def test_scenario_10_non_demo_org_and_live_mode_rejected(sim_env):
    real_org, real_user, real_token = _setup_org(is_demo=False, name="Real Business Pvt Ltd")
    _, real_inv = _create_cust_inv(real_org.id, real_user.id, amount=Decimal("50000.00"))

    client = TestClient(app)
    r = client.post(
        "/api/v1/simulator/payment-links",
        headers={"Authorization": f"Bearer {real_token}"},
        json={"invoice_id": str(real_inv.id), "amount": "50000.00"},
    )
    assert r.status_code == 403
    assert "SIMULATOR_DEMO_ONLY" in r.text

    # Also verify PAYMENT_MODE=live strictly blocks simulator even in demo org!
    demo_org, demo_user, demo_token = _setup_org(is_demo=True, name="Demo Safe Org")
    _, demo_inv = _create_cust_inv(demo_org.id, demo_user.id, amount=Decimal("50000.00"))
    sim_env.payment_mode = "live"
    r_live = client.post(
        "/api/v1/simulator/payment-links",
        headers={"Authorization": f"Bearer {demo_token}"},
        json={"invoice_id": str(demo_inv.id), "amount": "50000.00"},
    )
    assert r_live.status_code == 403
    assert "SIMULATOR_LIVE_MODE_FORBIDDEN" in r_live.text


def test_scenario_11_razorpay_isolation_and_reports_exclusion(sim_env):
    demo_org, demo_user, _ = _setup_org(is_demo=True)
    real_org, real_user, _ = _setup_org(is_demo=False, name="Live Co")
    _, demo_inv = _create_cust_inv(demo_org.id, demo_user.id, amount=Decimal("25000.00"))

    db = get_session_factory()()
    try:
        with patch("httpx.Client.post") as mock_post, patch("httpx.Client.get") as mock_get:
            link = create_simulated_payment_link(
                db,
                organization_id=demo_org.id,
                actor_id=demo_user.id,
                invoice_id=demo_inv.id,
                amount=Decimal("25000.00"),
            )
            simulate_checkout_payment(
                db,
                raw_token=_extract_token(link["short_url"]),
                amount=Decimal("25000.00"),
                method="upi",
                outcome="success",
                idempotency_key="idem_iso_1",
            )
            mock_post.assert_not_called()
            mock_get.assert_not_called()

        # Demo report marks simulated payment transparently
        demo_rep = build_report(db, organization_id=demo_org.id, report_type="collections")
        assert demo_rep["summary"]["has_simulated_records"] is True
        assert demo_rep["rows"][0]["source_label"] == "Simulated (Demo)"

        # Non-demo report strictly excludes any row flagged is_simulated=True
        real_cust, _ = _create_cust_inv(real_org.id, real_user.id, amount=Decimal("10000.00"))
        db.add(
            Payment(
                organization_id=real_org.id,
                customer_id=real_cust.id,
                payment_date=business_today("Asia/Kolkata"),
                amount=Decimal("9999.00"),
                allocated_amount=Decimal("0.00"),
                unallocated_amount=Decimal("9999.00"),
                currency="INR",
                payment_mode="upi",
                status=PaymentStatus.RECORDED.value,
                is_simulated=True,
            )
        )
        db.commit()
        real_rep = build_report(db, organization_id=real_org.id, report_type="collections")
        assert real_rep["summary"]["record_count"] == 0
    finally:
        db.close()


def test_scenario_12_collection_planner_and_commitment_linked_progress(sim_env):
    org, user, _ = _setup_org(is_demo=True)
    cust, linked_inv = _create_cust_inv(
        org.id, user.id, cust_name="Linked Buyer", amount=Decimal("100000.00")
    )
    _, unrelated_inv = _create_cust_inv(
        org.id, user.id, cust_name="Other Buyer", amount=Decimal("50000.00")
    )

    db = get_session_factory()()
    try:
        goal = CollectionGoal(
            organization_id=org.id,
            name="Vendor Payment",
            purpose="vendor_payment",
            target_amount=Decimal("100000.00"),
            deadline=business_today("Asia/Kolkata") + timedelta(days=10),
            opening_cash_source="custom",
            opening_cash_override=Decimal("0.00"),
            status="active",
        )
        db.add(goal)
        db.flush()
        ga = CollectionGoalAllocation(
            organization_id=org.id,
            goal_id=goal.id,
            invoice_id=linked_inv.id,
            customer_id=cust.id,
            allocated_amount=Decimal("100000.00"),
            verified_received_amount=Decimal("0.00"),
            status="active",
        )
        db.add(ga)
        commitment = PaymentCommitment(
            organization_id=org.id,
            customer_id=cust.id,
            invoice_id=linked_inv.id,
            promised_amount=Decimal("60000.00"),
            fulfilled_amount=Decimal("0.00"),
            status="confirmed",
        )
        db.add(commitment)
        db.commit()

        # Paying UNRELATED invoice does NOT credit goal or commitment
        l_unrel = create_simulated_payment_link(
            db,
            organization_id=org.id,
            actor_id=user.id,
            invoice_id=unrelated_inv.id,
            amount=Decimal("50000.00"),
        )
        simulate_checkout_payment(
            db,
            raw_token=_extract_token(l_unrel["short_url"]),
            amount=Decimal("50000.00"),
            method="upi",
            outcome="success",
            idempotency_key="idem_unrel_1",
        )
        db.refresh(ga)
        db.refresh(commitment)
        assert ga.verified_received_amount == Decimal("0.00")
        assert commitment.fulfilled_amount == Decimal("0.00")

        # Paying LINKED invoice updates both goal progress and commitment accurately
        l_link = create_simulated_payment_link(
            db,
            organization_id=org.id,
            actor_id=user.id,
            invoice_id=linked_inv.id,
            amount=Decimal("60000.00"),
        )
        simulate_checkout_payment(
            db,
            raw_token=_extract_token(l_link["short_url"]),
            amount=Decimal("60000.00"),
            method="upi",
            outcome="success",
            idempotency_key="idem_link_60k",
        )
        db.refresh(ga)
        db.refresh(commitment)
        assert ga.verified_received_amount == Decimal("60000.00")
        assert commitment.fulfilled_amount == Decimal("60000.00")
        assert commitment.status == "fulfilled"

        # Clean up unused PaymentLink reference check
        cnt = db.execute(
            select(func.count(PaymentLink.id)).where(PaymentLink.organization_id == org.id)
        ).scalar_one()
        assert cnt == 2
    finally:
        db.close()
