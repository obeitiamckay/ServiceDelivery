import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.session import SessionLocal
from app.main import app
from app.services.parameterization_service import ParameterizationService


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE priority_matrix, sharepoint_links, ticket_approvals, "
                "service_catalog_items, email_templates, email_channels, automation_rules, "
                "email_outbox, in_app_notifications, ticket_attachments, ticket_comments, "
                "tickets, ticket_sequences, ad_rooms, ad_computers, user_catalog_roles, "
                "ad_group_role_mappings, ad_domains, users, roles, wizard_progress, "
                "dynamic_fields, ticket_categories, ticket_priorities, ticket_statuses, "
                "catalog_schedules, lifecycle_audit_events, media_objects, service_catalogs, "
                "system_settings RESTART IDENTITY CASCADE"
            )
        )
        session.commit()
        yield session
    finally:
        session.rollback()
        session.close()


def test_v030_category_inc_vs_sol_and_priority_matrix_triage(db):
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
    ParameterizationService(db).apply_recommended_statuses(cat_id)
    ParameterizationService(db).apply_recommended_priorities(cat_id)

    # 1. Create parent category + INC/SOL subcategories
    parent_res = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        headers=headers,
        json={"name": "Redes", "default_ticket_type": "incidente"},
    )
    assert parent_res.status_code == 201
    parent_id = parent_res.json()["id"]

    sub_inc = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        headers=headers,
        json={"name": "Falla VPN", "parent_id": parent_id, "default_ticket_type": "incidente"},
    ).json()
    sub_sol = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        headers=headers,
        json={"name": "Acceso VPN Nuevo", "parent_id": parent_id, "default_ticket_type": "solicitud"},
    ).json()

    # 2. Catalog items decide INC vs SOL behind the scenes via linked subcategory
    item_inc = client.post(
        f"/api/v1/catalogs/{cat_id}/items",
        headers=headers,
        json={
            "category_id": sub_inc["id"],
            "name": "Reportar caída de VPN",
            "estimated_sla_label": "1 hora",
        },
    ).json()
    item_sol = client.post(
        f"/api/v1/catalogs/{cat_id}/items",
        headers=headers,
        json={
            "category_id": sub_sol["id"],
            "name": "Solicitar cuenta VPN",
            "estimated_sla_label": "4 horas",
        },
    ).json()

    req_inc = client.post(
        f"/api/v1/catalog-items/{item_inc['id']}/request",
        headers=headers,
        json={"description": "No conecta mi VPN"},
    )
    assert req_inc.status_code == 201
    assert req_inc.json()["ticket_number"].startswith("INC-")
    ticket_id = req_inc.json()["id"]

    req_sol = client.post(
        f"/api/v1/catalog-items/{item_sol['id']}/request",
        headers=headers,
        json={"description": "Necesito acceso VPN"},
    )
    assert req_sol.status_code == 201
    assert req_sol.json()["ticket_number"].startswith("SOL-")

    # 3. Seed & customize Priority Matrix (Impacto x Urgencia -> SLA)
    seed_res = client.post(
        f"/api/v1/catalogs/{cat_id}/priority-matrix/apply-recommended",
        headers=headers,
    )
    assert seed_res.status_code == 200
    cells = seed_res.json()
    assert len(cells) == 9

    for cell in cells:
        if cell["impact"] == "alto" and cell["urgency"] == "critica":
            cell["priority_code"] = "critica"
            cell["sla_resolution_minutes"] = 30
        elif cell["impact"] == "medio" and cell["urgency"] == "moderada":
            cell["priority_code"] = "media"
            cell["sla_resolution_minutes"] = 240
        elif cell["impact"] == "bajo" and cell["urgency"] == "nula":
            cell["priority_code"] = "baja"
            cell["sla_resolution_minutes"] = 1440

    put_res = client.put(
        f"/api/v1/catalogs/{cat_id}/priority-matrix",
        headers=headers,
        json=cells,
    )
    assert put_res.status_code == 200

    # 4. Engineer updates Impact & Urgency via triage -> Priority & SLA auto-recalculate
    t1 = client.patch(
        f"/api/v1/tickets/{ticket_id}/triage",
        headers=headers,
        json={"category_id": sub_inc["id"], "impact": "alto", "urgency": "critica"},
    )
    assert t1.status_code == 200
    d1 = t1.json()
    assert d1["impact"] == "alto"
    assert d1["urgency"] == "critica"
    assert d1["priority_code"] == "critica"
    assert d1["sla_flag"]["target_minutes"] == 30

    t2 = client.patch(
        f"/api/v1/tickets/{ticket_id}/triage",
        headers=headers,
        json={"impact": "bajo", "urgency": "nula"},
    )
    assert t2.status_code == 200
    d2 = t2.json()
    assert d2["priority_code"] == "baja"
    assert d2["sla_flag"]["target_minutes"] == 1440


def test_v040_subcategory_script_template_and_per_subcategory_matrix(db):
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
    ParameterizationService(db).apply_recommended_statuses(cat_id)
    ParameterizationService(db).apply_recommended_priorities(cat_id)

    parent = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        headers=headers,
        json={"name": "Laptop"},
    ).json()
    sub = client.post(
        f"/api/v1/catalogs/{cat_id}/categories",
        headers=headers,
        json={
            "name": "Mi computadora no enciende",
            "parent_id": parent["id"],
            "default_ticket_type": "incidente",
            "script_template": "1. ¿El cargador enciende LED?\n2. Número de activo:",
        },
    ).json()
    assert sub["script_template"].startswith("1. ¿El cargador")

    # Update script via PATCH
    upd = client.patch(
        f"/api/v1/catalogs/{cat_id}/categories/{sub['id']}",
        headers=headers,
        json={"script_template": "1. ¿Cargador conectado?\n2. Serie del equipo:"},
    )
    assert upd.status_code == 200
    assert "Serie del equipo" in upd.json()["script_template"]

    # Catalog item exposes subcategory script_template
    item = client.post(
        f"/api/v1/catalogs/{cat_id}/items",
        headers=headers,
        json={"category_id": sub["id"], "name": "Soporte Laptop", "estimated_sla_label": "1 hora"},
    ).json()
    items_list = client.get(f"/api/v1/catalogs/{cat_id}/items").json()
    assert items_list[0]["script_template"] == "1. ¿Cargador conectado?\n2. Serie del equipo:"

    # Seed & customize per-subcategory matrix
    seed = client.post(
        f"/api/v1/catalogs/{cat_id}/priority-matrix/apply-recommended?category_id={sub['id']}",
        headers=headers,
    ).json()
    for cell in seed:
        if cell["impact"] == "alto" and cell["urgency"] == "critica":
            cell["sla_resolution_minutes"] = 45
    client.put(
        f"/api/v1/catalogs/{cat_id}/priority-matrix?category_id={sub['id']}",
        headers=headers,
        json=seed,
    )

    ticket = client.post(
        f"/api/v1/catalog-items/{item['id']}/request",
        headers=headers,
        json={"description": "1. Sí\n2. SN-9988"},
    ).json()
    triaged = client.patch(
        f"/api/v1/tickets/{ticket['id']}/triage",
        headers=headers,
        json={"category_id": sub["id"], "impact": "alto", "urgency": "critica"},
    ).json()
    assert triaged["sla_flag"]["target_minutes"] == 45

    # 5. Delete subcategory and parent category cleanly
    del_sub = client.delete(
        f"/api/v1/catalogs/{cat_id}/categories/{sub['id']}",
        headers=headers,
    )
    assert del_sub.status_code == 200
    assert del_sub.json()["deleted"] is True

    del_parent = client.delete(
        f"/api/v1/catalogs/{cat_id}/categories/{parent['id']}",
        headers=headers,
    )
    assert del_parent.status_code == 200
    assert client.get(f"/api/v1/catalogs/{cat_id}/categories").json() == []
