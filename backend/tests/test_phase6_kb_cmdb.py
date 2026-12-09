"""Phase 6 tests: Knowledge Base (public/internal, auto-suggest, from-ticket) & CMDB (CI relations, impact, auto-link, licenses)."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.main import app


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


def _bootstrap_phase6(client: TestClient) -> tuple[dict[str, str], str]:
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin_p6@empresa.local",
            "display_name": "Admin Fase 6",
            "password": "Password123!",
        },
    )
    assert boot.status_code == 201
    hdr = {"Authorization": f"Bearer {boot.json()['access_token']}"}
    cat_id = client.post(
        "/api/v1/setup-wizard/ensure-catalog",
        headers=hdr,
        json={"name": "Operaciones TI", "slug": "ops-p6", "department_code": "TI"},
    ).json()["id"]
    client.post(f"/api/v1/setup-wizard/apply-itil-defaults?catalog_id={cat_id}", headers=hdr)
    return hdr, cat_id


def test_phase6_kb_visibility_search_suggestions_and_create_from_resolved_ticket(
    db: Session,
) -> None:
    client = TestClient(app)
    hdr, cat_id = _bootstrap_phase6(client)
    roles = {r["code"]: r["id"] for r in client.get("/api/v1/rbac/roles").json()}

    end_user = client.post(
        "/api/v1/rbac/users",
        headers=hdr,
        json={
            "upn": "portal_user@empresa.local",
            "display_name": "Usuario Portal",
            "password": "Password123!",
            "role_id": roles["end_user"],
            "catalog_id": cat_id,
        },
    ).json()
    hdr_user = {
        "Authorization": f"Bearer {client.post('/api/v1/auth/login', json={'upn': end_user['upn'], 'password': 'Password123!'}).json()['access_token']}"
    }

    cat_vpn = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        headers=hdr,
        json={"name": "VPN y Redes", "default_ticket_type": "incidente", "default_priority_code": "media"},
    ).json()

    # Create 1 public article & 1 internal article
    art_pub = client.post(
        f"/api/v1/catalogs/{cat_id}/kb/articles",
        headers=hdr,
        json={
            "title": "Cómo reconectar el cliente VPN FortiClient",
            "summary": "Pasos rápidos para resolver desconexión de VPN",
            "content": "1. Cierra FortiClient. 2. Reconecta WiFi. 3. Inicia sesión con MFA.",
            "category_name": "Redes",
            "ticket_category_id": cat_vpn["id"],
            "tags": ["vpn", "forticlient"],
            "visibility": "public",
        },
    ).json()
    art_int = client.post(
        f"/api/v1/catalogs/{cat_id}/kb/articles",
        headers=hdr,
        json={
            "title": "Runbook interno reinicio firewall VPN",
            "summary": "Solo ingeniería de redes",
            "content": "Ejecutar `diag sys kill` en nodo primario de FortiGate.",
            "category_name": "Redes",
            "ticket_category_id": cat_vpn["id"],
            "tags": ["vpn", "firewall"],
            "visibility": "internal",
        },
    ).json()
    assert art_pub["article_number"] == "KB-0001"
    assert art_int["article_number"] == "KB-0002"

    # End user sees ONLY public article; direct GET on internal returns 403
    user_list = client.get(f"/api/v1/catalogs/{cat_id}/kb/articles", headers=hdr_user).json()
    assert len(user_list) == 1
    assert user_list[0]["id"] == art_pub["id"]
    assert client.get(f"/api/v1/kb/articles/{art_int['id']}", headers=hdr_user).status_code == 403

    # Admin/agent sees both
    admin_list = client.get(f"/api/v1/catalogs/{cat_id}/kb/articles", headers=hdr).json()
    assert len(admin_list) == 2

    # Auto-suggest while creating ticket
    user_sug = client.get(
        f"/api/v1/catalogs/{cat_id}/kb/suggest?q=Fallo+cliente+VPN+FortiClient&category_id={cat_vpn['id']}",
        headers=hdr_user,
    ).json()
    assert len(user_sug) == 1
    assert user_sug[0]["article_number"] == "KB-0001"

    admin_sug = client.get(
        f"/api/v1/catalogs/{cat_id}/kb/suggest?q=VPN+FortiClient&category_id={cat_vpn['id']}",
        headers=hdr,
    ).json()
    assert len(admin_sug) == 2
    assert admin_sug[0]["article_number"] == "KB-0001"

    # Create KB article directly from a resolved ticket
    t = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr_user,
        json={
            "ticket_type": "incidente",
            "title": "Impresora piso 3 sin conexión",
            "description": "No imprime documentos desde contabilidad",
            "category_id": cat_vpn["id"],
        },
    ).json()

    # Rejected while ticket is still open
    assert (
        client.post(f"/api/v1/tickets/{t['id']}/create-kb-article", headers=hdr, json={}).status_code
        == 422
    )

    # Resolve ticket -> generate KB article!
    client.post(f"/api/v1/tickets/{t['id']}/transition", headers=hdr, json={"status_code": "en_progreso"})
    client.post(
        f"/api/v1/tickets/{t['id']}/transition",
        headers=hdr,
        json={
            "status_code": "resuelto",
            "root_cause": "IP fija desconfigurada tras corte eléctrico",
            "solution": "Se reasignó IP 10.10.30.15 y se reinició cola de impresión",
        },
    )
    from_t = client.post(
        f"/api/v1/tickets/{t['id']}/create-kb-article",
        headers=hdr,
        json={"visibility": "public"},
    )
    assert from_t.status_code == 201, from_t.text
    kb_from_t = from_t.json()
    assert kb_from_t["article_number"] == "KB-0003"
    assert kb_from_t["source_ticket_id"] == t["id"]
    assert "IP 10.10.30.15" in kb_from_t["content"]

    # Mark helpful
    hlp = client.post(f"/api/v1/kb/articles/{kb_from_t['id']}/helpful", headers=hdr_user)
    assert hlp.status_code == 200
    assert hlp.json()["helpful_count"] == 1


def test_phase6_cmdb_ci_relations_service_impact_change_history_auto_link_and_licenses(
    db: Session,
) -> None:
    client = TestClient(app)
    hdr, cat_id = _bootstrap_phase6(client)
    roles = {r["code"]: r["id"] for r in client.get("/api/v1/rbac/roles").json()}

    end_user = client.post(
        "/api/v1/rbac/users",
        headers=hdr,
        json={
            "upn": "ejecutivo@empresa.local",
            "display_name": "Ejecutivo CMDB",
            "password": "Password123!",
            "role_id": roles["end_user"],
            "catalog_id": cat_id,
        },
    ).json()
    hdr_user = {
        "Authorization": f"Bearer {client.post('/api/v1/auth/login', json={'upn': end_user['upn'], 'password': 'Password123!'}).json()['access_token']}"
    }

    # Create 4 CIs: Business Service -> App Server -> DB Server, plus User Laptop
    svc_erp = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/assets",
        headers=hdr,
        json={
            "asset_tag": "SVC-ERP",
            "name": "Servicio ERP Corporativo",
            "asset_type_code": "servicio",
            "criticality": "critica",
            "is_business_service": True,
        },
    ).json()
    app_erp = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/assets",
        headers=hdr,
        json={
            "asset_tag": "APP-ERP-01",
            "name": "Servidor Aplicaciones ERP",
            "asset_type_code": "servidor",
            "criticality": "alta",
        },
    ).json()
    db_erp = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/assets",
        headers=hdr,
        json={
            "asset_tag": "DB-ERP-01",
            "name": "Base de Datos Oracle ERP",
            "asset_type_code": "servidor",
            "criticality": "critica",
        },
    ).json()
    laptop = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/assets",
        headers=hdr,
        json={
            "asset_tag": "LAP-EJEC-01",
            "name": "Laptop Dell Ejecutivo",
            "asset_type_code": "equipo",
            "owner_user_id": end_user["id"],
        },
    ).json()

    # 1) CI Dependencies: SVC-ERP depende_de APP-ERP-01 depende_de DB-ERP-01
    assert (
        client.post(
            f"/api/v1/cmdb/assets/{svc_erp['id']}/relations",
            headers=hdr,
            json={"target_asset_id": app_erp["id"], "relation_type": "depende_de"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/cmdb/assets/{app_erp['id']}/relations",
            headers=hdr,
            json={"target_asset_id": db_erp["id"], "relation_type": "depende_de"},
        ).status_code
        == 201
    )

    # 2) Transitive Service Impact Analysis from DB-ERP-01 -> impacts APP-ERP-01 (depth 1) & SVC-ERP (depth 2)
    impact = client.get(f"/api/v1/cmdb/assets/{db_erp['id']}/impact", headers=hdr).json()
    assert impact["total_impacted_cis"] == 2
    assert impact["total_impacted_services"] == 1
    assert impact["impacted_services"][0]["asset_tag"] == "SVC-ERP"
    assert impact["impacted_services"][0]["depth"] == 2

    # 3) Change History per CI
    chg = client.post(
        f"/api/v1/catalogs/{cat_id}/changes",
        headers=hdr,
        json={
            "title": "Parche trimestral Oracle DB-ERP-01",
            "change_type": "normal",
            "implementation_plan": "Aplicar PSU",
            "rollback_plan": "Rollback RMAN",
            "asset_ids": [db_erp["id"]],
        },
    ).json()
    assert chg["change_number"] == "CHG-0001"

    # 4) Automatic Ticket-CI linking (by asset_tag mention AND by requester ownership)
    t_mention = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr,
        json={
            "ticket_type": "incidente",
            "title": "Alta latencia detectada en DB-ERP-01",
            "description": "Consultas lentas en tablas de facturación",
        },
    ).json()
    t_owner = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr_user,
        json={
            "ticket_type": "incidente",
            "title": "Batería se descarga muy rápido",
            "description": "Mi equipo dura menos de una hora",
        },
    ).json()

    t_mention_detail = client.get(f"/api/v1/tickets/{t_mention['id']}", headers=hdr).json()
    assert any(a["asset_tag"] == "DB-ERP-01" for a in t_mention_detail["linked_assets"])

    t_owner_detail = client.get(f"/api/v1/tickets/{t_owner['id']}", headers=hdr).json()
    assert any(a["asset_tag"] == "LAP-EJEC-01" for a in t_owner_detail["linked_assets"])

    # Full CI detail shows both change_history and auto-linked tickets!
    db_detail = client.get(f"/api/v1/cmdb/assets/{db_erp['id']}", headers=hdr).json()
    assert len(db_detail["change_history"]) == 1
    assert db_detail["change_history"][0]["change_number"] == "CHG-0001"
    assert len(db_detail["linked_tickets"]) == 1
    assert db_detail["linked_tickets"][0]["id"] == t_mention["id"]

    # 5) Software Licenses & Seat Tracking tied to CMDB
    exp_soon = (datetime.now(timezone.utc) + timedelta(days=15)).isoformat()
    lic = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/licenses",
        headers=hdr,
        json={
            "name": "Oracle Database Enterprise",
            "vendor": "Oracle",
            "total_seats": 2,
            "expires_at": exp_soon,
            "linked_asset_id": db_erp["id"],
        },
    ).json()
    assert lic["status"] == "por_vencer"
    assert lic["available_seats"] == 2

    a1 = client.post(
        f"/api/v1/cmdb/licenses/{lic['id']}/assign",
        headers=hdr,
        json={"user_id": end_user["id"], "notes": "Usuario DBA"},
    ).json()
    assert a1["used_seats"] == 1
    assert a1["available_seats"] == 1

    a2 = client.post(
        f"/api/v1/cmdb/licenses/{lic['id']}/assign",
        headers=hdr,
        json={"asset_id": laptop["id"], "notes": "Instalación local"},
    ).json()
    assert a2["used_seats"] == 2
    assert a2["available_seats"] == 0

    # Exceeding seat limit -> 409 Conflict
    over = client.post(
        f"/api/v1/cmdb/licenses/{lic['id']}/assign",
        headers=hdr,
        json={"asset_id": db_erp["id"]},
    )
    assert over.status_code == 409

    # Release seat 1 -> available_seats returns to 1
    first_assign_id = a2["assignments"][0]["id"]
    rel = client.delete(
        f"/api/v1/cmdb/licenses/{lic['id']}/assignments/{first_assign_id}",
        headers=hdr,
    ).json()
    assert rel["used_seats"] == 1
    assert rel["available_seats"] == 1
