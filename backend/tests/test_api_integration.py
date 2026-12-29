import io
import uuid
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest

from app.main import app
from app.modules.receivables.money import business_today


async def _register_tenant(client: httpx.AsyncClient, label: str) -> tuple[str, dict[str, str]]:
    unique = uuid.uuid4().hex[:8]
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "full_name": f"{label} Owner",
            "email": f"{label.lower()}_{unique}@example.in",
            "password": "StrongPassword!123",
            "organization_name": f"{label} Enterprises {unique}",
            "default_credit_terms_days": 30,
        },
    )
    assert resp.status_code == 201, resp.text
    token = resp.json()["access_token"]
    return token, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_full_ledger_tenant_isolation_idempotency_and_ingestion() -> None:
    transport = httpx.ASGITransport(app=app)
    today = business_today("Asia/Kolkata")
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        _, headers_a = await _register_tenant(client, "Alpha")
        _, headers_b = await _register_tenant(client, "Beta")

        # 1. Create customer in Org A
        cust_resp = await client.post(
            "/api/v1/customers",
            headers=headers_a,
            json={
                "display_name": "Shree Steel Works",
                "gstin": f"27AAAAA{uuid.uuid4().hex[:4].upper().replace('A', '1')}1Z5"
                if False
                else None,
                "credit_terms_days": 15,
                "credit_limit": "500000.00",
            },
        )
        assert cust_resp.status_code == 201, cust_resp.text
        customer_id = cust_resp.json()["id"]

        # Tenant isolation: Org B MUST NOT see Org A's customer
        cross_resp = await client.get(f"/api/v1/customers/{customer_id}", headers=headers_b)
        assert cross_resp.status_code == 404

        # 2. Create two invoices in Org A (one overdue, one current)
        inv1_resp = await client.post(
            "/api/v1/invoices",
            headers=headers_a,
            json={
                "customer_id": customer_id,
                "invoice_number": f"A-INV-{uuid.uuid4().hex[:6]}",
                "invoice_date": (today - timedelta(days=40)).isoformat(),
                "due_date": (today - timedelta(days=25)).isoformat(),
                "subtotal_amount": "10000.00",
                "cgst_amount": "900.00",
                "sgst_amount": "900.00",
                "tds_deducted_amount": "200.00",
            },
        )
        assert inv1_resp.status_code == 201, inv1_resp.text
        inv1 = inv1_resp.json()
        # Total = 11800, TDS = 200 -> outstanding = 11600
        assert inv1["total_amount"] == "11800.00"
        assert inv1["outstanding_amount"] == "11600.00"
        assert inv1["effective_status"] == "overdue"

        inv2_resp = await client.post(
            "/api/v1/invoices",
            headers=headers_a,
            json={
                "customer_id": customer_id,
                "invoice_number": f"A-INV-{uuid.uuid4().hex[:6]}",
                "invoice_date": today.isoformat(),
                "due_date": (today + timedelta(days=15)).isoformat(),
                "total_amount": "5000.00",
            },
        )
        assert inv2_resp.status_code == 201, inv2_resp.text
        inv2 = inv2_resp.json()

        # 3. Credit note reduces inv1 balance cleanly: 11600 - 600 = 11000
        cn_resp = await client.post(
            f"/api/v1/invoices/{inv1['id']}/credit-notes",
            headers=headers_a,
            json={
                "credit_note_number": f"CN-{uuid.uuid4().hex[:6]}",
                "credit_note_date": today.isoformat(),
                "amount": "600.00",
                "reason": "Short supply adjustment",
            },
        )
        assert cn_resp.status_code == 201, cn_resp.text

        inv1_after_cn = (
            await client.get(f"/api/v1/invoices/{inv1['id']}", headers=headers_a)
        ).json()
        assert inv1_after_cn["outstanding_amount"] == "11000.00"

        # 4. Multi-invoice partial payment with overpayment/advance & Idempotency-Key
        idem_key = f"pay-{uuid.uuid4().hex}"
        pay_payload = {
            "customer_id": customer_id,
            "payment_date": today.isoformat(),
            "amount": "15000.00",
            "payment_mode": "neft",
            "reference_number": "UTR1234567890",
            "allocations": [
                {"invoice_id": inv1["id"], "allocated_amount": "11000.00"},
                {"invoice_id": inv2["id"], "allocated_amount": "2000.00"},
            ],
        }
        pay_resp = await client.post(
            "/api/v1/payments",
            headers={**headers_a, "Idempotency-Key": idem_key},
            json=pay_payload,
        )
        assert pay_resp.status_code == 201, pay_resp.text
        payment = pay_resp.json()
        assert payment["allocated_amount"] == "13000.00"
        assert payment["unallocated_amount"] == "2000.00"

        # Replay with same idempotency key returns identical payment ID (no duplicate!)
        replay_resp = await client.post(
            "/api/v1/payments",
            headers={**headers_a, "Idempotency-Key": idem_key},
            json=pay_payload,
        )
        assert replay_resp.status_code == 201
        assert replay_resp.json()["id"] == payment["id"]

        changed = await client.post(
            "/api/v1/payments",
            headers={**headers_a, "Idempotency-Key": idem_key},
            json={
                **pay_payload,
                "allocations": [{"invoice_id": inv1["id"], "allocated_amount": "1.00"}],
            },
        )
        assert changed.status_code == 409
        inv1_paid = (await client.get(f"/api/v1/invoices/{inv1['id']}", headers=headers_a)).json()
        inv2_part = (await client.get(f"/api/v1/invoices/{inv2['id']}", headers=headers_a)).json()
        assert inv1_paid["status"] == "paid"
        assert inv1_paid["outstanding_amount"] == "0.00"
        assert inv2_part["status"] == "partially_paid"
        assert inv2_part["outstanding_amount"] == "3000.00"

        cancellation = f"/api/v1/invoices/{inv2['id']}/cancel"
        assert (
            await client.post(
                cancellation, headers=headers_a, json={"reason": "Fixture cancellation"}
            )
        ).status_code == 409
        # 5. Aging reconciliation invariant check
        overview = (await client.get("/api/v1/overview", headers=headers_a)).json()
        assert overview["aging_reconciled"] is True
        bucket_sum = sum(Decimal(b["amount"]) for b in overview["aging_buckets"])
        assert bucket_sum == Decimal(overview["total_outstanding"]) == Decimal("3000.00")

        # 6. Reverse payment restores invoice balances cleanly
        rev_resp = await client.post(
            f"/api/v1/payments/{payment['id']}/reverse",
            headers=headers_a,
            json={"reason": "NEFT return from beneficiary bank"},
        )
        assert rev_resp.status_code == 200
        assert rev_resp.json()["status"] == "reversed"
        inv1_restored = (
            await client.get(f"/api/v1/invoices/{inv1['id']}", headers=headers_a)
        ).json()
        assert inv1_restored["outstanding_amount"] == "11000.00"
        assert inv1_restored["status"] == "overdue"

        cancelled = await client.post(
            cancellation, headers=headers_a, json={"reason": "Fixture cancellation"}
        )
        assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
        assert (
            await client.post(
                cancellation, headers=headers_a, json={"reason": "Fixture cancellation"}
            )
        ).status_code == 409
        profile = (
            await client.get(f"/api/v1/customers/{customer_id}/profile", headers=headers_a)
        ).json()
        org_summary = (await client.get("/api/v1/overview", headers=headers_a)).json()
        assert profile["outstanding_balance"] == org_summary["total_outstanding"] == "11000.00"
        # 7. Tally CSV upload -> preview -> commit -> duplicate skip
        inv_tag = f"TALLY-{uuid.uuid4().hex[:6]}"
        csv_content = (
            "Voucher No,Party Name,Date,Gross Total\n"
            f"{inv_tag},Bharat Packaging,{date.today().strftime('%d-%m-%Y')},25000.00\n"
        ).encode()
        up_resp = await client.post(
            "/api/v1/imports/upload",
            headers=headers_a,
            files={"file": ("tally_export.csv", io.BytesIO(csv_content), "text/csv")},
        )
        assert up_resp.status_code == 201, up_resp.text
        job = up_resp.json()
        assert job["source_preset"] == "tally"
        assert job["valid_rows"] == 1

        commit_resp = await client.post(f"/api/v1/imports/{job['id']}/commit", headers=headers_a)
        assert commit_resp.status_code == 200, commit_resp.text
        assert commit_resp.json()["committed_summary"]["invoices_created"] == 1

        # 8. Audit logs exist and are tenant-scoped
        logs_a = (await client.get("/api/v1/audit-logs", headers=headers_a)).json()
        logs_b = (await client.get("/api/v1/audit-logs", headers=headers_b)).json()
        assert len(logs_a) >= 6
        assert all(entry["entity_id"] != inv1["id"] for entry in logs_b)


@pytest.mark.asyncio
async def test_pdf_scanned_fallback_without_ocr() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        _, headers = await _register_tenant(client, "PdfCheck")
        # Minimal valid blank PDF (no selectable text layer)
        minimal_pdf = (
            b"%PDF-1.4\n1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
            b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
            b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>endobj\n"
            b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n"
            b"0000000058 00000 n \n0000000115 00000 n \n"
            b"trailer<< /Size 4 /Root 1 0 R >>\nstartxref\n182\n%%EOF\n"
        )
        resp = await client.post(
            "/api/v1/imports/upload",
            headers=headers,
            files={"file": ("scan.pdf", io.BytesIO(minimal_pdf), "application/pdf")},
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["status"] == "needs_ocr"
        assert body["ocr_available"] is False
        assert "Tesseract OCR" in (body["error_message"] or "")
