import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import require_permission
from app.db.models import ScheduledReport, User
from app.db.session import get_db
from app.services.analytics_service import AnalyticsService

router = APIRouter()


class ScheduledReportCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    frequency: Literal["daily", "weekly", "monthly"] = "weekly"
    export_format: Literal["pdf", "xlsx"] = "pdf"
    recipients: list[str] = Field(min_length=1)
    filters: dict[str, Any] = Field(default_factory=dict)


@router.get("/catalogs/{catalog_id}/analytics")
def get_catalog_analytics(
    catalog_id: uuid.UUID,
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    assignee_id: uuid.UUID | None = Query(default=None),
    role_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> dict[str, Any]:
    return AnalyticsService(db).compute_catalog_analytics(
        catalog_id,
        date_from=date_from,
        date_to=date_to,
        assignee_id=assignee_id,
        role_id=role_id,
    )


@router.get("/catalogs/{catalog_id}/analytics/export.xlsx")
def export_analytics_excel(
    catalog_id: uuid.UUID,
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    assignee_id: uuid.UUID | None = Query(default=None),
    role_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> Response:
    xlsx_bytes = AnalyticsService(db).export_excel(
        catalog_id,
        date_from=date_from,
        date_to=date_to,
        assignee_id=assignee_id,
        role_id=role_id,
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="reporte_kpis.xlsx"'},
    )


@router.get("/catalogs/{catalog_id}/analytics/export.pdf")
def export_analytics_pdf(
    catalog_id: uuid.UUID,
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    assignee_id: uuid.UUID | None = Query(default=None),
    role_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> Response:
    pdf_bytes = AnalyticsService(db).export_pdf(
        catalog_id,
        date_from=date_from,
        date_to=date_to,
        assignee_id=assignee_id,
        role_id=role_id,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="reporte_kpis.pdf"'},
    )


@router.get("/catalogs/{catalog_id}/scheduled-reports")
def list_scheduled_reports(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(select(ScheduledReport).where(ScheduledReport.catalog_id == catalog_id))
    )
    return [
        {
            "id": str(r.id),
            "name": r.name,
            "frequency": r.frequency,
            "export_format": r.export_format,
            "recipients": r.recipients,
            "last_sent_at": r.last_sent_at.isoformat() if r.last_sent_at else None,
        }
        for r in rows
    ]


@router.post("/catalogs/{catalog_id}/scheduled-reports", status_code=status.HTTP_201_CREATED)
def create_scheduled_report(
    catalog_id: uuid.UUID,
    payload: ScheduledReportCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> dict[str, Any]:
    rep = ScheduledReport(catalog_id=catalog_id, **payload.model_dump())
    db.add(rep)
    db.commit()
    return {"id": str(rep.id), "name": rep.name, "frequency": rep.frequency}


@router.post("/analytics/scheduled-reports/run")
def run_scheduled_reports(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> dict[str, int]:
    sent = AnalyticsService(db).run_scheduled_reports()
    db.commit()
    return {"queued_reports": sent}
