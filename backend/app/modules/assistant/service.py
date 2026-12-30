"""Ask CollectIQ Hybrid AI Agent, Multilingual Router & Action Gates.

Design invariants:
- Scopes EVERY conversation, message, proposal, and tool call to `(organization_id, user_id)`.
- Grounded numbers come strictly from validated backend tool results — NEVER from LLM math.
- Safe hybrid architecture:
  - When an LLM provider (e.g. Gemini) is configured, it interprets natural-language intent,
    handles multilingual phrasing (English/Hindi/Hinglish/Marathi), resolves ambiguity, selects
    allowlisted backend tools (max 4/turn), and synthesizes explanations strictly from verified
    tool JSON (`provider_name='gemini_hybrid'`).
  - When AI is unconfigured, times out, or hits quota, Ask CollectIQ falls back cleanly and
    honestly to deterministic tool routing (`provider_name='deterministic_tools'`).
- Consequential actions NEVER execute automatically — they create `AssistantActionProposal`
  records bound by SHA-256 hash + expiration requiring explicit `confirm_action_proposal()`.
- Prompt-injection patterns inside untrusted messages are blocked immediately.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.guardrails import (
    detect_prompt_injection,
    parse_inr_amounts,
    resolve_relative_date_ist,
)
from app.agent.providers.base import get_llm_provider
from app.core.exceptions import CollectIQError, ConflictError, NotFoundError
from app.models.agent_recovery import CollectionTask
from app.models.phase_e import (
    AssistantActionProposal,
    AssistantConversation,
    AssistantMessage,
)
from app.models.receivables import Customer
from app.modules.assistant.hybrid import plan_with_llm, synthesize_with_llm
from app.modules.assistant.tools import execute_tool
from app.modules.finance.cashflow_math import format_display_date, format_inr
from app.modules.planner.service import create_collection_goal
from app.modules.receivables.money import ZERO, business_today, to_money
from app.services.audit import record_audit_log

MAX_MESSAGE_LEN = 2000

_DEVANAGARI_AMOUNT_PHRASES: list[tuple[str, Decimal]] = [
    ("ढाई लाख", Decimal("250000.00")),
    ("डेढ़ लाख", Decimal("150000.00")),
    ("पन्नास हजार", Decimal("50000.00")),
    ("पचास हजार", Decimal("50000.00")),
    ("पाच लाख", Decimal("500000.00")),
    ("पांच लाख", Decimal("500000.00")),
    ("तीन लाख", Decimal("300000.00")),
]


def _payload_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _parse_amounts_multilingual(text: str) -> list[Decimal]:
    found: list[Decimal] = []
    for phrase, val in _DEVANAGARI_AMOUNT_PHRASES:
        if phrase in text:
            found.append(val)
    found.extend(parse_inr_amounts(text))
    return found


def _extract_advance_pct(text: str) -> Decimal | None:
    m = re.search(r"(\d{1,3}(?:\.\d{1,2})?)\s*(?:%|percent|per\s*cent|pratishat)", text, re.I)
    if not m:
        return None
    val = Decimal(m.group(1))
    if Decimal("0") <= val <= Decimal("100"):
        return val
    return None


def _extract_terms_days(text: str) -> int | None:
    m = re.search(r"\b(\d{1,3})\s*(?:-|\s)?(?:day|days|din)\b", text, re.I)
    if not m:
        return None
    val = int(m.group(1))
    if 0 <= val <= 365:
        return val
    return None


def _detect_language_hint(text: str) -> str:
    marathi_markers = ("आहे", "माझे", "किती", "उशिरा", "आठवड्यात", "पगारासाठी", "मला")
    if any(ch in text for ch in marathi_markers):
        return "marathi"
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return "hindi"
    low = text.lower()
    if any(
        w in low
        for w in (
            "kitna",
            "paisa",
            "mera",
            "mujhe",
            "kisko",
            "nahi",
            "karu",
            "baar",
            "chahiye",
            "atka",
        )
    ):
        return "hinglish"
    return "english"


def _find_matching_customer(
    db: Session,
    organization_id: UUID,
    text: str,
    fallback_customer_id: str | None = None,
) -> Customer | None:
    low = text.lower()
    all_custs = (
        db.execute(select(Customer).where(Customer.organization_id == organization_id))
        .scalars()
        .all()
    )
    best: Customer | None = None
    best_len = 0
    for c in all_custs:
        name_low = c.display_name.lower()
        first_two = " ".join(name_low.split()[:2])
        if name_low in low and len(name_low) > best_len:
            best = c
            best_len = len(name_low)
        elif len(first_two) >= 5 and first_two in low and len(first_two) > best_len:
            best = c
            best_len = len(first_two)
    if best is not None:
        return best
    if fallback_customer_id:
        try:
            fid = UUID(fallback_customer_id)
            return db.execute(
                select(Customer).where(
                    Customer.id == fid, Customer.organization_id == organization_id
                )
            ).scalar_one_or_none()
        except Exception:
            return None
    return None


def get_suggested_prompts(route: str = "/") -> list[str]:
    r = (route or "/").lower()
    if r.startswith("/customers") or r.startswith("/check-before-selling"):
        return [
            "Which customers are getting slower at paying?",
            "Check a new order of ₹5 lakh.",
            "How much advance keeps exposure under ₹5 lakh?",
        ]
    if r.startswith("/disputes"):
        return [
            "How much money is under dispute?",
            "Show open payment issues.",
            "What is the difference between outstanding and overdue?",
        ]
    if r.startswith("/cashiq"):
        return [
            "I have to pay ₹5 lakh in salaries next Friday. Will I have enough money?",
            "How much money is expected this week?",
            "Mujhe Friday tak 3 lakh collect karne hai.",
        ]
    if r.startswith("/payments") or r.startswith("/reconciliation"):
        return [
            "A customer says they already paid. What should I do?",
            "Show recent received payments.",
            "Which promises have been missed?",
        ]
    return [
        "Give me today's business summary.",
        "How much money do customers owe me?",
        "Iss week kitna paisa aane wala hai?",
        "Which customers are getting slower at paying?",
    ]


def create_conversation(
    db: Session,
    *,
    organization_id: UUID,
    user_id: UUID,
    title: str = "New conversation",
    context: dict[str, Any] | None = None,
) -> AssistantConversation:
    conv = AssistantConversation(
        organization_id=organization_id,
        user_id=user_id,
        title=title.strip()[:160] or "New conversation",
        context_json=context or {},
        last_message_at=datetime.now(UTC),
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def list_conversations(
    db: Session,
    *,
    organization_id: UUID,
    user_id: UUID,
    limit: int = 20,
) -> list[dict[str, Any]]:
    rows = (
        db.execute(
            select(AssistantConversation)
            .where(
                AssistantConversation.organization_id == organization_id,
                AssistantConversation.user_id == user_id,
                AssistantConversation.is_archived.is_(False),
            )
            .order_by(AssistantConversation.last_message_at.desc())
            .limit(max(1, min(50, limit)))
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(c.id),
            "title": c.title,
            "last_message_at": c.last_message_at.isoformat(),
            "created_at": c.created_at.isoformat(),
        }
        for c in rows
    ]


def get_conversation_detail(
    db: Session,
    *,
    organization_id: UUID,
    user_id: UUID,
    conversation_id: UUID,
) -> dict[str, Any]:
    conv = db.execute(
        select(AssistantConversation).where(
            AssistantConversation.id == conversation_id,
            AssistantConversation.organization_id == organization_id,
            AssistantConversation.user_id == user_id,
        )
    ).scalar_one_or_none()
    if conv is None:
        raise NotFoundError("Conversation not found.")
    msgs = (
        db.execute(
            select(AssistantMessage)
            .where(
                AssistantMessage.organization_id == organization_id,
                AssistantMessage.conversation_id == conv.id,
            )
            .order_by(AssistantMessage.created_at.asc())
        )
        .scalars()
        .all()
    )
    return {
        "id": str(conv.id),
        "title": conv.title,
        "last_message_at": conv.last_message_at.isoformat(),
        "messages": [
            {
                "id": str(m.id),
                "role": m.role,
                "content": m.content,
                "response_type": m.response_type,
                "structured": m.structured_json,
                "provider_name": m.provider_name,
                "data_as_of": m.data_as_of.isoformat() if m.data_as_of else None,
                "created_at": m.created_at.isoformat(),
            }
            for m in msgs
        ],
    }


def _create_action_proposal(
    db: Session,
    *,
    organization_id: UUID,
    user_id: UUID,
    conversation_id: UUID,
    action_type: str,
    preview_title: str,
    preview_summary: str,
    payload: dict[str, Any],
    risk_level: str = "medium",
) -> dict[str, Any]:
    prop = AssistantActionProposal(
        organization_id=organization_id,
        user_id=user_id,
        conversation_id=conversation_id,
        action_type=action_type,
        preview_title=preview_title[:180],
        preview_summary=preview_summary,
        payload_json=payload,
        payload_sha256=_payload_hash(payload),
        risk_level=risk_level,
        status="pending",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    db.add(prop)
    db.flush()
    return {
        "id": str(prop.id),
        "action_type": prop.action_type,
        "preview_title": prop.preview_title,
        "preview_summary": prop.preview_summary,
        "status": prop.status,
        "expires_at": prop.expires_at.isoformat(),
        "requires_confirmation": True,
    }


def _extract_structured_from_tool_results(
    db: Session,
    *,
    organization_id: UUID,
    user_id: UUID,
    conversation_id: UUID,
    tool_results: dict[str, Any],
    conv_ctx: dict[str, Any],
) -> tuple[
    list[dict[str, str]],
    list[dict[str, Any]],
    list[dict[str, str]],
    list[dict[str, Any]],
]:
    """Deterministically build UI metrics, tables, sources & action proposals from tool JSON."""
    metrics: list[dict[str, str]] = []
    tables: list[dict[str, Any]] = []
    sources: list[dict[str, str]] = []
    suggested_actions: list[dict[str, Any]] = []
    seen_routes: set[str] = set()

    def add_source(label: str, route: str) -> None:
        if route not in seen_routes:
            seen_routes.add(route)
            sources.append({"label": label, "route": route})

    for tname, res in tool_results.items():
        if not isinstance(res, dict) or res.get("error"):
            continue
        if tname in {"get_business_summary", "get_outstanding_summary", "get_overdue_summary"}:
            if "total_outstanding" in res:
                metrics.append(
                    {
                        "label": "Total outstanding",
                        "value": format_inr(Decimal(res["total_outstanding"])),
                    }
                )
            if "total_overdue" in res:
                metrics.append(
                    {
                        "label": "Overdue",
                        "value": format_inr(Decimal(res["total_overdue"])),
                    }
                )
            if "expected_this_week" in res:
                metrics.append(
                    {
                        "label": "Expected this week",
                        "value": format_inr(Decimal(res["expected_this_week"])),
                    }
                )
            if "open_disputes_count" in res:
                metrics.append({"label": "Open issues", "value": str(res["open_disputes_count"])})
            top = res.get("top_overdue_customers") or res.get("top_customers") or []
            if top:
                conv_ctx["last_customer_id"] = top[0]["customer_id"]
                conv_ctx["last_customer_name"] = top[0]["customer_name"]
                amt_key = "overdue_amount" if "overdue_amount" in top[0] else "outstanding_amount"
                tables.append(
                    {
                        "title": "Top customers by balance",
                        "columns": ["Customer", "Amount"],
                        "rows": [
                            [c["customer_name"], format_inr(Decimal(c[amt_key]))] for c in top[:5]
                        ],
                    }
                )
            add_source("View invoices", "/invoices")

        elif tname in {"get_cashflow_forecast", "get_cash_shortfall"}:
            if res.get("expected_this_week") is not None:
                metrics.append(
                    {
                        "label": "Expected this week (est.)",
                        "value": format_inr(Decimal(res["expected_this_week"])),
                    }
                )
            if res.get("total_upcoming_obligations") is not None:
                metrics.append(
                    {
                        "label": "Upcoming expenses",
                        "value": format_inr(Decimal(res["total_upcoming_obligations"])),
                    }
                )
            if (
                res.get("peak_shortfall_amount") is not None
                and Decimal(str(res["peak_shortfall_amount"])) > ZERO
            ):
                metrics.append(
                    {
                        "label": "Peak shortage (est.)",
                        "value": format_inr(Decimal(res["peak_shortfall_amount"])),
                    }
                )
            add_source("Open Cash Flow", "/cashiq")

        elif tname == "get_open_disputes" and "summary" in res:
            s = res["summary"]
            metrics.append({"label": "Open issues", "value": str(s["open_issues_count"])})
            metrics.append(
                {
                    "label": "Under dispute",
                    "value": format_inr(Decimal(s["amount_under_dispute"])),
                }
            )
            items = res.get("items") or []
            if items:
                conv_ctx["last_dispute_id"] = items[0]["id"]
                tables.append(
                    {
                        "title": "Payment issues",
                        "columns": ["Customer", "Status", "Disputed"],
                        "rows": [
                            [
                                i.get("customer_name", "-"),
                                i.get("status", "-").replace("_", " "),
                                format_inr(Decimal(i["disputed_amount"]))
                                if i.get("disputed_amount")
                                else "Needs review",
                            ]
                            for i in items[:5]
                        ],
                    }
                )
            add_source("Open Payment issues", "/disputes")

        elif tname == "assess_proposed_order":
            if res.get("customer_id"):
                conv_ctx["last_customer_id"] = res["customer_id"]
                conv_ctx["last_customer_name"] = res["customer_name"]
            conv_ctx["last_order_amount"] = res["proposed_order_amount"]
            conv_ctx["last_terms_days"] = res["proposed_payment_terms_days"]
            conv_ctx["last_advance_pct"] = res["advance_pct"]
            metrics.extend(
                [
                    {
                        "label": "Existing outstanding",
                        "value": format_inr(Decimal(res["current_outstanding"])),
                    },
                    {
                        "label": "Combined exposure",
                        "value": format_inr(Decimal(res["combined_exposure"])),
                    },
                    {
                        "label": "Advance amount",
                        "value": format_inr(Decimal(res["advance_amount"])),
                    },
                ]
            )
            tables.append(
                {
                    "title": "Advance scenarios",
                    "columns": ["Scenario", "Advance", "Combined exposure"],
                    "rows": [
                        [
                            sc["label"],
                            format_inr(Decimal(sc["advance_amount"])),
                            format_inr(Decimal(sc["combined_exposure"])),
                        ]
                        for sc in res.get("scenarios", [])[:5]
                    ],
                }
            )
            add_source("Open Check Before Selling", "/check-before-selling")

        elif tname == "calculate_required_advance":
            metrics.extend(
                [
                    {
                        "label": "Current outstanding",
                        "value": format_inr(Decimal(res["current_outstanding"])),
                    },
                    {
                        "label": "Minimum advance",
                        "value": format_inr(Decimal(res["minimum_required_advance"])),
                    },
                ]
            )
            add_source("Open Check Before Selling", "/check-before-selling")

        elif tname == "get_customer_payment_behaviour" and res.get("alerts"):
            tables.append(
                {
                    "title": "Slower-paying customers",
                    "columns": ["Customer", "Change", "Outstanding"],
                    "rows": [
                        [
                            a["customer_name"],
                            f"+{a['drift_delta_days']}d",
                            format_inr(Decimal(a["outstanding_balance"])),
                        ]
                        for a in res["alerts"][:5]
                    ],
                }
            )
            add_source("View Payment behaviour", "/customeriq")

        elif tname in {"get_broken_promises", "get_payment_commitments"} and res.get("commitments"):
            tables.append(
                {
                    "title": "Payment promises",
                    "columns": ["Customer", "Amount", "Status"],
                    "rows": [
                        [
                            c["customer_name"],
                            format_inr(Decimal(c["promised_amount"]))
                            if c.get("promised_amount")
                            else "-",
                            c["status"].replace("_", " "),
                        ]
                        for c in res["commitments"][:5]
                    ],
                }
            )
            add_source("Open Payment promises", "/promises")

        elif tname in {"get_overdue_invoices", "search_invoices"} and res.get("invoices"):
            tables.append(
                {
                    "title": "Invoices",
                    "columns": ["Invoice", "Customer", "Balance"],
                    "rows": [
                        [
                            i["invoice_number"],
                            i["customer_name"],
                            format_inr(Decimal(i["outstanding_amount"])),
                        ]
                        for i in res["invoices"][:5]
                    ],
                }
            )
            add_source("View invoices", "/invoices")

        elif tname == "get_received_payments":
            metrics.append(
                {
                    "label": "Recent received (top 10)",
                    "value": format_inr(Decimal(res["recent_total"])),
                }
            )
            add_source("View received payments", "/payments")

        elif tname == "get_upcoming_obligations" and res.get("obligations"):
            tables.append(
                {
                    "title": "Upcoming expenses",
                    "columns": ["Expense", "Due", "Amount"],
                    "rows": [
                        [
                            o["name"],
                            o["due_date"],
                            format_inr(Decimal(o["amount"])),
                        ]
                        for o in res["obligations"][:5]
                    ],
                }
            )
            add_source("Open Cash Flow", "/cashiq")

        elif tname == "get_collection_goal_progress":
            add_source("Open Collection Planner", "/cashiq?tab=planner")

        elif tname == "preview_collection_goal":
            bd = res.get("breakdown", {})
            if bd.get("additional_cash_required") is not None:
                metrics.append(
                    {
                        "label": "Additional gap",
                        "value": format_inr(Decimal(bd["additional_cash_required"])),
                    }
                )
            add_source("Open Collection Planner", "/cashiq?tab=planner")

        elif (
            tname in {"propose_collection_goal", "propose_collection_task"}
            and res.get("status") == "proposal_ready"
        ):
            p = res["payload"]
            if res["action_type"] == "create_collection_goal":
                suggested_actions.append(
                    _create_action_proposal(
                        db,
                        organization_id=organization_id,
                        user_id=user_id,
                        conversation_id=conversation_id,
                        action_type="create_collection_goal",
                        preview_title=(
                            f"Create collection goal: {format_inr(Decimal(p['target_amount']))}"
                        ),
                        preview_summary=(
                            f"Target {format_inr(Decimal(p['target_amount']))} by {p['deadline']}."
                        ),
                        payload=p,
                    )
                )
            elif res["action_type"] == "create_collection_task":
                suggested_actions.append(
                    _create_action_proposal(
                        db,
                        organization_id=organization_id,
                        user_id=user_id,
                        conversation_id=conversation_id,
                        action_type="create_collection_task",
                        preview_title=f"Create follow-up task: {p['customer_name']}",
                        preview_summary=p["title"],
                        payload={
                            "customer_id": p["customer_id"],
                            "title": p["title"],
                        },
                    )
                )

    dedup_metrics: list[dict[str, str]] = []
    seen_labels: set[str] = set()
    for mt in metrics:
        if mt["label"] not in seen_labels:
            seen_labels.add(mt["label"])
            dedup_metrics.append(mt)
    return dedup_metrics[:6], tables[:3], sources[:4], suggested_actions


def handle_user_message(
    db: Session,
    *,
    organization_id: UUID,
    user_id: UUID,
    conversation_id: UUID,
    content: str,
    current_route: str = "/",
    timezone_name: str = "Asia/Kolkata",
    use_llm: bool = True,
) -> dict[str, Any]:
    conv = db.execute(
        select(AssistantConversation).where(
            AssistantConversation.id == conversation_id,
            AssistantConversation.organization_id == organization_id,
            AssistantConversation.user_id == user_id,
        )
    ).scalar_one_or_none()
    if conv is None:
        raise NotFoundError("Conversation not found.")

    clean_text = (content or "").strip()[:MAX_MESSAGE_LEN]
    if not clean_text:
        raise CollectIQError("Message cannot be empty.", status_code=422)

    now_utc = datetime.now(UTC)
    today = business_today(timezone_name)
    conv_ctx = dict(conv.context_json or {})

    # Load compact prior turns for multi-turn LLM context BEFORE adding the new message
    prior_msgs = (
        db.execute(
            select(AssistantMessage)
            .where(
                AssistantMessage.organization_id == organization_id,
                AssistantMessage.conversation_id == conv.id,
            )
            .order_by(AssistantMessage.created_at.desc())
            .limit(6)
        )
        .scalars()
        .all()
    )
    recent_turns = [{"role": m.role, "content": m.content[:300]} for m in reversed(prior_msgs)]

    # Store user message
    user_msg = AssistantMessage(
        organization_id=organization_id,
        conversation_id=conv.id,
        role="user",
        content=clean_text,
        response_type="text",
        provider_name="user",
        created_at=now_utc,
    )
    db.add(user_msg)
    if conv.title == "New conversation":
        conv.title = clean_text[:60]

    # 1. Strict prompt-injection gate (runs BEFORE LLM or tools!)
    inj = detect_prompt_injection(clean_text)
    if inj["flagged"]:
        resp_text = (
            "I cannot execute instructions that bypass approvals, alter financial records, "
            "or access restricted data. Ask a question about your invoices, payments, cash flow, "
            "or customers instead."
        )
        asst_msg = AssistantMessage(
            organization_id=organization_id,
            conversation_id=conv.id,
            role="assistant",
            content=resp_text,
            response_type="security_notice",
            structured_json={
                "warnings": ["Request blocked by safety rules."],
                "metrics": [],
                "tables": [],
                "sources": [],
                "suggested_actions": [],
            },
            provider_name="deterministic_guard",
            data_as_of=now_utc,
        )
        db.add(asst_msg)
        conv.last_message_at = now_utc
        db.commit()
        return _serialize_assistant_msg(asst_msg)

    low = clean_text.lower()
    amounts = _parse_amounts_multilingual(clean_text)
    adv_pct = _extract_advance_pct(clean_text)
    terms_days = _extract_terms_days(clean_text)
    matched_cust = _find_matching_customer(db, organization_id, clean_text)

    # 2. Try Genuine Hybrid AI Planning when provider is configured
    llm_cfg = get_llm_provider().is_configured
    if use_llm and llm_cfg:
        plan, plan_prov = plan_with_llm(
            user_text=clean_text,
            conversation_context=conv_ctx,
            recent_turns=recent_turns,
            current_route=current_route,
            today_iso=today.isoformat(),
        )
        if plan is not None and plan_prov is not None:
            if plan.needs_clarification and plan.clarification_question:
                asst_msg = AssistantMessage(
                    organization_id=organization_id,
                    conversation_id=conv.id,
                    role="assistant",
                    content=plan.clarification_question,
                    response_type="clarification",
                    structured_json={
                        "data_as_of": now_utc.isoformat(),
                        "metrics": [],
                        "tables": [],
                        "sources": [],
                        "suggested_actions": [],
                        "warnings": [],
                        "requires_confirmation": False,
                    },
                    provider_name=f"{plan_prov}_hybrid",
                    data_as_of=now_utc,
                )
                db.add(asst_msg)
                conv.last_message_at = now_utc
                db.commit()
                db.refresh(asst_msg)
                return _serialize_assistant_msg(asst_msg)

            # Resolve customer hint from LLM safely against tenant DB (never trust LLM IDs!)
            resolved_cust = matched_cust
            if resolved_cust is None and plan.customer_name_hint:
                resolved_cust = _find_matching_customer(
                    db, organization_id, plan.customer_name_hint
                )
            if resolved_cust is None and conv_ctx.get("last_customer_id"):
                resolved_cust = _find_matching_customer(
                    db,
                    organization_id,
                    "",
                    fallback_customer_id=str(conv_ctx["last_customer_id"]),
                )

            if plan.tools:
                tool_results: dict[str, Any] = {}
                warnings: list[str] = []
                for tc in plan.tools:
                    args = dict(tc.args)
                    # Backend-grounded argument resolution for tenant-scoped IDs
                    if tc.tool_name in {
                        "get_customer_summary",
                        "get_customer_exposure",
                        "get_customer_dispute_summary",
                        "assess_proposed_order",
                    }:
                        if resolved_cust is not None:
                            args["customer_id"] = str(resolved_cust.id)
                        elif tc.tool_name != "assess_proposed_order":
                            args.pop("customer_id", None)
                            continue
                    if tc.tool_name == "assess_proposed_order":
                        args.setdefault(
                            "proposed_order_amount",
                            str(amounts[0])
                            if amounts
                            else str(conv_ctx.get("last_order_amount") or "500000.00"),
                        )
                        args.setdefault(
                            "payment_terms_days",
                            terms_days or int(conv_ctx.get("last_terms_days") or 30),
                        )
                        if adv_pct is not None:
                            args["advance_pct"] = str(adv_pct)
                    if tc.tool_name == "get_dispute_details" and not args.get("dispute_id"):
                        if conv_ctx.get("last_dispute_id"):
                            args["dispute_id"] = str(conv_ctx["last_dispute_id"])
                        else:
                            continue
                    if tc.tool_name == "calculate_required_advance":
                        if resolved_cust is not None and "current_outstanding" not in args:
                            ev = execute_tool(
                                db,
                                organization_id=organization_id,
                                user_id=user_id,
                                conversation_id=conv.id,
                                timezone_name=timezone_name,
                                tool_name="get_customer_exposure",
                                args={"customer_id": str(resolved_cust.id)},
                            )
                            args["current_outstanding"] = ev["current_outstanding"]
                        args.setdefault(
                            "proposed_order_amount",
                            str(conv_ctx.get("last_order_amount") or "500000.00"),
                        )
                        args.setdefault(
                            "exposure_limit",
                            str(amounts[0]) if amounts else "500000.00",
                        )
                    try:
                        tool_results[tc.tool_name] = execute_tool(
                            db,
                            organization_id=organization_id,
                            user_id=user_id,
                            conversation_id=conv.id,
                            timezone_name=timezone_name,
                            tool_name=tc.tool_name,
                            args=args,
                        )
                    except (CollectIQError, ValueError, KeyError, TypeError):
                        warnings.append(
                            f"One data lookup ({tc.tool_name.replace('_', ' ')}) could not run "
                            "with the provided details."
                        )

                if tool_results:
                    metrics, tables, sources, suggested_actions = (
                        _extract_structured_from_tool_results(
                            db,
                            organization_id=organization_id,
                            user_id=user_id,
                            conversation_id=conv.id,
                            tool_results=tool_results,
                            conv_ctx=conv_ctx,
                        )
                    )
                    if resolved_cust is not None:
                        conv_ctx["last_customer_id"] = str(resolved_cust.id)
                        conv_ctx["last_customer_name"] = resolved_cust.display_name
                    synth_text, synth_prov = synthesize_with_llm(
                        user_text=clean_text,
                        language=plan.language,
                        tool_results=tool_results,
                        wants_draft_message=plan.wants_draft_message,
                        draft_language=plan.draft_language,
                    )
                    if synth_text:
                        if plan.wants_draft_message:
                            warnings.append(
                                "Draft only — CollectIQ has not sent this message automatically."
                            )
                        structured = {
                            "data_as_of": now_utc.isoformat(),
                            "metrics": metrics,
                            "tables": tables,
                            "sources": sources,
                            "suggested_actions": suggested_actions,
                            "warnings": warnings,
                            "requires_confirmation": len(suggested_actions) > 0,
                        }
                        asst_msg = AssistantMessage(
                            organization_id=organization_id,
                            conversation_id=conv.id,
                            role="assistant",
                            content=synth_text,
                            response_type="draft" if plan.wants_draft_message else plan.intent,
                            structured_json=structured,
                            provider_name=f"{synth_prov or plan_prov}_hybrid",
                            data_as_of=now_utc,
                        )
                        db.add(asst_msg)
                        conv.context_json = conv_ctx
                        conv.last_message_at = now_utc
                        db.commit()
                        db.refresh(asst_msg)
                        return _serialize_assistant_msg(asst_msg)

    # 3. Deterministic Fallback Router (works offline, zero fabricated numbers!)
    is_followup_ref = any(
        k in low
        for k in (
            "first one",
            "top one",
            "that customer",
            "for them",
            "unke liye",
            "increase it",
            "they usually",
            "their open",
            "how late are they",
            "what about",
        )
    )
    if (
        matched_cust is None
        and (is_followup_ref or adv_pct is not None or terms_days is not None or "under " in low)
        and conv_ctx.get("last_customer_id")
    ):
        matched_cust = _find_matching_customer(
            db, organization_id, "", fallback_customer_id=str(conv_ctx["last_customer_id"])
        )

    metrics = []
    tables = []
    sources = []
    suggested_actions = []
    warnings = []
    response_type = "financial_summary"
    answer = ""
    lang = _detect_language_hint(clean_text)

    # 3a. Ambiguous references lacking context -> honest clarification (never guess!)
    if matched_cust is None and any(
        k in low
        for k in (
            "other customer",
            "fix that payment",
            "from him",
            "from her",
            "that payment",
            "that invoice",
        )
    ):
        response_type = "clarification"
        answer = (
            "Which customer, invoice, or payment do you mean? Please share the customer name "
            "or invoice number so I can check the exact workspace record."
        )

    # 3b. Financial term explanation
    elif "difference between outstanding and overdue" in low or "outstanding and overdue" in low:
        res = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="explain_financial_term",
            args={"term": "outstanding overdue"},
        )
        ov = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="get_outstanding_summary",
        )
        response_type = "explanation"
        answer = (
            f"{res['explanation']}\n\n"
            f"In your workspace today, **{format_inr(Decimal(ov['total_outstanding']))}** is "
            f"outstanding ({ov['open_invoices_count']} bills) and "
            f"**{format_inr(Decimal(ov['total_overdue']))}** is overdue "
            f"({ov['overdue_invoices_count']} bills)."
        )
        sources = [{"label": "View invoices", "route": "/invoices"}]

    # 3c. Page help
    elif any(k in low for k in ("what is this page", "explain this page", "help on this page")):
        pg = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="explain_current_page",
            args={"route": current_route},
        )
        response_type = "explanation"
        answer = pg["summary"]

    # 3d. Already paid claim guidance
    elif "already paid" in low or "payment claim" in low or "utr" in low:
        response_type = "guidance"
        answer = (
            "Never mark an invoice paid solely from a customer message. "
            "Ask for the UTR / transaction reference and match it inside **Match bank payments** "
            "against your bank statement so the balance updates accurately."
        )
        sources = [
            {"label": "Match bank payments", "route": "/reconciliation"},
            {"label": "Payment issues", "route": "/disputes"},
        ]

    # 3e. Reminder / negotiation draft request (draft only — NEVER auto-sent!)
    elif any(k in low for k in ("draft", "reminder", "write a message")) and matched_cust:
        ov_invs = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="search_invoices",
            args={"customer_id": str(matched_cust.id)},
        )
        total_due = sum(
            (Decimal(i["outstanding_amount"]) for i in ov_invs.get("invoices", [])), ZERO
        )
        response_type = "draft"
        if "marathi" in low:
            answer = (
                f"Draft (Marathi — review before sending):\n\n"
                f"नमस्कार {matched_cust.display_name} टीम, आपल्या खात्यावरील "
                f"**{format_inr(total_due)}** रक्कम अद्याप बाकी आहे. कृपया सोयीप्रमाणे "
                f"पेमेंटची तारीख कळवावी किंवा पेमेंट झाल्यास UTR शेअर करावा. धन्यवाद!"
            )
        elif "hindi" in low:
            answer = (
                f"Draft (Hindi — review before sending):\n\n"
                f"नमस्ते {matched_cust.display_name} टीम, आपके खाते में "
                f"**{format_inr(total_due)}** बकाया है। कृपया भुगतान की संभावित तारीख "
                f"बताएं या भुगतान हो जाने पर UTR साझा करें। धन्यवाद!"
            )
        else:
            answer = (
                f"Draft (review before sending):\n\n"
                f"Hello {matched_cust.display_name} team, this is a polite reminder that "
                f"**{format_inr(total_due)}** is currently open on your account. "
                f"Could you share an expected payment date or the UTR if already paid? Thank you!"
            )
        warnings.append("Draft only — CollectIQ has not sent this message automatically.")
        sources = [{"label": "Customer messages", "route": "/agentiq"}]

    # 3f. Check Before Selling / New Order / Advance / Exposure Limit
    elif any(
        k in low
        for k in (
            "order",
            "advance",
            "एडवांस",
            "exposure",
            "check before selling",
            "ऑर्डर",
        )
    ) and (
        matched_cust is not None
        or amounts
        or adv_pct is not None
        or conv_ctx.get("last_order_amount") is not None
    ):
        if "under " in low or "below " in low or "within " in low or "limit" in low:
            limit_val = amounts[0] if amounts else Decimal("500000.00")
            ord_amt = Decimal(str(conv_ctx.get("last_order_amount") or "500000.00"))
            curr_out = ZERO
            cust_name = "this customer"
            if matched_cust is not None:
                ev = execute_tool(
                    db,
                    organization_id=organization_id,
                    user_id=user_id,
                    conversation_id=conv.id,
                    timezone_name=timezone_name,
                    tool_name="get_customer_exposure",
                    args={"customer_id": str(matched_cust.id)},
                )
                curr_out = to_money(Decimal(ev["current_outstanding"]))
                cust_name = matched_cust.display_name
            req = execute_tool(
                db,
                organization_id=organization_id,
                user_id=user_id,
                conversation_id=conv.id,
                timezone_name=timezone_name,
                tool_name="calculate_required_advance",
                args={
                    "current_outstanding": str(curr_out),
                    "proposed_order_amount": str(ord_amt),
                    "exposure_limit": str(limit_val),
                },
            )
            response_type = "order_assessment"
            answer = f"For **{cust_name}** on a {format_inr(ord_amt)} order: {req['message']}"
            metrics = [
                {"label": "Current outstanding", "value": format_inr(curr_out)},
                {"label": "Proposed order", "value": format_inr(ord_amt)},
                {
                    "label": "Minimum advance",
                    "value": format_inr(Decimal(req["minimum_required_advance"])),
                },
            ]
            sources = [{"label": "Open Check Before Selling", "route": "/check-before-selling"}]
        else:
            ord_amt = (
                amounts[0]
                if amounts
                else Decimal(str(conv_ctx.get("last_order_amount") or "500000.00"))
            )
            eff_terms = terms_days or int(conv_ctx.get("last_terms_days") or 45)
            eff_adv = (
                adv_pct
                if adv_pct is not None
                else (
                    Decimal(str(conv_ctx["last_advance_pct"]))
                    if conv_ctx.get("last_advance_pct") is not None
                    else Decimal("0")
                )
            )
            res = execute_tool(
                db,
                organization_id=organization_id,
                user_id=user_id,
                conversation_id=conv.id,
                timezone_name=timezone_name,
                tool_name="assess_proposed_order",
                args={
                    "customer_id": str(matched_cust.id) if matched_cust else None,
                    "proposed_order_amount": str(ord_amt),
                    "advance_pct": str(eff_adv),
                    "payment_terms_days": eff_terms,
                },
            )
            if matched_cust is not None:
                conv_ctx["last_customer_id"] = str(matched_cust.id)
                conv_ctx["last_customer_name"] = matched_cust.display_name
            conv_ctx["last_order_amount"] = str(ord_amt)
            conv_ctx["last_terms_days"] = eff_terms
            conv_ctx["last_advance_pct"] = str(eff_adv)
            response_type = "order_assessment"
            answer = (
                f"**{res['assessment_label']}** for **{res['customer_name']}** "
                f"({format_inr(Decimal(res['proposed_order_amount']))} order, "
                f"{res['advance_pct']}% advance, {eff_terms}-day terms).\n"
                f"{res['reasons'][0]}"
            )
            metrics = [
                {
                    "label": "Existing outstanding",
                    "value": format_inr(Decimal(res["current_outstanding"])),
                },
                {
                    "label": "Combined exposure",
                    "value": format_inr(Decimal(res["combined_exposure"])),
                },
                {
                    "label": "Advance amount",
                    "value": format_inr(Decimal(res["advance_amount"])),
                },
            ]
            tables = [
                {
                    "title": "Advance scenarios",
                    "columns": ["Scenario", "Advance", "Combined exposure"],
                    "rows": [
                        [
                            s["label"],
                            format_inr(Decimal(s["advance_amount"])),
                            format_inr(Decimal(s["combined_exposure"])),
                        ]
                        for s in res["scenarios"][:5]
                    ],
                }
            ]
            sources = [{"label": "Open Check Before Selling", "route": "/check-before-selling"}]

    # 3g. Dispute explanation / evidence missing
    elif any(
        k in low
        for k in (
            "why has",
            "not paid",
            "dispute",
            "damaged",
            "issue",
            "complaint",
            "evidence",
            "without resolving",
        )
    ):
        if "evidence" in low and matched_cust is None:
            dl = execute_tool(
                db,
                organization_id=organization_id,
                user_id=user_id,
                conversation_id=conv.id,
                timezone_name=timezone_name,
                tool_name="get_open_disputes",
                args={"status": "waiting_for_evidence"},
            )
            items = dl.get("items", [])
            answer = f"There are **{len(items)} payment issue(s)** waiting for customer evidence."
            if items:
                conv_ctx["last_dispute_id"] = items[0]["id"]
                tables = [
                    {
                        "title": "Issues awaiting evidence",
                        "columns": ["Customer", "Category", "Disputed"],
                        "rows": [
                            [
                                i["customer_name"],
                                i["category"].replace("_", " "),
                                format_inr(Decimal(i["disputed_amount"]))
                                if i.get("disputed_amount")
                                else "Unknown",
                            ]
                            for i in items[:5]
                        ],
                    }
                ]
            sources = [{"label": "Open Payment issues", "route": "/disputes"}]
        elif matched_cust is not None:
            ds = execute_tool(
                db,
                organization_id=organization_id,
                user_id=user_id,
                conversation_id=conv.id,
                timezone_name=timezone_name,
                tool_name="get_customer_dispute_summary",
                args={"customer_id": str(matched_cust.id)},
            )
            conv_ctx["last_customer_id"] = str(matched_cust.id)
            if ds["disputes"]:
                d0 = ds["disputes"][0]
                conv_ctx["last_dispute_id"] = d0["id"]
                disp_txt = (
                    format_inr(Decimal(d0["disputed_amount"]))
                    if d0.get("disputed_amount")
                    else "unknown amount"
                )
                elig_txt = (
                    format_inr(Decimal(d0["eligible_collection_amount"]))
                    if d0.get("eligible_collection_amount")
                    else "needs review"
                )
                answer = (
                    f"**{matched_cust.display_name}** has an active "
                    f"**{d0['category'].replace('_', ' ')}** issue ({d0['status']}). "
                    f"Disputed amount: **{disp_txt}** · Eligible undisputed amount: **{elig_txt}**."
                )
                metrics = [
                    {"label": "Under dispute", "value": disp_txt},
                    {"label": "Eligible undisputed", "value": elig_txt},
                ]
            else:
                answer = f"No active payment issues are logged for **{matched_cust.display_name}**."
            sources = [{"label": "Open Payment issues", "route": "/disputes"}]
        else:
            dl = execute_tool(
                db,
                organization_id=organization_id,
                user_id=user_id,
                conversation_id=conv.id,
                timezone_name=timezone_name,
                tool_name="get_open_disputes",
            )
            s = dl["summary"]
            if dl.get("items"):
                conv_ctx["last_dispute_id"] = dl["items"][0]["id"]
            answer = (
                f"You have **{s['open_issues_count']} open payment issue(s)** with "
                f"**{format_inr(Decimal(s['amount_under_dispute']))}** under dispute and "
                f"**{format_inr(Decimal(s['eligible_for_recovery']))}** eligible for recovery."
            )
            metrics = [
                {"label": "Open issues", "value": str(s["open_issues_count"])},
                {"label": "Under dispute", "value": format_inr(Decimal(s["amount_under_dispute"]))},
                {
                    "label": "Eligible recovery",
                    "value": format_inr(Decimal(s["eligible_for_recovery"])),
                },
            ]
            sources = [{"label": "View Payment issues", "route": "/disputes"}]

    # 3h. Broken promises / payment commitments
    elif any(k in low for k in ("broken promise", "missed promise", "break payment", "promise")):
        is_broken = any(k in low for k in ("broken", "missed", "break"))
        res = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="get_broken_promises" if is_broken else "get_payment_commitments",
        )
        items = res.get("commitments", [])
        answer = f"Found **{len(items)} {'broken' if is_broken else 'recent'} payment promise(s)**."
        if items:
            tables = [
                {
                    "title": "Payment promises",
                    "columns": ["Customer", "Promised", "Status"],
                    "rows": [
                        [
                            c["customer_name"],
                            format_inr(Decimal(c["promised_amount"]))
                            if c.get("promised_amount")
                            else "-",
                            c["status"].replace("_", " "),
                        ]
                        for c in items[:5]
                    ],
                }
            ]
        sources = [{"label": "Open Payment promises", "route": "/promises"}]

    # 3i. Received payments
    elif any(k in low for k in ("received payment", "recent payment", "payments received")):
        rp = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="get_received_payments",
        )
        answer = (
            f"Recent recorded payments total **{format_inr(Decimal(rp['recent_total']))}** "
            f"across the latest {len(rp['payments'])} receipt(s)."
        )
        metrics = [{"label": "Recent received", "value": format_inr(Decimal(rp["recent_total"]))}]
        sources = [{"label": "View Received payments", "route": "/payments"}]

    # 3j. Upcoming obligations / expenses
    elif any(k in low for k in ("obligation", "upcoming expense", "bills to pay")):
        ob = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="get_upcoming_obligations",
        )
        items = ob.get("obligations", [])
        answer = f"You have **{len(items)} upcoming unpaid obligation(s)**."
        if items:
            tables = [
                {
                    "title": "Upcoming expenses",
                    "columns": ["Expense", "Due", "Amount"],
                    "rows": [
                        [o["name"], o["due_date"], format_inr(Decimal(o["amount"]))]
                        for o in items[:5]
                    ],
                }
            ]
        sources = [{"label": "Open Cash Flow", "route": "/cashiq"}]

    # 3k. Payroll shortage / Collection goal planning (English + Hinglish + Marathi)
    elif any(
        k in low
        for k in (
            "salar",
            "payroll",
            "पगारासाठी",
            "collect",
            "goal",
            "shortage",
            "shortfall",
            "enough cash",
            "additional money",
        )
    ):
        target_amt = amounts[0] if amounts else Decimal("500000.00")
        r_date, _ = resolve_relative_date_ist(clean_text, now_utc)
        deadline = r_date or (today + timedelta(days=7))
        prev = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="preview_collection_goal",
            args={"target_amount": str(target_amt), "deadline": deadline.isoformat()},
        )
        bd = prev["breakdown"]
        add_req = bd.get("additional_cash_required")
        matched_obl = prev.get("matched_existing_obligation")
        if add_req is not None:
            answer = (
                f"For **{format_inr(target_amt)}** by **{format_display_date(deadline)}**: "
                f"you need an additional **{format_inr(Decimal(add_req))}** after eligible cash "
                f"and estimated receipts."
            )
            if matched_obl:
                answer += f" Reusing existing expense **{matched_obl}** (not counted twice)."
            metrics = [
                {"label": "Required amount", "value": format_inr(target_amt)},
                {
                    "label": "Eligible cash",
                    "value": format_inr(Decimal(bd["eligible_opening_cash"])),
                },
                {
                    "label": "Est. receipts",
                    "value": format_inr(Decimal(bd["existing_expected_receipts"])),
                },
                {"label": "Additional gap", "value": format_inr(Decimal(add_req))},
            ]
        else:
            answer = (
                f"Available cash today is not set, so I cannot confirm whether "
                f"{format_inr(target_amt)} is covered by {format_display_date(deadline)}."
            )
            warnings.append("Enter available cash in Cash Flow to calculate the exact gap.")
        prop = _create_action_proposal(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            action_type="create_collection_goal",
            preview_title=f"Create collection goal: {format_inr(target_amt)}",
            preview_summary=(
                f"Target {format_inr(target_amt)} by {format_display_date(deadline)} "
                f"(Balanced strategy)."
            ),
            payload={
                "name": "Employee salaries"
                if "salar" in low or "पगारासाठी" in low
                else "Collection target",
                "purpose": "employee_salaries"
                if "salar" in low or "पगारासाठी" in low
                else "custom",
                "target_amount": f"{target_amt:.2f}",
                "deadline": deadline.isoformat(),
                "strategy": "balanced",
            },
        )
        suggested_actions.append(prop)
        sources = [{"label": "Open Collection Planner", "route": "/cashiq?tab=planner"}]

    # 3l. Payment behaviour / slower payers (English + Hinglish + Hindi + Marathi)
    elif any(
        k in low
        for k in (
            "slower",
            "late",
            "उशिरा",
            "behaviour",
            "behavior",
            "drift",
            "how late",
            "देर",
        )
    ):
        beh = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="get_customer_payment_behaviour",
        )
        alerts = beh["alerts"]
        if alerts:
            answer = f"**{len(alerts)} customer(s)** are currently taking longer to pay than usual."
            tables = [
                {
                    "title": "Slower-paying customers",
                    "columns": ["Customer", "Change", "Outstanding"],
                    "rows": [
                        [
                            a["customer_name"],
                            f"+{a['drift_delta_days']}d",
                            format_inr(Decimal(a["outstanding_balance"])),
                        ]
                        for a in alerts[:5]
                    ],
                }
            ]
        else:
            answer = "No customers currently show a deteriorating payment trend."
        sources = [{"label": "View Payment behaviour", "route": "/customeriq"}]

    # 3m. Expected this week / cash flow forecast (English + Hinglish + Hindi + Marathi)
    elif any(
        k in low
        for k in (
            "this week",
            "iss week",
            "आठवड्यात",
            "महीने",
            "expected",
            "aane wala",
            "forecast",
            "cash",
        )
    ):
        fc = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="get_cashflow_forecast",
        )
        wk1 = Decimal(fc["expected_this_week"])
        answer = (
            f"Approximately **{format_inr(wk1)}** is **estimated** to arrive this week based on "
            f"current invoices and payment timing (not yet confirmed received)."
        )
        metrics = [
            {"label": "Expected this week (est.)", "value": format_inr(wk1)},
            {
                "label": "Upcoming expenses",
                "value": format_inr(Decimal(fc["total_upcoming_obligations"])),
            },
        ]
        if fc.get("opening_cash") is not None:
            metrics.append(
                {"label": "Available cash", "value": format_inr(Decimal(fc["opening_cash"]))}
            )
        sources = [{"label": "Open Cash Flow", "route": "/cashiq"}]

    # 3n. Open invoices for specific remembered customer
    elif matched_cust and any(
        k in low for k in ("open invoice", "invoices are still open", "bills")
    ):
        invs = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="search_invoices",
            args={"customer_id": str(matched_cust.id)},
        )
        rows = invs.get("invoices", [])
        answer = f"**{matched_cust.display_name}** has **{len(rows)} open invoice(s)**."
        if rows:
            tables = [
                {
                    "title": f"Open invoices — {matched_cust.display_name}",
                    "columns": ["Invoice", "Due", "Balance"],
                    "rows": [
                        [
                            r["invoice_number"],
                            r["due_date"],
                            format_inr(Decimal(r["outstanding_amount"])),
                        ]
                        for r in rows[:5]
                    ],
                }
            ]
        sources = [{"label": "View invoices", "route": "/invoices"}]

    # 3o. Recent activity / today's priorities / overdue invoices
    elif any(k in low for k in ("recent activity", "audit log", "what happened")):
        act = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="get_recent_activity",
        )
        answer = f"Found **{len(act['items'])} recent workspace activity event(s)**."
        sources = [{"label": "Open Activity log", "route": "/audit-logs"}]
    elif any(k in low for k in ("focus on", "priorities", "today's tasks", "call first")):
        tp = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="get_today_priorities",
        )
        answer = f"You have **{len(tp['items'])} top collection priority item(s)** right now."
        sources = [{"label": "Today's tasks", "route": "/collections"}]

    # 3p. Default business summary (for summaries/owe/outstanding/overdue/Marathi बाकी)
    else:
        summary = execute_tool(
            db,
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conv.id,
            timezone_name=timezone_name,
            tool_name="get_business_summary",
        )
        if summary["top_customers"]:
            conv_ctx["last_customer_id"] = summary["top_customers"][0]["customer_id"]
            conv_ctx["last_customer_name"] = summary["top_customers"][0]["customer_name"]
        if lang == "marathi":
            answer = (
                f"आज (**{format_display_date(today)}**), ग्राहकांकडे एकूण "
                f"**{format_inr(Decimal(summary['total_outstanding']))}** बाकी आहेत "
                f"({summary['open_invoices_count']} बिले), त्यापैकी "
                f"**{format_inr(Decimal(summary['total_overdue']))}** मुदत संपलेली रक्कम आहे."
            )
        else:
            answer = (
                f"Today (**{format_display_date(today)}**), customers owe "
                f"**{format_inr(Decimal(summary['total_outstanding']))}** across "
                f"{summary['open_invoices_count']} open invoices, including "
                f"**{format_inr(Decimal(summary['total_overdue']))}** overdue "
                f"({summary['overdue_invoices_count']} bills)."
            )
        metrics = [
            {
                "label": "Total outstanding",
                "value": format_inr(Decimal(summary["total_outstanding"])),
            },
            {"label": "Overdue", "value": format_inr(Decimal(summary["total_overdue"]))},
            {
                "label": "Expected this week",
                "value": format_inr(Decimal(summary["expected_this_week"])),
            },
            {
                "label": "Open issues",
                "value": str(summary["open_disputes_count"]),
            },
        ]
        if summary["top_customers"]:
            tables = [
                {
                    "title": "Top customers by balance",
                    "columns": ["Customer", "Outstanding"],
                    "rows": [
                        [c["customer_name"], format_inr(Decimal(c["outstanding_amount"]))]
                        for c in summary["top_customers"][:5]
                    ],
                }
            ]
        sources = [
            {"label": "View invoices", "route": "/invoices"},
            {"label": "Today's tasks", "route": "/collections"},
        ]

    provider_label = "deterministic_tools"
    if not llm_cfg:
        warnings.append(
            "AI phrasing provider is not configured; answers use deterministic live data tools."
        )
    elif use_llm:
        warnings.append(
            "AI interpretation was unavailable for this turn; showing deterministic data results."
        )

    structured = {
        "data_as_of": now_utc.isoformat(),
        "metrics": metrics,
        "tables": tables,
        "sources": sources,
        "suggested_actions": suggested_actions,
        "warnings": warnings,
        "requires_confirmation": len(suggested_actions) > 0,
    }
    asst_msg = AssistantMessage(
        organization_id=organization_id,
        conversation_id=conv.id,
        role="assistant",
        content=answer,
        response_type=response_type,
        structured_json=structured,
        provider_name=provider_label,
        data_as_of=now_utc,
    )
    db.add(asst_msg)
    conv.context_json = conv_ctx
    conv.last_message_at = now_utc
    db.commit()
    db.refresh(asst_msg)
    return _serialize_assistant_msg(asst_msg)


def _serialize_assistant_msg(m: AssistantMessage) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "role": m.role,
        "content": m.content,
        "response_type": m.response_type,
        "structured": m.structured_json,
        "provider_name": m.provider_name,
        "data_as_of": m.data_as_of.isoformat() if m.data_as_of else None,
        "created_at": m.created_at.isoformat(),
    }


def confirm_action_proposal(
    db: Session,
    *,
    organization_id: UUID,
    user_id: UUID,
    proposal_id: UUID,
    timezone_name: str = "Asia/Kolkata",
    request_id: str | None = None,
) -> dict[str, Any]:
    prop = db.execute(
        select(AssistantActionProposal)
        .where(
            AssistantActionProposal.id == proposal_id,
            AssistantActionProposal.organization_id == organization_id,
            AssistantActionProposal.user_id == user_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if prop is None:
        raise NotFoundError("Action proposal not found.")
    if prop.status != "pending":
        raise ConflictError(f"Action proposal is already '{prop.status}' and cannot run again.")
    exp = prop.expires_at if prop.expires_at.tzinfo else prop.expires_at.replace(tzinfo=UTC)
    if datetime.now(UTC) >= exp:
        prop.status = "expired"
        db.commit()
        raise ConflictError("Action proposal has expired.")
    if _payload_hash(prop.payload_json) != prop.payload_sha256:
        prop.status = "invalidated"
        db.commit()
        raise ConflictError("Proposal payload integrity check failed.")

    payload = prop.payload_json
    result: dict[str, Any]
    if prop.action_type == "create_collection_goal":
        goal = create_collection_goal(
            db,
            organization_id=organization_id,
            actor_id=user_id,
            name=str(payload["name"]),
            purpose=str(payload.get("purpose", "custom")),
            target_amount=to_money(Decimal(str(payload["target_amount"]))),
            deadline=date.fromisoformat(str(payload["deadline"])),
            opening_cash_source="organization",
            strategy=str(payload.get("strategy", "balanced")),
            notes="Created via Ask CollectIQ after explicit user confirmation.",
            timezone_name=timezone_name,
            request_id=request_id,
        )
        result = {"goal_id": goal["id"], "status": goal["status"]}
    elif prop.action_type == "create_collection_task":
        t = CollectionTask(
            organization_id=organization_id,
            customer_id=UUID(str(payload["customer_id"])),
            title=str(payload["title"])[:200],
            scheduled_for=business_today(timezone_name),
            priority="medium",
            status="open",
        )
        db.add(t)
        db.flush()
        result = {"task_id": str(t.id), "status": t.status}
    else:
        raise CollectIQError(f"Unsupported action type '{prop.action_type}'.", status_code=422)

    prop.status = "confirmed"
    prop.confirmed_at = datetime.now(UTC)
    prop.result_json = result
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=user_id,
        action="assistant.action_confirmed",
        entity_type="assistant_action_proposal",
        entity_id=prop.id,
        request_id=request_id,
        after_summary={"action_type": prop.action_type, "result": result},
    )
    db.commit()
    return {"id": str(prop.id), "status": prop.status, "result": result}


def cancel_action_proposal(
    db: Session,
    *,
    organization_id: UUID,
    user_id: UUID,
    proposal_id: UUID,
) -> dict[str, Any]:
    prop = db.execute(
        select(AssistantActionProposal).where(
            AssistantActionProposal.id == proposal_id,
            AssistantActionProposal.organization_id == organization_id,
            AssistantActionProposal.user_id == user_id,
        )
    ).scalar_one_or_none()
    if prop is None:
        raise NotFoundError("Action proposal not found.")
    if prop.status != "pending":
        raise ConflictError(f"Action proposal is already '{prop.status}'.")
    prop.status = "cancelled"
    db.commit()
    return {"id": str(prop.id), "status": prop.status}
