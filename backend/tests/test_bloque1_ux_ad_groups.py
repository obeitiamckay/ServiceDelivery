import io
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.security import create_access_token
from app.db.models import (
    AdDomain,
    SupportGroup,
    SupportGroupMember,
    SystemSetting,
    TicketStatus,
    User,
)
from app.db.session import SessionLocal
from app.main import app
from app.services.ldap_service import LdapService
from app.services.rbac_service import RbacService


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE ticket_escalation_logs, escalation_rules, ticket_transition_logs, "
                "scheduled_reports, change_requests, problem_ticket_links, problem_records, "
                "asset_ticket_links, cmdb_licenses, cmdb_assets, cmdb_asset_types, kb_articles, "
                "ticket_csat_responses, csat_survey_configs, ticket_worklogs, ticket_tasks, "
                "ticket_relations, support_group_members, support_groups, sla_policies, "
                "status_transitions, email_outbox, in_app_notifications, ticket_attachments, "
                "ticket_comments, ticket_approvals, tickets, ticket_sequences, "
                "ad_group_role_mappings, ad_domains, user_catalog_roles, users, roles, "
                "service_catalog_items, ticket_categories, ticket_priorities, ticket_statuses, "
                "catalog_schedules, config_audit_logs, lifecycle_audit_events, "
                "service_catalogs, system_settings "
                "RESTART IDENTITY CASCADE"
            )
        )
        session.commit()
        yield session
    finally:
        session.rollback()
        session.close()


class _FakeEntry:
    def __init__(self, dn: str, attrs: dict):
        self.entry_dn = dn
        for k, v in attrs.items():
            setattr(self, k, SimpleNamespace(value=v))


class _FakeReadOnlyLdapConn:
    def __init__(self, entries_by_filter):
        self.entries_by_filter = entries_by_filter
        self.entries = []
        self.bound = True

    def search(self, search_base, search_filter, **kwargs):
        if "objectClass=group" in search_filter:
            self.entries = self.entries_by_filter.get("groups", [])
        else:
            self.entries = self.entries_by_filter.get("users", [])
        return True

    def unbind(self):
        return True


def test_bloque1_inbox_roles_status_guard_search_autoassign_attachments_and_ad_sync(db, monkeypatch):
    client = TestClient(app)

    # 1. Bootstrap admin + catalog + ITIL defaults
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@mayszl.com",
            "display_name": "Administrador Mays",
            "password": "AdminPassword123!",
        },
    )
    assert boot.status_code == 201
    admin_hdr = {"Authorization": f"Bearer {boot.json()['access_token']}"}

    # Check /auth/me roles & flags + system/info defaults (no :5173, show_sla_to_end_user=False)
    me_admin = client.get("/api/v1/auth/me", headers=admin_hdr).json()
    assert me_admin["is_admin"] is True
    assert me_admin["is_staff"] is True
    assert "admin_global" in me_admin["roles"]

    sys_info = client.get("/api/v1/system/info").json()
    assert sys_info["show_sla_to_end_user"] is False
    assert ":5173" not in sys_info["base_url"]
    assert sys_info["attachment_policy"]["max_file_mb"] == 10

    cat_id = client.post(
        "/api/v1/setup-wizard/ensure-catalog",
        headers=admin_hdr,
        json={"name": "Mesa TI", "slug": "mesa-ti", "department_code": "TI"},
    ).json()["id"]
    assert (
        client.post(f"/api/v1/setup-wizard/apply-itil-defaults?catalog_id={cat_id}", headers=admin_hdr).status_code
        == 200
    )

    # 2. Guard: reabierto MUST NOT be allowed as is_initial=True
    statuses = client.get(f"/api/v1/catalogs/{cat_id}/statuses").json()
    reopen_st = next(s for s in statuses if s["code"] == "reabierto")
    bad_init = client.patch(
        f"/api/v1/catalogs/{cat_id}/statuses/{reopen_st['id']}",
        headers=admin_hdr,
        json={"is_initial": True},
    )
    assert bad_init.status_code == 422

    # 3. Create end_user and technician users
    rbac = RbacService(db)
    roles = {r.code: r for r in rbac.seed_system_roles()}
    end_u = User(
        username="u_final",
        upn="usuario.final@mayszl.com",
        email="usuario.final@mayszl.com",
        display_name="Carlos Final",
        department="Ventas",
        auth_source="ldap",
    )
    tech_u = User(
        username="ing_soporte",
        upn="ana.soporte@mayszl.com",
        email="ana.soporte@mayszl.com",
        display_name="Ana Soporte",
        department="Tecnología",
        auth_source="ldap",
    )
    db.add_all([end_u, tech_u])
    db.flush()
    rbac.assign_user_role(user_id=end_u.id, role_id=roles["end_user"].id, catalog_id=None)
    rbac.assign_user_role(
        user_id=tech_u.id, role_id=roles["technician"].id, catalog_id=uuid.UUID(cat_id)
    )
    db.commit()

    end_hdr = {"Authorization": f"Bearer {create_access_token(user_id=end_u.id, upn=end_u.upn)}"}
    me_end = client.get("/api/v1/auth/me", headers=end_hdr).json()
    assert me_end["is_admin"] is False
    assert me_end["is_staff"] is False

    # 4. Create queue (round_robin) & accidentally insert end_u alongside tech_u
    grp = SupportGroup(
        catalog_id=uuid.UUID(cat_id),
        code="mesa_ayuda_test",
        name="Mesa de Ayuda Test",
        support_level="L1",
        assignment_mode="round_robin",
        ad_group_dn="CN=GRP_TI_Soporte,OU=Grupos,DC=mayszl,DC=com",
        ad_group_name="GRP_TI_Soporte",
    )
    db.add(grp)
    db.flush()
    db.add_all(
        [
            SupportGroupMember(group_id=grp.id, user_id=end_u.id, is_lead=False),
            SupportGroupMember(group_id=grp.id, user_id=tech_u.id, is_lead=False),
        ]
    )
    db.commit()

    # Scalable search: only_agents=true excludes Carlos Final, puts Ana Soporte first for grp
    s_agents = client.get(
        f"/api/v1/rbac/users/search?only_agents=true&catalog_id={cat_id}&support_group_id={grp.id}",
        headers=admin_hdr,
    )
    assert s_agents.status_code == 200
    items = s_agents.json()["items"]
    assert all(x["upn"] != "usuario.final@mayszl.com" for x in items)
    assert items[0]["upn"] == "ana.soporte@mayszl.com"
    assert items[0]["in_selected_group"] is True

    # only_agents=false finds end_user by department
    s_all = client.get(
        "/api/v1/rbac/users/search?only_agents=false&q=Ventas",
        headers=admin_hdr,
    )
    assert s_all.status_code == 200
    assert s_all.json()["total"] == 1
    assert s_all.json()["items"][0]["upn"] == "usuario.final@mayszl.com"

    # 5. Create ticket -> must start in 'nuevo' (never 'reabierto')
    t_res = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=end_hdr,
        json={"ticket_type": "incidente", "title": "Sin acceso ERP", "description": "Error 500"},
    )
    assert t_res.status_code == 201
    t_id = t_res.json()["id"]
    assert t_res.json()["status_code"] == "nuevo"

    # Manual assign to end_user MUST fail (422)
    bad_assign = client.post(
        f"/api/v1/tickets/{t_id}/assign",
        headers=admin_hdr,
        json={"assignee_id": str(end_u.id)},
    )
    assert bad_assign.status_code == 422

    # Auto-assign on grp MUST ignore end_u and pick authorized agent tech_u!
    auto_res = client.post(
        f"/api/v1/tickets/{t_id}/auto-assign",
        headers=admin_hdr,
        json={"support_group_id": str(grp.id)},
    )
    assert auto_res.status_code == 200
    assert auto_res.json()["assignee_id"] == str(tech_u.id)

    # 6. Operational Inbox summary
    inbox = client.get(f"/api/v1/catalogs/{cat_id}/inbox/summary", headers=admin_hdr)
    assert inbox.status_code == 200
    assert inbox.json()["counts"]["total_open"] == 1
    assert len(inbox.json()["priority_tickets"]) == 1

    # 7. Attachment security policy (accept PNG, block EXE, block > max_file_mb)
    ok_png = client.post(
        f"/api/v1/tickets/{t_id}/attachments",
        headers=end_hdr,
        files={"file": ("captura.png", io.BytesIO(b"\x89PNG\r\n\x1a\nfake"), "image/png")},
    )
    assert ok_png.status_code == 201

    bad_exe = client.post(
        f"/api/v1/tickets/{t_id}/attachments",
        headers=end_hdr,
        files={"file": ("malware.exe", io.BytesIO(b"MZ"), "application/x-msdownload")},
    )
    assert bad_exe.status_code == 422

    bad_svg = client.post(
        f"/api/v1/tickets/{t_id}/attachments",
        headers=end_hdr,
        files={"file": ("xss.svg", io.BytesIO(b"<svg/>"), "image/svg+xml")},
    )
    assert bad_svg.status_code == 422

    # Lower max_file_mb to 1 MB and verify 413 on 1.1 MB PDF
    sys_row = db.query(SystemSetting).filter(SystemSetting.id == 1).one()
    sys_row.attachment_policy = {**sys_row.attachment_policy, "max_file_mb": 1}
    db.commit()
    too_big = client.post(
        f"/api/v1/tickets/{t_id}/attachments",
        headers=end_hdr,
        files={"file": ("grande.pdf", io.BytesIO(b"0" * (1024 * 1024 + 100)), "application/pdf")},
    )
    assert too_big.status_code == 413

    # 8. Read-only AD security group search, mapping CRUD, and queue sync (mocked LDAP)
    dom = AdDomain(
        domain_name="mayszl.mayszl.com",
        ldap_url="ldap://10.10.105.141:389",
        use_ssl=False,
        base_dn="DC=mayszl,DC=mayszl,DC=com",
        bind_dn="svc_ro@mayszl.com",
        bind_password="secret",
        is_active=True,
    )
    db.add(dom)
    db.commit()

    fake_conn = _FakeReadOnlyLdapConn(
        {
            "groups": [
                _FakeEntry(
                    "CN=GRP_TI_Soporte,OU=Grupos,DC=mayszl,DC=com",
                    {"cn": "GRP_TI_Soporte", "description": "Mesa de ayuda TI"},
                )
            ],
            "users": [
                _FakeEntry(
                    "CN=Luis Ingeniero,OU=TI,DC=mayszl,DC=com",
                    {
                        "sAMAccountName": "lingeniero",
                        "userPrincipalName": "luis.ingeniero@mayszl.com",
                        "mail": "luis.ingeniero@mayszl.com",
                        "displayName": "Luis Ingeniero",
                        "department": "Tecnología",
                        "physicalDeliveryOfficeName": "Sede Central",
                        "ipPhone": "1045",
                    },
                )
            ],
        }
    )
    monkeypatch.setattr(
        LdapService, "__init__", lambda self, _db, connection_factory=None: (
            setattr(self, "db", _db),
            setattr(self, "connection_factory", lambda d, u, p: fake_conn),
        )[0]
        and None
    )

    ad_groups = client.get(f"/api/v1/ad/domains/{dom.id}/groups?q=Soporte", headers=admin_hdr)
    assert ad_groups.status_code == 200
    assert ad_groups.json()[0]["cn"] == "GRP_TI_Soporte"

    map_create = client.post(
        "/api/v1/ad/group-mappings",
        headers=admin_hdr,
        json={
            "ad_domain_id": str(dom.id),
            "group_dn": "CN=GRP_TI_Soporte,OU=Grupos,DC=mayszl,DC=com",
            "group_name": "GRP_TI_Soporte",
            "role_id": str(roles["technician"].id),
        },
    )
    assert map_create.status_code == 201
    map_list = client.get("/api/v1/ad/group-mappings", headers=admin_hdr)
    assert map_list.status_code == 200
    assert len(map_list.json()) == 1

    sync_res = client.post(
        f"/api/v1/catalogs/{cat_id}/groups/{grp.id}/sync-ad-members",
        headers=admin_hdr,
    )
    assert sync_res.status_code == 200
    assert sync_res.json()["synced_count"] == 1
    assert sync_res.json()["members"][0]["upn"] == "luis.ingeniero@mayszl.com"

    del_map = client.delete(
        f"/api/v1/ad/group-mappings/{map_create.json()['id']}", headers=admin_hdr
    )
    assert del_map.status_code == 200
