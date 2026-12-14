"""CMDB Bulk Excel (.xlsx) Import and Read-Only Direct Oracle DB Synchronization Services."""

from __future__ import annotations

import io
import os
import re
import unicodedata
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import CmdbAsset, CmdbAssetType, CmdbOracleDbConfig, User

# Recommended editable SQL template for MaysZL ACTIVO_FIJO (2019+, active & in repair, excluding bajas)
DEFAULT_ORACLE_SQL_TEMPLATE = """SELECT
    TO_CHAR(a.no_activo) AS asset_tag,
    TRIM(REPLACE(REPLACE(a.descripcion, CHR(10), ' '), CHR(13), ' ')) AS name,
    NVL(tc.tipo, c.descripcion) AS asset_type,
    c.descripcion AS clase,
    tc.tipo AS subtipo,
    a.marca AS marca,
    a.modelo AS modelo,
    a.no_serie AS serial_number,
    a.codigo_mac AS mac_address,
    a.estado AS status,
    NVL(a.ind_sol_baja, 'N') AS ind_sol_baja,
    d.descripcion AS location,
    TRIM(e.nombre || ' ' || e.apellido) AS owner_name,
    e.e_mail AS owner_email,
    e.username AS owner_username,
    a.entregado AS entregado,
    a.fecha_entregado AS fecha_entregado,
    p.nombre AS vendor,
    a.fecha_compra AS purchase_date,
    a.periodo_garantia AS warranty_months,
    a.no_factura AS factura,
    a.referencias AS referencias,
    a.costo AS costo,
    a.no_activo_padre AS activo_padre,
    NVL(rep.reparaciones_count, 0) AS reparaciones_count,
    rep.ultima_reparacion_fecha AS ultima_reparacion_fecha,
    TO_CHAR(a.no_activo) AS erp_external_id,
    a.observaciones AS notes
FROM ACTIVO_FIJO.AF_ACTIVO a
LEFT JOIN ACTIVO_FIJO.AF_CLASE c
       ON c.co_clase = a.co_clase
LEFT JOIN ACTIVO_FIJO.AF_TIPO_CLASES tc
       ON tc.co_clase = a.co_clase AND tc.tipo_clase = a.tipo_clase
LEFT JOIN MAYS.DEPARTAMENTO d
       ON d.no_cia = a.no_cia AND d.co_departamento = a.co_departamento
LEFT JOIN MAYS.EMPLEADO e
       ON e.no_cia = a.no_cia AND e.co_empleado = NVL(a.co_empleado_entregado, a.co_empleado)
LEFT JOIN ACTIVO_FIJO.AF_PROVEEDOR p
       ON TO_CHAR(p.no_prove) = TO_CHAR(a.co_proveedor)
LEFT JOIN (
    SELECT no_cia, no_activo, COUNT(*) AS reparaciones_count, MAX(fecha_ingreso) AS ultima_reparacion_fecha
    FROM ACTIVO_FIJO.AF_REPARACION
    GROUP BY no_cia, no_activo
) rep
       ON rep.no_cia = a.no_cia AND rep.no_activo = a.no_activo
WHERE a.co_clase IN (5, 11, 13, 21)
  AND a.fecha_compra >= DATE '2019-01-01'
  AND a.estado IN ('A', 'R')
  AND a.fecha_salida IS NULL
  AND NVL(a.ind_sol_baja, 'N') <> 'S'"""

DEFAULT_ORACLE_COLUMN_MAPPING: dict[str, str] = {
    "asset_tag": "ASSET_TAG",
    "name": "NAME",
    "asset_type_code": "ASSET_TYPE",
    "serial_number": "SERIAL_NUMBER",
    "status": "STATUS",
    "location": "LOCATION",
    "vendor": "VENDOR",
    "owner_name": "OWNER_NAME",
    "owner_email": "OWNER_EMAIL",
    "owner_username": "OWNER_USERNAME",
    "purchase_date": "PURCHASE_DATE",
    "warranty_months": "WARRANTY_MONTHS",
    "erp_external_id": "ERP_EXTERNAL_ID",
    "notes": "NOTES",
}

DEFAULT_ORACLE_STATUS_MAPPING: dict[str, str] = {
    "A": "activo",
    "ACTIVO": "activo",
    "R": "mantenimiento",
    "REPARACION": "mantenimiento",
    "MANTENIMIENTO": "mantenimiento",
    "F": "retirado",
    "BAJA": "retirado",
    "RETIRADO": "retirado",
}

_FORBIDDEN_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|EXEC|EXECUTE|BEGIN|DECLARE|CALL|COMMIT|ROLLBACK|LOCK)\b",
    re.IGNORECASE,
)
_SQL_LINE_COMMENT_RE = re.compile(r"--[^\n]*")
_SQL_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_ORACLE_THICK_INITIALIZED = False


def validate_readonly_oracle_sql(sql: str) -> str:
    """Strictly validates that an Oracle query is read-only (SELECT / WITH only, no DDL/DML)."""
    raw = (sql or "").strip()
    if not raw:
        raise ValueError("La consulta SQL no puede estar vacía.")
    # Allow a single trailing semicolon cleanly, strip it so subquery wrapping works
    if raw.endswith(";"):
        raw = raw[:-1].strip()
    if ";" in raw:
        raise ValueError("Por seguridad solo se permite una única consulta SELECT (sin ';').")
    cleaned = _SQL_BLOCK_COMMENT_RE.sub(" ", raw)
    cleaned = _SQL_LINE_COMMENT_RE.sub(" ", cleaned).strip()
    upper_start = cleaned.upper()
    if not (upper_start.startswith("SELECT ") or upper_start.startswith("SELECT\n") or upper_start.startswith("WITH ") or upper_start.startswith("WITH\n")):
        raise ValueError("Solo se permiten consultas de lectura que inicien con SELECT o WITH.")
    # Mask single-quoted string literals before keyword scanning
    no_strings = re.sub(r"'([^']|'')*'", "''", cleaned)
    bad = _FORBIDDEN_SQL_RE.search(no_strings)
    if bad:
        raise ValueError(
            f"Consulta rechazada por política de solo lectura: palabra reservada '{bad.group(1).upper()}' no permitida."
        )
    return raw


def _slugify_code(value: str, default: str = "equipo") -> str:
    txt = unicodedata.normalize("NFKD", str(value or "").strip())
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    txt = re.sub(r"[^a-zA-Z0-9]+", "_", txt).strip("_").lower()
    return (txt or default)[:64]


def _normalize_name(value: str) -> str:
    txt = unicodedata.normalize("NFKD", str(value or "").strip().lower())
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", txt)


def _parse_date(val: Any) -> datetime | None:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if isinstance(val, date):
        return datetime(val.year, val.month, val.day, tzinfo=timezone.utc)
    s = str(val).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(s[:19], fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _ensure_asset_type(
    db: Session,
    catalog_id: uuid.UUID,
    existing_types: dict[str, CmdbAssetType],
    raw_type: str | None,
) -> str:
    label = (raw_type or "Equipo").strip()[:120] or "Equipo"
    code = _slugify_code(label, default="equipo")
    if code not in existing_types:
        at = CmdbAssetType(
            catalog_id=catalog_id,
            code=code,
            name=label,
            fields_schema=[],
        )
        db.add(at)
        db.flush()
        existing_types[code] = at
    return code


def _build_user_lookup(
    db: Session,
) -> tuple[dict[str, uuid.UUID], dict[str, uuid.UUID], dict[str, uuid.UUID]]:
    by_email: dict[str, uuid.UUID] = {}
    by_username: dict[str, uuid.UUID] = {}
    by_name: dict[str, uuid.UUID] = {}
    for u in db.scalars(select(User).where(User.is_active.is_(True))):
        if u.email:
            em = u.email.strip().lower()
            by_email[em] = u.id
            if "@" in em:
                by_username.setdefault(em.split("@", 1)[0], u.id)
        if u.upn:
            up = u.upn.strip().lower()
            by_email[up] = u.id
            if "@" in up:
                by_username.setdefault(up.split("@", 1)[0], u.id)
        if u.username:
            by_username[u.username.strip().lower()] = u.id
        if u.display_name:
            by_name[_normalize_name(u.display_name)] = u.id
    return by_email, by_username, by_name


def _serialize_cell(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, (int, float, bool)):
        return val
    return str(val).strip()


def default_oracle_connection_factory(cfg: CmdbOracleDbConfig) -> Any:
    global _ORACLE_THICK_INITIALIZED
    import oracledb

    if cfg.use_thick_mode and not _ORACLE_THICK_INITIALIZED:
        lib_dir = (cfg.instant_client_dir or "").strip() or "/opt/oracle/instantclient_19"
        if os.path.isdir(lib_dir):
            oracledb.init_oracle_client(lib_dir=lib_dir)
            _ORACLE_THICK_INITIALIZED = True
        else:
            try:
                oracledb.init_oracle_client()
                _ORACLE_THICK_INITIALIZED = True
            except Exception as exc:
                raise RuntimeError(
                    f"No se encontró Oracle Instant Client en '{lib_dir}' para modo Thick (requerido para Oracle 11g): {exc}"
                ) from exc

    if cfg.service_name:
        dsn = oracledb.makedsn(cfg.host.strip(), int(cfg.port or 1521), service_name=cfg.service_name.strip())
    elif cfg.sid:
        dsn = oracledb.makedsn(cfg.host.strip(), int(cfg.port or 1521), sid=cfg.sid.strip())
    else:
        raise ValueError("Debe especificar Service Name o SID de Oracle.")

    return oracledb.connect(
        user=cfg.username.strip(),
        password=cfg.password or "",
        dsn=dsn,
    )


class OracleCmdbService:
    def __init__(
        self,
        connection_factory: Callable[[CmdbOracleDbConfig], Any] | None = None,
    ) -> None:
        self.connection_factory = connection_factory or default_oracle_connection_factory

    def test_and_preview(self, cfg: CmdbOracleDbConfig, *, limit: int = 8) -> dict[str, Any]:
        clean_sql = validate_readonly_oracle_sql(cfg.sql_query)
        conn = self.connection_factory(cfg)
        try:
            db_version = str(getattr(conn, "version", "Oracle"))
            cur = conn.cursor()
            try:
                wrapped = f"SELECT * FROM ({clean_sql}) WHERE ROWNUM <= :lim"
                cur.execute(wrapped, {"lim": max(1, min(int(limit), 25))})
                columns = [str(d[0]) for d in (cur.description or [])]
                rows = [
                    {col: _serialize_cell(val) for col, val in zip(columns, row)}
                    for row in cur.fetchall()
                ]
            finally:
                cur.close()
            return {
                "ok": True,
                "db_version": db_version,
                "columns": columns,
                "sample_rows": rows,
                "preview_count": len(rows),
            }
        finally:
            conn.close()

    def sync_from_oracle(self, db: Session, cfg: CmdbOracleDbConfig) -> dict[str, Any]:
        clean_sql = validate_readonly_oracle_sql(cfg.sql_query)
        mapping = {**DEFAULT_ORACLE_COLUMN_MAPPING, **(cfg.column_mapping or {})}
        status_map = {
            str(k).strip().upper(): str(v).strip().lower()
            for k, v in ({**DEFAULT_ORACLE_STATUS_MAPPING, **(cfg.status_mapping or {})}).items()
        }

        existing_types = {
            t.code: t
            for t in db.scalars(
                select(CmdbAssetType).where(CmdbAssetType.catalog_id == cfg.catalog_id)
            )
        }
        by_email, by_username, by_name = _build_user_lookup(db)

        created = 0
        updated = 0
        skipped = 0
        total_rows = 0

        conn = self.connection_factory(cfg)
        try:
            cur = conn.cursor()
            try:
                cur.execute(clean_sql)
                raw_cols = [str(d[0]) for d in (cur.description or [])]
                col_upper = {c.upper(): idx for idx, c in enumerate(raw_cols)}

                def _get(row_tuple: tuple[Any, ...], map_key: str) -> Any:
                    col_name = (mapping.get(map_key) or "").strip().upper()
                    if not col_name or col_name not in col_upper:
                        return None
                    return row_tuple[col_upper[col_name]]

                mapped_upper_cols = {
                    (v or "").strip().upper() for v in mapping.values() if v
                }

                # Preload existing assets by asset_tag and erp_external_id for idempotent upsert
                all_existing = list(db.scalars(select(CmdbAsset)))
                existing_assets = {a.asset_tag: a for a in all_existing}
                existing_by_erp = {
                    (str(a.catalog_id), a.erp_external_id): a
                    for a in all_existing
                    if a.erp_external_id
                }

                for row in cur.fetchall():
                    total_rows += 1
                    raw_tag = _get(row, "asset_tag")
                    raw_name = _get(row, "name")
                    tag = str(raw_tag or "").strip()[:64]
                    name = str(raw_name or "").strip()[:150]
                    if not tag or not name:
                        skipped += 1
                        continue

                    raw_type = _get(row, "asset_type_code")
                    type_code = _ensure_asset_type(
                        db, cfg.catalog_id, existing_types, str(raw_type or "Equipo")
                    )

                    raw_status = str(_get(row, "status") or "A").strip().upper()
                    norm_status = status_map.get(raw_status, "activo")
                    if norm_status not in ("activo", "mantenimiento", "retirado"):
                        norm_status = "activo"

                    serial = str(_get(row, "serial_number") or "").strip()[:128] or None
                    location = str(_get(row, "location") or "").strip()[:150] or None
                    vendor = str(_get(row, "vendor") or "").strip()[:150] or None
                    erp_id = str(_get(row, "erp_external_id") or "").strip()[:128] or None
                    notes = str(_get(row, "notes") or "").strip() or None
                    purchase_dt = _parse_date(_get(row, "purchase_date"))

                    warranty_dt = _parse_date(_get(row, "warranty_expires_at"))
                    if warranty_dt is None and purchase_dt is not None:
                        w_months = _get(row, "warranty_months")
                        try:
                            wm_int = int(w_months) if w_months is not None and str(w_months).strip() else 0
                            if wm_int > 0:
                                warranty_dt = purchase_dt + timedelta(days=30 * wm_int)
                        except (ValueError, TypeError):
                            pass

                    owner_raw = str(_get(row, "owner_name") or "").strip()
                    owner_email_raw = str(_get(row, "owner_email") or "").strip().lower()
                    owner_user_raw = str(_get(row, "owner_username") or "").strip().lower()
                    owner_id = None
                    if owner_email_raw:
                        owner_id = by_email.get(owner_email_raw)
                        if owner_id is None and "@" in owner_email_raw:
                            owner_id = by_username.get(owner_email_raw.split("@", 1)[0])
                    if owner_id is None and owner_user_raw:
                        owner_id = by_username.get(owner_user_raw)
                    if owner_id is None and owner_raw:
                        owner_id = (
                            by_email.get(owner_raw.lower())
                            or by_username.get(owner_raw.lower())
                            or by_name.get(_normalize_name(owner_raw))
                        )

                    extra_attrs: dict[str, Any] = {"source": "oracle_db", "oracle_config": cfg.name}
                    if owner_raw:
                        extra_attrs["responsable_oracle"] = owner_raw
                    if owner_email_raw:
                        extra_attrs["owner_email_oracle"] = owner_email_raw
                    if owner_user_raw:
                        extra_attrs["owner_username_oracle"] = owner_user_raw
                    for idx, cname in enumerate(raw_cols):
                        cu = cname.upper()
                        if cu in mapped_upper_cols:
                            continue
                        val = _serialize_cell(row[idx])
                        if val is not None and val != "":
                            extra_attrs[cname.lower()] = val

                    asset = (
                        existing_by_erp.get((str(cfg.catalog_id), erp_id))
                        if erp_id
                        else None
                    ) or existing_assets.get(tag)
                    if asset is None:
                        asset = CmdbAsset(
                            catalog_id=cfg.catalog_id,
                            asset_tag=tag,
                            name=name,
                            asset_type_code=type_code,
                            status=norm_status,
                            serial_number=serial,
                            erp_external_id=erp_id,
                            owner_user_id=owner_id,
                            vendor=vendor,
                            location=location,
                            purchase_date=purchase_dt,
                            warranty_expires_at=warranty_dt,
                            notes=notes,
                            attributes=extra_attrs,
                        )
                        db.add(asset)
                        existing_assets[tag] = asset
                        if erp_id:
                            existing_by_erp[(str(cfg.catalog_id), erp_id)] = asset
                        created += 1
                    else:
                        if asset.asset_tag != tag and tag not in existing_assets:
                            old_tag = asset.asset_tag
                            asset.asset_tag = tag
                            existing_assets.pop(old_tag, None)
                            existing_assets[tag] = asset
                        asset.name = name
                        asset.asset_type_code = type_code
                        asset.status = norm_status
                        if serial is not None:
                            asset.serial_number = serial
                        if erp_id is not None:
                            asset.erp_external_id = erp_id
                        if owner_id is not None:
                            asset.owner_user_id = owner_id
                        if vendor is not None:
                            asset.vendor = vendor
                        if location is not None:
                            asset.location = location
                        if purchase_dt is not None:
                            asset.purchase_date = purchase_dt
                        if warranty_dt is not None:
                            asset.warranty_expires_at = warranty_dt
                        if notes is not None:
                            asset.notes = notes
                        asset.attributes = {**(asset.attributes or {}), **extra_attrs}
                        updated += 1
            finally:
                cur.close()
        finally:
            conn.close()

        now = datetime.now(timezone.utc)
        summary = {
            "total_rows": total_rows,
            "created": created,
            "updated": updated,
            "skipped": skipped,
            "synced_at": now.isoformat(),
        }
        cfg.last_sync_at = now
        cfg.last_sync_summary = summary
        db.flush()
        return summary


# ---------------------------------------------------------------------------
# Bulk Excel (.xlsx) Import for CMDB
# ---------------------------------------------------------------------------

_EXCEL_HEADER_ALIASES: dict[str, str] = {
    "asset_tag": "asset_tag",
    "codigo": "asset_tag",
    "codigo_activo": "asset_tag",
    "placa": "asset_tag",
    "etiqueta": "asset_tag",
    "tag": "asset_tag",
    "name": "name",
    "nombre": "name",
    "descripcion": "name",
    "equipo": "name",
    "asset_type_code": "asset_type_code",
    "tipo": "asset_type_code",
    "tipo_activo": "asset_type_code",
    "clase": "asset_type_code",
    "status": "status",
    "estado": "status",
    "serial_number": "serial_number",
    "serie": "serial_number",
    "no_serie": "serial_number",
    "numero_serie": "serial_number",
    "location": "location",
    "ubicacion": "location",
    "departamento": "location",
    "sede": "location",
    "vendor": "vendor",
    "proveedor": "vendor",
    "owner_email": "owner_email",
    "responsable": "owner_email",
    "propietario": "owner_email",
    "correo_responsable": "owner_email",
    "criticality": "criticality",
    "criticidad": "criticality",
    "is_business_service": "is_business_service",
    "servicio_negocio": "is_business_service",
    "purchase_date": "purchase_date",
    "fecha_compra": "purchase_date",
    "warranty_expires_at": "warranty_expires_at",
    "fin_garantia": "warranty_expires_at",
    "notes": "notes",
    "notas": "notes",
    "observaciones": "notes",
}

_STATUS_NORMALIZER: dict[str, str] = {
    "activo": "activo",
    "a": "activo",
    "en servicio": "activo",
    "operativo": "activo",
    "mantenimiento": "mantenimiento",
    "r": "mantenimiento",
    "reparacion": "mantenimiento",
    "en reparacion": "mantenimiento",
    "retirado": "retirado",
    "f": "retirado",
    "baja": "retirado",
    "inactivo": "retirado",
}


class ExcelCmdbImportService:
    @staticmethod
    def generate_template_bytes() -> bytes:
        wb = Workbook()
        ws = wb.active
        ws.title = "Activos_CMDB"

        headers = [
            "asset_tag",
            "name",
            "tipo",
            "estado",
            "serial_number",
            "ubicacion",
            "proveedor",
            "responsable",
            "criticidad",
            "fecha_compra",
            "fin_garantia",
            "marca",
            "modelo",
            "mac_address",
            "ip_address",
            "notas",
        ]
        header_fill = PatternFill(start_color="5B21B6", end_color="5B21B6", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            ws.column_dimensions[cell.column_letter].width = 18

        ws.append(
            [
                "PC-MAYS-001",
                "Dell OptiPlex 3090 Contabilidad",
                "CPU",
                "activo",
                "93BXQN3",
                "Contabilidad",
                "Dell Panama",
                "jperez@mayszl.com",
                "media",
                "2025-05-15",
                "2028-05-15",
                "DELL",
                "OptiPlex 3090",
                "00:1A:2B:3C:4D:5E",
                "10.10.105.50",
                "Equipo asignado a estación contable",
            ]
        )
        ws.append(
            [
                "SW-CORE-01",
                "Cisco Catalyst 9300 Core Piso 1",
                "Switch Catalyst",
                "activo",
                "FCW2345L09A",
                "Data Center",
                "Cisco",
                "",
                "critica",
                "2024-02-10",
                "2029-02-10",
                "CISCO",
                "Catalyst 9300",
                "",
                "10.10.100.1",
                "Switch principal de distribución",
            ]
        )

        ws_help = wb.create_sheet("Instrucciones")
        ws_help.append(["Campo", "Obligatorio", "Descripción / Valores admitidos"])
        for row in [
            ("asset_tag", "Sí", "Identificador único del activo (si ya existe en CMDB, se actualiza)."),
            ("name", "Sí", "Nombre o descripción del equipo/activo."),
            ("tipo", "No", "Tipo de CI (ej. CPU, Laptop, Monitor, Servidor, Switch, Impresora Zebra)."),
            ("estado", "No", "activo | mantenimiento | retirado (por defecto: activo)."),
            ("serial_number", "No", "Número de serie del fabricante."),
            ("ubicacion", "No", "Departamento, bodega o sede física."),
            ("proveedor", "No", "Nombre del proveedor."),
            ("responsable", "No", "Correo corporativo o nombre completo del responsable."),
            ("criticidad", "No", "baja | media | alta | critica (por defecto: media)."),
            ("fecha_compra", "No", "Formato YYYY-MM-DD o DD/MM/YYYY."),
            ("fin_garantia", "No", "Formato YYYY-MM-DD o DD/MM/YYYY."),
            ("Columnas extra", "No", "Cualquier columna adicional (marca, modelo, mac_address, ip_address) se guarda automáticamente en atributos del CI."),
        ]:
            ws_help.append(list(row))
        ws_help.column_dimensions["A"].width = 22
        ws_help.column_dimensions["B"].width = 14
        ws_help.column_dimensions["C"].width = 75

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    @classmethod
    def _parse_workbook(cls, file_bytes: bytes) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        try:
            header_row = next(rows_iter)
        except StopIteration:
            raise ValueError("El archivo Excel está vacío.")

        raw_headers = [str(h or "").strip() for h in header_row]
        norm_headers = [_slugify_code(h, default="") for h in raw_headers]
        canonical_map: dict[int, str] = {}
        extra_map: dict[int, str] = {}
        for idx, nh in enumerate(norm_headers):
            if not nh:
                continue
            if nh in _EXCEL_HEADER_ALIASES:
                canonical_map[idx] = _EXCEL_HEADER_ALIASES[nh]
            else:
                extra_map[idx] = nh

        if "asset_tag" not in canonical_map.values() or "name" not in canonical_map.values():
            raise ValueError(
                "El archivo Excel debe contener al menos las columnas 'asset_tag' (o 'codigo') y 'name' (o 'nombre'/'descripcion')."
            )

        parsed: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        for row_num, values in enumerate(rows_iter, start=2):
            if not any(v is not None and str(v).strip() != "" for v in values):
                continue
            rec: dict[str, Any] = {"row_number": row_num, "attributes": {}}
            for idx, key in canonical_map.items():
                if idx < len(values):
                    rec[key] = values[idx]
            for idx, key in extra_map.items():
                if idx < len(values) and values[idx] is not None and str(values[idx]).strip() != "":
                    rec["attributes"][key] = _serialize_cell(values[idx])

            tag = str(rec.get("asset_tag") or "").strip()[:64]
            name = str(rec.get("name") or "").strip()[:150]
            if not tag:
                errors.append({"row": row_num, "error": "Falta 'asset_tag' (código de activo)."})
                continue
            if not name:
                errors.append({"row": row_num, "error": f"Falta 'name' para el activo '{tag}'."})
                continue

            rec["asset_tag"] = tag
            rec["name"] = name
            raw_st = _normalize_name(str(rec.get("status") or "activo"))
            rec["status"] = _STATUS_NORMALIZER.get(raw_st, "activo")
            raw_crit = _normalize_name(str(rec.get("criticality") or "media"))
            rec["criticality"] = raw_crit if raw_crit in ("baja", "media", "alta", "critica") else "media"
            parsed.append(rec)
        wb.close()
        return parsed, errors

    @classmethod
    def preview_excel(
        cls, db: Session, catalog_id: uuid.UUID, file_bytes: bytes
    ) -> dict[str, Any]:
        parsed, errors = cls._parse_workbook(file_bytes)
        existing_tags = set(db.scalars(select(CmdbAsset.asset_tag)))
        will_create = sum(1 for r in parsed if r["asset_tag"] not in existing_tags)
        will_update = len(parsed) - will_create
        sample = [
            {
                "row": r["row_number"],
                "action": "actualizar" if r["asset_tag"] in existing_tags else "crear",
                "asset_tag": r["asset_tag"],
                "name": r["name"],
                "tipo": str(r.get("asset_type_code") or "Equipo"),
                "estado": r["status"],
                "serial_number": str(r.get("serial_number") or "") or None,
                "location": str(r.get("location") or "") or None,
                "responsable": str(r.get("owner_email") or "") or None,
            }
            for r in parsed[:15]
        ]
        return {
            "total_valid": len(parsed),
            "will_create": will_create,
            "will_update": will_update,
            "error_count": len(errors),
            "errors": errors[:25],
            "sample": sample,
        }

    @classmethod
    def import_excel(
        cls, db: Session, catalog_id: uuid.UUID, file_bytes: bytes
    ) -> dict[str, Any]:
        parsed, errors = cls._parse_workbook(file_bytes)
        existing_types = {
            t.code: t
            for t in db.scalars(
                select(CmdbAssetType).where(CmdbAssetType.catalog_id == catalog_id)
            )
        }
        existing_assets = {a.asset_tag: a for a in db.scalars(select(CmdbAsset))}
        by_email, by_username, by_name = _build_user_lookup(db)

        created = 0
        updated = 0
        for rec in parsed:
            tag = rec["asset_tag"]
            type_code = _ensure_asset_type(
                db, catalog_id, existing_types, str(rec.get("asset_type_code") or "Equipo")
            )
            owner_raw = str(rec.get("owner_email") or "").strip()
            owner_id = (
                by_email.get(owner_raw.lower())
                or by_username.get(owner_raw.lower())
                or by_name.get(_normalize_name(owner_raw))
                if owner_raw
                else None
            )
            serial = str(rec.get("serial_number") or "").strip()[:128] or None
            location = str(rec.get("location") or "").strip()[:150] or None
            vendor = str(rec.get("vendor") or "").strip()[:150] or None
            notes = str(rec.get("notes") or "").strip() or None
            purchase_dt = _parse_date(rec.get("purchase_date"))
            warranty_dt = _parse_date(rec.get("warranty_expires_at"))
            is_svc_raw = str(rec.get("is_business_service") or "").strip().lower()
            is_svc = is_svc_raw in ("true", "1", "si", "sí", "s", "yes")
            attrs = {"source": "excel_import", **(rec.get("attributes") or {})}
            if owner_raw and owner_id is None:
                attrs["responsable_excel"] = owner_raw

            asset = existing_assets.get(tag)
            if asset is None:
                asset = CmdbAsset(
                    catalog_id=catalog_id,
                    asset_tag=tag,
                    name=rec["name"],
                    asset_type_code=type_code,
                    status=rec["status"],
                    criticality=rec["criticality"],
                    is_business_service=is_svc,
                    serial_number=serial,
                    owner_user_id=owner_id,
                    vendor=vendor,
                    location=location,
                    purchase_date=purchase_dt,
                    warranty_expires_at=warranty_dt,
                    notes=notes,
                    attributes=attrs,
                )
                db.add(asset)
                existing_assets[tag] = asset
                created += 1
            else:
                asset.name = rec["name"]
                asset.asset_type_code = type_code
                asset.status = rec["status"]
                asset.criticality = rec["criticality"]
                if serial is not None:
                    asset.serial_number = serial
                if owner_id is not None:
                    asset.owner_user_id = owner_id
                if vendor is not None:
                    asset.vendor = vendor
                if location is not None:
                    asset.location = location
                if purchase_dt is not None:
                    asset.purchase_date = purchase_dt
                if warranty_dt is not None:
                    asset.warranty_expires_at = warranty_dt
                if notes is not None:
                    asset.notes = notes
                asset.attributes = {**(asset.attributes or {}), **attrs}
                updated += 1

        db.flush()
        return {
            "created": created,
            "updated": updated,
            "error_count": len(errors),
            "errors": errors[:25],
        }

    @staticmethod
    def export_assets_bytes(rows: list[dict[str, Any]]) -> bytes:
        wb = Workbook()
        ws = wb.active
        ws.title = "Inventario_CMDB"

        headers = [
            "No. Activo",
            "Equipo / Descripción",
            "Tipo",
            "Marca",
            "Modelo",
            "Serial / Service Tag",
            "MAC / Ref. Física",
            "Estado",
            "Asignado a (AD)",
            "Responsable ERP",
            "Departamento / Ubicación",
            "Proveedor",
            "Fecha Compra",
            "Fin Garantía",
            "Factura",
            "Reparaciones ERP",
            "Última Reparación",
        ]
        header_fill = PatternFill(start_color="5B21B6", end_color="5B21B6", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            ws.column_dimensions[cell.column_letter].width = 20

        for r in rows:
            attrs = r.get("attributes") or {}
            ws.append(
                [
                    r.get("asset_tag") or "",
                    r.get("name") or "",
                    r.get("asset_type_code") or "",
                    attrs.get("marca") or "",
                    attrs.get("modelo") or "",
                    r.get("serial_number") or "",
                    attrs.get("mac_address") or "",
                    r.get("status") or "",
                    r.get("owner_name") or "",
                    attrs.get("responsable_oracle") or attrs.get("responsable_excel") or "",
                    r.get("location") or "",
                    r.get("vendor") or "",
                    (r.get("purchase_date") or "")[:10],
                    (r.get("warranty_expires_at") or "")[:10],
                    attrs.get("factura") or "",
                    attrs.get("reparaciones_count") or 0,
                    str(attrs.get("ultima_reparacion_fecha") or "")[:10],
                ]
            )

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
