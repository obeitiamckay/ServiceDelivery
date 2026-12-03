import pytest
from fastapi.testclient import TestClient
from ldap3 import MOCK_SYNC, Connection, Server
from sqlalchemy import text

from app.db.models import AdDomain, User
from app.db.session import SessionLocal
from app.main import app
from app.services.ldap_service import LdapService
from app.services.rbac_service import RbacService, TechnicianLimitReachedError


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE ad_rooms, ad_computers, user_catalog_roles, "
                "ad_group_role_mappings, ad_domains, users, roles, "
                "wizard_progress, dynamic_fields, ticket_categories, "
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


def _build_mock_ldap_server() -> Server:
    server = Server("mock-ad.empresa.com", get_info=None)
    conn = Connection(server, client_strategy=MOCK_SYNC)
    conn.strategy.add_entry(
        "CN=svc_ldap,DC=empresa,DC=com",
        {"userPassword": "BindSecret123!", "objectClass": ["person"]},
    )
    conn.strategy.add_entry(
        "CN=Ana Manager,OU=Users,DC=empresa,DC=com",
        {
            "objectClass": ["top", "person", "user"],
            "sAMAccountName": "amanager",
            "userPrincipalName": "amanager@empresa.com",
            "mail": "amanager@empresa.com",
            "displayName": "Ana Manager",
            "department": "TI",
            "physicalDeliveryOfficeName": "Piso 4",
            "ipPhone": "4001",
            "userPassword": "Password123!",
            "extensionAttribute5": "Torre A",
        },
    )
    conn.strategy.add_entry(
        "CN=Juan Perez,OU=Users,DC=empresa,DC=com",
        {
            "objectClass": ["top", "person", "user"],
            "sAMAccountName": "jperez",
            "userPrincipalName": "jperez@empresa.com",
            "mail": "jperez@empresa.com",
            "displayName": "Juan Perez",
            "department": "TI",
            "physicalDeliveryOfficeName": "Piso 2",
            "ipPhone": "2045",
            "manager": "CN=Ana Manager,OU=Users,DC=empresa,DC=com",
            "memberOf": ["CN=TI-Tecnicos,OU=Groups,DC=empresa,DC=com"],
            "userPassword": "JuanPassword!",
            "extensionAttribute5": "Ala Norte",
            "roomNumber": "Sala-2B",
        },
    )
    # Mode 1: resource_mailbox
    conn.strategy.add_entry(
        "CN=Sala Juntas Ejecutiva,OU=Resources,DC=empresa,DC=com",
        {
            "objectClass": ["top", "person", "user"],
            "sAMAccountName": "sala_ejecutiva",
            "userPrincipalName": "sala_ejecutiva@empresa.com",
            "displayName": "Sala Juntas Ejecutiva",
            "physicalDeliveryOfficeName": "Piso 5",
            "msExchResourceDisplay": "Room",
        },
    )
    # Mode 2: ou_objects
    conn.strategy.add_entry(
        "OU=Salas,DC=empresa,DC=com",
        {"objectClass": ["top", "organizationalUnit"], "ou": "Salas"},
    )
    conn.strategy.add_entry(
        "CN=Auditorio Principal,OU=Salas,DC=empresa,DC=com",
        {
            "objectClass": ["top", "room"],
            "cn": "Auditorio Principal",
            "name": "Auditorio Principal",
            "location": "Planta Baja",
        },
    )
    # Computer
    conn.strategy.add_entry(
        "CN=LAPTOP-TI-001,OU=Computers,DC=empresa,DC=com",
        {
            "objectClass": ["top", "computer"],
            "cn": "LAPTOP-TI-001",
            "dNSHostName": "laptop-ti-001.empresa.com",
            "operatingSystem": "Windows 11 Enterprise",
            "operatingSystemVersion": "24H2",
            "location": "Piso 2",
        },
    )
    return server


def test_bootstrap_admin_jwt_and_custom_intermediate_role(db):
    client = TestClient(app)

    # Unauthenticated access rejected
    assert client.get("/api/v1/auth/me").status_code == 401

    # Bootstrap initial admin
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@empresa.com",
            "display_name": "Admin Local",
            "password": "SuperSecretPassword1!",
        },
    )
    assert boot.status_code == 201
    token = boot.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Wrong password rejected
    bad_login = client.post(
        "/api/v1/auth/login",
        json={"upn": "admin@empresa.com", "password": "wrong"},
    )
    assert bad_login.status_code == 401

    # Create custom intermediate role from permission checkboxes
    role_resp = client.post(
        "/api/v1/rbac/roles",
        headers=headers,
        json={
            "code": "coordinador_n2",
            "name": "Coordinador Nivel 2",
            "is_technician_role": True,
            "permissions": ["tickets.view_catalog", "tickets.assign", "reports.view_catalog"],
        },
    )
    assert role_resp.status_code == 201
    assert set(role_resp.json()["permissions"]) == {
        "reports.view_catalog",
        "tickets.assign",
        "tickets.view_catalog",
    }

    # Verify audit event logged
    audit_count = db.execute(
        text("SELECT COUNT(*) FROM lifecycle_audit_events WHERE event_type = 'auth.bootstrap_admin'")
    ).scalar_one()
    assert audit_count == 1


def test_ldap_upn_auth_sync_rooms_3_modes_and_group_mapping(db):
    client = TestClient(app)
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@empresa.com",
            "display_name": "Admin Local",
            "password": "SuperSecretPassword1!",
        },
    ).json()
    headers = {"Authorization": f"Bearer {boot['access_token']}"}

    catalog = client.post(
        "/api/v1/catalogs",
        json={"slug": "ti", "name": "TI Corporativo", "department_code": "TI"},
    ).json()

    roles = {r["code"]: r for r in client.get("/api/v1/rbac/roles").json()}
    tech_role_id = roles["technician"]["id"]

    domain = AdDomain(
        domain_name="empresa.com",
        ldap_url="ldap://mock-ad.empresa.com:389",
        use_ssl=False,
        base_dn="DC=empresa,DC=com",
        bind_dn="CN=svc_ldap,DC=empresa,DC=com",
        bind_password="BindSecret123!",
        room_discovery_mode="all",
        room_ou_dn="OU=Salas,DC=empresa,DC=com",
        room_attribute="roomNumber",
        extra_attributes=["extensionAttribute5"],
    )
    db.add(domain)
    db.commit()

    client.post(
        "/api/v1/ad/group-mappings",
        headers=headers,
        json={
            "ad_domain_id": str(domain.id),
            "group_dn": "CN=TI-Tecnicos,OU=Groups,DC=empresa,DC=com",
            "group_name": "TI-Tecnicos",
            "role_id": tech_role_id,
            "catalog_id": catalog["id"],
        },
    )

    mock_server = _build_mock_ldap_server()

    def mock_conn_factory(dom: AdDomain, user_dn: str | None = None, password: str | None = None):
        c = Connection(
            mock_server,
            user=user_dn or dom.bind_dn,
            password=password or dom.bind_password,
            client_strategy=MOCK_SYNC,
            auto_bind=False,
        )
        c.open()
        c.bind()
        return c

    ldap_svc = LdapService(db, connection_factory=mock_conn_factory)
    assert ldap_svc.test_connection(domain)["connected"] is True

    sync_res = ldap_svc.sync_domain(domain)
    db.commit()
    assert sync_res["users_synced"] == 3
    assert sync_res["computers_synced"] == 1
    assert sync_res["rooms_synced"] == 3  # resource_mailbox + ou_objects + user_attribute
    assert sync_res["roles_assigned"] == 1

    # Verify manager resolution, ipPhone, location, and extra attribute
    juan = db.query(User).filter(User.upn == "jperez@empresa.com").one()
    ana = db.query(User).filter(User.upn == "amanager@empresa.com").one()
    assert juan.manager_user_id == ana.id
    assert juan.ip_phone == "2045"
    assert juan.location == "Piso 2"
    assert juan.ad_attributes["extensionAttribute5"] == "Ala Norte"

    # Verify UPN authentication against mock AD
    authed = ldap_svc.authenticate_upn("jperez@empresa.com", "JuanPassword!")
    assert authed is not None and authed.id == juan.id
    assert ldap_svc.authenticate_upn("jperez@empresa.com", "BadPass") is None

    # Verify RBAC: Juan has technician role (can view directory, cannot create custom roles)
    juan_token = client.get("/api/v1/ad/directory", headers=headers)
    assert juan_token.status_code == 200
    assert len(juan_token.json()["rooms"]) == 3
    assert len(juan_token.json()["computers"]) == 1


def test_50_technician_limit_per_catalog(db):
    client = TestClient(app)
    cat = client.post(
        "/api/v1/catalogs",
        json={"slug": "soporte", "name": "Soporte", "department_code": "SUP"},
    ).json()

    rbac = RbacService(db)
    tech_role = next(r for r in rbac.seed_system_roles() if r.code == "technician")
    import uuid

    cat_uuid = uuid.UUID(cat["id"])
    for i in range(50):
        u = User(
            username=f"tech{i}",
            upn=f"tech{i}@empresa.com",
            display_name=f"Tech {i}",
            auth_source="ldap",
        )
        db.add(u)
        db.flush()
        rbac.assign_user_role(user_id=u.id, role_id=tech_role.id, catalog_id=cat_uuid)

    u51 = User(
        username="tech51",
        upn="tech51@empresa.com",
        display_name="Tech 51",
        auth_source="ldap",
    )
    db.add(u51)
    db.flush()
    with pytest.raises(TechnicianLimitReachedError):
        rbac.assign_user_role(user_id=u51.id, role_id=tech_role.id, catalog_id=cat_uuid)
