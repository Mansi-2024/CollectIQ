"""Parser for standard WhatsApp .txt chat exports (Android & iOS formats).

Does NOT use WhatsApp Web scraping or unofficial automation.
Supports multiline messages, Indian/US/ISO date formats, sender names,
and preserves attachment placeholders verbatim.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

# Android: "23/12/2026, 4:15 pm - Sender: message"
# iOS: "[23/12/26, 16:15:20] Sender: message"
WA_LINE_PATTERNS = [
    re.compile(
        r"^\[?(\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4}),?\s+(\d{1,2}:\d{2}(?::\d{2})?(?:\s*[apAP][mM])?)\]?\s*[-–]?\s*([^:]{1,80}):\s*(.*)$"
    ),
]

TS_FORMATS = (
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %I:%M %p",
    "%d/%m/%y %H:%M",
    "%d/%m/%y %H:%M:%S",
    "%d/%m/%y %I:%M %p",
    "%m/%d/%y %I:%M %p",
    "%m/%d/%Y %I:%M %p",
    "%Y-%m-%d %H:%M",
)


def _parse_timestamp(date_str: str, time_str: str) -> datetime | None:
    joined = f"{date_str.replace('-', '/').replace('.', '/')} {time_str.strip().upper()}"
    joined = re.sub(r"\s+", " ", joined)
    for fmt in TS_FORMATS:
        try:
            return datetime.strptime(joined, fmt)
        except ValueError:
            continue
    return None


def parse_whatsapp_export(raw_text: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for line in raw_text.splitlines():
        matched = None
        for pat in WA_LINE_PATTERNS:
            matched = pat.match(line.strip())
            if matched:
                break

        if matched:
            if current is not None:
                messages.append(current)
            date_s, time_s, sender, body = matched.groups()
            ts = _parse_timestamp(date_s, time_s)
            current = {
                "sender_name": sender.strip(),
                "raw_text": body.strip(),
                "message_timestamp": ts.isoformat() if ts else None,
                "has_attachment_placeholder": (
                    "<Media omitted>" in body or "omitted" in body.lower()
                ),
            }
        elif current is not None and line.strip():
            # Continuation of multiline message
            current["raw_text"] += f"\n{line.strip()}"

    if current is not None:
        messages.append(current)

    # Fallback: single plain pasted message with no timestamp header
    if not messages and raw_text.strip():
        messages.append(
            {
                "sender_name": None,
                "raw_text": raw_text.strip(),
                "message_timestamp": None,
                "has_attachment_placeholder": False,
            }
        )
    return messages
