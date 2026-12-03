from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import CmdbAsset, CmdbAssetType, ErpRestConfig, LifecycleAuditEvent

DEFAULT_ASSET_TYPE_SCHEMAS: list[dict[str, Any]] = [
    {
        "code": "red",
        "name": "Equipo de Red",
        "fields_schema": [
            {"key": "ip_gestion", "label": "IP de Gestión", "type": "text"},
            {"key": "mac_address", "label": "MAC Address", "type": "text"},
            {"key": "modelo", "label": "Modelo", "type": "text"},
            {"key": "fabricante", "label": "Fabricante", "type": "text"},
            {"key": "firmware_version", "label": "Versión Firmware", "type": "text"},
            {"key": "ubicacion_rack", "label": "Rack / Gabinete", "type": "text"},
            {"key": "vlan_gestion", "label": "VLAN de Gestión", "type": "text"},
            {"key": "contrato_soporte", "label": "Contrato de Soporte", "type": "text"},
        ],
    },
    {
        "code": "licencia",
        "name": "Licencia de Software",
        "fields_schema": [
            {"key": "software_name", "label": "Software", "type": "text"},
            {"key": "vendor", "label": "Fabricante / Proveedor", "type": "text"},
            {"key": "license_key", "label": "Clave de Licencia", "type": "text"},
            {
                "key": "license_type",
                "label": "Tipo de Licenciamiento",
                "type": "select",
                "options": ["por_usuario", "por_dispositivo", "suscripcion"],
            },
            {"key": "total_seats", "label": "Cantidad Total", "type": "number"},
            {"key": "assigned_seats", "label": "Asignadas", "type": "number"},
            {"key": "expiration_date", "label": "Fecha de Vencimiento", "type": "date"},
            {"key": "cost_center", "label": "Centro de Costos", "type": "text"},
            {"key": "purchase_order_oc", "label": "Orden de Compra (OC)", "type": "text"},
        ],
    },
]


class ErpIntegrationService:
    """Syncs CMDB asset statuses to Oracle ERP / ORDS via REST."""

    def __init__(self, db: Session, http_client: httpx.Client | None = None) -> None:
        self.db = db
        self.http_client = http_client

    def sync_asset_status(self, asset: CmdbAsset, *, actor_name: str = "system") -> dict[str, Any]:
        cfg = self.db.scalar(
            select(ErpRestConfig).where(
                ErpRestConfig.is_active.is_(True),
                (ErpRestConfig.catalog_id == asset.catalog_id)
                | (ErpRestConfig.catalog_id.is_(None)),
            )
        )
        if cfg is None or not asset.erp_external_id:
            return {"synced": False, "reason": "no_erp_config_or_external_id"}

        mapped_status = (cfg.status_mapping or {}).get(asset.status, asset.status.upper())
        url = f"{cfg.base_url.rstrip('/')}/assets/{asset.erp_external_id}"
        headers = {"Content-Type": "application/json"}
        if cfg.auth_type == "bearer" and cfg.auth_token:
            headers["Authorization"] = f"Bearer {cfg.auth_token}"

        payload = {
            "assetTag": asset.asset_tag,
            "status": mapped_status,
            "serialNumber": asset.serial_number,
        }

        client = self.http_client or httpx.Client(timeout=10.0)
        close_after = self.http_client is None
        try:
            resp = client.patch(url, json=payload, headers=headers)
            resp.raise_for_status()
            self.db.add(
                LifecycleAuditEvent(
                    catalog_id=asset.catalog_id,
                    entity_type="cmdb_asset",
                    entity_id=str(asset.id),
                    event_type="erp.oracle_status_synced",
                    actor_name=actor_name,
                    new_state={"erp_status": mapped_status, "http_status": resp.status_code},
                )
            )
            self.db.flush()
            return {"synced": True, "erp_status": mapped_status, "http_status": resp.status_code}
        finally:
            if close_after:
                client.close()


def apply_default_asset_types(db: Session, catalog_id) -> list[CmdbAssetType]:
    created: list[CmdbAssetType] = []
    for item in DEFAULT_ASSET_TYPE_SCHEMAS:
        existing = db.scalar(
            select(CmdbAssetType).where(
                CmdbAssetType.catalog_id == catalog_id, CmdbAssetType.code == item["code"]
            )
        )
        if existing is None:
            at = CmdbAssetType(catalog_id=catalog_id, **item)
            db.add(at)
            created.append(at)
    db.flush()
    return created
