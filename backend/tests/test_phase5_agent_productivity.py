"""Phase 5 tests: Parent/child/merge, subtasks + resolve block, worklog, private notes, canned, templates & CSAT analytics."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.models import ConfigAuditLog
from app.db.session import SessionLocal
from app.main import app


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE ticket_csat_responses, csat_survey_configs, ticket_templates, "
                "canned_responses, ticket_worklogs, ticket_tasks, ticket_relations, "
                "change_asset_links, change_ticket_links, change_approvals, "
                "change_requests, change_windows, change_type_configs, "
                "problem_ticket_links, problem_records, "
                "assignment_rules, ticket_escalation_logs, escalation_rules, "
                "ticket_transition_logs, config_audit_logs, "
                "support_group_members, support_groups, sla_policies, "
                "status_transitions, onboarding_wizard_state, email_templates, "
                "email_channels, email_outbox, in_app_notifications, "
                "ticket_approvals, service_catalog_items, priority_matrix, "
                "asset_ticket_links, cmdb_assets, cmdb_asset_types, "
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


def _bootstrap_phase5(client: TestClient) -> tuple[dict[str, str], str]:
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin_p5@empresa.local",
            "display_name": "Admin Fase 5",
            "password": "Password123!",
        },
    )
    assert boot.status_code == 201
    hdr = {"Authorization": f"Bearer {boot.json()['access_token']}"}
    cat_id = client.post(
        "/api/v1/setup-wizard/ensure-catalog",
        headers=hdr,
        json={"name": "Mesa Servicios", "slug": "mesa-p5", "department_code": "TI"},
    ).json()["id"]
    client.post(f"/api/v1/setup-wizard/apply-itil-defaults?catalog_id={cat_id}", headers=hdr)
    return hdr, cat_id


def test_phase5_parent_child_relations_merge_tasks_block_and_worklog(db: Session) -> None:
    client = TestClient(app)
    hdr, cat_id = _bootstrap_phase5(client)
    roles = {r["code"]: r["id"] for r in client.get("/api/v1/rbac/roles").json()}

    tech = client.post(
        "/api/v1/rbac/users",
        headers=hdr,
        json={
            "upn": "tech_p5@empresa.local",
            "display_name": "Agente Tiempo",
            "password": "Password123!",
            "role_id": roles["technician"],
            "catalog_id": cat_id,
        },
    ).json()
    tok_tech = client.post(
        "/api/v1/auth/login",
        json={"upn": "tech_p5@empresa.local", "password": "Password123!"},
    ).json()["access_token"]
    hdr_tech = {"Authorization": f"Bearer {tok_tech}"}

    # Create 3 tickets: parent, child, duplicate
    t_parent = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr,
        json={"ticket_type": "incidente", "title": "Caída correo corporativo", "description": "Falla global"},
    ).json()
    t_child = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr,
        json={"ticket_type": "incidente", "title": "Sin correo sucursal norte", "description": "Afectado por principal"},
    ).json()
    t_dup = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr,
        json={"ticket_type": "incidente", "title": "Correo caído (duplicado)", "description": "Mismo reporte"},
    ).json()

    # 1) Parent / Child + Cycle prevention + Related link
    p_res = client.patch(
        f"/api/v1/tickets/{t_child['id']}/parent",
        headers=hdr,
        json={"parent_ticket_id": t_parent["id"]},
    )
    assert p_res.status_code == 200
    assert p_res.json()["parent"]["id"] == t_parent["id"]

    # Cycle must be rejected
    cyc = client.patch(
        f"/api/v1/tickets/{t_parent['id']}/parent",
        headers=hdr,
        json={"parent_ticket_id": t_child["id"]},
    )
    assert cyc.status_code == 422

    # Related ticket link
    rel_res = client.post(
        f"/api/v1/tickets/{t_parent['id']}/relations",
        headers=hdr,
        json={"target_ticket_id": t_child["id"], "relation_type": "related"},
    )
    assert rel_res.status_code == 201
    assert len(rel_res.json()["children"]) == 1
    assert len(rel_res.json()["relations"]) == 1

    # 2) Duplicate Merge
    merge_res = client.post(
        f"/api/v1/tickets/{t_dup['id']}/merge",
        headers=hdr,
        json={"target_ticket_id": t_parent["id"], "reason": "Mismo incidente reportado dos veces"},
    )
    assert merge_res.status_code == 200, merge_res.text
    merged = merge_res.json()
    assert merged["status_code"] == "cerrado"
    assert merged["merged_into_ticket_id"] == t_parent["id"]
    assert merged["excluded_from_stats"] is True

    # 3) Tasks + configurable block on resolve
    cfg_upd = client.put(
        f"/api/v1/catalogs/{cat_id}/productivity-config",
        headers=hdr,
        json={"block_resolve_with_open_tasks": True},
    )
    assert cfg_upd.status_code == 200
    assert cfg_upd.json()["block_resolve_with_open_tasks"] is True

    tk1 = client.post(
        f"/api/v1/tickets/{t_parent['id']}/tasks",
        headers=hdr,
        json={"title": "Reiniciar servicio SMTP", "assignee_id": tech["id"]},
    ).json()
    tk2 = client.post(
        f"/api/v1/tickets/{t_parent['id']}/tasks",
        headers=hdr,
        json={"title": "Verificar colas de salida", "assignee_id": tech["id"]},
    ).json()

    client.post(
        f"/api/v1/tickets/{t_parent['id']}/transition",
        headers=hdr,
        json={"status_code": "en_progreso"},
    )
    # Try resolving with open tasks -> MUST BE BLOCKED (422)!
    blocked = client.post(
        f"/api/v1/tickets/{t_parent['id']}/transition",
        headers=hdr,
        json={
            "status_code": "resuelto",
            "root_cause": "Disco de colas lleno",
            "solution": "Se liberó espacio y se reinició servicio",
        },
    )
    assert blocked.status_code == 422
    assert "tarea" in blocked.json()["detail"].lower()

    # Complete both tasks -> resolution succeeds!
    client.patch(
        f"/api/v1/tickets/{t_parent['id']}/tasks/{tk1['id']}",
        headers=hdr_tech,
        json={"status": "completada"},
    )
    client.patch(
        f"/api/v1/tickets/{t_parent['id']}/tasks/{tk2['id']}",
        headers=hdr_tech,
        json={"status": "completada"},
    )
    resolved = client.post(
        f"/api/v1/tickets/{t_parent['id']}/transition",
        headers=hdr,
        json={
            "status_code": "resuelto",
            "root_cause": "Disco de colas lleno",
            "solution": "Se liberó espacio y se reinició servicio",
        },
    )
    assert resolved.status_code == 200
    assert resolved.json()["status_code"] == "resuelto"

    # 4) Worklogs by 2 agents + total per ticket
    wl1 = client.post(
        f"/api/v1/tickets/{t_parent['id']}/worklogs",
        headers=hdr,
        json={"minutes_spent": 45, "description": "Diagnóstico de logs de correo", "is_billable": True},
    )
    assert wl1.status_code == 201
    wl2 = client.post(
        f"/api/v1/tickets/{t_parent['id']}/worklogs",
        headers=hdr_tech,
        json={"minutes_spent": 30, "description": "Limpieza de cola y pruebas", "is_billable": False},
    )
    assert wl2.status_code == 201
    wl_data = wl2.json()
    assert wl_data["total_minutes"] == 75
    assert len(wl_data["by_agent"]) == 2

    detail = client.get(f"/api/v1/tickets/{t_parent['id']}", headers=hdr).json()
    assert detail["worklog_total_minutes"] == 75


def test_phase5_private_notes_canned_templates_csat_and_analytics(db: Session) -> None:
    client = TestClient(app)
    hdr, cat_id = _bootstrap_phase5(client)
    roles = {r["code"]: r["id"] for r in client.get("/api/v1/rbac/roles").json()}

    end_user = client.post(
        "/api/v1/rbac/users",
        headers=hdr,
        json={
            "upn": "cliente_p5@empresa.local",
            "display_name": "Usuario Final CSAT",
            "password": "Password123!",
            "role_id": roles["end_user"],
            "catalog_id": cat_id,
        },
    ).json()
    tech = client.post(
        "/api/v1/rbac/users",
        headers=hdr,
        json={
            "upn": "agente_p5@empresa.local",
            "display_name": "Agente Estelar",
            "password": "Password123!",
            "role_id": roles["technician"],
            "catalog_id": cat_id,
        },
    ).json()
    hdr_user = {
        "Authorization": f"Bearer {client.post('/api/v1/auth/login', json={'upn': end_user['upn'], 'password': 'Password123!'}).json()['access_token']}"
    }
    hdr_tech = {
        "Authorization": f"Bearer {client.post('/api/v1/auth/login', json={'upn': tech['upn'], 'password': 'Password123!'}).json()['access_token']}"
    }

    # 1) Administrable Canned Response & Ticket Template
    canned = client.post(
        f"/api/v1/catalogs/{cat_id}/canned-responses",
        headers=hdr,
        json={
            "title": "Guía reinicio VPN",
            "shortcut": "/vpn",
            "body": "Por favor cierra FortiClient, reconecta tu WiFi e intenta de nuevo.",
            "is_internal_default": False,
        },
    )
    assert canned.status_code == 201
    assert len(client.get(f"/api/v1/catalogs/{cat_id}/canned-responses", headers=hdr_tech).json()) == 1

    tpl = client.post(
        f"/api/v1/catalogs/{cat_id}/ticket-templates",
        headers=hdr,
        json={
            "name": "Onboarding Nuevo Colaborador",
            "ticket_type": "solicitud",
            "default_title": "Alta de accesos nuevo colaborador",
            "default_description": "Preparar cuenta AD, correo y equipo asignado.",
            "default_priority_code": "media",
            "default_tasks": [
                {"title": "Crear usuario en Active Directory"},
                {"title": "Asignar licencia Microsoft 365"},
            ],
        },
    ).json()

    # Create ticket from template as end user -> preset subtasks auto-created!
    t_res = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets/from-template/{tpl['id']}",
        headers=hdr_user,
        json={},
    )
    assert t_res.status_code == 201, t_res.text
    ticket = t_res.json()
    assert ticket["title"] == "Alta de accesos nuevo colaborador"
    tasks = client.get(f"/api/v1/tickets/{ticket['id']}/tasks", headers=hdr_tech).json()
    assert len(tasks) == 2

    # 2) Private internal notes strictly separated from public replies
    assert (
        client.post(
            f"/api/v1/tickets/{ticket['id']}/comments",
            headers=hdr_tech,
            json={"body": "Estamos revisando tu solicitud.", "is_internal": False},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/tickets/{ticket['id']}/comments",
            headers=hdr_tech,
            json={"body": "Nota privada: validar licencia disponible en tenant.", "is_internal": True},
        ).status_code
        == 201
    )
    # End user cannot post internal note
    assert (
        client.post(
            f"/api/v1/tickets/{ticket['id']}/comments",
            headers=hdr_user,
            json={"body": "Intento interno", "is_internal": True},
        ).status_code
        == 403
    )
    # Tech sees both (2); end user sees ONLY public (1)!
    tech_view = client.get(f"/api/v1/tickets/{ticket['id']}", headers=hdr_tech).json()
    user_view = client.get(f"/api/v1/tickets/{ticket['id']}", headers=hdr_user).json()
    assert len(tech_view["comments"]) == 2
    assert len(user_view["comments"]) == 1
    assert user_view["comments"][0]["is_internal"] is False

    # 3) Configurable CSAT scale (1..10) + Analytics integration
    client.put(
        f"/api/v1/catalogs/{cat_id}/productivity-config",
        headers=hdr,
        json={"enabled": True, "scale_max": 10, "question_text": "¿Del 1 al 10 cómo calificas el servicio?"},
    )

    # CSAT rejected while open
    assert (
        client.post(
            f"/api/v1/tickets/{ticket['id']}/csat",
            headers=hdr_user,
            json={"score": 9},
        ).status_code
        == 422
    )

    # Assign & resolve ticket
    client.post(
        f"/api/v1/tickets/{ticket['id']}/assign",
        headers=hdr,
        json={"assignee_id": tech["id"]},
    )
    client.post(
        f"/api/v1/tickets/{ticket['id']}/transition",
        headers=hdr_tech,
        json={
            "status_code": "resuelto",
            "root_cause": "Solicitud estándar de alta",
            "solution": "Cuenta AD y licencia M365 aprovisionadas",
        },
    )

    # Out-of-bounds score rejected (scale_max=10 -> 11 fails via pydantic or handler)
    assert (
        client.post(
            f"/api/v1/tickets/{ticket['id']}/csat",
            headers=hdr_user,
            json={"score": 11},
        ).status_code
        == 422
    )

    # Valid CSAT submission
    csat_ok = client.post(
        f"/api/v1/tickets/{ticket['id']}/csat",
        headers=hdr_user,
        json={"score": 9, "comment": "Excelente y muy rápido"},
    )
    assert csat_ok.status_code == 201
    # Duplicate CSAT rejected
    assert (
        client.post(
            f"/api/v1/tickets/{ticket['id']}/csat",
            headers=hdr_user,
            json={"score": 8},
        ).status_code
        == 409
    )

    # Verify Analytics includes CSAT results!
    analytics = client.get(f"/api/v1/catalogs/{cat_id}/analytics", headers=hdr).json()
    assert analytics["csat"]["scale_max"] == 10
    assert analytics["csat"]["responses_count"] == 1
    assert analytics["csat"]["avg_score"] == 9.0
    assert analytics["csat"]["satisfaction_pct"] == 100.0
    assert analytics["csat"]["distribution"]["9"] == 1
    assert analytics["summary"]["csat_avg"] == 9.0

    # Config audit log captured canned_response, ticket_template & csat_survey_config
    audits = list(
        db.scalars(select(ConfigAuditLog).where(ConfigAuditLog.section == "productivity"))
    )
    assert len(audits) == 3
