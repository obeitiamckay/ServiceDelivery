"""Tests for Service Catalog visuals: presets, auto-match, safe remote import, and autoconfig."""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.db.models import ServiceCatalog, ServiceCatalogItem, User
from app.services.autoconfig_service import export_autoconfig, import_autoconfig
from app.services.catalog_visuals_service import (
    _sanitize_svg,
    suggest_visual_for_text,
)
from app.services.rbac_service import RbacService


def _make_admin_headers(db: Session, catalog_id: uuid.UUID) -> dict[str, str]:
    user = User(
        upn=f"admin-vis-{uuid.uuid4().hex[:6]}@mayszl.local",
        display_name="Admin Visuales",
        email=f"admin-vis-{uuid.uuid4().hex[:6]}@mayszl.local",
        is_staff=True,
    )
    db.add(user)
    db.flush()
    RbacService(db).assign_user_role(user_id=user.id, role_code="admin_global", catalog_id=None)
    db.commit()
    token = create_access_token(user_id=user.id, upn=user.upn)
    return {"Authorization": f"Bearer {token}"}


def test_suggest_visual_spanish_keywords() -> None:
    assert suggest_visual_for_text("Falla en impresora Zebra de etiquetas")["icon_name"] == "printer"
    assert suggest_visual_for_text("Configurar buzón de correo Outlook")["icon_name"] == "mail"
    assert suggest_visual_for_text("Desbloqueo de contraseña Active Directory")["icon_name"] == "key"
    assert suggest_visual_for_text("Falla en pistola PDT de bodega")["icon_name"] == "barcode"
    assert suggest_visual_for_text("Extensión Yealink sin tono")["icon_name"] == "phone"
    assert suggest_visual_for_text("Reporte de módulo ERP Oracle")["icon_name"] == "database"
    assert suggest_visual_for_text("Acceso VPN remoto")["icon_name"] == "shield"


def test_svg_sanitizer_strips_scripts() -> None:
    dirty = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>evil()</script><circle r="10"/></svg>'
    clean = _sanitize_svg(dirty).decode("utf-8")
    assert "<script" not in clean.lower()
    assert "onload=" not in clean.lower()
    assert "<circle" in clean


def test_import_rejects_untrusted_hosts(client: TestClient, db_session: Session) -> None:
    catalog = db_session.scalar(select(ServiceCatalog).limit(1))
    assert catalog is not None
    headers = _make_admin_headers(db_session, catalog.id)

    for bad_url in [
        "http://api.iconify.design/fluent-color/laptop-24.svg",
        "https://127.0.0.1/secret.png",
        "https://evil.example.com/payload.png",
    ]:
        r = client.post(
            "/api/v1/catalog-visuals/import",
            headers=headers,
            json={"url": bad_url, "catalog_id": str(catalog.id)},
        )
        assert r.status_code == 400


def test_import_iconify_svg_cache_and_catalog_item_crud(
    client: TestClient, db_session: Session
) -> None:
    catalog = db_session.scalar(select(ServiceCatalog).limit(1))
    assert catalog is not None
    headers = _make_admin_headers(db_session, catalog.id)

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.content = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><rect width="24" height="24" fill="#4f46e5"/></svg>'
    mock_resp.headers = {"content-type": "image/svg+xml"}
    mock_resp.url = MagicMock(host="api.iconify.design")

    mock_client = MagicMock()
    mock_client.__enter__.return_value.get.return_value = mock_resp

    with (
        patch("app.services.catalog_visuals_service.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("104.21.10.1", 443))]),
        patch("app.services.catalog_visuals_service.httpx.Client", return_value=mock_client),
    ):
        imp = client.post(
            "/api/v1/catalog-visuals/import",
            headers=headers,
            json={
                "url": "https://api.iconify.design/fluent-color/print-24.svg",
                "catalog_id": str(catalog.id),
                "filename_hint": "impresora_zebra",
            },
        )
        assert imp.status_code == 201, imp.text
        imp_data = imp.json()
        media_id = imp_data["media_id"]
        assert imp_data["image_url"] == f"/api/v1/media/{media_id}"

    # Verify cached local media serves with Cache-Control
    m_res = client.get(imp_data["image_url"])
    assert m_res.status_code == 200
    assert "image/svg+xml" in m_res.headers["content-type"]
    assert "max-age=" in m_res.headers.get("cache-control", "")

    # Create service item with custom visual
    create_res = client.post(
        f"/api/v1/catalogs/{catalog.id}/items",
        headers=headers,
        json={
            "name": "Impresora Zebra Bodega",
            "description": "Soporte de etiquetas térmicas",
            "icon_name": "printer",
            "image_media_id": media_id,
            "visual_style": "icon",
            "accent_color": "#0891b2",
        },
    )
    assert create_res.status_code == 201, create_res.text
    created = create_res.json()
    assert created["image_media_id"] == media_id
    assert created["visual_style"] == "icon"
    assert created["accent_color"] == "#0891b2"

    # Update to banner style
    patch_res = client.patch(
        f"/api/v1/catalog-items/{created['id']}",
        headers=headers,
        json={"visual_style": "banner", "accent_color": "#0284c7"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["visual_style"] == "banner"

    # Auto-assign visuals (offline mode)
    auto_res = client.post(
        f"/api/v1/catalogs/{catalog.id}/items/auto-assign-visuals",
        headers=headers,
        json={"download_iconify": False, "overwrite_existing": False},
    )
    assert auto_res.status_code == 200
    assert auto_res.json()["total_items"] >= 1

    # Verify autoconfig export includes image_media_blob and restores cleanly
    exported = export_autoconfig(db_session, include_secrets=False)
    cat_block = next(c for c in exported["catalogs"] if c["slug"] == catalog.slug)
    svc_entry = next(s for s in cat_block["service_catalog_items"] if s["name"] == "Impresora Zebra Bodega")
    assert svc_entry["visual_style"] == "banner"
    assert svc_entry["accent_color"] == "#0284c7"
    assert svc_entry["image_media_blob"] is not None
    assert svc_entry["image_media_blob"]["mime_type"] == "image/svg+xml"

    # Clear media id on item and re-apply autoconfig -> blob should be restored
    item_row = db_session.scalar(
        select(ServiceCatalogItem).where(ServiceCatalogItem.id == uuid.UUID(created["id"]))
    )
    assert item_row is not None
    item_row.image_media_id = None
    db_session.commit()

    import_autoconfig(db_session, exported)
    db_session.refresh(item_row)
    assert item_row.image_media_id is not None
    assert item_row.visual_style == "banner"
