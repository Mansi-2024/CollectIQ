"""Phase 5 API routes: Bank Reconciliation, Customer Portal, Templates,
Automation Controls, Onboarding & Commercial SaaS Foundation."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, Request, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, require_roles
from app.core.config import get_settings
from app.core.exceptions import CollectIQError, NotFoundError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.database.session import get_db
from app.models.agent_recovery import (
    AgentRun,
    CollectionPolicy,
    CollectionTask,
    Conversation,
    OutboundMessage,
    PaymentLink,
)
from app.models.enums import MembershipRole
from app.models.intelligence import ModelVersion
from app.models.operations import AuditLog, ImportJob
from app.models.receivables import Customer, Invoice, Payment
from app.models.tenancy import Membership
from app.modules.portal.service import (
    export_portal_statement_csv,
    get_portal_view,
    issue_portal_token,
    list_portal_tokens,
    revoke_portal_token,
    submit_portal_clarification,
    submit_portal_commitment,
    submit_portal_dispute,
    verify_portal_token,
)
from app.modules.reconciliation.service import (
    confirm_bank_reconciliation,
    parse_and_match_bank_statement,
)
from app.services.audit import record_audit_log
from app.services.automation_gates import (
    evaluate_dispatch_gates,
    is_automation_paused,
    set_automation_pause,
)

router = APIRouter(tags=["phase5_commercial"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)
ADMIN_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN)
_portal_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=60)

BUILTIN_IMPORT_TEMPLATES: list[dict[str, Any]] = [
    {
        "slug": "tally-invoices",
        "name": "TallyPrime Sales / Invoice Register",
        "adapter": "tally",
        "status": "supported_export",
        "sample_file": "tally_sample_import.csv",
        "mapping": {
            "Invoice No": "invoice_number",
            "Party Name": "customer_name",
            "Invoice Date": "invoice_date",
            "Due On": "due_date",
            "Grand Total": "total_amount",
        },
        "notes": "Export Sales Register or Bills Receivable from TallyPrime as CSV/XLSX.",
    },
    {
        "slug": "tally-credit-notes",
        "name": "TallyPrime Credit Note Register",
        "adapter": "tally",
        "status": "template_ready",
        "sample_file": "tally_credit_notes_template.csv",
        "mapping": {
            "Invoice No": "invoice_number",
            "Party Name": "customer_name",
            "Invoice Date": "invoice_date",
            "Grand Total": "total_amount",
        },
        "notes": "Documented credit-note adjustment template (apply via Credit Notes workflow).",
    },
    {
        "slug": "tally-ledgers",
        "name": "TallyPrime Customer Ledger Master",
        "adapter": "tally",
        "status": "template_ready",
        "sample_file": "tally_customer_ledger_template.csv",
        "mapping": {
            "Ledger Code": "external_customer_id",
            "Party Name": "customer_name",
            "GSTIN": "gstin",
            "Email": "email",
            "Mobile": "phone_e164",
        },
        "notes": "Standardized buyer master sheet for onboarding external identifiers.",
    },
    {
        "slug": "zoho-invoices",
        "name": "Zoho Books Invoice Export",
        "adapter": "zoho",
        "status": "supported_export",
        "sample_file": "zoho_sample_import.csv",
        "mapping": {
            "Invoice Number": "invoice_number",
            "Customer Name": "customer_name",
            "Invoice Date": "invoice_date",
            "Due Date": "due_date",
            "Total": "total_amount",
        },
        "notes": "Use Zoho Books -> Sales -> Invoices -> Export CSV.",
    },
    {
        "slug": "bank-statement",
        "name": "Indian Bank Statement (Deposit/Withdrawal CSV)",
        "adapter": "bank_statement",
        "status": "supported_export",
        "sample_file": "bank_statement_sample.csv",
        "mapping": {
            "Transaction Date": "transaction_date",
            "Value Date": "value_date",
            "Narration": "narration",
            "Ref No": "reference_number",
            "Deposit": "credit",
            "Withdrawal": "debit",
        },
        "notes": "Upload CSV/XLSX directly in Reconciliation — zero bank passwords required.",
    },
    {
        "slug": "busy-modular-future",
        "name": "BUSY Accounting Export (Future Modular Adapter)",
        "adapter": "busy",
        "status": "future_integration",
        "sample_file": None,
        "mapping": {},
        "notes": "Generic CSV/XLSX mapper works today; dedicated BUSY preset is planned.",
    },
]

# --- Schemas ---


class BankReconConfirmRequest(BaseModel):
    customer_id: UUID
    invoice_id: UUID
    payment_date: date
    amount: Decimal = Field(gt=Decimal("0"))
    reference_number: str | None = Field(default=None, max_length=120)
    txn_key: str = Field(min_length=4, max_length=200)
    notes: str | None = Field(default=None, max_length=400)


class PortalTokenIssueRequest(BaseModel):
    customer_id: UUID
    expires_hours: int = Field(default=72, ge=1, le=168)


class PortalCommitmentRequest(BaseModel):
    invoice_id: UUID
    promised_amount: Decimal = Field(gt=Decimal("0"))
    expected_payment_date: date
    notes: str = Field(default="", max_length=500)


class PortalDisputeRequest(BaseModel):
    invoice_id: UUID
    category: str = Field(default="quantity_mismatch", max_length=48)
    description: str = Field(min_length=5, max_length=1000)
    disputed_quantity: Decimal | None = Field(default=None, gt=Decimal("0"))
    claimed_amount: Decimal | None = Field(default=None, gt=Decimal("0"))
    invoice_line_item_id: UUID | None = None


class PortalClarificationRequest(BaseModel):
    message: str = Field(min_length=3, max_length=2000)


class ImportTemplateSaveRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    adapter: str = Field(default="tally", max_length=32)
    mapping: dict[str, str] = Field(min_length=1)


class AutomationPauseRequest(BaseModel):
    paused: bool
    reason: str = Field(default="", max_length=240)


class OrgProfileUpdateRequest(BaseModel):
    legal_name: str | None = Field(default=None, max_length=200)
    gstin: str | None = Field(default=None, max_length=15)
    default_credit_terms_days: int | None = Field(default=None, ge=0, le=365)


class SupportFeedbackRequest(BaseModel):
    category: str = Field(default="pilot_feedback", max_length=48)
    subject: str = Field(min_length=3, max_length=160)
    message: str = Field(min_length=5, max_length=2000)


# --- Helpers ---


def _check_portal_rate_limit(request: Request) -> None:
    if get_settings().app_env == "test":
        return
    ip = request.client.host if request.client else "unknown"
    if not _portal_limiter.allow(f"portal:{ip}"):
        raise CollectIQError("Too many portal requests. Please wait a minute.", status_code=429)


_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")


def _extract_portal_token(x_portal_token: str | None) -> str:
    return (x_portal_token or "").strip()


# --- Bank Statement Reconciliation ---


@router.post("/reconciliation/bank-statement/preview")
async def preview_bank_statement_route(
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    max_bytes = get_settings().max_upload_size_mb * 1024 * 1024 + 1
    content = await file.read(max_bytes)
    return parse_and_match_bank_statement(
        db,
        organization_id=ctx.organization_id,
        file_name=file.filename or "statement.csv",
        content=content,
    )


@router.post("/reconciliation/bank-statement/confirm")
def confirm_bank_statement_route(
    payload: BankReconConfirmRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return confirm_bank_reconciliation(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        customer_id=payload.customer_id,
        invoice_id=payload.invoice_id,
        payment_date=payload.payment_date,
        amount=payload.amount,
        reference_number=payload.reference_number,
        txn_key=payload.txn_key,
        notes=payload.notes,
        request_id=ctx.request_id,
    )


# --- Customer Self-Service Payment Portal (Admin Token Management) ---


@router.post("/portal/tokens", status_code=status.HTTP_201_CREATED)
def issue_portal_token_route(
    payload: PortalTokenIssueRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return issue_portal_token(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        customer_id=payload.customer_id,
        expires_hours=payload.expires_hours,
        request_id=ctx.request_id,
    )


@router.get("/portal/tokens")
def list_portal_tokens_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return list_portal_tokens(db, organization_id=ctx.organization_id)


@router.delete("/portal/tokens/{jti}")
def revoke_portal_token_route(
    jti: str,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return revoke_portal_token(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        jti=jti,
        request_id=ctx.request_id,
    )


# --- Customer Self-Service Payment Portal (Public Token-Scoped) ---


@router.get("/portal/view")
def portal_view_route(
    request: Request,
    x_portal_token: str | None = Header(default=None, alias="X-Portal-Token"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _check_portal_rate_limit(request)
    org_id, cust_id, _ = verify_portal_token(db, _extract_portal_token(x_portal_token))
    return get_portal_view(db, org_id=org_id, customer_id=cust_id)


@router.get("/portal/statement.csv")
def portal_statement_csv_route(
    request: Request,
    x_portal_token: str | None = Header(default=None, alias="X-Portal-Token"),
    db: Session = Depends(get_db),
) -> Response:
    _check_portal_rate_limit(request)
    org_id, cust_id, _ = verify_portal_token(db, _extract_portal_token(x_portal_token))
    csv_text = export_portal_statement_csv(db, org_id=org_id, customer_id=cust_id)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="collectiq-statement.csv"'},
    )


@router.post("/portal/commitments", status_code=status.HTTP_201_CREATED)
def portal_commitment_route(
    request: Request,
    payload: PortalCommitmentRequest,
    x_portal_token: str | None = Header(default=None, alias="X-Portal-Token"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _check_portal_rate_limit(request)
    org_id, cust_id, _ = verify_portal_token(db, _extract_portal_token(x_portal_token))
    return submit_portal_commitment(
        db,
        org_id=org_id,
        customer_id=cust_id,
        invoice_id=payload.invoice_id,
        promised_amount=payload.promised_amount,
        expected_payment_date=payload.expected_payment_date,
        notes=payload.notes,
    )


class PortalProposalResponseRequest(BaseModel):
    decision: str = Field(min_length=4, max_length=16)
    note: str = Field(default="", max_length=500)


@router.post("/portal/disputes", status_code=status.HTTP_201_CREATED)
def portal_dispute_route(
    request: Request,
    payload: PortalDisputeRequest,
    x_portal_token: str | None = Header(default=None, alias="X-Portal-Token"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _check_portal_rate_limit(request)
    org_id, cust_id, _ = verify_portal_token(db, _extract_portal_token(x_portal_token))
    return submit_portal_dispute(
        db,
        org_id=org_id,
        customer_id=cust_id,
        invoice_id=payload.invoice_id,
        category=payload.category,
        description=payload.description,
        disputed_quantity=payload.disputed_quantity,
        claimed_amount=payload.claimed_amount,
        invoice_line_item_id=payload.invoice_line_item_id,
    )


@router.post("/portal/disputes/{dispute_id}/evidence", status_code=status.HTTP_201_CREATED)
async def portal_dispute_evidence_route(
    dispute_id: UUID,
    request: Request,
    file: UploadFile = File(...),
    checklist_key: str = Form(default="other"),
    x_portal_token: str | None = Header(default=None, alias="X-Portal-Token"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.modules.portal.service import upload_portal_dispute_evidence

    _check_portal_rate_limit(request)
    org_id, cust_id, _ = verify_portal_token(db, _extract_portal_token(x_portal_token))
    content = await file.read()
    return upload_portal_dispute_evidence(
        db,
        org_id=org_id,
        customer_id=cust_id,
        dispute_id=dispute_id,
        filename=file.filename or "evidence",
        content=content,
        checklist_key=checklist_key,
    )


@router.post("/portal/disputes/{dispute_id}/proposals/{proposal_id}/respond")
def portal_proposal_respond_route(
    dispute_id: UUID,
    proposal_id: UUID,
    request: Request,
    payload: PortalProposalResponseRequest,
    x_portal_token: str | None = Header(default=None, alias="X-Portal-Token"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.modules.portal.service import respond_portal_proposal

    _check_portal_rate_limit(request)
    org_id, cust_id, _ = verify_portal_token(db, _extract_portal_token(x_portal_token))
    return respond_portal_proposal(
        db,
        org_id=org_id,
        customer_id=cust_id,
        dispute_id=dispute_id,
        proposal_id=proposal_id,
        decision=payload.decision,
        note=payload.note,
    )


@router.post("/portal/clarifications", status_code=status.HTTP_201_CREATED)
def portal_clarification_route(
    request: Request,
    payload: PortalClarificationRequest,
    x_portal_token: str | None = Header(default=None, alias="X-Portal-Token"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _check_portal_rate_limit(request)
    org_id, cust_id, _ = verify_portal_token(db, _extract_portal_token(x_portal_token))
    return submit_portal_clarification(
        db,
        org_id=org_id,
        customer_id=cust_id,
        message=payload.message,
    )


# --- Accounting Templates & Guided Onboarding ---


@router.get("/imports/templates")
def list_import_templates_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    saved_rows = (
        db.execute(
            select(AuditLog)
            .where(
                AuditLog.organization_id == ctx.organization_id,
                AuditLog.action == "import_template.saved",
            )
            .order_by(AuditLog.created_at.desc())
            .limit(20)
        )
        .scalars()
        .all()
    )
    saved = [
        {"id": str(r.id), "saved_at": r.created_at.isoformat(), **(r.after_summary or {})}
        for r in saved_rows
    ]
    return {"builtin": BUILTIN_IMPORT_TEMPLATES, "saved": saved}


@router.post("/imports/templates", status_code=status.HTTP_201_CREATED)
def save_import_template_route(
    payload: ImportTemplateSaveRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    entry = {
        "name": payload.name.strip(),
        "adapter": payload.adapter.strip().lower(),
        "mapping": payload.mapping,
    }
    record_audit_log(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        action="import_template.saved",
        entity_type="import_template",
        entity_id=None,
        request_id=ctx.request_id,
        after_summary=entry,
    )
    db.commit()
    return {"status": "saved", **entry}


@router.get("/imports/templates/{slug}/sample")
def download_import_template_sample_route(slug: str) -> Response:
    tpl = next((t for t in BUILTIN_IMPORT_TEMPLATES if t["slug"] == slug), None)
    if tpl is None or not tpl["sample_file"]:
        raise NotFoundError("Sample template not available for this preset.")
    sample_path = (
        Path(__file__).resolve().parents[4] / "datasets" / "synthetic" / str(tpl["sample_file"])
    )
    if not sample_path.exists():
        raise NotFoundError("Sample template file missing on server.")
    return Response(
        content=sample_path.read_text(encoding="utf-8"),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{tpl["sample_file"]}"'},
    )


@router.get("/onboarding/status")
def onboarding_status_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    org = ctx.organization
    cust_count = int(
        db.execute(
            select(func.count(Customer.id)).where(Customer.organization_id == org.id)
        ).scalar_one()
    )
    inv_count = int(
        db.execute(
            select(func.count(Invoice.id)).where(Invoice.organization_id == org.id)
        ).scalar_one()
    )
    imp_count = int(
        db.execute(
            select(func.count(ImportJob.id)).where(ImportJob.organization_id == org.id)
        ).scalar_one()
    )
    model_count = int(
        db.execute(
            select(func.count(ModelVersion.id)).where(ModelVersion.organization_id == org.id)
        ).scalar_one()
    )
    task_count = int(
        db.execute(
            select(func.count(CollectionTask.id)).where(CollectionTask.organization_id == org.id)
        ).scalar_one()
    )
    pay_count = int(
        db.execute(
            select(func.count(Payment.id)).where(Payment.organization_id == org.id)
        ).scalar_one()
    )
    # Non-mutating read in GET /onboarding/status (no implicit INSERT)
    policy_exists = (
        db.execute(
            select(CollectionPolicy.id).where(CollectionPolicy.organization_id == org.id)
        ).scalar_one_or_none()
        is not None
    )
    settings = get_settings()

    steps = [
        {"id": "register", "label": "Organization registered", "done": True, "route": "/settings"},
        {
            "id": "profile",
            "label": "Business profile & GSTIN set",
            "done": bool(org.legal_name or org.gstin),
            "route": "/settings",
        },
        {
            "id": "import",
            "label": "Accounting data imported",
            "done": imp_count > 0,
            "route": "/imports",
        },
        {
            "id": "customers",
            "label": "Customers & invoices verified",
            "done": cust_count > 0 and inv_count > 0,
            "route": "/invoices",
        },
        {
            "id": "payments",
            "label": "Payments or reconciliation recorded",
            "done": pay_count > 0,
            "route": "/reconciliation",
        },
        {
            "id": "integrations",
            "label": "Optional integrations reviewed",
            "done": bool(settings.razorpay_key_id or settings.llm_provider != "none"),
            "route": "/settings",
        },
        {
            "id": "policy",
            "label": "Collection policy configured",
            "done": policy_exists,
            "route": "/settings",
        },
        {
            "id": "overview",
            "label": "Financial overview active",
            "done": inv_count > 0,
            "route": "/",
        },
        {
            "id": "intelligence",
            "label": "First PredictIQ evaluation ready",
            "done": model_count > 0,
            "route": "/predictiq",
        },
        {
            "id": "action_centre",
            "label": "Action Centre triage active",
            "done": task_count > 0 or inv_count > 0,
            "route": "/collections",
        },
    ]
    completed = sum(1 for s in steps if s["done"])
    return {
        "completed_steps": completed,
        "total_steps": len(steps),
        "completion_pct": round((completed / len(steps)) * 100),
        "steps": steps,
    }


# --- Automation Controls & Emergency Pause ---


@router.get("/automation/status")
def automation_status_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    paused, reason = is_automation_paused(db, organization_id=ctx.organization_id)
    return {
        "paused": paused,
        "pause_reason": reason,
        "unattended_sending_enabled": False,
        "note": (
            "All collection automation currently halts at manual-dispatch review "
            "after checking consent, disputes, commitments, quiet hours, and caps."
        ),
    }


@router.post("/automation/pause")
def automation_pause_route(
    payload: AutomationPauseRequest,
    ctx: AuthContext = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return set_automation_pause(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        paused=payload.paused,
        reason=payload.reason,
        request_id=ctx.request_id,
    )


@router.post("/automation/evaluate-task/{task_id}")
def evaluate_task_gates_route(
    task_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return evaluate_dispatch_gates(
        db,
        organization_id=ctx.organization_id,
        task_id=task_id,
        timezone_name=ctx.organization.timezone,
    )


# --- Commercial SaaS Foundation (No Live Billing!) ---


@router.get("/saas/overview")
def saas_overview_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    org_id = ctx.organization_id
    usage = {
        "customers": int(
            db.execute(
                select(func.count(Customer.id)).where(Customer.organization_id == org_id)
            ).scalar_one()
        ),
        "invoices": int(
            db.execute(
                select(func.count(Invoice.id)).where(Invoice.organization_id == org_id)
            ).scalar_one()
        ),
        "imports": int(
            db.execute(
                select(func.count(ImportJob.id)).where(ImportJob.organization_id == org_id)
            ).scalar_one()
        ),
        "agent_runs": int(
            db.execute(
                select(func.count(AgentRun.id)).where(AgentRun.organization_id == org_id)
            ).scalar_one()
        ),
        "payment_links": int(
            db.execute(
                select(func.count(PaymentLink.id)).where(PaymentLink.organization_id == org_id)
            ).scalar_one()
        ),
        "outbound_messages": int(
            db.execute(
                select(func.count(OutboundMessage.id)).where(
                    OutboundMessage.organization_id == org_id
                )
            ).scalar_one()
        ),
        "team_members": int(
            db.execute(
                select(func.count(Membership.id)).where(
                    Membership.organization_id == org_id, Membership.is_active.is_(True)
                )
            ).scalar_one()
        ),
    }
    return {
        "billing_active": False,
        "pricing_status": "unvalidated_hypothesis",
        "disclaimer": (
            "Pricing tiers below are unvalidated pilot hypotheses only. "
            "No subscription billing or automatic charges are enabled."
        ),
        "usage": usage,
        "plan_hypotheses": [
            {
                "tier": "Starter",
                "price_inr_monthly": 499,
                "limits": {"customers": 100, "invoices_per_month": 300, "team_members": 2},
                "features": ["Tally/CSV Imports", "Core Ledger", "Manual Portal Links"],
            },
            {
                "tier": "Growth",
                "price_inr_monthly": 1499,
                "limits": {"customers": 500, "invoices_per_month": 2000, "team_members": 5},
                "features": [
                    "PredictIQ & CustomerIQ",
                    "CashIQ & Cash Rescue",
                    "Bank Reconciliation",
                ],
            },
            {
                "tier": "Business",
                "price_inr_monthly": 3999,
                "limits": {"customers": 2500, "invoices_per_month": 10000, "team_members": 15},
                "features": [
                    "AgentIQ Multilingual",
                    "MSME Protection Review",
                    "Digital Twin Scenarios",
                ],
            },
        ],
    }


@router.patch("/organization/profile")
def update_org_profile_route(
    payload: OrgProfileUpdateRequest,
    ctx: AuthContext = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    org = ctx.organization
    if payload.legal_name is not None:
        org.legal_name = payload.legal_name.strip() or None
    if payload.gstin is not None:
        cleaned_gstin = payload.gstin.strip().upper()
        if cleaned_gstin and not _GSTIN_RE.match(cleaned_gstin):
            raise CollectIQError(
                "Invalid Indian GSTIN format (expected 15-character alphanumeric GSTIN).",
                status_code=422,
            )
        org.gstin = cleaned_gstin or None
    if payload.default_credit_terms_days is not None:
        org.default_credit_terms_days = payload.default_credit_terms_days
    record_audit_log(
        db,
        organization_id=org.id,
        actor_id=ctx.user_id,
        action="organization.profile_updated",
        entity_type="organization",
        entity_id=org.id,
        request_id=ctx.request_id,
        after_summary=payload.model_dump(exclude_unset=True),
    )
    db.commit()
    return {
        "id": str(org.id),
        "legal_name": org.legal_name,
        "gstin": org.gstin,
        "default_credit_terms_days": org.default_credit_terms_days,
    }


@router.get("/organization/export")
def export_org_data_route(
    ctx: AuthContext = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """DPDP-aligned tenant data portability export (zero secrets/tokens included)."""
    org_id = ctx.organization_id
    customers = (
        db.execute(select(Customer).where(Customer.organization_id == org_id)).scalars().all()
    )
    invoices = db.execute(select(Invoice).where(Invoice.organization_id == org_id)).scalars().all()
    payments = db.execute(select(Payment).where(Payment.organization_id == org_id)).scalars().all()
    convs = (
        db.execute(select(Conversation).where(Conversation.organization_id == org_id))
        .scalars()
        .all()
    )
    record_audit_log(
        db,
        organization_id=org_id,
        actor_id=ctx.user_id,
        action="organization.data_exported",
        entity_type="organization",
        entity_id=org_id,
        request_id=ctx.request_id,
        after_summary={
            "customers": len(customers),
            "invoices": len(invoices),
            "payments": len(payments),
        },
    )
    db.commit()
    return {
        "organization": {
            "id": str(ctx.organization.id),
            "name": ctx.organization.name,
            "legal_name": ctx.organization.legal_name,
            "gstin": ctx.organization.gstin,
            "currency": ctx.organization.default_currency,
            "timezone": ctx.organization.timezone,
        },
        "customers": [
            {
                "id": str(c.id),
                "display_name": c.display_name,
                "gstin": c.gstin,
                "email": c.email,
                "credit_terms_days": c.credit_terms_days,
            }
            for c in customers
        ],
        "invoices": [
            {
                "id": str(i.id),
                "invoice_number": i.invoice_number,
                "invoice_date": i.invoice_date.isoformat(),
                "due_date": i.due_date.isoformat(),
                "total_amount": f"{i.total_amount:.2f}",
                "outstanding_amount": f"{i.outstanding_amount:.2f}",
                "status": i.status,
            }
            for i in invoices
        ],
        "payments": [
            {
                "id": str(p.id),
                "payment_date": p.payment_date.isoformat(),
                "amount": f"{p.amount:.2f}",
                "payment_mode": p.payment_mode,
                "reference_number": p.reference_number,
                "status": p.status,
            }
            for p in payments
        ],
        "conversations_count": len(convs),
    }


@router.post("/organization/support", status_code=status.HTTP_201_CREATED)
def submit_support_feedback_route(
    payload: SupportFeedbackRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    record_audit_log(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        action="organization.support_feedback",
        entity_type="support_ticket",
        entity_id=None,
        request_id=ctx.request_id,
        after_summary={
            "category": payload.category,
            "subject": payload.subject.strip(),
            "message": payload.message.strip()[:500],
        },
    )
    db.commit()
    return {"status": "logged", "message": "Support feedback recorded in workspace audit trail."}
