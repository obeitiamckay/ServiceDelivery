import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.db.models import EmailOutbox, InAppNotification, User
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
                "TRUNCATE TABLE ticket_escalation_logs, escalation_rules, "
                "ticket_transition_logs, config_audit_logs, "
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


def _bootstrap_phase2_env(client: TestClient):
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

    cat_id = client.post(
        "/api/v1/setup-wizard/ensure-catalog",
        headers=admin_hdr,
        json={"name": "Mesa TI", "slug": "mesa-ti", "department_code": "TI"},
    ).json()["id"]

    client.post(f"/api/v1/setup-wizard/apply-itil-defaults?catalog_id={cat_id}", headers=admin_hdr)

    # Clear default policies so we define deterministic test policies
    for p in client.get(f"/api/v1/catalogs/{cat_id}/sla-policies", headers=admin_hdr).json():
        client.delete(f"/api/v1/catalogs/{cat_id}/sla-policies/{p['id']}", headers=admin_hdr)

    # Set Mon-Fri 08:00-17:00 UTC schedule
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
    return cat_id, admin_hdr


def test_phase2_multi_policy_sla_priority_vip_service_location_and_dual_clocks(db):
    client = TestClient(app)
    cat_id, admin_hdr = _bootstrap_phase2_env(client)
    roles = {r["code"]: r["id"] for r in client.get("/api/v1/rbac/roles").json()}

    # Create category + catalog service item
    cat_net = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        headers=admin_hdr,
        json={"name": "Conectividad", "default_ticket_type": "incidente", "default_priority_code": "media"},
    ).json()
    svc_vpn = client.post(
        f"/api/v1/catalogs/{cat_id}/items",
        headers=admin_hdr,
        json={"name": "Soporte VPN", "category_id": cat_net["id"], "default_priority_code": "media"},
    ).json()

    # Create 4 SLA policies with explicit apply_order precedence
    # 1) VIP 24x7 (order 10)
    client.post(
        f"/api/v1/catalogs/{cat_id}/sla-policies",
        headers=admin_hdr,
        json={
            "name": "SLA VIP 24x7",
            "calendar_mode": "24x7",
            "apply_order": 10,
            "warning_threshold_pct": 70,
            "match_conditions": {"vip_only": True},
            "targets_by_priority": {
                "critica": {"response_minutes": 5, "resolution_minutes": 30},
                "media": {"response_minutes": 10, "resolution_minutes": 60},
            },
        },
    )
    # 2) Service-specific (order 20)
    client.post(
        f"/api/v1/catalogs/{cat_id}/sla-policies",
        headers=admin_hdr,
        json={
            "name": "SLA Servicio VPN",
            "calendar_mode": "business_hours",
            "apply_order": 20,
            "warning_threshold_pct": 75,
            "match_conditions": {"service_item_ids": [svc_vpn["id"]]},
            "targets_by_priority": {"media": {"response_minutes": 20, "resolution_minutes": 120}},
        },
    )
    # 3) Site/Location specific (order 30)
    client.post(
        f"/api/v1/catalogs/{cat_id}/sla-policies",
        headers=admin_hdr,
        json={
            "name": "SLA Sitio Zona Libre",
            "calendar_mode": "business_hours",
            "apply_order": 30,
            "warning_threshold_pct": 75,
            "match_conditions": {"locations": ["Zona Libre"]},
            "targets_by_priority": {"media": {"response_minutes": 30, "resolution_minutes": 180}},
        },
    )
    # 4) Default fallback (order 100)
    client.post(
        f"/api/v1/catalogs/{cat_id}/sla-policies",
        headers=admin_hdr,
        json={
            "name": "SLA Estándar",
            "calendar_mode": "business_hours",
            "is_default": True,
            "apply_order": 100,
            "warning_threshold_pct": 80,
            "match_conditions": {},
            "targets_by_priority": {"media": {"response_minutes": 60, "resolution_minutes": 480}},
        },
    )

    # Create users: VIP in Zona Libre, Regular in Zona Libre, Regular in Sede Remota, Technician
    for upn, name, loc, is_vip, role_code in [
        ("vip@acme.local", "Director VIP", "Zona Libre", True, "end_user"),
        ("zl@acme.local", "Analista ZL", "Zona Libre", False, "end_user"),
        ("remoto@acme.local", "Usuario Remoto", "Chiriquí", False, "end_user"),
        ("agente@acme.local", "Agente N1", "Panamá", False, "technician"),
    ]:
        r = client.post(
            "/api/v1/rbac/users",
            headers=admin_hdr,
            json={
                "upn": upn,
                "display_name": name,
                "password": "UserPass123!",
                "location": loc,
                "is_vip": is_vip,
                "role_id": roles[role_code],
                "catalog_id": cat_id,
            },
        )
        assert r.status_code == 201

    def _login(upn: str) -> dict[str, str]:
        tok = client.post("/api/v1/auth/login", json={"upn": upn, "password": "UserPass123!"}).json()[
            "access_token"
        ]
        return {"Authorization": f"Bearer {tok}"}

    vip_hdr = _login("vip@acme.local")
    zl_hdr = _login("zl@acme.local")
    remoto_hdr = _login("remoto@acme.local")
    agente_hdr = _login("agente@acme.local")

    # VIP in Zona Libre -> VIP policy (order 10) beats Location policy (order 30)
    t_vip = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=vip_hdr,
        json={
            "ticket_type": "incidente",
            "title": "Correo caído en Presidencia",
            "description": "No entran correos.",
            "priority_code": "critica",
        },
    ).json()
    assert t_vip["sla_policy_name"] == "SLA VIP 24x7"
    assert t_vip["sla_calendar_mode"] == "24x7"
    assert t_vip["sla_response_target_minutes"] == 5
    assert t_vip["sla_status"]["resolution"]["target_minutes"] == 30

    # Regular user requesting VPN service -> Service policy (order 20)
    t_svc = client.post(
        f"/api/v1/catalog-items/{svc_vpn['id']}/request",
        headers=remoto_hdr,
        json={"description": "Necesito soporte en cliente VPN"},
    ).json()
    t_svc_detail = client.get(f"/api/v1/tickets/{t_svc['id']}", headers=admin_hdr).json()
    assert t_svc_detail["sla_policy_name"] == "SLA Servicio VPN"
    assert t_svc_detail["sla_response_target_minutes"] == 20
    assert t_svc_detail["sla_status"]["resolution"]["target_minutes"] == 120

    # Regular user in Zona Libre -> Location policy (order 30)
    t_zl = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=zl_hdr,
        json={"ticket_type": "incidente", "title": "Impresora atascada", "description": "Piso 2"},
    ).json()
    assert t_zl["sla_policy_name"] == "SLA Sitio Zona Libre"
    assert t_zl["sla_response_target_minutes"] == 30
    assert t_zl["sla_status"]["resolution"]["target_minutes"] == 180

    # Regular user in Chiriquí -> Default policy (order 100)
    t_def = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=remoto_hdr,
        json={"ticket_type": "incidente", "title": "Mouse fallando", "description": "Botón izq"},
    ).json()
    assert t_def["sla_policy_name"] == "SLA Estándar"
    assert t_def["sla_response_target_minutes"] == 60
    assert t_def["sla_status"]["resolution"]["target_minutes"] == 480

    # Agent posts public comment on t_def -> freezes Response SLA as 'met' while Resolution keeps running
    c_res = client.post(
        f"/api/v1/tickets/{t_def['id']}/comments",
        headers=agente_hdr,
        json={"body": "Hola, ya estamos revisando tu caso.", "is_internal": False},
    )
    assert c_res.status_code == 201
    after_resp = client.get(f"/api/v1/tickets/{t_def['id']}", headers=agente_hdr).json()
    assert after_resp["first_response_at"] is not None
    assert after_resp["sla_status"]["response"]["status"] == "met"
    assert after_resp["sla_status"]["resolution"]["status"] == "in_progress"


def test_phase2_24x7_vs_business_hours_response_breach_and_l1_l2_l3_escalations(db):
    client = TestClient(app)
    cat_id, admin_hdr = _bootstrap_phase2_env(client)
    roles = {r["code"]: r["id"] for r in client.get("/api/v1/rbac/roles").json()}

    # Create VIP user, regular user, supervisor
    for upn, name, is_vip, role_code in [
        ("vip2@acme.local", "CEO VIP", True, "end_user"),
        ("std2@acme.local", "Usuario Normal", False, "end_user"),
        ("sup2@acme.local", "Supervisor TI", False, "supervisor"),
    ]:
        client.post(
            "/api/v1/rbac/users",
            headers=admin_hdr,
            json={
                "upn": upn,
                "display_name": name,
                "password": "UserPass123!",
                "is_vip": is_vip,
                "role_id": roles[role_code],
                "catalog_id": cat_id,
            },
        )

    # Policies: VIP 24x7 (10m resp / 60m resol, warning 70%) + Standard business_hours (60m resp / 120m resol)
    client.post(
        f"/api/v1/catalogs/{cat_id}/sla-policies",
        headers=admin_hdr,
        json={
            "name": "VIP 24x7",
            "calendar_mode": "24x7",
            "apply_order": 10,
            "warning_threshold_pct": 70,
            "match_conditions": {"vip_only": True},
            "targets_by_priority": {"critica": {"response_minutes": 10, "resolution_minutes": 60}},
        },
    )
    client.post(
        f"/api/v1/catalogs/{cat_id}/sla-policies",
        headers=admin_hdr,
        json={
            "name": "Estándar Laboral",
            "calendar_mode": "business_hours",
            "is_default": True,
            "apply_order": 100,
            "warning_threshold_pct": 75,
            "targets_by_priority": {"critica": {"response_minutes": 10, "resolution_minutes": 60}},
        },
    )

    groups = client.get(f"/api/v1/catalogs/{cat_id}/groups", headers=admin_hdr).json()
    l2_group = next(g for g in groups if g["support_level"] == "L2")
    sup_user = db.scalar(select(User).where(User.upn == "sup2@acme.local"))
    vip_user = db.scalar(select(User).where(User.upn == "vip2@acme.local"))
    std_user = db.scalar(select(User).where(User.upn == "std2@acme.local"))
    assert sup_user and vip_user and std_user

    # Configure functional (L1->L2 on response breach) + hierarchical (supervisor on resolution breach) + time_in_status
    client.post(
        f"/api/v1/catalogs/{cat_id}/escalation-rules",
        headers=admin_hdr,
        json={
            "name": "Escalar a L2 si vence respuesta",
            "trigger_type": "sla_response_breach",
            "match_support_levels": ["L1"],
            "escalation_type": "functional",
            "target_group_id": l2_group["id"],
            "target_support_level": "L2",
        },
    )
    client.post(
        f"/api/v1/catalogs/{cat_id}/escalation-rules",
        headers=admin_hdr,
        json={
            "name": "Escalar a supervisor si vence resolución",
            "trigger_type": "sla_resolution_breach",
            "escalation_type": "hierarchical",
            "target_supervisor_id": str(sup_user.id),
            "target_support_level": "L3",
        },
    )
    client.post(
        f"/api/v1/catalogs/{cat_id}/escalation-rules",
        headers=admin_hdr,
        json={
            "name": "Tiempo excesivo en Nuevo (>20m)",
            "trigger_type": "time_in_status",
            "trigger_status_code": "nuevo",
            "trigger_minutes": 20,
            "escalation_type": "hierarchical",
            "target_supervisor_id": str(sup_user.id),
        },
    )

    # Create both tickets on a past Saturday 22:00 UTC (outside business hours!)
    sat_22 = datetime(2026, 1, 10, 22, 0, tzinfo=timezone.utc)
    svc = TicketService(db)
    t_vip = svc.create_ticket(
        catalog_id=uuid.UUID(cat_id),
        ticket_type="incidente",
        title="Caída ERP en fin de semana",
        description="VIP 24x7",
        requester=vip_user,
        priority_code="critica",
        now=sat_22,
    )
    t_std = svc.create_ticket(
        catalog_id=uuid.UUID(cat_id),
        ticket_type="incidente",
        title="Consulta fin de semana",
        description="Horario laboral",
        requester=std_user,
        priority_code="critica",
        now=sat_22,
    )
    db.commit()

    # T + 8 min (Saturday 22:08 UTC): VIP 24x7 reaches 80% of 10m response SLA -> WARNING (threshold 70%)
    SlaEngine(db).evaluate_all(now=sat_22 + timedelta(minutes=8))
    db.commit()
    vip_warns = list(
        db.scalars(
            select(InAppNotification).where(
                InAppNotification.ticket_id == t_vip.id,
                InAppNotification.alert_type == "sla_response_warning",
            )
        )
    )
    std_any = list(
        db.scalars(select(InAppNotification).where(InAppNotification.ticket_id == t_std.id))
    )
    assert len(vip_warns) == 1
    assert len(std_any) == 0  # Business-hours ticket has 0s elapsed on Saturday!

    # T + 12 min (Saturday 22:12 UTC): VIP response SLA breaches -> functional escalation L1 -> L2!
    SlaEngine(db).evaluate_all(now=sat_22 + timedelta(minutes=12))
    db.commit()
    db.refresh(t_vip)
    assert t_vip.sla_response_breached is True
    assert t_vip.support_level == "L2"
    assert str(t_vip.support_group_id) == l2_group["id"]
    assert t_vip.escalation_count == 1

    # T + 65 min (Saturday 23:05 UTC): VIP resolution SLA breaches + time_in_status (>20m in nuevo) fire!
    SlaEngine(db).evaluate_all(now=sat_22 + timedelta(minutes=65))
    db.commit()
    db.refresh(t_vip)
    assert t_vip.sla_resolution_breached is True
    assert t_vip.escalation_count == 3  # functional L2 + hierarchical breach + time_in_status

    sup_emails = list(
        db.scalars(
            select(EmailOutbox).where(
                EmailOutbox.ticket_id == t_vip.id,
                EmailOutbox.template_code == "ticket_escalated",
            )
        )
    )
    assert len(sup_emails) >= 2

    # Manual escalation L2 -> L3 via API
    man_res = client.post(
        f"/api/v1/tickets/{t_vip.id}/escalate",
        headers=admin_hdr,
        json={
            "escalation_type": "functional",
            "target_support_level": "L3",
            "reason": "Requiere intervención de arquitectura de base de datos",
        },
    )
    assert man_res.status_code == 200
    assert man_res.json()["support_level"] == "L3"
    assert man_res.json()["escalation_count"] == 4

    esc_logs = client.get(f"/api/v1/tickets/{t_vip.id}/escalations", headers=admin_hdr).json()
    assert len(esc_logs) == 4
    assert esc_logs[-1]["trigger_source"] == "manual"
    assert esc_logs[-1]["to_level"] == "L3"


def test_manual_sla_override_on_ticket_and_permissions(db):
    client = TestClient(app)
    cat_id, admin_hdr = _bootstrap_phase2_env(client)
    roles = {r["code"]: r["id"] for r in client.get("/api/v1/rbac/roles").json()}

    # Create end user & agent
    for upn, name, role_code in [
        ("final@acme.local", "Usuario Final", "usuario_final"),
        ("agente_sla@acme.local", "Agente SLA", "agente"),
    ]:
        r = client.post(
            "/api/v1/rbac/users",
            headers=admin_hdr,
            json={
                "upn": upn,
                "display_name": name,
                "password": "UserPass123!",
                "role_id": roles[role_code],
                "catalog_id": cat_id,
            },
        )
        assert r.status_code == 201

    def _login(upn: str) -> dict[str, str]:
        tok = client.post("/api/v1/auth/login", json={"upn": upn, "password": "UserPass123!"}).json()[
            "access_token"
        ]
        return {"Authorization": f"Bearer {tok}"}

    final_hdr = _login("final@acme.local")
    agent_hdr = _login("agente_sla@acme.local")

    # Seed default policies (SLA Estándar + SLA Crítico 24x7)
    pols = client.post(
        f"/api/v1/catalogs/{cat_id}/sla-policies/apply-defaults", headers=admin_hdr
    ).json()
    crit_pol = next(p for p in pols if p["calendar_mode"] == "24x7")

    ticket = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=final_hdr,
        json={
            "ticket_type": "incidente",
            "title": "Servidor facturación lento",
            "description": "Afecta a bodega central",
            "priority_code": "alta",
        },
    ).json()

    # 1) End user CANNOT change SLA manually
    forbid = client.patch(
        f"/api/v1/tickets/{ticket['id']}/sla",
        headers=final_hdr,
        json={"sla_target_minutes": 30},
    )
    assert forbid.status_code == 403

    # 2) Agent applies SLA Crítico 24x7 + custom resolution override + reason
    upd = client.patch(
        f"/api/v1/tickets/{ticket['id']}/sla",
        headers=agent_hdr,
        json={
            "sla_policy_id": crit_pol["id"],
            "sla_response_target_minutes": 15,
            "sla_target_minutes": 90,
            "sla_calendar_mode": "24x7",
            "sla_warning_pct": 80,
            "reason": "Impacto directo a facturación de cierre",
        },
    )
    assert upd.status_code == 200
    body = upd.json()
    assert body["sla_policy_id"] == crit_pol["id"]
    assert body["sla_policy_name"] == crit_pol["name"]
    assert body["sla_calendar_mode"] == "24x7"
    assert body["sla_warning_pct"] == 80
    assert body["sla_response_target_minutes"] == 15
    assert body["sla_flag"]["target_minutes"] == 90

    # 3) Verify audit event appears in ticket timeline
    detail = client.get(f"/api/v1/tickets/{ticket['id']}", headers=agent_hdr).json()
    sla_events = [e for e in detail["timeline"] if e["event_type"] == "ticket.sla_updated"]
    assert len(sla_events) == 1
    assert "Impacto directo a facturación de cierre" in sla_events[0]["detail"]
    assert "90 min" in sla_events[0]["detail"]

