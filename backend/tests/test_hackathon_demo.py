"""Comprehensive verification for the isolated Hackathon Demonstration Workspace."""

from __future__ import annotations

import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.agent.whatsapp_export import parse_whatsapp_export
from app.core.config import get_settings
from app.database.session import get_session_factory
from app.main import app
from app.models.agent_recovery import (
    CollectionTask,
    ConversationMessage,
    Dispute,
)
from app.models.receivables import Customer, Invoice
from app.modules.demo.service import DEMO_ORG_NAME, DOWNLOADABLE_DEMO_FILES, get_demo_file_path
from app.modules.ingestion.service import create_import_job_from_upload
from app.modules.receivables.money import business_today
from app.modules.reconciliation.service import parse_and_match_bank_statement
from app.services.collection_review import review_task


@pytest.mark.asyncio
async def test_hackathon_demo_workspace_full_lifecycle_and_safety() -> None:
    settings = get_settings()
    orig_enabled = settings.enable_hackathon_demo
    orig_allowlist = settings.hackathon_demo_allowed_emails
    today = business_today("Asia/Kolkata")

    suffix = uuid.uuid4().hex[:8]
    owner_email = f"demo-owner-{suffix}@example.com"
    outsider_email = f"outsider-{suffix}@example.com"

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # Register real business user (authorized later) and outsider user
            r_owner = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": owner_email,
                    "password": "StrongPassword!123",
                    "full_name": "Demo Owner",
                    "organization_name": f"Real Business {suffix}",
                },
            )
            r_outsider = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": outsider_email,
                    "password": "StrongPassword!123",
                    "full_name": "Outside User",
                    "organization_name": f"Outside Org {suffix}",
                },
            )
            assert r_owner.status_code == 201 and r_outsider.status_code == 201
            real_org_id = r_owner.json()["organization"]["id"]
            owner_headers = {"Authorization": f"Bearer {r_owner.json()['access_token']}"}
            outsider_headers = {"Authorization": f"Bearer {r_outsider.json()['access_token']}"}

            # Add one real customer to real org to prove zero contamination/reset safety
            rc = await client.post(
                "/api/v1/customers",
                headers=owner_headers,
                json={"display_name": "Real Unrelated Buyer", "credit_terms_days": 30},
            )
            assert rc.status_code == 201

            # 1. Disabled by default
            settings.enable_hackathon_demo = False
            settings.hackathon_demo_allowed_emails = ""
            st_off = await client.get("/api/v1/demo/status", headers=owner_headers)
            assert st_off.status_code == 200
            assert st_off.json()["enabled"] is False
            assert st_off.json()["is_allowed"] is False

            blocked_off = await client.post("/api/v1/demo/workspace", headers=owner_headers)
            assert blocked_off.status_code == 403

            # 2. Enabled with EMPTY allowlist -> denied
            settings.enable_hackathon_demo = True
            settings.hackathon_demo_allowed_emails = ""
            blocked_empty = await client.post("/api/v1/demo/workspace", headers=owner_headers)
            assert blocked_empty.status_code == 403

            # 3. Allowlist configured -> outsider denied, authorized owner allowed
            settings.hackathon_demo_allowed_emails = f" {owner_email.upper()} "
            blocked_outsider = await client.post("/api/v1/demo/workspace", headers=outsider_headers)
            assert blocked_outsider.status_code == 403

            st_on = await client.get("/api/v1/demo/status", headers=owner_headers)
            assert st_on.status_code == 200
            assert st_on.json()["enabled"] is True
            assert st_on.json()["is_allowed"] is True
            assert st_on.json()["has_demo_workspace"] is False

            # 4. Create isolated Sahyadri Precision Components demo workspace
            created_res = await client.post("/api/v1/demo/workspace", headers=owner_headers)
            assert created_res.status_code == 200, created_res.text
            body = created_res.json()
            assert body["created"] is True
            demo_org = body["auth"]["organization"]
            demo_org_id = demo_org["id"]
            assert demo_org["name"] == DEMO_ORG_NAME
            assert demo_org["is_demo"] is True
            assert demo_org["default_currency"] == "INR"
            assert demo_org["timezone"] == "Asia/Kolkata"
            assert Decimal(str(demo_org["available_cash"])) == Decimal("320000.00")
            assert demo_org_id != real_org_id

            counts = body["summary"]["counts"]
            assert counts["customers"] == 50
            assert counts["invoices"] == 500
            assert counts["payments"] >= 400
            assert counts["commitments"] == 25
            assert counts["disputes"] == 12
            assert counts["collection_tasks"] == 30
            assert counts["pending_approvals"] == 15
            assert counts["conversations"] == 40
            assert counts["obligations"] == 15
            assert counts["profiles"] == 50

            fin = body["summary"]["financials"]
            assert fin["total_outstanding"] == "1850000.00"
            assert fin["total_overdue"] == "780000.00"
            assert fin["available_cash"] == "320000.00"
            assert fin["upcoming_salary_obligation"] == "500000.00"
            assert fin["aging_reconciled"] is True

            demo_headers = {"Authorization": f"Bearer {body['auth']['access_token']}"}

            # 5. Repeat loading is strictly idempotent (zero duplication!)
            repeat_res = await client.post("/api/v1/demo/workspace", headers=owner_headers)
            assert repeat_res.status_code == 200
            assert repeat_res.json()["created"] is False
            assert repeat_res.json()["auth"]["organization"]["id"] == demo_org_id
            assert repeat_res.json()["summary"]["counts"]["invoices"] == 500

            # 6. Verify dashboard overview & strict isolation from real org
            ov_demo = (await client.get("/api/v1/overview", headers=demo_headers)).json()
            assert Decimal(str(ov_demo["total_outstanding"])) == Decimal("1850000.00")
            assert Decimal(str(ov_demo["total_overdue"])) == Decimal("780000.00")
            assert ov_demo["aging_reconciled"] is True

            ov_real = (await client.get("/api/v1/overview", headers=owner_headers)).json()
            assert ov_real["total_customers"] == 1
            assert ov_real["open_invoices_count"] == 0
            assert Decimal(str(ov_real["total_outstanding"])) == Decimal("0.00")

            # Outsider CANNOT switch into authorized owner's demo workspace
            switch_denied = await client.post(
                "/api/v1/auth/switch-organization",
                headers=outsider_headers,
                json={"organization_id": demo_org_id},
            )
            assert switch_denied.status_code == 403

            # Owner CAN switch cleanly between real org and demo org
            switch_ok = await client.post(
                "/api/v1/auth/switch-organization",
                headers=owner_headers,
                json={"organization_id": demo_org_id},
            )
            assert switch_ok.status_code == 200
            assert switch_ok.json()["organization"]["is_demo"] is True

            # 7. Verify flagship Apex Auto Components scenario + fresh live AgentIQ message
            with get_session_factory()() as db:
                import uuid as _uuid

                d_uid = _uuid.UUID(demo_org_id)
                apex = db.execute(
                    select(Customer).where(
                        Customer.organization_id == d_uid,
                        Customer.display_name == "Apex Auto Components",
                    )
                ).scalar_one()
                apex_open = db.execute(
                    select(Invoice).where(
                        Invoice.organization_id == d_uid,
                        Invoice.customer_id == apex.id,
                        Invoice.outstanding_amount > 0,
                    )
                ).scalar_one()
                assert apex_open.outstanding_amount == Decimal("150000.00")
                assert (today - apex_open.due_date).days == 18

                apex_msg = db.execute(
                    select(ConversationMessage).where(
                        ConversationMessage.organization_id == d_uid,
                        ConversationMessage.raw_text.like("%Bhai 50k Friday tak%"),
                    )
                ).scalar_one()
                assert (
                    apex_msg.raw_text
                    == "Bhai 50k Friday tak transfer kar dunga, thoda quantity issue hai bill me."
                )
                assert apex_msg.ai_analysis_status == "not_analyzed"
                assert apex_msg.extraction_json is None

                # Open dispute pauses reminders on disputed invoice task
                open_disp = (
                    db.execute(
                        select(Dispute).where(
                            Dispute.organization_id == d_uid,
                            Dispute.pause_reminders.is_(True),
                            Dispute.status == "open",
                        )
                    )
                    .scalars()
                    .first()
                )
                assert open_disp is not None and open_disp.invoice_id is not None
                paused_task = (
                    db.execute(
                        select(CollectionTask).where(
                            CollectionTask.organization_id == d_uid,
                            CollectionTask.invoice_id == open_disp.invoice_id,
                        )
                    )
                    .scalars()
                    .first()
                )
                assert paused_task is not None and paused_task.status == "paused"

                # Background worker is hard-blocked on demo organization!
                assert review_task(db, d_uid, paused_task.id, _uuid.uuid4()) == (
                    "demo_workspace_blocked"
                )

                # External Razorpay link is hard-blocked in demo org!
                r_link = await client.post(
                    "/api/v1/recoveriq/payment-links",
                    headers=demo_headers,
                    json={"invoice_id": str(apex_open.id), "amount": "50000.00"},
                )
                assert r_link.status_code == 403

            # 8. Verify CustomerIQ drift alerts, CashIQ conservation & Action Centre
            drift_resp = await client.get("/api/v1/customeriq/drift-alerts", headers=demo_headers)
            assert drift_resp.status_code == 200
            drift_names = [a["customer_name"] for a in drift_resp.json()["alerts"]]
            assert "Apex Auto Components" in drift_names

            fc_resp = await client.get(
                "/api/v1/cashiq/forecast?horizon_weeks=12&scenario=expected",
                headers=demo_headers,
            )
            assert fc_resp.status_code == 200
            fc_data = fc_resp.json()
            assert fc_data["no_double_counting_verified"] is True
            assert Decimal(str(fc_data["total_outstanding_receivables"])) == Decimal("1850000.00")

            rescue_resp = await client.get(
                "/api/v1/cashiq/rescue-plan?opening_cash=320000.00&horizon_weeks=8",
                headers=demo_headers,
            )
            assert rescue_resp.status_code == 200
            assert len(rescue_resp.json()["recommended_actions"]) > 0

            ac_resp = await client.get("/api/v1/action-centre", headers=demo_headers)
            assert ac_resp.status_code == 200
            assert ac_resp.json()["total_actions"] > 0

            twin_resp = await client.post(
                "/api/v1/cashiq/simulate",
                headers=demo_headers,
                json={
                    "scenario_name": "Apex Delay Test",
                    "opening_cash": "320000.00",
                    "horizon_weeks": 12,
                    "collection_capacity_pct": 80,
                },
            )
            assert twin_resp.status_code == 200
            assert twin_resp.json()["ledger_modified"] is False

            # Automation gates explicitly fail not_demo_workspace
            tasks_list = (
                await client.get("/api/v1/collections/tasks", headers=demo_headers)
            ).json()
            gate_resp = await client.post(
                f"/api/v1/automation/evaluate-task/{tasks_list[0]['id']}",
                headers=demo_headers,
            )
            assert gate_resp.status_code == 200
            assert gate_resp.json()["eligible_for_manual_dispatch"] is False
            demo_gate = next(
                g for g in gate_resp.json()["gates"] if g["gate"] == "not_demo_workspace"
            )
            assert demo_gate["passed"] is False

            # 9. Downloadable files exist, block traversal, and parse cleanly in real services!
            files_list = await client.get("/api/v1/demo/files", headers=demo_headers)
            assert files_list.status_code == 200
            assert len(files_list.json()["files"]) == 5

            bad_file = await client.get("/api/v1/demo/files/../.env", headers=demo_headers)
            assert bad_file.status_code in {400, 404}

            for entry in DOWNLOADABLE_DEMO_FILES:
                dl = await client.get(
                    f"/api/v1/demo/files/{entry['filename']}",
                    headers=demo_headers,
                )
                assert dl.status_code == 200
                assert len(dl.content) > 100

            with get_session_factory()() as db:
                import uuid as _uuid

                d_uid = _uuid.UUID(demo_org_id)
                u_uid = _uuid.UUID(r_owner.json()["user"]["id"])

                tally_p, _ = get_demo_file_path("Tally_Invoices_Demo.csv")
                job_t = create_import_job_from_upload(
                    db,
                    organization_id=d_uid,
                    actor_id=u_uid,
                    file_name=tally_p.name,
                    content=tally_p.read_bytes(),
                    import_type="invoices",
                    source_preset="tally",
                )
                assert job_t.valid_rows == 6
                assert job_t.duplicate_rows == 0

                zoho_p, _ = get_demo_file_path("Zoho_Invoices_Demo.xlsx")
                job_z = create_import_job_from_upload(
                    db,
                    organization_id=d_uid,
                    actor_id=u_uid,
                    file_name=zoho_p.name,
                    content=zoho_p.read_bytes(),
                    import_type="invoices",
                    source_preset="zoho",
                )
                assert job_z.valid_rows == 6
                assert job_z.duplicate_rows == 0

                pay_p, _ = get_demo_file_path("Customer_Payments_Demo.csv")
                job_p = create_import_job_from_upload(
                    db,
                    organization_id=d_uid,
                    actor_id=u_uid,
                    file_name=pay_p.name,
                    content=pay_p.read_bytes(),
                    import_type="payments",
                    source_preset="generic",
                )
                assert job_p.valid_rows == 6

                bank_p, _ = get_demo_file_path("Bank_Statement_Demo.csv")
                recon = parse_and_match_bank_statement(
                    db,
                    organization_id=d_uid,
                    file_name=bank_p.name,
                    content=bank_p.read_bytes(),
                )
                assert recon["summary"]["total_parsed"] == 7
                assert recon["summary"]["duplicates_detected"] == 1
                assert recon["summary"]["high_confidence_matches"] >= 2

                wa_p, _ = get_demo_file_path("WhatsApp_Conversation_Demo.txt")
                wa_msgs = parse_whatsapp_export(wa_p.read_text(encoding="utf-8"))
                assert len(wa_msgs) == 6
                assert any("Bhai 50k Friday tak" in m["raw_text"] for m in wa_msgs)

            # 10. Reset safety: requires confirm=True, resets ONLY demo org, preserves real org!
            reset_unconfirmed = await client.post(
                "/api/v1/demo/reset",
                headers=demo_headers,
                json={"confirm": False},
            )
            assert reset_unconfirmed.status_code == 422

            reset_ok = await client.post(
                "/api/v1/demo/reset",
                headers=demo_headers,
                json={"confirm": True},
            )
            assert reset_ok.status_code == 200
            assert reset_ok.json()["summary"]["counts"]["invoices"] == 500
            assert reset_ok.json()["summary"]["financials"]["total_outstanding"] == "1850000.00"

            # Real business org still completely untouched!
            ov_real_after = (await client.get("/api/v1/overview", headers=owner_headers)).json()
            assert ov_real_after["total_customers"] == 1
            assert ov_real_after["open_invoices_count"] == 0
    finally:
        settings.enable_hackathon_demo = orig_enabled
        settings.hackathon_demo_allowed_emails = orig_allowlist


@pytest.mark.asyncio
async def test_demo_access_mode_all_authenticated_two_judges_isolated() -> None:
    """Verify two newly registered non-allowlisted users independently get isolated demo orgs."""
    settings = get_settings()
    orig_enabled = settings.enable_hackathon_demo
    orig_mode = settings.demo_access_mode
    orig_allowlist = settings.hackathon_demo_allowed_emails
    orig_pay_prov = settings.payment_provider
    orig_pay_mode = settings.payment_mode
    orig_sim_enabled = settings.enable_payment_simulator

    suf = uuid.uuid4().hex[:8]
    judge1_email = f"judge1-{suf}@hackathon.example"
    judge2_email = f"judge2-{suf}@hackathon.example"

    try:
        settings.enable_hackathon_demo = True
        settings.demo_access_mode = "all_authenticated"
        settings.hackathon_demo_allowed_emails = ""  # Explicitly empty!
        settings.payment_provider = "simulator"
        settings.payment_mode = "test"
        settings.enable_payment_simulator = True

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # 0. Unauthenticated requests remain strictly blocked
            assert (await client.get("/api/v1/demo/status")).status_code == 401
            assert (await client.post("/api/v1/demo/workspace")).status_code == 401

            # 1. Register two brand-new accounts NOT in any allowlist
            r1 = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": judge1_email,
                    "password": "StrongPassword!123",
                    "full_name": "Judge One",
                    "organization_name": f"Judge One Eval {suf}",
                },
            )
            r2 = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": judge2_email,
                    "password": "StrongPassword!123",
                    "full_name": "Judge Two",
                    "organization_name": f"Judge Two Eval {suf}",
                },
            )
            assert r1.status_code == 201 and r2.status_code == 201
            j1_real_org = r1.json()["organization"]["id"]
            j2_real_org = r2.json()["organization"]["id"]
            j1_hdr = {"Authorization": f"Bearer {r1.json()['access_token']}"}
            j2_hdr = {"Authorization": f"Bearer {r2.json()['access_token']}"}

            # 2. Both see enabled + is_allowed=True + access_mode="all_authenticated"
            st1 = (await client.get("/api/v1/demo/status", headers=j1_hdr)).json()
            st2 = (await client.get("/api/v1/demo/status", headers=j2_hdr)).json()
            assert st1["enabled"] is True and st1["is_allowed"] is True
            assert st1["access_mode"] == "all_authenticated"
            assert st2["enabled"] is True and st2["is_allowed"] is True
            assert st2["access_mode"] == "all_authenticated"

            # 3. Both independently provision isolated synthetic demo workspaces
            w1 = await client.post("/api/v1/demo/workspace", headers=j1_hdr)
            w2 = await client.post("/api/v1/demo/workspace", headers=j2_hdr)
            assert w1.status_code == 200 and w2.status_code == 200
            b1, b2 = w1.json(), w2.json()
            assert b1["created"] is True and b2["created"] is True

            d1_org = b1["auth"]["organization"]["id"]
            d2_org = b2["auth"]["organization"]["id"]
            assert d1_org != d2_org
            assert d1_org != j1_real_org and d2_org != j2_real_org

            for body in (b1, b2):
                assert body["summary"]["counts"]["customers"] == 50
                assert body["summary"]["counts"]["invoices"] == 500
                assert body["summary"]["financials"]["total_outstanding"] == "1850000.00"
                assert body["summary"]["financials"]["total_overdue"] == "780000.00"

            d1_hdr = {"Authorization": f"Bearer {b1['auth']['access_token']}"}
            d2_hdr = {"Authorization": f"Bearer {b2['auth']['access_token']}"}

            # 4. Reopening is idempotent (no duplication)
            reopen = (await client.post("/api/v1/demo/workspace", headers=j1_hdr)).json()
            assert reopen["created"] is False
            assert reopen["auth"]["organization"]["id"] == d1_org
            assert reopen["summary"]["counts"]["invoices"] == 500

            # 5. Strict cross-judge isolation & ability to switch back to original org
            assert (
                await client.post(
                    "/api/v1/auth/switch-organization",
                    headers=j1_hdr,
                    json={"organization_id": d2_org},
                )
            ).status_code == 403
            assert (
                await client.post(
                    "/api/v1/auth/switch-organization",
                    headers=j2_hdr,
                    json={"organization_id": d1_org},
                )
            ).status_code == 403
            back_res = await client.post(
                "/api/v1/auth/switch-organization",
                headers=d1_hdr,
                json={"organization_id": j1_real_org},
            )
            assert back_res.status_code == 200
            assert back_res.json()["organization"]["is_demo"] is False

            # 6. Payment simulator enabled in BOTH demo workspaces & blocked on real orgs
            sim1 = (await client.get("/api/v1/simulator/status", headers=d1_hdr)).json()
            sim2 = (await client.get("/api/v1/simulator/status", headers=d2_hdr)).json()
            sim_real = (await client.get("/api/v1/simulator/status", headers=j1_hdr)).json()
            assert sim1["can_create_links"] is True
            assert sim2["can_create_links"] is True
            assert sim_real["can_create_links"] is False

            # 7. Real Razorpay payment link API stays hard-blocked in demo orgs
            links1 = (await client.get("/api/v1/simulator/payment-links", headers=d1_hdr)).json()
            assert len(links1["items"]) >= 3
            sample_inv_id = links1["items"][0]["invoice_id"]
            rzp_blocked = await client.post(
                "/api/v1/recoveriq/payment-links",
                headers=d1_hdr,
                json={"invoice_id": sample_inv_id, "amount": "1000.00"},
            )
            assert rzp_blocked.status_code == 403

            # 8. AI Assistant responds accurately using deterministic grounding (no fake keys)
            conv_res = await client.post(
                "/api/v1/assistant/conversations",
                headers=d1_hdr,
                json={"title": "Judge Eval", "current_route": "/"},
            )
            assert conv_res.status_code == 201, conv_res.text
            conv_id = conv_res.json()["id"]
            asst_res = await client.post(
                f"/api/v1/assistant/conversations/{conv_id}/messages",
                headers=d1_hdr,
                json={"content": "How much money is currently outstanding?", "current_route": "/"},
            )
            assert asst_res.status_code == 200, asst_res.text
            asst_text = str(asst_res.json())
            assert "18,50,000" in asst_text or "1850000" in asst_text

            # 9. Disabling ENABLE_HACKATHON_DEMO still blocks all_authenticated mode
            settings.enable_hackathon_demo = False
            assert (await client.post("/api/v1/demo/workspace", headers=j1_hdr)).status_code == 403
    finally:
        settings.enable_hackathon_demo = orig_enabled
        settings.demo_access_mode = orig_mode
        settings.hackathon_demo_allowed_emails = orig_allowlist
        settings.payment_provider = orig_pay_prov
        settings.payment_mode = orig_pay_mode
        settings.enable_payment_simulator = orig_sim_enabled
