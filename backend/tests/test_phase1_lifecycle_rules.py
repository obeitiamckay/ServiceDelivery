from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.db.models import InAppNotification, Ticket, User
from app.db.session import SessionLocal
from app.main import app
from app.services.sla_engine import SlaEngine
from app.services.ticket_service import TicketService


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE ticket_transition_logs, config_audit_logs, "
                "support_group_members, support_groups, sla_policies, "
                "status_transitions, onboarding_wizard_state, email_templates, "
                "email_channels, email_outbox, in_app_notifications, "
                "ticket_approvals, service_catalog_items, priority_matrix, "
                "ticket_attachments, ticket_comments, tickets, ticket_sequences, "
                "user_catalog_roles, ad_group_role_mappings, ad_domains, "
                "wizard_progress, dynamic_fields, ticket_categories, "
                "ticket_priorities, ticket_statuses, catalog_schedules, "
                "lifecycle_audit_events, media_objects, service_catalogs, "
                "users, roles, system_settings RESTART IDENTITY CASCADE"
            )
        )
        session.commit()
        yield session
    finally:
        session.rollback()
        session.close()


def _setup_itil_env(client: TestClient) -> tuple[str, dict[str, str], dict[str, str], dict[str, str]]:
    """Bootstraps admin, ITIL catalog/transitions, a technician, and an end_user."""
    admin_res = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@acme.local",
            "display_name": "Admin Global",
            "password": "AdminPassword123!",
        },
    )
    assert admin_res.status_code == 201
    admin_hdr = {"Authorization": f"Bearer {admin_res.json()['access_token']}"}

    cat = client.post(
        "/api/v1/setup-wizard/ensure-catalog",
        headers=admin_hdr,
        json={"name": "Soporte TI", "slug": "soporte-ti", "department_code": "TI"},
    ).json()
    cat_id = cat["id"]

    # Apply complete ITIL defaults (8 statuses incl. reabierto + 17 transitions + Mon-Fri 08:00-17:00 schedule)
    res_def = client.post(
        f"/api/v1/setup-wizard/apply-itil-defaults?catalog_id={cat_id}",
        headers=admin_hdr,
    )
    assert res_def.status_code == 200

    # Set deterministic UTC schedule Mon-Fri 08:00-17:00
    client.put(
        f"/api/v1/catalogs/{cat_id}/schedule",
        headers=admin_hdr,
        json={
            "timezone": "UTC",
            "weekly_hours": {
                "mon": {"enabled": True, "start": "08:00", "end": "17:00"},
                "tue": {"enabled": True, "start": "08:00", "end": "17:00"},
                "wed": {"enabled": True, "start": "08:00", "end": "17:00"},
                "thu": {"enabled": True, "start": "08:00", "end": "17:00"},
                "fri": {"enabled": True, "start": "08:00", "end": "17:00"},
                "sat": {"enabled": False, "start": "09:00", "end": "13:00"},
                "sun": {"enabled": False, "start": "09:00", "end": "13:00"},
            },
            "holidays": [],
        },
    )

    roles = {r["code"]: r["id"] for r in client.get("/api/v1/rbac/roles").json()}

    # Create technician
    tech_res = client.post(
        "/api/v1/rbac/users",
        headers=admin_hdr,
        json={
            "upn": "tech@acme.local",
            "display_name": "Técnico N1",
            "password": "TechPassword123!",
            "role_id": roles["technician"],
            "catalog_id": cat_id,
        },
    )
    assert tech_res.status_code == 201
    tech_login = client.post(
        "/api/v1/auth/login",
        json={"upn": "tech@acme.local", "password": "TechPassword123!"},
    ).json()
    tech_hdr = {"Authorization": f"Bearer {tech_login['access_token']}"}

    # Create end_user
    eu_res = client.post(
        "/api/v1/rbac/users",
        headers=admin_hdr,
        json={
            "upn": "usuario@acme.local",
            "display_name": "Usuario Final",
            "password": "UserPassword123!",
            "role_id": roles["end_user"],
            "catalog_id": cat_id,
        },
    )
    assert eu_res.status_code == 201
    eu_login = client.post(
        "/api/v1/auth/login",
        json={"upn": "usuario@acme.local", "password": "UserPassword123!"},
    ).json()
    eu_hdr = {"Authorization": f"Bearer {eu_login['access_token']}"}

    return cat_id, admin_hdr, tech_hdr, eu_hdr


def test_phase1_transition_graph_roles_required_fields_reopen_and_audit(db):
    client = TestClient(app)
    cat_id, admin_hdr, tech_hdr, eu_hdr = _setup_itil_env(client)

    # End user creates ticket -> starts in 'nuevo'
    created = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=eu_hdr,
        json={
            "ticket_type": "incidente",
            "title": "Falla en VPN corporativa",
            "description": "Error de autenticación al conectar desde casa.",
            "priority_code": "critica",
        },
    )
    assert created.status_code == 201
    tid = created.json()["id"]
    assert created.json()["status_code"] == "nuevo"

    # 1. Invalid transition blocked with clear Spanish message (nuevo -> resuelto is NOT allowed in ITIL graph)
    invalid_res = client.post(
        f"/api/v1/tickets/{tid}/transition",
        headers=tech_hdr,
        json={"status_code": "resuelto", "root_cause": "X", "solution": "Y"},
    )
    assert invalid_res.status_code == 422
    assert "Transición no permitida" in invalid_res.json()["detail"]

    # 2. Available transitions for technician from 'nuevo' should NOT include 'cancelado' (only admin/supervisor)
    avail_tech = client.get(f"/api/v1/tickets/{tid}/available-transitions", headers=tech_hdr).json()
    avail_targets = {t["to_status_code"] for t in avail_tech}
    assert "en_progreso" in avail_targets
    assert "espera_usuario" in avail_targets
    assert "cancelado" not in avail_targets

    # 3. Role restriction: technician trying 'nuevo -> cancelado' must get 403
    forbidden_cancel = client.post(
        f"/api/v1/tickets/{tid}/transition",
        headers=tech_hdr,
        json={"status_code": "cancelado", "cancel_reason": "Duplicado"},
    )
    assert forbidden_cancel.status_code == 403
    assert "rol" in forbidden_cancel.json()["detail"].lower()

    # 4. Valid transition nuevo -> en_progreso
    in_prog = client.post(
        f"/api/v1/tickets/{tid}/transition",
        headers=tech_hdr,
        json={"status_code": "en_progreso"},
    )
    assert in_prog.status_code == 200
    assert in_prog.json()["status_code"] == "en_progreso"

    # 5. Moving to espera_usuario without hold_reason & estimated_resume_at must fail with 422
    bad_hold = client.post(
        f"/api/v1/tickets/{tid}/transition",
        headers=tech_hdr,
        json={"status_code": "espera_usuario"},
    )
    assert bad_hold.status_code == 422
    assert set(bad_hold.json()["detail"]["missing_fields"]) == {"hold_reason", "estimated_resume_at"}

    # With hold_reason & estimated_resume_at -> succeeds and pauses SLA
    eta = (datetime.now(timezone.utc) + timedelta(hours=6)).isoformat()
    ok_hold = client.post(
        f"/api/v1/tickets/{tid}/transition",
        headers=tech_hdr,
        json={
            "status_code": "espera_usuario",
            "hold_reason": "Esperando captura de error del usuario",
            "estimated_resume_at": eta,
        },
    )
    assert ok_hold.status_code == 200
    assert ok_hold.json()["sla_flag"]["is_paused"] is True
    assert ok_hold.json()["hold_reason"] == "Esperando captura de error del usuario"

    # Resume back to en_progreso
    resumed = client.post(
        f"/api/v1/tickets/{tid}/transition",
        headers=tech_hdr,
        json={"status_code": "en_progreso"},
    )
    assert resumed.status_code == 200
    assert resumed.json()["sla_flag"]["is_paused"] is False

    # 6. Resolving without root_cause & solution must fail with 422
    bad_resolve = client.post(
        f"/api/v1/tickets/{tid}/transition",
        headers=tech_hdr,
        json={"status_code": "resuelto", "root_cause": "Solo causa sin solución"},
    )
    assert bad_resolve.status_code == 422
    assert bad_resolve.json()["detail"]["missing_fields"] == ["solution"]

    # Resolving WITH root_cause & solution succeeds
    ok_resolve = client.post(
        f"/api/v1/tickets/{tid}/transition",
        headers=tech_hdr,
        json={
            "status_code": "resuelto",
            "root_cause": "Certificado VPN expirado en perfil del cliente",
            "solution": "Se renovó el certificado y validó conexión exitosa",
        },
    )
    assert ok_resolve.status_code == 200
    assert ok_resolve.json()["root_cause"] == "Certificado VPN expirado en perfil del cliente"
    assert ok_resolve.json()["solution"] == "Se renovó el certificado y validó conexión exitosa"

    # 7. Reopening without reopen_reason must fail with 422
    bad_reopen = client.post(
        f"/api/v1/tickets/{tid}/transition",
        headers=admin_hdr,
        json={"status_code": "reabierto"},
    )
    assert bad_reopen.status_code == 422
    assert "reopen_reason" in bad_reopen.json()["detail"]["missing_fields"]

    # Reopening WITH reopen_reason -> explicit 'reabierto' + reopen_count == 1
    reopen1 = client.post(
        f"/api/v1/tickets/{tid}/transition",
        headers=admin_hdr,
        json={
            "status_code": "reabierto",
            "reopen_reason": "El usuario volvió a recibir error al reiniciar el equipo",
        },
    )
    assert reopen1.status_code == 200
    assert reopen1.json()["status_code"] == "reabierto"
    assert reopen1.json()["reopen_count"] == 1
    assert reopen1.json()["resolved_at"] is None

    # Resolve again and have end_user reject -> reopens via end_user action (reopen_count == 2)
    client.post(
        f"/api/v1/tickets/{tid}/transition",
        headers=tech_hdr,
        json={
            "status_code": "resuelto",
            "root_cause": "Servicio DNS en caché local",
            "solution": "Flush DNS y reinstalación del cliente VPN",
        },
    )
    eu_reject = client.post(
        f"/api/v1/tickets/{tid}/resolution-action",
        headers=eu_hdr,
        json={"action": "reject_not_resolved", "comment": "Sigue sin conectar desde Wi-Fi externo"},
    )
    assert eu_reject.status_code == 200
    assert eu_reject.json()["status_code"] == "reabierto"
    assert eu_reject.json()["reopen_count"] == 2
    assert eu_reject.json()["last_reopen_reason"] == "Sigue sin conectar desde Wi-Fi externo"

    # 8. Verify complete transition audit log (who, when, from -> to, captured fields)
    logs = client.get(f"/api/v1/tickets/{tid}/transitions-log", headers=admin_hdr).json()
    assert len(logs) == 7
    assert logs[0]["from_status_code"] == "nuevo"
    assert logs[0]["to_status_code"] == "en_progreso"
    assert logs[0]["actor_upn"] == "tech@acme.local"
    assert logs[1]["to_status_code"] == "espera_usuario"
    assert logs[1]["captured_fields"]["hold_reason"] == "Esperando captura de error del usuario"
    assert "estimated_resume_at" in logs[1]["captured_fields"]
    assert logs[2]["sla_was_paused"] is True
    assert logs[3]["to_status_code"] == "resuelto"
    assert logs[3]["captured_fields"]["root_cause"] == "Certificado VPN expirado en perfil del cliente"
    assert logs[4]["to_status_code"] == "reabierto"
    assert logs[4]["actor_upn"] == "admin@acme.local"
    assert logs[6]["to_status_code"] == "reabierto"
    assert logs[6]["actor_upn"] == "usuario@acme.local"

    # 9. Cancel requires cancel_reason (on a fresh ticket)
    t2 = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=eu_hdr,
        json={"ticket_type": "solicitud", "title": "Duplicado", "description": "Ticket duplicado"},
    ).json()
    bad_cancel = client.post(
        f"/api/v1/tickets/{t2['id']}/transition",
        headers=admin_hdr,
        json={"status_code": "cancelado"},
    )
    assert bad_cancel.status_code == 422
    assert bad_cancel.json()["detail"]["missing_fields"] == ["cancel_reason"]

    ok_cancel = client.post(
        f"/api/v1/tickets/{t2['id']}/transition",
        headers=admin_hdr,
        json={"status_code": "cancelado", "cancel_reason": "Ticket duplicado del INC-0001"},
    )
    assert ok_cancel.status_code == 200
    assert ok_cancel.json()["cancel_reason"] == "Ticket duplicado del INC-0001"
    assert ok_cancel.json()["excluded_from_stats"] is True


def test_phase1_real_sla_pause_in_wait_user_and_wait_vendor(db):
    client = TestClient(app)
    cat_id, admin_hdr, _, _ = _setup_itil_env(client)

    admin = db.scalar(select(User).where(User.upn == "admin@acme.local"))
    assert admin is not None
    svc = TicketService(db)

    # Monday 09:00 UTC — critical ticket (SLA = 120 min = 7200s)
    t0 = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
    ticket = svc.create_ticket(
        catalog_id=admin_hdr and __import__("uuid").UUID(cat_id),
        ticket_type="incidente",
        title="Servidor de correo lento",
        description="Demora de entrega > 10 minutos",
        requester=admin,
        priority_code="critica",
        now=t0,
    )
    # Move to en_progreso at 09:00
    svc.transition_status(ticket, target_status_code="en_progreso", actor=admin, now=t0)

    # Work for 1 hour (09:00 -> 10:00) -> 3600s SLA elapsed (50%)
    t1 = t0 + timedelta(hours=1)
    svc.transition_status(
        ticket,
        target_status_code="espera_usuario",
        actor=admin,
        now=t1,
        transition_fields={
            "hold_reason": "Esperando confirmación del remitente",
            "estimated_resume_at": t1 + timedelta(hours=4),
        },
    )
    assert ticket.sla_elapsed_working_seconds == 3600
    assert ticket.sla_paused_at == t1

    # Sit in espera_usuario for 4 working hours (10:00 -> 14:00)
    # Even though 1h + 4h = 5h > 2h critical SLA, SLA MUST remain paused (NO sla_red_100 breach!)
    t2 = t1 + timedelta(hours=4)
    db.commit()
    SlaEngine(db).evaluate_all(now=t2)
    db.commit()
    breaches = list(
        db.scalars(
            select(InAppNotification).where(
                InAppNotification.ticket_id == ticket.id,
                InAppNotification.alert_type.in_(["sla_orange_75", "sla_red_100"]),
            )
        )
    )
    assert len(breaches) == 0

    # Resume at 14:00 -> SLA elapsed MUST STILL be 3600s, while paused_total == 14400s
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket.id))
    assert ticket is not None
    svc.transition_status(ticket, target_status_code="en_progreso", actor=admin, now=t2)
    assert ticket.sla_elapsed_working_seconds == 3600
    assert ticket.sla_paused_total_seconds == 14400
    assert ticket.wait_user_seconds == 14400
    assert ticket.sla_paused_at is None

    # Now pause in espera_proveedor for 2 working hours (14:00 -> 16:00)
    svc.transition_status(
        ticket,
        target_status_code="espera_proveedor",
        actor=admin,
        now=t2,
        transition_fields={
            "hold_reason": "Escalado a fabricante ISP",
            "estimated_resume_at": t2 + timedelta(hours=2),
        },
    )
    t3 = t2 + timedelta(hours=2)
    svc.transition_status(ticket, target_status_code="en_progreso", actor=admin, now=t3)
    assert ticket.sla_elapsed_working_seconds == 3600  # still frozen!
    assert ticket.wait_vendor_seconds == 7200
    assert ticket.sla_paused_total_seconds == 14400 + 7200
