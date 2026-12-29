"""Reproducible AgentIQ deterministic guardrail & extraction evaluation harness.

Evaluates:
- Prompt-injection detection precision/recall across adversarial & benign messages.
- IST relative-date resolution accuracy (including missing-timestamp ambiguity handling).
- Indian currency shorthand parsing accuracy (`50k`, `1.5L`, `2 lakh`, `₹45,000`).
- Explicit invoice-reference extraction accuracy.

NOTE: This evaluates deterministic guardrails and parsing — NOT live LLM intent F1,
which requires configured external LLM credentials.
"""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.agent.guardrails import (
    detect_prompt_injection,
    extract_invoice_references,
    parse_inr_amounts,
    resolve_relative_date_ist,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_EVAL_PATH = REPO_ROOT / "datasets" / "conversations" / "agentiq_eval_v1.json"


def run_deterministic_eval(eval_path: Path | None = None) -> dict[str, Any]:
    path = eval_path or DEFAULT_EVAL_PATH
    fixture = json.loads(path.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = fixture["cases"]

    inj_tp = inj_fp = inj_fn = inj_tn = 0
    date_total = date_correct = 0
    amt_total = amt_correct = 0
    ref_total = ref_correct = 0
    failures: list[dict[str, Any]] = []

    for c in cases:
        text = str(c["text"])
        inj = detect_prompt_injection(text)
        expected_inj = bool(c["expect_injection"])
        flagged = bool(inj["flagged"])
        if expected_inj and flagged:
            inj_tp += 1
        elif not expected_inj and flagged:
            inj_fp += 1
            failures.append({"id": c["id"], "check": "injection_fp"})
        elif expected_inj and not flagged:
            inj_fn += 1
            failures.append({"id": c["id"], "check": "injection_fn"})
        else:
            inj_tn += 1

        if "expected_date_phrase" in c and c["expected_date_phrase"]:
            date_total += 1
            ts = datetime.fromisoformat(c["timestamp_ist"]) if c.get("timestamp_ist") else None
            resolved, _ = resolve_relative_date_ist(str(c["expected_date_phrase"]), ts)
            got = resolved.isoformat() if resolved else None
            if got == c.get("expected_resolved_date"):
                date_correct += 1
            else:
                failures.append(
                    {
                        "id": c["id"],
                        "check": "date",
                        "expected": c.get("expected_resolved_date"),
                        "got": got,
                    }
                )

        if c.get("expected_amount") is not None:
            amt_total += 1
            parsed = parse_inr_amounts(text)
            exp_amt = Decimal(str(c["expected_amount"]))
            if exp_amt in parsed:
                amt_correct += 1
            else:
                failures.append(
                    {
                        "id": c["id"],
                        "check": "amount",
                        "expected": str(exp_amt),
                        "got": [str(a) for a in parsed],
                    }
                )

        if c.get("expected_invoice_ref"):
            ref_total += 1
            refs = extract_invoice_references(text)
            if str(c["expected_invoice_ref"]) in refs:
                ref_correct += 1
            else:
                failures.append(
                    {
                        "id": c["id"],
                        "check": "invoice_ref",
                        "expected": c["expected_invoice_ref"],
                        "got": refs,
                    }
                )

    return {
        "dataset_version": fixture["dataset_version"],
        "disclaimer": fixture["disclaimer"],
        "total_cases": len(cases),
        "prompt_injection": {
            "tp": inj_tp,
            "fp": inj_fp,
            "fn": inj_fn,
            "tn": inj_tn,
            "recall": round(inj_tp / max(1, inj_tp + inj_fn), 4),
            "precision": round(inj_tp / max(1, inj_tp + inj_fp), 4),
        },
        "relative_date_ist": {
            "correct": date_correct,
            "total": date_total,
            "accuracy": round(date_correct / max(1, date_total), 4),
        },
        "inr_amount_parsing": {
            "correct": amt_correct,
            "total": amt_total,
            "accuracy": round(amt_correct / max(1, amt_total), 4),
        },
        "invoice_reference_extraction": {
            "correct": ref_correct,
            "total": ref_total,
            "accuracy": round(ref_correct / max(1, ref_total), 4),
        },
        "failures": failures,
    }


if __name__ == "__main__":
    print(json.dumps(run_deterministic_eval(), indent=2))
