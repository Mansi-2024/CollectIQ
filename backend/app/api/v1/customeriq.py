from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context
from app.database.session import get_db
from app.modules.customeriq.service import compute_and_upsert_profile, list_drift_alerts

router = APIRouter(tags=["customeriq"])


@router.get("/customers/{customer_id}/profile")
def get_customer_profile_route(
    customer_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return compute_and_upsert_profile(
        db,
        organization_id=ctx.organization_id,
        customer_id=customer_id,
    )


@router.get("/customers/{customer_id}/behaviour")
def get_customer_behaviour_route(
    customer_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = compute_and_upsert_profile(
        db,
        organization_id=ctx.organization_id,
        customer_id=customer_id,
    )
    return {
        "customer_id": profile["customer_id"],
        "customer_name": profile["customer_name"],
        "trend_status": profile["trend_status"],
        "baseline_avg_delay_days": profile["baseline_avg_delay_days"],
        "recent_avg_delay_days": profile["recent_avg_delay_days"],
        "drift_delta_days": profile["drift_delta_days"],
        "drift_explanation": profile["drift_explanation"],
        "settled_history": profile["settled_history"],
    }


@router.get("/customeriq/drift-alerts")
def get_drift_alerts_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    alerts = list_drift_alerts(db, organization_id=ctx.organization_id)
    return {"alert_count": len(alerts), "alerts": alerts}
