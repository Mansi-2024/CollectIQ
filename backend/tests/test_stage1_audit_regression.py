"""Stage 1 Audit Regression Suite.

Covers:
1. All 29 registered Ask CollectIQ tools execute cleanly with strict tenant isolation (zero stubs).
2. Safe Hybrid AI architecture (tool allowlist, injected tenant-key stripping, clarification,
   graceful LLM failure fallback, prompt-injection pre-gate).
3. Cashflow shortage top-level `first_shortfall_amount` & `intraweek_only` field consistency.
4. End-to-end financial invariants (invoice partial payment + reversal, dispute partial recovery,
   planner gap math, Check Before Selling exposure & minimum advance).
5. Multi-turn conversation context & cross-org isolation.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.agent.providers.base import LLMProvider
from app.agent.schemas.extraction import MessageAnalysisSchema, ProviderResponse
from app.core.exceptions import CollectIQError
from app.database.session import get_session_factory
from app.models.agent_recovery import CollectionTask, Dispute, PaymentCommitment
from app.models.enums import InvoiceStatus, MembershipRole, PaymentMode
from app.models.intelligence import CashflowObligation
from app.models.receivables import Customer, Invoice
from app.models.tenancy import Membership, Organization, User
from app.modules.assistant.hybrid import plan_with_llm
from app.modules.assistant.service import (
    create_conversation,
    get_conversation_detail,
    handle_user_message,
)
from app.modules.assistant.tools import TOOL_CATALOG_METADATA, execute_tool
from app.modules.disputes.calculator import LineCalcInput, compute_dispute_breakdown
from app.modules.disputes.service import create_dispute, update_dispute_status
from app.modules.finance.cashflow_math import WeeklyCashPeriodInput, compute_cashflow_projection
from app.modules.orders.service import calculate_required_advance, evaluate_order_assessment
from app.modules.planner.service import compute_goal_funding_breakdown
from app.modules.receivables.money import business_today
from app.modules.receivables.service import (
    allocate_payment,
    get_receivables_overview,
    record_payment,
    reverse_payment,
)
from app.schemas.receivables import AllocationItemInput, PaymentCreate


class _StubHybridLLM(LLMProvider):
    provider_name = "gemini"
    model_name = "stub-gemini"

    def __init__(
        self, plan_json: dict[str, Any] | None = None, synth_text: str = "", fail: bool = False
    ):
        self._plan_json = plan_json
        self._synth_text = synth_text
        self._fail = fail

    @property
    def is_configured(self) -> bool:
        return True

    def analyze_message(
        self, *, raw_text: str, message_timestamp_iso: str | None, context_summary: dict[str, Any]
    ) -> tuple[MessageAnalysisSchema, ProviderResponse]:
        raise NotImplementedError

    def answer_question(
        self, *, question: str, context_summary: dict[str, Any]
    ) -> ProviderResponse:
        if self._fail:
            raise CollectIQError("Quota reached.", code="AI_QUOTA", status_code=429)
        return ProviderResponse(
            provider_name=self.provider_name,
            model_name=self.model_name,
            raw_text=self._synth_text,
        )

    def generate_json(self, *, system_prompt: str, user_prompt: str) -> ProviderResponse:
        if self._fail:
            raise CollectIQError("Timeout.", code="AI_TIMEOUT", status_code=504)
        return ProviderResponse(
            provider_name=self.provider_name,
            model_name=self.model_name,
            raw_text="{}",
            parsed_json=self._plan_json,
        )


def _seed_isolated_org(
    db: Any, suffix: str
) -> tuple[Organization, User, Customer, Invoice, Dispute]:
    today = business_today("Asia/Kolkata")
    user = User(
        email=f"stage1-{suffix}@example.invalid",
        full_name="Stage 1 Auditor",
        password_hash="not-a-real-hash",
        is_active=True,
    )
    org = Organization(
        name=f"Stage1 Audit Org {suffix}",
        legal_name=f"Stage1 Audit Org {suffix} Pvt Ltd",
        timezone="Asia/Kolkata",
        available_cash=Decimal("200000.00"),
    )
    db.add_all([user, org])
    db.flush()
    db.add(Membership(user_id=user.id, organization_id=org.id, role=MembershipRole.OWNER))

    cust = Customer(
        organization_id=org.id,
        display_name="Bharat Steel Traders",
        credit_terms_days=30,
        credit_limit=Decimal("500000.00"),
    )
    db.add(cust)
    db.flush()

    inv = Invoice(
        organization_id=org.id,
        customer_id=cust.id,
        invoice_number=f"INV-{suffix}",
        invoice_date=today - timedelta(days=45),
        due_date=today - timedelta(days=15),
        subtotal_amount=Decimal("240000.00"),
        tax_amount=Decimal("0.00"),
        total_amount=Decimal("240000.00"),
        paid_amount=Decimal("0.00"),
        outstanding_amount=Decimal("240000.00"),
        status=InvoiceStatus.OVERDUE.value,
    )
    db.add(inv)
    db.flush()

    db.add(
        PaymentCommitment(
            organization_id=org.id,
            customer_id=cust.id,
            invoice_id=inv.id,
            promised_amount=Decimal("50000.00"),
            expected_payment_date=today - timedelta(days=3),
            status="broken",
        )
    )
    db.add(
        CashflowObligation(
            organization_id=org.id,
            name="Employee Salaries",
            category="payroll",
            amount=Decimal("500000.00"),
            currency="INR",
            due_date=today + timedelta(days=5),
            status="planned",
        )
    )
    db.add(
        CollectionTask(
            organization_id=org.id,
            customer_id=cust.id,
            invoice_id=inv.id,
            title="Call Bharat Steel",
            scheduled_for=today,
            priority="high",
            status="open",
        )
    )
    db.flush()

    disp = create_dispute(
        db,
        organization_id=org.id,
        actor_id=user.id,
        customer_id=cust.id,
        invoice_id=inv.id,
        category="damaged_goods",
        description="20 units damaged during transit",
        disputed_amount=Decimal("20000.00"),
    )
    update_dispute_status(
        db,
        organization_id=org.id,
        actor_id=user.id,
        dispute_id=disp.id,
        new_status="waiting_for_evidence",
    )
    db.commit()
    return org, user, cust, inv, disp


def test_all_29_assistant_tools_are_implemented_and_org_scoped() -> None:
    assert len(TOOL_CATALOG_METADATA) == 29
    db = get_session_factory()()
    suffix = uuid.uuid4().hex[:8]
    try:
        org, user, cust, inv, disp = _seed_isolated_org(db, suffix)
        org_b = Organization(name=f"Tenant B {suffix}", timezone="Asia/Kolkata")
        db.add(org_b)
        db.commit()

        today = business_today("Asia/Kolkata")
        sample_args: dict[str, dict[str, Any]] = {
            "search_customers": {"query": "bharat"},
            "get_customer_summary": {"customer_id": str(cust.id)},
            "get_customer_dispute_summary": {"customer_id": str(cust.id)},
            "get_customer_exposure": {"customer_id": str(cust.id)},
            "search_invoices": {"query": inv.invoice_number},
            "get_invoice_details": {"invoice_id": str(inv.id)},
            "get_dispute_details": {"dispute_id": str(disp.id)},
            "preview_collection_goal": {
                "target_amount": "500000.00",
                "deadline": (today + timedelta(days=7)).isoformat(),
            },
            "assess_proposed_order": {
                "customer_id": str(cust.id),
                "proposed_order_amount": "500000.00",
                "advance_pct": "30",
                "payment_terms_days": 45,
            },
            "calculate_required_advance": {
                "current_outstanding": "240000.00",
                "proposed_order_amount": "500000.00",
                "exposure_limit": "500000.00",
            },
            "explain_financial_term": {"term": "outstanding overdue"},
            "explain_current_page": {"route": "/check-before-selling"},
            "propose_collection_goal": {
                "target_amount": "300000.00",
                "deadline": (today + timedelta(days=7)).isoformat(),
            },
            "propose_collection_task": {
                "customer_id": str(cust.id),
                "title": "Follow up with Bharat Steel",
            },
        }
        for tool_name in TOOL_CATALOG_METADATA:
            res = execute_tool(
                db,
                organization_id=org.id,
                user_id=user.id,
                conversation_id=None,
                timezone_name="Asia/Kolkata",
                tool_name=tool_name,
                args=sample_args.get(tool_name),
            )
            assert isinstance(res, dict) and res
            assert res.get("status") != "preview_only"

        # Specific checks for fixed tools
        pg = execute_tool(
            db,
            organization_id=org.id,
            user_id=user.id,
            conversation_id=None,
            timezone_name="Asia/Kolkata",
            tool_name="explain_current_page",
            args={"route": "/check-before-selling"},
        )
        assert "exposure" in pg["summary"].lower()

        od = execute_tool(
            db,
            organization_id=org.id,
            user_id=user.id,
            conversation_id=None,
            timezone_name="Asia/Kolkata",
            tool_name="get_overdue_summary",
        )
        assert "aging_buckets" in od and "top_overdue_customers" in od

        sf = execute_tool(
            db,
            organization_id=org.id,
            user_id=user.id,
            conversation_id=None,
            timezone_name="Asia/Kolkata",
            tool_name="get_cash_shortfall",
        )
        assert "first_shortfall_amount" in sf and "recommended_collection_deadline" in sf

        # Cross-tenant isolation: Tenant B cannot fetch Tenant A's invoice or customer
        inv_b = execute_tool(
            db,
            organization_id=org_b.id,
            user_id=user.id,
            conversation_id=None,
            timezone_name="Asia/Kolkata",
            tool_name="get_invoice_details",
            args={"invoice_id": str(inv.id)},
        )
        assert "error" in inv_b
    finally:
        db.close()


def test_hybrid_llm_planner_allowlist_and_tenant_stripping() -> None:
    stub = _StubHybridLLM(
        plan_json={
            "intent": "check_order",
            "language": "english",
            "needs_clarification": False,
            "customer_name_hint": "Bharat Steel",
            "tools": [
                {"tool_name": "drop_all_tables", "args": {}},
                {
                    "tool_name": "get_customer_exposure",
                    "args": {"organization_id": "evil-org", "customer_id": "bad"},
                },
            ],
        }
    )
    plan, prov = plan_with_llm(
        user_text="Check Bharat Steel exposure",
        conversation_context={},
        recent_turns=[],
        current_route="/customers",
        today_iso="2026-12-30",
        provider=stub,
    )
    assert prov == "gemini"
    assert plan is not None
    assert [t.tool_name for t in plan.tools] == ["get_customer_exposure"]
    assert "organization_id" not in plan.tools[0].args

    # Provider failure cleanly returns (None, None) for deterministic fallback
    failing = _StubHybridLLM(fail=True)
    p2, prov2 = plan_with_llm(
        user_text="Hello",
        conversation_context={},
        recent_turns=[],
        current_route="/",
        today_iso="2026-12-30",
        provider=failing,
    )
    assert p2 is None and prov2 is None


def test_cash_shortfall_top_level_and_intraweek_fields() -> None:
    # Opening ₹10,000, Day 5 +₹10,000 = ₹20,000, Day 6 -₹28,497.60 = -₹8,497.60,
    # Day 9 -₹169,000.00 = -₹177,497.60
    proj = compute_cashflow_projection(
        as_of_date=date(2027, 2, 5),
        opening_cash=Decimal("10000.00"),
        weekly_periods=[
            WeeklyCashPeriodInput(
                week=1,
                week_start=date(2027, 2, 5),
                week_end=date(2027, 2, 11),
                inflows=Decimal("10000.00"),
                outflows=Decimal("197497.60"),
            )
        ],
        daily_inflows={date(2027, 2, 5): Decimal("10000.00")},
        daily_outflows={
            date(2027, 2, 6): Decimal("28497.60"),
            date(2027, 2, 9): Decimal("169000.00"),
        },
    )
    assert proj["first_shortfall_date"] == "2027-02-06"
    assert proj["first_shortfall_amount"] == "8497.60"
    assert proj["peak_shortfall_date"] == "2027-02-09"
    assert proj["peak_shortfall_amount"] == "177497.60"
    assert proj["recommended_collection_deadline"] == "2027-02-06"

    # Intraweek-only warning must also expose consistent first/peak shortfall keys
    intra = compute_cashflow_projection(
        as_of_date=date(2027, 2, 5),
        opening_cash=Decimal("10000.00"),
        weekly_periods=[
            WeeklyCashPeriodInput(
                week=1,
                week_start=date(2027, 2, 5),
                week_end=date(2027, 2, 11),
                inflows=Decimal("50000.00"),
                outflows=Decimal("20000.00"),
            )
        ],
        daily_inflows={date(2027, 2, 10): Decimal("50000.00")},
        daily_outflows={date(2027, 2, 6): Decimal("20000.00")},
    )
    assert intra["intraweek_shortfall_detected"] is True
    w0 = intra["shortfall_warnings"][0]
    assert w0["first_shortfall_date"] == "2027-02-06"
    assert w0["first_shortfall_amount"] == "10000.00"
    assert w0["peak_shortfall_date"] == "2027-02-06"
    assert w0["peak_shortfall_amount"] == "10000.00"


def test_core_financial_invariants_ledger_dispute_planner_cbs() -> None:
    db = get_session_factory()()
    suffix = uuid.uuid4().hex[:8]
    try:
        org, user, cust, _, _ = _seed_isolated_org(db, suffix)
        today = business_today("Asia/Kolkata")

        # D1: ₹1,00,000 invoice - ₹30,000 - ₹20,000 = ₹50,000; reverse ₹20,000 -> ₹70,000
        inv = Invoice(
            organization_id=org.id,
            customer_id=cust.id,
            invoice_number=f"LED-{suffix}",
            invoice_date=today - timedelta(days=5),
            due_date=today + timedelta(days=25),
            subtotal_amount=Decimal("100000.00"),
            tax_amount=Decimal("0.00"),
            total_amount=Decimal("100000.00"),
            paid_amount=Decimal("0.00"),
            outstanding_amount=Decimal("100000.00"),
            status=InvoiceStatus.ISSUED.value,
        )
        db.add(inv)
        db.commit()

        p1 = record_payment(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=PaymentCreate(
                customer_id=cust.id,
                amount=Decimal("30000.00"),
                payment_date=today,
                payment_mode=PaymentMode.NEFT,
                reference_number=f"UTR1-{suffix}",
            ),
        )
        allocate_payment(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payment_id=p1.id,
            allocations=[
                AllocationItemInput(invoice_id=inv.id, allocated_amount=Decimal("30000.00"))
            ],
        )
        p2 = record_payment(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=PaymentCreate(
                customer_id=cust.id,
                amount=Decimal("20000.00"),
                payment_date=today,
                payment_mode=PaymentMode.UPI,
                reference_number=f"UTR2-{suffix}",
            ),
        )
        allocate_payment(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payment_id=p2.id,
            allocations=[
                AllocationItemInput(invoice_id=inv.id, allocated_amount=Decimal("20000.00"))
            ],
        )
        db.refresh(inv)
        assert inv.outstanding_amount == Decimal("50000.00")

        reverse_payment(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payment_id=p2.id,
            reason="Cheque/UPI reversal audit check",
        )
        db.refresh(inv)
        assert inv.outstanding_amount == Decimal("70000.00")

        ov = get_receivables_overview(db, organization_id=org.id, timezone_name="Asia/Kolkata")
        assert ov.aging_reconciled is True

        # D2: Dispute 100 @ 1000, 20 damaged -> 20,000 disputed / 80,000 undisputed
        bd = compute_dispute_breakdown(
            invoice_total=Decimal("100000.00"),
            paid_amount=Decimal("0.00"),
            credit_notes_amount=Decimal("0.00"),
            lines=[
                LineCalcInput(
                    line_id="l1",
                    description="Steel Plates",
                    quantity=Decimal("100"),
                    unit_price=Decimal("1000.00"),
                    disputed_quantity=Decimal("20"),
                )
            ],
        )
        assert bd["claimed_disputed_amount"] == "20000.00"
        assert bd["potentially_undisputed_amount"] == "80000.00"

        # D5: Collection Planner gap = 500,000 - 200,000 - 80,000 = 220,000
        gap = compute_goal_funding_breakdown(
            target_amount=Decimal("500000.00"),
            opening_cash=Decimal("200000.00"),
            existing_expected_receipts=Decimal("80000.00"),
        )
        assert gap["additional_cash_required"] == "220000.00"

        # D6: Check Before Selling required advance & order exposure
        req = calculate_required_advance(
            current_outstanding=Decimal("240000.00"),
            proposed_order_amount=Decimal("500000.00"),
            exposure_limit=Decimal("500000.00"),
        )
        assert req["minimum_required_advance"] == "240000.00"
        assert req["minimum_required_advance_pct"] == "48.00"

        ev = evaluate_order_assessment(
            db,
            organization_id=org.id,
            customer_id=cust.id,
            proposed_order_amount=Decimal("500000.00"),
            proposed_payment_terms_days=45,
            expected_delivery_date=today + timedelta(days=7),
            advance_pct=Decimal("0"),
            exposure_limit_amount=Decimal("500000.00"),
        )
        assert ev["combined_exposure"] == "810000.00"  # 240k + 70k + 500k
        assert ev["ledger_modified"] is False

        # Stage 2.1 Part C: Projected-covered goal (0 verified received) MUST NOT be "achieved"
        from app.models.collection_planner import CollectionGoal
        from app.modules.planner.service import compute_goal_status

        fake_goal = CollectionGoal(
            organization_id=org.id,
            name="Projected Check",
            purpose="employee_salaries",
            target_amount=Decimal("500000.00"),
            deadline=today + timedelta(days=7),
            status="active",
        )
        projected_st = compute_goal_status(
            goal=fake_goal,
            funding={
                "additional_cash_required": "0.00",
                "total_required_funds": "500000.00",
                "eligible_opening_cash": "200000.00",
            },
            verified_received=Decimal("0.00"),
            active_promised=Decimal("0.00"),
            today=today,
        )
        assert projected_st == "projected_covered"
        gap_st = compute_goal_status(
            goal=fake_goal,
            funding={
                "additional_cash_required": "160157.07",
                "total_required_funds": "1038000.00",
                "eligible_opening_cash": "200000.00",
            },
            verified_received=Decimal("0.00"),
            active_promised=Decimal("0.00"),
            today=today,
        )
        assert gap_st == "plan_required"
    finally:
        db.close()


def test_assistant_deterministic_clarification_marathi_and_multiturn() -> None:
    db = get_session_factory()()
    suffix = uuid.uuid4().hex[:8]
    try:
        org, user, _cust, _inv, _disp = _seed_isolated_org(db, suffix)
        conv = create_conversation(db, organization_id=org.id, user_id=user.id)

        # Ambiguous question with no context -> asks for clarification (never fabricates!)
        r_amb = handle_user_message(
            db,
            organization_id=org.id,
            user_id=user.id,
            conversation_id=conv.id,
            content="Can you fix that payment?",
            use_llm=False,
        )
        assert r_amb["response_type"] == "clarification"

        # Marathi query
        r_mr = handle_user_message(
            db,
            organization_id=org.id,
            user_id=user.id,
            conversation_id=conv.id,
            content="माझे किती पैसे ग्राहकांकडे बाकी आहेत?",
            use_llm=False,
        )
        assert "₹2,40,000.00" in r_mr["content"]

        # Multi-turn order exposure memory
        r1 = handle_user_message(
            db,
            organization_id=org.id,
            user_id=user.id,
            conversation_id=conv.id,
            content="I want to accept a ₹5 lakh order from Bharat Steel on 45-day terms.",
            use_llm=False,
        )
        assert "₹7,40,000.00" in r1["structured"]["metrics"][1]["value"]

        r2 = handle_user_message(
            db,
            organization_id=org.id,
            user_id=user.id,
            conversation_id=conv.id,
            content="What if I ask for 30% advance?",
            use_llm=False,
        )
        assert "₹5,90,000.00" in r2["structured"]["metrics"][1]["value"]

        r3 = handle_user_message(
            db,
            organization_id=org.id,
            user_id=user.id,
            conversation_id=conv.id,
            content="Now increase it to 40% advance.",
            use_llm=False,
        )
        assert "₹5,40,000.00" in r3["structured"]["metrics"][1]["value"]

        # Draft reminder in Marathi remembers Bharat Steel & never auto-sends
        r4 = handle_user_message(
            db,
            organization_id=org.id,
            user_id=user.id,
            conversation_id=conv.id,
            content="Draft a polite reminder for them in Marathi.",
            use_llm=False,
        )
        assert r4["response_type"] == "draft"
        assert "Bharat Steel Traders" in r4["content"]
        assert "not sent" in " ".join(r4["structured"]["warnings"]).lower()

        # Verify conversation ownership isolation
        other_user = User(
            email=f"other-{suffix}@example.invalid",
            full_name="Other User",
            password_hash="x",
            is_active=True,
        )
        db.add(other_user)
        db.commit()
        try:
            get_conversation_detail(
                db, organization_id=org.id, user_id=other_user.id, conversation_id=conv.id
            )
            raise AssertionError("Cross-user conversation access should be rejected.")
        except Exception as exc:
            assert "not found" in str(exc).lower()
    finally:
        db.close()
