import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.security import create_access_token
from app.db.models import User
from app.db.session import SessionLocal
from app.main import app
from app.services.rbac_service import RbacService


def _clean_db(session):
    session.execute(
        text(
            "TRUNCATE TABLE ticket_relations, ticket_tasks, ticket_worklogs, "
            "ticket_attachments, ticket_comments, tickets, ticket_sequences, "
            "support_group_members, support_groups, sla_policies, status_transitions, "
            "priority_matrix, onboarding_wizard_state, config_audit_logs, "
            "email_templates, email_channels, automation_rules, email_outbox, "
            "in_app_notifications, service_catalog_items, ad_rooms, ad_computers, "
            "user_catalog_roles, ad_group_role_mappings, ad_domains, users, roles, "
            "wizard_progress, dynamic_fields, ticket_categories, ticket_priorities, "
            "ticket_statuses, catalog_schedules, lifecycle_audit_events, media_objects, "
            "service_catalogs, system_settings RESTART IDENTITY CASCADE"
        )
    )
    session.commit()


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        _clean_db(session)
        yield session
    finally:
        session.rollback()
        session.close()


def _setup_env(client: TestClient, db):
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@mayszl.com",
            "display_name": "Admin Global",
            "password": "AdminPassword123!",
        },
    )
    assert boot.status_code == 201
    admin_hdr = {"Authorization": f"Bearer {boot.json()['access_token']}"}
    cat = client.post(
        "/api/v1/setup-wizard/ensure-catalog",
        headers=admin_hdr,
        json={"name": "Mesa TI", "slug": "mesa-ti", "department_code": "TI"},
    ).json()
    cat_id = cat["id"]
    assert (
        client.post(
            f"/api/v1/setup-wizard/apply-itil-defaults?catalog_id={cat_id}",
            headers=admin_hdr,
        ).status_code
        == 200
    )

    rbac = RbacService(db)
    roles = {r.code: r for r in rbac.seed_system_roles()}
    end_u = User(
        username="usuario1",
        upn="usuario1@mayszl.com",
        email="usuario1@mayszl.com",
        display_name="Usuario Final",
        auth_source="local",
    )
    db.add(end_u)
    db.flush()
    rbac.assign_user_role(user_id=end_u.id, role_id=roles["end_user"].id, catalog_id=None)
    db.commit()
    user_hdr = {"Authorization": f"Bearer {create_access_token(user_id=end_u.id, upn=end_u.upn)}"}
    return cat_id, admin_hdr, user_hdr


# Minimal valid 1x1 PNG bytes
_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_comment_attachments_and_internal_privacy(db):
    client = TestClient(app)
    cat_id, admin_hdr, user_hdr = _setup_env(client, db)

    t1 = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=user_hdr,
        json={
            "ticket_type": "incidente",
            "title": "Falla en impresora de bodega",
            "description": "No imprime etiquetas Zebra",
        },
    ).json()
    tid = t1["id"]

    # 1. Public response + attached screenshot
    c_pub = client.post(
        f"/api/v1/tickets/{tid}/comments",
        headers=admin_hdr,
        json={"body": "Adjunto captura de prueba de impresión", "is_internal": False},
    ).json()
    a_pub = client.post(
        f"/api/v1/tickets/{tid}/attachments",
        headers=admin_hdr,
        data={"comment_id": c_pub["id"]},
        files={"file": ("evidencia_publica.png", _TINY_PNG, "image/png")},
    )
    assert a_pub.status_code == 201
    assert a_pub.json()["comment_id"] == c_pub["id"]
    assert a_pub.json()["is_internal"] is False

    # 2. Internal private note + attached screenshot (inherits is_internal=True)
    c_priv = client.post(
        f"/api/v1/tickets/{tid}/comments",
        headers=admin_hdr,
        json={"body": "Captura interna de configuración switch", "is_internal": True},
    ).json()
    a_priv = client.post(
        f"/api/v1/tickets/{tid}/attachments",
        headers=admin_hdr,
        data={"comment_id": c_priv["id"]},
        files={"file": ("switch_interno.png", _TINY_PNG, "image/png")},
    )
    assert a_priv.status_code == 201
    assert a_priv.json()["is_internal"] is True

    # 3. End user cannot upload internal attachment (403)
    forb = client.post(
        f"/api/v1/tickets/{tid}/attachments",
        headers=user_hdr,
        data={"is_internal": "true"},
        files={"file": ("hack.png", _TINY_PNG, "image/png")},
    )
    assert forb.status_code == 403

    # 4. Agent sees both comments with their respective attachments
    det_admin = client.get(f"/api/v1/tickets/{tid}", headers=admin_hdr).json()
    assert len(det_admin["comments"]) == 2
    assert det_admin["comments"][0]["attachments"][0]["filename"] == "evidencia_publica.png"
    assert det_admin["comments"][1]["attachments"][0]["filename"] == "switch_interno.png"
    assert len(det_admin["attachments"]) == 2

    # 5. End user ONLY sees public comment and public attachment (internal image hidden!)
    det_user = client.get(f"/api/v1/tickets/{tid}", headers=user_hdr).json()
    assert len(det_user["comments"]) == 1
    assert det_user["comments"][0]["attachments"][0]["filename"] == "evidencia_publica.png"
    assert len(det_user["attachments"]) == 1
    assert det_user["attachments"][0]["filename"] == "evidencia_publica.png"


def test_typed_ticket_relations_with_direction_notes_and_audit(db):
    client = TestClient(app)
    cat_id, admin_hdr, _ = _setup_env(client, db)

    t1 = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=admin_hdr,
        json={
            "ticket_type": "incidente",
            "title": "Envío de Equipos a Bodega (PDT)",
            "description": "Requiere habilitar punto de red",
        },
    ).json()
    t2 = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=admin_hdr,
        json={
            "ticket_type": "solicitud",
            "title": "Habilitar punto de red en Bodega",
            "description": "Cableado y configuración de puerto VLAN",
        },
    ).json()

    # Link t1 depends_on t2 with explicit reason
    rel_res = client.post(
        f"/api/v1/tickets/{t1['id']}/relations",
        headers=admin_hdr,
        json={
            "target_ticket_id": t2["id"],
            "relation_type": "depends_on",
            "notes": "Esperando que Redes habilite el punto en Bodega",
        },
    )
    assert rel_res.status_code == 201
    rels1 = rel_res.json()["relations"]
    assert len(rels1) == 1
    assert rels1[0]["relation_type"] == "depends_on"
    assert rels1[0]["display_label"] == "Depende de"
    assert rels1[0]["notes"] == "Esperando que Redes habilite el punto en Bodega"
    assert rels1[0]["ticket_number"] == t2["ticket_number"]

    # From t2's perspective, direction is automatically inverted!
    rels2 = client.get(f"/api/v1/tickets/{t2['id']}/relations", headers=admin_hdr).json()["relations"]
    assert len(rels2) == 1
    assert rels2[0]["direction"] == "incoming"
    assert rels2[0]["display_label"] == "Requerido por (Bloquea a)"
    assert rels2[0]["ticket_number"] == t1["ticket_number"]

    # History records ticket.relation_added
    det1 = client.get(f"/api/v1/tickets/{t1['id']}", headers=admin_hdr).json()
    assert any(ev["event_type"] == "ticket.relation_added" for ev in det1["timeline"])

    # Remove relation
    del_res = client.delete(
        f"/api/v1/tickets/{t1['id']}/relations/{rels1[0]['id']}",
        headers=admin_hdr,
    )
    assert del_res.status_code == 200
    assert del_res.json()["relations"] == []

    # Autocomplete search finds t2 by title/number and excludes t1
    s_by_title = client.get(
        f"/api/v1/catalogs/{cat_id}/tickets/search?q=punto+de+red&exclude_ticket_id={t1['id']}",
        headers=admin_hdr,
    )
    assert s_by_title.status_code == 200
    rows = s_by_title.json()
    assert len(rows) == 1
    assert rows[0]["ticket_number"] == t2["ticket_number"]

    s_by_num = client.get(
        f"/api/v1/catalogs/{cat_id}/tickets/search?q={t2['ticket_number']}",
        headers=admin_hdr,
    )
    assert s_by_num.status_code == 200
    assert s_by_num.json()[0]["id"] == t2["id"]
