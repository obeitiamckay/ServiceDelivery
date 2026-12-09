import io
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    CatalogSchedule,
    CsatSurveyConfig,
    EmailOutbox,
    LifecycleAuditEvent,
    ScheduledReport,
    ServiceCatalog,
    Ticket,
    TicketCsatResponse,
    TicketWorklog,
    User,
    UserCatalogRole,
)
from app.services.schedule_calculator import compute_working_seconds
from app.services.ticket_service import compute_sla_flag


class AnalyticsService:
    """Computes operational KPIs (SLA, Efficiency, Utilization, Workload) and exports Excel/PDF."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _query_tickets(
        self,
        catalog_id: uuid.UUID,
        *,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        assignee_id: uuid.UUID | None = None,
        role_id: uuid.UUID | None = None,
    ) -> list[Ticket]:
        stmt = select(Ticket).where(
            Ticket.catalog_id == catalog_id,
            Ticket.excluded_from_stats.is_(False),
        )
        if date_from is not None:
            stmt = stmt.where(Ticket.created_at >= date_from)
        if date_to is not None:
            stmt = stmt.where(Ticket.created_at <= date_to)
        if assignee_id is not None:
            stmt = stmt.where(Ticket.assignee_id == assignee_id)
        if role_id is not None:
            user_ids = list(
                self.db.scalars(
                    select(UserCatalogRole.user_id).where(
                        UserCatalogRole.catalog_id == catalog_id,
                        UserCatalogRole.role_id == role_id,
                    )
                )
            )
            stmt = stmt.where(Ticket.assignee_id.in_(user_ids) if user_ids else False)
        return list(self.db.scalars(stmt.order_by(Ticket.created_at.asc())))

    def compute_catalog_analytics(
        self,
        catalog_id: uuid.UUID,
        *,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        assignee_id: uuid.UUID | None = None,
        role_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        tickets = self._query_tickets(
            catalog_id,
            date_from=date_from,
            date_to=date_to,
            assignee_id=assignee_id,
            role_id=role_id,
        )
        total = len(tickets)
        flags = {"green": 0, "yellow": 0, "orange": 0, "red": 0}
        sla_met = 0
        sla_evaluated = 0
        total_assign_sec = 0
        total_active_sec = 0

        reopened_ids = set(
            self.db.scalars(
                select(LifecycleAuditEvent.entity_id).where(
                    LifecycleAuditEvent.catalog_id == catalog_id,
                    LifecycleAuditEvent.event_type == "ticket.notify_engineer_not_resolved",
                )
            )
        )
        fcr_count = 0

        tech_buckets: dict[uuid.UUID, dict[str, Any]] = defaultdict(
            lambda: {
                "assigned_total": 0,
                "open_workload": 0,
                "closed_or_resolved": 0,
                "active_handling_seconds": 0,
                "sla_met": 0,
                "sla_evaluated": 0,
            }
        )
        daily_counts: dict[str, dict[str, int]] = defaultdict(
            lambda: {"created": 0, "resolved": 0}
        )

        for t in tickets:
            f = compute_sla_flag(t)
            flags[f["flag"]] += 1
            total_assign_sec += t.time_to_assign_seconds
            total_active_sec += t.active_handling_seconds

            day_key = t.created_at.date().isoformat()
            daily_counts[day_key]["created"] += 1
            if t.status_code in ("resuelto", "cerrado"):
                daily_counts[day_key]["resolved"] += 1
                sla_evaluated += 1
                if t.sla_elapsed_working_seconds <= t.sla_target_minutes * 60:
                    sla_met += 1
                if str(t.id) not in reopened_ids:
                    fcr_count += 1

            if t.assignee_id:
                b = tech_buckets[t.assignee_id]
                b["assigned_total"] += 1
                b["active_handling_seconds"] += t.active_handling_seconds
                if t.status_code in ("resuelto", "cerrado"):
                    b["closed_or_resolved"] += 1
                    b["sla_evaluated"] += 1
                    if t.sla_elapsed_working_seconds <= t.sla_target_minutes * 60:
                        b["sla_met"] += 1
                else:
                    b["open_workload"] += 1

        schedule = self.db.scalar(
            select(CatalogSchedule).where(CatalogSchedule.catalog_id == catalog_id)
        )
        end_ref = date_to or datetime.now(timezone.utc)
        start_ref = date_from or (end_ref - timedelta(days=7))
        available_work_sec = max(1, compute_working_seconds(start_ref, end_ref, schedule))

        users_by_id = {
            u.id: u
            for u in self.db.scalars(
                select(User).where(User.id.in_(list(tech_buckets.keys())))
            )
        } if tech_buckets else {}

        # Phase 5: CSAT satisfaction survey analytics & agent worklog totals
        csat_cfg = self.db.scalar(
            select(CsatSurveyConfig).where(CsatSurveyConfig.catalog_id == catalog_id)
        )
        csat_scale_max = csat_cfg.scale_max if csat_cfg else 5
        csat_stmt = select(TicketCsatResponse).where(TicketCsatResponse.catalog_id == catalog_id)
        if date_from is not None:
            csat_stmt = csat_stmt.where(TicketCsatResponse.submitted_at >= date_from)
        if date_to is not None:
            csat_stmt = csat_stmt.where(TicketCsatResponse.submitted_at <= date_to)
        if assignee_id is not None:
            csat_stmt = csat_stmt.where(TicketCsatResponse.assignee_id == assignee_id)
        csat_rows = list(self.db.scalars(csat_stmt))

        csat_dist = {str(i): 0 for i in range(1, csat_scale_max + 1)}
        csat_by_tech: dict[uuid.UUID, list[int]] = defaultdict(list)
        satisfied_count = 0
        for cr in csat_rows:
            csat_dist[str(cr.score)] = csat_dist.get(str(cr.score), 0) + 1
            if cr.score >= max(1, int(round(cr.scale_max * 0.8))):
                satisfied_count += 1
            if cr.assignee_id:
                csat_by_tech[cr.assignee_id].append(cr.score)

        wl_stmt = select(TicketWorklog).where(TicketWorklog.catalog_id == catalog_id)
        if date_from is not None:
            wl_stmt = wl_stmt.where(TicketWorklog.worked_at >= date_from)
        if date_to is not None:
            wl_stmt = wl_stmt.where(TicketWorklog.worked_at <= date_to)
        if assignee_id is not None:
            wl_stmt = wl_stmt.where(TicketWorklog.agent_id == assignee_id)
        wl_by_tech: dict[uuid.UUID, int] = defaultdict(int)
        total_worklog_minutes = 0
        for wl in self.db.scalars(wl_stmt):
            wl_by_tech[wl.agent_id] += wl.minutes_spent
            total_worklog_minutes += wl.minutes_spent

        by_technician = []
        for uid, b in tech_buckets.items():
            u = users_by_id.get(uid)
            util_pct = round(min(100.0, (b["active_handling_seconds"] / available_work_sec) * 100), 1)
            tech_sla = (
                round((b["sla_met"] / b["sla_evaluated"]) * 100, 1)
                if b["sla_evaluated"] > 0
                else 100.0
            )
            tech_scores = csat_by_tech.get(uid, [])
            by_technician.append(
                {
                    "technician_id": str(uid),
                    "display_name": u.display_name if u else str(uid),
                    "assigned_total": b["assigned_total"],
                    "open_workload": b["open_workload"],
                    "closed_or_resolved": b["closed_or_resolved"],
                    "active_hours": round(b["active_handling_seconds"] / 3600, 2),
                    "worklog_minutes": wl_by_tech.get(uid, 0),
                    "csat_avg": round(sum(tech_scores) / len(tech_scores), 2)
                    if tech_scores
                    else None,
                    "utilization_pct": util_pct,
                    "sla_compliance_pct": tech_sla,
                }
            )

        avg_util = (
            round(sum(x["utilization_pct"] for x in by_technician) / len(by_technician), 1)
            if by_technician
            else 0.0
        )

        csat_avg = (
            round(sum(c.score for c in csat_rows) / len(csat_rows), 2) if csat_rows else None
        )
        csat_sat_pct = (
            round((satisfied_count / len(csat_rows)) * 100, 1) if csat_rows else None
        )

        return {
            "summary": {
                "total_tickets": total,
                "sla_compliance_pct": round((sla_met / sla_evaluated) * 100, 1)
                if sla_evaluated > 0
                else 100.0,
                "avg_time_to_assign_minutes": round((total_assign_sec / total) / 60, 1)
                if total > 0
                else 0.0,
                "avg_active_handling_minutes": round((total_active_sec / total) / 60, 1)
                if total > 0
                else 0.0,
                "first_contact_resolution_pct": round((fcr_count / sla_evaluated) * 100, 1)
                if sla_evaluated > 0
                else 100.0,
                "avg_utilization_pct": avg_util,
                "total_worklog_minutes": total_worklog_minutes,
                "csat_avg": csat_avg,
                "csat_satisfaction_pct": csat_sat_pct,
            },
            "csat": {
                "scale_max": csat_scale_max,
                "responses_count": len(csat_rows),
                "avg_score": csat_avg,
                "satisfaction_pct": csat_sat_pct,
                "distribution": csat_dist,
            },
            "sla_flags_breakdown": flags,
            "by_technician": by_technician,
            "daily_series": [
                {"date": d, **vals} for d, vals in sorted(daily_counts.items())
            ],
        }

    def export_excel(self, catalog_id: uuid.UUID, **filters: Any) -> bytes:
        analytics = self.compute_catalog_analytics(catalog_id, **filters)
        tickets = self._query_tickets(catalog_id, **filters)

        wb = Workbook()
        ws = wb.active
        ws.title = "Resumen KPIs"
        header_fill = PatternFill(start_color="7C3AED", end_color="7C3AED", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)

        ws.append(["Métrica", "Valor"])
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font

        s = analytics["summary"]
        ws.append(["Total Tickets (sin cancelados)", s["total_tickets"]])
        ws.append(["Cumplimiento SLA (%)", s["sla_compliance_pct"]])
        ws.append(["Tiempo Promedio Asignación (min)", s["avg_time_to_assign_minutes"]])
        ws.append(["Tiempo Promedio Atención (min)", s["avg_active_handling_minutes"]])
        ws.append(["Resolución Sin Reapertura (%)", s["first_contact_resolution_pct"]])
        ws.append(["Utilización Promedio (%)", s["avg_utilization_pct"]])

        ws2 = wb.create_sheet("Detalle Tickets")
        ws2.append(
            ["Número", "Tipo", "Título", "Estado", "Prioridad", "Asignación (s)", "Atención (s)"]
        )
        for cell in ws2[1]:
            cell.fill = header_fill
            cell.font = header_font
        for t in tickets:
            ws2.append(
                [
                    t.ticket_number,
                    t.ticket_type,
                    t.title,
                    t.status_code,
                    t.priority_code,
                    t.time_to_assign_seconds,
                    t.active_handling_seconds,
                ]
            )

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def export_pdf(self, catalog_id: uuid.UUID, **filters: Any) -> bytes:
        analytics = self.compute_catalog_analytics(catalog_id, **filters)
        catalog = self.db.scalar(select(ServiceCatalog).where(ServiceCatalog.id == catalog_id))
        cat_name = catalog.name if catalog else str(catalog_id)
        s = analytics["summary"]

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=letter)
        styles = getSampleStyleSheet()
        elements = [
            Paragraph(f"<b>ServiceDelivery · Reporte de KPIs ({cat_name})</b>", styles["Title"]),
            Spacer(1, 12),
            Paragraph(
                f"Generado: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
                styles["Normal"],
            ),
            Spacer(1, 14),
        ]

        kpi_rows = [
            ["Indicador", "Resultado"],
            ["Total de Tickets (excluyendo Cancelados)", str(s["total_tickets"])],
            ["Cumplimiento de SLA", f"{s['sla_compliance_pct']}%"],
            ["Tiempo Promedio de Asignación", f"{s['avg_time_to_assign_minutes']} min"],
            ["Tiempo Promedio de Atención Activa", f"{s['avg_active_handling_minutes']} min"],
            ["Resolución sin Reapertura", f"{s['first_contact_resolution_pct']}%"],
            ["Utilización Promedio de Técnicos", f"{s['avg_utilization_pct']}%"],
        ]
        table = Table(kpi_rows, colWidths=[300, 180])
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#7C3AED")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
                    ("PADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        elements.append(table)
        doc.build(elements)
        return buf.getvalue()

    def run_scheduled_reports(self) -> int:
        reports = list(
            self.db.scalars(select(ScheduledReport).where(ScheduledReport.is_active.is_(True)))
        )
        sent_count = 0
        for rep in reports:
            analytics = self.compute_catalog_analytics(rep.catalog_id)
            s = analytics["summary"]
            self.db.add(
                EmailOutbox(
                    catalog_id=rep.catalog_id,
                    to_addresses=rep.recipients,
                    subject=f"Reporte Programado ({rep.frequency}): {rep.name}",
                    body_text=(
                        f"Resumen KPIs ({rep.export_format.upper()}):\n"
                        f"- Total tickets: {s['total_tickets']}\n"
                        f"- Cumplimiento SLA: {s['sla_compliance_pct']}%\n"
                        f"- Utilización promedio: {s['avg_utilization_pct']}%\n"
                    ),
                    template_code="scheduled_kpi_report",
                )
            )
            rep.last_sent_at = datetime.now(timezone.utc)
            sent_count += 1
        self.db.flush()
        return sent_count
