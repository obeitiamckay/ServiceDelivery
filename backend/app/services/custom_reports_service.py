import io
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    CatalogSchedule,
    ServiceCatalog,
    SupportGroup,
    SystemSetting,
    Ticket,
    TicketCategory,
    TicketCsatResponse,
    TicketStatus,
    User,
)
from app.services.schedule_calculator import count_working_days, resolve_date_bounds

DIMENSIONS: list[dict[str, str]] = [
    {"key": "department", "label": "Departamento"},
    {"key": "manager", "label": "Manager / Jefe directo"},
    {"key": "assignee", "label": "Agente"},
    {"key": "support_group", "label": "Cola / Grupo"},
    {"key": "category", "label": "Categoría"},
    {"key": "subcategory", "label": "Subcategoría"},
    {"key": "ticket_type", "label": "Tipo (INC/SOL)"},
    {"key": "priority", "label": "Prioridad"},
    {"key": "status", "label": "Estado"},
    {"key": "device", "label": "Equipo / PC"},
    {"key": "day", "label": "Día"},
    {"key": "week", "label": "Semana"},
    {"key": "month", "label": "Mes"},
]
DIMENSION_MAP = {d["key"]: d["label"] for d in DIMENSIONS}

METRICS: list[dict[str, str]] = [
    {"key": "total", "label": "Total", "unit": ""},
    {"key": "open", "label": "Abiertos", "unit": ""},
    {"key": "resolved", "label": "Resueltos", "unit": ""},
    {"key": "workload_hours", "label": "Carga (h)", "unit": "h"},
    {"key": "workload_pct", "label": "Carga (%)", "unit": "%"},
    {"key": "sla_response_pct", "label": "SLA Respuesta (%)", "unit": "%"},
    {"key": "sla_resolution_pct", "label": "SLA Resolución (%)", "unit": "%"},
    {"key": "mttr_hours", "label": "MTTR (h)", "unit": "h"},
    {"key": "reopens", "label": "Reaperturas", "unit": ""},
    {"key": "csat", "label": "CSAT", "unit": ""},
]
METRIC_MAP = {m["key"]: m for m in METRICS}

PRIORITY_LABELS = {
    "critica": "Crítica",
    "alta": "Alta",
    "media": "Media",
    "baja": "Baja",
}

TYPE_LABELS = {
    "incidente": "Incidente (INC)",
    "solicitud": "Solicitud (SOL)",
}


class CustomReportService:
    """Flexible 1D/2D cross-tab custom report builder with AD dimensions, templates, Excel & PDF."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _get_schedule_and_tz(self, catalog_id: uuid.UUID) -> tuple[CatalogSchedule | None, str]:
        schedule = self.db.scalar(
            select(CatalogSchedule).where(CatalogSchedule.catalog_id == catalog_id)
        )
        if schedule and schedule.timezone:
            return schedule, schedule.timezone
        sys_settings = self.db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
        tz_name = (sys_settings.timezone if sys_settings and sys_settings.timezone else "America/Panama")
        return schedule, tz_name

    def get_metadata(self, catalog_id: uuid.UUID) -> dict[str, Any]:
        """Returns dimension/metric definitions plus distinct filter options available in this catalog."""
        tickets = list(
            self.db.scalars(
                select(Ticket).where(
                    Ticket.catalog_id == catalog_id,
                    Ticket.excluded_from_stats.is_(False),
                )
            )
        )
        users_all = list(self.db.scalars(select(User).where(User.is_active.is_(True))))
        users_by_id = {u.id: u for u in users_all}

        departments: set[str] = set()
        managers: set[str] = set()
        devices: set[str] = set()
        for u in users_all:
            if u.department:
                departments.add(u.department)
            if u.manager_user_id and u.manager_user_id in users_by_id:
                managers.add(users_by_id[u.manager_user_id].display_name)
            if u.device_name:
                devices.add(u.device_name)
        for t in tickets:
            if t.requester_department:
                departments.add(t.requester_department)
            if t.requester_manager_name:
                managers.add(t.requester_manager_name)
            if t.device_name:
                devices.add(t.device_name)

        groups = list(
            self.db.scalars(
                select(SupportGroup)
                .where(SupportGroup.catalog_id == catalog_id, SupportGroup.is_active.is_(True))
                .order_by(SupportGroup.name.asc())
            )
        )
        categories = list(
            self.db.scalars(
                select(TicketCategory)
                .where(TicketCategory.catalog_id == catalog_id)
                .order_by(TicketCategory.sort_order.asc(), TicketCategory.name.asc())
            )
        )
        statuses = list(
            self.db.scalars(
                select(TicketStatus)
                .where(TicketStatus.catalog_id == catalog_id, TicketStatus.is_active.is_(True))
                .order_by(TicketStatus.sort_order.asc())
            )
        )

        assignee_ids = {t.assignee_id for t in tickets if t.assignee_id}
        assignees = sorted(
            [
                {"id": str(uid), "name": users_by_id[uid].display_name}
                for uid in assignee_ids
                if uid in users_by_id
            ],
            key=lambda x: x["name"].lower(),
        )

        return {
            "dimensions": DIMENSIONS,
            "metrics": METRICS,
            "filter_options": {
                "departments": sorted(departments, key=str.lower),
                "managers": sorted(managers, key=str.lower),
                "devices": sorted(devices, key=str.lower),
                "assignees": assignees,
                "support_groups": [{"id": str(g.id), "name": g.name} for g in groups],
                "categories": [
                    {
                        "id": str(c.id),
                        "name": c.name,
                        "parent_id": str(c.parent_id) if c.parent_id else None,
                    }
                    for c in categories
                ],
                "statuses": [{"code": s.code, "name": s.name} for s in statuses],
                "priorities": [
                    {"code": k, "name": v} for k, v in PRIORITY_LABELS.items()
                ],
                "ticket_types": [
                    {"code": "incidente", "name": "Incidente (INC)"},
                    {"code": "solicitud", "name": "Solicitud (SOL)"},
                ],
            },
        }

    def _load_context_and_filter(
        self,
        catalog_id: uuid.UUID,
        filters: dict[str, Any],
    ) -> dict[str, Any]:
        schedule, tz_name = self._get_schedule_and_tz(catalog_id)
        local_tz = ZoneInfo(tz_name)
        dt_from, dt_to = resolve_date_bounds(
            filters.get("date_from"), filters.get("date_to"), tz_name
        )

        stmt = select(Ticket).where(
            Ticket.catalog_id == catalog_id,
            Ticket.excluded_from_stats.is_(False),
        )
        if dt_from is not None:
            stmt = stmt.where(Ticket.created_at >= dt_from)
        if dt_to is not None:
            stmt = stmt.where(Ticket.created_at <= dt_to)
        if filters.get("assignee_id"):
            stmt = stmt.where(Ticket.assignee_id == uuid.UUID(str(filters["assignee_id"])))
        if filters.get("support_group_id"):
            stmt = stmt.where(
                Ticket.support_group_id == uuid.UUID(str(filters["support_group_id"]))
            )
        if filters.get("ticket_type") in ("incidente", "solicitud"):
            stmt = stmt.where(Ticket.ticket_type == filters["ticket_type"])
        if filters.get("priority_code"):
            stmt = stmt.where(Ticket.priority_code == str(filters["priority_code"]))
        if filters.get("status_code"):
            stmt = stmt.where(Ticket.status_code == str(filters["status_code"]))

        raw_tickets = list(self.db.scalars(stmt.order_by(Ticket.created_at.asc())))

        # Load reference lookup maps
        cats = {
            c.id: c
            for c in self.db.scalars(
                select(TicketCategory).where(TicketCategory.catalog_id == catalog_id)
            )
        }
        groups = {
            g.id: g
            for g in self.db.scalars(
                select(SupportGroup).where(SupportGroup.catalog_id == catalog_id)
            )
        }
        statuses = {
            s.code: s
            for s in self.db.scalars(
                select(TicketStatus).where(TicketStatus.catalog_id == catalog_id)
            )
        }

        user_ids: set[uuid.UUID] = set()
        for t in raw_tickets:
            user_ids.add(t.requester_id)
            if t.assignee_id:
                user_ids.add(t.assignee_id)
        users = (
            {u.id: u for u in self.db.scalars(select(User).where(User.id.in_(list(user_ids))))}
            if user_ids
            else {}
        )
        mgr_ids = {u.manager_user_id for u in users.values() if u.manager_user_id}
        if mgr_ids:
            for m in self.db.scalars(select(User).where(User.id.in_(list(mgr_ids)))):
                users[m.id] = m

        # Post-filter by AD / hierarchical category dimensions
        f_dept = (filters.get("department") or "").strip().lower()
        f_mgr = (filters.get("manager") or "").strip().lower()
        f_dev = (filters.get("device_name") or "").strip().lower()
        f_cat_id = str(filters.get("category_id") or "").strip()
        f_sub_id = str(filters.get("subcategory_id") or "").strip()

        enriched: list[dict[str, Any]] = []
        for t in raw_tickets:
            req = users.get(t.requester_id)
            asg = users.get(t.assignee_id) if t.assignee_id else None
            dept = t.requester_department or (req.department if req else None) or "Sin departamento"
            mgr_name = t.requester_manager_name
            if not mgr_name and req and req.manager_user_id and req.manager_user_id in users:
                mgr_name = users[req.manager_user_id].display_name
            mgr_label = mgr_name or "Sin manager"
            dev_label = t.device_name or (req.device_name if req else None) or "Sin equipo"
            ip_label = t.client_ip or (req.device_ip if req else None) or ""
            loc_label = t.requester_location or (req.location if req else None) or ""
            phone_label = t.requester_ip_phone or (req.ip_phone if req else None) or ""

            cat_obj = cats.get(t.category_id) if t.category_id else None
            if cat_obj and cat_obj.parent_id and cat_obj.parent_id in cats:
                root_cat = cats[cat_obj.parent_id]
                sub_cat = cat_obj
            else:
                root_cat = cat_obj
                sub_cat = None

            if f_dept and dept.lower() != f_dept:
                continue
            if f_mgr and mgr_label.lower() != f_mgr:
                continue
            if f_dev and f_dev not in dev_label.lower():
                continue
            if f_cat_id:
                if not root_cat or str(root_cat.id) != f_cat_id:
                    if not (cat_obj and str(cat_obj.id) == f_cat_id):
                        continue
            if f_sub_id:
                if not sub_cat or str(sub_cat.id) != f_sub_id:
                    continue

            created_aware = (
                t.created_at if t.created_at.tzinfo else t.created_at.replace(tzinfo=timezone.utc)
            )
            local_dt = created_aware.astimezone(local_tz)
            iso_yr, iso_wk, _ = local_dt.isocalendar()

            st_cfg = statuses.get(t.status_code)
            grp_obj = groups.get(t.support_group_id) if t.support_group_id else None

            enriched.append(
                {
                    "ticket": t,
                    "requester": req,
                    "dims": {
                        "department": dept,
                        "manager": mgr_label,
                        "assignee": asg.display_name if asg else "Sin asignar",
                        "support_group": grp_obj.name if grp_obj else "Sin cola",
                        "category": root_cat.name if root_cat else "Sin categoría",
                        "subcategory": sub_cat.name if sub_cat else (root_cat.name if root_cat else "Sin subcategoría"),
                        "ticket_type": TYPE_LABELS.get(t.ticket_type, t.ticket_type),
                        "priority": PRIORITY_LABELS.get(t.priority_code, t.priority_code),
                        "status": st_cfg.name if st_cfg else t.status_code,
                        "device": dev_label,
                        "day": local_dt.strftime("%Y-%m-%d"),
                        "week": f"{iso_yr}-S{iso_wk:02d}",
                        "month": local_dt.strftime("%Y-%m"),
                    },
                    "extra": {
                        "email": t.requester_email or (req.email if req else None) or (req.upn if req else ""),
                        "location": loc_label,
                        "ip_phone": phone_label,
                        "ip": ip_label,
                    },
                }
            )

        ticket_ids = [row["ticket"].id for row in enriched]
        csat_by_ticket: dict[uuid.UUID, int] = {}
        if ticket_ids:
            for c in self.db.scalars(
                select(TicketCsatResponse).where(TicketCsatResponse.ticket_id.in_(ticket_ids))
            ):
                csat_by_ticket[c.ticket_id] = c.score

        now = datetime.now(timezone.utc)
        daily_work_hours = float(getattr(schedule, "daily_work_hours", 7.5) or 7.5)
        if dt_from is not None and dt_to is not None:
            working_days = count_working_days(dt_from, dt_to, schedule, default_timezone=tz_name)
        elif dt_from is not None:
            working_days = count_working_days(dt_from, now, schedule, default_timezone=tz_name)
        elif dt_to is not None:
            working_days = 1
        elif enriched:
            min_c = min(r["ticket"].created_at for r in enriched)
            max_c = max(r["ticket"].created_at for r in enriched)
            working_days = count_working_days(min_c, max_c, schedule, default_timezone=tz_name)
        else:
            working_days = 1

        return {
            "enriched": enriched,
            "csat_by_ticket": csat_by_ticket,
            "working_days": working_days,
            "daily_work_hours": daily_work_hours,
            "available_hours": round(working_days * daily_work_hours, 2),
            "timezone": tz_name,
        }

    @staticmethod
    def _aggregate_bucket(
        items: list[dict[str, Any]],
        csat_by_ticket: dict[uuid.UUID, int],
        available_hours: float,
    ) -> dict[str, Any]:
        total = len(items)
        open_cnt = 0
        resolved_cnt = 0
        workload_sec = 0
        resp_eval = 0
        resp_met = 0
        res_eval = 0
        res_met = 0
        mttr_sec = 0
        reopens = 0
        csat_scores: list[int] = []
        agents: set[uuid.UUID] = set()

        for row in items:
            t: Ticket = row["ticket"]
            if t.assignee_id:
                agents.add(t.assignee_id)
            is_closed = t.status_code in ("resuelto", "cerrado")
            sla_sec = max(0, int(t.sla_target_minutes or 0) * 60)
            assign_sec = max(0, int(t.time_to_assign_seconds or 0))
            workload_sec += max(0, sla_sec - assign_sec)
            reopens += int(t.reopen_count or 0)

            if t.first_response_at is not None or is_closed:
                resp_eval += 1
                resp_elapsed = int(t.sla_response_elapsed_seconds or 0)
                resp_target = max(1, int(t.sla_response_target_minutes or 60)) * 60
                if (not t.sla_response_breached) and (resp_elapsed <= resp_target):
                    resp_met += 1

            if is_closed:
                resolved_cnt += 1
                res_eval += 1
                res_target = max(1, int(t.sla_target_minutes or 480)) * 60
                if (not t.sla_resolution_breached) and (
                    int(t.sla_elapsed_working_seconds or 0) <= res_target
                ):
                    res_met += 1
                eff_sec = int(t.time_to_assign_seconds or 0) + int(t.active_handling_seconds or 0)
                if eff_sec == 0 and t.resolved_at and t.created_at:
                    eff_sec = max(0, int((t.resolved_at - t.created_at).total_seconds()))
                mttr_sec += eff_sec
            else:
                open_cnt += 1

            if t.id in csat_by_ticket:
                csat_scores.append(csat_by_ticket[t.id])

        workload_hours = round(workload_sec / 3600.0, 2)
        cap_hours = max(1, len(agents)) * max(0.1, available_hours)
        workload_pct = round((workload_hours / cap_hours) * 100.0, 1) if total > 0 else 0.0
        sla_resp_pct = round((resp_met / resp_eval) * 100.0, 1) if resp_eval > 0 else 100.0
        sla_res_pct = round((res_met / res_eval) * 100.0, 1) if res_eval > 0 else 100.0
        mttr_hours = round((mttr_sec / resolved_cnt) / 3600.0, 2) if resolved_cnt > 0 else 0.0
        csat_avg = round(sum(csat_scores) / len(csat_scores), 2) if csat_scores else None

        return {
            "total": total,
            "open": open_cnt,
            "resolved": resolved_cnt,
            "workload_hours": workload_hours,
            "workload_pct": workload_pct,
            "sla_response_pct": sla_resp_pct,
            "sla_resolution_pct": sla_res_pct,
            "mttr_hours": mttr_hours,
            "reopens": reopens,
            "csat": csat_avg,
        }

    def run_report(
        self,
        catalog_id: uuid.UUID,
        *,
        dimension_1: str = "department",
        dimension_2: str | None = None,
        metrics: list[str] | None = None,
        filters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if dimension_1 not in DIMENSION_MAP:
            raise ValueError(f"Dimensión no soportada: {dimension_1}")
        if dimension_2 and dimension_2 not in DIMENSION_MAP:
            raise ValueError(f"Dimensión 2 no soportada: {dimension_2}")
        if dimension_2 == dimension_1:
            dimension_2 = None

        selected_metrics = [m for m in (metrics or ["total", "open", "resolved", "sla_resolution_pct", "mttr_hours"]) if m in METRIC_MAP]
        if not selected_metrics:
            selected_metrics = ["total", "open", "resolved"]

        ctx = self._load_context_and_filter(catalog_id, filters or {})
        enriched = ctx["enriched"]
        csat_map = ctx["csat_by_ticket"]
        avail_h = ctx["available_hours"]

        buckets: dict[tuple[str, str | None], list[dict[str, Any]]] = defaultdict(list)
        dim1_vals: set[str] = set()
        dim2_vals: set[str] = set()

        for row in enriched:
            v1 = row["dims"][dimension_1]
            v2 = row["dims"][dimension_2] if dimension_2 else None
            dim1_vals.add(v1)
            if v2 is not None:
                dim2_vals.add(v2)
            buckets[(v1, v2)].append(row)

        rows_out: list[dict[str, Any]] = []
        for (v1, v2), items in buckets.items():
            agg = self._aggregate_bucket(items, csat_map, avail_h)
            rows_out.append(
                {
                    "dim1_label": v1,
                    "dim2_label": v2,
                    "metrics": {m: agg[m] for m in selected_metrics},
                    "all_metrics": agg,
                }
            )

        # Sort chronologically for date dimensions, otherwise descending by total
        if dimension_1 in ("day", "week", "month"):
            rows_out.sort(key=lambda r: (r["dim1_label"], r["dim2_label"] or ""))
        else:
            rows_out.sort(key=lambda r: (-r["all_metrics"]["total"], r["dim1_label"], r["dim2_label"] or ""))

        totals_all = self._aggregate_bucket(enriched, csat_map, avail_h)

        # Build 2D pivot matrix when dimension_2 is active (uses first selected metric as primary cell value + full metrics)
        pivot: dict[str, Any] | None = None
        if dimension_2:
            primary_metric = selected_metrics[0]
            col_keys = sorted(dim2_vals)
            row_keys = (
                sorted(dim1_vals)
                if dimension_1 in ("day", "week", "month")
                else sorted(
                    dim1_vals,
                    key=lambda k1: -sum(
                        len(buckets.get((k1, k2), [])) for k2 in col_keys
                    ),
                )
            )
            matrix_rows: list[dict[str, Any]] = []
            for rk in row_keys:
                row_items = [item for ck in col_keys for item in buckets.get((rk, ck), [])]
                row_agg = self._aggregate_bucket(row_items, csat_map, avail_h)
                cells: dict[str, Any] = {}
                for ck in col_keys:
                    cell_items = buckets.get((rk, ck), [])
                    if cell_items:
                        c_agg = self._aggregate_bucket(cell_items, csat_map, avail_h)
                        cells[ck] = c_agg[primary_metric]
                    else:
                        cells[ck] = 0 if primary_metric in ("total", "open", "resolved", "reopens") else None
                matrix_rows.append(
                    {
                        "row_label": rk,
                        "cells": cells,
                        "row_total": row_agg[primary_metric],
                    }
                )
            pivot = {
                "primary_metric": primary_metric,
                "primary_metric_label": METRIC_MAP[primary_metric]["label"],
                "columns": col_keys,
                "rows": matrix_rows,
            }

        return {
            "dimension_1": dimension_1,
            "dimension_1_label": DIMENSION_MAP[dimension_1],
            "dimension_2": dimension_2,
            "dimension_2_label": DIMENSION_MAP[dimension_2] if dimension_2 else None,
            "metric_defs": [METRIC_MAP[m] for m in selected_metrics],
            "filters": filters or {},
            "working_days": ctx["working_days"],
            "daily_work_hours": ctx["daily_work_hours"],
            "available_hours": avail_h,
            "timezone": ctx["timezone"],
            "rows": rows_out,
            "pivot": pivot,
            "totals": {m: totals_all[m] for m in selected_metrics},
            "ticket_count": len(enriched),
        }

    def export_excel(
        self,
        catalog_id: uuid.UUID,
        *,
        title: str = "Reporte a Medida",
        dimension_1: str = "department",
        dimension_2: str | None = None,
        metrics: list[str] | None = None,
        filters: dict[str, Any] | None = None,
    ) -> bytes:
        res = self.run_report(
            catalog_id,
            dimension_1=dimension_1,
            dimension_2=dimension_2,
            metrics=metrics,
            filters=filters,
        )
        ctx = self._load_context_and_filter(catalog_id, filters or {})

        wb = Workbook()
        header_fill = PatternFill(start_color="7C3AED", end_color="7C3AED", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)
        total_font = Font(bold=True)

        # Sheet 1: Grouped Table
        ws = wb.active
        ws.title = "Reporte a Medida"
        ws.append([title])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append(
            [
                f"Agrupación: {res['dimension_1_label']}"
                + (f" × {res['dimension_2_label']}" if res["dimension_2_label"] else ""),
                f"Base laboral: {res['working_days']} día(s) × {res['daily_work_hours']} h ({res['timezone']})",
                f"Tickets: {res['ticket_count']}",
            ]
        )
        ws.append([])

        headers = [res["dimension_1_label"]]
        if res["dimension_2_label"]:
            headers.append(res["dimension_2_label"])
        headers.extend([m["label"] for m in res["metric_defs"]])
        ws.append(headers)
        hdr_row = ws.max_row
        for cell in ws[hdr_row]:
            cell.fill = header_fill
            cell.font = header_font

        for r in res["rows"]:
            line: list[Any] = [r["dim1_label"]]
            if res["dimension_2_label"]:
                line.append(r["dim2_label"] or "")
            for m in res["metric_defs"]:
                val = r["metrics"].get(m["key"])
                line.append("-" if val is None else val)
            ws.append(line)

        tot_line: list[Any] = ["TOTAL GENERAL"]
        if res["dimension_2_label"]:
            tot_line.append("")
        for m in res["metric_defs"]:
            val = res["totals"].get(m["key"])
            tot_line.append("-" if val is None else val)
        ws.append(tot_line)
        for cell in ws[ws.max_row]:
            cell.font = total_font

        # Sheet 2: Pivot matrix (if 2D)
        if res["pivot"]:
            ws_p = wb.create_sheet("Matriz Cruce 2D")
            p = res["pivot"]
            p_headers = [f"{res['dimension_1_label']} \\ {res['dimension_2_label']} ({p['primary_metric_label']})"] + p["columns"] + ["Total"]
            ws_p.append(p_headers)
            for cell in ws_p[1]:
                cell.fill = header_fill
                cell.font = header_font
            for pr in p["rows"]:
                ws_p.append(
                    [pr["row_label"]]
                    + [("-" if pr["cells"].get(c) is None else pr["cells"].get(c)) for c in p["columns"]]
                    + [("-" if pr["row_total"] is None else pr["row_total"])]
                )

        # Sheet 3: Enriched Ticket Detail with AD attributes
        ws_d = wb.create_sheet("Detalle Tickets (AD)")
        ws_d.append(
            [
                "Número",
                "Tipo",
                "Título",
                "Estado",
                "Prioridad",
                "Categoría",
                "Subcategoría",
                "Cola",
                "Agente",
                "Solicitante",
                "Correo",
                "Departamento",
                "Oficina",
                "Teléfono IP",
                "Manager",
                "Equipo / PC",
                "IP",
                "Fecha Creación",
            ]
        )
        for cell in ws_d[1]:
            cell.fill = header_fill
            cell.font = header_font
        for row in ctx["enriched"]:
            t: Ticket = row["ticket"]
            req: User | None = row["requester"]
            d = row["dims"]
            ex = row["extra"]
            ws_d.append(
                [
                    t.ticket_number,
                    d["ticket_type"],
                    t.title,
                    d["status"],
                    d["priority"],
                    d["category"],
                    d["subcategory"],
                    d["support_group"],
                    d["assignee"],
                    req.display_name if req else "",
                    ex["email"],
                    d["department"],
                    ex["location"],
                    ex["ip_phone"],
                    d["manager"],
                    d["device"],
                    ex["ip"],
                    d["day"],
                ]
            )

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def export_pdf(
        self,
        catalog_id: uuid.UUID,
        *,
        title: str = "Reporte a Medida",
        dimension_1: str = "department",
        dimension_2: str | None = None,
        metrics: list[str] | None = None,
        filters: dict[str, Any] | None = None,
    ) -> bytes:
        res = self.run_report(
            catalog_id,
            dimension_1=dimension_1,
            dimension_2=dimension_2,
            metrics=metrics,
            filters=filters,
        )
        catalog = self.db.scalar(select(ServiceCatalog).where(ServiceCatalog.id == catalog_id))
        cat_name = catalog.name if catalog else str(catalog_id)

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(letter), leftMargin=28, rightMargin=28, topMargin=28, bottomMargin=28)
        styles = getSampleStyleSheet()
        elements = [
            Paragraph(f"<b>ServiceDelivery · {title} ({cat_name})</b>", styles["Title"]),
            Spacer(1, 6),
            Paragraph(
                f"Agrupación: <b>{res['dimension_1_label']}"
                + (f" × {res['dimension_2_label']}" if res["dimension_2_label"] else "")
                + f"</b> · Base laboral: {res['working_days']} día(s) × {res['daily_work_hours']} h ({res['timezone']}) "
                + f"· Total tickets: <b>{res['ticket_count']}</b>",
                styles["Normal"],
            ),
            Spacer(1, 10),
        ]

        headers = [res["dimension_1_label"]]
        if res["dimension_2_label"]:
            headers.append(res["dimension_2_label"])
        headers.extend([m["label"] for m in res["metric_defs"]])

        table_data = [headers]
        for r in res["rows"][:60]:
            line = [str(r["dim1_label"])[:28]]
            if res["dimension_2_label"]:
                line.append(str(r["dim2_label"] or "")[:24])
            for m in res["metric_defs"]:
                val = r["metrics"].get(m["key"])
                line.append("-" if val is None else f"{val}{m['unit']}")
            table_data.append(line)

        tot_line = ["TOTAL GENERAL"]
        if res["dimension_2_label"]:
            tot_line.append("")
        for m in res["metric_defs"]:
            val = res["totals"].get(m["key"])
            tot_line.append("-" if val is None else f"{val}{m['unit']}")
        table_data.append(tot_line)

        t = Table(table_data, repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#7C3AED")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F1F5F9")),
                    ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("PADDING", (0, 0), (-1, -1), 5),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                ]
            )
        )
        elements.append(t)
        doc.build(elements)
        return buf.getvalue()
