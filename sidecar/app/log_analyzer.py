import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from app.config import get_sidecar_settings

ERROR_PATTERNS: list[dict[str, Any]] = [
    {
        "id": "db_connection",
        "pattern": re.compile(
            r"(connection refused|operationalerror|pool.*timeout|could not connect to server|5432)",
            re.IGNORECASE,
        ),
        "title": "Fallo de conexión o saturación en PostgreSQL 17",
        "remediation": (
            "Verifica que 'postgresql-17.service' esté activo, revisa DATABASE_URL en "
            "/etc/servicedelivery/servicedelivery.env y valida max_connections en PostgreSQL."
        ),
    },
    {
        "id": "ldap_tls",
        "pattern": re.compile(r"(ldap|ldaps|invalidcredentials|ssl.*certificate|636)", re.IGNORECASE),
        "title": "Error de autenticación o certificado TLS con Active Directory / LDAP",
        "remediation": (
            "Valida credenciales del bind_dn, puerto LDAPS (636) en firewall y que el certificado "
            "CA corporativo esté instalado en /etc/pki/ca-trust/source/anchors/ (update-ca-trust)."
        ),
    },
    {
        "id": "email_smtp_imap",
        "pattern": re.compile(r"(smtp|imap|authenticationfailed|starttls|587|993)", re.IGNORECASE),
        "title": "Error en canal de correo (SMTP / IMAP)",
        "remediation": (
            "Comprueba conectividad al relay local o Exchange/Google, vigencia del App Password/OAuth2 "
            "y el booleano SELinux 'httpd_can_sendmail'."
        ),
    },
    {
        "id": "oracle_erp_rest",
        "pattern": re.compile(r"(fscmrestapi|oracle.*erp|httpx\..*error|401 unauthorized)", re.IGNORECASE),
        "title": "Error de sincronización REST con Oracle ERP",
        "remediation": (
            "Verifica el token Bearer/OAuth2 en ErpRestConfig y que el erp_external_id del activo "
            "exista en Oracle ERP."
        ),
    },
    {
        "id": "disk_or_perm",
        "pattern": re.compile(r"(no space left|permissionerror|readonly|errno 13|errno 28)", re.IGNORECASE),
        "title": "Problema de espacio en disco o permisos de archivo",
        "remediation": (
            "Ejecuta 'df -h' para revisar particiones, limpia respaldos antiguos en "
            "/var/lib/servicedelivery/backups y verifica ownership de usuario 'servicedelivery'."
        ),
    },
]


def _parse_iso(dt_str: str | None) -> datetime | None:
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    except ValueError:
        return None


def read_and_analyze_logs(
    *,
    level: str | None = None,
    query: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    settings = get_sidecar_settings()
    log_dir = Path(settings.log_dir)
    entries: list[dict[str, Any]] = []

    dt_from = _parse_iso(date_from)
    dt_to = _parse_iso(date_to)
    needle = query.lower().strip() if query else None
    target_level = level.upper().strip() if level else None

    if log_dir.is_dir():
        files = sorted(
            [p for p in log_dir.iterdir() if p.is_file() and (".jsonl" in p.name or ".log" in p.name)],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for fp in files:
            try:
                lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for raw_line in reversed(lines):
                if not raw_line.strip():
                    continue
                try:
                    rec = json.loads(raw_line)
                except json.JSONDecodeError:
                    rec = {
                        "timestamp": None,
                        "level": "INFO",
                        "service": fp.name,
                        "message": raw_line,
                    }

                rec_level = str(rec.get("level", "INFO")).upper()
                if target_level and rec_level != target_level:
                    continue

                rec_ts = _parse_iso(rec.get("timestamp"))
                if dt_from and rec_ts and rec_ts < dt_from:
                    continue
                if dt_to and rec_ts and rec_ts > dt_to:
                    continue

                haystack = f"{rec.get('message', '')} {rec.get('traceback', '')}".lower()
                if needle and needle not in haystack:
                    continue

                rec["_file"] = fp.name
                entries.append(rec)
                if len(entries) >= limit:
                    break
            if len(entries) >= limit:
                break

    # Pattern analysis & remediation suggestions
    pattern_counts: Counter[str] = Counter()
    pattern_meta: dict[str, dict[str, str]] = {}
    unclassified_errors = 0

    for rec in entries:
        lvl = str(rec.get("level", "")).upper()
        if lvl not in ("ERROR", "CRITICAL", "WARNING"):
            continue
        blob = f"{rec.get('message', '')}\n{rec.get('traceback', '')}"
        matched = False
        for rule in ERROR_PATTERNS:
            if rule["pattern"].search(blob):
                pid = rule["id"]
                pattern_counts[pid] += 1
                pattern_meta[pid] = {"title": rule["title"], "remediation": rule["remediation"]}
                matched = True
                break
        if not matched and lvl in ("ERROR", "CRITICAL"):
            unclassified_errors += 1

    insights = [
        {
            "pattern_id": pid,
            "count": cnt,
            "title": pattern_meta[pid]["title"],
            "remediation": pattern_meta[pid]["remediation"],
        }
        for pid, cnt in pattern_counts.most_common()
    ]
    if unclassified_errors > 0:
        insights.append(
            {
                "pattern_id": "unhandled_exception",
                "count": unclassified_errors,
                "title": "Excepciones de aplicación sin clasificar",
                "remediation": (
                    "Inspecciona el campo 'traceback' y 'request_id' en las entradas ERROR/CRITICAL "
                    "para identificar el endpoint o servicio exacto."
                ),
            }
        )

    return {
        "log_dir": str(log_dir),
        "total_returned": len(entries),
        "entries": entries,
        "insights": insights,
    }
