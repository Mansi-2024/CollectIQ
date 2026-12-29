from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ImportMappingUpdate(BaseModel):
    column_mapping: dict[str, str] = Field(min_length=1)


class ImportJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    file_name: str
    file_type: str
    file_hash_sha256: str | None = None
    import_type: str = "invoices"
    source_preset: str
    status: str
    sheet_names: list[str] = Field(default_factory=list)
    selected_sheet: str | None = None
    detected_headers: list[str]
    column_mapping: dict[str, str]
    mapping_confidence: dict[str, str] = Field(default_factory=dict)
    total_rows: int
    valid_rows: int
    duplicate_rows: int = 0
    warning_rows: int = 0
    error_rows: int
    preview_rows: list[dict[str, Any]] = Field(default_factory=list)
    validation_errors: list[dict[str, Any]] = Field(default_factory=list)
    extracted_pdf_fields: dict[str, Any] | None = None
    committed_summary: dict[str, Any] | None = None
    ocr_used: bool
    ocr_available: bool = False
    is_duplicate_file: bool = False
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
