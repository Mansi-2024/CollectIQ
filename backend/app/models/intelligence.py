import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base
from app.models.base_mixins import TimestampMixin, UUIDPrimaryKeyMixin, utc_now

MONEY = Numeric(14, 2)


class ImportRowError(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "import_row_errors"
    __table_args__ = (Index("ix_import_row_errors_org_job", "organization_id", "import_job_id"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    import_job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("import_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="error", nullable=False)
    field_name: Mapped[str] = mapped_column(String(80), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    raw_row: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class CustomerExternalIdentifier(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "customer_external_identifiers"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "source_system",
            "external_id",
            name="uq_cust_ext_id_org_source_ext",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    source_system: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(160), nullable=False)
    external_name: Mapped[str | None] = mapped_column(String(220), nullable=True)


class ModelVersion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "model_versions"
    __table_args__ = (
        UniqueConstraint("organization_id", "version_tag", name="uq_model_versions_org_tag"),
        Index("ix_model_versions_org_active", "organization_id", "is_active"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    version_tag: Mapped[str] = mapped_column(String(64), nullable=False)
    dataset_source: Mapped[str] = mapped_column(String(48), nullable=False)
    classifier_algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    regressor_algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    calibration_method: Mapped[str] = mapped_column(String(48), nullable=False)
    train_window_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    train_window_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    test_window_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    test_window_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    feature_names: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    artifact_dir: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    trained_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class RiskPrediction(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "risk_predictions"
    __table_args__ = (
        Index("ix_risk_predictions_org_invoice", "organization_id", "invoice_id"),
        Index("ix_risk_predictions_org_tier", "organization_id", "risk_tier"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("model_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    feature_snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    late_probability: Mapped[float] = mapped_column(Float, nullable=False)
    risk_tier: Mapped[str] = mapped_column(String(24), nullable=False)
    expected_delay_days: Mapped[float] = mapped_column(Float, nullable=False)
    p10_delay_days: Mapped[float] = mapped_column(Float, nullable=False)
    p50_delay_days: Mapped[float] = mapped_column(Float, nullable=False)
    p90_delay_days: Mapped[float] = mapped_column(Float, nullable=False)
    insufficient_history: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    settled_history_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    top_drivers: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    predicted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class CustomerPaymentProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "customer_payment_profiles"
    __table_args__ = (
        UniqueConstraint("organization_id", "customer_id", name="uq_cust_profile_org_cust"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    total_invoices: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    settled_invoices: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    avg_days_to_pay: Mapped[float | None] = mapped_column(Float, nullable=True)
    median_days_to_pay: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_delay_days: Mapped[float | None] = mapped_column(Float, nullable=True)
    on_time_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    late_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    partial_payment_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    trend_status: Mapped[str] = mapped_column(
        String(32), default="insufficient_history", nullable=False
    )
    drift_delta_days: Mapped[float | None] = mapped_column(Float, nullable=True)
    drift_explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class CashflowObligation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "cashflow_obligations"
    __table_args__ = (
        Index("ix_obligations_org_due", "organization_id", "due_date"),
        CheckConstraint("amount > 0", name="ck_cashflow_obligations_amount_pos"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(48), default="other", nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    recurrence: Mapped[str] = mapped_column(String(24), default="one_time", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="planned", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class ForecastRun(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "forecast_runs"
    __table_args__ = (Index("ix_forecast_runs_org_created", "organization_id", "created_at"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    horizon_weeks: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    scenario: Mapped[str] = mapped_column(String(24), default="expected", nullable=False)
    used_model_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
