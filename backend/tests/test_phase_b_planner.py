"""Phase B regression tests: Deadline consistency, overdue separation, Collection Planner."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.database.session import get_session_factory
from app.main import app
from app.models.agent_recovery import CollectionTask, CommunicationConsent, Dispute
from app.models.collection_planner import CollectionGoal, CollectionGoalAllocation
from app.models.enums import MembershipRole
from app.models.tenancy import Membership, Organization, User
from app.modules.finance.cashflow_math import (
    WeeklyCashPeriodInput,
    compute_cashflow_projection,
)
from app.modules.planner.service import compute_goal_funding_breakdown, compute_goal_status
from app.modules.receivables.money import business_today


def _register(client: TestClient, tag: str) -> tuple[dict[str, str], str]:
    res = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": f"Owner {tag}",
            "email": f"pb-{tag}-{uuid4().hex[:6]}@example.com",
            "password": "StrongPassword!123",
            "organization_name": f"PhaseB Mfg {tag}",
        },
    )
    assert res.status_code == 201, res.text
    b = res.json()
    return {"Authorization": f"Bearer {b['access_token']}"}, b["organization"]["id"]


class TestFinancialDeadlineConsistency:
    def test_shortfall_deadline_never_falls_after_peak_shortage_date(self) -> None:
        """Reproduces Phase A production bug: shortage on 06 Feb inside week ending 09 Feb."""
        proj = compute_cashflow_projection(
            as_of_date=date(2027, 2, 3),
            opening_cash=Decimal("100000.00"),
            weekly_periods=[
                WeeklyCashPeriodInput(
                    week=1,
                    week_start=date(2027, 2, 3),
                    week_end=date(2027, 2, 9),
                    inflows=Decimal("22502.40"),
                    outflows=Decimal("300000.00"),
                ),
            ],
            daily_inflows={date(2027, 2, 8): Decimal("22502.40")},
            daily_outflows={date(2027, 2, 6): Decimal("300000.00")},
        )
        assert proj["first_shortfall_date"] == "2027-02-06"
        assert proj["peak_shortfall_date"] == "2027-02-06"
        assert proj["recommended_collection_deadline"] == "2027-02-06"
        assert proj["shortfalls"][0]["deadline_date"] == "2027-02-06"
        assert proj["shortfalls"][0]["period_end_date"] == "2027-02-09"
        # Warning message MUST reference 06 Feb 2027, NEVER 09 Feb 2027!
        msg = proj["shortfall_warnings"][0]["message"]
        assert "06 Feb 2027" in msg
        assert "09 Feb 2027" not in msg

    def test_multiple_shortages_and_later_peak(self) -> None:
        proj = compute_cashflow_projection(
            as_of_date=date(2027, 3, 29),
            opening_cash=Decimal("100000.00"),
            weekly_periods=[
                WeeklyCashPeriodInput(
                    week=1,
                    week_start=date(2027, 3, 29),
                    week_end=date(2027, 4, 4),  # Spans Indian FY boundary (31 Mar -> 01 Apr)
                    inflows=Decimal("0.00"),
                    outflows=Decimal("250000.00"),
                ),
            ],
            daily_inflows={},
            daily_outflows={
                date(2027, 3, 31): Decimal("150000.00"),
                date(2027, 4, 2): Decimal("100000.00"),
            },
        )
        assert proj["first_shortfall_date"] == "2027-03-31"
        assert proj["peak_shortfall_date"] == "2027-04-02"
        assert proj["peak_shortfall_amount"] == "150000.00"
        assert proj["recommended_collection_deadline"] == "2027-03-31"
        assert "31 Mar 2027" in proj["shortfall_warnings"][0]["message"]
        assert "02 Apr 2027" in proj["shortfall_warnings"][0]["message"]

    def test_goal_funding_formula_exact_fixture(self) -> None:
        """Section 16 exact fixture: ₹5L goal - ₹2L opening - ₹80k expected = ₹2.2L gap."""
        b = compute_goal_funding_breakdown(
            target_amount=Decimal("500000.00"),
            opening_cash=Decimal("200000.00"),
            existing_expected_receipts=Decimal("80000.00"),
            other_obligations_through_deadline=Decimal("0.00"),
            reserved_cash=Decimal("0.00"),
            minimum_cash_buffer=Decimal("0.00"),
        )
        assert b["additional_cash_required"] == "220000.00"

    def test_reserved_cash_buffer_and_unknown_opening(self) -> None:
        b = compute_goal_funding_breakdown(
            target_amount=Decimal("500000.00"),
            opening_cash=Decimal("200000.00"),
            reserved_cash=Decimal("50000.00"),
            minimum_cash_buffer=Decimal("100000.00"),
            existing_expected_receipts=Decimal("50000.00"),
        )
        # eligible=150k; required=500k+100k=600k; add=600k-150k-50k=400k
        assert b["eligible_opening_cash"] == "150000.00"
        assert b["additional_cash_required"] == "400000.00"

        unk = compute_goal_funding_breakdown(
            target_amount=Decimal("500000.00"),
            opening_cash=None,
        )
        assert unk["opening_cash_status"] == "unknown"
        assert unk["additional_cash_required"] is None

    def test_promises_alone_never_achieve_goal(self) -> None:
        g = CollectionGoal(
            organization_id=uuid4(),
            name="Payroll",
            target_amount=Decimal("500000.00"),
            deadline=date.today() + timedelta(days=10),
            status="active",
        )
        st = compute_goal_status(
            goal=g,
            funding={"additional_cash_required": "200000.00"},
            verified_received=Decimal("0.00"),
            active_promised=Decimal("250000.00"),
            today=date.today(),
        )
        assert st == "on_track"
        assert st != "achieved"

        st_done = compute_goal_status(
            goal=g,
            funding={"additional_cash_required": "200000.00"},
            verified_received=Decimal("200000.00"),
            active_promised=Decimal("0.00"),
            today=date.today(),
        )
        assert st_done == "achieved"


def test_collection_planner_full_lifecycle_isolation_and_reversal() -> None:
    client = TestClient(app)
    hdr_a, org_a_id = _register(client, "a")
    hdr_b, _org_b_id = _register(client, "b")
    today = business_today("Asia/Kolkata")

    with get_session_factory()() as db:
        org = db.get(Organization, UUID(org_a_id))
        assert org is not None
        org.available_cash = Decimal("200000.00")
        db.commit()

    # Customers: eligible A, eligible B, disputed C, opted-out D
    def mk_cust(name: str) -> str:
        return client.post("/api/v1/customers", headers=hdr_a, json={"display_name": name}).json()[
            "id"
        ]

    cid_a = mk_cust("Bharat Auto")
    cid_b = mk_cust("Deccan Forgings")
    cid_c = mk_cust("Disputed Buyer")
    cid_d = mk_cust("OptedOut Buyer")

    def mk_inv(cid: str, num: str, amt: str, due_delta: int) -> str:
        return client.post(
            "/api/v1/invoices",
            headers=hdr_a,
            json={
                "customer_id": cid,
                "invoice_number": num,
                "invoice_date": (today - timedelta(days=40)).isoformat(),
                "due_date": (today + timedelta(days=due_delta)).isoformat(),
                "total_amount": amt,
            },
        ).json()["id"]

    # Two upcoming far-future invoices (eligible for acceleration) + two overdue (baseline)
    inv_a = mk_inv(cid_a, f"PB-A-{uuid4().hex[:4]}", "180000.00", 40)
    inv_b = mk_inv(cid_b, f"PB-B-{uuid4().hex[:4]}", "150000.00", 45)
    inv_c = mk_inv(cid_c, f"PB-C-{uuid4().hex[:4]}", "120000.00", -20)
    mk_inv(cid_d, f"PB-D-{uuid4().hex[:4]}", "100000.00", -10)

    # Dispute on C, opt-out on D
    with get_session_factory()() as db:
        db.add(
            Dispute(
                organization_id=UUID(org_a_id),
                customer_id=UUID(cid_c),
                invoice_id=UUID(inv_c),
                category="quantity_mismatch",
                description="Short quantity",
                status="open",
                pause_reminders=True,
            )
        )
        db.add(
            CommunicationConsent(
                organization_id=UUID(org_a_id),
                customer_id=UUID(cid_d),
                channel="whatsapp",
                purpose="collections",
                status="opted_out",
            )
        )
        db.commit()

    # Add upcoming salary obligation (linked to goal -> MUST NOT double-count!)
    obl = client.post(
        "/api/v1/cashiq/obligations",
        headers=hdr_a,
        json={
            "name": "Staff Payroll",
            "category": "salaries",
            "amount": "900000.00",
            "due_date": (today + timedelta(days=12)).isoformat(),
            "recurrence": "monthly",
        },
    )
    assert obl.status_code == 201
    obl_id = obl.json()["id"]

    # Initialize predictions via explicit POST (no visit to Payment Risk page!)
    init_r = client.post("/api/v1/predictiq/initialize", headers=hdr_a)
    assert init_r.status_code == 200
    assert init_r.json()["scored_count"] == 4

    # Check overdue vs upcoming risk count separation (2 overdue C/D, 2 upcoming A/B)
    risk_r = client.get("/api/v1/predictiq/risk", headers=hdr_a).json()
    assert risk_r["already_overdue_count"] == 2
    assert risk_r["high_risk_count"] + risk_r["medium_risk_count"] + risk_r["low_risk_count"] == 2

    # Create goal linked to existing salary obligation
    g_res = client.post(
        "/api/v1/planner/goals",
        headers=hdr_a,
        json={
            "name": "Payroll Goal",
            "purpose": "employee_salaries",
            "target_amount": "900000.00",
            "deadline": (today + timedelta(days=12)).isoformat(),
            "opening_cash_source": "organization",
            "linked_obligation_id": obl_id,
            "strategy": "balanced",
        },
    )
    assert g_res.status_code == 201, g_res.text
    goal = g_res.json()
    goal_id = goal["id"]

    # Linked obligation excluded from other_obligations_through_deadline (zero double-counting!)
    fb = goal["current_plan"]["snapshot"]["funding_breakdown"]
    assert fb["other_obligations_through_deadline"] == "0.00"

    # Disputed C and opted-out D must NOT appear in recommended actions
    rec_invs = {it["invoice_id"] for it in goal["current_plan"]["items"]}
    assert inv_c not in rec_invs
    assert any(it["invoice_id"] in {inv_a, inv_b} for it in goal["current_plan"]["items"])

    # Cross-tenant access blocked (404)
    assert client.get(f"/api/v1/planner/goals/{goal_id}", headers=hdr_b).status_code == 404

    # Strategy comparison across all 4 strategies
    cmp_r = client.get(f"/api/v1/planner/goals/{goal_id}/compare", headers=hdr_a)
    assert cmp_r.status_code == 200
    assert {s["strategy"] for s in cmp_r.json()["strategies"]} == {
        "balanced",
        "faster_collection",
        "fewer_customer_contacts",
        "protect_relationships",
    }

    # Approve first plan item twice -> idempotent CollectionTask creation!
    item0 = goal["current_plan"]["items"][0]
    app1 = client.post(
        f"/api/v1/planner/goals/{goal_id}/approve",
        headers=hdr_a,
        json={"item_ids": [item0["id"]]},
    )
    assert app1.status_code == 200
    assert app1.json()["created_tasks"] == 1

    app2 = client.post(
        f"/api/v1/planner/goals/{goal_id}/approve",
        headers=hdr_a,
        json={"item_ids": [item0["id"]]},
    )
    assert app2.status_code == 200
    assert app2.json()["created_tasks"] == 0
    assert app2.json()["skipped_duplicates"] == 1

    with get_session_factory()() as db:
        tasks = (
            db.query(CollectionTask).filter(CollectionTask.organization_id == UUID(org_a_id)).all()
        )
        assert len(tasks) == 1
        allocs = (
            db.query(CollectionGoalAllocation)
            .filter(CollectionGoalAllocation.goal_id == UUID(goal_id))
            .all()
        )
        assert len(allocs) == 1

    # Record verified partial payment -> goal progress updates atomically!
    pay = client.post(
        "/api/v1/payments",
        headers=hdr_a,
        json={
            "customer_id": item0["customer_id"],
            "payment_date": today.isoformat(),
            "amount": "50000.00",
            "payment_mode": "neft",
            "reference_number": f"PBUTR-{uuid4().hex[:6]}",
            "allocations": [{"invoice_id": item0["invoice_id"], "allocated_amount": "50000.00"}],
        },
    )
    assert pay.status_code == 201
    pay_id = pay.json()["id"]

    after_pay = client.get(f"/api/v1/planner/goals/{goal_id}", headers=hdr_a).json()
    assert after_pay["progress"]["verified_received"] == "50000.00"

    # Reverse payment -> verified progress decrements back to 0.00!
    rev = client.post(
        f"/api/v1/payments/{pay_id}/reverse",
        headers=hdr_a,
        json={"reason": "Cheque bounced"},
    )
    assert rev.status_code == 200
    after_rev = client.get(f"/api/v1/planner/goals/{goal_id}", headers=hdr_a).json()
    assert after_rev["progress"]["verified_received"] == "0.00"

    # Replan excluding customer A -> version increments to 2 & revision history saved!
    rp = client.post(
        f"/api/v1/planner/goals/{goal_id}/replan",
        headers=hdr_a,
        json={
            "strategy": "fewer_customer_contacts",
            "reason": "Customer requested postponement",
            "add_excluded_customer_id": item0["customer_id"],
        },
    )
    assert rp.status_code == 200
    rp_body = rp.json()
    assert rp_body["active_version"] == 2
    assert len(rp_body["revisions"]) == 2
    assert all(it["customer_id"] != item0["customer_id"] for it in rp_body["current_plan"]["items"])

    # Cancel releases allocations
    cn = client.post(f"/api/v1/planner/goals/{goal_id}/cancel", headers=hdr_a)
    assert cn.status_code == 200
    assert cn.json()["status"] == "cancelled"

    # RBAC: viewer cannot create goal
    v_email = f"pb-viewer-{uuid4().hex[:6]}@example.com"
    with get_session_factory()() as db:
        u = User(
            email=v_email,
            full_name="Viewer",
            password_hash=hash_password("ViewerPass!123"),
            is_active=True,
        )
        db.add(u)
        db.flush()
        db.add(
            Membership(
                organization_id=UUID(org_a_id),
                user_id=u.id,
                role=MembershipRole.VIEWER.value,
                is_active=True,
            )
        )
        db.commit()
    v_tok = client.post(
        "/api/v1/auth/login", json={"email": v_email, "password": "ViewerPass!123"}
    ).json()["access_token"]
    v_create = client.post(
        "/api/v1/planner/goals",
        headers={"Authorization": f"Bearer {v_tok}"},
        json={
            "name": "Unauthorized Goal",
            "purpose": "custom",
            "target_amount": "10000.00",
            "deadline": (today + timedelta(days=5)).isoformat(),
        },
    )
    assert v_create.status_code == 403
