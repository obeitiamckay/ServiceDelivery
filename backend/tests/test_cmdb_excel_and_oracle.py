import io
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import select, text

from app.db.models import CmdbAsset, CmdbAssetType, CmdbOracleDbConfig, User
from app.db.session import SessionLocal
from app.main import app
from app.services.autoconfig_service import export_autoconfig, import_autoconfig
from app.services.cmdb_import_service import validate_readonly_oracle_sql


def _clean_db(session):
    session.execute(
        text(
            "TRUNCATE TABLE cmdb_oracle_db_configs, cmdb_license_assignments, cmdb_licenses, "
            "cmdb_ci_relations, asset_ticket_links, cmdb_assets, cmdb_asset_types, "
            "kb_articles, ticket_escalation_logs, escalation_rules, "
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


def _make_excel_bytes(rows: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_validate_readonly_oracle_sql_blocks_mutations():
    clean = validate_readonly_oracle_sql("  SELECT CO_ACTIVO, DESCRIPCION FROM AF_ACTIVO ;  ")
    assert clean == "SELECT CO_ACTIVO, DESCRIPCION FROM AF_ACTIVO"

    cte = validate_readonly_oracle_sql(
        "WITH base AS (SELECT 1 AS id FROM DUAL) SELECT id FROM base"
    )
    assert cte.startswith("WITH base")

    for forbidden in [
        "DELETE FROM AF_ACTIVO",
        "UPDATE AF_ACTIVO SET ESTADO = 'F'",
        "INSERT INTO AF_ACTIVO VALUES (1)",
        "DROP TABLE AF_ACTIVO",
        "TRUNCATE TABLE AF_ACTIVO",
        "SELECT * FROM AF_ACTIVO; DROP TABLE AF_ACTIVO",
        "ALTER TABLE AF_ACTIVO ADD x INT",
        "EXEC sp_something",
    ]:
        with pytest.raises(ValueError):
            validate_readonly_oracle_sql(forbidden)


def test_cmdb_excel_template_preview_import_and_idempotency(db):
    client = TestClient(app)
    cat_id, hdr = _bootstrap_admin(client)

    # 1. Download template
    tpl = client.get(f"/api/v1/catalogs/{cat_id}/cmdb/excel/template", headers=hdr)
    assert tpl.status_code == 200
    wb = load_workbook(io.BytesIO(tpl.content))
    assert "Activos_CMDB" in wb.sheetnames
    assert "Instrucciones" in wb.sheetnames

    # 2. Reject invalid file extension
    bad_ext = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/excel/preview",
        headers=hdr,
        files={"file": ("activos.csv", b"a,b\n1,2\n", "text/csv")},
    )
    assert bad_ext.status_code == 422

    # 3. Preview & import custom Excel with 2 valid rows + 1 invalid row
    xlsx_bytes = _make_excel_bytes(
        [
            [
                "codigo",
                "nombre",
                "tipo",
                "estado",
                "serie",
                "ubicacion",
                "proveedor",
                "responsable",
                "marca",
                "modelo",
                "ip_address",
            ],
            [
                "PC-001",
                "Dell OptiPlex 7010",
                "CPU",
                "activo",
                "SN-DELL-01",
                "Contabilidad",
                "Dell Panama",
                "admin@mayszl.com",
                "DELL",
                "OptiPlex 7010",
                "10.10.105.51",
            ],
            [
                "SW-001",
                "Cisco Catalyst 9300",
                "Switch Catalyst",
                "en reparacion",
                "SN-CISCO-99",
                "Data Center",
                "Cisco",
                "Usuario No Registrado",
                "CISCO",
                "C9300",
                "10.10.100.2",
            ],
            [
                "",
                "Fila sin codigo",
                "CPU",
                "activo",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
            ],
        ]
    )

    prev = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/excel/preview",
        headers=hdr,
        files={
            "file": (
                "inventario.xlsx",
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert prev.status_code == 200
    pdata = prev.json()
    assert pdata["total_valid"] == 2
    assert pdata["will_create"] == 2
    assert pdata["will_update"] == 0
    assert pdata["error_count"] == 1

    imp1 = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/excel/import",
        headers=hdr,
        files={
            "file": (
                "inventario.xlsx",
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert imp1.status_code == 200
    assert imp1.json()["created"] == 2
    assert imp1.json()["updated"] == 0
    assert imp1.json()["error_count"] == 1

    db.expire_all()
    pc = db.scalar(select(CmdbAsset).where(CmdbAsset.asset_tag == "PC-001"))
    sw = db.scalar(select(CmdbAsset).where(CmdbAsset.asset_tag == "SW-001"))
    admin_user = db.scalar(select(User).where(User.upn == "admin@mayszl.com"))
    assert pc is not None and sw is not None
    assert pc.owner_user_id == admin_user.id
    assert pc.attributes["marca"] == "DELL"
    assert pc.attributes["ip_address"] == "10.10.105.51"
    assert sw.status == "mantenimiento"
    assert sw.attributes["responsable_excel"] == "Usuario No Registrado"

    # 4. Re-import is idempotent (updates instead of duplicating)
    imp2 = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/excel/import",
        headers=hdr,
        files={
            "file": (
                "inventario.xlsx",
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert imp2.status_code == 200
    assert imp2.json()["created"] == 0
    assert imp2.json()["updated"] == 2


def test_oracle_db_connector_crud_preview_sync_and_autoconfig(db):
    client = TestClient(app)
    cat_id, hdr = _bootstrap_admin(client)

    # 1. Reject mutating SQL on create
    bad = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/oracle-db",
        headers=hdr,
        json={
            "name": "Oracle Malo",
            "host": "10.10.105.60",
            "port": 1521,
            "service_name": "MAYS",
            "username": "readonly_user",
            "password": "secret",
            "sql_query": "DELETE FROM ACTIVO_FIJO.AF_ACTIVO",
        },
    )
    assert bad.status_code == 422

    # 2. Fetch defaults & create valid connector
    defs = client.get(f"/api/v1/catalogs/{cat_id}/cmdb/oracle-db/defaults", headers=hdr)
    assert defs.status_code == 200
    default_sql = defs.json()["sql_query"]

    created = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/oracle-db",
        headers=hdr,
        json={
            "name": "Oracle Activo Fijo MAYS",
            "host": "10.10.105.60",
            "port": 1521,
            "service_name": "MAYS",
            "use_thick_mode": True,
            "instant_client_dir": "/opt/oracle/instantclient_19",
            "username": "obeitia",
            "password": "SuperSecretPassword!",
            "sql_query": default_sql,
            "auto_sync_enabled": True,
            "sync_interval_minutes": 360,
        },
    )
    assert created.status_code == 201
    cfg_data = created.json()
    cfg_id = cfg_data["id"]
    assert cfg_data["has_password"] is True
    assert "password" not in cfg_data

    # 3. Mock Oracle connection for test_and_preview + sync_from_oracle
    mock_columns = [
        ("ASSET_TAG",),
        ("NAME",),
        ("ASSET_TYPE",),
        ("CLASE",),
        ("STATUS",),
        ("SERIAL_NUMBER",),
        ("LOCATION",),
        ("VENDOR",),
        ("OWNER_NAME",),
        ("OWNER_EMAIL",),
        ("OWNER_USERNAME",),
        ("PURCHASE_DATE",),
        ("WARRANTY_MONTHS",),
        ("ERP_EXTERNAL_ID",),
        ("MARCA",),
        ("MODELO",),
        ("MAC_ADDRESS",),
        ("FACTURA",),
        ("REPARACIONES_COUNT",),
        ("ULTIMA_REPARACION_FECHA",),
        ("NOTES",),
    ]
    mock_rows = [
        (
            "9608",
            "CPU DELL OPTIPLEX 3090",
            "CPU",
            "EQUIPOS DE COMPUTACION",
            "A",
            "93BXQN3",
            "SISTEMAS",
            "DELL PANAMA",
            "NOMBRE COMPLETO DISTINTO",
            "admin@mayszl.com",
            "admin",
            datetime(2024, 5, 10),
            36,
            "9608",
            "DELL",
            "OPTIPLEX 3090",
            "AA:BB:CC:DD:EE:01",
            "23523",
            2,
            datetime(2025, 10, 1),
            "Equipo de pruebas",
        ),
        (
            "9609",
            "RADIO MOTOROLA EP450",
            "RADIOS DE COMUNICACION",
            "EQUIPOS DE COMUNICACION",
            "R",
            "MOT-8812",
            "SEGURIDAD",
            "MOTOROLA",
            "Juan Perez",
            None,
            None,
            datetime(2023, 3, 1),
            12,
            "9609",
            "MOTOROLA",
            "EP450",
            None,
            "23415",
            0,
            None,
            "En taller de reparación",
        ),
    ]

    mock_cursor = MagicMock()
    mock_cursor.description = mock_columns
    mock_cursor.fetchmany.return_value = mock_rows
    mock_cursor.fetchall.return_value = mock_rows

    mock_conn = MagicMock()
    mock_conn.version = "11.2.0.4.0"
    mock_conn.cursor.return_value = mock_cursor

    with patch(
        "app.services.cmdb_import_service.default_oracle_connection_factory",
        return_value=mock_conn,
    ):
        t_res = client.post(
            "/api/v1/cmdb/oracle-db/test",
            headers=hdr,
            json={"config_id": cfg_id, "limit": 5},
        )
        assert t_res.status_code == 200
        assert t_res.json()["ok"] is True
        assert t_res.json()["db_version"] == "11.2.0.4.0"
        assert len(t_res.json()["sample_rows"]) == 2

        s1 = client.post(f"/api/v1/cmdb/oracle-db/{cfg_id}/sync", headers=hdr)
        assert s1.status_code == 200
        assert s1.json()["created"] == 2
        assert s1.json()["updated"] == 0

        # Second sync is idempotent
        s2 = client.post(f"/api/v1/cmdb/oracle-db/{cfg_id}/sync", headers=hdr)
        assert s2.status_code == 200
        assert s2.json()["created"] == 0
        assert s2.json()["updated"] == 2

    db.expire_all()
    a1 = db.scalar(select(CmdbAsset).where(CmdbAsset.asset_tag == "9608"))
    a2 = db.scalar(select(CmdbAsset).where(CmdbAsset.asset_tag == "9609"))
    assert a1 is not None and a2 is not None
    assert a1.status == "activo"
    assert a1.owner_user_id is not None  # matched via OWNER_EMAIL even when name differs
    assert a1.warranty_expires_at is not None and a1.warranty_expires_at.year == 2027
    assert a1.attributes["marca"] == "DELL"
    assert a1.attributes["reparaciones_count"] == 2
    assert a2.status == "mantenimiento"
    assert a2.attributes["responsable_oracle"] == "Juan Perez"
    assert db.scalar(select(CmdbAssetType).where(CmdbAssetType.code == "cpu")) is not None

    # List endpoint exposes owner_name, purchase_date & warranty_expires_at
    listed = client.get(f"/api/v1/catalogs/{cat_id}/cmdb/assets", headers=hdr)
    assert listed.status_code == 200
    by_tag = {row["asset_tag"]: row for row in listed.json()}
    assert by_tag["9608"]["owner_name"] == "Admin Global"
    assert by_tag["9608"]["purchase_date"] is not None
    assert by_tag["9608"]["warranty_expires_at"] is not None

    # Export Excel endpoint returns valid .xlsx with filtered assets
    exp = client.get(
        f"/api/v1/catalogs/{cat_id}/cmdb/excel/export?only_with_mac=true", headers=hdr
    )
    assert exp.status_code == 200
    wb_exp = load_workbook(io.BytesIO(exp.content))
    ws_exp = wb_exp.active
    assert ws_exp.max_row == 2  # header + 1 asset with MAC (9608)

    # 4. Autoconfig export (with & without secrets) and clean re-import
    exported_full = export_autoconfig(db, include_secrets=True)
    exported_clean = export_autoconfig(db, include_secrets=False)
    assert exported_full["catalogs"][0]["cmdb_oracle_db_configs"][0]["password"] == "SuperSecretPassword!"
    assert exported_clean["catalogs"][0]["cmdb_oracle_db_configs"][0]["password"] == ""

    _clean_db(db)
    import_autoconfig(db, exported_full, run_ad_sync=False)
    restored = db.scalar(
        select(CmdbOracleDbConfig).where(CmdbOracleDbConfig.name == "Oracle Activo Fijo MAYS")
    )
    assert restored is not None
    assert restored.host == "10.10.105.60"
    assert restored.service_name == "MAYS"
    assert restored.password == "SuperSecretPassword!"
    assert restored.auto_sync_enabled is True
