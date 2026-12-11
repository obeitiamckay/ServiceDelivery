import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.db.models import (
    AdDomain,
    AdGroupRoleMapping,
    EmailChannel,
    EmailTemplate,
    KbArticle,
    ServiceCatalog,
    ServiceCatalogItem,
    SlaPolicy,
    SupportGroup,
    SystemSetting,
    TicketCategory,
    User,
)
from app.db.session import SessionLocal
from app.main import app
from app.services.autoconfig_service import export_autoconfig, import_autoconfig
from app.services.sso_service import create_sso_state_token


def _clean_db(session):
    session.execute(
        text(
            "TRUNCATE TABLE kb_articles, ticket_escalation_logs, escalation_rules, "
            "assignment_rules, support_group_members, support_groups, sla_policies, "
            "status_transitions, priority_matrix, onboarding_wizard_state, config_audit_logs, "
            "email_templates, email_channels, automation_rules, email_outbox, "
            "in_app_notifications, ticket_attachments, ticket_comments, tickets, ticket_sequences, "
            "service_catalog_items, ad_rooms, ad_computers, user_catalog_roles, "
            "ad_group_role_mappings, ad_domains, users, roles, wizard_progress, "
            "dynamic_fields, ticket_categories, ticket_priorities, ticket_statuses, "
            "catalog_schedules, lifecycle_audit_events, media_objects, "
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


def _bootstrap_admin(client: TestClient) -> tuple[str, dict[str, str]]:
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@mayszl.com",
            "display_name": "Admin Global",
            "password": "AdminPassword123!",
        },
    )
    assert boot.status_code == 201
    hdr = {"Authorization": f"Bearer {boot.json()['access_token']}"}
    cat = client.post(
        "/api/v1/setup-wizard/ensure-catalog",
        headers=hdr,
        json={"name": "Mesa TI", "slug": "mesa-ti", "department_code": "TI"},
    ).json()
    cat_id = cat["id"]
    r_itil = client.post(
        f"/api/v1/setup-wizard/apply-itil-defaults?catalog_id={cat_id}", headers=hdr
    )
    assert r_itil.status_code == 200
    return cat_id, hdr


def test_entra_id_sso_config_login_callback_and_catalog_landing(db):
    client = TestClient(app)
    cat_id, admin_hdr = _bootstrap_admin(client)

    # Create M365 Graph email channel so SSO can reuse its credentials in 1 click
    ch_res = client.post(
        "/api/v1/email/channels",
        headers=admin_hdr,
        json={
            "catalog_id": cat_id,
            "name": "SMTP + M365 Graph",
            "smtp_host": "maysvmsmtp01.mayszl.mayszl.com",
            "smtp_port": 225,
            "smtp_use_tls": False,
            "from_address": "hdesk1@mayszl.com",
            "inbound_protocol": "m365_graph",
            "oauth_tenant_id": "f4ef5ab4-3cc4-4e30-b2ab-7f6e8413f970",
            "oauth_client_id": "cc835d33-920f-40f4-a6ca-8f0b464261ef",
            "oauth_client_secret": "test-entra-secret-xyz",
            "oauth_mailbox": "hdesk1@mayszl.com",
        },
    )
    assert ch_res.status_code == 201

    # Configure SSO reusing M365 credentials
    put_res = client.put(
        "/api/v1/auth/sso/config",
        headers=admin_hdr,
        json={
            "enabled": True,
            "provider": "entra_id",
            "reuse_m365_mail_credentials": True,
            "auto_redirect": True,
            "end_user_landing": "catalog",
            "allow_local_fallback": True,
        },
    )
    assert put_res.status_code == 200
    cfg = put_res.json()
    assert cfg["enabled"] is True
    assert cfg["has_client_secret"] is True
    assert "client_secret" not in cfg
    assert cfg["tenant_id"] == "f4ef5ab4-3cc4-4e30-b2ab-7f6e8413f970"
    assert cfg["redirect_uri"].endswith("/api/v1/auth/sso/entra/callback")

    # Public auth/status exposes non-secret SSO flags
    st = client.get("/api/v1/auth/status").json()
    assert st["has_users"] is True
    assert st["sso"]["enabled"] is True
    assert st["sso"]["auto_redirect"] is True
    assert st["sso"]["end_user_landing"] == "catalog"

    # Login endpoint redirects 302 to Microsoft Entra ID authorize URL
    login_res = client.get("/api/v1/auth/sso/entra/login", follow_redirects=False)
    assert login_res.status_code == 302
    loc = login_res.headers["location"]
    assert "login.microsoftonline.com/f4ef5ab4-3cc4-4e30-b2ab-7f6e8413f970/oauth2/v2.0/authorize" in loc
    assert "client_id=cc835d33-920f-40f4-a6ca-8f0b464261ef" in loc

    # Callback exchanges code -> redirects with short-lived sso_code -> exchange yields Bearer token + catalog landing
    nonce = "test-nonce-123"
    state = create_sso_state_token(nonce)
    fake_claims = {
        "preferred_username": "maria.lopez@mayszl.com",
        "email": "maria.lopez@mayszl.com",
        "name": "María López",
        "nonce": nonce,
        "tid": "f4ef5ab4-3cc4-4e30-b2ab-7f6e8413f970",
    }
    with patch(
        "app.api.v1.auth_rbac.exchange_entra_code_for_claims", return_value=fake_claims
    ):
        cb_res = client.get(
            f"/api/v1/auth/sso/entra/callback?code=fake-auth-code&state={state}",
            follow_redirects=False,
        )
    assert cb_res.status_code == 302
    cb_loc = cb_res.headers["location"]
    assert "sso_code=" in cb_loc
    sso_code = cb_loc.split("sso_code=", 1)[1]

    ex_res = client.post("/api/v1/auth/sso/exchange", json={"code": sso_code})
    assert ex_res.status_code == 200
    ex_data = ex_res.json()
    assert ex_data["access_token"]
    assert ex_data["user"]["upn"] == "maria.lopez@mayszl.com"
    assert ex_data["user"]["is_staff"] is False
    assert ex_data["landing_view"] == "catalog"

    # Verify the returned token works on /auth/me
    me_res = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {ex_data['access_token']}"}
    )
    assert me_res.status_code == 200
    assert me_res.json()["display_name"] == "María López"


def test_autoconfig_export_clean_reinstall_import_and_idempotency(db):
    client = TestClient(app)
    cat_id, admin_hdr = _bootstrap_admin(client)

    # Configure organization, SSO, email channel, AD domain + SG.ServiceDesk, role mapping, category & service
    sys_cfg = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
    sys_cfg.organization_name = "Mays Zona Libre"
    sys_cfg.base_url = "https://service.mayszl.com"
    sys_cfg.setup_completed = True
    sys_cfg.sso_config = {
        "enabled": True,
        "provider": "entra_id",
        "tenant_id": "f4ef5ab4-3cc4-4e30-b2ab-7f6e8413f970",
        "client_id": "cc835d33-920f-40f4-a6ca-8f0b464261ef",
        "client_secret": "entra-secret-preserved",
        "auto_redirect": True,
        "end_user_landing": "catalog",
        "allow_local_fallback": True,
    }
    db.add(
        EmailChannel(
            catalog_id=uuid.UUID(cat_id),
            name="SMTP HelpDesk (MAYSVMSMTP01)",
            smtp_host="maysvmsmtp01.mayszl.mayszl.com",
            smtp_port=225,
            smtp_use_tls=False,
            smtp_username="",
            smtp_password="",
            from_address="hdesk1@mayszl.com",
            inbound_protocol="m365_graph",
            oauth_tenant_id="f4ef5ab4-3cc4-4e30-b2ab-7f6e8413f970",
            oauth_client_id="cc835d33-920f-40f4-a6ca-8f0b464261ef",
            oauth_client_secret="m365-mail-secret",
            oauth_mailbox="hdesk1@mayszl.com",
        )
    )
    ad = AdDomain(
        domain_name="mayszl.mayszl.com",
        ldap_url="ldap://10.10.105.141:389",
        use_ssl=False,
        base_dn="DC=mayszl,DC=mayszl,DC=com",
        bind_dn="CN=ldap,DC=mayszl,DC=mayszl,DC=com",
        bind_password="readonly-bind-pass",
        allowed_access_group_dn="CN=SG.ServiceDesk,OU=Groups,DC=mayszl,DC=mayszl,DC=com",
        allowed_access_group_name="SG.ServiceDesk",
    )
    db.add(ad)
    db.flush()

    roles = {r["code"]: r["id"] for r in client.get("/api/v1/rbac/roles").json()}
    db.add(
        AdGroupRoleMapping(
            ad_domain_id=ad.id,
            group_dn="CN=SG.ITSM.Agentes,OU=Groups,DC=mayszl,DC=mayszl,DC=com",
            group_name="SG.ITSM.Agentes",
            role_id=uuid.UUID(roles["technician"]),
            catalog_id=uuid.UUID(cat_id),
        )
    )
    db.commit()

    # Export full autoconfig
    exported = export_autoconfig(
        db,
        include_secrets=True,
        deploy_meta={
            "domain": "service.mayszl.com",
            "le_email": "infraestructura@mayszl.com",
            "ssl_mode": "dns",
            "dns_provider": "dns_cf",
        },
    )
    assert exported["schema_version"] == 1
    assert exported["system_settings"]["organization_name"] == "Mays Zona Libre"
    assert exported["system_settings"]["sso_config"]["client_secret"] == "entra-secret-preserved"
    assert len(exported["email_channels"]) == 1
    assert len(exported["ad_domains"]) == 1
    assert len(exported["ad_group_role_mappings"]) == 1

    # Simulate a brand-new clean Rocky Linux database
    _clean_db(db)
    assert db.scalar(select(func.count()).select_from(ServiceCatalog)) == 0
    assert db.scalar(select(func.count()).select_from(User)) == 0

    # Import autoconfig on clean DB
    from app.services.kb_manuals_seeder import SYSTEM_KB_MANUALS

    expected_kb = len(SYSTEM_KB_MANUALS)
    imp1 = import_autoconfig(db, exported, run_ad_sync=False)
    assert imp1["catalogs_imported"] == 1
    assert imp1["email_channels_imported"] == 1
    assert imp1["ad_domains_imported"] == 1
    assert imp1["kb_manuals_seeded"] == expected_kb

    # Verify restored state
    restored_sys = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
    assert restored_sys.organization_name == "Mays Zona Libre"
    assert restored_sys.base_url == "https://service.mayszl.com"
    assert restored_sys.setup_completed is True
    assert restored_sys.sso_config["enabled"] is True
    assert restored_sys.sso_config["client_secret"] == "entra-secret-preserved"

    restored_ad = db.scalar(select(AdDomain))
    assert restored_ad.allowed_access_group_name == "SG.ServiceDesk"
    assert restored_ad.bind_password == "readonly-bind-pass"

    restored_ch = db.scalar(select(EmailChannel))
    assert restored_ch.inbound_protocol == "m365_graph"
    assert restored_ch.oauth_client_secret == "m365-mail-secret"

    assert db.scalar(select(func.count()).select_from(KbArticle)) == expected_kb

    # Verify local admin login still works after clean restore!
    login_after = client.post(
        "/api/v1/auth/login",
        json={"upn": "admin@mayszl.com", "password": "AdminPassword123!"},
    )
    assert login_after.status_code == 200

    # Idempotency: importing a second time produces zero duplicates
    sla_count_before = db.scalar(select(func.count()).select_from(SlaPolicy))
    grp_count_before = db.scalar(select(func.count()).select_from(SupportGroup))
    cat_count_before = db.scalar(select(func.count()).select_from(TicketCategory))
    svc_count_before = db.scalar(select(func.count()).select_from(ServiceCatalogItem))
    tmpl_count_before = db.scalar(select(func.count()).select_from(EmailTemplate))

    imp2 = import_autoconfig(db, exported, run_ad_sync=False)
    assert imp2["kb_manuals_seeded"] == 0
    assert db.scalar(select(func.count()).select_from(SlaPolicy)) == sla_count_before
    assert db.scalar(select(func.count()).select_from(SupportGroup)) == grp_count_before
    assert db.scalar(select(func.count()).select_from(TicketCategory)) == cat_count_before
    assert db.scalar(select(func.count()).select_from(ServiceCatalogItem)) == svc_count_before
    assert db.scalar(select(func.count()).select_from(EmailTemplate)) == tmpl_count_before
