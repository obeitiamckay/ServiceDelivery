import json
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.models import CmdbAsset, ErpRestConfig
from app.db.session import SessionLocal
from app.main import app
from app.services.cmdb_erp_service import ErpIntegrationService
from app.services.parameterization_service import ParameterizationService
from app.services.ticket_service import TicketService


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE change_requests, problem_ticket_links, problem_records, "
                "erp_rest_configs, asset_ticket_links, cmdb_assets, cmdb_asset_types, "
                "sharepoint_links, ticket_approvals, service_catalog_items, "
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


def test_cmdb_red_licencia_schemas_oracle_erp_rest_problems_and_changes(db):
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
            json={"slug": "infra", "name": "Infraestructura", "department_code": "INFRA"},
        ).json()["id"]
    )
    ParameterizationService(db).apply_recommended_statuses(cat_id)
    ParameterizationService(db).apply_recommended_priorities(cat_id)

    # 1) Parameterizable asset types (red & licencia)
    defaults = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/asset-types/apply-defaults",
        headers=headers,
    )
    assert defaults.status_code == 200
    assert {d["code"] for d in defaults.json()} == {"red", "licencia"}

    # Create network switch asset + license asset
    sw = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/assets",
        headers=headers,
        json={
            "asset_tag": "NET-SW-01",
            "name": "Switch Core Piso 2",
            "asset_type_code": "red",
            "serial_number": "SN-CISCO-9988",
            "erp_external_id": "ORA-FA-10023",
            "attributes": {
                "ip_gestion": "10.0.10.2",
                "mac_address": "AA:BB:CC:11:22:33",
                "modelo": "Catalyst 9300",
                "vlan_gestion": "VLAN-99",
            },
        },
    ).json()

    # 2) Oracle ERP REST sync via httpx.MockTransport
    captured_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(200, json={"status": "OK"})

    erp_cfg = ErpRestConfig(
        catalog_id=cat_id,
        name="Oracle ERP Cloud",
        base_url="https://erp.empresa.com/fscmRestApi/resources/11.13.18.05",
        auth_type="bearer",
        auth_token="ora-token-123",
    )
    db.add(erp_cfg)
    db.commit()

    asset = db.query(CmdbAsset).filter(CmdbAsset.id == uuid.UUID(sw["id"])).one()
    asset.status = "mantenimiento"
    mock_http = httpx.Client(transport=httpx.MockTransport(handler))
    erp_res = ErpIntegrationService(db, http_client=mock_http).sync_asset_status(
        asset, actor_name="Admin"
    )
    db.commit()

    assert erp_res["synced"] is True
    assert erp_res["erp_status"] == "IN_MAINTENANCE"
    assert len(captured_requests) == 1
    assert captured_requests[0].method == "PATCH"
    assert captured_requests[0].url.path.endswith("/assets/ORA-FA-10023")
    assert json.loads(captured_requests[0].content)["status"] == "IN_MAINTENANCE"

    # 3) Link asset to ticket, create PRB-0001 and CHG-0001
    from app.db.models import User

    req_user = db.query(User).first()
    t1 = TicketService(db).create_ticket(
        catalog_id=cat_id,
        ticket_type="incidente",
        title="Caída de puerto en Switch Core",
        description="Piso 2 sin red",
        requester=req_user,
    )
    db.commit()

    link_resp = client.post(
        f"/api/v1/cmdb/assets/{asset.id}/link-ticket/{t1.id}",
        headers=headers,
    )
    assert link_resp.status_code == 201

    prb = client.post(
        f"/api/v1/catalogs/{cat_id}/problems",
        headers=headers,
        json={
            "title": "Falla intermitente en fuente de Switch Core",
            "root_cause": "Fuente redundante dañada",
            "workaround": "Mover enlaces a puerto secundario",
            "ticket_ids": [str(t1.id)],
        },
    )
    assert prb.status_code == 201
    assert prb.json()["problem_number"] == "PRB-0001"

    chg = client.post(
        f"/api/v1/catalogs/{cat_id}/changes",
        headers=headers,
        json={
            "title": "Reemplazo de fuente en Switch Core",
            "change_type": "normal",
            "implementation_plan": "Ventana sábado 22:00",
            "rollback_plan": "Reconectar fuente auxiliar",
        },
    ).json()
    assert chg["change_number"] == "CHG-0001"

    cab = client.post(f"/api/v1/changes/{chg['id']}/approve-cab", headers=headers)
    assert cab.status_code == 200
    assert cab.json()["status"] == "aprobado_cab"
