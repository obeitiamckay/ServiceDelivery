import io
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import text

from app.db.models import AdComputer, EmailOutbox, SupportGroup, User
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
                "scheduled_reports, custom_report_templates, change_requests, problem_ticket_links, "
                "problem_records, asset_ticket_links, cmdb_licenses, cmdb_assets, cmdb_asset_types, "
                "kb_articles, ticket_csat_responses, csat_survey_configs, ticket_worklogs, "
                "ticket_tasks, ticket_relations, support_group_members, support_groups, sla_policies, "
                "status_transitions, email_outbox, in_app_notifications, ticket_attachments, "
                "ticket_comments, ticket_approvals, service_catalog_items, tickets, ticket_sequences, "
                "ad_computers, ad_rooms, ad_group_role_mappings, ad_domains, "
                "user_catalog_roles, users, roles, ticket_categories, ticket_priorities, "
                "ticket_statuses, catalog_schedules, lifecycle_audit_events, service_catalogs, "
                "system_settings RESTART IDENTITY CASCADE"
            )
        )
        session.commit()
        yield session
    finally:
        session.rollback()
        session.close()


def test_bloque2_unified_catalog_custom_reports_ad_enrichment_and_panama_working_days(db):
    client = TestClient(app)
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@mayszl.com",
            "display_name": "Admin Bloque 2",
            "password": "AdminPassword123!",
        },
    ).json()
    headers = {"Authorization": f"Bearer {boot['access_token']}"}

    cat_id = uuid.UUID(
        client.post(
            "/api/v1/catalogs",
            json={"slug": "ti-b2", "name": "TI Bloque 2", "department_code": "TI"},
        ).json()["id"]
    )
    param = ParameterizationService(db)
    param.upsert_schedule(
        cat_id,
        timezone="America/Panama",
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

    grp_net = SupportGroup(
        catalog_id=cat_id, code="redes", name="Redes y Conectividad", support_level="L2"
    )
    db.add(grp_net)
    db.flush()

    rbac = RbacService(db)
    roles = {r.code: r for r in rbac.seed_system_roles()}
    mgr = User(
        username="jefe_fin",
        upn="jefe@mayszl.com",
        email="jefe@mayszl.com",
        display_name="Carlos Gerente",
        department="Finanzas",
        location="Casa Matriz",
        auth_source="ldap",
    )
    db.add(mgr)
    db.flush()

    req = User(
        username="ana_fin",
        upn="ana@mayszl.com",
        email="ana@mayszl.com",
        display_name="Ana Finanzas",
        department="Finanzas",
        location="Piso 2 - Contabilidad",
        ip_phone="4102",
        manager_user_id=mgr.id,
        device_name="PC-FIN-014",
        device_ip="10.10.20.45",
        auth_source="ldap",
    )
    tech = User(
        username="ing_redes",
        upn="ing@mayszl.com",
        email="ing@mayszl.com",
        display_name="Pedro Redes",
        department="Tecnología",
        auth_source="ldap",
    )
    db.add_all([req, tech])
    db.flush()
    rbac.assign_user_role(user_id=tech.id, role_id=roles["technician"].id, catalog_id=cat_id)
    rbac.assign_user_role(user_id=req.id, role_id=roles["end_user"].id, catalog_id=cat_id)
    db.commit()

    # 1. Point 7: Unified Categories -> Publish in Service Catalog (inheriting INC/SOL, SLA & Queue)
    root_cat = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        headers=headers,
        json={"name": "Accesos y Redes", "default_ticket_type": "solicitud", "default_priority_code": "media"},
    )
    assert root_cat.status_code == 201
    root_id = root_cat.json()["id"]

    sub_cat = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        headers=headers,
        json={
            "name": "VPN Corporativa",
            "parent_id": root_id,
            "default_ticket_type": "solicitud",
            "default_priority_code": "alta",
            "default_sla_response_minutes": 20,
            "default_sla_resolution_minutes": 180,
            "default_support_group_id": str(grp_net.id),
        },
    )
    assert sub_cat.status_code == 201
    sub_id = sub_cat.json()["id"]

    pub = client.post(
        f"/api/v1/catalogs/{cat_id}/categories/{sub_id}/publish-service",
        headers=headers,
        json={
            "name": "Solicitar acceso a VPN",
            "description": "Acceso remoto seguro para teletrabajo o viaje.",
            "requires_approval": True,
        },
    )
    assert pub.status_code == 200
    pub_json = pub.json()
    assert pub_json["published"] is True
    assert pub_json["inherited"]["ticket_type"] == "solicitud"
    assert pub_json["inherited"]["sla_response_minutes"] == 20
    assert pub_json["inherited"]["sla_resolution_minutes"] == 180
    assert pub_json["inherited"]["support_group_id"] == str(grp_net.id)
    svc_id = pub_json["service"]["id"]

    # Bidirectional visibility: categories -> published_service AND items -> category/group/SLA
    cats_list = client.get(f"/api/v1/catalogs/{cat_id}/categories", headers=headers).json()
    sub_row = next(c for c in cats_list if c["id"] == sub_id)
    assert sub_row["published_service"]["id"] == svc_id
    assert sub_row["default_support_group_name"] == "Redes y Conectividad"
    assert sub_row["effective_sla_response_minutes"] == 20
    assert sub_row["effective_sla_resolution_minutes"] == 180

    items_list = client.get(f"/api/v1/catalogs/{cat_id}/items", headers=headers).json()
    item_row = next(i for i in items_list if i["id"] == svc_id)
    assert item_row["category_name"] == "VPN Corporativa"
    assert item_row["parent_category_name"] == "Accesos y Redes"
    assert item_row["default_support_group_name"] == "Redes y Conectividad"
    assert item_row["sla_response_minutes"] == 20
    assert item_row["sla_resolution_minutes"] == 180

    # Requesting the published service inherits SOL, alta, 20m/180m SLA, queue & AD requester enrichment
    # Simulate ticket created on 2026-12-09 10:00 America/Panama (Wednesday)
    panama_tz = ZoneInfo("America/Panama")
    t_svc = TicketService(db)
    t_enr = t_svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="solicitud",
        title="Solicitar acceso a VPN",
        description="Necesito VPN para viaje de auditoría",
        requester=req,
        priority_code="alta",
        category_id=uuid.UUID(sub_id),
        service_item_id=uuid.UUID(svc_id),
        client_ip="127.0.0.1",
        device_name="PC-127.0.0.1",
        now=datetime(2026, 12, 9, 10, 0, tzinfo=panama_tz),
    )
    t_svc.assign_ticket(
        t_enr, assignee_id=tech.id, actor=tech, now=datetime(2026, 12, 9, 10, 15, tzinfo=panama_tz)
    )
    t_svc.transition_status(
        t_enr, target_status_code="resuelto", actor=tech, now=datetime(2026, 12, 9, 11, 15, tzinfo=panama_tz)
    )
    db.commit()

    # Verify Point 9: AD enrichment on ticket & serialized requester_info
    assert t_enr.support_group_id == grp_net.id
    assert t_enr.sla_response_target_minutes == 20
    assert t_enr.sla_target_minutes == 180
    assert t_enr.requester_department == "Finanzas"
    assert t_enr.requester_location == "Piso 2 - Contabilidad"
    assert t_enr.requester_ip_phone == "4102"
    assert t_enr.requester_manager_name == "Carlos Gerente"
    assert t_enr.device_name == "PC-FIN-014"
    assert t_enr.client_ip == "10.10.20.45"

    detail = client.get(f"/api/v1/tickets/{t_enr.id}", headers=headers)
    assert detail.status_code == 200
    rinfo = detail.json()["requester_info"]
    assert rinfo["department"] == "Finanzas"
    assert rinfo["location"] == "Piso 2 - Contabilidad"
    assert rinfo["ip_phone"] == "4102"
    assert rinfo["manager_name"] == "Carlos Gerente"
    assert rinfo["device_name"] == "PC-FIN-014"
    assert rinfo["device_ip"] == "10.10.20.45"

    # 2. Point 10: Working days in America/Panama for 2026-12-09..2026-12-09 MUST be 1 day = 7.5 h
    a_local = client.get(
        f"/api/v1/catalogs/{cat_id}/analytics?date_from=2026-12-09&date_to=2026-12-09",
        headers=headers,
    )
    assert a_local.status_code == 200
    assert a_local.json()["summary"]["working_days"] == 1
    assert a_local.json()["summary"]["available_hours_per_agent"] == 7.5
    assert a_local.json()["summary"]["total_tickets"] == 1

    # Also verify legacy UTC midnight/23:59:59 strings from cached browsers evaluate as 1 day = 7.5 h
    a_legacy = client.get(
        f"/api/v1/catalogs/{cat_id}/analytics?date_from=2026-12-09T00:00:00Z&date_to=2026-12-09T23:59:59Z",
        headers=headers,
    )
    assert a_legacy.status_code == 200
    assert a_legacy.json()["summary"]["working_days"] == 1
    assert a_legacy.json()["summary"]["available_hours_per_agent"] == 7.5
    assert a_legacy.json()["summary"]["total_tickets"] == 1

    # 3. Point 8: Reportes a Medida (metadata, 1D/2D pivot, templates CRUD, Excel, PDF, scheduled email)
    meta_resp = client.get(
        f"/api/v1/catalogs/{cat_id}/custom-reports/metadata", headers=headers
    )
    assert meta_resp.status_code == 200
    meta = meta_resp.json()
    assert len(meta["dimensions"]) == 13
    assert "Finanzas" in meta["filter_options"]["departments"]
    assert "Carlos Gerente" in meta["filter_options"]["managers"]
    assert "PC-FIN-014" in meta["filter_options"]["devices"]

    run_2d = client.post(
        f"/api/v1/catalogs/{cat_id}/custom-reports/run",
        headers=headers,
        json={
            "title": "Cruce Departamento x Prioridad",
            "dimension_1": "department",
            "dimension_2": "priority",
            "metrics": ["total", "resolved", "sla_resolution_pct", "mttr_hours"],
            "filters": {"date_from": "2026-12-09", "date_to": "2026-12-09", "department": "Finanzas"},
        },
    )
    assert run_2d.status_code == 200
    rep_data = run_2d.json()
    assert rep_data["working_days"] == 1
    assert rep_data["available_hours"] == 7.5
    assert rep_data["ticket_count"] == 1
    assert rep_data["rows"][0]["dim1_label"] == "Finanzas"
    assert rep_data["rows"][0]["dim2_label"] == "Alta"
    assert rep_data["pivot"] is not None
    assert rep_data["pivot"]["rows"][0]["cells"]["Alta"] == 1

    # Templates CRUD
    tpl_create = client.post(
        f"/api/v1/catalogs/{cat_id}/custom-reports/templates",
        headers=headers,
        json={
            "name": "Finanzas por Manager",
            "dimension_1": "manager",
            "dimension_2": "category",
            "metrics": ["total", "resolved", "sla_resolution_pct"],
            "filters": {"department": "Finanzas"},
        },
    )
    assert tpl_create.status_code == 201
    tpl_id = tpl_create.json()["id"]

    # Excel & PDF export of Custom Report
    xlsx_resp = client.post(
        f"/api/v1/catalogs/{cat_id}/custom-reports/export.xlsx",
        headers=headers,
        json={
            "title": "Finanzas x Prioridad",
            "dimension_1": "department",
            "dimension_2": "priority",
            "metrics": ["total", "resolved", "sla_resolution_pct"],
            "filters": {"date_from": "2026-12-09", "date_to": "2026-12-09"},
        },
    )
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content))
    assert "Reporte a Medida" in wb.sheetnames
    assert "Matriz Cruce 2D" in wb.sheetnames
    assert "Detalle Tickets (AD)" in wb.sheetnames

    pdf_resp = client.post(
        f"/api/v1/catalogs/{cat_id}/custom-reports/export.pdf",
        headers=headers,
        json={
            "title": "Finanzas x Prioridad",
            "dimension_1": "department",
            "dimension_2": "priority",
            "metrics": ["total", "resolved"],
            "filters": {"date_from": "2026-12-09", "date_to": "2026-12-09"},
        },
    )
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF-1.")

    # Schedule custom report with template + run now
    sched = client.post(
        f"/api/v1/catalogs/{cat_id}/scheduled-reports",
        headers=headers,
        json={
            "name": "Envío Semanal Finanzas",
            "frequency": "weekly",
            "export_format": "xlsx",
            "recipients": ["gerencia@mayszl.com"],
            "custom_template_id": tpl_id,
            "filters": {"date_from": "2026-12-09", "date_to": "2026-12-09"},
        },
    )
    assert sched.status_code == 201
    sched_id = sched.json()["id"]
    run_sched = client.post(
        f"/api/v1/catalogs/{cat_id}/scheduled-reports/{sched_id}/run",
        headers=headers,
    )
    assert run_sched.status_code == 200
    outbox = db.query(EmailOutbox).filter(EmailOutbox.template_code == "scheduled_custom_report").first()
    assert outbox is not None
    assert "Carlos Gerente" in outbox.body_text
