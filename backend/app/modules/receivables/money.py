from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

MONEY_QUANT = Decimal("0.01")
ZERO = Decimal("0.00")


def to_money(value: Decimal | int | str) -> Decimal:
    """Convert any safe numeric/string representation into quantized NUMERIC(14,2) Decimal."""
    if isinstance(value, float):
        raise TypeError("Floating-point values are forbidden for monetary calculations.")
    return Decimal(str(value)).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def business_today(timezone_name: str = "Asia/Kolkata") -> date:
    """Return the current calendar date in the organization's business timezone."""
    tz = ZoneInfo(timezone_name)
    return datetime.now(UTC).astimezone(tz).date()


def calculate_dpd(due_date: date, as_of_date: date, outstanding_amount: Decimal) -> int:
    if outstanding_amount <= ZERO:
        return 0
    return max(0, (as_of_date - due_date).days)


def aging_bucket(due_date: date, as_of_date: date, outstanding_amount: Decimal) -> str:
    if outstanding_amount <= ZERO:
        return "settled"
    dpd = calculate_dpd(due_date, as_of_date, outstanding_amount)
    if dpd == 0:
        return "current"
    if dpd <= 30:
        return "1_30"
    if dpd <= 60:
        return "31_60"
    if dpd <= 90:
        return "61_90"
    return "90_plus"
