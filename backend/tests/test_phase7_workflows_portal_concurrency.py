"""Phase 7 tests: No-code Workflow Rule Engine, Self-Service Portal, and concurrent atomic numbering (INC/SOL/PRB/CHG)."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.models import (
    ChangeRequest,
    ConfigAuditLog,
    EmailOutbox,
    ProblemRecord,
    TicketComment,
    User,
)
from app.db.session import SessionLocal
from app.main import app
from app.services.numbering_service import next_atomic_number
from app.services.ticket_service import TicketService


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE cmdb_license_assignments, cmdb_licenses, cmdb_ci_relations, "
                "kb_articles, ticket_csat_responses, csat_survey_configs, ticket_templates, "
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
                "automation_rules, ticket_attachments, ticket_comments, tickets, ticket_sequences, "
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


def _bootstrap_phase7(client: TestClient) -> tuple[dict[str, str], str]:
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin_p7@empresa.local",
            "display_name": "Admin Fase 7",
            "password": "Password123!",
        },
    )
    assert boot.status_code == 201
    hdr = {"Authorization": f"Bearer {boot.json()['access_token']}"}
    cat_id = client.post(
        "/api/v1/setup-wizard/ensure-catalog",
        headers=hdr,
        json={"name": "Mesa Empresarial", "slug": "mesa-p7", "department_code": "TI"},
    ).json()["id"]
    client.post(f"/api/v1/setup-wizard/apply-itil-defaults?catalog_id={cat_id}", headers=hdr)
    return hdr, cat_id


def test_phase7_workflow_rules_conditions_actions_crud_and_portal_my_tickets(
    db: Session,
) -> None:
    client = TestClient(app)
    hdr, cat_id = _bootstrap_phase7(client)
    roles = {r["code"]: r["id"] for r in client.get("/api/v1/rbac/roles").json()}

    sec_eng = client.post(
        "/api/v1/rbac/users",
        headers=hdr,
        json={
            "upn": "soc_eng@empresa.local",
            "display_name": "Analista SOC",
            "password": "Password123!",
            "role_id": roles["technician"],
            "catalog_id": cat_id,
        },
    ).json()
    u1 = client.post(
        "/api/v1/rbac/users",
        headers=hdr,
        json={
            "upn": "portal1@empresa.local",
            "display_name": "Usuario Portal 1",
            "password": "Password123!",
            "role_id": roles["end_user"],
            "catalog_id": cat_id,
        },
    ).json()
    u2 = client.post(
        "/api/v1/rbac/users",
        headers=hdr,
        json={
            "upn": "portal2@empresa.local",
            "display_name": "Usuario Portal 2",
            "password": "Password123!",
            "role_id": roles["end_user"],
            "catalog_id": cat_id,
        },
    ).json()
    hdr_u1 = {
        "Authorization": f"Bearer {client.post('/api/v1/auth/login', json={'upn': u1['upn'], 'password': 'Password123!'}).json()['access_token']}"
    }
    hdr_u2 = {
        "Authorization": f"Bearer {client.post('/api/v1/auth/login', json={'upn': u2['upn'], 'password': 'Password123!'}).json()['access_token']}"
    }

    cat_sec = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        headers=hdr,
        json={"name": "Seguridad Informática", "default_ticket_type": "incidente", "default_priority_code": "alta"},
    ).json()
    grp_sec = client.post(
        f"/api/v1/catalogs/{cat_id}/groups",
        headers=hdr,
        json={"code": "soc_l2", "name": "Seguridad SOC L2", "support_level": "L2", "assignment_mode": "manual"},
    ).json()

    # 1) Create no-code workflow rule (IF category=Seguridad AND priority=alta -> THEN assign, status, notify, note, tags)
    wf_create = client.post(
        f"/api/v1/catalogs/{cat_id}/rules",
        headers=hdr,
        json={
            "name": "Alertas Seguridad Alta -> SOC",
            "trigger_event": "on_create",
            "sort_order": 10,
            "conditions": {
                "category_id": cat_sec["id"],
                "priority_code": "alta",
            },
            "actions": {
                "assign_to_group_id": grp_sec["id"],
                "assign_to_user_id": sec_eng["id"],
                "set_status": "en_progreso",
                "notify_emails": ["soc@empresa.local"],
                "notify_message": "Alerta SOC recibida en {ticket_number}",
                "add_internal_note": "Escalamiento automático SOC para {ticket_number}",
                "add_tags": ["soc", "seguridad"],
            },
        },
    )
    assert wf_create.status_code == 201, wf_create.text
    wf_id = wf_create.json()["id"]

    # Update & read workflow rules
    wf_patch = client.patch(
        f"/api/v1/catalogs/{cat_id}/rules/{wf_id}",
        headers=hdr,
        json={"description": "Enruta incidentes de seguridad de alta prioridad al SOC"},
    )
    assert wf_patch.status_code == 200
    assert len(client.get(f"/api/v1/catalogs/{cat_id}/rules", headers=hdr).json()) == 1

    # Trigger on_create workflow rule!
    t_sec = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr_u1,
        json={
            "ticket_type": "incidente",
            "title": "Correo de phishing detectado",
            "description": "Adjunto sospechoso en bandeja de finanzas",
            "category_id": cat_sec["id"],
            "priority_code": "alta",
        },
    ).json()
    assert t_sec["support_group_id"] == grp_sec["id"]
    assert t_sec["assignee_id"] == sec_eng["id"]
    assert t_sec["status_code"] == "en_progreso"
    assert "soc" in (t_sec["custom_fields"].get("tags") or [])

    emails = list(
        db.scalars(
            select(EmailOutbox).where(
                EmailOutbox.ticket_id == uuid.UUID(t_sec["id"]),
                EmailOutbox.template_code == "workflow_notification",
            )
        )
    )
    assert len(emails) == 1
    assert "soc@empresa.local" in emails[0].to_addresses

    notes = list(
        db.scalars(
            select(TicketComment).where(
                TicketComment.ticket_id == uuid.UUID(t_sec["id"]),
                TicketComment.is_internal.is_(True),
            )
        )
    )
    assert len(notes) == 1
    assert t_sec["ticket_number"] in notes[0].body

    # 2) on_update workflow rule triggered during triage
    client.post(
        f"/api/v1/catalogs/{cat_id}/rules",
        headers=hdr,
        json={
            "name": "Prioridad Crítica en Triage -> Notificar Gerencia",
            "trigger_event": "on_update",
            "sort_order": 20,
            "conditions": {"priority_code": "critica"},
            "actions": {
                "notify_emails": ["gerencia_ti@empresa.local"],
                "add_tags": ["comite_crisis"],
            },
        },
    )
    t_normal = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr_u1,
        json={"ticket_type": "incidente", "title": "Lentitud general", "description": "Red lenta"},
    ).json()
    triaged = client.patch(
        f"/api/v1/tickets/{t_normal['id']}/triage",
        headers=hdr,
        json={"priority_code": "critica"},
    ).json()
    assert "comite_crisis" in (triaged["custom_fields"].get("tags") or [])

    # 3) Self-service portal: "Mis tickets" strictly isolated per requester
    client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr_u2,
        json={"ticket_type": "solicitud", "title": "Solicitud mouse", "description": "Mouse ergonómico"},
    )
    u1_my = client.get(f"/api/v1/catalogs/{cat_id}/portal/my-tickets", headers=hdr_u1).json()
    u2_my = client.get(f"/api/v1/catalogs/{cat_id}/portal/my-tickets", headers=hdr_u2).json()
    assert len(u1_my) == 2
    assert len(u2_my) == 1
    assert all(t["requester_id"] == u1["id"] for t in u1_my)
    assert u1_my[0]["progress_stage"] >= 1
    assert u2_my[0]["requester_id"] == u2["id"]

    # Config audit log captured workflow rule CRUD
    audits = list(
        db.scalars(select(ConfigAuditLog).where(ConfigAuditLog.section == "workflow_rules"))
    )
    assert len(audits) == 3


def test_phase7_concurrent_atomic_numbering_inc_sol_prb_chg(db: Session) -> None:
    """Proves zero collisions under 8-way simultaneous creation for INC, SOL, PRB, and CHG (starting from empty sequences)."""
    client = TestClient(app)
    hdr, cat_id_str = _bootstrap_phase7(client)
    cat_id = uuid.UUID(cat_id_str)
    requester_id = db.scalar(select(User.id).where(User.upn == "admin_p7@empresa.local"))
    assert requester_id is not None

    workers = 8

    def _create_inc(idx: int) -> str:
        s = SessionLocal()
        try:
            u = s.scalar(select(User).where(User.id == requester_id))
            t = TicketService(s).create_ticket(
                catalog_id=cat_id,
                ticket_type="incidente",
                title=f"Incidente concurrente {idx}",
                description="Prueba atomicidad INC",
                requester=u,
            )
            s.commit()
            return t.ticket_number
        finally:
            s.close()

    def _create_sol(idx: int) -> str:
        s = SessionLocal()
        try:
            u = s.scalar(select(User).where(User.id == requester_id))
            t = TicketService(s).create_ticket(
                catalog_id=cat_id,
                ticket_type="solicitud",
                title=f"Solicitud concurrente {idx}",
                description="Prueba atomicidad SOL",
                requester=u,
            )
            s.commit()
            return t.ticket_number
        finally:
            s.close()

    def _create_prb(idx: int) -> str:
        s = SessionLocal()
        try:
            num = next_atomic_number(s, cat_id, "problema")
            s.add(
                ProblemRecord(
                    catalog_id=cat_id,
                    problem_number=num,
                    title=f"Problema concurrente {idx}",
                    status="registrado",
                )
            )
            s.commit()
            return num
        finally:
            s.close()

    def _create_chg(idx: int) -> str:
        s = SessionLocal()
        try:
            num = next_atomic_number(s, cat_id, "cambio")
            s.add(
                ChangeRequest(
                    catalog_id=cat_id,
                    change_number=num,
                    title=f"Cambio concurrente {idx}",
                    change_type="normal",
                    implementation_plan="Plan concurrente",
                    rollback_plan="Rollback concurrente",
                    status="borrador",
                )
            )
            s.commit()
            return num
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        inc_nums = list(pool.map(_create_inc, range(workers)))
        sol_nums = list(pool.map(_create_sol, range(workers)))
        prb_nums = list(pool.map(_create_prb, range(workers)))
        chg_nums = list(pool.map(_create_chg, range(workers)))

    assert set(inc_nums) == {f"INC-{i:04d}" for i in range(1, workers + 1)}
    assert set(sol_nums) == {f"SOL-{i:04d}" for i in range(1, workers + 1)}
    assert set(prb_nums) == {f"PRB-{i:04d}" for i in range(1, workers + 1)}
    assert set(chg_nums) == {f"CHG-{i:04d}" for i in range(1, workers + 1)}
