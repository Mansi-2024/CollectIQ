"""Filtered financial reports & UTF-8 CSV export API (`/api/v1/reports/*`)."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context
from app.database.session import get_db
from app.modules.reports.service import build_report, export_report_csv

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("")
def get_report_route(
    report_type: str = Query(default="receivables"),
    customer_id: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    status: str = Query(default="open"),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return build_report(
        db,
        organization_id=ctx.organization_id,
        report_type=report_type,
        customer_id=customer_id,
        date_from=date_from,
        date_to=date_to,
        status_filter=status,
        timezone_name=ctx.organization.timezone,
    )


@router.get("/export.csv")
def export_report_csv_route(
    report_type: str = Query(default="receivables"),
    customer_id: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    status: str = Query(default="open"),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Response:
    report = build_report(
        db,
        organization_id=ctx.organization_id,
        report_type=report_type,
        customer_id=customer_id,
        date_from=date_from,
        date_to=date_to,
        status_filter=status,
        timezone_name=ctx.organization.timezone,
    )
    csv_bytes = export_report_csv(report)
    fname = f"collectiq_{report['report_type']}_{report['as_of_date']}.csv"
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
