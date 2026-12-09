import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import app.api.v1.maintenance as maintenance_mod
from app.core.security import create_access_token
from app.db.models import User
from app.db.session import SessionLocal
from app.main import app
from app.services.rbac_service import RbacService
from app.worker import run_once


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE scheduled_reports, change_requests, problem_ticket_links, "
                "problem_records, erp_rest_configs, asset_ticket_links, cmdb_assets, "
                "cmdb_asset_types, sharepoint_links, ticket_approvals, service_catalog_items, "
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


def test_rocky10_packaging_files_and_https_ports_exist():
    root = Path(__file__).resolve().parents[2]
    deploy = root / "deploy" / "rocky10"
    assert (deploy / "servicedelivery.spec").is_file()
    assert (deploy / "nginx" / "servicedelivery.conf").is_file()
    assert (deploy / "systemd" / "servicedelivery-api.service").is_file()
    assert (deploy / "systemd" / "servicedelivery-scheduler.service").is_file()
    assert (deploy / "systemd" / "servicedelivery-scheduler.timer").is_file()
    assert (deploy / "cron" / "servicedelivery-backup").is_file()
    assert (deploy / "sudoers" / "servicedelivery-admin").is_file()
    assert (deploy / "scripts" / "install-rocky10.sh").is_file()
    assert (deploy / "scripts" / "upgrade-rocky10.sh").is_file()
    assert (deploy / "scripts" / "backup-db.sh").is_file()
    assert (deploy / "scripts" / "build-offline-bundle.sh").is_file()

    nginx_conf = (deploy / "nginx" / "servicedelivery.conf").read_text()
    assert "listen 80;" in nginx_conf
    assert "listen 443 ssl" in nginx_conf
    assert "return 301 https://" in nginx_conf

    for script_name in (
        "install-rocky10.sh",
        "setup-ssl.sh",
        "upgrade-rocky10.sh",
        "backup-db.sh",
        "build-offline-bundle.sh",
        "restart-services.sh",
    ):
        res = subprocess.run(
            ["bash", "-n", str(deploy / "scripts" / script_name)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"Syntax error in {script_name}: {res.stderr}"


def test_web_maintenance_admin_only_and_worker_cycle(db, monkeypatch):
    client = TestClient(app)
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@empresa.com",
            "display_name": "Admin Global",
            "password": "AdminPassword123!",
        },
    ).json()
    admin_headers = {"Authorization": f"Bearer {boot['access_token']}"}

    # Non-admin user must receive 403 Forbidden
    rbac = RbacService(db)
    roles = {r.code: r for r in rbac.seed_system_roles()}
    tech = User(
        username="tech1", upn="tech1@empresa.com", display_name="Tech", auth_source="local"
    )
    db.add(tech)
    db.flush()
    rbac.assign_user_role(user_id=tech.id, role_id=roles["technician"].id, catalog_id=None)
    db.commit()
    tech_headers = {"Authorization": f"Bearer {create_access_token(user_id=tech.id, upn=tech.upn)}"}

    assert client.get("/api/v1/system/maintenance/actions", headers=tech_headers).status_code == 403
    assert client.get("/api/v1/system/maintenance/actions", headers=admin_headers).status_code == 200

    # Mock command runner for whitelisted maintenance execution
    executed_cmds: list[list[str]] = []

    def fake_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        executed_cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="OK", stderr="")

    monkeypatch.setattr(maintenance_mod, "_command_runner", fake_runner)

    for action in ("git_pull", "db_migrate", "restart_api"):
        resp = client.post(
            "/api/v1/system/maintenance/execute",
            headers=admin_headers,
            json={"action": action},
        )
        assert resp.status_code == 200
        assert resp.json()["action"] == action

    assert len(executed_cmds) == 3
    audit_count = db.execute(
        text(
            "SELECT COUNT(*) FROM lifecycle_audit_events WHERE event_type = 'system.maintenance_executed'"
        )
    ).scalar_one()
    assert audit_count == 3

    # Verify periodic worker cycle runs cleanly
    worker_res = run_once()
    assert "evaluated_tickets" in worker_res
