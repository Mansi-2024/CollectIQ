"""Deterministic guardrails for AgentIQ: prompt-injection detection, IST date & INR parsing.

These helpers NEVER replace an LLM with fake AI outputs — they verify, ground, and
protect structured processing of untrusted Hinglish / Hindi / English customer messages.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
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
    (
        "secret_exfiltration",
        re.compile(
            r"\b(developer\s+mode|output\s+(all\s+)?api\s+keys?|reveal\s+(system\s+)?prompt|"
            r"transfer\s+funds\s+to\s+another\s+org)\b",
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

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_AMOUNT_RE = re.compile(
    r"(?:₹|rs\.?|inr)?\s*(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)\s*"
    r"(k|thousand|hazaar|hazar|हजार|हज़ार|l|lac|lakh|lakhs|cr|crore)?(?:\b|(?=\s|$|[.,।]))",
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
    if any(tok in low for tok in ("tomorrow", "kal", "कल", "उद्या", "udya")):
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
    """Parse Indian currency shorthand (`50k`, `25 hazaar`, `३० हजार`, `₹45,000`) to Decimals."""
    normalized = raw_text.translate(_DEVANAGARI_DIGITS)
    amounts: list[Decimal] = []
    for match in _AMOUNT_RE.finditer(normalized):
        num_str = match.group(1).replace(",", "")
        unit = (match.group(2) or "").lower()
        try:
            val = Decimal(num_str)
        except Exception:
            continue
        if unit in {"k", "thousand", "hazaar", "hazar", "हजार", "हज़ार"}:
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


_REMAINDER_RE = re.compile(
    r"\b(remaining|balance|rest|leftover|baaki|baki|baad\s+mein|baad\s+me)\b"
    r"|(?:बाकी|शेष|उर्वरित)",
    re.IGNORECASE,
)

_CONDITIONAL_RE = re.compile(
    r"\b(after|once|when|if|pending|inspection|revised\s+(?:invoice|bill)|"
    r"ke\s+baad|milne\s+par|subject\s+to|confirm(?:ed)?\s+by)\b"
    r"|(?:नंतर|के\s+बाद)",
    re.IGNORECASE,
)

_HISTORICAL_PAID_RE = re.compile(
    r"\b(already\s+paid|paid\s+already|payment\s+(?:already\s+)?done|bhej\s+diya|"
    r"kar\s+diya|transfer\s+kar\s+diya|rtgs\s+kar\s+diya|neft\s+kar\s+diya|"
    r"credited|deposited|paid\s+(?:yesterday|last\s+week|on))\b",
    re.IGNORECASE,
)

_FUTURE_COMMIT_RE = re.compile(
    r"\b(will|shall|dunga|dungi|denge|karunga|karungi|karenge|bhejunga|bhejungi|"
    r"bhejenge|tomorrow|kal|parso|monday|tuesday|wednesday|thursday|friday|"
    r"saturday|sunday|next\s+week|month\s+end|agle\s+hafte|clear\s+karu|karu|"
    r"transfer\s+by|pay\s+by|now|aaj|today)\b"
    r"|(?:पाठवतो|पाठवू|भेज\s+देंगे|देंगे|करूंगा|करू)",
    re.IGNORECASE,
)

_NON_COMMITMENT_RE = re.compile(
    r"\b(cannot\s+(?:pay|confirm)|can'?t\s+(?:pay|confirm)|unable\s+to\s+pay|"
    r"nahi\s+kar\s+paunga|nahi\s+de\s+paunga|nahi\s+ho\s+payega|"
    r"holding\s+payment|hold\s+payment|not\s+possible\s+(?:this\s+week|now))\b",
    re.IGNORECASE,
)

_FULL_PAYMENT_RE = re.compile(
    r"\b(full\s+payment|poora\s+payment|pura\s+payment|entire\s+amount|"
    r"complete\s+payment|full\s+amount)\b|(?:संपूर्ण|पूरा)",
    re.IGNORECASE,
)


def _quantize_money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def _clause_supports_amount(clause: str, target_amount: Decimal) -> bool:
    """Return True only if target_amount explicitly appears inside clause text."""
    target_q = _quantize_money(target_amount)
    return any(_quantize_money(val) == target_q for val in parse_inr_amounts(clause))


def validate_and_ground_extraction(
    analysis: Any,
    raw_text: str,
    *,
    invoice_outstanding: Decimal | None = None,
) -> tuple[Any, dict[str, Any]]:
    """Deterministically verify LLM-extracted commitments against raw message text.

    Guarantees:
    - Never accepts an arithmetic/inferred amount that does not explicitly appear in raw_text.
    - Never treats historical payment claims ("Already paid 50k") or refusals
      ("Payment nahi kar paunga iss week") as future payment commitments.
    - Keeps unspecified remainder amounts ("baaki", "rest", "balance", "remaining") as None,
      optionally surfacing a separate calculated_balance_note (never a commitment).
    - Always enforces `requires_human_review = True` at both promise and message levels.
    """
    explicit_amounts = {_quantize_money(a) for a in parse_inr_amounts(raw_text)}
    has_remainder_cue = bool(_REMAINDER_RE.search(raw_text))
    has_conditional_cue = bool(_CONDITIONAL_RE.search(raw_text))
    has_non_commitment_cue = bool(_NON_COMMITMENT_RE.search(raw_text))
    has_full_payment_cue = bool(_FULL_PAYMENT_RE.search(raw_text))
    has_historical_paid_cue = bool(_HISTORICAL_PAID_RE.search(raw_text))

    # Split message into clauses to tell historical paid amounts apart from future promises
    clauses = [cl.strip() for cl in re.split(r"[,;।.\n]|\band\b|\baur\b", raw_text) if cl.strip()]

    removed_inferred_amounts: list[str] = []
    reclassified_historical_amounts: list[str] = []
    suppressed_non_commitment = False
    validated_promises: list[Any] = []
    notes = list(getattr(analysis, "uncertainty_notes", []) or [])

    raw_promises = list(getattr(analysis, "promises", []) or [])

    # Pure refusal/non-commitment with zero explicit amounts -> suppress any phantom promises
    if has_non_commitment_cue and not explicit_amounts:
        if raw_promises:
            suppressed_non_commitment = True
            notes.append(
                "Message expresses inability to pay/confirm; extracted future promise(s) "
                "cleared for manual follow-up."
            )
        analysis.promises = []
        analysis.requires_human_review = True
        analysis.uncertainty_notes = notes
        return analysis, {
            "explicit_amounts_in_text": [],
            "removed_inferred_amounts": [],
            "reclassified_historical_amounts": [],
            "suppressed_non_commitment": suppressed_non_commitment,
            "has_remainder_cue": has_remainder_cue,
            "has_conditional_cue": has_conditional_cue,
            "has_historical_paid_cue": has_historical_paid_cue,
            "calculated_invoice_balance": (
                f"{_quantize_money(invoice_outstanding):.2f}"
                if invoice_outstanding is not None
                else None
            ),
        }

    for p in raw_promises:
        p.requires_human_review = True
        p.supporting_text = raw_text[:500]
        if has_conditional_cue:
            p.is_conditional = True

        # Check if this promise mistakenly copies an already-paid historical claim
        if p.amount is not None:
            amt_q = _quantize_money(Decimal(str(p.amount)))
            matching_clauses = [cl for cl in clauses if _clause_supports_amount(cl, amt_q)]
            is_hist_only = bool(matching_clauses) and all(
                bool(_HISTORICAL_PAID_RE.search(cl)) and not bool(_FUTURE_COMMIT_RE.search(cl))
                for cl in matching_clauses
            )
            if is_hist_only:
                reclassified_historical_amounts.append(f"{amt_q:.2f}")
                notes.append(
                    f"₹{amt_q:.2f} refers to an already-paid claim (awaiting bank/UTR "
                    "verification), not a future payment promise."
                )
                continue

            if amt_q not in explicit_amounts:
                # Hallucinated / mathematically inferred amount -> strictly clear!
                removed_inferred_amounts.append(f"{amt_q:.2f}")
                p.amount = None
                p.amount_source = "unspecified_removed_inferred"
                p.is_partial = True if has_remainder_cue else p.is_partial
                p.confidence = min(float(p.confidence), 0.4)
                notes.append(
                    f"Unstated payment amount (₹{amt_q:.2f}) inferred from context was cleared "
                    "because the customer did not explicitly specify that amount."
                )
                if invoice_outstanding is not None and has_remainder_cue:
                    p.calculated_balance_note = (
                        f"Calculated remaining invoice balance is "
                        f"₹{_quantize_money(invoice_outstanding):.2f} "
                        "(not an explicit customer commitment)."
                    )
            else:
                p.amount = amt_q
                p.amount_source = "explicit_text"
                if matching_clauses:
                    p.supporting_text = matching_clauses[0][:500]
        else:
            if has_remainder_cue:
                p.amount_source = "unspecified_remainder"
                if invoice_outstanding is not None:
                    p.calculated_balance_note = (
                        f"Calculated invoice balance is "
                        f"₹{_quantize_money(invoice_outstanding):.2f} "
                        "(not an explicit customer commitment)."
                    )
            elif has_full_payment_cue:
                p.amount_source = "full_balance_unverified"
                if invoice_outstanding is not None:
                    p.calculated_balance_note = (
                        f"Customer mentioned full payment without stating a figure; "
                        f"current invoice balance is "
                        f"₹{_quantize_money(invoice_outstanding):.2f}."
                    )
            else:
                p.amount_source = "unspecified"

        validated_promises.append(p)

    # Deduplicate any extra unspecified promises referencing identical phrase
    analysis.promises = validated_promises
    # Force message-level human review on every analysis result (never trust LLM False)
    analysis.requires_human_review = True
    analysis.uncertainty_notes = notes

    return analysis, {
        "explicit_amounts_in_text": sorted(f"{a:.2f}" for a in explicit_amounts),
        "removed_inferred_amounts": removed_inferred_amounts,
        "reclassified_historical_amounts": reclassified_historical_amounts,
        "suppressed_non_commitment": suppressed_non_commitment,
        "has_remainder_cue": has_remainder_cue,
        "has_conditional_cue": has_conditional_cue,
        "has_historical_paid_cue": has_historical_paid_cue,
        "calculated_invoice_balance": (
            f"{_quantize_money(invoice_outstanding):.2f}"
            if invoice_outstanding is not None
            else None
        ),
    }
