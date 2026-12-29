"""Repeatable dedicated synthetic DEMO organization seeder for hackathon walkthroughs.

SAFETY RULES:
- Runs ONLY when APP_ENV != 'production'.
- All seeded records are 100% SYNTHETIC DEMO DATA inside a dedicated tenant.
- Credentials come from DEMO_EMAIL / DEMO_PASSWORD env vars (dev fallback never for prod).
- Re-running with `--reset` removes ONLY the demo organization's records cleanly.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import delete, select  # noqa: E402

from app.agent.orchestrator import create_approval_request  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.database.session import get_session_factory  # noqa: E402
from app.models.agent_recovery import (  # noqa: E402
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
    WebhookEvent,
)
from app.models.enums import MembershipRole, PaymentMode  # noqa: E402
from app.models.intelligence import (  # noqa: E402
    CashflowObligation,
    CustomerExternalIdentifier,
    CustomerPaymentProfile,
    ForecastRun,
    ImportRowError,
    ModelVersion,
    RiskPrediction,
)
from app.models.operations import AuditLog, ImportJob  # noqa: E402
from app.models.receivables import CreditNote, Customer, Invoice, Payment, PaymentAllocation  # noqa: E402
from app.models.tenancy import Membership, Organization, User  # noqa: E402
from app.modules.cashiq.service import create_obligation  # noqa: E402
from app.modules.customeriq.service import compute_and_upsert_profile  # noqa: E402
from app.modules.predictiq.service import register_artifact_for_org, score_open_invoices  # noqa: E402
from app.modules.receivables.money import business_today  # noqa: E402
from app.modules.receivables.service import create_customer, create_invoice, record_payment  # noqa: E402
from app.schemas.receivables import (  # noqa: E402
    AllocationItemInput,
    CustomerCreate,
    InvoiceCreate,
    PaymentCreate,
)

DEMO_ORG_NAME = "CollectIQ Demo Manufacturing Co (SYNTHETIC)"


def _delete_org_data(db, org_id) -> None:  # type: ignore[no-untyped-def]
    for model in [
        AgentToolCall,
        AgentRun,
        WebhookEvent,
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
    ]:
        db.execute(delete(model).where(model.organization_id == org_id))
    db.execute(delete(Organization).where(Organization.id == org_id))
    db.commit()


def seed_demo(*, reset: bool = False) -> None:
    if get_settings().app_env == "production":
        raise RuntimeError("Demo seeding is strictly forbidden when APP_ENV=production.")

    demo_email = os.environ.get("DEMO_EMAIL", "demo@collectiq.example.in").strip().lower()
    demo_password = os.environ.get("DEMO_PASSWORD", "CollectIQDemo!2026")
    today = business_today("Asia/Kolkata")

    db = get_session_factory()()
    try:
        existing_org = db.execute(
            select(Organization).where(Organization.name == DEMO_ORG_NAME)
        ).scalar_one_or_none()

        if existing_org is not None:
            if not reset:
                print(f"Demo organization already exists ({existing_org.id}). Use --reset to rebuild.")
                return
            print(f"Resetting existing demo organization ({existing_org.id})...")
            _delete_org_data(db, existing_org.id)

        user = db.execute(select(User).where(User.email == demo_email)).scalar_one_or_none()
        if user is None:
            user = User(
                email=demo_email,
                full_name="Arjun Deshmukh (Demo Owner)",
                password_hash=hash_password(demo_password),
            )
            db.add(user)
            db.flush()

        org = Organization(
            name=DEMO_ORG_NAME,
            legal_name="CollectIQ Demo Manufacturing Pvt Ltd (Synthetic)",
            default_currency="INR",
            timezone="Asia/Kolkata",
            default_credit_terms_days=30,
        )
        db.add(org)
        db.flush()
        db.add(Membership(organization_id=org.id, user_id=user.id, role=MembershipRole.OWNER.value))
        db.commit()

        # Seed 4 distinct B2B buyers representing prompt, deteriorating, partial, and cold-start
        c_prompt = create_customer(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=CustomerCreate(
                display_name="Shree Ganesh Auto Parts [DEMO]",
                credit_terms_days=30,
                email="accounts@ganeshauto.example.in",
            ),
        )
        c_drift = create_customer(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=CustomerCreate(
                display_name="Bharat Steel Traders [DEMO]",
                credit_terms_days=30,
                email="payables@bharatsteel.example.in",
            ),
        )
        c_partial = create_customer(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=CustomerCreate(
                display_name="Narmada Packaging LLP [DEMO]",
                credit_terms_days=30,
                email="finance@narmadapack.example.in",
            ),
        )
        c_new = create_customer(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=CustomerCreate(
                display_name="Konkan Coatings Co [DEMO]",
                credit_terms_days=45,
                email="accounts@konkancoat.example.in",
            ),
        )
        c_optout = create_customer(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=CustomerCreate(
                display_name="Deccan Hardware Depot [DEMO]",
                credit_terms_days=30,
                email="billing@deccanhw.example.in",
            ),
        )

        # Prompt buyer history (settled on time)
        for i in range(6):
            inv_d = today - timedelta(days=200 - i * 28)
            due_d = inv_d + timedelta(days=30)
            inv = create_invoice(
                db,
                organization_id=org.id,
                actor_id=user.id,
                payload=InvoiceCreate(
                    customer_id=c_prompt.id,
                    invoice_number=f"DEMO-GA-{i + 1:03d}",
                    invoice_date=inv_d,
                    due_date=due_d,
                    total_amount=Decimal("45000.00"),
                ),
            )
            record_payment(
                db,
                organization_id=org.id,
                actor_id=user.id,
                payload=PaymentCreate(
                    customer_id=c_prompt.id,
                    payment_date=due_d - timedelta(days=2),
                    amount=Decimal("45000.00"),
                    payment_mode=PaymentMode.NEFT,
                    allocations=[AllocationItemInput(invoice_id=inv.id, allocated_amount=Decimal("45000.00"))],
                ),
            )

        # Deteriorating buyer history (first 4 prompt, last 3 late)
        for i, delay in enumerate([0, 1, -2, 2, 19, 24, 28]):
            inv_d = today - timedelta(days=260 - i * 30)
            due_d = inv_d + timedelta(days=30)
            inv = create_invoice(
                db,
                organization_id=org.id,
                actor_id=user.id,
                payload=InvoiceCreate(
                    customer_id=c_drift.id,
                    invoice_number=f"DEMO-BS-{i + 1:03d}",
                    invoice_date=inv_d,
                    due_date=due_d,
                    total_amount=Decimal("95000.00"),
                ),
            )
            record_payment(
                db,
                organization_id=org.id,
                actor_id=user.id,
                payload=PaymentCreate(
                    customer_id=c_drift.id,
                    payment_date=due_d + timedelta(days=delay),
                    amount=Decimal("95000.00"),
                    payment_mode=PaymentMode.RTGS,
                    allocations=[AllocationItemInput(invoice_id=inv.id, allocated_amount=Decimal("95000.00"))],
                ),
            )

        # Open invoices (overdue, partially paid, current, cold-start)
        inv_overdue = create_invoice(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=InvoiceCreate(
                customer_id=c_drift.id,
                invoice_number="DEMO-BS-OPEN-101",
                invoice_date=today - timedelta(days=52),
                due_date=today - timedelta(days=22),
                subtotal_amount=Decimal("100000.00"),
                cgst_amount=Decimal("9000.00"),
                sgst_amount=Decimal("9000.00"),
            ),
        )
        inv_partial = create_invoice(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=InvoiceCreate(
                customer_id=c_partial.id,
                invoice_number="DEMO-NP-OPEN-201",
                invoice_date=today - timedelta(days=35),
                due_date=today - timedelta(days=5),
                total_amount=Decimal("120000.00"),
            ),
        )
        record_payment(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=PaymentCreate(
                customer_id=c_partial.id,
                payment_date=today - timedelta(days=2),
                amount=Decimal("50000.00"),
                payment_mode=PaymentMode.UPI,
                reference_number="UTR-DEMO-PARTIAL-01",
                allocations=[AllocationItemInput(invoice_id=inv_partial.id, allocated_amount=Decimal("50000.00"))],
            ),
        )
        create_invoice(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=InvoiceCreate(
                customer_id=c_new.id,
                invoice_number="DEMO-KC-OPEN-301",
                invoice_date=today - timedelta(days=5),
                due_date=today + timedelta(days=40),
                total_amount=Decimal("78000.00"),
            ),
        )
        inv_old_msme = create_invoice(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=InvoiceCreate(
                customer_id=c_drift.id,
                invoice_number="DEMO-BS-OLD-102",
                invoice_date=today - timedelta(days=68),
                due_date=today - timedelta(days=38),
                total_amount=Decimal("64000.00"),
            ),
        )
        create_invoice(
            db,
            organization_id=org.id,
            actor_id=user.id,
            payload=InvoiceCreate(
                customer_id=c_optout.id,
                invoice_number="DEMO-DH-OPTOUT-401",
                invoice_date=today - timedelta(days=42),
                due_date=today - timedelta(days=12),
                total_amount=Decimal("52000.00"),
            ),
        )
        db.add(
            CommunicationConsent(
                organization_id=org.id,
                customer_id=c_optout.id,
                channel="whatsapp",
                status="opted_out",
                source="demo_seed",
            )
        )

        # Operating obligations for CashIQ
        for name, cat, amt, offset in [
            ("Factory Payroll [DEMO]", "salaries", "185000.00", 7),
            ("Industrial Shed Rent [DEMO]", "rent", "65000.00", 14),
            ("Power Utility Bill [DEMO]", "electricity", "28000.00", 21),
        ]:
            create_obligation(
                db,
                organization_id=org.id,
                actor_id=user.id,
                name=name,
                category=cat,
                amount=Decimal(amt),
                due_date=today + timedelta(days=offset),
                recurrence="monthly",
            )

        # Conversation sample + Promise + Dispute + Pending Approval
        conv = Conversation(
            organization_id=org.id,
            customer_id=c_partial.id,
            channel="whatsapp_import",
            title="Narmada Packaging Follow-up [DEMO]",
        )
        db.add(conv)
        db.flush()
        msg = ConversationMessage(
            organization_id=org.id,
            conversation_id=conv.id,
            direction="inbound",
            sender_name="Rakesh (Narmada Packaging)",
            raw_text="Bhai 50k Friday tak transfer kar dunga, thoda quantity issue hai bill me.",
            ai_analysis_status="not_analyzed",
        )
        db.add(msg)
        db.add(
            PaymentCommitment(
                organization_id=org.id,
                customer_id=c_partial.id,
                invoice_id=inv_partial.id,
                promised_amount=Decimal("50000.00"),
                expected_payment_date=today + timedelta(days=4),
                is_partial=True,
                is_conditional=True,
                confirmation_status="confirmed",
                status="confirmed",
                supporting_text=msg.raw_text,
                confirmed_by_user_id=user.id,
            )
        )
        db.add(
            PaymentCommitment(
                organization_id=org.id,
                customer_id=c_drift.id,
                invoice_id=inv_old_msme.id,
                promised_amount=Decimal("64000.00"),
                expected_payment_date=today - timedelta(days=9),
                is_partial=False,
                is_conditional=False,
                confirmation_status="confirmed",
                status="broken",
                supporting_text="Will clear DEMO-BS-OLD-102 by last week [DEMO].",
                confirmed_by_user_id=user.id,
            )
        )
        db.add(
            Dispute(
                organization_id=org.id,
                customer_id=c_partial.id,
                invoice_id=inv_partial.id,
                category="quantity_mismatch",
                description="Customer reported short quantity on carton delivery [DEMO].",
                priority="high",
                status="open",
                pause_reminders=True,
            )
        )
        db.add(
            CollectionTask(
                organization_id=org.id,
                customer_id=c_drift.id,
                invoice_id=inv_overdue.id,
                title="Confirm payment date for DEMO-BS-OPEN-101",
                priority="high",
                status="open",
                scheduled_for=today,
            )
        )
        db.commit()

        create_approval_request(
            db,
            organization_id=org.id,
            requested_by_type="agent",
            requested_by_user_id=user.id,
            action_type="draft_customer_message",
            customer_id=c_drift.id,
            invoice_id=inv_overdue.id,
            payload={
                "channel": "email",
                "body": "Polite reminder regarding overdue invoice DEMO-BS-OPEN-101 (₹1,18,000.00).",
            },
            explanation="Review polite reminder draft for deteriorating buyer Bharat Steel Traders.",
            ai_rationale="Customer average delay shifted from ~0d to +24d over last 3 settled bills.",
            risk_level="medium",
        )

        # Compute profiles + register latest saved PredictIQ artifact if present
        for c in (c_prompt, c_drift, c_partial, c_new, c_optout):
            compute_and_upsert_profile(db, organization_id=org.id, customer_id=c.id)

        artifact_dirs = sorted((REPO_ROOT / "ml" / "artifacts").glob("predictiq-*"))
        if artifact_dirs:
            metadata = json.loads((artifact_dirs[-1] / "metadata.json").read_text(encoding="utf-8"))
            register_artifact_for_org(db, organization_id=org.id, actor_id=user.id, metadata=metadata)
            score_open_invoices(db, organization_id=org.id)

        print(f"OK: Seeded demo organization '{DEMO_ORG_NAME}' ({org.id}).")
        print(f"Demo login email: {demo_email}")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="Reset demo organization before seeding")
    args = parser.parse_args()
    seed_demo(reset=args.reset)
