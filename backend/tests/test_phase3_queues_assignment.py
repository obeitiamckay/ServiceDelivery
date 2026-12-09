"""Phase 3 tests: Queues, Round-Robin / Least-Loaded auto-assignment, and business rules."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.models import ConfigAuditLog, User
from app.db.session import SessionLocal
from app.main import app


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE assignment_rules, ticket_escalation_logs, escalation_rules, "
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


def _bootstrap_admin_and_catalog(client: TestClient) -> tuple[dict[str, str], str]:
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin_p3@empresa.local",
            "display_name": "Admin Fase 3",
            "password": "Password123!",
        },
    )
    assert boot.status_code == 201
    token = boot.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    cat_res = client.post(
        "/api/v1/setup-wizard/ensure-catalog",
        headers=headers,
        json={"name": "Mesa TI", "slug": "mesa-ti", "department_code": "TI"},
    )
    assert cat_res.status_code == 200
    cat_id = cat_res.json()["id"]

    itil_res = client.post(
        f"/api/v1/setup-wizard/apply-itil-defaults?catalog_id={cat_id}",
        headers=headers,
    )
    assert itil_res.status_code == 200
    return headers, cat_id


def _create_user(
    client: TestClient,
    headers: dict[str, str],
    *,
    upn: str,
    display_name: str,
    role_id: str,
    catalog_id: str,
    location: str | None = None,
    department: str | None = None,
    is_vip: bool = False,
) -> dict:
    res = client.post(
        "/api/v1/rbac/users",
        headers=headers,
        json={
            "upn": upn,
            "display_name": display_name,
            "password": "Password123!",
            "role_id": role_id,
            "catalog_id": catalog_id,
            "department": department,
            "is_vip": is_vip,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_phase3_round_robin_least_loaded_manual_and_queue_views(db: Session) -> None:
    client = TestClient(app)
    admin_hdr, cat_id = _bootstrap_admin_and_catalog(client)
    roles = client.get("/api/v1/rbac/roles").json()
    tech_role_id = next(r["id"] for r in roles if r["code"] == "technician")

    a1 = _create_user(
        client, admin_hdr, upn="ag1@empresa.local", display_name="Agente Uno",
        role_id=tech_role_id, catalog_id=cat_id,
    )
    a2 = _create_user(
        client, admin_hdr, upn="ag2@empresa.local", display_name="Agente Dos",
        role_id=tech_role_id, catalog_id=cat_id,
    )
    a3 = _create_user(
        client, admin_hdr, upn="ag3@empresa.local", display_name="Agente Tres",
        role_id=tech_role_id, catalog_id=cat_id,
    )

    # Create 3 queues with distinct assignment strategies
    g_rr = client.post(
        f"/api/v1/catalogs/{cat_id}/groups",
        headers=admin_hdr,
        json={
            "code": "cola_rr",
            "name": "Cola Round-Robin",
            "support_level": "L1",
            "assignment_mode": "round_robin",
        },
    ).json()
    g_ll = client.post(
        f"/api/v1/catalogs/{cat_id}/groups",
        headers=admin_hdr,
        json={
            "code": "cola_ll",
            "name": "Cola Menor Carga",
            "support_level": "L2",
            "assignment_mode": "least_loaded",
        },
    ).json()
    g_man = client.post(
        f"/api/v1/catalogs/{cat_id}/groups",
        headers=admin_hdr,
        json={
            "code": "cola_man",
            "name": "Cola Manual",
            "support_level": "L1",
            "assignment_mode": "manual",
        },
    ).json()

    # Add members in deterministic order
    assert (
        client.put(
            f"/api/v1/groups/{g_rr['id']}/members",
            headers=admin_hdr,
            json={
                "members": [
                    {"user_id": a1["id"], "is_lead": True},
                    {"user_id": a2["id"], "is_lead": False},
                    {"user_id": a3["id"], "is_lead": False},
                ]
            },
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/api/v1/groups/{g_ll['id']}/members",
            headers=admin_hdr,
            json={
                "members": [
                    {"user_id": a1["id"], "is_lead": False},
                    {"user_id": a2["id"], "is_lead": False},
                ]
            },
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/api/v1/groups/{g_man['id']}/members",
            headers=admin_hdr,
            json={"members": [{"user_id": a1["id"], "is_lead": False}]},
        ).status_code
        == 200
    )

    # 1) Round-Robin: 4 tickets must cycle strictly across all 3 members then back to the 1st
    rr_assignees: list[str] = []
    for i in range(4):
        res = client.post(
            f"/api/v1/catalogs/{cat_id}/tickets",
            headers=admin_hdr,
            json={
                "ticket_type": "incidente",
                "title": f"Incidente RR #{i + 1}",
                "description": "Prueba de rotación round-robin",
                "support_group_id": g_rr["id"],
            },
        )
        assert res.status_code == 201, res.text
        data = res.json()
        assert data["support_group_id"] == g_rr["id"]
        assert data["assignment_method"] == "round_robin"
        assert data["assignee_id"] is not None
        rr_assignees.append(data["assignee_id"])

    # First 3 are all distinct members, 4th wraps back to the 1st!
    assert len(set(rr_assignees[:3])) == 3
    assert rr_assignees[3] == rr_assignees[0]

    # 2) Least-Loaded: right now a1 (or whoever got 2 RR tickets) has 2 open tickets and another has 1.
    # Let's give a1 2 extra manually assigned tickets so a1 definitely has higher open load than a2.
    for j in range(2):
        extra = client.post(
            f"/api/v1/catalogs/{cat_id}/tickets",
            headers=admin_hdr,
            json={
                "ticket_type": "incidente",
                "title": f"Carga extra a1 #{j + 1}",
                "description": "Pre-carga para agente 1",
                "support_group_id": g_man["id"],
            },
        ).json()
        assert extra["assignee_id"] is None  # Manual queue does NOT auto-assign!
        assert extra["assignment_method"] == "manual"
        assign_res = client.post(
            f"/api/v1/tickets/{extra['id']}/assign",
            headers=admin_hdr,
            json={"assignee_id": a1["id"]},
        )
        assert assign_res.status_code == 200
        assert assign_res.json()["assignment_method"] == "manual"

    # Now create 2 tickets in Least-Loaded queue (members: a1, a2). Both must go to a2 (fewer open tickets)!
    ll_t1 = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=admin_hdr,
        json={
            "ticket_type": "incidente",
            "title": "Least loaded 1",
            "description": "Debe ir al agente menos cargado",
            "support_group_id": g_ll["id"],
        },
    ).json()
    ll_t2 = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=admin_hdr,
        json={
            "ticket_type": "incidente",
            "title": "Least loaded 2",
            "description": "Debe seguir equilibrando hacia a2",
            "support_group_id": g_ll["id"],
        },
    ).json()
    assert ll_t1["assignment_method"] == "least_loaded"
    assert ll_t1["assignee_id"] == a2["id"]
    assert ll_t2["assignment_method"] == "least_loaded"
    assert ll_t2["assignee_id"] == a2["id"]

    # 3) Manual queue stays unassigned, and explicit /auto-assign endpoint works on demand
    man_ticket = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=admin_hdr,
        json={
            "ticket_type": "solicitud",
            "title": "Ticket cola manual",
            "description": "Espera asignación manual o auto-asignación bajo demanda",
            "support_group_id": g_man["id"],
        },
    ).json()
    assert man_ticket["assignee_id"] is None

    auto_res = client.post(
        f"/api/v1/tickets/{man_ticket['id']}/auto-assign",
        headers=admin_hdr,
        json={"support_group_id": g_man["id"], "mode_override": "round_robin"},
    )
    assert auto_res.status_code == 200
    assert auto_res.json()["assignee_id"] == a1["id"]
    assert auto_res.json()["assignment_method"] == "round_robin"

    # Also create a ticket with no group to test 'unassigned' queue filter
    no_grp = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=admin_hdr,
        json={
            "ticket_type": "incidente",
            "title": "Ticket sin grupo",
            "description": "Sin cola asignada",
        },
    ).json()
    assert no_grp["support_group_id"] is None

    # 4) Queue summary & filtered list endpoints
    q_sum = client.get(f"/api/v1/catalogs/{cat_id}/queues", headers=admin_hdr).json()
    assert q_sum["unassigned_group_open_count"] == 1
    assert q_sum["total_open_count"] == 10
    rr_summary = next(q for q in q_sum["queues"] if q["id"] == g_rr["id"])
    assert rr_summary["open_count"] == 4
    assert rr_summary["unassigned_count"] == 0
    assert len(rr_summary["members"]) == 3

    rr_list = client.get(
        f"/api/v1/catalogs/{cat_id}/tickets?support_group_id={g_rr['id']}&only_open=true",
        headers=admin_hdr,
    ).json()
    assert len(rr_list) == 4
    assert all(t["support_group_id"] == g_rr["id"] for t in rr_list)

    unassigned_list = client.get(
        f"/api/v1/catalogs/{cat_id}/tickets?support_group_id=unassigned",
        headers=admin_hdr,
    ).json()
    assert len(unassigned_list) == 1
    assert unassigned_list[0]["id"] == no_grp["id"]


def test_phase3_business_assignment_rules_category_service_site_requester_and_simulator(
    db: Session,
) -> None:
    client = TestClient(app)
    admin_hdr, cat_id = _bootstrap_admin_and_catalog(client)
    roles = client.get("/api/v1/rbac/roles").json()
    tech_role_id = next(r["id"] for r in roles if r["code"] == "technician")
    end_role_id = next(r["id"] for r in roles if r["code"] == "end_user")

    ag_redes = _create_user(
        client, admin_hdr, upn="redes1@empresa.local", display_name="Ingeniero Redes",
        role_id=tech_role_id, catalog_id=cat_id,
    )
    ag_colon = _create_user(
        client, admin_hdr, upn="colon1@empresa.local", display_name="Soporte Colón",
        role_id=tech_role_id, catalog_id=cat_id,
    )
    ag_vip = _create_user(
        client, admin_hdr, upn="vip_eng@empresa.local", display_name="Ingeniero VIP",
        role_id=tech_role_id, catalog_id=cat_id,
    )
    req_colon = _create_user(
        client, admin_hdr, upn="user_colon@empresa.local", display_name="Usuario Colón",
        role_id=end_role_id, catalog_id=cat_id, department="Logística",
    )
    req_ceo = _create_user(
        client, admin_hdr, upn="ceo@empresa.local", display_name="Director General",
        role_id=end_role_id, catalog_id=cat_id, is_vip=True,
    )

    # Set location directly on req_colon in DB (AD/user attribute)
    u_colon = db.scalar(select(User).where(User.id == uuid.UUID(req_colon["id"])))
    assert u_colon is not None
    u_colon.location = "Colón"
    db.commit()

    # Login as req_colon and req_ceo
    tok_colon = client.post(
        "/api/v1/auth/login",
        json={"upn": "user_colon@empresa.local", "password": "Password123!"},
    ).json()["access_token"]
    hdr_colon = {"Authorization": f"Bearer {tok_colon}"}

    tok_ceo = client.post(
        "/api/v1/auth/login",
        json={"upn": "ceo@empresa.local", "password": "Password123!"},
    ).json()["access_token"]
    hdr_ceo = {"Authorization": f"Bearer {tok_ceo}"}

    # Create Support Groups
    g_redes = client.post(
        f"/api/v1/catalogs/{cat_id}/groups",
        headers=admin_hdr,
        json={
            "code": "redes_p3",
            "name": "Redes Corporativas",
            "support_level": "L2",
            "assignment_mode": "round_robin",
        },
    ).json()
    g_colon = client.post(
        f"/api/v1/catalogs/{cat_id}/groups",
        headers=admin_hdr,
        json={
            "code": "sitio_colon",
            "name": "Soporte Sitio Colón",
            "support_level": "L1",
            "assignment_mode": "least_loaded",
        },
    ).json()
    client.put(
        f"/api/v1/groups/{g_redes['id']}/members",
        headers=admin_hdr,
        json={"members": [{"user_id": ag_redes["id"], "is_lead": True}]},
    )
    client.put(
        f"/api/v1/groups/{g_colon['id']}/members",
        headers=admin_hdr,
        json={"members": [{"user_id": ag_colon["id"], "is_lead": True}]},
    )

    # Create Category (parent) + Subcategory + Service Catalog Item
    cat_redes = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        headers=admin_hdr,
        json={"name": "Redes", "default_ticket_type": "incidente", "default_priority_code": "media"},
    ).json()
    sub_wifi = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        headers=admin_hdr,
        json={
            "name": "WiFi Corporativo",
            "parent_id": cat_redes["id"],
            "default_ticket_type": "incidente",
            "default_priority_code": "media",
        },
    ).json()
    svc_vpn = client.post(
        f"/api/v1/catalogs/{cat_id}/items",
        headers=admin_hdr,
        json={
            "name": "Acceso VPN Remoto",
            "description": "Solicitud de perfil VPN",
            "requires_approval": False,
        },
    ).json()

    # Configure 4 Business Assignment Rules with explicit apply_order
    r1 = client.post(
        f"/api/v1/catalogs/{cat_id}/assignment-rules",
        headers=admin_hdr,
        json={
            "name": "Atención Directa Director General",
            "apply_order": 10,
            "match_requester_ids": [req_ceo["id"]],
            "target_group_id": g_redes["id"],
            "target_assignee_id": ag_vip["id"],
            "auto_transition_on_assign": True,
        },
    )
    assert r1.status_code == 201, r1.text

    r2 = client.post(
        f"/api/v1/catalogs/{cat_id}/assignment-rules",
        headers=admin_hdr,
        json={
            "name": "Servicio VPN -> Redes",
            "apply_order": 20,
            "match_service_item_ids": [svc_vpn["id"]],
            "target_group_id": g_redes["id"],
        },
    )
    assert r2.status_code == 201

    r3 = client.post(
        f"/api/v1/catalogs/{cat_id}/assignment-rules",
        headers=admin_hdr,
        json={
            "name": "Categoría Redes -> Cola Redes",
            "apply_order": 30,
            "match_category_ids": [cat_redes["id"]],
            "target_group_id": g_redes["id"],
        },
    )
    assert r3.status_code == 201

    r4 = client.post(
        f"/api/v1/catalogs/{cat_id}/assignment-rules",
        headers=admin_hdr,
        json={
            "name": "Sitio Colón -> Soporte Colón",
            "apply_order": 40,
            "match_locations": ["colón"],
            "target_group_id": g_colon["id"],
        },
    )
    assert r4.status_code == 201

    # Dry-run simulator test (by site)
    sim = client.post(
        f"/api/v1/catalogs/{cat_id}/assignment-rules/test",
        headers=admin_hdr,
        json={"ticket_type": "incidente", "location": "Colón"},
    ).json()
    assert sim["matched"] is True
    assert sim["rule_name"] == "Sitio Colón -> Soporte Colón"
    assert sim["target_group_id"] == g_colon["id"]
    assert sim["predicted_assignee_id"] == ag_colon["id"]

    # Case A: Requester CEO creates ticket in Redes category -> Order 10 wins (direct agent + en_progreso)!
    t_ceo = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr_ceo,
        json={
            "ticket_type": "incidente",
            "title": "Sin internet en despacho",
            "description": "Caída de red ejecutiva",
            "category_id": sub_wifi["id"],
        },
    ).json()
    assert t_ceo["assignee_id"] == ag_vip["id"]
    assert t_ceo["assignment_method"] == "rule_direct"
    assert t_ceo["status_code"] == "en_progreso"

    # Case B: Service Catalog VPN request -> Order 20 wins -> Redes group + ag_redes (round_robin)
    t_vpn_req = client.post(
        f"/api/v1/catalog-items/{svc_vpn['id']}/request",
        headers=hdr_colon,
        json={"description": "Trabajo remoto desde Colón"},
    )
    assert t_vpn_req.status_code == 201, t_vpn_req.text
    vpn_ticket_id = t_vpn_req.json()["id"]
    t_vpn = client.get(f"/api/v1/tickets/{vpn_ticket_id}", headers=admin_hdr).json()
    assert t_vpn["support_group_id"] == g_redes["id"]
    assert t_vpn["assignee_id"] == ag_redes["id"]
    assert t_vpn["assignment_method"] == "round_robin"

    # Case C: Subcategory 'WiFi Corporativo' matches parent category 'Redes' rule (Order 30)!
    t_wifi = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr_colon,
        json={
            "ticket_type": "incidente",
            "title": "WiFi lento en sala",
            "description": "Pérdida de paquetes",
            "category_id": sub_wifi["id"],
        },
    ).json()
    assert t_wifi["support_group_id"] == g_redes["id"]
    assert t_wifi["assignee_id"] == ag_redes["id"]

    # Case D: Generic ticket from user in Colón -> Order 40 (location rule) -> Soporte Colón (least_loaded)!
    t_colon = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr_colon,
        json={
            "ticket_type": "incidente",
            "title": "Monitor parpadea",
            "description": "Problema de pantalla en bodega Colón",
        },
    ).json()
    assert t_colon["support_group_id"] == g_colon["id"]
    assert t_colon["assignee_id"] == ag_colon["id"]
    assert t_colon["assignment_method"] == "least_loaded"

    # Verify config audit log captured assignment_rule changes
    audits = list(
        db.scalars(
            select(ConfigAuditLog).where(ConfigAuditLog.entity_type == "assignment_rule")
        )
    )
    assert len(audits) == 4
