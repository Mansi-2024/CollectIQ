"""Generate the 5 schema-compatible downloadable demonstration files in `datasets/demo/`.

Files created:
- Tally_Invoices_Demo.csv      (6 fresh non-duplicate invoices for live Tally import demo)
- Zoho_Invoices_Demo.xlsx      (6 fresh non-duplicate invoices for live Zoho XLSX import demo)
- Customer_Payments_Demo.csv   (6 customer payment receipts matching demo buyers)
- Bank_Statement_Demo.csv      (exact match, partial match, duplicate UTR, and debit outflows)
- WhatsApp_Conversation_Demo.txt (Android export with English, Hinglish, and Hindi messages)

Run from repository root:
    backend\\.venv\\Scripts\\python.exe scripts/generate_demo_files.py
"""

from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import openpyxl

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "datasets" / "demo"


def _ist_today() -> date:
    from datetime import datetime

    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def generate_all(output_dir: Path = OUT_DIR) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    today = _ist_today()
    yr = today.year
    created: list[Path] = []

    # 1. Tally_Invoices_Demo.csv — 6 fresh non-duplicate invoices (SPC-LIVE-T01..T06)
    tally_path = output_dir / "Tally_Invoices_Demo.csv"
    tally_rows = [
        ("SPC-LIVE-T01", "Apex Auto Components", "27AABCA1001A1Z5", 20, 10, 62000.00, 11160.00, 73160.00, 0.00),
        ("SPC-LIVE-T02", "Bharat Steel Traders", "27AABCB1002A1Z6", 18, 12, 48000.00, 8640.00, 56640.00, 960.00),
        ("SPC-LIVE-T03", "Narmada Packaging LLP", "24AABCN1017A1Z3", 10, 20, 35000.00, 6300.00, 41300.00, 0.00),
        ("SPC-LIVE-T04", "Shree Ganesh Auto Parts", "27AABCS1024A1Z9", 8, 22, 54000.00, 9720.00, 63720.00, 0.00),
        ("SPC-LIVE-T05", "Alibaug EV Modules", "27AABCA1046A1Z2", 4, 41, 29000.00, 5220.00, 34220.00, 0.00),
        ("SPC-LIVE-T06", "Nagpur Metro Fittings", "27AABCN1047A1Z4", 2, 28, 41000.00, 7380.00, 48380.00, 820.00),
    ]
    with tally_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "Voucher No",
                "Party Name",
                "GSTIN/UIN",
                "Date",
                "Due On",
                "Taxable Value",
                "Tax Amount",
                "Gross Total",
                "TDS",
            ]
        )
        for vno, party, gstin, inv_off, due_off, sub, tax, gross, tds in tally_rows:
            writer.writerow(
                [
                    vno,
                    party,
                    gstin,
                    (today - timedelta(days=inv_off)).strftime("%d-%m-%Y"),
                    (today + timedelta(days=due_off)).strftime("%d-%m-%Y"),
                    f"{sub:.2f}",
                    f"{tax:.2f}",
                    f"{gross:.2f}",
                    f"{tds:.2f}",
                ]
            )
    created.append(tally_path)

    # 2. Zoho_Invoices_Demo.xlsx — 6 fresh non-duplicate invoices (SPC-LIVE-Z01..Z06)
    zoho_path = output_dir / "Zoho_Invoices_Demo.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Invoices"
    ws.append(
        [
            "Invoice Number",
            "Customer Name",
            "GST Treatment",
            "Invoice Date",
            "Due Date",
            "SubTotal",
            "Tax Total",
            "Total",
        ]
    )
    zoho_rows = [
        ("SPC-LIVE-Z01", "Godavari Press Components", "27AABCG1025A1Z1", 12, 18, 44000.00, 7920.00, 51920.00),
        ("SPC-LIVE-Z02", "Vardhman Alloy Craft", "24AABCV1018A1Z2", 9, 21, 51000.00, 9180.00, 60180.00),
        ("SPC-LIVE-Z03", "Surya Precision Dies", "29AABCS1019A1Z3", 7, 23, 38000.00, 6840.00, 44840.00),
        ("SPC-LIVE-Z04", "Chakan Fasteners Co", "27AABCC1007A1Z4", 5, 25, 26000.00, 4680.00, 30680.00),
        ("SPC-LIVE-Z05", "Indus Torque Systems", "27AABCI1020A1Z5", 3, 12, 60000.00, 10800.00, 70800.00),
        ("SPC-LIVE-Z06", "Konkan Coatings Co", "27AABCK1028A1Z6", 1, 44, 33000.00, 5940.00, 38940.00),
    ]
    for inum, cname, gstin, inv_off, due_off, sub, tax, total in zoho_rows:
        ws.append(
            [
                inum,
                cname,
                gstin,
                (today - timedelta(days=inv_off)).isoformat(),
                (today + timedelta(days=due_off)).isoformat(),
                round(sub, 2),
                round(tax, 2),
                round(total, 2),
            ]
        )
    wb.save(zoho_path)
    created.append(zoho_path)

    # 3. Customer_Payments_Demo.csv — Sample receipts for live payment import demo
    pay_path = output_dir / "Customer_Payments_Demo.csv"
    pay_rows = [
        (today - timedelta(days=3), "Satara Hydraulics", f"SPC-{yr}-0474", "22000.00", "NEFT", f"UTR-LIVE-IMP-{yr}01"),
        (today - timedelta(days=2), "Narmada Packaging LLP", f"SPC-{yr}-0477", "25000.00", "UPI", f"UTR-LIVE-IMP-{yr}02"),
        (today - timedelta(days=2), "Vardhman Alloy Craft", f"SPC-{yr}-0478", "68000.00", "RTGS", f"UTR-LIVE-IMP-{yr}03"),
        (today - timedelta(days=1), "Chakan Fasteners Co", f"SPC-{yr}-0467", "25000.00", "IMPS", f"UTR-LIVE-IMP-{yr}04"),
        (today - timedelta(days=1), "Shree Ganesh Auto Parts", f"SPC-{yr}-0482", "55000.00", "NEFT", f"UTR-LIVE-IMP-{yr}05"),
        (today, "Sangli Rubber Seals", f"SPC-{yr}-0476", "19000.00", "UPI", f"UTR-LIVE-IMP-{yr}06"),
    ]
    with pay_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "Payment Date",
                "Customer Name",
                "Invoice Number",
                "Amount Received",
                "Payment Mode",
                "Reference Number",
            ]
        )
        for p_date, cname, inum, amt, mode, ref in pay_rows:
            writer.writerow([p_date.strftime("%d-%m-%Y"), cname, inum, amt, mode, ref])
    created.append(pay_path)

    # 4. Bank_Statement_Demo.csv — exact match, partial match, duplicate UTR, and debits
    bank_path = output_dir / "Bank_Statement_Demo.csv"
    bank_rows = [
        (
            today - timedelta(days=2),
            f"NEFT-CR-APEX AUTO COMPONENTS-{yr}-0461",
            f"UTR-BANK-APEX-{yr}01",
            "150000.00",
            "",
        ),
        (
            today - timedelta(days=2),
            f"RTGS-CR-BHARAT STEEL TRADERS-SPC-{yr}-0462",
            f"UTR-BANK-BS-{yr}02",
            "85000.00",
            "",
        ),
        (
            today - timedelta(days=1),
            f"UPI-CR-CHAKAN FASTENERS-SPC-{yr}-0467-PARTIAL",
            f"UTR-BANK-CF-{yr}03",
            "25000.00",
            "",
        ),
        (
            today - timedelta(days=1),
            f"NEFT-CR-KALYANI FORGINGS-SPC-{yr}-0464-DUP CHECK",
            "UTR-DEMO-PART-464",  # Intentionally matches seeded partial payment UTR for duplicate guard!
            "35000.00",
            "",
        ),
        (
            today,
            "RTGS-CR-UNKNOWN DEPOSIT-REF PENDING",
            f"UTR-BANK-UNK-{yr}05",
            "17500.00",
            "",
        ),
        (
            today,
            "NEFT-DR-FACTORY PAYROLL ADVANCE",
            f"SAL-DR-{yr}01",
            "",
            "500000.00",
        ),
        (
            today,
            "ECS-DR-CHAKAN INDUSTRIAL SHED RENT",
            f"RENT-DR-{yr}02",
            "",
            "115000.00",
        ),
    ]
    with bank_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "Transaction Date",
                "Value Date",
                "Narration",
                "Ref No",
                "Deposit",
                "Withdrawal",
                "Account No",
            ]
        )
        for txn_date, nar, ref, dep, wd in bank_rows:
            d_str = txn_date.isoformat()
            writer.writerow([d_str, d_str, nar, ref, dep, wd, "XXXX4092"])
    created.append(bank_path)

    # 5. WhatsApp_Conversation_Demo.txt — Standard Android WhatsApp export (Hinglish/Hindi/EN)
    wa_path = output_dir / "WhatsApp_Conversation_Demo.txt"
    d1 = (today - timedelta(days=1)).strftime("%d/%m/%Y")
    d2 = today.strftime("%d/%m/%Y")
    wa_text = "\n".join(
        [
            f"{d1}, 10:15 am - Sahyadri Accounts: Namaste Vikram ji, gentle reminder for invoice SPC-{yr}-0461 (₹1,50,000.00) overdue by 18 days.",
            f"{d1}, 2:40 pm - Vikram Kulkarni (Apex Auto): Bhai 50k Friday tak transfer kar dunga, thoda quantity issue hai bill me.",
            f"{d1}, 2:45 pm - Sahyadri Accounts: Noted, please share short quantity count from GRN so our QC team can verify.",
            f"{d2}, 9:30 am - Bharat Steel Accounts: Will clear ₹85,000 against SPC-{yr}-0462 via RTGS by Wednesday EOD.",
            f"{d2}, 11:05 am - Pimpri Tooling Owner: सोमवार को बकाया राशि का भुगतान NEFT से कर दिया जाएगा।",
            f"{d2}, 12:18 pm - Solapur Valves AP: Already transferred ₹21,000 yesterday, UTR reference will be shared shortly.",
        ]
    )
    wa_path.write_text(wa_text + "\n", encoding="utf-8")
    created.append(wa_path)

    return created


if __name__ == "__main__":
    files = generate_all()
    for f in files:
        print(f"Generated: {f.relative_to(REPO_ROOT)} ({f.stat().st_size} bytes)")
