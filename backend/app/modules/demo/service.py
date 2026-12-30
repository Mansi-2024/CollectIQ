"""Isolated synthetic hackathon demonstration workspace generator.

Company: Sahyadri Precision Components (Pune, Maharashtra — Auto Components)
Currency: INR | Timezone: Asia/Kolkata | Window: Trailing 12 months from today

STRICT SAFETY INVARIANTS:
- NEVER populates real business organizations with dummy data.
- Always creates/resets an isolated organization flagged `is_demo=True`,
  bound explicitly to `demo_owner_user_id`.
- Uses fixed-precision `Decimal` arithmetic exclusively (zero float money drift).
- All dashboard values are computed dynamically from real database ledger rows.
- External communications and Razorpay payment links are hard-blocked for demo orgs.
- Flagship Apex Auto Components conversation stays `not_analyzed` for fresh live AgentIQ demo.
- Never fabricates ML predictions, AI extractions, or external integration responses.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.agent.orchestrator import compute_payload_hash
from app.core.exceptions import CollectIQError
from app.models.agent_recovery import (
    AgentRun,
    AgentToolCall,
    ApprovalRequest,
    CollectionPolicy,
    CollectionTask,
    CommunicationConsent,
    Conversation,
    ConversationMessage,
    Dispute,
    MerchantPaymentConfig,
    OutboundMessage,
    PaymentCommitment,
    PaymentLink,
    SimulatedPaymentAttempt,
    WebhookEvent,
)
from app.models.enums import (
    AllocationStatus,
    InvoiceStatus,
    MembershipRole,
    PaymentMode,
    PaymentStatus,
)
from app.models.intelligence import (
    CashflowObligation,
    CustomerExternalIdentifier,
    CustomerPaymentProfile,
    ForecastRun,
    ImportRowError,
    ModelVersion,
    RiskPrediction,
)
from app.models.operations import AuditLog, ImportJob
from app.models.receivables import CreditNote, Customer, Invoice, Payment, PaymentAllocation
from app.models.tenancy import Membership, Organization, User
from app.modules.cashiq.service import compute_cashflow_forecast
from app.modules.customeriq.service import compute_and_upsert_profile, list_drift_alerts
from app.modules.predictiq.service import ensure_model_and_scores_for_org
from app.modules.receivables.money import ZERO, business_today, to_money
from app.modules.receivables.service import get_receivables_overview
from app.services.audit import record_audit_log

DEMO_KEY = "sahyadri-precision-v1"
DEMO_ORG_NAME = "Sahyadri Precision Components"
DEMO_ORG_LEGAL_NAME = "Sahyadri Precision Components Pvt Ltd (SYNTHETIC DEMO)"
DEMO_ORG_GSTIN = "27AABCS0000A1Z5"  # Clearly synthetic reserved Pune/Maharashtra GSTIN
DEMO_AVAILABLE_CASH = Decimal("320000.00")
DEMO_SALARY_OBLIGATION = Decimal("500000.00")
DEMO_TARGET_OUTSTANDING = Decimal("1850000.00")
DEMO_TARGET_OVERDUE = Decimal("780000.00")
DEMO_SEED = 20261229

REPO_ROOT = Path(__file__).resolve().parents[4]
DEMO_FILES_DIR = REPO_ROOT / "datasets" / "demo"

DOWNLOADABLE_DEMO_FILES: list[dict[str, str]] = [
    {
        "filename": "Tally_Invoices_Demo.csv",
        "label": "TallyPrime Invoices (Live Import)",
        "category": "tally",
        "media_type": "text/csv",
        "description": "6 fresh non-duplicate sales vouchers formatted for TallyPrime import.",
    },
    {
        "filename": "Zoho_Invoices_Demo.xlsx",
        "label": "Zoho Books Invoices (XLSX)",
        "category": "zoho",
        "media_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "description": "6 fresh Zoho Books Excel invoices for live Smart Data Hub demo.",
    },
    {
        "filename": "Customer_Payments_Demo.csv",
        "label": "Customer Payments Import",
        "category": "payments",
        "media_type": "text/csv",
        "description": "Sample NEFT/UPI/RTGS customer payment receipts matching demo buyers.",
    },
    {
        "filename": "Bank_Statement_Demo.csv",
        "label": "Bank Statement Reconciliation",
        "category": "reconciliation",
        "media_type": "text/csv",
        "description": (
            "Deposit & withdrawal rows covering exact match, partial match, duplicate UTR, "
            "and salary debit."
        ),
    },
    {
        "filename": "WhatsApp_Conversation_Demo.txt",
        "label": "WhatsApp Export (Hinglish/Hindi/EN)",
        "category": "agentiq",
        "media_type": "text/plain",
        "description": "Multi-intent Android WhatsApp export ready for AgentIQ analysis.",
    },
]

# 50 fictional Indian B2B buyers — Apex Auto Components is always index 0
CUSTOMER_SPECS: list[tuple[str, str, str, int]] = [
    # Flagship & key overdue/dispute/deteriorating buyers (0..15)
    ("Apex Auto Components", "deteriorating", "27", 30),
    ("Bharat Steel Traders", "deteriorating", "27", 30),
    ("Deccan Precision Gears", "chronic_late", "27", 30),
    ("Kalyani Forgings Pune", "partial_payer", "27", 30),
    ("Sahyadri Castings LLP", "chronic_late", "27", 45),
    ("Pimpri Tooling Works", "chronic_late", "27", 30),
    ("Chakan Fasteners Co", "partial_payer", "27", 30),
    ("Bhosari Metal Fab", "deteriorating", "27", 30),
    ("Talegaon Stampings", "occasional_late", "27", 30),
    ("Hinjewadi Electro Controls", "chronic_late", "27", 45),
    ("Aurangabad Bearings", "occasional_late", "27", 30),
    ("Nashik Auto Springs", "chronic_late", "27", 60),
    ("Kolhapur Foundry Pvt Ltd", "occasional_late", "27", 30),
    ("Satara Hydraulics", "occasional_late", "27", 30),
    ("Solapur Industrial Valves", "occasional_late", "27", 45),
    ("Sangli Rubber Seals", "chronic_late", "27", 30),
    # Consistently early (16..22)
    ("Narmada Packaging LLP", "early", "24", 15),
    ("Vardhman Alloy Craft", "early", "24", 30),
    ("Surya Precision Dies", "early", "29", 30),
    ("Indus Torque Systems", "early", "27", 15),
    ("Pragati CNC Machining", "early", "27", 30),
    ("Navkar Wire Harnesses", "early", "24", 30),
    ("Kaveri Motors Spares", "early", "33", 15),
    # Reliable on-time (23..33)
    ("Shree Ganesh Auto Parts", "reliable", "27", 30),
    ("Godavari Press Components", "reliable", "27", 30),
    ("Vindhya Shaft Engineering", "reliable", "23", 30),
    ("Aravalli Brake Linings", "reliable", "08", 30),
    ("Konkan Coatings Co", "reliable", "27", 45),
    ("Maratha Axle Works", "reliable", "27", 30),
    ("Vidarbha Gear Housings", "reliable", "27", 30),
    ("Triveni Sheet Metals", "reliable", "09", 45),
    ("Panchsheel Clutch Plates", "reliable", "27", 30),
    ("Malwa Piston Rings", "reliable", "23", 30),
    ("Belgaum Die Castings", "reliable", "29", 30),
    # Occasional late & deteriorating & partial (34..44)
    ("Udyog Bhavan Distributors", "occasional_late", "27", 45),
    ("Satpura Thermal Parts", "occasional_late", "23", 30),
    ("Chambal Filter Supplies", "deteriorating", "08", 30),
    ("Maval Auto Electricals", "deteriorating", "27", 30),
    ("Ranjangaon Polymer Works", "partial_payer", "27", 45),
    ("Shirwal Machined Parts", "partial_payer", "27", 30),
    ("Baramati Tractor Spares", "partial_payer", "27", 30),
    ("Karad Turned Components", "partial_payer", "27", 45),
    ("Jalgaon Bearing House", "chronic_late", "27", 60),
    ("Ahmednagar Auto Craft", "occasional_late", "27", 30),
    ("Thane Precision Bolts", "reliable", "27", 30),
    # New customers with insufficient payment history (45..49 -> < 3 settled invoices)
    ("Alibaug EV Modules", "cold_start", "27", 45),
    ("Nagpur Metro Fittings", "cold_start", "27", 30),
    ("Surat Micro Assemblies", "cold_start", "24", 45),
    ("Coimbatore Valve Dynamics", "cold_start", "33", 30),
    ("Hosur Mobility Parts", "cold_start", "33", 45),
]

# 16 open overdue invoices summing strictly to ₹7,80,000.00
# (customer_idx, inv_suffix, dpd, outstanding_inr, prior_partial_inr, note)
OVERDUE_OPEN_SPECS: list[tuple[int, str, int, Decimal, Decimal, str]] = [
    (
        0,
        "461",
        18,
        Decimal("150000.00"),
        Decimal("0.00"),
        "Flagship demo invoice — Apex Auto Components (18d overdue, Hinglish reply pending AI).",
    ),
    (1, "462", 26, Decimal("85000.00"), Decimal("0.00"), "High-value overdue; broken promise."),
    (2, "463", 42, Decimal("72000.00"), Decimal("0.00"), "Open quantity mismatch dispute."),
    (3, "464", 12, Decimal("60000.00"), Decimal("35000.00"), "Partial payment received; disputed."),
    (4, "465", 68, Decimal("58000.00"), Decimal("0.00"), "Open damaged goods dispute."),
    (5, "466", 96, Decimal("52000.00"), Decimal("0.00"), "90+ bucket; broken promise."),
    (6, "467", 15, Decimal("48000.00"), Decimal("40000.00"), "Partial payment; active promise."),
    (7, "468", 34, Decimal("44000.00"), Decimal("0.00"), "WhatsApp opted-out customer."),
    (8, "469", 21, Decimal("38000.00"), Decimal("0.00"), "Open quality issue dispute."),
    (9, "470", 51, Decimal("32000.00"), Decimal("0.00"), "Chronic late buyer; broken promise."),
    (10, "471", 10, Decimal("29000.00"), Decimal("0.00"), "Open GST mismatch dispute."),
    (11, "472", 74, Decimal("26000.00"), Decimal("0.00"), "Chronic late; 61-90 bucket."),
    (12, "473", 29, Decimal("24000.00"), Decimal("0.00"), "Missing delivery documents dispute."),
    (13, "474", 8, Decimal("22000.00"), Decimal("0.00"), "Occasional late reminder due."),
    (14, "475", 47, Decimal("21000.00"), Decimal("0.00"), "Already-paid claim awaiting UTR."),
    (15, "476", 102, Decimal("19000.00"), Decimal("0.00"), "90+ overdue recovery review."),
]

# 24 open current (not yet due) invoices summing strictly to ₹10,70,000.00
# (customer_idx, inv_suffix, days_until_due, outstanding_inr, prior_partial_inr)
CURRENT_OPEN_SPECS: list[tuple[int, str, int, Decimal, Decimal]] = [
    (16, "477", 5, Decimal("75000.00"), Decimal("0.00")),
    (17, "478", 8, Decimal("68000.00"), Decimal("0.00")),
    (18, "479", 11, Decimal("64000.00"), Decimal("0.00")),
    (19, "480", 14, Decimal("60000.00"), Decimal("20000.00")),
    (20, "481", 16, Decimal("58000.00"), Decimal("0.00")),
    (23, "482", 18, Decimal("55000.00"), Decimal("0.00")),
    (24, "483", 20, Decimal("52000.00"), Decimal("0.00")),
    (25, "484", 22, Decimal("50000.00"), Decimal("0.00")),
    (26, "485", 24, Decimal("48000.00"), Decimal("0.00")),
    (27, "486", 26, Decimal("46000.00"), Decimal("0.00")),
    (28, "487", 28, Decimal("45000.00"), Decimal("0.00")),
    (36, "488", 30, Decimal("44000.00"), Decimal("0.00")),
    (37, "489", 32, Decimal("42000.00"), Decimal("0.00")),
    (38, "490", 35, Decimal("40000.00"), Decimal("25000.00")),
    (39, "491", 37, Decimal("39000.00"), Decimal("0.00")),
    (40, "492", 39, Decimal("38000.00"), Decimal("0.00")),
    (41, "493", 41, Decimal("36000.00"), Decimal("0.00")),
    (42, "494", 44, Decimal("35000.00"), Decimal("0.00")),
    (43, "495", 47, Decimal("34000.00"), Decimal("0.00")),
    (45, "496", 12, Decimal("32000.00"), Decimal("0.00")),  # Cold-start #1
    (46, "497", 19, Decimal("30000.00"), Decimal("0.00")),  # Cold-start #2
    (47, "498", 25, Decimal("28000.00"), Decimal("0.00")),  # Cold-start #3
    (48, "499", 33, Decimal("26000.00"), Decimal("0.00")),  # Cold-start #4
    (49, "500", 40, Decimal("25000.00"), Decimal("0.00")),  # Cold-start #5
]

assert sum(s[3] for s in OVERDUE_OPEN_SPECS) == DEMO_TARGET_OVERDUE
assert sum(s[3] for s in CURRENT_OPEN_SPECS) == (DEMO_TARGET_OUTSTANDING - DEMO_TARGET_OVERDUE)

CONVERSATION_TEMPLATES: list[tuple[str, str, str]] = [
    ("whatsapp_import", "Accounts", "Payment scheduled for next Tuesday via NEFT."),
    (
        "whatsapp_import",
        "Purchase Desk",
        "Bhaiya is hafte cash flow tight hai, 25k Friday tak transfer kar denge.",
    ),
    (
        "email",
        "Finance Team",
        "Please share revised GST invoice copy with updated HSN code.",
    ),
    (
        "whatsapp_import",
        "Owner",
        "सोमवार को बकाया राशि का भुगतान NEFT से कर दिया जाएगा।",
    ),
    (
        "whatsapp_import",
        "Accounts",
        "Already transferred yesterday, UTR will be shared by evening.",
    ),
    (
        "whatsapp_import",
        "Stores Manager",
        "2 cartons short received in last dispatch, kindly check DC.",
    ),
    (
        "email",
        "AP Team",
        "TDS @ 2% deducted under 194C, net balance released via RTGS.",
    ),
    (
        "whatsapp_import",
        "Director",
        "Month end tak poora pending balance clear ho jayega.",
    ),
    (
        "whatsapp_import",
        "Accounts",
        "Please send UPI/payment link for faster clearance.",
    ),
    (
        "email",
        "Billing Desk",
        "Rate difference noticed on item code SPC-402; holding payment pending credit note.",
    ),
]


def _make_synthetic_gstin(rng: random.Random, state_code: str, idx: int) -> str:
    letters = "".join(rng.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ", k=5))
    digits = f"{1000 + (idx * 73) % 8999:04d}"
    return f"{state_code}{letters}{digits}A1Z{rng.choice('123456789')}"


def _split_gst(
    total: Decimal, same_state: bool
) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal]:
    """Compute GST 18% breakdown strictly in Decimal so subtotal + tax == total."""
    subtotal = (total / Decimal("1.18")).quantize(Decimal("0.01"))
    tax = total - subtotal
    if same_state:
        cgst = (tax / Decimal("2")).quantize(Decimal("0.01"))
        sgst = tax - cgst
        return subtotal, cgst, sgst, ZERO, tax
    return subtotal, ZERO, ZERO, tax, tax


def find_user_demo_org(db: Session, user_id: UUID) -> Organization | None:
    """Return the authorized user's isolated Sahyadri demo organization if it exists."""
    return db.execute(
        select(Organization)
        .join(Membership, Membership.organization_id == Organization.id)
        .where(
            Organization.is_demo.is_(True),
            Organization.demo_key == DEMO_KEY,
            Organization.demo_owner_user_id == user_id,
            Organization.is_active.is_(True),
            Membership.user_id == user_id,
            Membership.is_active.is_(True),
        )
        .order_by(Organization.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def _delete_demo_org_data_atomic(db: Session, org_id: UUID) -> None:
    """Delete ONLY rows scoped to the verified synthetic demo organization_id."""
    org_check = db.execute(
        select(Organization.id, Organization.is_demo).where(Organization.id == org_id)
    ).first()
    if org_check is None or not org_check[1]:
        raise CollectIQError(
            "Refusing to delete non-demo organization records.",
            code="DEMO_RESET_FORBIDDEN",
            status_code=403,
        )

    from app.models.collection_planner import (
        CollectionGoal,
        CollectionGoalAllocation,
        CollectionPlan,
        CollectionPlanItem,
        CollectionPlanRevision,
    )
    from app.models.dispute_resolution import (
        DisputeCommunication,
        DisputeEvent,
        DisputeEvidence,
        DisputeLineAllocation,
        DisputeResolutionProposal,
        InvoiceLineItem,
    )
    from app.models.phase_e import (
        AssistantActionProposal,
        AssistantConversation,
        AssistantMessage,
        AssistantToolExecution,
        OrderAssessment,
    )

    models_to_delete: list[Any] = [
        AssistantToolExecution,
        AssistantActionProposal,
        AssistantMessage,
        AssistantConversation,
        OrderAssessment,
        DisputeCommunication,
        DisputeResolutionProposal,
        DisputeEvent,
        DisputeEvidence,
        DisputeLineAllocation,
        InvoiceLineItem,
        CollectionPlanRevision,
        CollectionGoalAllocation,
        CollectionPlanItem,
        CollectionPlan,
        CollectionGoal,
        AgentToolCall,
        AgentRun,
        WebhookEvent,
        SimulatedPaymentAttempt,
        PaymentLink,
        MerchantPaymentConfig,
        OutboundMessage,
        CommunicationConsent,
        ApprovalRequest,
        CollectionPolicy,
        CollectionTask,
        Dispute,
        PaymentCommitment,
        ConversationMessage,
        Conversation,
        ForecastRun,
        CashflowObligation,
        CustomerPaymentProfile,
        RiskPrediction,
        ModelVersion,
        CustomerExternalIdentifier,
        ImportRowError,
        ImportJob,
        AuditLog,
        PaymentAllocation,
        Payment,
        CreditNote,
        Invoice,
        Customer,
        Membership,
    ]
    for model in models_to_delete:
        db.execute(delete(model).where(model.organization_id == org_id))
    db.execute(
        delete(Organization).where(Organization.id == org_id, Organization.is_demo.is_(True))
    )


def _draw_delay(rng: random.Random, archetype: str, *, is_recent: bool, inv_idx: int) -> int:
    if archetype == "early":
        return int(round(rng.uniform(-9, -2)))
    if archetype == "reliable":
        return int(round(rng.uniform(-2, 2)))
    if archetype == "occasional_late":
        return (
            int(round(rng.uniform(4, 16))) if inv_idx % 3 == 0 else int(round(rng.uniform(-1, 3)))
        )
    if archetype == "chronic_late":
        return int(round(rng.uniform(16, 42)))
    if archetype == "deteriorating":
        return int(round(rng.uniform(16, 28))) if is_recent else int(round(rng.uniform(-2, 2)))
    if archetype == "partial_payer":
        return int(round(rng.uniform(6, 20)))
    return int(round(rng.uniform(0, 6)))


def _build_demo_workspace_records(
    db: Session,
    *,
    owner_user: User,
    request_id: str | None = None,
) -> tuple[Organization, dict[str, Any]]:
    """Create Sahyadri Precision Components and all synthetic data inside ONE transaction."""
    rng = random.Random(DEMO_SEED)
    today = business_today("Asia/Kolkata")
    fy_prefix = f"SPC-{today.year}"

    org = Organization(
        name=DEMO_ORG_NAME,
        legal_name=DEMO_ORG_LEGAL_NAME,
        gstin=DEMO_ORG_GSTIN,
        default_currency="INR",
        timezone="Asia/Kolkata",
        default_credit_terms_days=30,
        is_active=True,
        is_demo=True,
        demo_key=DEMO_KEY,
        demo_owner_user_id=owner_user.id,
        available_cash=DEMO_AVAILABLE_CASH,
    )
    db.add(org)
    db.flush()

    db.add(
        Membership(
            organization_id=org.id,
            user_id=owner_user.id,
            role=MembershipRole.OWNER.value,
            is_active=True,
        )
    )
    db.add(
        CollectionPolicy(
            organization_id=org.id,
            preferred_channel="email",
            reminder_tone="polite",
            max_reminders_per_week=2,
            quiet_hours_start="19:00",
            quiet_hours_end="09:00",
            auto_pause_on_dispute=True,
            require_approval_for_all_actions=True,
            default_link_expiry_hours=168,
        )
    )
    db.flush()

    # 1. Seed 50 fictional Indian B2B customers
    customers: list[Customer] = []
    for idx, (display_name, archetype, state_code, terms) in enumerate(CUSTOMER_SPECS):
        slug = "".join(ch for ch in display_name.lower() if ch.isalnum())[:14]
        cust = Customer(
            organization_id=org.id,
            display_name=display_name,
            legal_name=f"{display_name} (Synthetic Demo Buyer)",
            gstin=_make_synthetic_gstin(rng, state_code, idx + 101),
            email=f"accounts.{slug}.{idx + 1}@example.com",
            phone_e164=f"+9190000{idx + 10000:05d}",  # Non-contactable synthetic test range
            state_code=state_code,
            credit_terms_days=terms,
            credit_limit=Decimal(rng.choice([300000, 500000, 750000, 1000000, 1500000])),
            notes=f"[SYNTHETIC DEMO] Profile archetype: {archetype.replace('_', ' ')}.",
            is_active=True,
        )
        db.add(cust)
        customers.append(cust)
    db.flush()

    # Explicit consent guardrails: opted-out customer #7 (Bhosari Metal Fab)
    db.add(
        CommunicationConsent(
            organization_id=org.id,
            customer_id=customers[7].id,
            channel="whatsapp",
            purpose="collections",
            status="opted_out",
            source="demo_seed",
            opted_out_at=datetime.now(UTC) - timedelta(days=14),
            reference_note="[SYNTHETIC DEMO] Customer requested pause on WhatsApp reminders.",
        )
    )
    db.add(
        CommunicationConsent(
            organization_id=org.id,
            customer_id=customers[0].id,
            channel="email",
            purpose="collections",
            status="granted",
            source="demo_seed",
            consented_at=datetime.now(UTC) - timedelta(days=180),
        )
    )

    # 2. Seed 460 historical settled invoices over the previous 12 months
    #    (Apex Auto gets 8 settled bills showing clear deteriorating trend!)
    inv_counter = 1
    payment_counter = 1
    hist_inv_refs: dict[int, list[Invoice]] = {i: [] for i in range(len(customers))}
    payment_modes = [
        PaymentMode.NEFT.value,
        PaymentMode.RTGS.value,
        PaymentMode.UPI.value,
        PaymentMode.IMPS.value,
        PaymentMode.CHEQUE.value,
    ]

    # Distribution across 50 customers totaling EXACTLY 460 settled invoices
    # Apex (0): 8 settled, Cold-start (45..49): 1 settled each (5), remaining 44 customers share 447
    hist_counts: list[int] = [0] * len(customers)
    hist_counts[0] = 8
    for cs in range(45, 50):
        hist_counts[cs] = 1
    remaining_slots = 460 - sum(hist_counts)  # 447 across 44 customers -> 10 each + 7 extras
    for idx in range(1, 45):
        hist_counts[idx] = remaining_slots // 44 + (1 if idx <= (remaining_slots % 44) else 0)
    assert sum(hist_counts) == 460

    for c_idx, count in enumerate(hist_counts):
        cust = customers[c_idx]
        _, archetype, state_code, terms = CUSTOMER_SPECS[c_idx]
        same_state = state_code == "27"

        for j in range(count):
            inv_num = f"{fy_prefix}-{inv_counter:04d}"
            inv_counter += 1

            # Spread invoice dates over previous 12 months ensuring settlement <= today - 1d
            if c_idx == 0:
                apex_delays = [-2, 0, 1, -1, 2, 16, 21, 27]
                inv_date = today - timedelta(days=340 - j * 36)
                due_date = inv_date + timedelta(days=terms)
                delay = apex_delays[j]
                total = to_money(Decimal(rng.choice([72000, 88000, 96000, 110000, 125000, 134000])))
            elif archetype == "cold_start":
                inv_date = today - timedelta(days=65)
                due_date = inv_date + timedelta(days=terms)
                delay = 2
                total = to_money(Decimal(rng.choice([24000, 32000, 41000])))
            else:
                span = max(30, 355 - terms - 42)
                inv_date = today - timedelta(days=355 - int((span / max(1, count)) * j))
                due_date = inv_date + timedelta(days=terms)
                is_recent = j >= max(1, count - 3)
                delay = _draw_delay(rng, archetype, is_recent=is_recent, inv_idx=j)
                total = to_money(Decimal(rng.randint(22, 185)) * Decimal("1000.00"))

            settle_date = min(
                today - timedelta(days=1),
                max(inv_date + timedelta(days=1), due_date + timedelta(days=delay)),
            )
            subtotal, cgst, sgst, igst, tax = _split_gst(total, same_state)

            inv = Invoice(
                organization_id=org.id,
                customer_id=cust.id,
                invoice_number=inv_num,
                invoice_date=inv_date,
                due_date=due_date,
                currency="INR",
                subtotal_amount=subtotal,
                cgst_amount=cgst,
                sgst_amount=sgst,
                igst_amount=igst,
                tax_amount=tax,
                total_amount=total,
                credit_notes_amount=ZERO,
                tds_deducted_amount=ZERO,
                paid_amount=total,
                outstanding_amount=ZERO,
                status=InvoiceStatus.PAID.value,
                source="demo_seed",
                notes="",
                created_by_user_id=owner_user.id,
            )
            db.add(inv)
            db.flush()
            hist_inv_refs[c_idx].append(inv)

            # Split ~15% of historical settlements into 2 partial payment tranches
            do_split = (
                archetype == "partial_payer" and j % 2 == 0 and (settle_date - inv_date).days >= 8
            )
            if do_split:
                part1 = (total * Decimal("0.45")).quantize(Decimal("0.01"))
                part2 = total - part1
                tranches = [
                    (part1, max(inv_date + timedelta(days=1), settle_date - timedelta(days=6))),
                    (part2, settle_date),
                ]
            else:
                tranches = [(total, settle_date)]

            for amt, p_date in tranches:
                utr = f"UTR-DEMO-{today.year}{payment_counter:05d}"
                payment_counter += 1
                pay = Payment(
                    organization_id=org.id,
                    customer_id=cust.id,
                    payment_date=p_date,
                    amount=amt,
                    allocated_amount=amt,
                    unallocated_amount=ZERO,
                    currency="INR",
                    payment_mode=payment_modes[payment_counter % len(payment_modes)],
                    reference_number=utr,
                    status=PaymentStatus.RECORDED.value,
                    idempotency_key=f"demo:{DEMO_KEY}:{utr}",
                    notes="",
                    recorded_by_user_id=owner_user.id,
                )
                db.add(pay)
                db.flush()
                db.add(
                    PaymentAllocation(
                        organization_id=org.id,
                        payment_id=pay.id,
                        invoice_id=inv.id,
                        allocated_amount=amt,
                        status=AllocationStatus.ACTIVE.value,
                        allocated_by_user_id=owner_user.id,
                    )
                )

    # 3. Seed 16 open OVERDUE invoices summing strictly to ₹7,80,000.00
    open_overdue_invoices: dict[int, Invoice] = {}
    for c_idx, suffix, dpd, outstanding, partial_paid, note in OVERDUE_OPEN_SPECS:
        cust = customers[c_idx]
        same_state = CUSTOMER_SPECS[c_idx][2] == "27"
        due_date = today - timedelta(days=dpd)
        inv_date = due_date - timedelta(days=cust.credit_terms_days)
        total = outstanding + partial_paid
        subtotal, cgst, sgst, igst, tax = _split_gst(total, same_state)

        status_val = (
            InvoiceStatus.PARTIALLY_PAID.value
            if partial_paid > ZERO
            else InvoiceStatus.OVERDUE.value
        )
        inv = Invoice(
            organization_id=org.id,
            customer_id=cust.id,
            invoice_number=f"{fy_prefix}-0{suffix}",
            invoice_date=inv_date,
            due_date=due_date,
            currency="INR",
            subtotal_amount=subtotal,
            cgst_amount=cgst,
            sgst_amount=sgst,
            igst_amount=igst,
            tax_amount=tax,
            total_amount=total,
            credit_notes_amount=ZERO,
            tds_deducted_amount=ZERO,
            paid_amount=partial_paid,
            outstanding_amount=outstanding,
            status=status_val,
            source="demo_seed",
            notes=f"[SYNTHETIC DEMO] {note}",
            created_by_user_id=owner_user.id,
        )
        db.add(inv)
        db.flush()
        open_overdue_invoices[c_idx] = inv

        if partial_paid > ZERO:
            utr = f"UTR-DEMO-PART-{suffix}"
            payment_counter += 1
            pay = Payment(
                organization_id=org.id,
                customer_id=cust.id,
                payment_date=max(inv_date + timedelta(days=5), today - timedelta(days=6)),
                amount=partial_paid,
                allocated_amount=partial_paid,
                unallocated_amount=ZERO,
                currency="INR",
                payment_mode=PaymentMode.UPI.value,
                reference_number=utr,
                status=PaymentStatus.RECORDED.value,
                idempotency_key=f"demo:{DEMO_KEY}:{utr}",
                notes="[SYNTHETIC DEMO] Partial payment on overdue bill.",
                recorded_by_user_id=owner_user.id,
            )
            db.add(pay)
            db.flush()
            db.add(
                PaymentAllocation(
                    organization_id=org.id,
                    payment_id=pay.id,
                    invoice_id=inv.id,
                    allocated_amount=partial_paid,
                    status=AllocationStatus.ACTIVE.value,
                    allocated_by_user_id=owner_user.id,
                )
            )

    # 4. Seed 24 open CURRENT invoices summing strictly to ₹10,70,000.00
    open_current_invoices: list[Invoice] = []
    for c_idx, suffix, days_until_due, outstanding, partial_paid in CURRENT_OPEN_SPECS:
        cust = customers[c_idx]
        same_state = CUSTOMER_SPECS[c_idx][2] == "27"
        due_date = today + timedelta(days=days_until_due)
        inv_date = min(today - timedelta(days=2), due_date - timedelta(days=cust.credit_terms_days))
        total = outstanding + partial_paid
        subtotal, cgst, sgst, igst, tax = _split_gst(total, same_state)

        status_val = (
            InvoiceStatus.PARTIALLY_PAID.value
            if partial_paid > ZERO
            else InvoiceStatus.ISSUED.value
        )
        inv = Invoice(
            organization_id=org.id,
            customer_id=cust.id,
            invoice_number=f"{fy_prefix}-0{suffix}",
            invoice_date=inv_date,
            due_date=due_date,
            currency="INR",
            subtotal_amount=subtotal,
            cgst_amount=cgst,
            sgst_amount=sgst,
            igst_amount=igst,
            tax_amount=tax,
            total_amount=total,
            credit_notes_amount=ZERO,
            tds_deducted_amount=ZERO,
            paid_amount=partial_paid,
            outstanding_amount=outstanding,
            status=status_val,
            source="demo_seed",
            notes="[SYNTHETIC DEMO] Open invoice within credit terms.",
            created_by_user_id=owner_user.id,
        )
        db.add(inv)
        db.flush()
        open_current_invoices.append(inv)

        if partial_paid > ZERO:
            utr = f"UTR-DEMO-PART-{suffix}"
            payment_counter += 1
            pay = Payment(
                organization_id=org.id,
                customer_id=cust.id,
                payment_date=today - timedelta(days=1),
                amount=partial_paid,
                allocated_amount=partial_paid,
                unallocated_amount=ZERO,
                currency="INR",
                payment_mode=PaymentMode.NEFT.value,
                reference_number=utr,
                status=PaymentStatus.RECORDED.value,
                idempotency_key=f"demo:{DEMO_KEY}:{utr}",
                notes="[SYNTHETIC DEMO] Advance partial payment on current invoice.",
                recorded_by_user_id=owner_user.id,
            )
            db.add(pay)
            db.flush()
            db.add(
                PaymentAllocation(
                    organization_id=org.id,
                    payment_id=pay.id,
                    invoice_id=inv.id,
                    allocated_amount=partial_paid,
                    status=AllocationStatus.ACTIVE.value,
                    allocated_by_user_id=owner_user.id,
                )
            )

    # 5. Seed 15 upcoming business obligations (incl. ₹5,00,000 salary + rent/elec/tax/supplier)
    obligation_specs: list[tuple[str, str, str, int, str]] = [
        ("Monthly Factory & Staff Salaries", "salaries", "500000.00", 7, "monthly"),
        ("Chakan Industrial Shed Rent", "rent", "115000.00", 10, "monthly"),
        ("MSEDCL Industrial Electricity Bill", "electricity", "68000.00", 14, "monthly"),
        ("GST Output Liability (GSTR-3B)", "tax", "145000.00", 19, "monthly"),
        ("Special Alloy Steel Supplier", "supplier", "240000.00", 21, "one_time"),
        ("TDS Remittance (194C/194J)", "tax", "38000.00", 6, "monthly"),
        ("Machinery Term Loan EMI", "loan_emi", "92000.00", 26, "monthly"),
        ("Die Casting Vendor Payable", "supplier", "165000.00", 31, "one_time"),
        ("Corrugated Packaging Supplier", "supplier", "48000.00", 36, "monthly"),
        ("Freight & Logistics Partner", "supplier", "54000.00", 40, "monthly"),
        ("Next Month Factory Salaries", "salaries", "500000.00", 38, "monthly"),
        ("Next Month Industrial Rent", "rent", "115000.00", 41, "monthly"),
        ("CNC Coolant & Tooling Vendor", "supplier", "62000.00", 52, "one_time"),
        ("Advance Income Tax Installment", "tax", "125000.00", 64, "quarterly"),
        ("Insurance & Factory Maintenance", "other", "44000.00", 70, "quarterly"),
    ]
    for name, cat, amt_str, day_offset, recurrence in obligation_specs:
        db.add(
            CashflowObligation(
                organization_id=org.id,
                name=name,
                category=cat,
                amount=Decimal(amt_str),
                currency="INR",
                due_date=today + timedelta(days=day_offset),
                recurrence=recurrence,
                status="planned",
                notes="",
                created_by_user_id=owner_user.id,
            )
        )

    # 6. Seed 40 customer conversations (Apex Auto stays `not_analyzed` for live AI!)
    apex_conv = Conversation(
        organization_id=org.id,
        customer_id=customers[0].id,
        channel="whatsapp_import",
        title="Apex Auto Components — Overdue Invoice Follow-up",
        created_by_user_id=owner_user.id,
    )
    db.add(apex_conv)
    db.flush()
    db.add(
        ConversationMessage(
            organization_id=org.id,
            conversation_id=apex_conv.id,
            direction="inbound",
            sender_name="Vikram Kulkarni (Apex Auto)",
            raw_text="Bhai 50k Friday tak transfer kar dunga, thoda quantity issue hai bill me.",
            message_timestamp=datetime.now(UTC) - timedelta(hours=5),
            language=None,
            ai_analysis_status="not_analyzed",
            ai_provider=None,
            ai_model=None,
            extraction_json=None,
        )
    )

    for conv_idx in range(1, 40):
        cust = customers[conv_idx % len(customers)]
        ch, sender, text = CONVERSATION_TEMPLATES[conv_idx % len(CONVERSATION_TEMPLATES)]
        inv_ref = open_overdue_invoices.get(conv_idx % len(customers))
        conv = Conversation(
            organization_id=org.id,
            customer_id=cust.id,
            channel=ch,
            title=f"{cust.display_name} — Follow-up #{conv_idx + 1}",
            created_by_user_id=owner_user.id,
        )
        db.add(conv)
        db.flush()
        body = f"{text} (Ref: {inv_ref.invoice_number})" if inv_ref else text
        db.add(
            ConversationMessage(
                organization_id=org.id,
                conversation_id=conv.id,
                direction="inbound",
                sender_name=f"{sender} ({cust.display_name})",
                raw_text=body,
                message_timestamp=datetime.now(UTC)
                - timedelta(days=conv_idx % 15, hours=conv_idx % 8),
                ai_analysis_status="not_analyzed",
            )
        )

    # 7. Seed 12 disputes (open blocking disputes pause reminders on their SPECIFIC invoices only!)
    dispute_specs: list[tuple[int, str, str, str, str, bool]] = [
        (
            2,
            "quantity_mismatch",
            "Short supply of 18 machined shafts reported at GRN.",
            "high",
            "open",
            True,
        ),
        (
            3,
            "pricing_mismatch",
            "Unit rate mismatch against revised PO annexure.",
            "high",
            "open",
            True,
        ),
        (
            4,
            "damaged_goods",
            "Moisture damage observed on 2 wooden pallets.",
            "high",
            "under_investigation",
            True,
        ),
        (
            8,
            "quality_issue",
            "Surface finish tolerance flagged by QC team.",
            "medium",
            "open",
            True,
        ),
        (
            10,
            "gst_mismatch",
            "HSN code mismatch blocking buyer ITC claim.",
            "medium",
            "waiting_for_customer",
            True,
        ),
        (
            12,
            "missing_documents",
            "Signed delivery challan copy requested by AP desk.",
            "medium",
            "open",
            True,
        ),
        (
            14,
            "already_paid_claim",
            "Buyer claims NEFT transferred; UTR verification pending.",
            "high",
            "open",
            True,
        ),
        (
            16,
            "pricing_mismatch",
            "Volume rebate credit note pending confirmation.",
            "low",
            "resolved",
            False,
        ),
        (
            23,
            "missing_documents",
            "e-Way bill copy re-sent to customer warehouse.",
            "low",
            "resolved",
            False,
        ),
        (
            25,
            "quality_issue",
            "Minor burr issue resolved after rework lot.",
            "low",
            "closed",
            False,
        ),
        (
            28,
            "gst_mismatch",
            "Incorrect place-of-supply rectified on credit note.",
            "medium",
            "resolved",
            False,
        ),
        (
            34,
            "quantity_mismatch",
            "2 cartons found later at receiving bay.",
            "low",
            "closed",
            False,
        ),
    ]
    disputed_open_inv_ids: set[UUID] = set()
    for d_idx, (c_idx, cat, desc, prio, d_status, pause) in enumerate(dispute_specs):
        disp_inv: Invoice | None = open_overdue_invoices.get(c_idx) or (
            hist_inv_refs[c_idx][0] if hist_inv_refs[c_idx] else None
        )
        if (
            pause
            and disp_inv is not None
            and disp_inv.id in {i.id for i in open_overdue_invoices.values()}
        ):
            disputed_open_inv_ids.add(disp_inv.id)
        db.add(
            Dispute(
                organization_id=org.id,
                customer_id=customers[c_idx].id,
                invoice_id=disp_inv.id if disp_inv else None,
                category=cat,
                description=f"[SYNTHETIC DEMO] {desc}",
                disputed_amount=(
                    to_money(disp_inv.outstanding_amount * Decimal("0.25"))
                    if disp_inv and disp_inv.outstanding_amount > ZERO
                    else (to_money(disp_inv.total_amount * Decimal("0.15")) if disp_inv else None)
                ),
                priority=prio,
                status=d_status,
                pause_reminders=pause,
                resolution_notes="Closed during historical demo period." if not pause else None,
                resolved_at=(datetime.now(UTC) - timedelta(days=20 + d_idx)) if not pause else None,
                resolved_by_user_id=owner_user.id if not pause else None,
            )
        )

    # 8. Seed 25 payment commitments (kept/fulfilled, partial, broken, confirmed future)
    #    Do NOT pre-populate Apex Auto's AI-extracted commitment (keep live demo fresh).
    commitment_specs: list[tuple[int, int | None, Decimal, int, bool, str, str]] = [
        # Broken promises (past due, unfulfilled)
        (1, 1, Decimal("85000.00"), -8, False, "broken", "Promised RTGS clearance last week."),
        (5, 5, Decimal("52000.00"), -12, False, "broken", "Committed full settlement post audit."),
        (9, 9, Decimal("32000.00"), -5, False, "broken", "Promised IMPS after dispatch receipt."),
        (11, 11, Decimal("26000.00"), -15, False, "broken", "Said cheque would be deposited."),
        (15, 15, Decimal("19000.00"), -22, False, "broken", "Follow-up pending after missed date."),
        # Active / Confirmed future commitments (including partial)
        (
            6,
            6,
            Decimal("25000.00"),
            4,
            True,
            "confirmed",
            "First tranche of ₹25k promised this Friday.",
        ),
        (13, 13, Decimal("22000.00"), 5, False, "confirmed", "Full NEFT scheduled next week."),
        (
            16,
            None,
            Decimal("75000.00"),
            6,
            False,
            "confirmed",
            "Confirmed payment against current bill.",
        ),
        (
            17,
            None,
            Decimal("68000.00"),
            9,
            False,
            "confirmed",
            "Will release via RTGS before due date.",
        ),
        (
            18,
            None,
            Decimal("30000.00"),
            11,
            True,
            "pending",
            "Awaiting MD sign-off for partial release.",
        ),
        (
            23,
            None,
            Decimal("55000.00"),
            14,
            False,
            "confirmed",
            "Scheduled in monthly payment run.",
        ),
        (
            24,
            None,
            Decimal("52000.00"),
            16,
            False,
            "confirmed",
            "Accounts confirmed payment batch.",
        ),
        # Partially fulfilled historical/active
        (
            3,
            3,
            Decimal("60000.00"),
            3,
            True,
            "partially_fulfilled",
            "₹35k received; balance pending QC.",
        ),
        (
            19,
            None,
            Decimal("60000.00"),
            12,
            True,
            "partially_fulfilled",
            "₹20k advance paid; rest next week.",
        ),
        (
            38,
            None,
            Decimal("40000.00"),
            20,
            True,
            "partially_fulfilled",
            "₹25k settled; ₹40k balance due.",
        ),
        # Fulfilled historical commitments (10)
        (16, None, Decimal("45000.00"), -40, False, "fulfilled", "Paid on committed date."),
        (17, None, Decimal("62000.00"), -45, False, "fulfilled", "Cleared via NEFT 2 days early."),
        (23, None, Decimal("80000.00"), -50, False, "fulfilled", "Settled on schedule."),
        (24, None, Decimal("58000.00"), -55, False, "fulfilled", "Paid via RTGS as committed."),
        (25, None, Decimal("42000.00"), -60, False, "fulfilled", "Received on promised date."),
        (26, None, Decimal("91000.00"), -65, False, "fulfilled", "Cleared in full."),
        (27, None, Decimal("37000.00"), -70, False, "fulfilled", "Paid via UPI transfer."),
        (28, None, Decimal("54000.00"), -75, False, "fulfilled", "Settled promptly."),
        (29, None, Decimal("48000.00"), -80, False, "fulfilled", "Honored commitment."),
        (30, None, Decimal("66000.00"), -85, False, "fulfilled", "Cleared on agreed date."),
    ]
    for idx_c, (c_idx, od_key, amt, day_off, is_part, c_status, note) in enumerate(
        commitment_specs
    ):
        comm_inv: Invoice | None = (
            open_overdue_invoices.get(od_key)
            if od_key is not None
            else (
                open_current_invoices[idx_c % len(open_current_invoices)]
                if c_status in {"confirmed", "pending", "partially_fulfilled"}
                else (hist_inv_refs[c_idx][0] if hist_inv_refs[c_idx] else None)
            )
        )
        fulfilled_amt = (
            amt
            if c_status == "fulfilled"
            else (to_money(Decimal("20000.00")) if c_status == "partially_fulfilled" else ZERO)
        )
        db.add(
            PaymentCommitment(
                organization_id=org.id,
                customer_id=customers[c_idx].id,
                invoice_id=comm_inv.id if comm_inv else None,
                promised_amount=amt,
                fulfilled_amount=fulfilled_amt,
                currency="INR",
                expected_payment_date=today + timedelta(days=day_off),
                is_partial=is_part,
                is_conditional=c_status == "partially_fulfilled",
                confirmation_status="confirmed",
                status=c_status,
                supporting_text=f"[SYNTHETIC DEMO] {note}",
                notes="Seeded historical/manual commitment fixture.",
                confirmed_by_user_id=owner_user.id,
            )
        )

    # 9. Seed 30 collection tasks (open + paused on disputed invoices!)
    open_od_list = list(open_overdue_invoices.items())
    for t_idx in range(30):
        if t_idx < len(open_od_list):
            c_idx, inv = open_od_list[t_idx]
        else:
            inv = open_current_invoices[t_idx % len(open_current_invoices)]
            c_idx = customers.index(next(c for c in customers if c.id == inv.customer_id))

        is_disputed_inv = inv.id in disputed_open_inv_ids
        is_opted_out = c_idx == 7
        if is_disputed_inv:
            t_status = "paused"
            p_reason = "Paused due to open blocking invoice dispute"
        elif is_opted_out:
            t_status = "paused"
            p_reason = "Customer opted out of WhatsApp reminders"
        else:
            t_status = "open" if t_idx < 25 else "completed"
            p_reason = None

        db.add(
            CollectionTask(
                organization_id=org.id,
                customer_id=customers[c_idx].id,
                invoice_id=inv.id,
                task_type="follow_up" if not is_disputed_inv else "resolve_invoice_dispute",
                title=f"Follow up on {inv.invoice_number} ({customers[c_idx].display_name})",
                description="[SYNTHETIC DEMO] Scheduled receivables review task.",
                scheduled_for=today + timedelta(days=(t_idx % 7) - 2),
                priority="high" if t_idx < 10 else ("medium" if t_idx < 22 else "low"),
                status=t_status,
                paused_reason=p_reason,
                completion_notes="Completed during demo window."
                if t_status == "completed"
                else None,
            )
        )

    # 10. Seed 15 pending approval requests (clearly marked seeded demo queue — never fake AI!)
    action_types = [
        "draft_customer_message",
        "create_collection_task",
        "draft_customer_message",
        "create_promise_review",
        "draft_customer_message",
    ]
    for a_idx in range(15):
        c_idx, inv = open_od_list[(a_idx + 1) % len(open_od_list)]  # Avoid pre-filling Apex live AI
        if c_idx == 0:
            c_idx, inv = open_od_list[1]
        a_type = action_types[a_idx % len(action_types)]
        cust = customers[c_idx]
        if a_type == "draft_customer_message":
            payload: dict[str, Any] = {
                "channel": "email",
                "subject": f"Payment reminder: {inv.invoice_number}",
                "body": (
                    f"[DEMO DRAFT] Polite reminder for invoice {inv.invoice_number} "
                    f"(₹{inv.outstanding_amount:.2f}) due {inv.due_date.isoformat()}."
                ),
            }
            explanation = f"Review email draft for {cust.display_name} ({inv.invoice_number})."
        elif a_type == "create_collection_task":
            payload = {
                "task_type": "follow_up",
                "title": f"Call AP desk for {inv.invoice_number}",
                "priority": "high",
                "scheduled_for": (today + timedelta(days=1)).isoformat(),
            }
            explanation = f"Schedule follow-up for {cust.display_name}."
        else:
            payload = {
                "promised_amount": f"{to_money(inv.outstanding_amount * Decimal('0.50')):.2f}",
                "expected_payment_date": (today + timedelta(days=5)).isoformat(),
                "is_partial": True,
                "supporting_text": "[SYNTHETIC DEMO] Historical manual promise draft for approval.",
            }
            explanation = f"Review partial payment commitment for {cust.display_name}."

        db.add(
            ApprovalRequest(
                organization_id=org.id,
                requested_by_type="system",
                requested_by_user_id=owner_user.id,
                action_type=a_type,
                customer_id=cust.id,
                invoice_id=inv.id,
                payload_json=payload,
                payload_sha256=compute_payload_hash(payload),
                explanation=explanation,
                ai_rationale=(
                    "Seeded demo approval item awaiting human review "
                    "(no live LLM output fabricated)."
                ),
                risk_level="high" if a_idx < 4 else "medium",
                status="pending",
                expires_at=datetime.now(UTC) + timedelta(hours=168),
            )
        )

    record_audit_log(
        db,
        organization_id=org.id,
        actor_id=owner_user.id,
        action="demo.workspace_seeded",
        entity_type="organization",
        entity_id=org.id,
        request_id=request_id,
        after_summary={
            "demo_key": DEMO_KEY,
            "organization_name": DEMO_ORG_NAME,
            "customers": len(customers),
            "invoices": 500,
            "target_outstanding": f"{DEMO_TARGET_OUTSTANDING:.2f}",
            "target_overdue": f"{DEMO_TARGET_OVERDUE:.2f}",
            "available_cash": f"{DEMO_AVAILABLE_CASH:.2f}",
        },
    )
    db.commit()
    db.refresh(org)

    # 11. Run EXISTING Intelligence Engines honestly (zero fabricated scores!)
    for cust in customers:
        compute_and_upsert_profile(db, organization_id=org.id, customer_id=cust.id)
    drift_alerts = list_drift_alerts(db, organization_id=org.id)

    ensured = ensure_model_and_scores_for_org(
        db,
        organization_id=org.id,
        actor_id=owner_user.id,
        timezone_name=org.timezone,
        score_missing_only=True,
    )
    predictiq_status = str(ensured["status"])
    scored_count = int(ensured["scored_count"])

    # Run CashIQ forecast across scenarios using real ledger + PredictIQ output
    cashiq_expected = compute_cashflow_forecast(
        db,
        organization_id=org.id,
        horizon_weeks=12,
        scenario="expected",
        timezone_name=org.timezone,
    )

    # 12. Ensure optional sample Collection Goal & Phase D dispute timelines/line items
    ensure_demo_sample_scenarios(db, org=org, owner_user=owner_user, request_id=request_id)

    # Compute exact summary strictly from database queries
    summary = collect_demo_summary(
        db,
        organization_id=org.id,
        predictiq_status=predictiq_status,
        scored_count=scored_count,
        drift_alert_count=len(drift_alerts),
        cashiq_forecast_summary={
            "total_expected_inflow": cashiq_expected["total_expected_inflow"],
            "total_upcoming_obligations": cashiq_expected["total_upcoming_obligations"],
            "projected_net_position": cashiq_expected["projected_net_position"],
            "no_double_counting_verified": cashiq_expected["no_double_counting_verified"],
        },
    )
    return org, summary


def ensure_demo_sample_scenarios(
    db: Session,
    *,
    org: Organization,
    owner_user: User,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Idempotently attach Phase B/D sample goals, line items & timelines to a demo org.

    Safe for BOTH newly created and existing Sahyadri demo workspaces:
    - Refuses non-demo organizations strictly.
    - Never duplicates goals, line items, or events.
    - Never overwrites user-created goals, invoices, or payments.
    - Preserves aggregate outstanding/overdue totals identically.
    """
    import logging

    logger = logging.getLogger(__name__)
    if not org.is_demo:
        return {"skipped": "non_demo_org"}

    today = business_today(org.timezone)
    created_goal = False
    enriched_disputes = 0
    seeded_lines = 0

    # A2: Ensure sample payroll Collection Goal linked to existing salary obligation
    try:
        from app.models.collection_planner import CollectionGoal
        from app.modules.planner.service import create_collection_goal

        existing_goal = db.execute(
            select(CollectionGoal.id).where(CollectionGoal.organization_id == org.id).limit(1)
        ).scalar_one_or_none()
        if existing_goal is None:
            salary_obl = db.execute(
                select(CashflowObligation)
                .where(
                    CashflowObligation.organization_id == org.id,
                    CashflowObligation.category == "salaries",
                )
                .order_by(CashflowObligation.due_date.asc())
                .limit(1)
            ).scalar_one_or_none()
            target_amt = salary_obl.amount if salary_obl is not None else DEMO_SALARY_OBLIGATION
            deadline = (
                salary_obl.due_date
                if (salary_obl is not None and salary_obl.due_date >= today)
                else today + timedelta(days=10)
            )
            create_collection_goal(
                db,
                organization_id=org.id,
                actor_id=owner_user.id,
                name="Employee salaries",
                purpose="employee_salaries",
                target_amount=target_amt,
                deadline=deadline,
                opening_cash_source="organization",
                linked_obligation_id=salary_obl.id if salary_obl is not None else None,
                strategy="balanced",
                notes="Sample planning goal linked to the existing salary expense.",
                timezone_name=org.timezone,
                request_id=request_id,
            )
            created_goal = True

        # Stage 2.1 Part B: Ensure a realistic positive-gap Collection Planner demo goal
        existing_gap_goal = db.execute(
            select(CollectionGoal.id)
            .where(
                CollectionGoal.organization_id == org.id,
                CollectionGoal.name == "Vendor raw material payment",
            )
            .limit(1)
        ).scalar_one_or_none()
        if existing_gap_goal is None:
            create_collection_goal(
                db,
                organization_id=org.id,
                actor_id=owner_user.id,
                name="Vendor raw material payment",
                purpose="supplier_payment",
                target_amount=Decimal("500000.00"),
                deadline=today + timedelta(days=7),
                opening_cash_source="custom",
                opening_cash_override=Decimal("200000.00"),
                strategy="balanced",
                notes=(
                    "Sample funding-gap scenario demonstrating customer prioritization, "
                    "strategy comparison, and disputed-invoice exclusion."
                ),
                timezone_name=org.timezone,
                request_id=request_id,
            )
            created_goal = True
    except Exception:
        logger.exception("Failed to ensure demo payroll goal for org %s", org.id)
        db.rollback()

    # Part N: Enrich existing synthetic disputes with line items, events & basis (zero total drift!)
    try:
        from app.models.dispute_resolution import DisputeEvent, InvoiceLineItem

        demo_disputes = (
            db.execute(
                select(Dispute)
                .where(Dispute.organization_id == org.id)
                .order_by(Dispute.created_at.asc())
            )
            .scalars()
            .all()
        )
        for d in demo_disputes:
            has_ev = db.execute(
                select(DisputeEvent.id)
                .where(DisputeEvent.organization_id == org.id, DisputeEvent.dispute_id == d.id)
                .limit(1)
            ).scalar_one_or_none()
            if has_ev is None:
                now = datetime.now(UTC)
                db.add(
                    DisputeEvent(
                        organization_id=org.id,
                        dispute_id=d.id,
                        actor_type="customer",
                        actor_name="Synthetic Buyer",
                        source="demo_seed",
                        event_type="dispute_created",
                        to_status="open",
                        amount=d.disputed_amount,
                        summary=f"Payment issue reported: {d.category.replace('_', ' ')}.",
                        is_customer_visible=True,
                        created_at=d.created_at,
                    )
                )
                if d.status in {"resolved", "closed"} and d.resolved_at is not None:
                    db.add(
                        DisputeEvent(
                            organization_id=org.id,
                            dispute_id=d.id,
                            actor_type="user",
                            actor_id=owner_user.id,
                            actor_name=owner_user.full_name,
                            source="workspace",
                            event_type="status_changed",
                            from_status="open",
                            to_status=d.status,
                            summary=d.resolution_notes or "Issue resolved after review.",
                            is_customer_visible=True,
                            created_at=d.resolved_at,
                        )
                    )
                else:
                    db.add(
                        DisputeEvent(
                            organization_id=org.id,
                            dispute_id=d.id,
                            actor_type="system",
                            actor_name="CollectIQ",
                            source="system",
                            event_type="reminders_paused",
                            summary=(
                                "Routine reminders paused on this invoice pending issue review."
                            ),
                            is_customer_visible=False,
                            created_at=min(now, d.created_at + timedelta(minutes=2)),
                        )
                    )
                enriched_disputes += 1

            # Seed exact-matching line item on invoices with active disputes when missing
            if d.invoice_id is not None:
                has_line = db.execute(
                    select(InvoiceLineItem.id)
                    .where(
                        InvoiceLineItem.organization_id == org.id,
                        InvoiceLineItem.invoice_id == d.invoice_id,
                    )
                    .limit(1)
                ).scalar_one_or_none()
                if has_line is None:
                    inv = db.execute(
                        select(Invoice).where(
                            Invoice.id == d.invoice_id,
                            Invoice.organization_id == org.id,
                        )
                    ).scalar_one_or_none()
                    if inv is not None and inv.total_amount > ZERO:
                        unit_qty = Decimal("100.000")
                        unit_price = (inv.total_amount / unit_qty).quantize(Decimal("0.01"))
                        db.add(
                            InvoiceLineItem(
                                organization_id=org.id,
                                invoice_id=inv.id,
                                line_number=1,
                                description="Precision machined auto component lot",
                                quantity=unit_qty,
                                unit="pcs",
                                unit_price=unit_price,
                                discount_pct=ZERO,
                                discount_amount=ZERO,
                                tax_rate_pct=ZERO,
                                tax_amount=ZERO,
                                final_line_amount=inv.total_amount,
                            )
                        )
                        seeded_lines += 1
        db.commit()
    except Exception:
        logger.exception("Failed to enrich demo disputes for org %s", org.id)
        db.rollback()

    seeded_links = 0
    try:
        from app.payments.simulator_service import seed_demo_payment_links

        seeded_links = seed_demo_payment_links(db, org=org, owner_id=owner_user.id)
    except Exception:
        logger.exception("Failed to seed demo payment links for org %s", org.id)
        db.rollback()

    return {
        "created_goal": created_goal,
        "enriched_disputes": enriched_disputes,
        "seeded_lines": seeded_lines,
        "seeded_links": seeded_links,
    }


def collect_demo_summary(
    db: Session,
    *,
    organization_id: UUID,
    predictiq_status: str = "existing",
    scored_count: int | None = None,
    drift_alert_count: int | None = None,
    cashiq_forecast_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute exact record counts & financial totals live from PostgreSQL/SQLite."""
    overview = get_receivables_overview(
        db, organization_id=organization_id, timezone_name="Asia/Kolkata"
    )

    def _cnt(model: Any, *filters: Any) -> int:
        return int(
            db.execute(
                select(func.count(model.id)).where(
                    model.organization_id == organization_id, *filters
                )
            ).scalar_one()
        )

    counts = {
        "customers": _cnt(Customer),
        "invoices": _cnt(Invoice),
        "payments": _cnt(Payment),
        "allocations": _cnt(PaymentAllocation),
        "commitments": _cnt(PaymentCommitment),
        "disputes": _cnt(Dispute),
        "collection_tasks": _cnt(CollectionTask),
        "pending_approvals": _cnt(ApprovalRequest, ApprovalRequest.status == "pending"),
        "conversations": _cnt(Conversation),
        "conversation_messages": _cnt(ConversationMessage),
        "obligations": _cnt(CashflowObligation),
        "profiles": _cnt(CustomerPaymentProfile),
        "risk_predictions": _cnt(RiskPrediction),
    }

    org = db.execute(select(Organization).where(Organization.id == organization_id)).scalar_one()
    return {
        "organization_id": str(org.id),
        "organization_name": org.name,
        "is_demo": org.is_demo,
        "counts": counts,
        "financials": {
            "currency": org.default_currency,
            "total_outstanding": f"{overview.total_outstanding:.2f}",
            "total_overdue": f"{overview.total_overdue:.2f}",
            "available_cash": f"{to_money(org.available_cash or ZERO):.2f}",
            "upcoming_salary_obligation": f"{DEMO_SALARY_OBLIGATION:.2f}",
            "aging_reconciled": overview.aging_reconciled,
            "open_invoices_count": overview.open_invoices_count,
            "overdue_invoices_count": overview.overdue_invoices_count,
        },
        "intelligence": {
            "predictiq_status": predictiq_status,
            "invoices_scored": scored_count
            if scored_count is not None
            else counts["risk_predictions"],
            "drift_alerts_count": drift_alert_count,
            "cashiq_forecast": cashiq_forecast_summary,
        },
    }


def provision_demo_workspace(
    db: Session,
    *,
    owner_user: User,
    reset: bool = False,
    request_id: str | None = None,
) -> tuple[Organization, bool, dict[str, Any]]:
    """Idempotently create (or optionally reset) the authorized user's isolated demo workspace."""
    existing = find_user_demo_org(db, owner_user.id)
    if existing is not None and not reset:
        # Ensure missing predictions & sample goal/dispute timelines idempotently (non-destructive)
        init_res = ensure_model_and_scores_for_org(
            db,
            organization_id=existing.id,
            actor_id=owner_user.id,
            timezone_name="Asia/Kolkata",
            score_missing_only=True,
        )
        ensure_demo_sample_scenarios(db, org=existing, owner_user=owner_user, request_id=request_id)
        return (
            existing,
            False,
            collect_demo_summary(
                db,
                organization_id=existing.id,
                predictiq_status=str(init_res.get("status", "existing")),
            ),
        )

    try:
        if existing is not None and reset:
            _delete_demo_org_data_atomic(db, existing.id)
            db.flush()
        org, summary = _build_demo_workspace_records(
            db,
            owner_user=owner_user,
            request_id=request_id,
        )
        return org, True, summary
    except Exception:
        db.rollback()
        raise


def get_demo_file_path(filename: str) -> tuple[Path, dict[str, str]]:
    """Resolve an allowlisted downloadable demo file safely (prevents path traversal)."""
    entry = next((f for f in DOWNLOADABLE_DEMO_FILES if f["filename"] == filename), None)
    if entry is None:
        raise CollectIQError("Demo file not found.", code="DEMO_FILE_NOT_FOUND", status_code=404)
    path = (DEMO_FILES_DIR / entry["filename"]).resolve()
    if path.parent != DEMO_FILES_DIR.resolve() or not path.exists():
        raise CollectIQError(
            "Demo sample file is missing on server.",
            code="DEMO_FILE_MISSING",
            status_code=404,
        )
    return path, entry
