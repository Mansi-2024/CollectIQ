import json
import sys
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import CollectIQError, NotFoundError
from app.models.enums import AllocationStatus, InvoiceStatus
from app.models.intelligence import ModelVersion, RiskPrediction
from app.models.receivables import Customer, Invoice, Payment, PaymentAllocation
from app.modules.receivables.money import ZERO, business_today
from app.modules.receivables.service import TERMINAL_INACTIVE_STATUSES
from app.services.audit import record_audit_log

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ml.features.builder import build_temporal_features  # noqa: E402
from ml.inference.predictor import (  # noqa: E402
    find_latest_trusted_artifact,
    load_model_bundle,
    normalize_artifact_dir,
    predict_batch,
    resolve_artifact_path,
)
from ml.training.train_predictiq import train_and_evaluate  # noqa: E402


def register_artifact_for_org(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID | None,
    metadata: dict[str, Any],
    request_id: str | None = None,
) -> ModelVersion:
    # Deactivate previous active models for this organization
    prev_models = (
        db.execute(
            select(ModelVersion).where(
                ModelVersion.organization_id == organization_id,
                ModelVersion.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )
    for m in prev_models:
        m.is_active = False

    splits = metadata.get("splits", {})
    mv = ModelVersion(
        organization_id=organization_id,
        version_tag=metadata["version_tag"],
        dataset_source=metadata["dataset_source"],
        classifier_algorithm=metadata["classifier_algorithm"],
        regressor_algorithm=metadata["regressor_algorithm"],
        calibration_method=metadata["calibration_method"],
        train_window_start=date.fromisoformat(splits["train_window_start"])
        if splits.get("train_window_start")
        else None,
        train_window_end=date.fromisoformat(splits["train_window_end"])
        if splits.get("train_window_end")
        else None,
        test_window_start=date.fromisoformat(splits["test_window_start"])
        if splits.get("test_window_start")
        else None,
        test_window_end=date.fromisoformat(splits["test_window_end"])
        if splits.get("test_window_end")
        else None,
        feature_names=metadata.get("feature_columns", []),
        metrics_json=metadata.get("metrics", {}),
        artifact_dir=normalize_artifact_dir(metadata["artifact_dir"]),
        is_active=True,
        trained_by_user_id=actor_id,
    )
    db.add(mv)
    db.flush()
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="predictiq.model_trained",
        entity_type="model_version",
        entity_id=mv.id,
        request_id=request_id,
        after_summary={
            "version_tag": mv.version_tag,
            "dataset_source": mv.dataset_source,
            "classifier": mv.classifier_algorithm,
            "regressor": mv.regressor_algorithm,
        },
    )
    db.commit()
    db.refresh(mv)
    return mv


def train_model_for_org(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID,
    request_id: str | None = None,
) -> ModelVersion:
    """Train a versioned PredictIQ model using synthetic MSME v2 dataset (clearly labeled)."""
    metadata = train_and_evaluate(dataset_source="synthetic_indian_msme_v2")
    return register_artifact_for_org(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        metadata=metadata,
        request_id=request_id,
    )


def get_active_model(db: Session, *, organization_id: UUID) -> ModelVersion | None:
    return db.execute(
        select(ModelVersion)
        .where(
            ModelVersion.organization_id == organization_id,
            ModelVersion.is_active.is_(True),
        )
        .order_by(ModelVersion.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def get_model_availability_status(db: Session, *, organization_id: UUID) -> dict[str, Any]:
    """Return honest availability state for the organization's payment-risk model."""
    active = get_active_model(db, organization_id=organization_id)
    if active is not None:
        resolved = resolve_artifact_path(active.artifact_dir)
        if (resolved / "model_bundle.joblib").exists():
            return {
                "status": "available",
                "version_tag": active.version_tag,
                "dataset_source": active.dataset_source,
                "artifact_dir": normalize_artifact_dir(active.artifact_dir),
                "message": "Trusted payment risk model is loaded and verified.",
            }
    trusted = find_latest_trusted_artifact()
    if trusted is not None:
        return {
            "status": "ready_to_register",
            "version_tag": trusted.name,
            "dataset_source": "synthetic_indian_msme_v2",
            "artifact_dir": normalize_artifact_dir(trusted),
            "message": (
                "Verified pre-trained model is bundled and ready for automatic registration."
            ),
        }
    return {
        "status": "historical_fallback",
        "version_tag": None,
        "dataset_source": None,
        "artifact_dir": None,
        "message": (
            "No model artifact found on server. Using honest historical customer payment "
            "averages until a verified model is provisioned."
        ),
    }


def ensure_model_and_scores_for_org(
    db: Session,
    *,
    organization_id: UUID,
    actor_id: UUID | None = None,
    timezone_name: str = "Asia/Kolkata",
    score_missing_only: bool = True,
) -> dict[str, Any]:
    """Idempotently register the trusted bundled artifact and score missing eligible invoices."""
    active = get_active_model(db, organization_id=organization_id)
    artifact_ok = (
        active is not None
        and (resolve_artifact_path(active.artifact_dir) / "model_bundle.joblib").exists()
    )
    registered_new = False

    if not artifact_ok:
        trusted_dir = find_latest_trusted_artifact()
        if trusted_dir is None:
            return {
                "status": "artifact_unavailable",
                "model_version": None,
                "registered_new": False,
                "scored_count": 0,
            }
        meta_path = trusted_dir / "metadata.json"
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        # Reuse existing row for this tag if present instead of colliding with unique constraint
        existing_same_tag = db.execute(
            select(ModelVersion).where(
                ModelVersion.organization_id == organization_id,
                ModelVersion.version_tag == metadata["version_tag"],
            )
        ).scalar_one_or_none()
        if existing_same_tag is not None:
            prev_actives = (
                db.execute(
                    select(ModelVersion).where(
                        ModelVersion.organization_id == organization_id,
                        ModelVersion.is_active.is_(True),
                    )
                )
                .scalars()
                .all()
            )
            for m in prev_actives:
                m.is_active = False
            existing_same_tag.artifact_dir = normalize_artifact_dir(metadata["artifact_dir"])
            existing_same_tag.is_active = True
            db.commit()
            db.refresh(existing_same_tag)
            active = existing_same_tag
        else:
            active = register_artifact_for_org(
                db,
                organization_id=organization_id,
                actor_id=actor_id,
                metadata=metadata,
            )
            registered_new = True

    assert active is not None
    # Check which open invoices already have a prediction from this active model version
    open_ids = {
        row[0]
        for row in db.execute(
            select(Invoice.id).where(
                Invoice.organization_id == organization_id,
                Invoice.outstanding_amount > ZERO,
                Invoice.status.notin_(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value}),
            )
        ).all()
    }
    if not open_ids:
        return {
            "status": "no_open_invoices",
            "model_version": active.version_tag,
            "registered_new": registered_new,
            "scored_count": 0,
        }

    existing_scored_ids = {
        row[0]
        for row in db.execute(
            select(RiskPrediction.invoice_id).where(
                RiskPrediction.organization_id == organization_id,
                RiskPrediction.model_version_id == active.id,
                RiskPrediction.invoice_id.in_(open_ids),
            )
        ).all()
    }
    missing_ids = open_ids - existing_scored_ids
    if score_missing_only and not missing_ids:
        return {
            "status": "up_to_date",
            "model_version": active.version_tag,
            "registered_new": registered_new,
            "scored_count": 0,
        }

    target_ids = missing_ids if score_missing_only else None
    scored = score_open_invoices(
        db,
        organization_id=organization_id,
        timezone_name=timezone_name,
        only_invoice_ids=target_ids,
    )
    return {
        "status": "scored",
        "model_version": active.version_tag,
        "registered_new": registered_new,
        "scored_count": len(scored),
    }


def _build_org_dataframes(
    db: Session, *, organization_id: UUID
) -> tuple[pd.DataFrame, pd.DataFrame]:
    invoices = (
        db.execute(select(Invoice).where(Invoice.organization_id == organization_id))
        .scalars()
        .all()
    )
    alloc_rows = db.execute(
        select(PaymentAllocation.invoice_id, Payment.payment_date)
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .where(
            PaymentAllocation.organization_id == organization_id,
            PaymentAllocation.status == AllocationStatus.ACTIVE.value,
        )
    ).all()
    pay_dates_by_inv: dict[UUID, list[date]] = {}
    pay_records: list[dict[str, Any]] = []
    inv_num_by_id = {inv.id: inv.invoice_number for inv in invoices}

    for inv_id, p_date in alloc_rows:
        pay_dates_by_inv.setdefault(inv_id, []).append(p_date)
        pay_records.append(
            {
                "invoice_number": inv_num_by_id.get(inv_id, ""),
                "payment_date": p_date.isoformat(),
            }
        )

    inv_records: list[dict[str, Any]] = []
    for inv in invoices:
        p_dates = sorted(pay_dates_by_inv.get(inv.id, []))
        settle_date = (
            p_dates[-1].isoformat() if (inv.status == InvoiceStatus.PAID.value and p_dates) else ""
        )
        inv_records.append(
            {
                "invoice_id": str(inv.id),
                "invoice_number": inv.invoice_number,
                "customer_id": str(inv.customer_id),
                "invoice_date": inv.invoice_date.isoformat(),
                "due_date": inv.due_date.isoformat(),
                "credit_terms_days": (inv.due_date - inv.invoice_date).days,
                "total_amount": float(inv.total_amount),
                "full_settlement_date": settle_date,
                "status": inv.status,
            }
        )
    return pd.DataFrame(inv_records), pd.DataFrame(pay_records)


def score_open_invoices(
    db: Session,
    *,
    organization_id: UUID,
    timezone_name: str = "Asia/Kolkata",
    only_invoice_ids: set[UUID] | None = None,
) -> list[dict[str, Any]]:
    model_ver = get_active_model(db, organization_id=organization_id)
    if model_ver is None:
        raise CollectIQError(
            "No active PredictIQ model version trained for this organization yet.",
            code="MODEL_NOT_TRAINED",
            status_code=409,
        )

    inv_df, pay_df = _build_org_dataframes(db, organization_id=organization_id)
    if inv_df.empty:
        return []

    feat_df = build_temporal_features(inv_df, pay_df if not pay_df.empty else None)
    open_mask = ~feat_df["status"].isin(
        list(TERMINAL_INACTIVE_STATUSES | {InvoiceStatus.PAID.value})
    )
    if only_invoice_ids is not None:
        allowed_strs = {str(i) for i in only_invoice_ids}
        open_mask = open_mask & feat_df["invoice_id"].isin(allowed_strs)
    open_feat_df = feat_df[open_mask].reset_index(drop=True)
    if open_feat_df.empty:
        return []

    bundle = load_model_bundle(model_ver.artifact_dir)
    preds = predict_batch(bundle, open_feat_df)

    # Fetch customer names and live balances
    cust_map = {
        str(c.id): c.display_name
        for c in db.execute(select(Customer).where(Customer.organization_id == organization_id))
        .scalars()
        .all()
    }
    inv_map = {
        str(i.id): i
        for i in db.execute(select(Invoice).where(Invoice.organization_id == organization_id))
        .scalars()
        .all()
    }

    today = business_today(timezone_name)
    results: list[dict[str, Any]] = []

    for idx, pred in enumerate(preds):
        row = open_feat_df.iloc[idx]
        inv_id_str = str(row["invoice_id"])
        inv_obj = inv_map[inv_id_str]
        if inv_obj.outstanding_amount <= ZERO:
            continue

        rp = RiskPrediction(
            organization_id=organization_id,
            invoice_id=inv_obj.id,
            model_version_id=model_ver.id,
            feature_snapshot_date=today,
            late_probability=pred["late_probability"],
            risk_tier=pred["risk_tier"],
            expected_delay_days=pred["expected_delay_days"],
            p10_delay_days=pred["p10_delay_days"],
            p50_delay_days=pred["p50_delay_days"],
            p90_delay_days=pred["p90_delay_days"],
            insufficient_history=pred["insufficient_history"],
            settled_history_count=pred["settled_history_count"],
            top_drivers=pred["top_drivers"],
        )
        db.add(rp)
        results.append(
            {
                "invoice_id": inv_id_str,
                "invoice_number": inv_obj.invoice_number,
                "customer_id": str(inv_obj.customer_id),
                "customer_name": cust_map.get(str(inv_obj.customer_id), ""),
                "due_date": inv_obj.due_date.isoformat(),
                "outstanding_amount": f"{inv_obj.outstanding_amount:.2f}",
                "model_version": model_ver.version_tag,
                "dataset_source": model_ver.dataset_source,
                **pred,
            }
        )

    db.commit()
    results.sort(key=lambda r: float(r["late_probability"]), reverse=True)
    return results


def get_invoice_prediction(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
) -> dict[str, Any]:
    invoice = db.execute(
        select(Invoice).where(
            Invoice.id == invoice_id,
            Invoice.organization_id == organization_id,
        )
    ).scalar_one_or_none()
    if invoice is None:
        raise NotFoundError("Invoice not found.")

    latest = db.execute(
        select(RiskPrediction, ModelVersion.version_tag, ModelVersion.dataset_source)
        .join(ModelVersion, ModelVersion.id == RiskPrediction.model_version_id)
        .where(
            RiskPrediction.organization_id == organization_id,
            RiskPrediction.invoice_id == invoice_id,
        )
        .order_by(RiskPrediction.predicted_at.desc())
        .limit(1)
    ).first()
    if latest is None:
        raise NotFoundError("No prediction available for this invoice yet. Run scoring first.")

    rp, v_tag, ds_src = latest
    return {
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "outstanding_amount": f"{invoice.outstanding_amount:.2f}",
        "model_version": v_tag,
        "dataset_source": ds_src,
        "feature_snapshot_date": rp.feature_snapshot_date.isoformat(),
        "late_probability": rp.late_probability,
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
