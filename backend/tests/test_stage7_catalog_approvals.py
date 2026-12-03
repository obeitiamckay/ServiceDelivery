import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.security import create_access_token
from app.db.models import EmailOutbox, TicketApproval, User
from app.db.session import SessionLocal
from app.main import app
from app.services.parameterization_service import ParameterizationService
from app.services.rbac_service import RbacService


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE sharepoint_links, ticket_approvals, service_catalog_items, "
                "email_templates, email_channels, automation_rules, email_outbox, "
                "in_app_notifications, ticket_attachments, ticket_comments, tickets, ticket_sequences, "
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


def test_catalog_items_optional_manager_approval_email_links_and_sharepoint(db):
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

    cat_id = uuid.UUID(
        client.post(
            "/api/v1/catalogs",
            json={"slug": "ti", "name": "TI", "department_code": "TI"},
        ).json()["id"]
    )
    ParameterizationService(db).apply_recommended_statuses(cat_id)
    ParameterizationService(db).apply_recommended_priorities(cat_id)

    rbac = RbacService(db)
    roles = {r.code: r for r in rbac.seed_system_roles()}

    manager = User(
        username="manager1",
        upn="manager1@empresa.com",
        email="manager1@empresa.com",
        display_name="Manager AD",
        auth_source="local",
    )
    db.add(manager)
    db.flush()

    emp = User(
        username="emp1",
        upn="emp1@empresa.com",
        email="emp1@empresa.com",
        display_name="Empleado 1",
        manager_user_id=manager.id,
        auth_source="local",
    )
    db.add(emp)
    db.flush()
    rbac.assign_user_role(user_id=emp.id, role_id=roles["end_user"].id, catalog_id=cat_id)
    db.commit()

    emp_headers = {"Authorization": f"Bearer {create_access_token(user_id=emp.id, upn=emp.upn)}"}

    # 1) Item WITHOUT approval
    item_no_app = client.post(
        f"/api/v1/catalogs/{cat_id}/items",
        headers=admin_headers,
        json={
            "name": "Reset de MFA",
            "description": "Reinicio rápido",
            "requires_approval": False,
            "estimated_sla_label": "30 mins",
        },
    ).json()

    r1 = client.post(
        f"/api/v1/catalog-items/{item_no_app['id']}/request",
        headers=emp_headers,
        json={"description": "Cambié de celular"},
    )
    assert r1.status_code == 201
    assert r1.json()["ticket_number"] == "SOL-0001"
    assert r1.json()["approval"] is None

    # 2) Item WITH AD manager approval
    item_app = client.post(
        f"/api/v1/catalogs/{cat_id}/items",
        headers=admin_headers,
        json={
            "name": "Laptop Nueva",
            "description": "Asignación de equipo",
            "requires_approval": True,
            "estimated_sla_label": "1 día hábil",
        },
    ).json()

    r2 = client.post(
        f"/api/v1/catalog-items/{item_app['id']}/request",
        headers=emp_headers,
        json={"description": "Ingreso a proyecto nuevo"},
    )
    assert r2.status_code == 201
    assert r2.json()["ticket_number"] == "SOL-0002"
    approval_token = r2.json()["approval"]["approval_token"]

    # Verify manager email queued with approval token
    emails = list(db.scalars(select(EmailOutbox)))
    assert len(emails) == 1
    assert "manager1@empresa.com" in emails[0].to_addresses
    assert approval_token in emails[0].body_text

    # Manager clicks APPROVE link from email
    dec = client.post(f"/api/v1/public/approvals/{approval_token}?decision=approved")
    assert dec.status_code == 200
    assert dec.json()["approval_status"] == "approved"
    assert dec.json()["ticket_status"] == "nuevo"

    # 3) Second request rejected by manager -> ticket moves to cancelado
    r3 = client.post(
        f"/api/v1/catalog-items/{item_app['id']}/request",
        headers=emp_headers,
        json={"description": "Equipo adicional"},
    )
    rej_token = r3.json()["approval"]["approval_token"]
    dec_rej = client.post(
        f"/api/v1/public/approvals/{rej_token}?decision=rejected&comment=Sin%20presupuesto"
    )
    assert dec_rej.status_code == 200
    assert dec_rej.json()["approval_status"] == "rejected"
    assert dec_rej.json()["ticket_status"] == "cancelado"

    # 4) SharePoint links
    sp = client.post(
        f"/api/v1/catalogs/{cat_id}/sharepoint-links",
        headers=admin_headers,
        json={
            "title": "Manual VPN Corporativa (SharePoint)",
            "url": "https://empresa.sharepoint.com/sites/ti/vpn",
        },
    )
    assert sp.status_code == 201
    assert len(client.get(f"/api/v1/catalogs/{cat_id}/sharepoint-links").json()) == 1
