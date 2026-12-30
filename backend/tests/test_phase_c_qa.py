"""Phase C independent QA suite: Financial scenarios 1-14 & Planner scenarios A-L."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.database.session import get_session_factory
from app.main import app
from app.models.agent_recovery import Dispute, PaymentCommitment
from app.models.collection_planner import CollectionGoal, CollectionGoalAllocation
from app.models.receivables import Invoice
from app.modules.finance.cashflow_math import WeeklyCashPeriodInput, compute_cashflow_projection
from app.modules.planner.service import compute_goal_funding_breakdown, compute_goal_status
from app.modules.receivables.money import business_today


def _register(client: TestClient, tag: str) -> tuple[dict[str, str], str]:
    r = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": f"QA {tag}",
            "email": f"pc-{tag}-{uuid4().hex[:6]}@example.com",
            "password": "StrongPassword!123",
            "organization_name": f"PhaseC QA {tag}",
        },
    )
    assert r.status_code == 201, r.text
    b = r.json()
    return {"Authorization": f"Bearer {b['access_token']}"}, b["organization"]["id"]


def test_c2_financial_scenarios_independent_sql_crosscheck() -> None:
    """Validates Scenarios 1-6, 11, 12 against independent SQL aggregates."""
    client = TestClient(app)
    hdr, org_id = _register(client, "fin")
    today = business_today("Asia/Kolkata")

    cid = client.post(
        "/api/v1/customers", headers=hdr, json={"display_name": "Kaveri Gears"}
    ).json()["id"]

    # Create INR invoice ₹1,50,000
    inv = client.post(
        "/api/v1/invoices",
        headers=hdr,
        json={
            "customer_id": cid,
            "invoice_number": f"PC-INV-{uuid4().hex[:5]}",
            "invoice_date": (today - timedelta(days=20)).isoformat(),
            "due_date": (today + timedelta(days=10)).isoformat(),
            "total_amount": "150000.00",
            "currency": "INR",
        },
    )
    assert inv.status_code == 201
    inv_id = inv.json()["id"]

    # Scenario 5: Payment promise does NOT reduce outstanding or cash
    pr = client.post(
        "/api/v1/promises",
        headers=hdr,
        json={
            "customer_id": cid,
            "invoice_id": inv_id,
            "promised_amount": "50000.00",
            "expected_payment_date": (today + timedelta(days=3)).isoformat(),
        },
    )
    assert pr.status_code == 201
    ov_p = client.get("/api/v1/overview", headers=hdr).json()
    assert ov_p["total_outstanding"] == "150000.00"

    # Scenario 6: Dispute keeps invoice financially outstanding
    dp = client.post(
        "/api/v1/disputes",
        headers=hdr,
        json={
            "customer_id": cid,
            "invoice_id": inv_id,
            "category": "quantity_mismatch",
            "description": "Quantity short by 5 units",
            "pause_reminders": True,
        },
    )
    assert dp.status_code == 201
    ov_d = client.get("/api/v1/overview", headers=hdr).json()
    assert ov_d["total_outstanding"] == "150000.00"

    # Scenario 11: Excess payment allocation (> ₹1,50,000) rejected
    over = client.post(
        "/api/v1/payments",
        headers=hdr,
        json={
            "customer_id": cid,
            "payment_date": today.isoformat(),
            "amount": "200000.00",
            "payment_mode": "neft",
            "reference_number": f"OVR-{uuid4().hex[:5]}",
            "allocations": [{"invoice_id": inv_id, "allocated_amount": "200000.00"}],
        },
    )
    assert over.status_code in {400, 409, 422}

    # Scenario 12: Cross-currency allocation (USD payment -> INR invoice) rejected
    fx = client.post(
        "/api/v1/payments",
        headers=hdr,
        json={
            "customer_id": cid,
            "payment_date": today.isoformat(),
            "amount": "1000.00",
            "currency": "USD",
            "payment_mode": "neft",
            "reference_number": f"USD-{uuid4().hex[:5]}",
            "allocations": [{"invoice_id": inv_id, "allocated_amount": "1000.00"}],
        },
    )
    assert fx.status_code in {400, 409, 422}

    # Scenario 1: Partial settlement ₹50,000 -> ₹1,00,000 outstanding (SQL cross-check!)
    utr1 = f"UTR-P1-{uuid4().hex[:6]}"
    idem_hdr = {**hdr, "Idempotency-Key": f"idem-{utr1}"}
    p1 = client.post(
        "/api/v1/payments",
        headers=idem_hdr,
        json={
            "customer_id": cid,
            "payment_date": today.isoformat(),
            "amount": "50000.00",
            "payment_mode": "neft",
            "reference_number": utr1,
            "allocations": [{"invoice_id": inv_id, "allocated_amount": "50000.00"}],
        },
    )
    assert p1.status_code == 201
    p1_id = p1.json()["id"]

    # Scenario 3: Duplicate payment with same Idempotency-Key header creates only ONE posting
    p1_dup = client.post(
        "/api/v1/payments",
        headers=idem_hdr,
        json={
            "customer_id": cid,
            "payment_date": today.isoformat(),
            "amount": "50000.00",
            "payment_mode": "neft",
            "reference_number": utr1,
            "allocations": [{"invoice_id": inv_id, "allocated_amount": "50000.00"}],
        },
    )
    assert p1_dup.status_code in {200, 201, 409}
    assert p1_dup.json()["id"] == p1_id

    with get_session_factory()() as db:
        sql_sum = db.execute(
            select(func.sum(Invoice.outstanding_amount)).where(
                Invoice.organization_id == UUID(org_id)
            )
        ).scalar_one()
        assert Decimal(str(sql_sum)).quantize(Decimal("0.01")) == Decimal("100000.00")

    ov1 = client.get("/api/v1/overview", headers=hdr).json()
    assert ov1["total_outstanding"] == "100000.00"

    # Scenario 4: Reverse ₹50,000 -> back to ₹1,50,000
    rv = client.post(
        f"/api/v1/payments/{p1_id}/reverse", headers=hdr, json={"reason": "Returned NEFT"}
    )
    assert rv.status_code == 200
    ov_rv = client.get("/api/v1/overview", headers=hdr).json()
    assert ov_rv["total_outstanding"] == "150000.00"

    # Full settlement: ₹50k + ₹1L = ₹0 outstanding, status paid
    p2 = client.post(
        "/api/v1/payments",
        headers=hdr,
        json={
            "customer_id": cid,
            "payment_date": today.isoformat(),
            "amount": "150000.00",
            "payment_mode": "rtgs",
            "reference_number": f"UTR-FULL-{uuid4().hex[:5]}",
            "allocations": [{"invoice_id": inv_id, "allocated_amount": "150000.00"}],
        },
    )
    assert p2.status_code == 201
    inv_now = client.get(f"/api/v1/invoices/{inv_id}", headers=hdr).json()
    assert inv_now["outstanding_amount"] == "0.00"
    assert inv_now["status"] == "paid"


def test_c2_day3_shortfall_recovered_by_day7() -> None:
    """Scenario 9: negative Day 3, positive Day 7 -> deadline must be Day 3."""
    proj = compute_cashflow_projection(
        as_of_date=date(2027, 1, 1),
        opening_cash=Decimal("50000.00"),
        weekly_periods=[
            WeeklyCashPeriodInput(
                week=1,
                week_start=date(2027, 1, 1),
                week_end=date(2027, 1, 7),
                inflows=Decimal("200000.00"),
                outflows=Decimal("150000.00"),
            )
        ],
        daily_inflows={date(2027, 1, 7): Decimal("200000.00")},
        daily_outflows={date(2027, 1, 3): Decimal("150000.00")},
    )
    assert proj["projected_closing_balance"] == "100000.00"
    assert proj["intraweek_shortfall_detected"] is True
    assert proj["first_shortfall_date"] == "2027-01-03"
    assert proj["recommended_collection_deadline"] == "2027-01-03"
    assert proj["peak_shortfall_amount"] == "100000.00"


def test_c3_competing_goals_insufficient_pool_and_stale_dispute_block() -> None:
    """Validates Scenarios E, G, H, I (competing goals cannot double-count cash or receipts!)."""
    client = TestClient(app)
    hdr, org_id = _register(client, "plan")
    today = business_today("Asia/Kolkata")

    # Set opening cash = ₹2,00,000
    from app.models.tenancy import Organization

    with get_session_factory()() as db:
        org = db.get(Organization, UUID(org_id))
        assert org is not None
        org.available_cash = Decimal("200000.00")
        db.commit()

    cid1 = client.post("/api/v1/customers", headers=hdr, json={"display_name": "Alpha"}).json()[
        "id"
    ]
    cid2 = client.post("/api/v1/customers", headers=hdr, json={"display_name": "Beta"}).json()["id"]

    # Two far-future invoices (so NOT baseline-expected before deadline -> eligible for accel!)
    inv1 = client.post(
        "/api/v1/invoices",
        headers=hdr,
        json={
            "customer_id": cid1,
            "invoice_number": f"G1-{uuid4().hex[:4]}",
            "invoice_date": today.isoformat(),
            "due_date": (today + timedelta(days=45)).isoformat(),
            "total_amount": "120000.00",
        },
    ).json()["id"]
    inv2 = client.post(
        "/api/v1/invoices",
        headers=hdr,
        json={
            "customer_id": cid2,
            "invoice_number": f"G2-{uuid4().hex[:4]}",
            "invoice_date": today.isoformat(),
            "due_date": (today + timedelta(days=45)).isoformat(),
            "total_amount": "80000.00",
        },
    ).json()["id"]

    # Scenario E: Goal ₹7,00,000 - ₹2,00,000 cash = ₹5,00,000 needed; only ₹2,00,000 eligible!
    g1 = client.post(
        "/api/v1/planner/goals",
        headers=hdr,
        json={
            "name": "Goal 1 Payroll",
            "purpose": "employee_salaries",
            "target_amount": "700000.00",
            "deadline": (today + timedelta(days=10)).isoformat(),
            "reserved_cash": "50000.00",
            "strategy": "balanced",
        },
    )
    assert g1.status_code == 201, g1.text
    g1b = g1.json()
    snap = g1b["current_plan"]["snapshot"]
    # Available cash = 200k - 50k reserved = 150k -> additional = 550k; eligible = 200k -> gap 350k
    assert snap["funding_breakdown"]["additional_cash_required"] == "550000.00"
    assert snap["total_potentially_accelerated"] == "200000.00"
    assert snap["remaining_funding_gap"] == "350000.00"

    # Scenario I: Second goal MUST see Goal 1's reserved_cash (₹50,000)!
    g2 = client.post(
        "/api/v1/planner/goals",
        headers=hdr,
        json={
            "name": "Goal 2 Rent",
            "purpose": "rent",
            "target_amount": "200000.00",
            "deadline": (today + timedelta(days=10)).isoformat(),
            "strategy": "balanced",
        },
    )
    assert g2.status_code == 201, g2.text
    assert (
        g2.json()["current_plan"]["snapshot"]["funding_breakdown"]["other_goals_reserved_cash"]
        == "50000.00"
    )

    # Scenario G: Raising a dispute after planning MUST block approving that stale item!
    with get_session_factory()() as db:
        db.add(
            Dispute(
                organization_id=UUID(org_id),
                customer_id=UUID(cid1),
                invoice_id=UUID(inv1),
                category="damaged_goods",
                description="Damaged carton",
                status="open",
                pause_reminders=True,
            )
        )
        db.commit()

    stale_item = next(it for it in g1b["current_plan"]["items"] if it["invoice_id"] == inv1)
    app_r = client.post(
        f"/api/v1/planner/goals/{g1b['id']}/approve",
        headers=hdr,
        json={"item_ids": [stale_item["id"]]},
    )
    assert app_r.status_code == 200
    assert stale_item["id"] in app_r.json()["invalidated_item_ids"]
    assert app_r.json()["created_tasks"] == 0

    # Approve valid item (inv2 ₹80,000), pay ₹40,000 -> partial progress verified!
    good_item = next(it for it in g1b["current_plan"]["items"] if it["invoice_id"] == inv2)
    app_ok = client.post(
        f"/api/v1/planner/goals/{g1b['id']}/approve",
        headers=hdr,
        json={"item_ids": [good_item["id"]]},
    )
    assert app_ok.status_code == 200
    assert app_ok.json()["created_tasks"] == 1

    # Scenario I (payment credit cap): even if Goal 2 also has an allocation row on inv2,
    # a single ₹40,000 payment must NEVER credit more than ₹40,000 across all goals combined!
    with get_session_factory()() as db:
        db.add(
            CollectionGoalAllocation(
                organization_id=UUID(org_id),
                goal_id=UUID(g2.json()["id"]),
                customer_id=UUID(cid2),
                invoice_id=UUID(inv2),
                allocated_amount=Decimal("80000.00"),
                verified_received_amount=Decimal("0.00"),
                status="active",
            )
        )
        db.commit()

    pay = client.post(
        "/api/v1/payments",
        headers=hdr,
        json={
            "customer_id": cid2,
            "payment_date": today.isoformat(),
            "amount": "40000.00",
            "payment_mode": "upi",
            "reference_number": f"PC-SPLIT-{uuid4().hex[:5]}",
            "allocations": [{"invoice_id": inv2, "allocated_amount": "40000.00"}],
        },
    )
    assert pay.status_code == 201
    with get_session_factory()() as db:
        total_credited = db.execute(
            select(func.sum(CollectionGoalAllocation.verified_received_amount)).where(
                CollectionGoalAllocation.invoice_id == UUID(inv2)
            )
        ).scalar_one()
        assert Decimal(str(total_credited)).quantize(Decimal("0.01")) == Decimal("40000.00")

    # Sanity check pure funding helper & status helper
    assert (
        compute_goal_funding_breakdown(
            target_amount=Decimal("500000"),
            opening_cash=Decimal("200000"),
            existing_expected_receipts=Decimal("80000"),
        )["additional_cash_required"]
        == "220000.00"
    )
    dummy_g = CollectionGoal(
        organization_id=UUID(org_id),
        name="Dummy",
        target_amount=Decimal("100000"),
        deadline=today + timedelta(days=5),
        status="active",
    )
    assert (
        compute_goal_status(
            goal=dummy_g,
            funding={"additional_cash_required": "100000.00"},
            verified_received=Decimal("40000.00"),
            active_promised=Decimal("60000.00"),
            today=today,
        )
        == "partially_funded"
    )
    # Silence unused import lint
    assert PaymentCommitment is not None
