from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, require_roles
from app.core.exceptions import NotFoundError
from app.database.session import get_db
from app.models.enums import MembershipRole
from app.models.operations import ImportJob
from app.modules.ingestion.service import (
    commit_import_job,
    create_import_job_from_upload,
    export_import_errors_csv,
    is_ocr_available,
    serialize_import_job,
    update_import_job_mapping,
)
from app.schemas.ingestion import ImportJobOut, ImportMappingUpdate

router = APIRouter(prefix="/imports", tags=["imports"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)


@router.get("/capabilities")
def get_ingestion_capabilities() -> dict[str, object]:
    return {
        "supported_formats": [".csv", ".xlsx", ".pdf"],
        "presets": ["tally", "zoho", "generic", "pdf"],
        "import_types": ["invoices", "payments"],
        "ocr_available": is_ocr_available(),
    }


@router.get("", response_model=list[ImportJobOut])
def list_import_jobs(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[ImportJobOut]:
    jobs = (
        db.execute(
            select(ImportJob)
            .where(ImportJob.organization_id == ctx.organization_id)
            .order_by(ImportJob.created_at.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    return [serialize_import_job(db, job) for job in jobs]


@router.post("/upload", response_model=ImportJobOut, status_code=status.HTTP_201_CREATED)
async def upload_import_file(
    file: UploadFile = File(...),
    import_type: str = Form(default="invoices"),
    source_preset: str | None = Form(default=None),
    sheet_name: str | None = Form(default=None),
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> ImportJobOut:
    from pathlib import Path

    from app.core.config import get_settings
    from app.core.exceptions import CollectIQError

    allowed = {
        ".csv": {"text/csv", "application/csv", "text/plain", "application/vnd.ms-excel"},
        ".xlsx": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
        ".pdf": {"application/pdf"},
    }
    suffix = Path(file.filename or "").suffix.lower()
    if file.content_type and file.content_type.split(";")[0].lower() not in allowed.get(
        suffix, set()
    ) | {"application/octet-stream"}:
        raise CollectIQError("Upload type does not match extension.", status_code=415)
    content = await file.read(get_settings().max_upload_size_mb * 1024 * 1024 + 1)
    job = create_import_job_from_upload(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        file_name=file.filename or "upload.csv",
        content=content,
        import_type=import_type,
        source_preset=source_preset,
        sheet_name=sheet_name,
        request_id=ctx.request_id,
    )
    return serialize_import_job(db, job)


@router.get("/{job_id}", response_model=ImportJobOut)
def get_import_job(
    job_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> ImportJobOut:
    job = db.execute(
        select(ImportJob).where(
            ImportJob.id == job_id,
            ImportJob.organization_id == ctx.organization_id,
        )
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Import job not found.")
    return serialize_import_job(db, job)


@router.patch("/{job_id}/mapping", response_model=ImportJobOut)
def update_mapping_route(
    job_id: UUID,
    payload: ImportMappingUpdate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> ImportJobOut:
    job = update_import_job_mapping(
        db,
        organization_id=ctx.organization_id,
        job_id=job_id,
        column_mapping=payload.column_mapping,
    )
    return serialize_import_job(db, job)


@router.post("/{job_id}/commit", response_model=ImportJobOut)
def commit_import_route(
    job_id: UUID,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> ImportJobOut:
    job = commit_import_job(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        job_id=job_id,
        timezone_name=ctx.organization.timezone,
        request_id=ctx.request_id,
    )
    return serialize_import_job(db, job)


@router.get("/{job_id}/errors/export")
def export_errors_route(
    job_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Response:
    csv_text = export_import_errors_csv(
        db,
        organization_id=ctx.organization_id,
        job_id=job_id,
    )
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="import_errors_{job_id}.csv"'},
    )
