"""Phase D REST API: Intelligent Dispute Resolution, Evidence, Partial Recovery & Timeline."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, require_roles
from app.database.session import get_db
from app.models.enums import MembershipRole
from app.modules.disputes.calculator import calculate_dispute_from_db
from app.modules.disputes.recommendations import compare_resolution_options
from app.modules.disputes.service import (
    _get_dispute_for_org,
    add_invoice_line_items,
    analyse_dispute_message,
    authorize_partial_recovery,
    create_dispute,
    download_dispute_evidence,
    draft_dispute_message,
    get_dispute_detail,
    get_dispute_financial_impact,
    list_dispute_timeline,
    list_disputes_paginated,
    list_invoice_line_items,
    recalculate_and_save_dispute,
    save_resolution_proposal,
    submit_dispute_for_approval,
    update_dispute_communication,
    update_dispute_status,
    upload_dispute_evidence,
)
from app.modules.receivables.money import ZERO, to_money

router = APIRouter(tags=["disputes_resolution"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)
ADMIN_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN)


# --- Request Schemas ---


class LineItemInput(BaseModel):
    line_number: int | None = None
    description: str = Field(min_length=1, max_length=240)
    quantity: Decimal = Field(gt=Decimal("0"))
    unit: str = Field(default="pcs", max_length=24)
    unit_price: Decimal = Field(ge=Decimal("0"))
    discount_pct: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("100"))
    discount_amount: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    tax_rate_pct: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("100"))
    tax_amount: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    delivered_quantity: Decimal | None = Field(default=None, ge=Decimal("0"))


class LineAllocationInput(BaseModel):
    invoice_line_item_id: UUID | None = None
    disputed_quantity: Decimal | None = Field(default=None, ge=Decimal("0"))
    claimed_unit_price: Decimal | None = Field(default=None, ge=Decimal("0"))
    claimed_amount: Decimal | None = Field(default=None, ge=Decimal("0"))


class DisputeCreateRequest(BaseModel):
    customer_id: UUID
    invoice_id: UUID | None = None
    category: str = Field(default="quantity_mismatch", max_length=48)
    categories: list[str] | None = None
    description: str = Field(min_length=3, max_length=2000)
    disputed_amount: Decimal | None = Field(default=None, gt=Decimal("0"))
    disputed_quantity: Decimal | None = Field(default=None, gt=Decimal("0"))
    requested_resolution: str | None = Field(default=None, max_length=64)
    priority: str = Field(default="medium", max_length=16)
    pause_reminders: bool = True
    source_channel: str = Field(default="manual", max_length=32)
    message_id: UUID | None = None
    full_invoice_disputed: bool = False
    line_allocations: list[LineAllocationInput] | None = None


class DisputeUpdateRequest(BaseModel):
    status: str | None = None
    priority: str | None = None
    resolution_notes: str | None = None
    pause_reminders: bool | None = None


class DisputeAnalyseMessageRequest(BaseModel):
    raw_text: str = Field(min_length=2, max_length=5000)
    customer_id: UUID | None = None
    invoice_id: UUID | None = None
    message_timestamp: datetime | None = None


class DisputeCalculateRequest(BaseModel):
    line_allocations: list[LineAllocationInput] | None = None
    manual_disputed_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    confirm_amounts: bool = False
    full_invoice_disputed: bool = False
    payment_allocation_ambiguous: bool = False


class CompareOptionsRequest(BaseModel):
    options: list[dict[str, Any]] = Field(min_length=1, max_length=10)


class ProposalCreateRequest(BaseModel):
    option_type: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=2, max_length=180)
    proposed_immediate_payment: Decimal | None = Field(default=None, ge=Decimal("0"))
    estimated_replacement_cost: Decimal | None = Field(default=None, ge=Decimal("0"))
    estimated_transport_cost: Decimal | None = Field(default=None, ge=Decimal("0"))
    estimated_inspection_cost: Decimal | None = Field(default=None, ge=Decimal("0"))
    proposed_adjustment_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    expected_resolution_date: date | None = None
    customer_agreed_payment_date: date | None = None
    rationale: str | None = None
    is_customer_visible: bool = False


class DraftMessageRequest(BaseModel):
    language: str = Field(default="english", max_length=24)
    tone: str = Field(default="professional", max_length=32)
    subject: str | None = Field(default=None, max_length=200)
    manual_body: str | None = Field(default=None, max_length=4000)


class UpdateCommRequest(BaseModel):
    body_text: str = Field(min_length=2, max_length=4000)


class RequestApprovalBody(BaseModel):
    action_type: str = Field(min_length=2, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)
    explanation: str = Field(min_length=3, max_length=500)


class AuthorizePartialRecoveryRequest(BaseModel):
    authorized_amount: Decimal = Field(gt=Decimal("0"))
    notes: str | None = Field(default=None, max_length=500)


class ResolveDisputeRequest(BaseModel):
    resolution_notes: str = Field(default="", max_length=2000)
    status: str = Field(default="resolved", max_length=32)


class ReopenDisputeRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=1000)


# --- Invoice Line Items (backward compatible) ---


@router.get("/invoices/{invoice_id}/line-items")
def list_invoice_lines_route(
    invoice_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return list_invoice_line_items(db, organization_id=ctx.organization_id, invoice_id=invoice_id)


@router.post("/invoices/{invoice_id}/line-items", status_code=status.HTTP_201_CREATED)
def add_invoice_lines_route(
    invoice_id: UUID,
    items: list[LineItemInput],
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return add_invoice_line_items(
        db,
        organization_id=ctx.organization_id,
        invoice_id=invoice_id,
        items=[it.model_dump() for it in items],
        actor_id=ctx.user_id,
        request_id=ctx.request_id,
    )


# --- Dispute Overview & CRUD ---


@router.get("/disputes")
def list_disputes_route(
    search: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    pending_evidence: bool = Query(default=False),
    pending_approval: bool = Query(default=False),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return list_disputes_paginated(
        db,
        organization_id=ctx.organization_id,
        timezone_name=ctx.organization.timezone,
        search=search,
        category=category,
        status_filter=status_filter,
        pending_evidence=pending_evidence,
        pending_approval=pending_approval,
        date_from=date_from,
        date_to=date_to,
        page=page,
        limit=limit,
    )


@router.post("/disputes/analyse-message")
def analyse_dispute_message_route(
    payload: DisputeAnalyseMessageRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return analyse_dispute_message(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        raw_text=payload.raw_text,
        customer_id=payload.customer_id,
        invoice_id=payload.invoice_id,
        message_timestamp=payload.message_timestamp,
    )


@router.post("/disputes", status_code=status.HTTP_201_CREATED)
def create_dispute_route(
    payload: DisputeCreateRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    d = create_dispute(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        customer_id=payload.customer_id,
        invoice_id=payload.invoice_id,
        category=payload.category,
        categories=payload.categories,
        description=payload.description,
        disputed_amount=payload.disputed_amount,
        disputed_quantity=payload.disputed_quantity,
        requested_resolution=payload.requested_resolution,
        priority=payload.priority,
        pause_reminders=payload.pause_reminders,
        source_channel=payload.source_channel,
        message_id=payload.message_id,
        full_invoice_disputed=payload.full_invoice_disputed,
        line_allocations=(
            [la.model_dump() for la in payload.line_allocations]
            if payload.line_allocations
            else None
        ),
        request_id=ctx.request_id,
    )
    return {
        "id": str(d.id),
        "status": d.status,
        "pause_reminders": d.pause_reminders,
        "disputed_amount": f"{d.disputed_amount:.2f}" if d.disputed_amount is not None else None,
        "eligible_collection_amount": (
            f"{d.eligible_collection_amount:.2f}"
            if d.eligible_collection_amount is not None
            else None
        ),
    }


@router.get("/disputes/{dispute_id}")
def get_dispute_detail_route(
    dispute_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return get_dispute_detail(
        db,
        organization_id=ctx.organization_id,
        dispute_id=dispute_id,
        timezone_name=ctx.organization.timezone,
    )


@router.patch("/disputes/{dispute_id}")
def update_dispute_route(
    dispute_id: UUID,
    payload: DisputeUpdateRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    d = update_dispute_status(
        db,
        organization_id=ctx.organization_id,
        dispute_id=dispute_id,
        actor_id=ctx.user_id,
        new_status=payload.status,
        priority=payload.priority,
        resolution_notes=payload.resolution_notes,
        pause_reminders=payload.pause_reminders,
        request_id=ctx.request_id,
    )
    return {"id": str(d.id), "status": d.status, "pause_reminders": d.pause_reminders}


# --- Calculation & Financial Impact ---


@router.post("/disputes/{dispute_id}/calculate")
def calculate_dispute_route(
    dispute_id: UUID,
    payload: DisputeCalculateRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return recalculate_and_save_dispute(
        db,
        organization_id=ctx.organization_id,
        dispute_id=dispute_id,
        actor_id=ctx.user_id,
        line_allocations=(
            [la.model_dump() for la in payload.line_allocations]
            if payload.line_allocations is not None
            else None
        ),
        manual_disputed_amount=payload.manual_disputed_amount,
        confirm_amounts=payload.confirm_amounts,
        full_invoice_disputed=payload.full_invoice_disputed,
        payment_allocation_ambiguous=payload.payment_allocation_ambiguous,
        request_id=ctx.request_id,
    )


@router.get("/disputes/{dispute_id}/financial-impact")
def dispute_financial_impact_route(
    dispute_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return get_dispute_financial_impact(
        db, organization_id=ctx.organization_id, dispute_id=dispute_id
    )


# --- Evidence (Private Authorized Access Only) ---


@router.get("/disputes/{dispute_id}/evidence")
def list_dispute_evidence_route(
    dispute_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    detail = get_dispute_detail(db, organization_id=ctx.organization_id, dispute_id=dispute_id)
    return {
        "storage_configured": detail["evidence_storage_configured"],
        "storage_backend": detail["evidence_storage_backend"],
        "checklist": detail["evidence_checklist"],
        "items": detail["evidence"],
    }


@router.post("/disputes/{dispute_id}/evidence", status_code=status.HTTP_201_CREATED)
async def upload_dispute_evidence_route(
    dispute_id: UUID,
    file: UploadFile = File(...),
    checklist_key: str = Form(default="other"),
    description: str = Form(default=""),
    is_customer_visible: bool = Form(default=True),
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    content = await file.read()
    return upload_dispute_evidence(
        db,
        organization_id=ctx.organization_id,
        dispute_id=dispute_id,
        filename=file.filename or "evidence",
        content=content,
        checklist_key=checklist_key,
        description=description,
        uploaded_by_type="user",
        uploaded_by_user_id=ctx.user_id,
        is_customer_visible=is_customer_visible,
    )


@router.get("/disputes/{dispute_id}/evidence/{evidence_id}")
def download_dispute_evidence_route(
    dispute_id: UUID,
    evidence_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Response:
    ev, data = download_dispute_evidence(
        db,
        organization_id=ctx.organization_id,
        dispute_id=dispute_id,
        evidence_id=evidence_id,
    )
    return Response(
        content=data,
        media_type=ev.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{ev.original_filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


# --- Recommendations, Comparison & Proposals ---


@router.get("/disputes/{dispute_id}/recommendations")
def dispute_recommendations_route(
    dispute_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    detail = get_dispute_detail(db, organization_id=ctx.organization_id, dispute_id=dispute_id)
    return {"recommendations": detail["recommendations"]}


@router.post("/disputes/{dispute_id}/compare-options")
def compare_dispute_options_route(
    dispute_id: UUID,
    payload: CompareOptionsRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    d = _get_dispute_for_org(db, ctx.organization_id, dispute_id)
    calc = calculate_dispute_from_db(db, organization_id=ctx.organization_id, dispute=d)
    outstanding = to_money(Decimal(calc["outstanding_balance"] or "0.00"))
    disp = (
        to_money(Decimal(calc["claimed_disputed_amount"]))
        if calc.get("claimed_disputed_amount")
        else None
    )
    undisp = (
        to_money(Decimal(calc["potentially_undisputed_amount"]))
        if calc.get("potentially_undisputed_amount")
        else None
    )
    return compare_resolution_options(
        outstanding_amount=outstanding if outstanding > ZERO else ZERO,
        disputed_amount=disp,
        undisputed_amount=undisp,
        options=payload.options,
    )


@router.post("/disputes/{dispute_id}/proposals", status_code=status.HTTP_201_CREATED)
def create_dispute_proposal_route(
    dispute_id: UUID,
    payload: ProposalCreateRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    prop = save_resolution_proposal(
        db,
        organization_id=ctx.organization_id,
        dispute_id=dispute_id,
        actor_id=ctx.user_id,
        **payload.model_dump(),
    )
    return {"id": str(prop.id), "status": prop.status, "version": prop.version}


# --- AI / Manual Communication Drafting & Approval ---


@router.post("/disputes/{dispute_id}/draft-message")
def draft_dispute_message_route(
    dispute_id: UUID,
    payload: DraftMessageRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return draft_dispute_message(
        db,
        organization_id=ctx.organization_id,
        dispute_id=dispute_id,
        actor_id=ctx.user_id,
        language=payload.language,
        tone=payload.tone,
        subject=payload.subject,
        manual_body=payload.manual_body,
    )


@router.patch("/disputes/{dispute_id}/communications/{comm_id}")
def update_dispute_comm_route(
    dispute_id: UUID,
    comm_id: UUID,
    payload: UpdateCommRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return update_dispute_communication(
        db,
        organization_id=ctx.organization_id,
        dispute_id=dispute_id,
        comm_id=comm_id,
        actor_id=ctx.user_id,
        body_text=payload.body_text,
    )


@router.post("/disputes/{dispute_id}/request-approval", status_code=status.HTTP_201_CREATED)
def request_dispute_approval_route(
    dispute_id: UUID,
    payload: RequestApprovalBody,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    appr = submit_dispute_for_approval(
        db,
        organization_id=ctx.organization_id,
        dispute_id=dispute_id,
        actor_id=ctx.user_id,
        action_type=payload.action_type,
        payload=payload.payload,
        explanation=payload.explanation,
        request_id=ctx.request_id,
    )
    return {"approval_request_id": str(appr.id), "status": appr.status}


# --- Partial Recovery, Resolve, Reopen & Timeline ---


@router.post("/disputes/{dispute_id}/authorize-partial-recovery")
def authorize_partial_recovery_route(
    dispute_id: UUID,
    payload: AuthorizePartialRecoveryRequest,
    ctx: AuthContext = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return authorize_partial_recovery(
        db,
        organization_id=ctx.organization_id,
        dispute_id=dispute_id,
        actor_id=ctx.user_id,
        authorized_amount=payload.authorized_amount,
        notes=payload.notes,
        request_id=ctx.request_id,
    )


@router.post("/disputes/{dispute_id}/resolve")
def resolve_dispute_route(
    dispute_id: UUID,
    payload: ResolveDisputeRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    target = payload.status if payload.status in {"resolved", "closed"} else "resolved"
    d = update_dispute_status(
        db,
        organization_id=ctx.organization_id,
        dispute_id=dispute_id,
        actor_id=ctx.user_id,
        new_status=target,
        resolution_notes=payload.resolution_notes or "Resolved after review.",
        request_id=ctx.request_id,
    )
    return {"id": str(d.id), "status": d.status, "pause_reminders": d.pause_reminders}


@router.post("/disputes/{dispute_id}/reopen")
def reopen_dispute_route(
    dispute_id: UUID,
    payload: ReopenDisputeRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    d = update_dispute_status(
        db,
        organization_id=ctx.organization_id,
        dispute_id=dispute_id,
        actor_id=ctx.user_id,
        new_status="reopened",
        resolution_notes=payload.reason,
        request_id=ctx.request_id,
    )
    return {"id": str(d.id), "status": d.status, "reopened_count": d.reopened_count}


@router.get("/disputes/{dispute_id}/timeline")
def dispute_timeline_route(
    dispute_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return list_dispute_timeline(db, organization_id=ctx.organization_id, dispute_id=dispute_id)
