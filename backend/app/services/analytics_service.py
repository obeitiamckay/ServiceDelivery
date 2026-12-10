import io
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    AssetTicketLink,
    CatalogSchedule,
    ChangeRequest,
    CmdbAsset,
    CmdbLicense,
    CsatSurveyConfig,
    EmailOutbox,
    KbArticle,
    LifecycleAuditEvent,
    ProblemRecord,
    ProblemTicketLink,
    ScheduledReport,
    ServiceCatalog,
    SupportGroup,
    SystemSetting,
    Ticket,
    TicketCategory,
    TicketCsatResponse,
    TicketEscalationLog,
    TicketWorklog,
    User,
    UserCatalogRole,
)
from app.services.schedule_calculator import count_working_days, resolve_date_bounds
from app.services.ticket_service import compute_sla_flag


class AnalyticsService:
    """Computes operational KPIs (Workload, Utilization, Effectiveness, SLA, CSAT, ITSM) & exports Excel/PDF."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _get_catalog_tz_name(
        self, catalog_id: uuid.UUID, schedule: CatalogSchedule | None = None
    ) -> str:
        sched = schedule
        if sched is None:
            sched = self.db.scalar(
                select(CatalogSchedule).where(CatalogSchedule.catalog_id == catalog_id)
            )
        if sched and sched.timezone:
            return sched.timezone
        sys_settings = self.db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
        if sys_settings and sys_settings.timezone:
            return sys_settings.timezone
        return "America/Panama"

    def _query_tickets(
        self,
        catalog_id: uuid.UUID,
        *,
        date_from: str | datetime | None = None,
        date_to: str | datetime | None = None,
        assignee_id: uuid.UUID | None = None,
        role_id: uuid.UUID | None = None,
        support_group_id: uuid.UUID | None = None,
        category_id: uuid.UUID | None = None,
        ticket_type: str | None = None,
    ) -> list[Ticket]:
        tz_name = self._get_catalog_tz_name(catalog_id)
        dt_from, dt_to = resolve_date_bounds(date_from, date_to, tz_name)
        stmt = select(Ticket).where(
            Ticket.catalog_id == catalog_id,
            Ticket.excluded_from_stats.is_(False),
        )
        if dt_from is not None:
            stmt = stmt.where(Ticket.created_at >= dt_from)
        if dt_to is not None:
            stmt = stmt.where(Ticket.created_at <= dt_to)
        if assignee_id is not None:
            stmt = stmt.where(Ticket.assignee_id == assignee_id)
        if support_group_id is not None:
            stmt = stmt.where(Ticket.support_group_id == support_group_id)
        if category_id is not None:
            stmt = stmt.where(Ticket.category_id == category_id)
        if ticket_type in ("incidente", "solicitud"):
            stmt = stmt.where(Ticket.ticket_type == ticket_type)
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

    @staticmethod
    def _net_sla_workload_seconds(ticket: Ticket) -> int:
        """Net workload assigned to the ticket: SLA target minus time_to_assign (clamped >= 0)."""
        sla_sec = max(0, int(ticket.sla_target_minutes or 0) * 60)
        assign_sec = max(0, int(ticket.time_to_assign_seconds or 0))
        return max(0, sla_sec - assign_sec)

    @staticmethod
    def _pct(numerator: float, denominator: float) -> float:
        if denominator <= 0:
            return 0.0
        return round((numerator / denominator) * 100.0, 1)

    def _compute_itsm_modules(self, catalog_id: uuid.UUID, now: datetime) -> dict[str, Any]:
        # Problems
        problems = list(
            self.db.scalars(select(ProblemRecord).where(ProblemRecord.catalog_id == catalog_id))
        )
        prb_ids = [p.id for p in problems]
        linked_incidents = 0
        if prb_ids:
            linked_incidents = (
                self.db.scalar(
                    select(func.count()).select_from(ProblemTicketLink).where(
                        ProblemTicketLink.problem_id.in_(prb_ids)
                    )
                )
                or 0
            )
        prb_active = sum(1 for p in problems if p.status not in ("resuelto", "cerrado"))
        prb_ke = sum(1 for p in problems if p.known_error_code or p.status == "causa_raiz_conocida")
        prb_resolved = sum(1 for p in problems if p.status == "resuelto")
        prb_closed = sum(1 for p in problems if p.status == "cerrado")

        # Changes
        changes = list(
            self.db.scalars(select(ChangeRequest).where(ChangeRequest.catalog_id == catalog_id))
        )
        chg_total = len(changes)
        chg_by_type = {"estandar": 0, "normal": 0, "emergencia": 0}
        pir_evaluated = 0
        pir_success = 0
        cab_rejected = 0
        for chg in changes:
            if chg.change_type in chg_by_type:
                chg_by_type[chg.change_type] += 1
            if chg.status == "rechazado":
                cab_rejected += 1
            if chg.post_impl_result:
                pir_evaluated += 1
                if chg.post_impl_result == "exitoso":
                    pir_success += 1
        chg_success_pct = self._pct(pir_success, pir_evaluated) if pir_evaluated > 0 else None
        chg_emergency_pct = self._pct(chg_by_type["emergencia"], chg_total) if chg_total > 0 else 0.0

        # Knowledge Base
        kb_rows = list(
            self.db.scalars(
                select(KbArticle).where(
                    KbArticle.catalog_id == catalog_id, KbArticle.status == "publicado"
                )
            )
        )
        kb_views = sum(a.view_count for a in kb_rows)
        kb_helpful = sum(a.helpful_count for a in kb_rows)
        kb_top = sorted(
            kb_rows, key=lambda a: (a.helpful_count, a.view_count), reverse=True
        )[:5]

        # CMDB & Licenses
        total_assets = (
            self.db.scalar(
                select(func.count(CmdbAsset.id)).where(CmdbAsset.catalog_id == catalog_id)
            )
            or 0
        )
        licenses = list(
            self.db.scalars(select(CmdbLicense).where(CmdbLicense.catalog_id == catalog_id))
        )
        cutoff_30d = now + timedelta(days=30)
        expired_licenses = 0
        expiring_30d = 0
        for lic in licenses:
            if lic.expires_at is None:
                continue
            exp = lic.expires_at if lic.expires_at.tzinfo else lic.expires_at.replace(tzinfo=timezone.utc)
            if exp < now:
                expired_licenses += 1
            elif exp <= cutoff_30d:
                expiring_30d += 1

        top_ci_rows = self.db.execute(
            select(
                CmdbAsset.id,
                CmdbAsset.asset_tag,
                CmdbAsset.name,
                CmdbAsset.criticality,
                func.count(AssetTicketLink.ticket_id).label("cnt"),
            )
            .join(AssetTicketLink, AssetTicketLink.asset_id == CmdbAsset.id)
            .where(CmdbAsset.catalog_id == catalog_id)
            .group_by(CmdbAsset.id)
            .order_by(func.count(AssetTicketLink.ticket_id).desc())
            .limit(5)
        ).all()

        return {
            "problems": {
                "total": len(problems),
                "active": prb_active,
                "known_errors": prb_ke,
                "resolved": prb_resolved,
                "closed": prb_closed,
                "linked_incidents": int(linked_incidents),
            },
            "changes": {
                "total": chg_total,
                "by_type": chg_by_type,
                "success_rate_pct": chg_success_pct,
                "evaluated_pir_count": pir_evaluated,
                "emergency_rate_pct": chg_emergency_pct,
                "cab_rejected_count": cab_rejected,
            },
            "kb": {
                "published_articles": len(kb_rows),
                "total_views": kb_views,
                "total_helpful": kb_helpful,
                "helpful_rate_pct": self._pct(kb_helpful, kb_views) if kb_views > 0 else None,
                "top_articles": [
                    {
                        "id": str(a.id),
                        "article_number": a.article_number,
                        "title": a.title,
                        "visibility": a.visibility,
                        "view_count": a.view_count,
                        "helpful_count": a.helpful_count,
                    }
                    for a in kb_top
                ],
            },
            "cmdb": {
                "total_assets": int(total_assets),
                "total_licenses": len(licenses),
                "expiring_licenses_30d": expiring_30d,
                "expired_licenses": expired_licenses,
                "top_incident_assets": [
                    {
                        "id": str(r.id),
                        "asset_tag": r.asset_tag,
                        "name": r.name,
                        "criticality": r.criticality,
                        "ticket_count": int(r.cnt),
                    }
                    for r in top_ci_rows
                ],
            },
        }

    def compute_catalog_analytics(
        self,
        catalog_id: uuid.UUID,
        *,
        date_from: str | datetime | None = None,
        date_to: str | datetime | None = None,
        assignee_id: uuid.UUID | None = None,
        role_id: uuid.UUID | None = None,
        support_group_id: uuid.UUID | None = None,
        category_id: uuid.UUID | None = None,
        ticket_type: str | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        schedule = self.db.scalar(
            select(CatalogSchedule).where(CatalogSchedule.catalog_id == catalog_id)
        )
        tz_name = self._get_catalog_tz_name(catalog_id, schedule)
        local_tz = ZoneInfo(tz_name)
        dt_from, dt_to = resolve_date_bounds(date_from, date_to, tz_name)

        tickets = self._query_tickets(
            catalog_id,
            date_from=dt_from,
            date_to=dt_to,
            assignee_id=assignee_id,
            role_id=role_id,
            support_group_id=support_group_id,
            category_id=category_id,
            ticket_type=ticket_type,
        )
        total = len(tickets)
        daily_work_hours = float(getattr(schedule, "daily_work_hours", 7.5) or 7.5)

        if dt_from is not None and dt_to is not None:
            working_days = count_working_days(dt_from, dt_to, schedule, default_timezone=tz_name)
        elif dt_from is not None:
            working_days = count_working_days(dt_from, now, schedule, default_timezone=tz_name)
        elif dt_to is not None:
            working_days = 1
        elif tickets:
            min_created = min(t.created_at for t in tickets)
            max_created = max(t.created_at for t in tickets)
            working_days = count_working_days(
                min_created, max_created, schedule, default_timezone=tz_name
            )
        else:
            working_days = 1

        available_hours = round(working_days * daily_work_hours, 2)

        flags = {"green": 0, "yellow": 0, "orange": 0, "red": 0}
        sla_met = 0
        sla_evaluated = 0
        resp_sla_met = 0
        resp_sla_evaluated = 0
        total_first_resp_sec = 0
        total_assign_sec = 0
        total_active_sec = 0
        total_resolution_sec = 0
        total_workload_sec = 0
        total_wait_user_sec = 0
        total_wait_vendor_sec = 0
        open_backlog = 0
        overdue_backlog = 0
        backlog_aging = {"lt_24h": 0, "d1_3": 0, "d4_7": 0, "gt_7d": 0}
        by_type = {"incidente": 0, "solicitud": 0}

        reopened_event_ids = set(
            self.db.scalars(
                select(LifecycleAuditEvent.entity_id).where(
                    LifecycleAuditEvent.catalog_id == catalog_id,
                    LifecycleAuditEvent.event_type == "ticket.notify_engineer_not_resolved",
                )
            )
        )
        fcr_count = 0
        reopened_tickets_count = 0
        total_reopens = 0
        escalated_tickets_count = 0

        tech_buckets: dict[uuid.UUID, dict[str, Any]] = defaultdict(
            lambda: {
                "assigned_total": 0,
                "open_workload": 0,
                "closed_or_resolved": 0,
                "active_handling_seconds": 0,
                "workload_seconds": 0,
                "time_to_assign_seconds": 0,
                "sla_met": 0,
                "sla_evaluated": 0,
                "resp_sla_met": 0,
                "resp_sla_evaluated": 0,
            }
        )
        group_buckets: dict[uuid.UUID | None, dict[str, Any]] = defaultdict(
            lambda: {
                "total": 0,
                "open_workload": 0,
                "resolved": 0,
                "active_handling_seconds": 0,
                "workload_seconds": 0,
                "sla_met": 0,
                "sla_evaluated": 0,
                "agents": set(),
            }
        )
        cat_buckets: dict[uuid.UUID | None, dict[str, Any]] = defaultdict(
            lambda: {
                "total": 0,
                "open": 0,
                "resolved": 0,
                "sla_met": 0,
                "sla_evaluated": 0,
                "resolution_sec": 0,
            }
        )
        prio_buckets: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"total": 0, "open": 0, "resolved": 0, "sla_met": 0, "sla_evaluated": 0}
        )
        daily_counts: dict[str, dict[str, Any]] = defaultdict(
            lambda: {
                "created": 0,
                "resolved": 0,
                "active_seconds": 0,
                "workload_seconds": 0,
                "techs": set(),
            }
        )

        ticket_ids: list[uuid.UUID] = []
        for t in tickets:
            ticket_ids.append(t.id)
            f = compute_sla_flag(t)
            flags[f["flag"]] += 1

            assign_sec = max(0, int(t.time_to_assign_seconds or 0))
            active_sec = max(0, int(t.active_handling_seconds or 0))
            net_workload_sec = self._net_sla_workload_seconds(t)
            total_assign_sec += assign_sec
            total_active_sec += active_sec
            total_workload_sec += net_workload_sec
            total_wait_user_sec += max(0, int(t.wait_user_seconds or 0))
            total_wait_vendor_sec += max(0, int(t.wait_vendor_seconds or 0))

            if t.ticket_type in by_type:
                by_type[t.ticket_type] += 1

            if (t.reopen_count or 0) > 0 or str(t.id) in reopened_event_ids:
                reopened_tickets_count += 1
                total_reopens += max(1, int(t.reopen_count or 0))
            if (t.escalation_count or 0) > 0:
                escalated_tickets_count += 1

            is_closed = t.status_code in ("resuelto", "cerrado")
            # Effective resolution time (working seconds excluding pauses)
            eff_res_sec = (
                int(t.sla_elapsed_working_seconds)
                if (t.sla_elapsed_working_seconds or 0) > 0
                else (assign_sec + active_sec)
            )

            # Response SLA tracking
            if t.first_response_at is not None or is_closed:
                resp_sla_evaluated += 1
                resp_elapsed = int(t.sla_response_elapsed_seconds or 0)
                if t.first_response_at is not None:
                    total_first_resp_sec += resp_elapsed
                resp_target_sec = max(1, int(t.sla_response_target_minutes or 60)) * 60
                resp_ok = (not t.sla_response_breached) and (resp_elapsed <= resp_target_sec)
                if resp_ok:
                    resp_sla_met += 1
            else:
                resp_ok = False

            created_aware = (
                t.created_at if t.created_at.tzinfo else t.created_at.replace(tzinfo=timezone.utc)
            )
            day_key = created_aware.astimezone(local_tz).date().isoformat()
            dc = daily_counts[day_key]
            dc["created"] += 1
            dc["active_seconds"] += active_sec
            dc["workload_seconds"] += net_workload_sec
            if t.assignee_id:
                dc["techs"].add(t.assignee_id)

            res_ok = False
            if is_closed:
                dc["resolved"] += 1
                sla_evaluated += 1
                total_resolution_sec += eff_res_sec
                res_ok = (not t.sla_resolution_breached) and (
                    int(t.sla_elapsed_working_seconds or 0) <= int(t.sla_target_minutes or 480) * 60
                )
                if res_ok:
                    sla_met += 1
                if (t.reopen_count or 0) == 0 and str(t.id) not in reopened_event_ids:
                    fcr_count += 1
            else:
                open_backlog += 1
                if f["flag"] == "red":
                    overdue_backlog += 1
                created_utc = (
                    t.created_at
                    if t.created_at.tzinfo
                    else t.created_at.replace(tzinfo=timezone.utc)
                )
                age_hours = max(0.0, (now - created_utc).total_seconds() / 3600.0)
                if age_hours < 24:
                    backlog_aging["lt_24h"] += 1
                elif age_hours < 72:
                    backlog_aging["d1_3"] += 1
                elif age_hours < 168:
                    backlog_aging["d4_7"] += 1
                else:
                    backlog_aging["gt_7d"] += 1

            # Group bucket
            gb = group_buckets[t.support_group_id]
            gb["total"] += 1
            gb["active_handling_seconds"] += active_sec
            gb["workload_seconds"] += net_workload_sec
            if t.assignee_id:
                gb["agents"].add(t.assignee_id)
            if is_closed:
                gb["resolved"] += 1
                gb["sla_evaluated"] += 1
                if res_ok:
                    gb["sla_met"] += 1
            else:
                gb["open_workload"] += 1

            # Category bucket
            cb = cat_buckets[t.category_id]
            cb["total"] += 1
            if is_closed:
                cb["resolved"] += 1
                cb["sla_evaluated"] += 1
                cb["resolution_sec"] += eff_res_sec
                if res_ok:
                    cb["sla_met"] += 1
            else:
                cb["open"] += 1

            # Priority bucket
            pb = prio_buckets[t.priority_code or "media"]
            pb["total"] += 1
            if is_closed:
                pb["resolved"] += 1
                pb["sla_evaluated"] += 1
                if res_ok:
                    pb["sla_met"] += 1
            else:
                pb["open"] += 1

            # Technician bucket
            if t.assignee_id:
                b = tech_buckets[t.assignee_id]
                b["assigned_total"] += 1
                b["active_handling_seconds"] += active_sec
                b["workload_seconds"] += net_workload_sec
                b["time_to_assign_seconds"] += assign_sec
                if t.first_response_at is not None or is_closed:
                    b["resp_sla_evaluated"] += 1
                    if resp_ok:
                        b["resp_sla_met"] += 1
                if is_closed:
                    b["closed_or_resolved"] += 1
                    b["sla_evaluated"] += 1
                    if res_ok:
                        b["sla_met"] += 1
                else:
                    b["open_workload"] += 1

        # Escalations log breakdown
        esc_stmt = select(TicketEscalationLog).where(TicketEscalationLog.catalog_id == catalog_id)
        if ticket_ids:
            esc_stmt = esc_stmt.where(TicketEscalationLog.ticket_id.in_(ticket_ids))
        elif any(
            x is not None
            for x in (date_from, date_to, assignee_id, role_id, support_group_id, category_id, ticket_type)
        ):
            esc_stmt = esc_stmt.where(False)
        esc_logs = list(self.db.scalars(esc_stmt))
        esc_by_level: dict[str, int] = defaultdict(int)
        esc_by_type: dict[str, int] = defaultdict(int)
        for el in esc_logs:
            esc_by_level[el.to_level or "L2"] += 1
            esc_by_type[el.escalation_type or "functional"] += 1

        users_by_id = (
            {
                u.id: u
                for u in self.db.scalars(
                    select(User).where(User.id.in_(list(tech_buckets.keys())))
                )
            }
            if tech_buckets
            else {}
        )
        group_ids = [gid for gid in group_buckets.keys() if gid is not None]
        groups_by_id = (
            {
                g.id: g
                for g in self.db.scalars(select(SupportGroup).where(SupportGroup.id.in_(group_ids)))
            }
            if group_ids
            else {}
        )
        cat_ids = [cid for cid in cat_buckets.keys() if cid is not None]
        cats_by_id = (
            {
                c.id: c
                for c in self.db.scalars(
                    select(TicketCategory).where(TicketCategory.id.in_(cat_ids))
                )
            }
            if cat_ids
            else {}
        )

        # CSAT & Worklog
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

        # Per-technician exact KPI formulas:
        # - work_time_hours = sum(active_handling_seconds) / 3600
        # - utilization_pct = (work_time_hours / available_hours) * 100
        # - workload_hours = sum(max(0, sla_target_sec - time_to_assign_sec)) / 3600
        # - workload_pct = (workload_hours / available_hours) * 100
        # - effectiveness_pct = (workload_hours / work_time_hours) * 100 (== workload_pct / utilization_pct * 100)
        by_technician = []
        for uid, b in tech_buckets.items():
            u = users_by_id.get(uid)
            work_h = b["active_handling_seconds"] / 3600.0
            load_h = b["workload_seconds"] / 3600.0
            util_pct = self._pct(work_h, available_hours)
            load_pct = self._pct(load_h, available_hours)
            eff_pct = self._pct(load_h, work_h) if work_h > 0 else 0.0
            tech_sla = (
                round((b["sla_met"] / b["sla_evaluated"]) * 100, 1)
                if b["sla_evaluated"] > 0
                else 100.0
            )
            tech_resp_sla = (
                round((b["resp_sla_met"] / b["resp_sla_evaluated"]) * 100, 1)
                if b["resp_sla_evaluated"] > 0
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
                    "active_hours": round(work_h, 2),
                    "work_time_hours": round(work_h, 2),
                    "workload_hours": round(load_h, 2),
                    "workload_pct": load_pct,
                    "utilization_pct": util_pct,
                    "effectiveness_pct": eff_pct,
                    "avg_time_to_assign_minutes": round(
                        (b["time_to_assign_seconds"] / b["assigned_total"]) / 60, 1
                    )
                    if b["assigned_total"] > 0
                    else 0.0,
                    "worklog_minutes": wl_by_tech.get(uid, 0),
                    "csat_avg": round(sum(tech_scores) / len(tech_scores), 2)
                    if tech_scores
                    else None,
                    "sla_compliance_pct": tech_sla,
                    "response_sla_compliance_pct": tech_resp_sla,
                }
            )
        by_technician.sort(key=lambda x: x["assigned_total"], reverse=True)

        # Per-group breakdown
        by_group = []
        for gid, gb in group_buckets.items():
            g = groups_by_id.get(gid) if gid else None
            work_h = gb["active_handling_seconds"] / 3600.0
            load_h = gb["workload_seconds"] / 3600.0
            agent_divisor = max(1, len(gb["agents"])) * available_hours
            by_group.append(
                {
                    "group_id": str(gid) if gid else None,
                    "group_name": g.name if g else "Sin grupo asignado",
                    "support_level": g.support_level if g else "-",
                    "total_tickets": gb["total"],
                    "open_workload": gb["open_workload"],
                    "resolved": gb["resolved"],
                    "work_time_hours": round(work_h, 2),
                    "workload_hours": round(load_h, 2),
                    "workload_pct": self._pct(load_h, agent_divisor),
                    "utilization_pct": self._pct(work_h, agent_divisor),
                    "effectiveness_pct": self._pct(load_h, work_h) if work_h > 0 else 0.0,
                    "sla_compliance_pct": round((gb["sla_met"] / gb["sla_evaluated"]) * 100, 1)
                    if gb["sla_evaluated"] > 0
                    else 100.0,
                }
            )
        by_group.sort(key=lambda x: x["total_tickets"], reverse=True)

        # Per-category breakdown
        by_category = []
        for cid, cb in cat_buckets.items():
            c = cats_by_id.get(cid) if cid else None
            by_category.append(
                {
                    "category_id": str(cid) if cid else None,
                    "category_name": c.name if c else "Sin categoría",
                    "total_tickets": cb["total"],
                    "open_tickets": cb["open"],
                    "resolved_tickets": cb["resolved"],
                    "sla_compliance_pct": round((cb["sla_met"] / cb["sla_evaluated"]) * 100, 1)
                    if cb["sla_evaluated"] > 0
                    else 100.0,
                    "avg_resolution_minutes": round((cb["resolution_sec"] / cb["resolved"]) / 60, 1)
                    if cb["resolved"] > 0
                    else 0.0,
                }
            )
        by_category.sort(key=lambda x: x["total_tickets"], reverse=True)

        # Per-priority breakdown
        prio_order = {"critica": 1, "alta": 2, "media": 3, "baja": 4}
        by_priority = [
            {
                "priority_code": pcode,
                "total_tickets": pb["total"],
                "open_tickets": pb["open"],
                "resolved_tickets": pb["resolved"],
                "sla_compliance_pct": round((pb["sla_met"] / pb["sla_evaluated"]) * 100, 1)
                if pb["sla_evaluated"] > 0
                else 100.0,
            }
            for pcode, pb in sorted(prio_buckets.items(), key=lambda kv: prio_order.get(kv[0], 99))
        ]

        # Summary aggregates using the exact user formulas
        total_work_hours = total_active_sec / 3600.0
        total_workload_hours = total_workload_sec / 3600.0
        if by_technician:
            avg_util = round(
                sum(x["utilization_pct"] for x in by_technician) / len(by_technician), 1
            )
            avg_workload_pct = round(
                sum(x["workload_pct"] for x in by_technician) / len(by_technician), 1
            )
        else:
            avg_util = self._pct(total_work_hours, available_hours)
            avg_workload_pct = self._pct(total_workload_hours, available_hours)
        effectiveness_pct = (
            self._pct(total_workload_hours, total_work_hours) if total_work_hours > 0 else 0.0
        )

        # Daily series with per-day utilization, workload, effectiveness
        daily_series = []
        for day_str, dc in sorted(daily_counts.items()):
            day_work_h = dc["active_seconds"] / 3600.0
            day_load_h = dc["workload_seconds"] / 3600.0
            day_cap_h = max(1, len(dc["techs"])) * daily_work_hours
            daily_series.append(
                {
                    "date": day_str,
                    "created": dc["created"],
                    "resolved": dc["resolved"],
                    "work_time_hours": round(day_work_h, 2),
                    "workload_hours": round(day_load_h, 2),
                    "utilization_pct": self._pct(day_work_h, day_cap_h),
                    "workload_pct": self._pct(day_load_h, day_cap_h),
                    "effectiveness_pct": self._pct(day_load_h, day_work_h)
                    if day_work_h > 0
                    else 0.0,
                }
            )

        csat_avg = (
            round(sum(c.score for c in csat_rows) / len(csat_rows), 2) if csat_rows else None
        )
        csat_sat_pct = (
            round((satisfied_count / len(csat_rows)) * 100, 1) if csat_rows else None
        )
        first_resp_count = sum(1 for t in tickets if t.first_response_at is not None)

        return {
            "summary": {
                "total_tickets": total,
                "open_backlog": open_backlog,
                "overdue_backlog": overdue_backlog,
                "resolved_tickets": sla_evaluated,
                "sla_compliance_pct": round((sla_met / sla_evaluated) * 100, 1)
                if sla_evaluated > 0
                else 100.0,
                "response_sla_compliance_pct": round((resp_sla_met / resp_sla_evaluated) * 100, 1)
                if resp_sla_evaluated > 0
                else 100.0,
                "avg_time_to_assign_minutes": round((total_assign_sec / total) / 60, 1)
                if total > 0
                else 0.0,
                "avg_active_handling_minutes": round((total_active_sec / total) / 60, 1)
                if total > 0
                else 0.0,
                "avg_resolution_minutes": round((total_resolution_sec / sla_evaluated) / 60, 1)
                if sla_evaluated > 0
                else 0.0,
                "avg_first_response_minutes": round(
                    (total_first_resp_sec / first_resp_count) / 60, 1
                )
                if first_resp_count > 0
                else 0.0,
                "avg_wait_user_minutes": round((total_wait_user_sec / total) / 60, 1)
                if total > 0
                else 0.0,
                "avg_wait_vendor_minutes": round((total_wait_vendor_sec / total) / 60, 1)
                if total > 0
                else 0.0,
                "first_contact_resolution_pct": round((fcr_count / sla_evaluated) * 100, 1)
                if sla_evaluated > 0
                else 100.0,
                "reopen_rate_pct": self._pct(reopened_tickets_count, total) if total > 0 else 0.0,
                "total_reopens": total_reopens,
                "escalation_count": len(esc_logs),
                "escalation_rate_pct": self._pct(escalated_tickets_count, total)
                if total > 0
                else 0.0,
                # User-defined operational engineering KPIs
                "daily_work_hours": daily_work_hours,
                "working_days": working_days,
                "available_hours_per_agent": available_hours,
                "total_work_time_hours": round(total_work_hours, 2),
                "total_workload_hours": round(total_workload_hours, 2),
                "avg_utilization_pct": avg_util,
                "avg_workload_pct": avg_workload_pct,
                "effectiveness_pct": effectiveness_pct,
                "total_worklog_minutes": total_worklog_minutes,
                "csat_avg": csat_avg,
                "csat_satisfaction_pct": csat_sat_pct,
            },
            "formulas": {
                "daily_work_hours": daily_work_hours,
                "working_days": working_days,
                "work_time": "Tiempo de Trabajo = Σ(active_handling) en horario laboral",
                "utilization": f"Utilización (%) = (Σ active_handling / ({working_days} día(s) × {daily_work_hours} h)) × 100",
                "workload": f"Carga de Trabajo (%) = (Σ(SLA asignado − tiempo de atención) / ({working_days} día(s) × {daily_work_hours} h)) × 100",
                "effectiveness": "Efectividad / Productividad (%) = (Carga de Trabajo / Σ active_handling) × 100",
            },
            "csat": {
                "scale_max": csat_scale_max,
                "responses_count": len(csat_rows),
                "avg_score": csat_avg,
                "satisfaction_pct": csat_sat_pct,
                "distribution": csat_dist,
            },
            "sla_flags_breakdown": flags,
            "backlog_aging": backlog_aging,
            "by_type": by_type,
            "by_priority": by_priority,
            "by_category": by_category,
            "by_group": by_group,
            "by_technician": by_technician,
            "escalations": {
                "total": len(esc_logs),
                "by_level": dict(esc_by_level),
                "by_type": dict(esc_by_type),
            },
            "daily_series": daily_series,
            "itsm_modules": self._compute_itsm_modules(catalog_id, now),
        }

    def export_excel(self, catalog_id: uuid.UUID, **filters: Any) -> bytes:
        analytics = self.compute_catalog_analytics(catalog_id, **filters)
        tickets = self._query_tickets(catalog_id, **filters)

        wb = Workbook()
        ws = wb.active
        ws.title = "Resumen KPIs"
        header_fill = PatternFill(start_color="7C3AED", end_color="7C3AED", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)

        ws.append(["Métrica", "Valor", "Fórmula / Regla"])
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font

        s = analytics["summary"]
        f = analytics["formulas"]
        summary_rows = [
            ("Total Tickets (excluyendo cancelados/duplicados)", s["total_tickets"], ""),
            ("Backlog Abierto (Vencidos)", f"{s['open_backlog']} ({s['overdue_backlog']})", ""),
            ("Jornada Laboral Base", f"{s['daily_work_hours']} h/día ({s['working_days']} día(s))", ""),
            ("Tiempo de Trabajo Total (h)", s["total_work_time_hours"], f["work_time"]),
            ("Utilización Promedio (%)", s["avg_utilization_pct"], f["utilization"]),
            ("Carga de Trabajo Total (h)", s["total_workload_hours"], "Σ(SLA − tiempo de asignación)"),
            ("Carga de Trabajo Promedio (%)", s["avg_workload_pct"], f["workload"]),
            ("Efectividad / Productividad (%)", s["effectiveness_pct"], f["effectiveness"]),
            ("Cumplimiento SLA Resolución (%)", s["sla_compliance_pct"], ""),
            ("Cumplimiento SLA Respuesta (%)", s["response_sla_compliance_pct"], ""),
            ("Tiempo Promedio Asignación (min)", s["avg_time_to_assign_minutes"], ""),
            ("Tiempo Promedio Trabajo Activo (min)", s["avg_active_handling_minutes"], ""),
            ("Tiempo Promedio Resolución Efectiva (min)", s["avg_resolution_minutes"], "Sin pausas usuario/proveedor"),
            ("Resolución Sin Reapertura (%)", s["first_contact_resolution_pct"], ""),
            ("Tasa de Reapertura (%)", s["reopen_rate_pct"], f"{s['total_reopens']} reaperturas"),
            ("Tasa de Escalamiento (%)", s["escalation_rate_pct"], f"{s['escalation_count']} escalamientos"),
            ("Worklog Total Registrado (min)", s["total_worklog_minutes"], ""),
            (
                "Satisfacción CSAT",
                f"{s['csat_avg']}/{analytics['csat']['scale_max']} ({s['csat_satisfaction_pct']}%)"
                if s["csat_avg"] is not None
                else "Sin encuestas",
                "",
            ),
        ]
        for row in summary_rows:
            ws.append(list(row))

        # Sheet 2: Desempeño por Técnico
        ws_tech = wb.create_sheet("Desempeño por Técnico")
        ws_tech.append(
            [
                "Técnico",
                "Asignados",
                "Abiertos",
                "Resueltos",
                "Tiempo Trabajo (h)",
                "Carga Neta (h)",
                "Carga (%)",
                "Utilización (%)",
                "Efectividad (%)",
                "SLA Resp (%)",
                "SLA Resol (%)",
                "Worklog (min)",
                "CSAT",
            ]
        )
        for cell in ws_tech[1]:
            cell.fill = header_fill
            cell.font = header_font
        for row in analytics["by_technician"]:
            ws_tech.append(
                [
                    row["display_name"],
                    row["assigned_total"],
                    row["open_workload"],
                    row["closed_or_resolved"],
                    row["work_time_hours"],
                    row["workload_hours"],
                    row["workload_pct"],
                    row["utilization_pct"],
                    row["effectiveness_pct"],
                    row["response_sla_compliance_pct"],
                    row["sla_compliance_pct"],
                    row["worklog_minutes"],
                    row["csat_avg"] if row["csat_avg"] is not None else "-",
                ]
            )

        # Sheet 3: Por Cola y Categoría
        ws_grp = wb.create_sheet("Colas y Categorías")
        ws_grp.append(
            ["Cola / Grupo", "Nivel", "Total", "Abiertos", "Resueltos", "Carga (%)", "Utilización (%)", "Efectividad (%)", "SLA (%)"]
        )
        for cell in ws_grp[1]:
            cell.fill = header_fill
            cell.font = header_font
        for g in analytics["by_group"]:
            ws_grp.append(
                [
                    g["group_name"],
                    g["support_level"],
                    g["total_tickets"],
                    g["open_workload"],
                    g["resolved"],
                    g["workload_pct"],
                    g["utilization_pct"],
                    g["effectiveness_pct"],
                    g["sla_compliance_pct"],
                ]
            )
        ws_grp.append([])
        ws_grp.append(["Categoría", "Total", "Abiertos", "Resueltos", "SLA (%)", "Resol. Prom (min)"])
        for c in analytics["by_category"]:
            ws_grp.append(
                [
                    c["category_name"],
                    c["total_tickets"],
                    c["open_tickets"],
                    c["resolved_tickets"],
                    c["sla_compliance_pct"],
                    c["avg_resolution_minutes"],
                ]
            )

        # Sheet 4: Detalle Tickets
        ws2 = wb.create_sheet("Detalle Tickets")
        ws2.append(
            [
                "Número",
                "Tipo",
                "Título",
                "Estado",
                "Prioridad",
                "SLA Meta (min)",
                "Asignación (s)",
                "Trabajo Activo (s)",
                "Carga Neta (min)",
                "Espera Usuario (s)",
                "Espera Proveedor (s)",
                "Reaperturas",
            ]
        )
        for cell in ws2[1]:
            cell.fill = header_fill
            cell.font = header_font
        for t in tickets:
            net_min = round(self._net_sla_workload_seconds(t) / 60.0, 1)
            ws2.append(
                [
                    t.ticket_number,
                    t.ticket_type,
                    t.title,
                    t.status_code,
                    t.priority_code,
                    t.sla_target_minutes,
                    t.time_to_assign_seconds,
                    t.active_handling_seconds,
                    net_min,
                    t.wait_user_seconds,
                    t.wait_vendor_seconds,
                    t.reopen_count,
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
        f = analytics["formulas"]

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=letter)
        styles = getSampleStyleSheet()
        elements = [
            Paragraph(f"<b>ServiceDelivery · Reporte Ejecutivo de KPIs ({cat_name})</b>", styles["Title"]),
            Spacer(1, 8),
            Paragraph(
                f"Generado: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} · "
                f"Base laboral: {s['daily_work_hours']} h/día ({s['working_days']} día(s) laborable(s))",
                styles["Normal"],
            ),
            Spacer(1, 12),
        ]

        kpi_rows = [
            ["Indicador", "Resultado"],
            ["Total de Tickets (excluyendo Cancelados/Duplicados)", str(s["total_tickets"])],
            ["Backlog Abierto / Vencidos", f"{s['open_backlog']} / {s['overdue_backlog']}"],
            ["Tiempo de Trabajo Total (active_handling)", f"{s['total_work_time_hours']} h"],
            ["Utilización Promedio de Técnicos", f"{s['avg_utilization_pct']}%"],
            ["Carga de Trabajo Promedio", f"{s['avg_workload_pct']}% ({s['total_workload_hours']} h)"],
            ["Efectividad / Productividad", f"{s['effectiveness_pct']}%"],
            ["Cumplimiento SLA Resolución / Respuesta", f"{s['sla_compliance_pct']}% / {s['response_sla_compliance_pct']}%"],
            ["Tiempo Promedio Asignación / Trabajo Activo / Resolución", f"{s['avg_time_to_assign_minutes']} / {s['avg_active_handling_minutes']} / {s['avg_resolution_minutes']} min"],
            ["Resolución sin Reapertura (FCR) / Reaperturas", f"{s['first_contact_resolution_pct']}% / {s['reopen_rate_pct']}%"],
            ["Escalamientos (total / tasa)", f"{s['escalation_count']} ({s['escalation_rate_pct']}%)"],
            [
                "Satisfacción CSAT",
                f"{s['csat_avg']}/{analytics['csat']['scale_max']} ({s['csat_satisfaction_pct']}%)"
                if s["csat_avg"] is not None
                else "Sin encuestas",
            ],
        ]
        table = Table(kpi_rows, colWidths=[310, 190])
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#7C3AED")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
                    ("PADDING", (0, 0), (-1, -1), 6),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                ]
            )
        )
        elements.append(table)
        elements.append(Spacer(1, 12))
        elements.append(
            Paragraph(
                f"<b>Fórmulas aplicadas:</b><br/>• {f['work_time']}<br/>• {f['utilization']}<br/>"
                f"• {f['workload']}<br/>• {f['effectiveness']}",
                styles["Normal"],
            )
        )

        if analytics["by_technician"]:
            elements.append(Spacer(1, 14))
            elements.append(Paragraph("<b>Desempeño por Técnico</b>", styles["Heading3"]))
            tech_rows = [
                ["Técnico", "Asig", "Res", "Trab (h)", "Carga%", "Util%", "Efect%", "SLA%"]
            ]
            for r in analytics["by_technician"][:15]:
                tech_rows.append(
                    [
                        r["display_name"][:24],
                        str(r["assigned_total"]),
                        str(r["closed_or_resolved"]),
                        str(r["work_time_hours"]),
                        f"{r['workload_pct']}%",
                        f"{r['utilization_pct']}%",
                        f"{r['effectiveness_pct']}%",
                        f"{r['sla_compliance_pct']}%",
                    ]
                )
            t2 = Table(tech_rows, colWidths=[140, 40, 40, 55, 55, 55, 58, 55])
            t2.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#475569")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
                        ("PADDING", (0, 0), (-1, -1), 5),
                        ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ]
                )
            )
            elements.append(t2)

        doc.build(elements)
        return buf.getvalue()

    def run_single_scheduled_report(self, rep: ScheduledReport) -> None:
        from app.db.models import CustomReportTemplate
        from app.services.custom_reports_service import CustomReportService

        custom_cfg: dict[str, Any] | None = None
        if rep.custom_template_id is not None:
            tpl = self.db.scalar(
                select(CustomReportTemplate).where(CustomReportTemplate.id == rep.custom_template_id)
            )
            if tpl is not None:
                custom_cfg = {
                    "dimension_1": tpl.dimension_1,
                    "dimension_2": tpl.dimension_2,
                    "metrics": tpl.metrics or ["total", "open", "resolved"],
                    "filters": {**(tpl.filters or {}), **(rep.filters or {})},
                }
        elif rep.report_config and isinstance(rep.report_config, dict) and rep.report_config.get("dimension_1"):
            custom_cfg = {
                "dimension_1": rep.report_config.get("dimension_1"),
                "dimension_2": rep.report_config.get("dimension_2"),
                "metrics": rep.report_config.get("metrics") or ["total", "open", "resolved"],
                "filters": {**(rep.report_config.get("filters") or {}), **(rep.filters or {})},
            }

        if custom_cfg is not None:
            res = CustomReportService(self.db).run_report(
                rep.catalog_id,
                dimension_1=custom_cfg["dimension_1"],
                dimension_2=custom_cfg.get("dimension_2"),
                metrics=custom_cfg["metrics"],
                filters=custom_cfg.get("filters") or {},
            )
            lines = [
                f"Reporte a Medida Programado ({rep.export_format.upper()}): {rep.name}",
                f"Agrupación: {res['dimension_1_label']}"
                + (f" × {res['dimension_2_label']}" if res.get("dimension_2_label") else ""),
                f"Base laboral: {res['working_days']} día(s) × {res['daily_work_hours']} h ({res['timezone']})",
                f"Total tickets analizados: {res['totals'].get('total', 0)}",
                "",
                "Resumen de filas (top 20):",
            ]
            for row in res["rows"][:20]:
                grp_lbl = row["dim1_label"] + (f" / {row['dim2_label']}" if row.get("dim2_label") else "")
                metric_parts = [f"{m['label']}={row['metrics'].get(m['key'], '-')}" for m in res["metric_defs"]]
                lines.append(f"- {grp_lbl}: " + ", ".join(metric_parts))
            self.db.add(
                EmailOutbox(
                    catalog_id=rep.catalog_id,
                    to_addresses=rep.recipients,
                    subject=f"Reporte a Medida ({rep.frequency}): {rep.name}",
                    body_text="\n".join(lines),
                    template_code="scheduled_custom_report",
                )
            )
            rep.last_sent_at = datetime.now(timezone.utc)
            return

        rf = rep.filters or {}
        analytics = self.compute_catalog_analytics(
            rep.catalog_id,
            date_from=rf.get("date_from"),
            date_to=rf.get("date_to"),
            assignee_id=uuid.UUID(rf["assignee_id"]) if rf.get("assignee_id") else None,
            support_group_id=uuid.UUID(rf["support_group_id"]) if rf.get("support_group_id") else None,
            category_id=uuid.UUID(rf["category_id"]) if rf.get("category_id") else None,
            ticket_type=rf.get("ticket_type") or None,
        )
        s = analytics["summary"]
        self.db.add(
            EmailOutbox(
                catalog_id=rep.catalog_id,
                to_addresses=rep.recipients,
                subject=f"Reporte Programado ({rep.frequency}): {rep.name}",
                body_text=(
                    f"Resumen Ejecutivo KPIs ({rep.export_format.upper()}):\n"
                    f"- Total tickets: {s['total_tickets']} (Abiertos: {s['open_backlog']}, Vencidos: {s['overdue_backlog']})\n"
                    f"- Carga de trabajo: {s['avg_workload_pct']}% ({s['total_workload_hours']} h)\n"
                    f"- Utilización promedio: {s['avg_utilization_pct']}% ({s['total_work_time_hours']} h)\n"
                    f"- Efectividad / Productividad: {s['effectiveness_pct']}%\n"
                    f"- Cumplimiento SLA Resolución: {s['sla_compliance_pct']}% | Respuesta: {s['response_sla_compliance_pct']}%\n"
                    f"- Resolución sin reapertura (FCR): {s['first_contact_resolution_pct']}%\n"
                ),
                template_code="scheduled_kpi_report",
            )
        )
        rep.last_sent_at = datetime.now(timezone.utc)

    def run_scheduled_reports(self) -> int:
        reports = list(
            self.db.scalars(select(ScheduledReport).where(ScheduledReport.is_active.is_(True)))
        )
        sent_count = 0
        for rep in reports:
            self.run_single_scheduled_report(rep)
            sent_count += 1
        self.db.flush()
        return sent_count
