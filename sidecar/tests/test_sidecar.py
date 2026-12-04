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
    log_dir.mkdir()
    monkeypatch.setenv("LOG_DIR", str(log_dir))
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

    bad = client.post("/api/auth/login", json={"username": "ops_admin", "password": "wrong"})
    assert bad.status_code == 401


def test_sidecar_infra_log_analysis_and_safe_maintenance(sidecar_env, monkeypatch):
    log_dir: Path = sidecar_env
    # Write sample structured JSON logs with DB & LDAP errors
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
    ]
    (log_dir / "servicedelivery-api.jsonl").write_text(
        "\n".join(json.dumps(x) for x in sample_logs) + "\n", encoding="utf-8"
    )

    client = TestClient(app)
    token = client.post(
        "/api/auth/login",
        json={"username": "ops_admin", "password": "SecretOps123!"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 1) Infrastructure metrics & health
    snap = client.get("/api/infra/snapshot", headers=headers)
    assert snap.status_code == 200
    assert "cpu_percent" in snap.json()["metrics"]
    assert "memory" in snap.json()["metrics"]
    assert "disk_root" in snap.json()["metrics"]

    # 2) Log analyzer filtering + remediation insights
    logs_resp = client.get("/api/logs?level=ERROR", headers=headers)
    assert logs_resp.status_code == 200
    data = logs_resp.json()
    assert data["total_returned"] == 2
    insight_ids = {i["pattern_id"] for i in data["insights"]}
    assert {"db_connection", "ldap_tls"}.issubset(insight_ids)

    # 3) Safe allowlisted maintenance execution + audit trail
    executed: list[list[str]] = []

    def fake_exec(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        executed.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="Backup OK", stderr="")

    monkeypatch.setattr(mr, "_executor", fake_exec)

    maint_resp = client.post("/api/maintenance/backup-db", headers=headers)
    assert maint_resp.status_code == 200
    assert maint_resp.json()["returncode"] == 0
    assert maint_resp.json()["stdout"] == "Backup OK"
    assert len(executed) == 1

    # Unknown action rejected
    with pytest.raises(KeyError):
        mr.execute_allowlisted_action("rm_rf_root", operator="ops_admin")

    # Audit log recorded
    audit_resp = client.get("/api/maintenance/actions", headers=headers).json()
    assert len(audit_resp["audit"]) == 1
    assert audit_resp["audit"][0]["operator"] == "ops_admin"
    assert audit_resp["audit"][0]["action_id"] == "backup_db"
