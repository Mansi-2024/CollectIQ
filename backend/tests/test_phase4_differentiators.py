"""Phase 4 tests: Cash Rescue Engine, Digital Twin, MSME Protection & Unified Action Centre."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.database.session import get_session_factory
from app.main import app
from app.models.agent_recovery import (
    CollectionTask,
    CommunicationConsent,
    Dispute,
    PaymentCommitment,
)
from app.models.intelligence import CashflowObligation
from app.models.receivables import Invoice
from app.modules.msme.service import (
    calculate_msmed_indicative_interest,
    evaluate_eligibility,
)
from app.modules.receivables.money import business_today


def _register_org(client: httpx.Client, prefix: str) -> tuple[dict[str, str], str]:
    suffix = uuid.uuid4().hex[:8]
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": f"{prefix}-{suffix}@example.in",
            "password": "StrongPassword!123",
            "full_name": f"Owner {prefix}",
            "organization_name": f"Org {prefix} {suffix}",
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data["organization"]["id"]


def test_msme_eligibility_strict_rules() -> None:
    # Eligible: Micro or Small + Udyam + manufacturing or services
    assert evaluate_eligibility(
        enterprise_class="micro", has_udyam_registration=True, activity_type="manufacturing"
    )["eligible_for_review"] is True
    assert evaluate_eligibility(
        enterprise_class="small", has_udyam_registration=True, activity_type="services"
    )["eligible_for_review"] is True

    # Ineligible: Medium, Trading-only, or missing Udyam
    assert evaluate_eligibility(
        enterprise_class="medium", has_udyam_registration=True, activity_type="manufacturing"
    )["eligible_for_review"] is False
    assert evaluate_eligibility(
        enterprise_class="small", has_udyam_registration=True, activity_type="trading"
    )["eligible_for_review"] is False
    assert evaluate_eligibility(
        enterprise_class="small", has_udyam_registration=False, activity_type="manufacturing"
    )["eligible_for_review"] is False


def test_msmed_section15_and_section16_decimal_math() -> None:
    # Written agreement with 90 days must still cap at 45 days under Section 15
    capped = calculate_msmed_indicative_interest(
        principal=Decimal("100000.00"),
        acceptance_date=date(2026, 1, 1),
        agreed_credit_days=90,
        has_written_agreement=True,
        as_of_date=date(2026, 3, 17),  # 45d due = 2026-02-15; +30 days delay
        rbi_bank_rate_annual_pct=Decimal("6.75"),
    )
    assert capped["statutory_days_applied"] == 45
    assert capped["statutory_due_date"] == "2026-02-15"
    assert capped["effective_annual_interest_pct"] == "20.25"
    assert capped["completed_months_compounded"] == 1
    # 100000 * (0.2025 / 12) = 1687.50 exactly for 1 full monthly rest
    assert capped["indicative_interest"] == "1687.50"
    assert capped["indicative_total_recoverable"] == "101687.50"

    # No written agreement defaults strictly to 15 days
    no_agr = calculate_msmed_indicative_interest(
        principal=Decimal("100000.00"),
        acceptance_date=date(2026, 1, 1),
        agreed_credit_days=60,
        has_written_agreement=False,
        as_of_date=date(2026, 1, 16),
        rbi_bank_rate_annual_pct=Decimal("6.75"),
    )
    assert no_agr["statutory_days_applied"] == 15
    assert no_agr["days_beyond_statutory_due"] == 0
    assert no_agr["indicative_interest"] == "0.00"


@pytest.mark.asyncio
async def test_phase4_rescue_twin_msme_action_centre_and_isolation() -> None:
    today = business_today("Asia/Kolkata")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Use synchronous helper via AsyncClient -> register two isolated tenants
        suffix_a = uuid.uuid4().hex[:8]
        reg_a = await client.post(
            "/api/v1/auth/register",
            json={
                "email": f"p4a-{suffix_a}@example.in",
                "password": "StrongPassword!123",
                "full_name": "Owner A",
                "organization_name": f"Phase4 A {suffix_a}",
            },
        )
        assert reg_a.status_code == 201
        hdr_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}
        org_a = uuid.UUID(reg_a.json()["organization"]["id"])

        suffix_b = uuid.uuid4().hex[:8]
        reg_b = await client.post(
            "/api/v1/auth/register",
            json={
                "email": f"p4b-{suffix_b}@example.in",
                "password": "StrongPassword!123",
                "full_name": "Owner B",
                "organization_name": f"Phase4 B {suffix_b}",
            },
        )
        assert reg_b.status_code == 201
        hdr_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

        # Create 3 buyers in Org A: normal overdue, disputed overdue, opted-out overdue
        async def _mk_cust(name: str) -> str:
            r = await client.post(
                "/api/v1/customers",
                headers=hdr_a,
                json={"display_name": name, "credit_terms_days": 30},
            )
            assert r.status_code == 201, r.text
            return str(r.json()["id"])

        c_norm = await _mk_cust("Alpha Motors")
        c_disp = await _mk_cust("Beta Plastics")
        c_out = await _mk_cust("Gamma Hardware")

        async def _mk_inv(cid: str, num: str, days_ago: int, due_offset: int, amt: str) -> str:
            r = await client.post(
                "/api/v1/invoices",
                headers=hdr_a,
                json={
                    "customer_id": cid,
                    "invoice_number": num,
                    "invoice_date": (today - timedelta(days=days_ago)).isoformat(),
                    "due_date": (today + timedelta(days=due_offset)).isoformat(),
                    "total_amount": amt,
                },
            )
            assert r.status_code == 201, r.text
            return str(r.json()["id"])

        inv_norm = await _mk_inv(c_norm, "P4-NORM-01", 60, -30, "80000.00")
        inv_disp = await _mk_inv(c_disp, "P4-DISP-01", 50, -20, "60000.00")
        await _mk_inv(c_out, "P4-OUT-01", 45, -15, "55000.00")

        # Add obligation creating a projected shortfall
        obl_r = await client.post(
            "/api/v1/cashiq/obligations",
            headers=hdr_a,
            json={
                "name": "Salaries",
                "category": "salaries",
                "amount": "250000.00",
                "due_date": (today + timedelta(days=5)).isoformat(),
                "recurrence": "monthly",
            },
        )
        assert obl_r.status_code == 201, obl_r.text

        # Insert dispute on inv_disp, broken commitment on inv_norm, consent opt-out on c_out
        db = get_session_factory()()
        try:
            db.add(
                Dispute(
                    organization_id=org_a,
                    customer_id=uuid.UUID(c_disp),
                    invoice_id=uuid.UUID(inv_disp),
                    category="quality_defect",
                    description="Defective batch pending inspection",
                    priority="high",
                    status="open",
                    pause_reminders=True,
                )
            )
            db.add(
                PaymentCommitment(
                    organization_id=org_a,
                    customer_id=uuid.UUID(c_norm),
                    invoice_id=uuid.UUID(inv_norm),
                    promised_amount=Decimal("80000.00"),
                    expected_payment_date=today - timedelta(days=3),
                    status="broken",
                    confirmation_status="confirmed",
                )
            )
            db.add(
                CommunicationConsent(
                    organization_id=org_a,
                    customer_id=uuid.UUID(c_out),
                    channel="whatsapp",
                    status="opted_out",
                    source="customer_request",
                )
            )
            db.commit()
        finally:
            db.close()

        # 1. Cash Rescue Plan checks
        rescue_r = await client.get(
            "/api/v1/cashiq/rescue-plan?opening_cash=0.00&horizon_weeks=8", headers=hdr_a
        )
        assert rescue_r.status_code == 200, rescue_r.text
        rescue = rescue_r.json()
        assert Decimal(rescue["peak_shortfall_amount"]) > Decimal("0.00")
        assert rescue["assumed_incremental_receipts"] == "0.00"
        by_inv = {a["invoice_number"]: a for a in rescue["recommended_actions"]}
        assert by_inv["P4-NORM-01"]["action_type"] == "follow_up_broken_commitment"
        assert by_inv["P4-DISP-01"]["action_type"] == "resolve_invoice_dispute"
        # Opted-out buyer MUST NOT appear in recommended_actions
        assert "P4-OUT-01" not in by_inv
        assert any(ex["invoice_number"] == "P4-OUT-01" for ex in rescue["excluded_actions"])

        # Approve selected action twice -> idempotent duplicate prevention
        act_payload = {
            "actions": [
                {
                    "customer_id": c_norm,
                    "invoice_id": inv_norm,
                    "action_type": "follow_up_broken_commitment",
                    "target_amount": "80000.00",
                    "rationale": "Follow up broken commitment.",
                }
            ]
        }
        ap1 = await client.post(
            "/api/v1/cashiq/rescue-plan/approve", headers=hdr_a, json=act_payload
        )
        assert ap1.status_code == 200
        assert ap1.json()["created_count"] == 1
        assert ap1.json()["skipped_duplicates"] == 0
        created_task_id = ap1.json()["created_task_ids"][0]

        ap2 = await client.post(
            "/api/v1/cashiq/rescue-plan/approve", headers=hdr_a, json=act_payload
        )
        assert ap2.status_code == 200
        assert ap2.json()["created_count"] == 0
        assert ap2.json()["skipped_duplicates"] == 1

        # 2. Digital Twin Simulation checks (isolated, zero ledger mutation)
        sim_r = await client.post(
            "/api/v1/cashiq/simulate",
            headers=hdr_a,
            json={
                "scenario_name": "Repair Shock + Delay",
                "opening_cash": "50000.00",
                "horizon_weeks": 8,
                "collection_capacity_pct": 75,
                "invoice_overrides": [
                    {"invoice_id": inv_norm, "delay_shift_days": 21, "override_amount": "40000.00"}
                ],
                "extra_obligations": [
                    {
                        "name": "Emergency Boiler Repair",
                        "amount": "90000.00",
                        "due_date": (today + timedelta(days=10)).isoformat(),
                    }
                ],
                "save_scenario": True,
            },
        )
        assert sim_r.status_code == 200, sim_r.text
        sim = sim_r.json()
        assert sim["hypothetical_only"] is True
        assert sim["ledger_modified"] is False
        assert sim["saved"] is True
        assert Decimal(sim["balance_difference"]) < Decimal("0.00")

        # Verify ledger & obligations were untouched
        db = get_session_factory()()
        try:
            real_inv = db.execute(
                select(Invoice).where(Invoice.id == uuid.UUID(inv_norm))
            ).scalar_one()
            assert real_inv.outstanding_amount == Decimal("80000.00")
            obls = db.execute(
                select(CashflowObligation).where(CashflowObligation.organization_id == org_a)
            ).scalars().all()
            assert len(obls) == 1
        finally:
            db.close()

        sc_list = await client.get("/api/v1/cashiq/scenarios", headers=hdr_a)
        assert sc_list.status_code == 200
        assert len(sc_list.json()) == 1

        # 3. MSME Protection API checks
        msme_ok = await client.get(
            "/api/v1/msme/protection?enterprise_class=small&has_udyam_registration=true&activity_type=manufacturing&rbi_bank_rate_annual_pct=6.75",
            headers=hdr_a,
        )
        assert msme_ok.status_code == 200
        assert msme_ok.json()["eligibility"]["eligible_for_review"] is True
        assert msme_ok.json()["past_statutory_deadline_count"] >= 1

        msme_med = await client.get(
            "/api/v1/msme/protection?enterprise_class=medium&has_udyam_registration=true&activity_type=manufacturing",
            headers=hdr_a,
        )
        assert msme_med.status_code == 200
        assert msme_med.json()["eligibility"]["eligible_for_review"] is False
        assert all(
            Decimal(it["indicative_interest"]) == Decimal("0.00")
            for it in msme_med.json()["items"]
        )

        # 4. Unified Action Centre + Complete Task (explicit opening cash = 0.00)
        ac_r = await client.get("/api/v1/action-centre?opening_cash_hint=0.00", headers=hdr_a)
        assert ac_r.status_code == 200
        ac = ac_r.json()
        types = {i["action_type"] for i in ac["items"]}
        assert "dispute_review" in types
        assert "broken_promise" in types
        assert "open_task" in types
        assert "cash_shortage" in types

        done_r = await client.post(
            f"/api/v1/action-centre/tasks/{created_task_id}/complete",
            headers=hdr_a,
            json={"completion_notes": "Spoke to accounts manager."},
        )
        assert done_r.status_code == 200
        assert done_r.json()["status"] == "completed"

        db = get_session_factory()()
        try:
            task_row = db.execute(
                select(CollectionTask).where(CollectionTask.id == uuid.UUID(created_task_id))
            ).scalar_one()
            assert task_row.status == "completed"
        finally:
            db.close()

        # 5. Tenant Isolation: Org B sees zero Org A actions, scenarios, or MSME invoices
        ac_b = await client.get("/api/v1/action-centre", headers=hdr_b)
        assert ac_b.status_code == 200
        assert ac_b.json()["total_actions"] == 0
        sc_b = await client.get("/api/v1/cashiq/scenarios", headers=hdr_b)
        assert sc_b.status_code == 200
        assert sc_b.json() == []
        msme_b = await client.get("/api/v1/msme/protection", headers=hdr_b)
        assert msme_b.status_code == 200
        assert msme_b.json()["items"] == []
