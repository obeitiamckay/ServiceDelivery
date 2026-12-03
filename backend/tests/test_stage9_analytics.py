import io
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select, text

from app.db.models import EmailOutbox, User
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
                "TRUNCATE TABLE scheduled_reports, change_requests, problem_ticket_links, "
                "problem_records, erp_rest_configs, asset_ticket_links, cmdb_assets, "
                "cmdb_asset_types, sharepoint_links, ticket_approvals, service_catalog_items, "
                "email_templates, email_channels, automation_rules, email_outbox, "
                "in_app_notifications, ticket_attachments, ticket_comments, tickets, ticket_sequences, "
                "ad_rooms, ad_computers, user_catalog_roles, ad_group_role_mappings, ad_domains, "
                "users, roles, wizard_progress, dynamic_fields, ticket_categories, "
                "ticket_priorities, ticket_statuses, catalog_schedules, "
                "lifecycle_audit_events, media_objects, service_catalogs, system_settings "
                "RESTART IDENTITY CASCADE"
            )
        )
        session.commit()
        yield session
    finally:
        session.rollback()
        session.close()


def test_analytics_kpis_filters_excel_pdf_and_scheduled_reports(db):
    client = TestClient(app)
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@empresa.com",
            "display_name": "Admin",
            "password": "AdminPassword123!",
        },
    ).json()
    headers = {"Authorization": f"Bearer {boot['access_token']}"}

    cat_id = uuid.UUID(
        client.post(
            "/api/v1/catalogs",
            json={"slug": "ti", "name": "TI", "department_code": "TI"},
        ).json()["id"]
    )
    param = ParameterizationService(db)
    param.upsert_schedule(
        cat_id,
        timezone="UTC",
        weekly_hours={
            "mon": {"enabled": True, "start": "08:00", "end": "17:00"},
            "tue": {"enabled": True, "start": "08:00", "end": "17:00"},
        },
        holidays=[],
    )
    param.apply_recommended_statuses(cat_id)
    param.apply_recommended_priorities(cat_id)

    rbac = RbacService(db)
    roles = {r.code: r for r in rbac.seed_system_roles()}
    tech = User(
        username="ing1", upn="ing1@empresa.com", display_name="Ingeniero 1", auth_source="local"
    )
    req = User(
        username="usr1", upn="usr1@empresa.com", display_name="Usuario 1", auth_source="local"
    )
    db.add_all([tech, req])
    db.flush()
    rbac.assign_user_role(user_id=tech.id, role_id=roles["technician"].id, catalog_id=cat_id)
    db.commit()

    svc = TicketService(db)
    t0 = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
    t1 = svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="incidente",
        title="Caso 1",
        description="Desc",
        requester=req,
        now=t0,
    )
    svc.assign_ticket(
        t1, assignee_id=tech.id, actor=tech, now=datetime(2026, 12, 7, 9, 30, tzinfo=timezone.utc)
    )
    svc.transition_status(
        t1,
        target_status_code="resuelto",
        actor=tech,
        now=datetime(2026, 12, 7, 11, 30, tzinfo=timezone.utc),
    )

    # Cancelled ticket must be excluded from all metrics
    t_cancel = svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="solicitud",
        title="Cancelado",
        description="Desc",
        requester=req,
        now=t0,
    )
    svc.transition_status(t_cancel, target_status_code="cancelado", actor=tech, now=t0)
    db.commit()

    # 1) Analytics API with technician & team role filters
    res = client.get(
        f"/api/v1/catalogs/{cat_id}/analytics?assignee_id={tech.id}&role_id={roles['technician'].id}",
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["summary"]["total_tickets"] == 1
    assert data["summary"]["sla_compliance_pct"] == 100.0
    assert data["summary"]["avg_time_to_assign_minutes"] == 30.0
    assert data["summary"]["avg_active_handling_minutes"] == 120.0
    assert len(data["by_technician"]) == 1
    assert data["by_technician"][0]["active_hours"] == 2.0

    # 2) Excel export (.xlsx)
    xlsx_resp = client.get(
        f"/api/v1/catalogs/{cat_id}/analytics/export.xlsx", headers=headers
    )
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content))
    assert "Resumen KPIs" in wb.sheetnames
    assert "Detalle Tickets" in wb.sheetnames

    # 3) PDF export (.pdf)
    pdf_resp = client.get(
        f"/api/v1/catalogs/{cat_id}/analytics/export.pdf", headers=headers
    )
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF-1.")

    # 4) Scheduled report creation + run queues EmailOutbox
    sched = client.post(
        f"/api/v1/catalogs/{cat_id}/scheduled-reports",
        headers=headers,
        json={
            "name": "KPIs Semanales TI",
            "frequency": "weekly",
            "export_format": "pdf",
            "recipients": ["gerencia@empresa.com"],
        },
    )
    assert sched.status_code == 201

    run_resp = client.post("/api/v1/analytics/scheduled-reports/run", headers=headers)
    assert run_resp.status_code == 200
    assert run_resp.json()["queued_reports"] == 1
    assert db.query(EmailOutbox).count() == 1
