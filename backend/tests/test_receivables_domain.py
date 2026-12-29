from datetime import date
from decimal import Decimal

import pytest

from app.modules.ingestion.service import auto_map_columns, validate_mapped_rows
from app.modules.receivables.money import aging_bucket, calculate_dpd, to_money


def test_to_money_rejects_float_and_quantizes_decimal() -> None:
    with pytest.raises(TypeError, match="Floating-point"):
        to_money(123.45)  # type: ignore[arg-type]
    assert to_money("1250.5") == Decimal("1250.50")
    assert to_money(Decimal("99.995")) == Decimal("100.00")


def test_aging_buckets_and_dpd_boundaries() -> None:
    today = date(2026, 12, 23)
    assert aging_bucket(date(2026, 12, 23), today, Decimal("100.00")) == "current"
    assert aging_bucket(date(2026, 12, 30), today, Decimal("100.00")) == "current"
    assert calculate_dpd(date(2026, 12, 22), today, Decimal("100.00")) == 1
    assert aging_bucket(date(2026, 12, 22), today, Decimal("100.00")) == "1_30"
    assert aging_bucket(date(2026, 11, 23), today, Decimal("100.00")) == "1_30"
    assert aging_bucket(date(2026, 11, 22), today, Decimal("100.00")) == "31_60"
    assert aging_bucket(date(2026, 9, 24), today, Decimal("100.00")) == "61_90"
    assert aging_bucket(date(2026, 9, 23), today, Decimal("100.00")) == "90_plus"
    assert aging_bucket(date(2026, 1, 1), today, Decimal("0.00")) == "settled"


def test_tally_auto_mapping_and_row_validation() -> None:
    headers = ["Voucher No", "Party Name", "GSTIN/UIN", "Date", "Gross Total", "TDS"]
    mapping, _conf, preset = auto_map_columns(headers)
    assert preset == "tally"
    assert mapping["invoice_number"] == "Voucher No"
    assert mapping["customer_name"] == "Party Name"
    assert mapping["total_amount"] == "Gross Total"

    valid_rows, errors, _dups, _warns = validate_mapped_rows(
        [
            {
                "Voucher No": "INV-101",
                "Party Name": "Apex Traders",
                "GSTIN/UIN": "27AABCU9603R1ZM",
                "Date": "15-11-2026",
                "Gross Total": "₹45,000.00",
                "TDS": "900.00",
            },
            {
                "Voucher No": "",
                "Party Name": "Broken Row Co",
                "GSTIN/UIN": "",
                "Date": "not-a-date",
                "Gross Total": "-10",
                "TDS": "0",
            },
        ],
        mapping,
    )
    assert len(valid_rows) == 1
    assert valid_rows[0]["total_amount"] == "45000.00"
    assert valid_rows[0]["invoice_date"] == "2026-11-15"
    assert len([e for e in errors if e["severity"] == "error"]) == 3
