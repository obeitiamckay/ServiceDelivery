import json
import logging
import uuid

from fastapi.testclient import TestClient

from app.core.logging import setup_logging
from app.core.security import create_access_token
from app.main import app
from app.services.catalog_service import CatalogService


def test_structured_json_logging_rotation_and_unhandled_exception_traceback(tmp_path, monkeypatch):
    log_dir = tmp_path / "logs"
    logger = setup_logging(
        "servicedelivery-api",
        "servicedelivery-api.jsonl",
        log_dir_override=str(log_dir),
        max_bytes_override=400,
        backup_count_override=20,
    )

    fake_uid = uuid.uuid4()
    token = create_access_token(user_id=fake_uid, upn="obs@empresa.com")

    client = TestClient(app, raise_server_exceptions=False)
    r_ok = client.get(
        "/api/v1/health",
        headers={"Authorization": f"Bearer {token}", "X-Request-ID": "req-obs-123"},
    )
    assert r_ok.status_code == 200
    assert r_ok.headers["X-Request-ID"] == "req-obs-123"

    # Simulate an unhandled exception inside a real /api/v1 endpoint
    def boom(_self):
        raise RuntimeError("Falla simulada de prueba")

    monkeypatch.setattr(CatalogService, "get_or_create_system_settings", boom)

    r_err = client.get(
        "/api/v1/system/info",
        headers={"Authorization": f"Bearer {token}", "X-Request-ID": "req-boom-999"},
    )
    assert r_err.status_code == 500
    assert r_err.json()["request_id"] == "req-boom-999"

    # Trigger rotation with extra info logs
    for i in range(10):
        logger.info("Evento de rotación %s", i)
    for h in logging.getLogger().handlers:
        h.flush()

    log_files = sorted(log_dir.glob("servicedelivery-api.jsonl*"))
    assert len(log_files) >= 2  # Rotation occurred

    records = []
    for lf in log_files:
        for line in lf.read_text(encoding="utf-8").splitlines():
            if line.strip():
                records.append(json.loads(line))

    boom_records = [r for r in records if r.get("request_id") == "req-boom-999"]
    assert len(boom_records) == 1
    rec = boom_records[0]
    assert rec["level"] == "ERROR"
    assert rec["service"] == "servicedelivery-api"
    assert rec["user_id"] == str(fake_uid)
    assert "RuntimeError: Falla simulada de prueba" in rec["traceback"]
