import io
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.models import CatalogSchedule, Ticket, User
from app.db.session import SessionLocal
from app.main import app
from app.services.catalog_service import CatalogService
from app.services.parameterization_service import ParameterizationService
from app.services.rbac_service import RbacService
from app.services.schedule_calculator import compute_working_seconds
from app.services.ticket_service import TicketService, compute_sla_flag


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE ticket_attachments, ticket_comments, tickets, ticket_sequences, "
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


def _setup_catalog_and_users(db):
    client = TestClient(app)
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@empresa.com",
            "display_name": "Admin",
            "password": "AdminPassword123!",
        },
    ).json()
    admin_headers = {"Authorization": f"Bearer {boot['access_token']}"}

    cat = client.post(
        "/api/v1/catalogs",
        json={"slug": "ti-mesa", "name": "Mesa TI", "department_code": "TI"},
    ).json()
    cat_id = uuid.UUID(cat["id"])

    param = ParameterizationService(db)
    param.upsert_schedule(
        cat_id,
        timezone="UTC",
        weekly_hours={
            "mon": {"enabled": True, "start": "08:00", "end": "17:00"},
            "tue": {"enabled": True, "start": "08:00", "end": "17:00"},
            "wed": {"enabled": True, "start": "08:00", "end": "17:00"},
            "thu": {"enabled": True, "start": "08:00", "end": "17:00"},
            "fri": {"enabled": True, "start": "08:00", "end": "17:00"},
            "sat": {"enabled": False, "start": "09:00", "end": "13:00"},
            "sun": {"enabled": False, "start": "09:00", "end": "13:00"},
        },
        holidays=[{"date": "2026-12-25", "name": "Navidad"}],
    )
    param.apply_recommended_statuses(cat_id)
    param.apply_recommended_priorities(cat_id)

    rbac = RbacService(db)
    roles = {r.code: r for r in rbac.seed_system_roles()}

    manager = User(
        username="jefe",
        upn="jefe@empresa.com",
        display_name="Jefe Area",
        auth_source="local",
    )
    db.add(manager)
    db.flush()

    requester = User(
        username="usuario1",
        upn="usuario1@empresa.com",
        display_name="Usuario Final",
        department="Finanzas",
        location="Piso 3",
        ip_phone="3010",
        manager_user_id=manager.id,
        auth_source="local",
    )
    tech = User(
        username="tech1",
        upn="tech1@empresa.com",
        display_name="Ingeniero TI",
        auth_source="local",
    )
    db.add_all([requester, tech])
    db.flush()

    rbac.assign_user_role(user_id=requester.id, role_id=roles["end_user"].id, catalog_id=cat_id)
    rbac.assign_user_role(user_id=tech.id, role_id=roles["technician"].id, catalog_id=cat_id)
    db.commit()

    return client, admin_headers, cat_id, requester, tech, manager


def test_working_hours_calculator_skips_holidays_and_off_hours(db):
    cat = CatalogService(db).create_catalog(
        slug="calc", name="Calc", department_code="CALC"
    )
    sched = CatalogSchedule(
        catalog_id=cat.id,
        timezone="UTC",
        weekly_hours={
            "thu": {"enabled": True, "start": "08:00", "end": "17:00"},
            "fri": {"enabled": True, "start": "08:00", "end": "17:00"},
        },
        holidays=[{"date": "2026-12-25", "name": "Navidad"}],
    )
    # 2026-12-24 is Thursday (working 16:00-17:00 = 1h), 2026-12-25 is Friday (holiday = 0h)
    start = datetime(2026, 12, 24, 16, 0, tzinfo=timezone.utc)
    end = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
    assert compute_working_seconds(start, end, sched) == 3600


def test_inc_sol_numbering_client_context_and_sla_flags(db):
    client, admin_headers, cat_id, requester, tech, manager = _setup_catalog_and_users(db)

    # Client context detection
    ctx = client.get(
        "/api/v1/client-context",
        headers={**admin_headers, "X-Forwarded-For": "10.20.30.40", "X-Device-Name": "LAP-FIN-09"},
    )
    assert ctx.status_code == 200
    assert ctx.json()["client_ip"] == "10.20.30.40"
    assert ctx.json()["device_name"] == "LAP-FIN-09"

    # INC-0001 and SOL-0001 numbering
    svc = TicketService(db)
    t_inc = svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="incidente",
        title="Sin red en laptop",
        description="No conecta al Wi-Fi",
        requester=requester,
        priority_code="alta",
        client_ip="10.20.30.40",
        device_name="LAP-FIN-09",
    )
    t_sol = svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="solicitud",
        title="Acceso a ERP",
        description="Alta de usuario en ERP",
        requester=requester,
        priority_code="media",
    )
    db.commit()

    assert t_inc.ticket_number == "INC-0001"
    assert t_sol.ticket_number == "SOL-0001"
    assert t_inc.approver_id == manager.id

    # SLA Flag transitions: green -> yellow -> orange -> red
    t_inc.sla_target_minutes = 100
    t_inc.sla_elapsed_working_seconds = 10 * 60
    assert compute_sla_flag(t_inc)["flag"] == "green"
    t_inc.sla_elapsed_working_seconds = 55 * 60
    assert compute_sla_flag(t_inc)["flag"] == "yellow"
    t_inc.sla_elapsed_working_seconds = 80 * 60
    assert compute_sla_flag(t_inc)["flag"] == "orange"
    t_inc.sla_elapsed_working_seconds = 105 * 60
    assert compute_sla_flag(t_inc)["flag"] == "red"


def test_full_lifecycle_timing_tech_close_block_and_media_attachment(db):
    client, admin_headers, cat_id, requester, tech, _ = _setup_catalog_and_users(db)
    svc = TicketService(db)

    t0 = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)  # Monday 09:00 UTC
    ticket = svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="incidente",
        title="Monitor parpadea",
        description="Evidencia adjunta",
        requester=requester,
        now=t0,
    )

    # 1) Assigned at 09:30 -> 1800s time_to_assign
    t1 = datetime(2026, 12, 7, 9, 30, tzinfo=timezone.utc)
    svc.assign_ticket(ticket, assignee_id=tech.id, actor=tech, now=t1)
    assert ticket.status_code == "en_progreso"
    assert ticket.time_to_assign_seconds == 1800

    # 2) Moved to espera_usuario at 10:30 -> 3600s active_handling
    t2 = datetime(2026, 12, 7, 10, 30, tzinfo=timezone.utc)
    svc.transition_status(ticket, target_status_code="espera_usuario", actor=tech, now=t2)
    assert ticket.active_handling_seconds == 3600
    sla_before_pause = ticket.sla_elapsed_working_seconds

    # 3) Moved to resuelto at 12:30 -> 7200s wait_user, SLA clock was PAUSED
    t3 = datetime(2026, 12, 7, 12, 30, tzinfo=timezone.utc)
    svc.transition_status(ticket, target_status_code="resuelto", actor=tech, now=t3)
    assert ticket.wait_user_seconds == 7200
    assert ticket.sla_elapsed_working_seconds == sla_before_pause
    db.commit()

    # 4) Technician tries to close directly -> 403 Forbidden
    close_attempt = client.post(
        f"/api/v1/tickets/{ticket.id}/transition",
        headers=admin_headers,
        json={"status_code": "cerrado"},
    )
    assert close_attempt.status_code == 403

    # 5) End-user clicks "No Resuelto" -> returns to en_progreso + notifies engineer
    t4 = datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc)
    svc.end_user_resolution_action(
        ticket, actor=requester, action="reject_not_resolved", comment_body="Sigue fallando", now=t4
    )
    assert ticket.status_code == "en_progreso"

    # 6) Technician resolves again, end-user approves & closes
    t5 = datetime(2026, 12, 7, 13, 30, tzinfo=timezone.utc)
    svc.transition_status(ticket, target_status_code="resuelto", actor=tech, now=t5)
    t6 = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)
    svc.end_user_resolution_action(ticket, actor=requester, action="approve_close", now=t6)
    assert ticket.status_code == "cerrado"
    assert ticket.closed_at == t6
    db.commit()

    # 7) Upload video attachment stored in PG17 Large Objects
    att_resp = client.post(
        f"/api/v1/tickets/{ticket.id}/attachments",
        headers=admin_headers,
        files={"file": ("falla.mp4", io.BytesIO(b"video-bytes-123"), "video/mp4")},
    )
    assert att_resp.status_code == 201
    detail = client.get(f"/api/v1/tickets/{ticket.id}", headers=admin_headers).json()
    assert len(detail["attachments"]) == 1
    assert len(detail["timeline"]) >= 7

    # 8) Cancelado excludes from stats
    t_cancel = svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="solicitud",
        title="Duplicado",
        description="Cancelar",
        requester=requester,
    )
    svc.transition_status(t_cancel, target_status_code="cancelado", actor=tech)
    assert t_cancel.excluded_from_stats is True


def test_parameterizable_required_triage_fields(db):
    client, admin_headers, cat_id, requester, tech, _ = _setup_catalog_and_users(db)

    # Parameterize required fields during Service Delivery triage
    r_cfg = client.put(
        f"/api/v1/catalogs/{cat_id}/triage-rules",
        headers=admin_headers,
        json={"required_on_triage": ["category_id", "assignee_id", "impacto_negocio"]},
    )
    assert r_cfg.status_code == 200

    cat_item = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        json={"name": "Redes"},
    ).json()

    t = TicketService(db).create_ticket(
        catalog_id=cat_id,
        ticket_type="incidente",
        title="Sin internet",
        description="Falla general",
        requester=requester,
    )
    db.commit()

    # Transition without category_id/assignee_id/custom field is blocked (422)
    bad = client.post(
        f"/api/v1/tickets/{t.id}/transition",
        headers=admin_headers,
        json={"status_code": "en_progreso"},
    )
    assert bad.status_code == 422
    assert set(bad.json()["detail"]["missing_fields"]) == {
        "category_id",
        "assignee_id",
        "impacto_negocio",
    }

    # Complete triage fields -> transition succeeds
    client.patch(
        f"/api/v1/tickets/{t.id}/triage",
        headers=admin_headers,
        json={
            "category_id": cat_item["id"],
            "priority_code": "alta",
            "assignee_id": str(tech.id),
            "custom_fields": {"impacto_negocio": "Alto"},
        },
    )
    ok = client.post(
        f"/api/v1/tickets/{t.id}/transition",
        headers=admin_headers,
        json={"status_code": "en_progreso"},
    )
    assert ok.status_code == 200
    assert ok.json()["status_code"] == "en_progreso"
