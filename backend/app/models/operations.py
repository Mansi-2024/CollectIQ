import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base
from app.models.base_mixins import TimestampMixin, UUIDPrimaryKeyMixin, utc_now
from app.models.enums import ActorType, ImportJobStatus, ImportSourcePreset


class ImportJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "import_jobs"
    __table_args__ = (
        Index("ix_import_jobs_org_status", "organization_id", "status"),
        Index("ix_import_jobs_org_hash", "organization_id", "file_hash_sha256"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(24), nullable=False)
    file_hash_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    import_type: Mapped[str] = mapped_column(String(24), default="invoices", nullable=False)
    source_preset: Mapped[str] = mapped_column(
        String(32),
        default=ImportSourcePreset.GENERIC.value,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        default=ImportJobStatus.UPLOADED.value,
        nullable=False,
    )
    sheet_names: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    selected_sheet: Mapped[str | None] = mapped_column(String(120), nullable=True)
    detected_headers: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    column_mapping: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, nullable=False)
    mapping_confidence: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, nullable=False)
    total_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    valid_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duplicate_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    warning_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    parsed_rows: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    validation_errors: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    extracted_pdf_fields: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    committed_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    ocr_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class AuditLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_org_created", "organization_id", "created_at"),
        Index("ix_audit_logs_org_entity", "organization_id", "entity_type", "entity_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    actor_type: Mapped[str] = mapped_column(
        String(24),
        default=ActorType.USER.value,
        nullable=False,
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    before_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    after_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
