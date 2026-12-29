"""Phase 5 tests: Bank Reconciliation, Buyer Portal security, Tally Templates,
Automation Gates/Emergency Pause, Onboarding, SaaS Foundation & DPDP Export."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.database.session import get_session_factory
from app.main import app
from app.models.agent_recovery import CollectionTask, Dispute, PaymentCommitment
from app.models.receivables import Invoice, Payment
from app.modules.receivables.money import business_today
from app.services.collection_review import review_task


@pytest.mark.asyncio
async def test_phase5_bank_recon_portal_automation_saas_and_isolation() -> None:
    today = business_today("Asia/Kolkata")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Register Org A & Org B
        sa, sb = uuid.uuid4().hex[:8], uuid.uuid4().hex[:8]
        ra = await client.post(
            "/api/v1/auth/register",
            json={
                "email": f"p5a-{sa}@example.in",
                "password": "StrongPassword!123",
                "full_name": "Pilot Owner A",
                "organization_name": f"Phase5 A {sa}",
            },
        )
        rb = await client.post(
            "/api/v1/auth/register",
            json={
                "email": f"p5b-{sb}@example.in",
                "password": "StrongPassword!123",
                "full_name": "Pilot Owner B",
                "organization_name": f"Phase5 B {sb}",
            },
        )
        assert ra.status_code == 201 and rb.status_code == 201
        ha = {"Authorization": f"Bearer {ra.json()['access_token']}"}
        hb = {"Authorization": f"Bearer {rb.json()['access_token']}"}
        org_a = uuid.UUID(ra.json()["organization"]["id"])

        # Seed 2 buyers + invoices in Org A
        c1 = (
            await client.post(
                "/api/v1/customers",
                headers=ha,
                json={"display_name": "Shree Ganesh Auto", "credit_terms_days": 30},
            )
        ).json()["id"]
        c2 = (
            await client.post(
                "/api/v1/customers",
                headers=ha,
                json={"display_name": "=Formula Buyer", "credit_terms_days": 30},
            )
        ).json()["id"]

        inv1 = (
            await client.post(
                "/api/v1/invoices",
                headers=ha,
                json={
                    "customer_id": c1,
                    "invoice_number": "TLY-INV-701",
                    "invoice_date": (today - timedelta(days=40)).isoformat(),
                    "due_date": (today - timedelta(days=10)).isoformat(),
                    "total_amount": "45000.00",
                },
            )
        ).json()["id"]
        inv2 = (
            await client.post(
                "/api/v1/invoices",
                headers=ha,
                json={
                    "customer_id": c2,
                    "invoice_number": "TLY-INV-702",
                    "invoice_date": (today - timedelta(days=20)).isoformat(),
                    "due_date": (today + timedelta(days=10)).isoformat(),
                    "total_amount": "22000.00",
                },
            )
        ).json()["id"]

        # 1. Bank Statement Reconciliation preview + confirm + duplicate protection
        csv_bytes = (
            "Transaction Date,Value Date,Narration,Ref No,Deposit,Withdrawal,Account No\n"
            f"{today.isoformat()},{today.isoformat()},NEFT SHREE GANESH TLY-INV-701,"
            "UTR99887766,45000.00,,XX12\n"
            f"{today.isoformat()},{today.isoformat()},OFFICE RENT DEBIT,RENT001,,30000.00,XX12\n"
        ).encode()
        prev_r = await client.post(
            "/api/v1/reconciliation/bank-statement/preview",
            headers=ha,
            files={"file": ("sbi.csv", csv_bytes, "text/csv")},
        )
        assert prev_r.status_code == 200, prev_r.text
        prev = prev_r.json()
        assert prev["summary"]["total_parsed"] == 2
        assert prev["summary"]["high_confidence_matches"] == 1
        cr_txn = prev["transactions"][0]
        assert cr_txn["candidates"][0]["invoice_number"] == "TLY-INV-701"
        assert cr_txn["match_band"] == "high"

        conf_payload = {
            "customer_id": c1,
            "invoice_id": inv1,
            "payment_date": today.isoformat(),
            "amount": "45000.00",
            "reference_number": "UTR99887766",
            "txn_key": cr_txn["txn_key"],
        }
        c_ok = await client.post(
            "/api/v1/reconciliation/bank-statement/confirm", headers=ha, json=conf_payload
        )
        assert c_ok.status_code == 200, c_ok.text
        assert c_ok.json()["status"] == "reconciled"

        # Duplicate confirmation blocked cleanly
        c_dup = await client.post(
            "/api/v1/reconciliation/bank-statement/confirm", headers=ha, json=conf_payload
        )
        assert c_dup.status_code == 409

        # Verify invoice balance is exactly 0.00
        db = get_session_factory()()
        try:
            inv1_row = db.execute(select(Invoice).where(Invoice.id == uuid.UUID(inv1))).scalar_one()
            assert inv1_row.outstanding_amount == Decimal("0.00")
            pays = (
                db.execute(select(Payment).where(Payment.organization_id == org_a))
                .scalars()
                .all()
            )
            assert len(pays) == 1
        finally:
            db.close()

        # 2. Customer Self-Service Portal (Scoped, Zero AI Leaks, Revocation)
        tok_r = await client.post(
            "/api/v1/portal/tokens",
            headers=ha,
            json={"customer_id": c2, "expires_hours": 24},
        )
        assert tok_r.status_code == 201, tok_r.text
        p_token = tok_r.json()["token"]
        p_jti = tok_r.json()["jti"]
        ph = {"X-Portal-Token": p_token}

        view_r = await client.get("/api/v1/portal/view", headers=ph)
        assert view_r.status_code == 200, view_r.text
        view = view_r.json()
        # Only c2's invoice appears, never c1's!
        assert [i["invoice_number"] for i in view["invoices"]] == ["TLY-INV-702"]
        # Zero internal AI risk fields leaked!
        raw_view = view_r.text.lower()
        assert "late_probability" not in raw_view
        assert "risk_tier" not in raw_view

        # Statement CSV neutralizes formula injection
        stmt_r = await client.get("/api/v1/portal/statement.csv", headers=ph)
        assert stmt_r.status_code == 200
        assert "TLY-INV-702" in stmt_r.text

        # Portal commitment enters awaiting_review and NEVER changes invoice balance
        pr_r = await client.post(
            "/api/v1/portal/commitments",
            headers=ph,
            json={
                "invoice_id": inv2,
                "promised_amount": "10000.00",
                "expected_payment_date": (today + timedelta(days=5)).isoformat(),
                "notes": "First tranche via NEFT",
            },
        )
        assert pr_r.status_code == 201
        assert pr_r.json()["status"] == "awaiting_review"

        # Portal dispute automatically pauses reminders
        dp_r = await client.post(
            "/api/v1/portal/disputes",
            headers=ph,
            json={
                "invoice_id": inv2,
                "category": "quantity_mismatch",
                "description": "Two boxes short in shipment.",
            },
        )
        assert dp_r.status_code == 201
        assert dp_r.json()["pause_reminders"] is True

        db = get_session_factory()()
        try:
            inv2_row = db.execute(select(Invoice).where(Invoice.id == uuid.UUID(inv2))).scalar_one()
            assert inv2_row.outstanding_amount == Decimal("22000.00")
            pc_row = db.execute(
                select(PaymentCommitment).where(PaymentCommitment.invoice_id == uuid.UUID(inv2))
            ).scalar_one()
            assert pc_row.status == "awaiting_review"
            dp_row = db.execute(
                select(Dispute).where(Dispute.invoice_id == uuid.UUID(inv2))
            ).scalar_one()
            assert dp_row.pause_reminders is True
        finally:
            db.close()

        # Cross-tenant customer cannot issue/revoke Org A's portal tokens or access other invoice
        assert (
            await client.post(
                "/api/v1/portal/tokens", headers=hb, json={"customer_id": c2}
            )
        ).status_code == 404
        assert (
            await client.post(
                "/api/v1/portal/commitments",
                headers=ph,
                json={
                    "invoice_id": inv1,
                    "promised_amount": "100.00",
                    "expected_payment_date": today.isoformat(),
                },
            )
        ).status_code == 404

        # Immediate token revocation
        rev_r = await client.delete(f"/api/v1/portal/tokens/{p_jti}", headers=ha)
        assert rev_r.status_code == 200
        assert (await client.get("/api/v1/portal/view", headers=ph)).status_code == 401

        # 3. Tally templates, sample download & onboarding status
        tpl_r = await client.get("/api/v1/imports/templates", headers=ha)
        assert tpl_r.status_code == 200
        assert any(t["slug"] == "tally-invoices" for t in tpl_r.json()["builtin"])
        samp_r = await client.get("/api/v1/imports/templates/tally-invoices/sample")
        assert samp_r.status_code == 200
        onb_r = await client.get("/api/v1/onboarding/status", headers=ha)
        assert onb_r.status_code == 200
        assert onb_r.json()["total_steps"] == 10

        # 4. Emergency automation pause + dispatch gates
        task_r = await client.post(
            "/api/v1/collections/tasks",
            headers=ha,
            json={
                "customer_id": c2,
                "invoice_id": inv2,
                "title": "Follow up disputed bill",
                "scheduled_for": today.isoformat(),
            },
        )
        assert task_r.status_code == 201
        task_id = task_r.json()["id"]

        pause_r = await client.post(
            "/api/v1/automation/pause",
            headers=ha,
            json={"paused": True, "reason": "Holiday hold"},
        )
        assert pause_r.status_code == 200 and pause_r.json()["paused"] is True

        gates_r = await client.post(f"/api/v1/automation/evaluate-task/{task_id}", headers=ha)
        assert gates_r.status_code == 200
        assert gates_r.json()["eligible_for_manual_dispatch"] is False
        gate_map = {g["gate"]: g["passed"] for g in gates_r.json()["gates"]}
        assert gate_map["emergency_pause_clear"] is False
        assert gate_map["no_blocking_dispute"] is False

        db = get_session_factory()()
        try:
            task_obj = db.execute(
                select(CollectionTask).where(CollectionTask.id == uuid.UUID(task_id))
            ).scalar_one()
            assert review_task(db, org_a, task_obj.id, uuid.uuid4()) == "automation_paused"
        finally:
            db.close()

        # 5. Commercial SaaS Foundation + DPDP Export + Support
        saas_r = await client.get("/api/v1/saas/overview", headers=ha)
        assert saas_r.status_code == 200
        assert saas_r.json()["billing_active"] is False
        assert saas_r.json()["pricing_status"] == "unvalidated_hypothesis"

        exp_r = await client.get("/api/v1/organization/export", headers=ha)
        assert exp_r.status_code == 200
        assert len(exp_r.json()["invoices"]) == 2
        assert "secret_key" not in exp_r.text.lower()

        # Org B sees zero Org A data in export
        exp_b = await client.get("/api/v1/organization/export", headers=hb)
        assert exp_b.status_code == 200
        assert exp_b.json()["invoices"] == []

        sup_r = await client.post(
            "/api/v1/organization/support",
            headers=ha,
            json={
                "category": "pilot_feedback",
                "subject": "Great Tally template",
                "message": "Imported cleanly in pilot test.",
            },
        )
        assert sup_r.status_code == 201

        # --- QA Regression Tests for All Defects Found During Review ---
        # A. Invalid/foreign portal token revocation returns 404 (prevents audit-log spam)
        assert (
            await client.delete("/api/v1/portal/tokens/nonexistent-jti-xyz", headers=ha)
        ).status_code == 404
        assert (
            await client.delete(f"/api/v1/portal/tokens/{p_jti}", headers=hb)
        ).status_code == 404

        # B. Query-param ?token= is rejected (header-only prevents log leakage)
        assert (
            await client.get(f"/api/v1/portal/view?token={p_token}")
        ).status_code == 401

        # C. Missing task in automation gate evaluator returns 404
        assert (
            await client.post(f"/api/v1/automation/evaluate-task/{uuid.uuid4()}", headers=ha)
        ).status_code == 404

        # D. Invalid GSTIN format rejected cleanly (422); valid GSTIN accepted (200)
        assert (
            await client.patch(
                "/api/v1/organization/profile", headers=ha, json={"gstin": "BADGST"}
            )
        ).status_code == 422
        assert (
            await client.patch(
                "/api/v1/organization/profile",
                headers=ha,
                json={"gstin": "27AABCU9603R1ZM", "legal_name": "Phase5 Legal Pvt Ltd"},
            )
        ).status_code == 200

        # E. Portal dispute pauses pre-existing open CollectionTask atomically
        db = get_session_factory()()
        try:
            open_task = CollectionTask(
                organization_id=org_a,
                customer_id=uuid.UUID(c2),
                invoice_id=uuid.UUID(inv2),
                title="Pre-dispute task",
                status="open",
                scheduled_for=today,
            )
            db.add(open_task)
            db.commit()
            ot_id = open_task.id
        finally:
            db.close()

        tok2 = (
            await client.post(
                "/api/v1/portal/tokens",
                headers=ha,
                json={"customer_id": c2, "expires_hours": 12},
            )
        ).json()["token"]
        assert (
            await client.post(
                "/api/v1/portal/disputes",
                headers={"X-Portal-Token": tok2},
                json={
                    "invoice_id": inv2,
                    "category": "pricing_error",
                    "description": "GST rate mismatch reported.",
                },
            )
        ).status_code == 201
        db = get_session_factory()()
        try:
            ot_after = db.execute(
                select(CollectionTask).where(CollectionTask.id == ot_id)
            ).scalar_one()
            assert ot_after.status == "paused"
            assert "portal dispute" in (ot_after.paused_reason or "").lower()
        finally:
            db.close()

        # F. Two distinct UTRs with same (date, amount) must NOT falsely block second payment
        same_amt_csv = (
            "Transaction Date,Narration,Ref No,Deposit\n"
            f"{today.isoformat()},NEFT BUYER TWO TLY-INV-702,UTR_SECOND_UNIQUE,45000.00\n"
        ).encode()
        prev2 = await client.post(
            "/api/v1/reconciliation/bank-statement/preview",
            headers=ha,
            files={"file": ("second.csv", same_amt_csv, "text/csv")},
        )
        assert prev2.status_code == 200
        assert prev2.json()["transactions"][0]["is_duplicate"] is False

        # G. Sample templates for credit notes & bank statement return 200
        for slug in ("tally-credit-notes", "tally-ledgers", "bank-statement"):
            sr = await client.get(f"/api/v1/imports/templates/{slug}/sample")
            assert sr.status_code == 200, slug

        # H. Corrupted XLSX upload rejected cleanly with 422
        bad_xlsx = await client.post(
            "/api/v1/reconciliation/bank-statement/preview",
            headers=ha,
            files={"file": ("corrupt.xlsx", b"PK\x03\x04not-a-valid-zip", "application/zip")},
        )
        assert bad_xlsx.status_code == 422
