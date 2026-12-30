from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, require_roles
from app.core.exceptions import NotFoundError
from app.database.session import get_db
from app.models.enums import MembershipRole
from app.models.intelligence import ModelVersion
from app.modules.predictiq.service import (
    ensure_model_and_scores_for_org,
    get_active_model,
    get_invoice_prediction,
    get_model_availability_status,
    score_open_invoices,
    train_model_for_org,
)
from app.modules.receivables.money import business_today
from app.services.audit import record_audit_log

router = APIRouter(prefix="/predictiq", tags=["predictiq"])

ADMIN_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN)
WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)


def _serialize_model(m: ModelVersion) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "version_tag": m.version_tag,
        "dataset_source": m.dataset_source,
        "classifier_algorithm": m.classifier_algorithm,
        "regressor_algorithm": m.regressor_algorithm,
        "calibration_method": m.calibration_method,
        "train_window_start": m.train_window_start.isoformat() if m.train_window_start else None,
        "train_window_end": m.train_window_end.isoformat() if m.train_window_end else None,
        "test_window_start": m.test_window_start.isoformat() if m.test_window_start else None,
        "test_window_end": m.test_window_end.isoformat() if m.test_window_end else None,
        "feature_names": m.feature_names,
        "metrics_json": m.metrics_json,
        "is_active": m.is_active,
        "created_at": m.created_at.isoformat(),
    }


@router.post("/train", status_code=status.HTTP_201_CREATED)
def train_model_route(
    ctx: AuthContext = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    mv = train_model_for_org(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        request_id=ctx.request_id,
    )
    return _serialize_model(mv)


@router.get("/models")
def list_models_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    models = (
        db.execute(
            select(ModelVersion)
            .where(ModelVersion.organization_id == ctx.organization_id)
            .order_by(ModelVersion.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [_serialize_model(m) for m in models]


@router.get("/evaluations")
def get_evaluations_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ensure_model_and_scores_for_org(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        timezone_name=ctx.organization.timezone,
        score_missing_only=True,
    )
    active = get_active_model(db, organization_id=ctx.organization_id)
    avail = get_model_availability_status(db, organization_id=ctx.organization_id)
    if active is None:
        return {"has_active_model": False, "active_model": None, "availability": avail}
    return {
        "has_active_model": True,
        "active_model": _serialize_model(active),
        "availability": avail,
    }


@router.post("/initialize")
def initialize_predictions_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Idempotently register the verified bundled model and score missing eligible invoices.

    Safe to call from Dashboard/Cash Flow without mutating financial ledger rows.
    """
    try:
        res = ensure_model_and_scores_for_org(
            db,
            organization_id=ctx.organization_id,
            actor_id=ctx.user_id,
            timezone_name=ctx.organization.timezone,
            score_missing_only=True,
        )
        return {
            **res,
            "availability": get_model_availability_status(db, organization_id=ctx.organization_id),
        }
    except Exception:
        return {
            "status": "unavailable",
            "model_version": None,
            "registered_new": False,
            "scored_count": 0,
            "availability": {
                "status": "historical_fallback",
                "message": "Payment estimates are temporarily unavailable; using past averages.",
            },
        }


@router.post("/score")
def score_open_invoices_route(
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = score_open_invoices(
        db,
        organization_id=ctx.organization_id,
        timezone_name=ctx.organization.timezone,
    )
    return {
        "scored_count": len(items),
        "high_risk_count": sum(1 for i in items if i["risk_tier"] == "high"),
        "medium_risk_count": sum(1 for i in items if i["risk_tier"] == "medium"),
        "low_risk_count": sum(1 for i in items if i["risk_tier"] == "low"),
        "items": items,
    }


@router.post("/models/{version_tag}/activate")
def activate_model_route(
    version_tag: str,
    ctx: AuthContext = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Roll back or switch active PredictIQ model version with audit trail."""
    target = db.execute(
        select(ModelVersion).where(
            ModelVersion.organization_id == ctx.organization_id,
            ModelVersion.version_tag == version_tag,
        )
    ).scalar_one_or_none()
    if target is None:
        raise NotFoundError(f"Model version '{version_tag}' not found.")

    current_actives = (
        db.execute(
            select(ModelVersion).where(
                ModelVersion.organization_id == ctx.organization_id,
                ModelVersion.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )
    for m in current_actives:
        m.is_active = False
    target.is_active = True
    record_audit_log(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        action="predictiq.model_activated",
        entity_type="model_version",
        entity_id=target.id,
        request_id=ctx.request_id,
        after_summary={"version_tag": target.version_tag},
    )
    db.commit()
    db.refresh(target)
    return _serialize_model(target)


@router.get("/risk")
def list_latest_risk_route(
    review_capacity: int | None = Query(default=None, ge=1, le=500),
    sort_by: str = Query(default="priority"),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ensure_model_and_scores_for_org(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        timezone_name=ctx.organization.timezone,
        score_missing_only=True,
    )
    active = get_active_model(db, organization_id=ctx.organization_id)
    avail = get_model_availability_status(db, organization_id=ctx.organization_id)
    if active is None:
        return {
            "has_active_model": False,
            "availability": avail,
            "model_version": None,
            "dataset_source": None,
            "high_risk_count": 0,
            "medium_risk_count": 0,
            "low_risk_count": 0,
            "already_overdue_count": 0,
            "insufficient_history_count": 0,
            "eventual_recovery_note": (
                "Late-payment probability is distinct from eventual recovery probability."
            ),
            "items": [],
        }

    import math

    from app.models.agent_recovery import Dispute, PaymentCommitment
    from app.models.intelligence import RiskPrediction
    from app.models.receivables import Customer, Invoice

    today = business_today(ctx.organization.timezone)
    # Pre-fetch active disputes & latest promises in 2 queries (zero N+1!)
    dispute_by_inv: dict[UUID, str] = {}
    for d_inv_id, d_cat in db.execute(
        select(Dispute.invoice_id, Dispute.category).where(
            Dispute.organization_id == ctx.organization_id,
            Dispute.invoice_id.is_not(None),
            Dispute.status.in_(["open", "under_investigation", "waiting_for_customer"]),
        )
    ).all():
        if d_inv_id is not None and d_inv_id not in dispute_by_inv:
            dispute_by_inv[d_inv_id] = str(d_cat)

    promise_by_inv: dict[UUID, dict[str, Any]] = {}
    for pm in (
        db.execute(
            select(PaymentCommitment)
            .where(
                PaymentCommitment.organization_id == ctx.organization_id,
                PaymentCommitment.invoice_id.is_not(None),
                PaymentCommitment.status.in_(
                    ["confirmed", "pending", "broken", "partially_fulfilled"]
                ),
            )
            .order_by(PaymentCommitment.created_at.desc())
        )
        .scalars()
        .all()
    ):
        if pm.invoice_id is not None and pm.invoice_id not in promise_by_inv:
            promise_by_inv[pm.invoice_id] = {
                "status": pm.status,
                "promised_amount": f"{pm.promised_amount:.2f}"
                if pm.promised_amount is not None
                else None,
                "expected_payment_date": pm.expected_payment_date.isoformat()
                if pm.expected_payment_date
                else None,
            }

    rows = db.execute(
        select(RiskPrediction, Invoice, Customer.display_name)
        .join(Invoice, Invoice.id == RiskPrediction.invoice_id)
        .join(Customer, Customer.id == Invoice.customer_id)
        .where(
            RiskPrediction.organization_id == ctx.organization_id,
            RiskPrediction.model_version_id == active.id,
        )
        .order_by(RiskPrediction.predicted_at.asc())
    ).all()

    latest_by_inv: dict[UUID, dict[str, Any]] = {}
    for rp, inv, cust_name in rows:
        if (
            inv.outstanding_amount <= 0
            or inv.status in {"paid", "cancelled", "written_off", "draft"}
        ):
            continue
        bal_f = max(0.0, float(inv.outstanding_amount))
        dpd = max(0, (today - inv.due_date).days)
        is_overdue = dpd > 0
        active_dispute_cat = dispute_by_inv.get(inv.id)
        latest_promise = promise_by_inv.get(inv.id)
        if active_dispute_cat:
            rec_action = "Resolve payment issue first (reminders paused)"
        elif latest_promise and latest_promise["status"] == "broken":
            rec_action = "Follow up on missed payment promise"
        elif is_overdue:
            rec_action = "Schedule payment follow-up or offer partial plan"
        elif rp.risk_tier == "high":
            rec_action = "Send polite reminder before due date"
        else:
            rec_action = "Monitor on regular schedule"

        # Transparent operational priority: calibrated late_probability * log-scaled exposure
        priority_score = round(float(rp.late_probability) * math.log1p(bal_f), 4)
        latest_by_inv[inv.id] = {
            "invoice_id": str(inv.id),
            "invoice_number": inv.invoice_number,
            "customer_id": str(inv.customer_id),
            "customer_name": cust_name,
            "due_date": inv.due_date.isoformat(),
            "days_past_due": dpd,
            "is_already_overdue": is_overdue,
            "prediction_scope": (
                "overdue_remaining_delay" if is_overdue else "pre_due_late_risk"
            ),
            "active_dispute_category": active_dispute_cat,
            "latest_promise": latest_promise,
            "recommended_action": rec_action,
            "eligibility_note": (
                f"Already {dpd} day(s) overdue. Showing observed overdue status; "
                "the original pre-due delay estimate is kept for historical reference only."
                if is_overdue
                else (
                    "More payment history needed (<3 paid invoices); estimate uses "
                    "a wider timing range."
                    if rp.insufficient_history
                    else "Upcoming invoice scored from prior settled history."
                )
            ),
            "outstanding_amount": f"{inv.outstanding_amount:.2f}",
            "model_version": active.version_tag,
            "dataset_source": active.dataset_source,
            "late_probability": rp.late_probability,
            "collection_priority_score": priority_score,
            "risk_tier": rp.risk_tier,
            "expected_delay_days": rp.expected_delay_days,
            "p10_delay_days": rp.p10_delay_days,
            "p50_delay_days": rp.p50_delay_days,
            "p90_delay_days": rp.p90_delay_days,
            "insufficient_history": rp.insufficient_history,
            "settled_history_count": rp.settled_history_count,
            "top_drivers": rp.top_drivers,
            "predicted_at": rp.predicted_at.isoformat(),
        }

    sort_key_map = {
        "priority": lambda r: float(r["collection_priority_score"]),
        "probability": lambda r: float(r["late_probability"]),
        "exposure": lambda r: float(r["outstanding_amount"]),
        "delay": lambda r: float(r["expected_delay_days"]),
    }
    key_fn = sort_key_map.get(sort_by, sort_key_map["priority"])
    all_items = sorted(latest_by_inv.values(), key=key_fn, reverse=True)
    for rank, item in enumerate(all_items, start=1):
        item["priority_rank"] = rank
    sliced = all_items[:review_capacity] if review_capacity else all_items

    upcoming_items = [i for i in all_items if not i["is_already_overdue"]]
    return {
        "has_active_model": True,
        "availability": avail,
        "model_version": active.version_tag,
        "dataset_source": active.dataset_source,
        "total_scored": len(all_items),
        "review_capacity": review_capacity,
        "sort_by": sort_by,
        "high_risk_count": sum(1 for i in upcoming_items if i["risk_tier"] == "high"),
        "medium_risk_count": sum(1 for i in upcoming_items if i["risk_tier"] == "medium"),
        "low_risk_count": sum(1 for i in upcoming_items if i["risk_tier"] == "low"),
        "total_high_risk_count": sum(1 for i in all_items if i["risk_tier"] == "high"),
        "already_overdue_count": sum(1 for i in all_items if i["is_already_overdue"]),
        "insufficient_history_count": sum(1 for i in all_items if i["insufficient_history"]),
        "eventual_recovery_note": (
            "Late-payment risk applies to upcoming invoices only. Already-overdue bills show "
            "observed days overdue, open issues, and active promises."
        ),
        "items": sliced,
    }


@router.get("/invoices/{invoice_id}")
def get_invoice_prediction_route(
    invoice_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return get_invoice_prediction(
        db,
        organization_id=ctx.organization_id,
        invoice_id=invoice_id,
    )
