import os
import re
import socket
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import psutil

from app.config import get_sidecar_settings


def _tcp_probe(host: str, port: int, timeout: float = 2.0) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            latency = round((time.perf_counter() - t0) * 1000, 1)
            return {"status": "healthy", "latency_ms": latency, "target": f"{host}:{port}"}
    except OSError as exc:
        return {"status": "unreachable", "target": f"{host}:{port}", "error": str(exc)}


def _https_probe(url: str, timeout: float = 3.0) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.head(url)
            latency = round((time.perf_counter() - t0) * 1000, 1)
            ok = resp.status_code < 500
            return {
                "status": "healthy" if ok else "degraded",
                "http_status": resp.status_code,
                "latency_ms": latency,
                "target": url,
            }
    except Exception as exc:
        return {"status": "unreachable", "target": url, "error": str(exc)}


def get_system_metrics() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    load_1, load_5, load_15 = os.getloadavg()
    return {
        "cpu_percent": psutil.cpu_percent(interval=0.1),
        "cpu_cores": psutil.cpu_count(logical=True) or 1,
        "memory": {
            "total_mb": round(vm.total / (1024 * 1024), 1),
            "used_mb": round(vm.used / (1024 * 1024), 1),
            "percent": vm.percent,
        },
        "disk_root": {
            "total_gb": round(disk.total / (1024**3), 2),
            "used_gb": round(disk.used / (1024**3), 2),
            "percent": disk.percent,
        },
        "load_average": {"1m": round(load_1, 2), "5m": round(load_5, 2), "15m": round(load_15, 2)},
        "uptime_seconds": int(time.time() - psutil.boot_time()),
    }


def check_main_app_health() -> dict[str, Any]:
    settings = get_sidecar_settings()
    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(settings.main_app_health_url)
            latency = round((time.perf_counter() - t0) * 1000, 1)
            if resp.status_code == 200:
                return {
                    "status": "healthy",
                    "http_status": 200,
                    "latency_ms": latency,
                    "details": resp.json(),
                }
            return {"status": "degraded", "http_status": resp.status_code, "latency_ms": latency}
    except Exception as exc:
        return {"status": "unreachable", "error": str(exc)}


def check_postgres_tcp() -> dict[str, Any]:
    settings = get_sidecar_settings()
    res = _tcp_probe(settings.postgres_host, settings.postgres_port, timeout=2.0)
    res["host"] = settings.postgres_host
    res["port"] = settings.postgres_port
    return res


def _is_unit_active(unit: str) -> str:
    try:
        proc = subprocess.run(
            ["systemctl", "is-active", unit],
            capture_output=True,
            text=True,
            timeout=3,
            shell=False,
            check=False,
        )
        return (proc.stdout.strip() or proc.stderr.strip() or "inactive")
    except FileNotFoundError:
        return "systemd_not_present"
    except Exception:
        return "unknown"


def check_systemd_units() -> dict[str, str]:
    # Detect actual PostgreSQL service name on Rocky 9/10 (postgresql.service vs postgresql-17/16)
    pg_unit = "postgresql.service"
    for cand in ("postgresql.service", "postgresql-17.service", "postgresql-16.service"):
        st = _is_unit_active(cand)
        if st == "active":
            pg_unit = cand
            break

    units = [
        "servicedelivery-api.service",
        "servicedelivery-scheduler.timer",
        "servicedelivery-sidecar.service",
        "nginx.service",
        pg_unit,
    ]
    return {unit: _is_unit_active(unit) for unit in units}


def check_ssl_certificate() -> dict[str, Any]:
    settings = get_sidecar_settings()
    cert_path = Path(settings.ssl_cert_path)
    if not cert_path.is_file():
        return {"status": "missing", "path": str(cert_path)}
    try:
        proc = subprocess.run(
            ["openssl", "x509", "-in", str(cert_path), "-noout", "-subject", "-issuer", "-enddate"],
            capture_output=True,
            text=True,
            timeout=4,
            shell=False,
            check=False,
        )
        if proc.returncode != 0:
            return {"status": "error", "error": proc.stderr.strip()}
        out = proc.stdout
        subj = re.search(r"subject=(.*)", out)
        iss = re.search(r"issuer=(.*)", out)
        end = re.search(r"notAfter=(.*)", out)
        days_left = None
        expires_at = end.group(1).strip() if end else None
        if expires_at:
            for fmt in ("%b %d %H:%M:%S %Y %Z", "%b  %d %H:%M:%S %Y %Z"):
                try:
                    exp_dt = datetime.strptime(expires_at, fmt).replace(tzinfo=timezone.utc)
                    days_left = (exp_dt - datetime.now(timezone.utc)).days
                    expires_at = exp_dt.isoformat()
                    break
                except ValueError:
                    continue
        st = "healthy"
        if days_left is not None and days_left < 0:
            st = "expired"
        elif days_left is not None and days_left <= 15:
            st = "warning"
        return {
            "status": st,
            "subject": subj.group(1).strip() if subj else "",
            "issuer": iss.group(1).strip() if iss else "",
            "expires_at": expires_at,
            "days_remaining": days_left,
            "path": str(cert_path),
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def _fetch_app_integrations_metadata() -> dict[str, Any] | None:
    settings = get_sidecar_settings()
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(settings.main_app_integrations_url)
            if resp.status_code == 200:
                return resp.json()
    except Exception:
        return None
    return None


def check_external_integrations(meta: dict[str, Any] | None) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    # 1. Internet / GitHub / PyPI connectivity
    gh = _https_probe("https://api.github.com", timeout=3.0)
    checks.append(
        {
            "category": "Internet / Actualizaciones",
            "name": "GitHub & PyPI (HTTPS)",
            "status": gh["status"],
            "latency_ms": gh.get("latency_ms"),
            "detail": "Acceso HTTPS saliente disponible para actualizaciones y certificados"
            if gh["status"] == "healthy"
            else (gh.get("error") or "Sin conectividad HTTPS"),
        }
    )

    if meta is None:
        checks.append(
            {
                "category": "Integraciones App",
                "name": "Metadatos desde API Principal",
                "status": "unreachable",
                "detail": "La API principal (:8000) no respondió; no se pudieron leer AD/Correo/Oracle configurados.",
            }
        )
        return checks

    # 2. Active Directory / LDAP
    ad_domains = [d for d in (meta.get("ad_domains") or []) if d.get("is_active")]
    if not ad_domains:
        checks.append(
            {
                "category": "Directorio",
                "name": "Active Directory / LDAP",
                "status": "not_configured",
                "detail": "Sin dominio AD activo configurado.",
            }
        )
    for dom in ad_domains:
        raw_url = dom.get("ldap_url") or ""
        parsed = urlparse(raw_url if "://" in raw_url else f"ldap://{raw_url}")
        host = parsed.hostname or dom.get("domain_name") or ""
        port = parsed.port or (636 if dom.get("use_ssl") or parsed.scheme == "ldaps" else 389)
        probe = _tcp_probe(host, port, timeout=2.5) if host else {"status": "unreachable", "error": "Host vacío"}
        checks.append(
            {
                "category": "Directorio",
                "name": f"Active Directory ({dom.get('domain_name')})",
                "status": probe["status"],
                "latency_ms": probe.get("latency_ms"),
                "detail": f"{'LDAPS' if dom.get('use_ssl') else 'LDAP'} {host}:{port}"
                + (f" · Error: {probe['error']}" if probe.get("error") else ""),
            }
        )

    # 3. SSO Microsoft Entra ID
    sso = meta.get("sso") or {}
    if sso.get("enabled"):
        entra = _https_probe("https://login.microsoftonline.com", timeout=3.0)
        checks.append(
            {
                "category": "Identidad SSO",
                "name": "Microsoft Entra ID (OIDC)",
                "status": entra["status"],
                "latency_ms": entra.get("latency_ms"),
                "detail": "SSO activo (login.microsoftonline.com)"
                if entra["status"] == "healthy"
                else (entra.get("error") or "No accesible"),
            }
        )

    # 4. Email Channels (SMTP + Inbound M365 Graph / IMAP)
    channels = [c for c in (meta.get("email_channels") or []) if c.get("is_active")]
    if not channels:
        checks.append(
            {
                "category": "Correo",
                "name": "Canales SMTP / Entrante",
                "status": "not_configured",
                "detail": "Sin canal de correo activo configurado.",
            }
        )
    for ch in channels:
        if ch.get("smtp_host"):
            sp = _tcp_probe(ch["smtp_host"], int(ch.get("smtp_port") or 25), timeout=2.5)
            checks.append(
                {
                    "category": "Correo Saliente",
                    "name": f"SMTP ({ch.get('name')})",
                    "status": sp["status"],
                    "latency_ms": sp.get("latency_ms"),
                    "detail": f"{ch['smtp_host']}:{ch.get('smtp_port')}"
                    + (f" · Error: {sp['error']}" if sp.get("error") else ""),
                }
            )
        proto = (ch.get("inbound_protocol") or "none").lower()
        if proto in ("m365_graph", "m365_oauth"):
            gp = _https_probe("https://graph.microsoft.com/v1.0/$metadata", timeout=3.0)
            checks.append(
                {
                    "category": "Correo Entrante",
                    "name": f"M365 Graph OAuth2 ({ch.get('oauth_mailbox') or ch.get('name')})",
                    "status": gp["status"],
                    "latency_ms": gp.get("latency_ms"),
                    "detail": "graph.microsoft.com:443"
                    + (f" · Error: {gp['error']}" if gp.get("error") else ""),
                }
            )
        elif proto == "imap" and ch.get("imap_host"):
            ip = _tcp_probe(ch["imap_host"], int(ch.get("imap_port") or 993), timeout=2.5)
            checks.append(
                {
                    "category": "Correo Entrante",
                    "name": f"IMAP ({ch.get('name')})",
                    "status": ip["status"],
                    "latency_ms": ip.get("latency_ms"),
                    "detail": f"{ch['imap_host']}:{ch.get('imap_port')}"
                    + (f" · Error: {ip['error']}" if ip.get("error") else ""),
                }
            )

    # 5. Oracle DB CMDB Connectors
    oracles = [o for o in (meta.get("oracle_connectors") or []) if o.get("is_active")]
    if not oracles:
        checks.append(
            {
                "category": "CMDB Oracle",
                "name": "Conector Oracle DB",
                "status": "not_configured",
                "detail": "Sin conector Oracle DB activo.",
            }
        )
    for oc in oracles:
        op = _tcp_probe(oc["host"], int(oc.get("port") or 1521), timeout=2.5)
        ic_dir = oc.get("instant_client_dir") or "/opt/oracle/instantclient_19"
        ic_ok = Path(ic_dir, "libclntsh.so.19.1").exists() or Path(ic_dir).is_dir()
        target_label = oc.get("service_name") or oc.get("sid") or ""
        mode_txt = f"Thick ({'IC19 OK' if ic_ok else 'IC19 faltante'})" if oc.get("use_thick_mode") else "Thin"
        checks.append(
            {
                "category": "CMDB Oracle",
                "name": f"Oracle DB ({oc.get('name')})",
                "status": op["status"],
                "latency_ms": op.get("latency_ms"),
                "detail": f"{oc['host']}:{oc.get('port')}/{target_label} · {mode_txt}"
                + (f" · Error: {op['error']}" if op.get("error") else ""),
            }
        )

    return checks


def get_runtime_components(meta: dict[str, Any] | None) -> dict[str, Any]:
    settings = get_sidecar_settings()
    git_commit = None
    git_branch = None
    try:
        p1 = subprocess.run(
            ["git", "-c", f"safe.directory={settings.app_repo_dir}", "-C", settings.app_repo_dir, "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=3, shell=False, check=False,
        )
        if p1.returncode == 0:
            git_commit = p1.stdout.strip()
        p2 = subprocess.run(
            ["git", "-c", f"safe.directory={settings.app_repo_dir}", "-C", settings.app_repo_dir, "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=3, shell=False, check=False,
        )
        if p2.returncode == 0:
            git_branch = p2.stdout.strip()
    except Exception:
        pass

    node_ver = None
    for candidate in ("/usr/local/node22/bin/node", "node"):
        try:
            pn = subprocess.run([candidate, "-v"], capture_output=True, text=True, timeout=2, shell=False, check=False)
            if pn.returncode == 0:
                node_ver = pn.stdout.strip()
                break
        except Exception:
            continue

    libs: dict[str, str] = {}
    py_bin = settings.backend_venv_python
    if Path(py_bin).exists():
        script = (
            "import json, sys; "
            "out={'python': sys.version.split()[0]}; "
            "mods=['fastapi','sqlalchemy','psycopg','alembic','cryptography','jwt','ldap3','oracledb','openpyxl','reportlab','httpx']; "
            "\nfor m in mods:\n"
            "  try:\n"
            "    mod=__import__(m); out[m]=getattr(mod,'__version__','ok')\n"
            "  except Exception:\n"
            "    out[m]='MISSING'\n"
            "print(json.dumps(out))"
        )
        try:
            pp = subprocess.run([py_bin, "-c", script], capture_output=True, text=True, timeout=4, shell=False, check=False)
            if pp.returncode == 0:
                import json as _json
                libs = _json.loads(pp.stdout.strip())
        except Exception:
            pass

    ic_path = Path("/opt/oracle/instantclient_19")
    libs["oracle_instant_client_19"] = (
        "Instalado (/opt/oracle/instantclient_19)"
        if (ic_path / "libclntsh.so.19.1").exists()
        else "No instalado"
    )
    if node_ver:
        libs["node_js"] = node_ver

    return {
        "git_commit": git_commit,
        "git_branch": git_branch,
        "alembic_version": (meta or {}).get("alembic_version"),
        "base_url": (meta or {}).get("base_url"),
        "counts": (meta or {}).get("counts") or {},
        "libraries": libs,
    }


def get_infrastructure_snapshot() -> dict[str, Any]:
    meta = _fetch_app_integrations_metadata()
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "metrics": get_system_metrics(),
        "services": {
            "main_app": check_main_app_health(),
            "postgresql": check_postgres_tcp(),
            "systemd": check_systemd_units(),
            "ssl_certificate": check_ssl_certificate(),
        },
        "integrations": check_external_integrations(meta),
        "components": get_runtime_components(meta),
    }
