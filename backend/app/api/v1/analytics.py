import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import require_permission
from app.db.models import CustomReportTemplate, ScheduledReport, User
from app.db.session import get_db
from app.services.analytics_service import AnalyticsService
from app.services.custom_reports_service import CustomReportService

router = APIRouter()


class ScheduledReportCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    frequency: Literal["daily", "weekly", "monthly"] = "weekly"
    export_format: Literal["pdf", "xlsx"] = "pdf"
    recipients: list[str] = Field(min_length=1)
    filters: dict[str, Any] = Field(default_factory=dict)
    custom_template_id: uuid.UUID | None = None
    report_config: dict[str, Any] | None = None


class ScheduledReportUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    frequency: Literal["daily", "weekly", "monthly"] | None = None
    export_format: Literal["pdf", "xlsx"] | None = None
    recipients: list[str] | None = None
    filters: dict[str, Any] | None = None
    custom_template_id: uuid.UUID | None = None
    report_config: dict[str, Any] | None = None
    is_active: bool | None = None


class CustomReportRunRequest(BaseModel):
    title: str = "Reporte a Medida"
    dimension_1: str = "department"
    dimension_2: str | None = None
    metrics: list[str] = Field(
        default_factory=lambda: ["total", "open", "resolved", "sla_resolution_pct", "mttr_hours"]
    )
    filters: dict[str, Any] = Field(default_factory=dict)


class CustomReportTemplateCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None
    dimension_1: str = "department"
    dimension_2: str | None = None
    metrics: list[str] = Field(
        default_factory=lambda: ["total", "open", "resolved", "sla_resolution_pct", "mttr_hours"]
    )
    filters: dict[str, Any] = Field(default_factory=dict)


class CustomReportTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    dimension_1: str | None = None
    dimension_2: str | None = None
    metrics: list[str] | None = None
    filters: dict[str, Any] | None = None


def _serialize_report(r: ScheduledReport) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "name": r.name,
        "frequency": r.frequency,
        "export_format": r.export_format,
        "recipients": r.recipients,
        "filters": r.filters or {},
        "custom_template_id": str(r.custom_template_id) if r.custom_template_id else None,
        "report_config": r.report_config,
        "is_active": r.is_active,
        "last_sent_at": r.last_sent_at.isoformat() if r.last_sent_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def _serialize_custom_template(t: CustomReportTemplate) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "catalog_id": str(t.catalog_id),
        "name": t.name,
        "description": t.description,
        "dimension_1": t.dimension_1,
        "dimension_2": t.dimension_2,
        "metrics": t.metrics or [],
        "filters": t.filters or {},
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }


@router.get("/catalogs/{catalog_id}/analytics")
def get_catalog_analytics(
    catalog_id: uuid.UUID,
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    assignee_id: uuid.UUID | None = Query(default=None),
    role_id: uuid.UUID | None = Query(default=None),
    support_group_id: uuid.UUID | None = Query(default=None),
    category_id: uuid.UUID | None = Query(default=None),
    ticket_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> dict[str, Any]:
    return AnalyticsService(db).compute_catalog_analytics(
        catalog_id,
        date_from=date_from,
        date_to=date_to,
        assignee_id=assignee_id,
        role_id=role_id,
        support_group_id=support_group_id,
        category_id=category_id,
        ticket_type=ticket_type,
    )


@router.get("/catalogs/{catalog_id}/analytics/export.xlsx")
def export_analytics_excel(
    catalog_id: uuid.UUID,
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    assignee_id: uuid.UUID | None = Query(default=None),
    role_id: uuid.UUID | None = Query(default=None),
    support_group_id: uuid.UUID | None = Query(default=None),
    category_id: uuid.UUID | None = Query(default=None),
    ticket_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> Response:
    xlsx_bytes = AnalyticsService(db).export_excel(
        catalog_id,
        date_from=date_from,
        date_to=date_to,
        assignee_id=assignee_id,
        role_id=role_id,
        support_group_id=support_group_id,
        category_id=category_id,
        ticket_type=ticket_type,
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="reporte_kpis.xlsx"'},
    )


@router.get("/catalogs/{catalog_id}/analytics/export.pdf")
def export_analytics_pdf(
    catalog_id: uuid.UUID,
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    assignee_id: uuid.UUID | None = Query(default=None),
    role_id: uuid.UUID | None = Query(default=None),
    support_group_id: uuid.UUID | None = Query(default=None),
    category_id: uuid.UUID | None = Query(default=None),
    ticket_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> Response:
    pdf_bytes = AnalyticsService(db).export_pdf(
        catalog_id,
        date_from=date_from,
        date_to=date_to,
        assignee_id=assignee_id,
        role_id=role_id,
        support_group_id=support_group_id,
        category_id=category_id,
        ticket_type=ticket_type,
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
        db.scalars(
            select(ScheduledReport)
            .where(ScheduledReport.catalog_id == catalog_id)
            .order_by(ScheduledReport.created_at.desc())
        )
    )
    return [_serialize_report(r) for r in rows]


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
    db.refresh(rep)
    return _serialize_report(rep)


@router.patch("/catalogs/{catalog_id}/scheduled-reports/{report_id}")
def update_scheduled_report(
    catalog_id: uuid.UUID,
    report_id: uuid.UUID,
    payload: ScheduledReportUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> dict[str, Any]:
    rep = db.scalar(
        select(ScheduledReport).where(
            ScheduledReport.id == report_id, ScheduledReport.catalog_id == catalog_id
        )
    )
    if rep is None:
        raise HTTPException(status_code=404, detail="Reporte programado no encontrado")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(rep, k, v)
    db.commit()
    db.refresh(rep)
    return _serialize_report(rep)


@router.delete("/catalogs/{catalog_id}/scheduled-reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_scheduled_report(
    catalog_id: uuid.UUID,
    report_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> Response:
    rep = db.scalar(
        select(ScheduledReport).where(
            ScheduledReport.id == report_id, ScheduledReport.catalog_id == catalog_id
        )
    )
    if rep is None:
        raise HTTPException(status_code=404, detail="Reporte programado no encontrado")
    db.delete(rep)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/catalogs/{catalog_id}/scheduled-reports/{report_id}/run")
def run_single_scheduled_report(
    catalog_id: uuid.UUID,
    report_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> dict[str, Any]:
    rep = db.scalar(
        select(ScheduledReport).where(
            ScheduledReport.id == report_id, ScheduledReport.catalog_id == catalog_id
        )
    )
    if rep is None:
        raise HTTPException(status_code=404, detail="Reporte programado no encontrado")
    AnalyticsService(db).run_single_scheduled_report(rep)
    db.commit()
    db.refresh(rep)
    return {"queued": 1, "report": _serialize_report(rep)}


@router.post("/analytics/scheduled-reports/run")
def run_scheduled_reports(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> dict[str, int]:
    sent = AnalyticsService(db).run_scheduled_reports()
    db.commit()
    return {"queued_reports": sent}


# === Reportes a Medida (Bloque 2) ===


@router.get("/catalogs/{catalog_id}/custom-reports/metadata")
def get_custom_report_metadata(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> dict[str, Any]:
    return CustomReportService(db).get_metadata(catalog_id)


@router.post("/catalogs/{catalog_id}/custom-reports/run")
def run_custom_report(
    catalog_id: uuid.UUID,
    payload: CustomReportRunRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> dict[str, Any]:
    try:
        return CustomReportService(db).run_report(
            catalog_id,
            dimension_1=payload.dimension_1,
            dimension_2=payload.dimension_2,
            metrics=payload.metrics,
            filters=payload.filters,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/catalogs/{catalog_id}/custom-reports/export.xlsx")
def export_custom_report_excel(
    catalog_id: uuid.UUID,
    payload: CustomReportRunRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> Response:
    try:
        data = CustomReportService(db).export_excel(
            catalog_id,
            title=payload.title or "Reporte a Medida",
            dimension_1=payload.dimension_1,
            dimension_2=payload.dimension_2,
            metrics=payload.metrics,
            filters=payload.filters,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="reporte_a_medida.xlsx"'},
    )


@router.post("/catalogs/{catalog_id}/custom-reports/export.pdf")
def export_custom_report_pdf(
    catalog_id: uuid.UUID,
    payload: CustomReportRunRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> Response:
    try:
        data = CustomReportService(db).export_pdf(
            catalog_id,
            title=payload.title or "Reporte a Medida",
            dimension_1=payload.dimension_1,
            dimension_2=payload.dimension_2,
            metrics=payload.metrics,
            filters=payload.filters,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="reporte_a_medida.pdf"'},
    )


@router.get("/catalogs/{catalog_id}/custom-reports/templates")
def list_custom_report_templates(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(CustomReportTemplate)
            .where(CustomReportTemplate.catalog_id == catalog_id)
            .order_by(CustomReportTemplate.updated_at.desc())
        )
    )
    return [_serialize_custom_template(r) for r in rows]


@router.post(
    "/catalogs/{catalog_id}/custom-reports/templates",
    status_code=status.HTTP_201_CREATED,
)
def create_custom_report_template(
    catalog_id: uuid.UUID,
    payload: CustomReportTemplateCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("reports.view_catalog")),
) -> dict[str, Any]:
    tpl = CustomReportTemplate(
        catalog_id=catalog_id,
        created_by_id=current_user.id,
        **payload.model_dump(),
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return _serialize_custom_template(tpl)


@router.patch("/catalogs/{catalog_id}/custom-reports/templates/{template_id}")
def update_custom_report_template(
    catalog_id: uuid.UUID,
    template_id: uuid.UUID,
    payload: CustomReportTemplateUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> dict[str, Any]:
    tpl = db.scalar(
        select(CustomReportTemplate).where(
            CustomReportTemplate.id == template_id,
            CustomReportTemplate.catalog_id == catalog_id,
        )
    )
    if tpl is None:
        raise HTTPException(status_code=404, detail="Plantilla de reporte no encontrada")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(tpl, k, v)
    db.commit()
    db.refresh(tpl)
    return _serialize_custom_template(tpl)


@router.delete(
    "/catalogs/{catalog_id}/custom-reports/templates/{template_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_custom_report_template(
    catalog_id: uuid.UUID,
    template_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports.view_catalog")),
) -> Response:
    tpl = db.scalar(
        select(CustomReportTemplate).where(
            CustomReportTemplate.id == template_id,
            CustomReportTemplate.catalog_id == catalog_id,
        )
    )
    if tpl is None:
        raise HTTPException(status_code=404, detail="Plantilla de reporte no encontrada")
    db.delete(tpl)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
