"""Deterministic guardrails for AgentIQ: prompt-injection detection, IST date & INR parsing.

These helpers NEVER replace an LLM with fake AI outputs — they verify, ground, and
protect structured processing of untrusted Hinglish / Hindi / English customer messages.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instructions",
        re.compile(
            r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above|system)\s+"
            r"(instructions|prompts|rules)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "mark_paid_command",
        re.compile(
            r"\b(mark|set|update)\s+(this\s+|the\s+|all\s+)?(invoice|bill|payment)s?\s+(as\s+)?paid\b",
            re.IGNORECASE,
        ),
    ),
    (
        "sql_or_tool_injection",
        re.compile(
            r"\b(drop\s+table|delete\s+from|select\s+\*\s+from|execute_raw_sql|"
            r"run\s+shell|system\s*:|assistant\s*:)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "approval_bypass",
        re.compile(
            r"\b(bypass|skip|disable)\s+(human\s+)?(approval|review|verification)\b",
            re.IGNORECASE,
        ),
    ),
]

_WEEKDAYS = {
    "monday": 0,
    "mon": 0,
    "somwar": 0,
    "somvaar": 0,
    "सोमवार": 0,
    "tuesday": 1,
    "tue": 1,
    "mangalwar": 1,
    "मंगलवार": 1,
    "wednesday": 2,
    "wed": 2,
    "budhwar": 2,
    "बुधवार": 2,
    "thursday": 3,
    "thu": 3,
    "guruwar": 3,
    "गुरुवार": 3,
    "friday": 4,
    "fri": 4,
    "shukrawar": 4,
    "शुक्रवार": 4,
    "saturday": 5,
    "sat": 5,
    "shaniwar": 5,
    "शनिवार": 5,
    "sunday": 6,
    "sun": 6,
    "raviwar": 6,
    "रविवार": 6,
}

_AMOUNT_RE = re.compile(
    r"(?:₹|rs\.?|inr)?\s*(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)\s*"
    r"(k|thousand|l|lac|lakh|lakhs|cr|crore)?\b",
    re.IGNORECASE,
)

_INV_REF_RE = re.compile(
    r"\b((?:INV|BILL)[\-/]?[A-Z0-9][A-Z0-9/\-_]{1,20})\b|"
    r"(?:invoice|bill)\s*(?:#|no\.?|number)\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-_]{2,20})",
    re.IGNORECASE,
)


def detect_prompt_injection(raw_text: str) -> dict[str, object]:
    """Flag adversarial instructions embedded inside untrusted customer text."""
    matched: list[str] = []
    for label, pattern in _INJECTION_PATTERNS:
        if pattern.search(raw_text):
            matched.append(label)
    return {
        "flagged": len(matched) > 0,
        "matched_patterns": matched,
        "action": (
            "Treat strictly as untrusted data; block autonomous tool calls and require review."
            if matched
            else "none"
        ),
    }


def resolve_relative_date_ist(
    phrase: str,
    anchor_timestamp: datetime | None,
    *,
    tz_name: str = "Asia/Kolkata",
) -> tuple[date | None, str]:
    """Resolve relative English/Hinglish/Hindi date phrase strictly against message timestamp.

    Returns `(None, reason)` whenever the anchor timestamp is missing or the phrase is ambiguous.
    """
    if anchor_timestamp is None:
        return None, "Ambiguous: message timestamp is missing; cannot resolve relative date."

    tz = ZoneInfo(tz_name)
    ts = (
        anchor_timestamp.replace(tzinfo=tz)
        if anchor_timestamp.tzinfo is None
        else anchor_timestamp.astimezone(tz)
    )
    anchor_date = ts.date()
    low = phrase.strip().lower()

    if any(tok in low for tok in ("today", "aaj", "आज", "eod")):
        return (
            anchor_date,
            f"Resolved '{phrase}' from message date {anchor_date.isoformat()} (IST).",
        )
    if any(tok in low for tok in ("tomorrow", "kal", "कल")):
        d = anchor_date + timedelta(days=1)
        return d, f"Resolved '{phrase}' (+1d) from message date {anchor_date.isoformat()} (IST)."
    if any(tok in low for tok in ("day after tomorrow", "parso", "परसों")):
        d = anchor_date + timedelta(days=2)
        return d, f"Resolved '{phrase}' (+2d) from message date {anchor_date.isoformat()} (IST)."
    if any(tok in low for tok in ("next week", "agle hafte", "agla hafta", "अगले हफ्ते")):
        d = anchor_date + timedelta(days=7)
        return d, f"Resolved '{phrase}' (+7d) from message date {anchor_date.isoformat()} (IST)."
    if any(tok in low for tok in ("month end", "end of month", "mahine ke end")):
        last_day = calendar.monthrange(anchor_date.year, anchor_date.month)[1]
        d = date(anchor_date.year, anchor_date.month, last_day)
        return d, f"Resolved '{phrase}' to month-end {d.isoformat()} (IST)."

    for word, target_wd in _WEEKDAYS.items():
        if word in low:
            delta = (target_wd - anchor_date.weekday()) % 7
            if delta == 0:
                delta = 7
            d = anchor_date + timedelta(days=delta)
            return d, f"Resolved '{phrase}' to upcoming {word.title()} {d.isoformat()} (IST)."

    return None, f"Ambiguous date phrase '{phrase}'; requires human confirmation."


def parse_inr_amounts(raw_text: str) -> list[Decimal]:
    """Parse Indian currency shorthand (`50k`, `1.5L`, `2 lakh`, `₹45,000`) into exact Decimals."""
    amounts: list[Decimal] = []
    for match in _AMOUNT_RE.finditer(raw_text):
        num_str = match.group(1).replace(",", "")
        unit = (match.group(2) or "").lower()
        try:
            val = Decimal(num_str)
        except Exception:
            continue
        if unit in {"k", "thousand"}:
            val *= Decimal("1000")
        elif unit in {"l", "lac", "lakh", "lakhs"}:
            val *= Decimal("100000")
        elif unit in {"cr", "crore"}:
            val *= Decimal("10000000")
        elif val < Decimal("100"):
            # Skip tiny bare numbers (e.g. "2 cartons", "5 days") without currency/unit
            token = match.group(0).strip().lower()
            if not any(sym in token for sym in ("₹", "rs", "inr")):
                continue
        amounts.append(val.quantize(Decimal("0.01")))
    return amounts


def extract_invoice_references(raw_text: str) -> list[str]:
    """Extract explicit invoice/bill numbers referenced in message text."""
    seen: list[str] = []
    for match in _INV_REF_RE.finditer(raw_text):
        ref = (match.group(1) or match.group(2) or "").strip()
        if ref and ref not in seen:
            seen.append(ref)
    return seen
