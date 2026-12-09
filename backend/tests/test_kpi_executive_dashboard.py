import io
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import text

from app.db.models import EmailOutbox, SupportGroup, TicketCategory, User
from app.db.session import SessionLocal
from app.main import app
from app.services.parameterization_service import ParameterizationService
from app.services.rbac_service import RbacService
from app.services.ticket_service import TicketService


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE ticket_escalation_logs, escalation_rules, ticket_transition_logs, "
                "scheduled_reports, change_requests, problem_ticket_links, problem_records, "
                "asset_ticket_links, cmdb_licenses, cmdb_assets, cmdb_asset_types, kb_articles, "
                "ticket_csat_responses, csat_survey_configs, ticket_worklogs, ticket_tasks, "
                "ticket_relations, support_group_members, support_groups, sla_policies, "
                "status_transitions, email_outbox, in_app_notifications, ticket_attachments, "
                "ticket_comments, tickets, ticket_sequences, user_catalog_roles, users, roles, "
                "ticket_categories, ticket_priorities, ticket_statuses, catalog_schedules, "
                "lifecycle_audit_events, service_catalogs, system_settings "
                "RESTART IDENTITY CASCADE"
            )
        )
        session.commit()
        yield session
    finally:
        session.rollback()
        session.close()


def test_exact_workload_utilization_effectiveness_formulas_and_executive_dashboard(db):
    client = TestClient(app)
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@empresa.com",
            "display_name": "Admin KPI",
            "password": "AdminPassword123!",
        },
    ).json()
    headers = {"Authorization": f"Bearer {boot['access_token']}"}

    cat_id = uuid.UUID(
        client.post(
            "/api/v1/catalogs",
            json={"slug": "ti-kpi", "name": "TI KPIs", "department_code": "TI"},
        ).json()["id"]
    )
    param = ParameterizationService(db)
    # Default daily_work_hours = 7.5 h
    param.upsert_schedule(
        cat_id,
        timezone="UTC",
        weekly_hours={
            "mon": {"enabled": True, "start": "08:00", "end": "17:00"},
            "tue": {"enabled": True, "start": "08:00", "end": "17:00"},
            "wed": {"enabled": True, "start": "08:00", "end": "17:00"},
            "thu": {"enabled": True, "start": "08:00", "end": "17:00"},
            "fri": {"enabled": True, "start": "08:00", "end": "17:00"},
        },
        holidays=[],
        daily_work_hours=7.5,
    )
    param.apply_recommended_statuses(cat_id)
    param.apply_recommended_priorities(cat_id)

    grp = SupportGroup(catalog_id=cat_id, code="mesa_ayuda", name="Mesa de Ayuda", support_level="L1")
    cat = TicketCategory(catalog_id=cat_id, name="Redes", default_ticket_type="incidente")
    db.add_all([grp, cat])
    db.flush()

    rbac = RbacService(db)
    roles = {r.code: r for r in rbac.seed_system_roles()}
    tech = User(username="ing_kpi", upn="ing@empresa.com", display_name="Ingeniero KPI", auth_source="local")
    req = User(username="usr_kpi", upn="usr@empresa.com", display_name="Usuario KPI", auth_source="local")
    db.add_all([tech, req])
    db.flush()
    rbac.assign_user_role(user_id=tech.id, role_id=roles["technician"].id, catalog_id=cat_id)
    db.commit()

    # Exact single-day calculation check (Monday 2026-12-07):
    # Ticket 1: SLA = 240 min (4.0h), time_to_assign = 30 min (0.5h), active_handling = 120 min (2.0h)
    #   Net workload = 4.0 - 0.5 = 3.5 h
    # Ticket 2: SLA = 180 min (3.0h), time_to_assign = 15 min (0.25h), active_handling = 60 min (1.0h)
    #   Net workload = 3.0 - 0.25 = 2.75 h
    # Totals for the day (base = 7.5 h):
    #   work_time_hours = 3.0 h
    #   utilization_pct = (3.0 / 7.5) * 100 = 40.0%
    #   workload_hours = 6.25 h
    #   workload_pct = (6.25 / 7.5) * 100 = 83.3%
    #   effectiveness_pct = (6.25 / 3.0) * 100 = 208.3%
    svc = TicketService(db)
    t1 = svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="incidente",
        title="Enlace caído",
        description="Sin red",
        requester=req,
        category_id=cat.id,
        now=datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc),
    )
    t1.sla_target_minutes = 240
    t1.support_group_id = grp.id
    svc.assign_ticket(t1, assignee_id=tech.id, actor=tech, now=datetime(2026, 12, 7, 9, 30, tzinfo=timezone.utc))
    svc.transition_status(t1, target_status_code="resuelto", actor=tech, now=datetime(2026, 12, 7, 11, 30, tzinfo=timezone.utc))

    t2 = svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="solicitud",
        title="Acceso VPN",
        description="Alta VPN",
        requester=req,
        category_id=cat.id,
        now=datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc),
    )
    t2.sla_target_minutes = 180
    t2.support_group_id = grp.id
    svc.assign_ticket(t2, assignee_id=tech.id, actor=tech, now=datetime(2026, 12, 7, 13, 15, tzinfo=timezone.utc))
    svc.transition_status(t2, target_status_code="resuelto", actor=tech, now=datetime(2026, 12, 7, 14, 15, tzinfo=timezone.utc))
    db.commit()

    res = client.get(
        f"/api/v1/catalogs/{cat_id}/analytics?date_from=2026-12-07T00:00:00Z&date_to=2026-12-07T23:59:59Z",
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    s = data["summary"]
    assert s["daily_work_hours"] == 7.5
    assert s["working_days"] == 1
    assert s["available_hours_per_agent"] == 7.5
    assert s["total_work_time_hours"] == 3.0
    assert s["total_workload_hours"] == 6.25
    assert s["avg_utilization_pct"] == 40.0
    assert s["avg_workload_pct"] == 83.3
    assert s["effectiveness_pct"] == 208.3

    tech_row = data["by_technician"][0]
    assert tech_row["work_time_hours"] == 3.0
    assert tech_row["workload_hours"] == 6.25
    assert tech_row["utilization_pct"] == 40.0
    assert tech_row["workload_pct"] == 83.3
    assert tech_row["effectiveness_pct"] == 208.3

    # Group & Category & Type filter checks
    assert data["by_group"][0]["group_name"] == "Mesa de Ayuda"
    assert data["by_category"][0]["category_name"] == "Redes"
    assert data["by_type"] == {"incidente": 1, "solicitud": 1}

    inc_only = client.get(
        f"/api/v1/catalogs/{cat_id}/analytics?support_group_id={grp.id}&category_id={cat.id}&ticket_type=incidente",
        headers=headers,
    )
    assert inc_only.status_code == 200
    assert inc_only.json()["summary"]["total_tickets"] == 1

    # Multi-day range check: Mon..Fri (5 working days -> 37.5h base)
    week_res = client.get(
        f"/api/v1/catalogs/{cat_id}/analytics?date_from=2026-12-07T00:00:00Z&date_to=2026-12-11T23:59:59Z",
        headers=headers,
    )
    assert week_res.status_code == 200
    ws = week_res.json()["summary"]
    assert ws["working_days"] == 5
    assert ws["available_hours_per_agent"] == 37.5
    assert ws["avg_utilization_pct"] == round((3.0 / 37.5) * 100, 1)  # 8.0%
    assert ws["avg_workload_pct"] == round((6.25 / 37.5) * 100, 1)  # 16.7%
    assert ws["effectiveness_pct"] == 208.3  # Ratio stays invariant across working_days

    # Excel export has all 4 sheets including Desempeño por Técnico & Colas y Categorías
    xlsx_resp = client.get(
        f"/api/v1/catalogs/{cat_id}/analytics/export.xlsx?date_from=2026-12-07T00:00:00Z&date_to=2026-12-07T23:59:59Z",
        headers=headers,
    )
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content))
    assert "Resumen KPIs" in wb.sheetnames
    assert "Desempeño por Técnico" in wb.sheetnames
    assert "Colas y Categorías" in wb.sheetnames
    assert "Detalle Tickets" in wb.sheetnames

    # PDF export works
    pdf_resp = client.get(f"/api/v1/catalogs/{cat_id}/analytics/export.pdf", headers=headers)
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF-1.")

    # Scheduled Reports full CRUD + run-now
    created = client.post(
        f"/api/v1/catalogs/{cat_id}/scheduled-reports",
        headers=headers,
        json={
            "name": "KPIs Diarios",
            "frequency": "daily",
            "export_format": "xlsx",
            "recipients": ["director@empresa.com"],
        },
    )
    assert created.status_code == 201
    rep_id = created.json()["id"]

    patched = client.patch(
        f"/api/v1/catalogs/{cat_id}/scheduled-reports/{rep_id}",
        headers=headers,
        json={"is_active": False},
    )
    assert patched.status_code == 200
    assert patched.json()["is_active"] is False

    run_one = client.post(
        f"/api/v1/catalogs/{cat_id}/scheduled-reports/{rep_id}/run",
        headers=headers,
    )
    assert run_one.status_code == 200
    assert db.query(EmailOutbox).count() == 1

    deleted = client.delete(
        f"/api/v1/catalogs/{cat_id}/scheduled-reports/{rep_id}",
        headers=headers,
    )
    assert deleted.status_code == 204
