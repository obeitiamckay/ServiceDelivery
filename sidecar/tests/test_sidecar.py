import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.maintenance_runner as mr
from app.config import get_sidecar_settings
from app.main import app


@pytest.fixture()
def sidecar_env(tmp_path, monkeypatch):
    log_dir = tmp_path / "logs"
    data_dir = tmp_path / "data"
    log_dir.mkdir()
    data_dir.mkdir()
    monkeypatch.setenv("LOG_DIR", str(log_dir))
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("SIDECAR_ADMIN_USER", "ops_admin")
    monkeypatch.setenv("SIDECAR_ADMIN_PASSWORD", "SecretOps123!")
    monkeypatch.setenv("SIDECAR_JWT_SECRET", "test-sidecar-secret-32-bytes-minimum!")
    monkeypatch.setenv("USE_SUDO", "false")
    get_sidecar_settings.cache_clear()
    yield log_dir
    get_sidecar_settings.cache_clear()


def test_sidecar_requires_authentication_everywhere(sidecar_env):
    client = TestClient(app)
    assert client.get("/api/infra/snapshot").status_code == 401
    assert client.get("/api/logs").status_code == 401
    assert client.get("/api/maintenance/actions").status_code == 401
    assert client.post("/api/maintenance/backup-db").status_code == 401
    assert client.get("/api/operators").status_code == 401

    bad = client.post("/api/auth/login", json={"username": "ops_admin", "password": "wrong"})
    assert bad.status_code == 401


def test_sidecar_infra_log_analysis_and_safe_maintenance(sidecar_env, monkeypatch):
    log_dir: Path = sidecar_env
    sample_logs = [
        {
            "timestamp": "2026-12-04T10:00:00+00:00",
            "level": "INFO",
            "service": "servicedelivery-api",
            "message": "GET /api/v1/health -> 200",
        },
        {
            "timestamp": "2026-12-04T10:01:00+00:00",
            "level": "ERROR",
            "service": "servicedelivery-api",
            "message": "OperationalError: connection refused to PostgreSQL 5432",
            "traceback": "Traceback...",
        },
        {
            "timestamp": "2026-12-04T10:02:00+00:00",
            "level": "ERROR",
            "service": "servicedelivery-worker",
            "message": "LDAP SSL certificate verify failed on port 636",
        },
        {
            "timestamp": "2026-12-04T10:03:00+00:00",
            "level": "ERROR",
            "service": "servicedelivery-worker",
            "message": "ORA-01017 invalid username/password on Oracle DB",
        },
    ]
    (log_dir / "servicedelivery-api.jsonl").write_text(
        "\n".join(json.dumps(x) for x in sample_logs) + "\n", encoding="utf-8"
    )

    client = TestClient(app)
    login = client.post(
        "/api/auth/login",
        json={"username": "ops_admin", "password": "SecretOps123!"},
    )
    assert login.status_code == 200
    assert login.json()["role"] == "admin"
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # 1) Infrastructure metrics, health, integrations & components
    snap = client.get("/api/infra/snapshot", headers=headers)
    assert snap.status_code == 200
    body = snap.json()
    assert "checked_at" in body
    assert "cpu_percent" in body["metrics"]
    assert "memory" in body["metrics"]
    assert "disk_root" in body["metrics"]
    assert "ssl_certificate" in body["services"]
    assert "integrations" in body
    assert "components" in body

    # 2) Log analyzer filtering + summary + remediation insights (including Oracle)
    logs_resp = client.get("/api/logs?level=ERROR", headers=headers)
    assert logs_resp.status_code == 200
    data = logs_resp.json()
    assert data["total_returned"] == 3
    assert data["summary"]["error"] == 3
    insight_ids = {i["pattern_id"] for i in data["insights"]}
    assert {"db_connection", "ldap_tls", "oracle_cmdb"}.issubset(insight_ids)

    # 3) Safe allowlisted maintenance execution + audit trail with duration & status
    executed: list[list[str]] = []

    def fake_exec(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        executed.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="Backup OK", stderr="")

    monkeypatch.setattr(mr, "_executor", fake_exec)

    maint_resp = client.post("/api/maintenance/backup-db", headers=headers)
    assert maint_resp.status_code == 200
    mdata = maint_resp.json()
    assert mdata["returncode"] == 0
    assert mdata["status"] == "ok"
    assert mdata["duration_ms"] >= 0
    assert mdata["stdout"] == "Backup OK"
    assert len(executed) == 1

    # Unknown action rejected
    with pytest.raises(KeyError):
        mr.execute_allowlisted_action("rm_rf_root", operator="ops_admin")

    # Audit log recorded
    audit_resp = client.get("/api/maintenance/actions", headers=headers).json()
    assert len(audit_resp["audit"]) == 1
    assert audit_resp["audit"][0]["operator"] == "ops_admin"
    assert audit_resp["audit"][0]["action_id"] == "backup_db"


def test_sidecar_operators_and_rbac_roles(sidecar_env, monkeypatch):
    client = TestClient(app)
    admin_tok = client.post(
        "/api/auth/login",
        json={"username": "ops_admin", "password": "SecretOps123!"},
    ).json()["access_token"]
    admin_hdr = {"Authorization": f"Bearer {admin_tok}"}

    # Create a read-only viewer and an operator
    r_view = client.post(
        "/api/operators",
        headers=admin_hdr,
        json={
            "username": "monitor1",
            "display_name": "Monitor Solo Lectura",
            "password": "ViewerPassword123!",
            "role": "lectura",
        },
    )
    assert r_view.status_code == 201

    r_oper = client.post(
        "/api/operators",
        headers=admin_hdr,
        json={
            "username": "soporte_ops",
            "display_name": "Operador N2",
            "password": "OperPassword123!",
            "role": "operador",
        },
    )
    assert r_oper.status_code == 201

    # Viewer can read infra & logs, but is blocked (403) on maintenance & operators
    v_tok = client.post(
        "/api/auth/login",
        json={"username": "monitor1", "password": "ViewerPassword123!"},
    ).json()["access_token"]
    v_hdr = {"Authorization": f"Bearer {v_tok}"}
    assert client.get("/api/infra/snapshot", headers=v_hdr).status_code == 200
    assert client.get("/api/logs", headers=v_hdr).status_code == 200
    assert client.get("/api/maintenance/actions", headers=v_hdr).status_code == 403
    assert client.post("/api/maintenance/backup-db", headers=v_hdr).status_code == 403
    assert client.get("/api/operators", headers=v_hdr).status_code == 403

    # Operator can run backup-db, but cannot run upgrade-app or manage operators
    o_tok = client.post(
        "/api/auth/login",
        json={"username": "soporte_ops", "password": "OperPassword123!"},
    ).json()["access_token"]
    o_hdr = {"Authorization": f"Bearer {o_tok}"}
    monkeypatch.setattr(
        mr,
        "_executor",
        lambda cmd: subprocess.CompletedProcess(cmd, 0, stdout="OK", stderr=""),
    )
    assert client.post("/api/maintenance/backup-db", headers=o_hdr).status_code == 200
    assert client.post("/api/maintenance/upgrade-app", headers=o_hdr).status_code == 403
    assert client.get("/api/operators", headers=o_hdr).status_code == 403

    # Admin can deactivate and delete extra operator
    assert client.patch("/api/operators/monitor1", headers=admin_hdr, json={"is_active": False}).status_code == 200
    assert client.post("/api/auth/login", json={"username": "monitor1", "password": "ViewerPassword123!"}).status_code == 401
    assert client.delete("/api/operators/monitor1", headers=admin_hdr).status_code == 200
