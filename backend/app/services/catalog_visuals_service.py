"""Visual library, auto-matching, and local caching for Service Catalog items.

Supports:
- Built-in curated IT visual presets with automatic category/keyword matching.
- Public icon search via Iconify (200k+ open-source icons, no API key required).
- Public photo search via Openverse & Wikimedia Commons (CC-licensed, no API key required).
- Safe server-side download & caching into PostgreSQL Large Objects (`MediaObject`),
  so end-user browsers never depend on external CDNs or internet access.
"""

from __future__ import annotations

import io
import ipaddress
import re
import socket
import unicodedata
import uuid
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ServiceCatalogItem, TicketCategory
from app.services.media_storage import MediaStorageService

MAX_REMOTE_VISUAL_BYTES = 3 * 1024 * 1024  # 3 MB

ALLOWED_PUBLIC_HOSTS = {
    "api.iconify.design",
    "upload.wikimedia.org",
    "commons.wikimedia.org",
    "api.openverse.org",
    "live.staticflickr.com",
    "images.unsplash.com",
    "images.pexels.com",
    "cdn.pixabay.com",
}

ALLOWED_IMAGE_MIMES = {
    "image/svg+xml",
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
}

# Spanish -> English search helper so admins can search public libraries in Spanish naturally.
ES_TO_EN_TERMS: dict[str, str] = {
    "impresora": "printer",
    "impresoras": "printer",
    "impresion": "printer",
    "toner": "printer ink",
    "zebra": "barcode printer",
    "etiqueta": "barcode label",
    "etiquetas": "barcode label",
    "computadora": "laptop computer",
    "computador": "laptop computer",
    "portatil": "laptop",
    "escritorio": "desktop computer",
    "equipo": "computer hardware",
    "equipos": "computer hardware",
    "teclado": "keyboard",
    "raton": "mouse",
    "pantalla": "monitor display",
    "monitor": "monitor",
    "proyector": "projector",
    "correo": "email mail",
    "buzon": "mailbox email",
    "red": "network wifi",
    "redes": "network router",
    "internet": "wifi globe",
    "conectividad": "network wifi",
    "cableado": "ethernet cable",
    "contrasena": "password key",
    "clave": "key lock",
    "acceso": "key access",
    "accesos": "key security",
    "permiso": "shield key",
    "permisos": "shield key",
    "usuario": "user account",
    "usuarios": "users team",
    "cuenta": "user account",
    "alta": "user add",
    "baja": "user remove",
    "ingreso": "user onboarding",
    "telefono": "phone call",
    "telefonia": "phone office",
    "extension": "phone headset",
    "llamada": "phone call",
    "celular": "smartphone mobile",
    "movil": "smartphone",
    "seguridad": "shield security",
    "antivirus": "shield virus",
    "camara": "security camera",
    "camaras": "cctv camera",
    "bodega": "warehouse box",
    "inventario": "inventory warehouse",
    "escaner": "barcode scanner",
    "pistola": "barcode scanner",
    "servidor": "server datacenter",
    "servidores": "server",
    "respaldo": "backup cloud",
    "nube": "cloud",
    "base de datos": "database",
    "datos": "database analytics",
    "carpeta": "folder shared",
    "carpetas": "folder",
    "archivo": "document file",
    "archivos": "folder files",
    "compras": "shopping cart",
    "compra": "shopping bag",
    "cotizacion": "invoice receipt",
    "factura": "receipt invoice",
    "facturacion": "receipt billing",
    "soporte": "headset wrench support",
    "mantenimiento": "wrench tools",
    "reparacion": "tools repair",
    "licencia": "certificate key software",
    "licencias": "software apps",
    "aplicacion": "apps software",
    "reunion": "video meeting calendar",
    "sala": "meeting conference",
    "transporte": "delivery truck",
    "despacho": "truck package",
}

CURATED_VISUAL_PRESETS: list[dict[str, Any]] = [
    {
        "icon_name": "laptop",
        "label": "Laptops y PCs",
        "accent_color": "#4f46e5",
        "iconify_id": "fluent-color:laptop-24",
        "keywords": [
            "laptop",
            "computador",
            "computadora",
            "pc",
            "portatil",
            "hardware",
            "estacion",
            "workstation",
            "mac",
            "dell",
            "equipo",
        ],
    },
    {
        "icon_name": "printer",
        "label": "Impresoras y Zebra",
        "accent_color": "#0891b2",
        "iconify_id": "fluent-color:print-24",
        "keywords": [
            "impresora",
            "impresion",
            "zebra",
            "etiqueta",
            "toner",
            "cartucho",
            "multifuncional",
            "plotter",
            "copiadora",
        ],
    },
    {
        "icon_name": "wifi",
        "label": "Redes y Wi-Fi",
        "accent_color": "#0284c7",
        "iconify_id": "fluent-color:wifi-1-24",
        "keywords": [
            "red",
            "redes",
            "wifi",
            "wi-fi",
            "internet",
            "conectividad",
            "switch",
            "router",
            "cableado",
            "lan",
            "vlan",
            "enlace",
        ],
    },
    {
        "icon_name": "mail",
        "label": "Correo y Microsoft 365",
        "accent_color": "#2563eb",
        "iconify_id": "fluent-color:mail-24",
        "keywords": [
            "correo",
            "email",
            "e-mail",
            "outlook",
            "m365",
            "office 365",
            "exchange",
            "buzon",
            "firma",
            "distribucion",
        ],
    },
    {
        "icon_name": "key",
        "label": "Accesos y Contraseñas",
        "accent_color": "#7c3aed",
        "iconify_id": "fluent-color:key-multiple-24",
        "keywords": [
            "acceso",
            "accesos",
            "contrasena",
            "clave",
            "password",
            "active directory",
            "desbloqueo",
            "permiso",
            "permisos",
            "creacion de usuario",
            "cuenta",
            "login",
            "mfa",
            "token",
        ],
    },
    {
        "icon_name": "shield",
        "label": "Seguridad y VPN",
        "accent_color": "#059669",
        "iconify_id": "fluent-color:shield-checkmark-24",
        "keywords": [
            "seguridad",
            "vpn",
            "firewall",
            "antivirus",
            "ciberseguridad",
            "phishing",
            "remoto",
            "fortinet",
            "bloqueo web",
        ],
    },
    {
        "icon_name": "phone",
        "label": "Telefonía IP",
        "accent_color": "#0d9488",
        "iconify_id": "fluent-color:call-24",
        "keywords": [
            "telefono",
            "telefonia",
            "yealink",
            "extension",
            "central",
            "llamada",
            "voip",
            "auricular",
            "diadema",
        ],
    },
    {
        "icon_name": "database",
        "label": "ERP y Base de Datos",
        "accent_color": "#d97706",
        "iconify_id": "fluent-color:database-24",
        "keywords": [
            "erp",
            "oracle",
            "sap",
            "base de datos",
            "sql",
            "sistema",
            "reporte",
            "bi",
            "modulo",
            "consultas",
        ],
    },
    {
        "icon_name": "barcode",
        "label": "Bodega, PDT y Escáner",
        "accent_color": "#ea580c",
        "iconify_id": "fluent-color:box-24",
        "keywords": [
            "bodega",
            "pdt",
            "pistola",
            "escaner",
            "scanner",
            "codigo de barras",
            "inventario",
            "logistica",
            "almacen",
            "handheld",
        ],
    },
    {
        "icon_name": "monitor",
        "label": "Monitores y Salas",
        "accent_color": "#6366f1",
        "iconify_id": "fluent-color:desktop-24",
        "keywords": [
            "monitor",
            "pantalla",
            "proyector",
            "sala",
            "audio",
            "video",
            "televisor",
            "hdmi",
            "periferico",
            "teclado",
            "mouse",
        ],
    },
    {
        "icon_name": "software",
        "label": "Software y Licencias",
        "accent_color": "#9333ea",
        "iconify_id": "fluent-color:apps-24",
        "keywords": [
            "software",
            "aplicacion",
            "licencia",
            "instalacion",
            "office",
            "excel",
            "adobe",
            "pdf",
            "programa",
            "actualizacion",
        ],
    },
    {
        "icon_name": "server",
        "label": "Servidores e Infraestructura",
        "accent_color": "#334155",
        "iconify_id": "fluent-color:server-24",
        "keywords": [
            "servidor",
            "servidores",
            "infraestructura",
            "vm",
            "virtual",
            "respaldo",
            "backup",
            "datacenter",
            "nube",
            "azure",
            "hosting",
        ],
    },
    {
        "icon_name": "camera",
        "label": "Cámaras y Control de Acceso",
        "accent_color": "#dc2626",
        "iconify_id": "fluent-color:video-24",
        "keywords": [
            "camara",
            "camaras",
            "cctv",
            "biometrico",
            "marcacion",
            "carnet",
            "puerta",
            "vigilancia",
        ],
    },
    {
        "icon_name": "folder",
        "label": "Carpetas y SharePoint",
        "accent_color": "#ca8a04",
        "iconify_id": "fluent-color:folder-24",
        "keywords": [
            "carpeta",
            "carpetas",
            "sharepoint",
            "onedrive",
            "archivo",
            "archivos",
            "documento",
            "compartida",
            "disco",
        ],
    },
    {
        "icon_name": "smartphone",
        "label": "Celulares y Móviles",
        "accent_color": "#db2777",
        "iconify_id": "fluent-color:phone-24",
        "keywords": [
            "celular",
            "movil",
            "tablet",
            "ipad",
            "iphone",
            "android",
            "sim",
            "chip",
            "whatsapp",
        ],
    },
    {
        "icon_name": "shopping",
        "label": "Compras y Suministros",
        "accent_color": "#16a34a",
        "iconify_id": "fluent-color:shopping-bag-24",
        "keywords": [
            "compra",
            "compras",
            "cotizacion",
            "insumo",
            "suministro",
            "adquisicion",
            "requisicion",
            "pedido",
        ],
    },
    {
        "icon_name": "users",
        "label": "Onboarding y Personal",
        "accent_color": "#0284c7",
        "iconify_id": "fluent-color:people-team-24",
        "keywords": [
            "onboarding",
            "nuevo ingreso",
            "colaborador",
            "empleado",
            "traslado",
            "salida",
            "baja de usuario",
            "rrhh",
            "recursos humanos",
        ],
    },
    {
        "icon_name": "calendar",
        "label": "Reuniones y Teams",
        "accent_color": "#7c3aed",
        "iconify_id": "fluent-color:calendar-24",
        "keywords": [
            "teams",
            "reunion",
            "calendario",
            "capacitacion",
            "videoconferencia",
            "zoom",
            "evento",
        ],
    },
    {
        "icon_name": "credit_card",
        "label": "POS, Caja y Facturación",
        "accent_color": "#059669",
        "iconify_id": "fluent-color:receipt-24",
        "keywords": [
            "pos",
            "caja",
            "factura",
            "facturacion",
            "punto de venta",
            "fiscal",
            "pago",
            "contabilidad",
            "finanzas",
        ],
    },
    {
        "icon_name": "truck",
        "label": "Despacho y Flota",
        "accent_color": "#d97706",
        "iconify_id": "fluent-color:vehicle-truck-24",
        "keywords": [
            "despacho",
            "transporte",
            "flota",
            "envio",
            "camion",
            "ruta",
            "entrega",
        ],
    },
    {
        "icon_name": "globe",
        "label": "Web y Portales",
        "accent_color": "#2563eb",
        "iconify_id": "fluent-color:globe-24",
        "keywords": [
            "web",
            "portal",
            "navegador",
            "pagina",
            "dominio",
            "intranet",
            "sitio",
        ],
    },
    {
        "icon_name": "wrench",
        "label": "Soporte y Mantenimiento",
        "accent_color": "#475569",
        "iconify_id": "fluent-color:wrench-screwdriver-24",
        "keywords": [
            "soporte",
            "mantenimiento",
            "reparacion",
            "falla",
            "error",
            "incidente",
            "asistencia",
            "ayuda",
            "general",
        ],
    },
]

PRESETS_BY_NAME: dict[str, dict[str, Any]] = {p["icon_name"]: p for p in CURATED_VISUAL_PRESETS}


def _normalize_text(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped.lower()).strip()


def suggest_visual_for_text(
    name: str,
    category_name: str | None = None,
    parent_category_name: str | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    """Score presets against service name + category hierarchy and pick best match."""
    haystack_primary = _normalize_text(" ".join(filter(None, [name, category_name])))
    haystack_secondary = _normalize_text(" ".join(filter(None, [parent_category_name, description])))

    best_preset = PRESETS_BY_NAME["wrench"]
    best_score = 0

    for preset in CURATED_VISUAL_PRESETS:
        score = 0
        for kw in preset["keywords"]:
            kw_norm = _normalize_text(kw)
            if not kw_norm:
                continue
            # Word-boundary preference avoids matching "red" inside "credito"
            pattern = rf"(?:^|[^a-z0-9]){re.escape(kw_norm)}(?:$|[^a-z0-9])"
            if re.search(pattern, haystack_primary):
                score += 6 if len(kw_norm) >= 4 else 4
            elif kw_norm in haystack_primary and len(kw_norm) >= 4:
                score += 3
            elif re.search(pattern, haystack_secondary):
                score += 2
        if score > best_score:
            best_score = score
            best_preset = preset

    return {
        "icon_name": best_preset["icon_name"],
        "label": best_preset["label"],
        "accent_color": best_preset["accent_color"],
        "iconify_id": best_preset["iconify_id"],
        "matched": best_score > 0,
    }


def _translate_query_es_to_en(query: str) -> str:
    norm = _normalize_text(query)
    if norm in ES_TO_EN_TERMS:
        return ES_TO_EN_TERMS[norm]
    tokens = norm.split()
    translated = [ES_TO_EN_TERMS.get(tok, tok) for tok in tokens]
    return " ".join(translated)


def _iconify_svg_url(icon_id: str) -> str | None:
    if ":" not in icon_id:
        return None
    prefix, name = icon_id.split(":", 1)
    if not re.fullmatch(r"[a-z0-9-]+", prefix) or not re.fullmatch(r"[a-z0-9-]+", name):
        return None
    return f"https://api.iconify.design/{prefix}/{name}.svg"


def search_public_visuals(
    query: str,
    *,
    source: str = "iconify",
    limit: int = 16,
) -> dict[str, Any]:
    """Search Iconify (color icons) or Wikimedia/Openverse (free public photos)."""
    q = (query or "").strip()
    if len(q) < 2:
        return {"query": q, "source": source, "results": [], "note": None}

    limit = max(4, min(limit, 32))
    en_query = _translate_query_es_to_en(q)
    headers = {"User-Agent": "ServiceDelivery-ITSM/1.0 (+https://service.mayszl.com)"}

    if source == "iconify":
        return _search_iconify(q, en_query, limit, headers)
    if source == "photos":
        return _search_public_photos(q, en_query, limit, headers)
    raise ValueError("Fuente no soportada. Usa 'iconify' o 'photos'.")


def _search_iconify(
    original_q: str,
    en_query: str,
    limit: int,
    headers: dict[str, str],
) -> dict[str, Any]:
    preferred_prefixes = "fluent-color,flat-color-icons,noto,vscode-icons,logos,mdi,lucide"
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    note: str | None = None

    try:
        with httpx.Client(timeout=8.0, headers=headers, follow_redirects=True) as client:
            # First try color-rich curated sets
            resp = client.get(
                "https://api.iconify.design/search",
                params={"query": en_query, "prefixes": preferred_prefixes, "limit": limit},
            )
            icons: list[str] = []
            if resp.status_code == 200:
                icons = list((resp.json() or {}).get("icons") or [])

            # Broaden search across all Iconify sets if fewer than 6 hits
            if len(icons) < 6:
                resp2 = client.get(
                    "https://api.iconify.design/search",
                    params={"query": en_query, "limit": limit},
                )
                if resp2.status_code == 200:
                    for ic in (resp2.json() or {}).get("icons") or []:
                        if ic not in icons:
                            icons.append(ic)

            # Prioritize fluent-color & flat-color-icons at the top
            rank_order = {
                "fluent-color": 0,
                "flat-color-icons": 1,
                "noto": 2,
                "logos": 3,
                "vscode-icons": 4,
            }
            icons.sort(key=lambda ic: rank_order.get(ic.split(":", 1)[0], 10))

            for icon_id in icons[:limit]:
                if icon_id in seen:
                    continue
                svg_url = _iconify_svg_url(icon_id)
                if not svg_url:
                    continue
                seen.add(icon_id)
                prefix, name = icon_id.split(":", 1)
                results.append(
                    {
                        "id": icon_id,
                        "title": name.replace("-", " ").title(),
                        "collection": prefix,
                        "source": "iconify",
                        "visual_style": "icon",
                        "preview_url": svg_url,
                        "download_url": svg_url,
                    }
                )
    except Exception as exc:
        note = f"No se pudo consultar Iconify ({type(exc).__name__}). Puedes usar la galería local o subir tu imagen."

    return {
        "query": original_q,
        "translated_query": en_query,
        "source": "iconify",
        "results": results,
        "note": note,
    }


def _search_public_photos(
    original_q: str,
    en_query: str,
    limit: int,
    headers: dict[str, str],
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    note: str | None = None

    # 1) Try Openverse (CC-licensed clean stock photos, free without API key)
    try:
        with httpx.Client(timeout=8.0, headers=headers, follow_redirects=True) as client:
            resp = client.get(
                "https://api.openverse.org/v1/images/",
                params={
                    "q": en_query,
                    "page_size": min(limit, 20),
                    "license_type": "commercial",
                },
            )
            if resp.status_code == 200:
                for row in (resp.json() or {}).get("results") or []:
                    thumb = row.get("thumbnail") or row.get("url")
                    if not thumb:
                        continue
                    parsed = urlparse(thumb)
                    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_PUBLIC_HOSTS:
                        continue
                    results.append(
                        {
                            "id": str(row.get("id") or thumb),
                            "title": (row.get("title") or original_q)[:80],
                            "collection": row.get("source") or "openverse",
                            "source": "openverse",
                            "visual_style": "banner",
                            "preview_url": thumb,
                            "download_url": thumb,
                            "license": row.get("license"),
                        }
                    )
    except Exception:
        pass

    # 2) Supplement or fallback with Wikimedia Commons (fast, very reliable, CC/PD)
    if len(results) < limit:
        try:
            with httpx.Client(timeout=8.0, headers=headers, follow_redirects=True) as client:
                resp = client.get(
                    "https://commons.wikimedia.org/w/api.php",
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrnamespace": 6,
                        "gsrsearch": f"{en_query} filetype:bitmap",
                        "gsrlimit": limit,
                        "prop": "imageinfo",
                        "iiprop": "url|mime|thumburl",
                        "iiurlwidth": 640,
                        "format": "json",
                    },
                )
                if resp.status_code == 200:
                    pages = ((resp.json() or {}).get("query") or {}).get("pages") or {}
                    for page in pages.values():
                        infos = page.get("imageinfo") or []
                        if not infos:
                            continue
                        info = infos[0]
                        mime = (info.get("mime") or "").lower()
                        if mime not in {"image/jpeg", "image/png", "image/webp"}:
                            continue
                        thumb = info.get("thumburl") or info.get("url")
                        if not thumb:
                            continue
                        parsed = urlparse(thumb)
                        if parsed.scheme != "https" or parsed.hostname not in ALLOWED_PUBLIC_HOSTS:
                            continue
                        clean_title = (page.get("title") or "").replace("File:", "")
                        results.append(
                            {
                                "id": f"wm:{page.get('pageid')}",
                                "title": clean_title[:80],
                                "collection": "wikimedia",
                                "source": "wikimedia",
                                "visual_style": "banner",
                                "preview_url": thumb,
                                "download_url": thumb,
                                "license": "Wikimedia Commons",
                            }
                        )
                        if len(results) >= limit:
                            break
        except Exception as exc:
            if not results:
                note = f"No se pudo consultar librerías de fotos públicas ({type(exc).__name__})."

    return {
        "query": original_q,
        "translated_query": en_query,
        "source": "photos",
        "results": results[:limit],
        "note": note,
    }


def _validate_public_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Solo se permiten URLs HTTPS de librerías públicas autorizadas.")
    host = parsed.hostname.lower()
    if host not in ALLOWED_PUBLIC_HOSTS:
        raise ValueError(
            f"Origen '{host}' no autorizado. Usa Iconify, Wikimedia Commons o sube tu archivo."
        )
    # SSRF guard: ensure host does not resolve to private/loopback IP
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                raise ValueError("Dirección de red privada rechazada por seguridad.")
    except socket.gaierror as exc:
        raise ValueError(f"No se pudo resolver el host público '{host}'.") from exc
    return parsed.geturl()


def _sanitize_svg(raw: bytes) -> bytes:
    """Remove any active scripts or inline event handlers from downloaded SVG icons."""
    text = raw.decode("utf-8", errors="replace")
    text = re.sub(r"<script\b[^>]*>.*?</script>", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"\son[a-z]+\s*=\s*(['\"]).*?\1", "", text, flags=re.IGNORECASE)
    text = re.sub(r"javascript:", "", text, flags=re.IGNORECASE)
    return text.encode("utf-8")


def import_remote_visual(
    db: Session,
    *,
    url: str,
    catalog_id: uuid.UUID | None = None,
    filename_hint: str | None = None,
) -> dict[str, Any]:
    """Download an image/icon from an allowlisted public library and cache it in PostgreSQL."""
    safe_url = _validate_public_url(url)
    headers = {"User-Agent": "ServiceDelivery-ITSM/1.0 (+https://service.mayszl.com)"}

    with httpx.Client(timeout=12.0, headers=headers, follow_redirects=True) as client:
        resp = client.get(safe_url)
        if resp.status_code != 200:
            raise ValueError(f"No se pudo descargar la imagen pública (HTTP {resp.status_code}).")
        # Also verify final redirected host is still allowlisted
        final_host = (resp.url.host or "").lower()
        if final_host not in ALLOWED_PUBLIC_HOSTS:
            raise ValueError(f"Redirección a host no permitido ('{final_host}') bloqueada.")
        raw = resp.content
        if not raw:
            raise ValueError("La imagen descargada está vacía.")
        if len(raw) > MAX_REMOTE_VISUAL_BYTES:
            raise ValueError("La imagen excede el tamaño máximo permitido de 3 MB.")
        mime = (resp.headers.get("content-type") or "").split(";", 1)[0].strip().lower()

    if not mime or mime == "application/octet-stream":
        low_url = safe_url.lower()
        if low_url.endswith(".svg"):
            mime = "image/svg+xml"
        elif low_url.endswith(".png"):
            mime = "image/png"
        elif low_url.endswith(".webp"):
            mime = "image/webp"
        elif low_url.endswith((".jpg", ".jpeg")):
            mime = "image/jpeg"

    if mime not in ALLOWED_IMAGE_MIMES:
        raise ValueError(f"Tipo de archivo no permitido: {mime or 'desconocido'}.")

    if mime == "image/svg+xml":
        raw = _sanitize_svg(raw)

    ext_map = {
        "image/svg+xml": "svg",
        "image/png": "png",
        "image/jpeg": "jpg",
        "image/webp": "webp",
        "image/gif": "gif",
    }
    ext = ext_map[mime]
    base_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", (filename_hint or "catalog_visual")).strip("_") or "visual"
    filename = f"{base_name[:48]}.{ext}"

    storage = MediaStorageService(db)
    media = storage.store_stream(
        io.BytesIO(raw),
        filename=filename,
        mime_type=mime,
        catalog_id=catalog_id,
        max_bytes_override=MAX_REMOTE_VISUAL_BYTES,
    )
    return {
        "media_id": str(media.id),
        "image_url": f"/api/v1/media/{media.id}",
        "filename": media.filename,
        "mime_type": media.mime_type,
        "size_bytes": media.size_bytes,
    }


def auto_assign_catalog_visuals(
    db: Session,
    *,
    catalog_id: uuid.UUID,
    download_iconify: bool = True,
    overwrite_existing: bool = False,
) -> dict[str, Any]:
    """Auto-match all active catalog items to thematic colors + icons (+ cached Fluent SVG)."""
    items = list(
        db.scalars(
            select(ServiceCatalogItem)
            .where(
                ServiceCatalogItem.catalog_id == catalog_id,
                ServiceCatalogItem.is_active.is_(True),
            )
            .order_by(ServiceCatalogItem.sort_order.asc(), ServiceCatalogItem.name.asc())
        )
    )
    cats = {
        c.id: c
        for c in db.scalars(select(TicketCategory).where(TicketCategory.catalog_id == catalog_id))
    }

    updated = 0
    cached_icons = 0
    iconify_cache: dict[str, uuid.UUID | None] = {}

    for item in items:
        if not overwrite_existing and item.image_media_id is not None:
            continue
        cat = cats.get(item.category_id) if item.category_id else None
        parent = cats.get(cat.parent_id) if (cat and cat.parent_id) else None
        suggestion = suggest_visual_for_text(
            item.name,
            category_name=cat.name if cat else None,
            parent_category_name=parent.name if parent else None,
            description=item.description,
        )
        item.icon_name = suggestion["icon_name"]
        item.accent_color = suggestion["accent_color"]
        if not item.visual_style:
            item.visual_style = "icon"

        if download_iconify and (overwrite_existing or item.image_media_id is None):
            ic_id = suggestion["iconify_id"]
            if ic_id not in iconify_cache:
                svg_url = _iconify_svg_url(ic_id)
                if svg_url:
                    try:
                        imported = import_remote_visual(
                            db,
                            url=svg_url,
                            catalog_id=catalog_id,
                            filename_hint=f"icon_{suggestion['icon_name']}",
                        )
                        iconify_cache[ic_id] = uuid.UUID(imported["media_id"])
                    except Exception:
                        iconify_cache[ic_id] = None
                else:
                    iconify_cache[ic_id] = None
            if iconify_cache.get(ic_id) is not None:
                item.image_media_id = iconify_cache[ic_id]
                item.visual_style = "icon"
                cached_icons += 1
        updated += 1

    db.flush()
    return {
        "total_items": len(items),
        "updated_items": updated,
        "cached_iconify_svgs": cached_icons,
    }
