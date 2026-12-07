import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.models import EmailChannel
from app.db.session import SessionLocal
from app.main import app
from app.services.email_service import EmailService


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE config_audit_logs, support_group_members, support_groups, "
                "sla_policies, status_transitions, onboarding_wizard_state, "
                "email_templates, email_channels, email_outbox, in_app_notifications, "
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


def _bootstrap_admin(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@servicedelivery.local",
            "display_name": "Admin Fase0",
            "password": "AdminPassword123!",
        },
    )
    assert res.status_code == 201
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_phase0_10_step_wizard_resume_skip_itil_defaults_and_sample_data(db):
    client = TestClient(app)
    hdr = _bootstrap_admin(client)

    # 1. Initial boot: setup_completed must be False
    info = client.get("/api/v1/system/info").json()
    assert info["setup_completed"] is False

    # 2. Fetch initial wizard state
    st = client.get("/api/v1/setup-wizard/state", headers=hdr)
    assert st.status_code == 200
    data = st.json()
    assert data["current_step"] == 1
    assert len(data["steps"]) == 10

    # 3. Step 1: Configure organization & custom numbering/base_url
    org_res = client.put(
        "/api/v1/system/settings",
        headers=hdr,
        json={
            "organization_name": "Acme ITSM Corp",
            "language_mode": "es_only",
            "default_language": "es",
            "timezone": "America/Panama",
            "date_format": "DD/MM/YYYY",
            "time_format": "24h",
            "currency": "USD",
            "base_url": "https://soporte.acme.com",
            "default_notification_email": "mesa@acme.com",
            "numbering_config": {
                "incidente": {"prefix": "INCI", "padding": 5},
                "solicitud": {"prefix": "REQ", "padding": 4},
                "problema": {"prefix": "PRB", "padding": 4},
                "cambio": {"prefix": "CHG", "padding": 4},
            },
            "sla_thresholds": {"yellow_pct": 60, "orange_pct": 80, "red_pct": 100},
        },
    )
    assert org_res.status_code == 200
    assert org_res.json()["base_url"] == "https://soporte.acme.com"
    assert org_res.json()["numbering_config"]["incidente"]["prefix"] == "INCI"

    cat = client.post(
        "/api/v1/setup-wizard/ensure-catalog",
        headers=hdr,
        json={"name": "Mesa TI", "slug": "mesa-ti", "department_code": "TI"},
    ).json()
    cat_id = cat["id"]

    # Mark step 1 complete -> advances to step 2
    s1 = client.put(
        "/api/v1/setup-wizard/step/1",
        headers=hdr,
        json={"action": "complete"},
    ).json()
    assert 1 in s1["completed_steps"]
    assert s1["current_step"] == 2

    # Apply 1-click ITIL defaults (statuses + transitions + priorities + matrix + SLA policies + groups + email templates)
    defaults = client.post(
        f"/api/v1/setup-wizard/apply-itil-defaults?catalog_id={cat_id}",
        headers=hdr,
    )
    assert defaults.status_code == 200
    d_body = defaults.json()
    assert d_body["statuses_count"] == 8  # includes 'reabierto'
    assert d_body["transitions_count"] >= 15
    assert d_body["sla_policies_count"] == 2  # business_hours + 24x7
    assert d_body["support_groups_count"] == 3
    assert d_body["email_templates_count"] >= 7

    # Skip step 9 (optional AD/LDAP) and verify state persists on reload (resumability)
    s9 = client.put(
        "/api/v1/setup-wizard/step/9",
        headers=hdr,
        json={"action": "skip", "next_step": 10},
    ).json()
    assert 9 in s9["skipped_steps"]
    assert s9["current_step"] == 10

    reloaded = client.get("/api/v1/setup-wizard/state", headers=hdr).json()
    assert reloaded["current_step"] == 10
    assert 1 in reloaded["completed_steps"]
    assert 9 in reloaded["skipped_steps"]

    # Step 10 summary reflects everything configured
    summary = client.get("/api/v1/setup-wizard/summary", headers=hdr).json()
    assert summary["organization"]["organization_name"] == "Acme ITSM Corp"
    assert summary["lifecycle"]["statuses_count"] == 8
    assert summary["lifecycle"]["transitions_count"] >= 15
    assert summary["sla_policies"]["has_24x7"] is True

    # Complete wizard WITH sample data
    done = client.post(
        "/api/v1/setup-wizard/complete",
        headers=hdr,
        json={"load_sample_data": True, "apply_missing_defaults": True},
    )
    assert done.status_code == 200
    done_body = done.json()
    assert done_body["setup_completed"] is True
    assert done_body["sample_data"]["tickets"] == 2
    assert done_body["sample_data"]["services"] == 3

    # Verify custom numbering applied to generated sample tickets (no hardcoded INC!)
    tickets = client.get(f"/api/v1/catalogs/{cat_id}/tickets", headers=hdr).json()
    numbers = {t["ticket_number"] for t in tickets}
    assert "INCI-00001" in numbers
    assert "REQ-0001" in numbers

    # Verify system/info now shows setup_completed=True
    assert client.get("/api/v1/system/info").json()["setup_completed"] is True


def test_phase0_admin_crud_and_config_audit_log(db):
    client = TestClient(app)
    hdr = _bootstrap_admin(client)

    cat_id = client.post(
        "/api/v1/setup-wizard/ensure-catalog",
        headers=hdr,
        json={"name": "Operaciones", "slug": "operaciones", "department_code": "OPS"},
    ).json()["id"]

    # Statuses & Transitions CRUD
    sts = client.post(f"/api/v1/catalogs/{cat_id}/statuses/apply-itil", headers=hdr).json()
    assert any(s["code"] == "reabierto" and s["is_reopen_status"] is True for s in sts)

    trs = client.post(
        f"/api/v1/catalogs/{cat_id}/transitions/apply-itil-defaults", headers=hdr
    ).json()
    resolve_tr = next(
        t for t in trs if t["from_status_code"] == "en_progreso" and t["to_status_code"] == "resuelto"
    )
    assert set(resolve_tr["required_fields"]) == {"root_cause", "solution"}

    # Duplicate transition must be rejected with 409
    dup = client.post(
        f"/api/v1/catalogs/{cat_id}/transitions",
        headers=hdr,
        json={
            "from_status_code": "en_progreso",
            "to_status_code": "resuelto",
            "label": "Duplicada",
        },
    )
    assert dup.status_code == 409

    # SLA Policies CRUD (24x7 policy)
    pol = client.post(
        f"/api/v1/catalogs/{cat_id}/sla-policies",
        headers=hdr,
        json={
            "name": "SLA VIP 24x7",
            "calendar_mode": "24x7",
            "is_default": True,
            "warning_threshold_pct": 80,
            "targets_by_priority": {"critica": {"response_minutes": 10, "resolution_minutes": 60}},
        },
    )
    assert pol.status_code == 201
    pol_id = pol.json()["id"]
    upd_pol = client.patch(
        f"/api/v1/catalogs/{cat_id}/sla-policies/{pol_id}",
        headers=hdr,
        json={"warning_threshold_pct": 70},
    )
    assert upd_pol.status_code == 200
    assert upd_pol.json()["warning_threshold_pct"] == 70

    # Support Group + Local Agent + Membership
    grp = client.post(
        f"/api/v1/catalogs/{cat_id}/groups",
        headers=hdr,
        json={
            "code": "seguridad",
            "name": "Ciberseguridad",
            "support_level": "L3",
            "assignment_mode": "least_loaded",
        },
    ).json()
    roles = client.get("/api/v1/rbac/roles").json()
    tech_role_id = next(r["id"] for r in roles if r["code"] == "technician")

    agent = client.post(
        "/api/v1/rbac/users",
        headers=hdr,
        json={
            "upn": "sec.agent@acme.com",
            "display_name": "Diego Seguridad",
            "password": "Password123!",
            "role_id": tech_role_id,
            "catalog_id": cat_id,
            "group_ids": [grp["id"]],
        },
    )
    assert agent.status_code == 201

    groups_list = client.get(f"/api/v1/catalogs/{cat_id}/groups", headers=hdr).json()
    assert len(groups_list[0]["members"]) == 1
    assert groups_list[0]["members"][0]["upn"] == "sec.agent@acme.com"

    # Email Templates CRUD & rendering
    tmpls = client.post("/api/v1/email/templates/apply-defaults", headers=hdr).json()
    t_warn = next(t for t in tmpls if t["template_code"] == "sla_warning")
    patched_t = client.patch(
        f"/api/v1/email/templates/{t_warn['id']}",
        headers=hdr,
        json={"subject_template": "ALERTA {{ticket_number}} ({{sla_percent}}%)"},
    )
    assert patched_t.status_code == 200

    subj, _ = EmailService(db).render_template(
        "sla_warning", {"ticket_number": "INC-0042", "sla_percent": 82}
    )
    assert subj == "ALERTA INC-0042 (82%)"

    # Verify config audit log recorded actor, section, before/after
    audit_logs = client.get("/api/v1/config/audit-logs?limit=100", headers=hdr).json()
    sections_logged = {entry["section"] for entry in audit_logs}
    assert {"lifecycle", "sla_policies", "groups_agents", "email"}.issubset(sections_logged)
    assert all(entry["actor_upn"] == "admin@servicedelivery.local" for entry in audit_logs)


def test_email_connection_test_mocked(db):
    class FakeSmtp:
        def noop(self):
            return (250, b"OK")

        def quit(self):
            return (221, b"Bye")

    class FakeImap:
        def select(self, folder):
            return ("OK", [b"0"])

        def close(self):
            return ("OK", [])

        def logout(self):
            return ("BYE", [])

    channel = EmailChannel(
        name="Test Channel",
        smtp_host="smtp.fake.local",
        smtp_port=587,
        smtp_use_tls=True,
        smtp_username="bot",
        smtp_password="secret",
        from_address="soporte@fake.local",
        imap_host="imap.fake.local",
        imap_port=993,
        imap_use_ssl=True,
        imap_username="bot",
        imap_password="secret",
        imap_folder="INBOX",
    )

    svc = EmailService(db, smtp_factory=lambda _c: FakeSmtp(), imap_factory=lambda _c: FakeImap())
    res = svc.test_connection(channel)
    assert res["ok"] is True
    assert res["smtp"]["ok"] is True
    assert res["imap"]["tested"] is True
    assert res["imap"]["ok"] is True
