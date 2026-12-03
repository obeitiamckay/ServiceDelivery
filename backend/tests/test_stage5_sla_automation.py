import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.db.models import EmailOutbox, InAppNotification, User
from app.db.session import SessionLocal
from app.main import app
from app.services.parameterization_service import ParameterizationService
from app.services.rbac_service import RbacService
from app.services.sla_engine import SlaEngine
from app.services.ticket_service import TicketService


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE automation_rules, email_outbox, in_app_notifications, "
                "ticket_attachments, ticket_comments, tickets, ticket_sequences, "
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


def _setup_env(db):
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

    cat = client.post(
        "/api/v1/catalogs",
        json={"slug": "ti", "name": "TI", "department_code": "TI"},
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
        },
        holidays=[],
    )
    param.apply_recommended_statuses(cat_id)
    param.apply_recommended_priorities(cat_id)

    rbac = RbacService(db)
    roles = {r.code: r for r in rbac.seed_system_roles()}

    sup = User(
        username="sup",
        upn="supervisor@empresa.com",
        email="supervisor@empresa.com",
        display_name="Supervisor SD",
        auth_source="local",
    )
    req = User(
        username="user1",
        upn="user1@empresa.com",
        email="user1@empresa.com",
        display_name="Usuario 1",
        auth_source="local",
    )
    tech = User(
        username="tech1",
        upn="tech1@empresa.com",
        email="tech1@empresa.com",
        display_name="Ingeniero 1",
        auth_source="local",
    )
    db.add_all([sup, req, tech])
    db.flush()
    rbac.assign_user_role(user_id=sup.id, role_id=roles["supervisor"].id, catalog_id=cat_id)
    rbac.assign_user_role(user_id=tech.id, role_id=roles["technician"].id, catalog_id=cat_id)
    rbac.assign_user_role(user_id=req.id, role_id=roles["end_user"].id, catalog_id=cat_id)
    db.commit()
    return client, headers, cat_id, req, tech


def test_3h_user_wait_and_8h_vendor_wait_working_hours_only(db):
    client, headers, cat_id, req, tech = _setup_env(db)
    svc = TicketService(db)

    # Monday 15:00 UTC (only 2 working hours left until 17:00)
    t0 = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
    t_user = svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="incidente",
        title="Esperando usuario",
        description="Detalle",
        requester=req,
        now=t0,
    )
    svc.transition_status(t_user, target_status_code="espera_usuario", actor=tech, now=t0)
    db.commit()

    engine = SlaEngine(db)
    # At 23:00 UTC (8 calendar hours later, but only 2 working hours!), NO 3h trigger!
    res_offhours = engine.evaluate_all(now=datetime(2026, 12, 7, 23, 0, tzinfo=timezone.utc))
    assert res_offhours["followups_triggered"] == 0

    # Tuesday 09:05 UTC (2h Mon + 1h05m Tue = 3h05m working hours!) -> 3h Pop-Up + Email!
    res_3h = engine.evaluate_all(now=datetime(2026, 12, 8, 9, 5, tzinfo=timezone.utc))
    assert res_3h["followups_triggered"] == 1
    db.commit()

    # Re-evaluating in same wait cycle does NOT duplicate
    res_dup = engine.evaluate_all(now=datetime(2026, 12, 8, 9, 30, tzinfo=timezone.utc))
    assert res_dup["followups_triggered"] == 0

    # Verify Pop-Up via API & EmailOutbox
    unread = client.get("/api/v1/notifications/unread", headers=headers).json()
    assert len(unread) == 1
    assert "3.0h" in unread[0]["title"]
    emails = list(db.scalars(select(EmailOutbox)))
    assert len(emails) == 1
    assert "supervisor@empresa.com" in emails[0].to_addresses

    # 8h vendor wait test
    t_vendor = svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="incidente",
        title="Esperando proveedor",
        description="Detalle",
        requester=req,
        now=datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc),
    )
    svc.transition_status(
        t_vendor,
        target_status_code="espera_proveedor",
        actor=tech,
        now=datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc),
    )
    db.commit()
    res_8h = engine.evaluate_all(now=datetime(2026, 12, 7, 16, 10, tzinfo=timezone.utc))
    assert res_8h["followups_triggered"] == 1


def test_48h_auto_close_sla_escalation_and_automation_rules(db):
    client, headers, cat_id, req, tech = _setup_env(db)

    # Create on_create automation rule: if title contains 'servidor' -> critica + assign tech
    rule_resp = client.post(
        f"/api/v1/catalogs/{cat_id}/rules",
        headers=headers,
        json={
            "name": "Escalar Servidores",
            "trigger_event": "on_create",
            "conditions": {"title_contains": "servidor"},
            "actions": {"set_priority": "critica", "assign_to_user_id": str(tech.id)},
        },
    )
    assert rule_resp.status_code == 201

    created = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=headers,
        json={
            "ticket_type": "incidente",
            "title": "Caída de servidor principal",
            "description": "No responde",
        },
    ).json()
    assert created["priority_code"] == "critica"
    assert created["assignee_id"] == str(tech.id)
    assert created["status_code"] == "en_progreso"

    # Simulate SLA crossing 100% -> Red Pop-Up + Email to supervisor
    engine = SlaEngine(db)
    t_future = datetime.now(timezone.utc) + timedelta(days=3)
    res_esc = engine.evaluate_all(now=t_future)
    assert res_esc["sla_escalations"] >= 1

    # Simulate Resuelto -> 48h auto-close
    svc = TicketService(db)
    from app.db.models import Ticket

    t_res = svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="solicitud",
        title="Auto cierre",
        description="Prueba 48h",
        requester=req,
        now=datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
    )
    svc.transition_status(
        t_res,
        target_status_code="resuelto",
        actor=tech,
        now=datetime(2026, 12, 1, 11, 0, tzinfo=timezone.utc),
    )
    db.commit()

    res_close = engine.evaluate_all(now=datetime(2026, 12, 3, 11, 5, tzinfo=timezone.utc))
    assert res_close["auto_closed"] == 1
    db.refresh(t_res)
    assert t_res.status_code == "cerrado"
