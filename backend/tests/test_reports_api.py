"""Regression tests for Stage 2 filtered Reports API & formula-safe UTF-8 CSV export."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from app.database.session import get_session_factory
from app.models.enums import InvoiceStatus, MembershipRole, PaymentMode, PaymentStatus
from app.models.receivables import Customer, Invoice, Payment
from app.models.tenancy import Membership, Organization, User
from app.modules.receivables.money import business_today
from app.modules.reports.service import build_report, export_report_csv


def test_reports_filters_tenant_isolation_and_formula_safe_csv() -> None:
    db = get_session_factory()()
    suf = uuid.uuid4().hex[:8]
    today = business_today("Asia/Kolkata")
    try:
        user = User(
            email=f"rep-{suf}@example.invalid",
            full_name="Report Owner",
            password_hash="x",
            is_active=True,
        )
        org_a = Organization(name=f"Report Org A {suf}", timezone="Asia/Kolkata")
        org_b = Organization(name=f"Report Org B {suf}", timezone="Asia/Kolkata")
        db.add_all([user, org_a, org_b])
        db.flush()
        db.add(Membership(user_id=user.id, organization_id=org_a.id, role=MembershipRole.OWNER))

        # Formula injection payload in customer name (must be neutralized in CSV!)
        c_evil = Customer(
            organization_id=org_a.id,
            display_name="=CMD|'/C calc'!A0 Traders",
            credit_terms_days=30,
        )
        c_good = Customer(
            organization_id=org_a.id,
            display_name="Bharat Steel Traders",
            credit_terms_days=30,
        )
        c_other = Customer(
            organization_id=org_b.id,
            display_name="Secret Org B Buyer",
            credit_terms_days=30,
        )
        db.add_all([c_evil, c_good, c_other])
        db.flush()

        db.add_all(
            [
                Invoice(
                    organization_id=org_a.id,
                    customer_id=c_evil.id,
                    invoice_number=f"RA-1-{suf}",
                    invoice_date=today - timedelta(days=40),
                    due_date=today - timedelta(days=10),
                    subtotal_amount=Decimal("50000.00"),
                    tax_amount=Decimal("0.00"),
                    total_amount=Decimal("50000.00"),
                    paid_amount=Decimal("0.00"),
                    outstanding_amount=Decimal("50000.00"),
                    status=InvoiceStatus.OVERDUE.value,
                ),
                Invoice(
                    organization_id=org_a.id,
                    customer_id=c_good.id,
                    invoice_number=f"RA-2-{suf}",
                    invoice_date=today - timedelta(days=5),
                    due_date=today + timedelta(days=25),
                    subtotal_amount=Decimal("80000.00"),
                    tax_amount=Decimal("0.00"),
                    total_amount=Decimal("80000.00"),
                    paid_amount=Decimal("0.00"),
                    outstanding_amount=Decimal("80000.00"),
                    status=InvoiceStatus.ISSUED.value,
                ),
                Invoice(
                    organization_id=org_b.id,
                    customer_id=c_other.id,
                    invoice_number=f"RB-1-{suf}",
                    invoice_date=today - timedelta(days=5),
                    due_date=today + timedelta(days=25),
                    subtotal_amount=Decimal("999999.00"),
                    tax_amount=Decimal("0.00"),
                    total_amount=Decimal("999999.00"),
                    paid_amount=Decimal("0.00"),
                    outstanding_amount=Decimal("999999.00"),
                    status=InvoiceStatus.ISSUED.value,
                ),
                Payment(
                    organization_id=org_a.id,
                    customer_id=c_good.id,
                    payment_date=today - timedelta(days=2),
                    amount=Decimal("25000.00"),
                    unallocated_amount=Decimal("25000.00"),
                    currency="INR",
                    payment_mode=PaymentMode.NEFT.value,
                    reference_number=f"UTR-{suf}",
                    status=PaymentStatus.RECORDED.value,
                ),
            ]
        )
        db.commit()

        # Unfiltered open receivables (tenant isolated: excludes Org B's 999999!)
        rep_all = build_report(db, organization_id=org_a.id, report_type="receivables")
        assert rep_all["summary"]["record_count"] == 2
        assert rep_all["summary"]["total_outstanding"] == "130000.00"
        assert rep_all["summary"]["total_overdue"] == "50000.00"

        # Filtered by customer
        rep_c = build_report(
            db, organization_id=org_a.id, report_type="receivables", customer_id=c_good.id
        )
        assert rep_c["summary"]["record_count"] == 1
        assert rep_c["summary"]["total_outstanding"] == "80000.00"

        # Filtered by date range (only recent invoice)
        rep_d = build_report(
            db,
            organization_id=org_a.id,
            report_type="receivables",
            date_from=today - timedelta(days=10),
        )
        assert rep_d["summary"]["record_count"] == 1
        assert rep_d["rows"][0]["invoice_number"] == f"RA-2-{suf}"

        # Aging report totals reconcile
        rep_ag = build_report(db, organization_id=org_a.id, report_type="aging")
        assert rep_ag["summary"]["total_outstanding"] == "130000.00"
        assert rep_ag["summary"]["total_overdue"] == "50000.00"

        # Customers report sorted descending by outstanding
        rep_cu = build_report(db, organization_id=org_a.id, report_type="customers")
        assert rep_cu["rows"][0]["customer_name"] == "Bharat Steel Traders"

        # Collections report
        rep_co = build_report(db, organization_id=org_a.id, report_type="collections")
        assert rep_co["summary"]["record_count"] == 1
        assert rep_co["summary"]["total_collected"] == "25000.00"

        # CSV formula-injection neutralization & UTF-8 BOM check
        csv_bytes = export_report_csv(rep_all)
        assert csv_bytes.startswith(b"\xef\xbb\xbf")
        csv_text = csv_bytes.decode("utf-8-sig")
        assert "'=CMD|" in csv_text
        assert "Secret Org B Buyer" not in csv_text
    finally:
        db.close()
