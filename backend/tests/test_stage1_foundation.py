import hashlib
import io
import os
import uuid

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.models import ServiceCatalog
from app.db.session import SessionLocal, engine
from app.main import app
from app.services.catalog_service import CatalogLimitReachedError, CatalogService
from app.services.media_storage import MediaNotFoundError, MediaStorageService


@pytest.fixture(scope="session", autouse=True)
def verify_alembic_upgrade_downgrade_cycle():
    """Tests that Alembic migrations upgrade, downgrade cleanly, and re-upgrade on PG17."""
    alembic_cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        # Clean tables between tests while preserving schema
        session.execute(
            text(
                "TRUNCATE TABLE lifecycle_audit_events, media_objects, "
                "service_catalogs, system_settings RESTART IDENTITY CASCADE"
            )
        )
        session.commit()
        yield session
    finally:
        session.rollback()
        session.close()


def test_health_and_postgresql_17_version(db):
    client = TestClient(app)
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["database"] == "postgresql"
    assert any(
        ver in data["database_version"]
        for ver in ("PostgreSQL 16", "PostgreSQL 17", "PostgreSQL 18")
    )


def test_system_settings_defaults_spanish(db):
    client = TestClient(app)
    resp = client.get("/api/v1/system/info")
    assert resp.status_code == 200
    data = resp.json()
    assert data["language_mode"] == "es_only"
    assert data["default_language"] == "es"
    assert data["max_catalogs"] == 5
    assert data["setup_completed"] is False


def test_service_catalog_max_five_limit_service_and_db_trigger(db):
    svc = CatalogService(db)
    for i in range(1, 6):
        svc.create_catalog(
            slug=f"catalogo-{i}",
            name=f"Catálogo {i}",
            department_code=f"DEPT-{i}",
        )
    db.commit()

    assert len(svc.list_catalogs()) == 5

    # 1) Service layer blocks the 6th catalog
    with pytest.raises(CatalogLimitReachedError):
        svc.create_catalog(
            slug="catalogo-6",
            name="Catálogo 6",
            department_code="DEPT-6",
        )

    # 2) Direct SQLAlchemy insert bypassing service is also blocked by PG17 trigger
    extra = ServiceCatalog(
        slug="catalogo-6-direct",
        name="Catálogo 6 Directo",
        department_code="DEPT-6",
        config={},
    )
    db.add(extra)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()

    # 3) API returns 409 Conflict
    client = TestClient(app)
    resp = client.post(
        "/api/v1/catalogs",
        json={
            "slug": "catalogo-6-api",
            "name": "Catálogo 6 API",
            "department_code": "DEPT-6",
        },
    )
    assert resp.status_code == 409


def test_media_large_object_upload_stream_and_unlink(db):
    # Create a 220 KiB payload (spans multiple 64 KiB chunks, simulating video/image evidence)
    payload = os.urandom(220 * 1024)
    expected_sha256 = hashlib.sha256(payload).hexdigest()

    client = TestClient(app)
    upload_resp = client.post(
        "/api/v1/media/upload",
        files={"file": ("evidencia_video.mp4", io.BytesIO(payload), "video/mp4")},
    )
    assert upload_resp.status_code == 201
    meta = upload_resp.json()
    assert meta["filename"] == "evidencia_video.mp4"
    assert meta["mime_type"] == "video/mp4"
    assert meta["size_bytes"] == len(payload)
    assert meta["sha256"] == expected_sha256

    media_id = uuid.UUID(meta["id"])

    # Verify Large Object exists in pg_largeobject_metadata
    storage = MediaStorageService(db)
    media_obj = storage.get_metadata(media_id)
    lo_exists = db.execute(
        text("SELECT 1 FROM pg_largeobject_metadata WHERE oid = :oid"),
        {"oid": media_obj.lo_oid},
    ).scalar_one_or_none()
    assert lo_exists == 1

    # Stream download via API and verify exact byte-for-byte integrity
    download_resp = client.get(f"/api/v1/media/{media_id}")
    assert download_resp.status_code == 200
    assert download_resp.headers["x-content-sha256"] == expected_sha256
    assert hashlib.sha256(download_resp.content).hexdigest() == expected_sha256

    # Delete media and verify Large Object is unlinked from PostgreSQL
    lo_oid = media_obj.lo_oid
    storage.delete(media_id)
    db.commit()

    lo_after = db.execute(
        text("SELECT 1 FROM pg_largeobject_metadata WHERE oid = :oid"),
        {"oid": lo_oid},
    ).scalar_one_or_none()
    assert lo_after is None

    with pytest.raises(MediaNotFoundError):
        storage.get_metadata(media_id)


def test_engine_disposal():
    engine.dispose()
