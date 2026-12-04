import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.session import SessionLocal
from app.main import app


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE wizard_progress, dynamic_fields, ticket_categories, "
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


def test_no_preconfigured_departments_and_hot_language_update(db):
    client = TestClient(app)

    # Zero preconfigured catalogs
    assert client.get("/api/v1/catalogs").json() == []

    # Hot-update system settings from es_only to bilingual and back
    res = client.put(
        "/api/v1/system/settings",
        json={
            "organization_name": "Corporativo Norte",
            "language_mode": "bilingual",
            "default_language": "es",
        },
    )
    assert res.status_code == 200
    assert res.json()["organization_name"] == "Corporativo Norte"
    assert res.json()["language_mode"] == "bilingual"

    res2 = client.put(
        "/api/v1/system/settings",
        json={
            "organization_name": "Corporativo Norte",
            "language_mode": "es_only",
            "default_language": "en",  # forced to 'es' when es_only
        },
    )
    assert res2.status_code == 200
    assert res2.json()["default_language"] == "es"


def test_lifecycle_statuses_3h_8h_48h_and_schedule_validation(db):
    client = TestClient(app)
    cat = client.post(
        "/api/v1/catalogs",
        json={"slug": "ti-soporte", "name": "Soporte TI", "department_code": "TI"},
    ).json()
    cat_id = cat["id"]

    # Invalid schedule (start >= end) must return 422
    bad_sched = client.put(
        f"/api/v1/catalogs/{cat_id}/schedule",
        json={
            "timezone": "America/Mexico_City",
            "weekly_hours": {"mon": {"enabled": True, "start": "18:00", "end": "09:00"}},
            "holidays": [],
        },
    )
    assert bad_sched.status_code == 422

    # Valid schedule with holiday
    good_sched = client.put(
        f"/api/v1/catalogs/{cat_id}/schedule",
        json={
            "timezone": "America/Mexico_City",
            "weekly_hours": {
                "mon": {"enabled": True, "start": "08:00", "end": "17:00"},
                "sat": {"enabled": True, "start": "09:00", "end": "13:00"},
            },
            "holidays": [{"date": "2026-12-25", "name": "Navidad"}],
        },
    )
    assert good_sched.status_code == 200
    assert good_sched.json()["configured"] is True

    # Apply 7-status lifecycle template and verify 3h / 8h / 48h / excluded rules
    statuses = client.post(f"/api/v1/catalogs/{cat_id}/statuses/apply-recommended").json()
    by_code = {s["code"]: s for s in statuses}
    assert set(by_code.keys()) == {
        "nuevo",
        "en_progreso",
        "espera_usuario",
        "espera_proveedor",
        "resuelto",
        "cerrado",
        "cancelado",
    }
    assert by_code["espera_usuario"]["clock_behavior"] == "paused"
    assert by_code["espera_usuario"]["followup_trigger_minutes"] == 180
    assert by_code["espera_proveedor"]["clock_behavior"] == "paused"
    assert by_code["espera_proveedor"]["followup_trigger_minutes"] == 480
    assert by_code["resuelto"]["clock_behavior"] == "stopped"
    assert by_code["resuelto"]["auto_close_minutes"] == 2880
    assert by_code["resuelto"]["require_end_user_close"] is True
    assert by_code["cancelado"]["clock_behavior"] == "excluded"


def test_ad_attribute_mapping_and_foolproof_wizard_activation(db):
    client = TestClient(app)
    cat_id = client.post(
        "/api/v1/catalogs",
        json={"slug": "facilities", "name": "Mantenimiento", "department_code": "FAC"},
    ).json()["id"]

    # Foolproof: cannot activate empty catalog
    early_activate = client.post(f"/api/v1/catalogs/{cat_id}/wizard/activate")
    assert early_activate.status_code == 422
    assert len(early_activate.json()["detail"]["missing_items"]) == 5

    # AD attribute field without ad_attribute_name is rejected
    bad_field = client.post(
        f"/api/v1/catalogs/{cat_id}/fields",
        json={
            "field_key": "ext_custom",
            "label": "Sala",
            "field_type": "ad_attribute",
        },
    )
    assert bad_field.status_code == 422

    # Apply recommended AD fields + custom AD attribute
    ad_fields = client.post(f"/api/v1/catalogs/{cat_id}/fields/apply-recommended-ad").json()
    assert {f["ad_attribute_name"] for f in ad_fields} == {
        "manager",
        "physicalDeliveryOfficeName",
        "ipPhone",
        "department",
    }
    custom_field = client.post(
        f"/api/v1/catalogs/{cat_id}/fields",
        json={
            "field_key": "sala_ad",
            "label": "Sala / Piso",
            "field_type": "ad_attribute",
            "ad_attribute_name": "extensionAttribute5",
        },
    )
    assert custom_field.status_code == 201

    # Complete remaining wizard requirements
    client.put(
        f"/api/v1/catalogs/{cat_id}/schedule",
        json={
            "timezone": "America/Mexico_City",
            "weekly_hours": {"mon": {"enabled": True, "start": "08:00", "end": "17:00"}},
            "holidays": [],
        },
    )
    client.post(f"/api/v1/catalogs/{cat_id}/statuses/apply-recommended")
    client.post(f"/api/v1/catalogs/{cat_id}/priorities/apply-recommended")
    client.post(f"/api/v1/catalogs/{cat_id}/categories", json={"name": "General"})
    client.put(
        f"/api/v1/catalogs/{cat_id}/wizard",
        json={
            "current_step": 5,
            "completed_steps": [1, 2, 3, 4, 5],
            "ldap_mode": "deferred_local",
        },
    )

    # Now activation succeeds
    activated = client.post(f"/api/v1/catalogs/{cat_id}/wizard/activate")
    assert activated.status_code == 200
    assert activated.json()["wizard_completed"] is True
    assert activated.json()["is_active"] is True
