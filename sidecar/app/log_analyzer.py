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
        "title": "Fallo de conexión o saturación en PostgreSQL",
        "remediation": (
            "Verifica que 'postgresql.service' esté activo en Infraestructura, revisa DATABASE_URL en "
            "/etc/servicedelivery/servicedelivery.env y valida conexiones activas en PostgreSQL."
        ),
    },
    {
        "id": "ldap_tls",
        "pattern": re.compile(
            r"(ldap|ldaps|invalidcredentials|ssl.*certificate|636|bind_dn)", re.IGNORECASE
        ),
        "title": "Error de autenticación o certificado TLS con Active Directory / LDAP",
        "remediation": (
            "Valida credenciales del bind_dn, puerto LDAPS (636) en firewall y que el certificado "
            "CA corporativo esté instalado en /etc/pki/ca-trust/source/anchors/ (update-ca-trust)."
        ),
    },
    {
        "id": "entra_sso",
        "pattern": re.compile(
            r"(entra|aadsts|rs256|jwks|openid|sso.*callback|invalid.*id_token)", re.IGNORECASE
        ),
        "title": "Error de inicio de sesión SSO Microsoft Entra ID",
        "remediation": (
            "Verifica Redirect URI (https://service.mayszl.com/api/v1/auth/sso/entra/callback), "
            "vigencia del Client Secret en Entra ID y que 'cryptography' esté instalado en el venv."
        ),
    },
    {
        "id": "email_smtp_imap",
        "pattern": re.compile(
            r"(smtp|imap|graph\.microsoft|m365|mail\.readwrite|authenticationfailed|starttls|587|993|logindisabled)",
            re.IGNORECASE,
        ),
        "title": "Error en canal de correo (SMTP Relay / M365 Graph OAuth2 / IMAP)",
        "remediation": (
            "Comprueba conectividad al relay SMTP o a graph.microsoft.com, permiso 'Mail.ReadWrite' "
            "(Application) con Admin Consent en Entra ID y vigencia del Client Secret."
        ),
    },
    {
        "id": "oracle_cmdb",
        "pattern": re.compile(
            r"(ora-\d+|dpy-\d+|oracledb|instantclient|fscmrestapi|oracle.*db|oracle.*erp)",
            re.IGNORECASE,
        ),
        "title": "Error de conexión o sincronización CMDB con Oracle",
        "remediation": (
            "Verifica conectividad TCP al servidor Oracle (:1521), que Oracle Instant Client 19c esté "
            "en /opt/oracle/instantclient_19 (modo Thick para Oracle 11g) y la consulta SELECT de solo lectura."
        ),
    },
    {
        "id": "disk_or_perm",
        "pattern": re.compile(
            r"(no space left|permissionerror|permission denied|readonly|errno 13|errno 28)",
            re.IGNORECASE,
        ),
        "title": "Problema de espacio en disco o permisos de archivo",
        "remediation": (
            "Revisa espacio libre en disco en Infraestructura, limpia respaldos antiguos en "
            "/var/lib/servicedelivery/backups y verifica permisos de /var/log/servicedelivery."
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


def _matches_source(filename: str, source: str | None) -> bool:
    if not source or source == "all":
        return True
    fn = filename.lower()
    if source == "api":
        return "api" in fn
    if source == "worker":
        return "worker" in fn or "scheduler" in fn
    if source == "backup":
        return "backup" in fn
    if source == "sidecar":
        return "sidecar" in fn
    return True


def _tail_lines(fp: Path, max_lines: int = 2500) -> list[str]:
    """Reads the last max_lines efficiently so multi-megabyte JSONL files never stall."""
    try:
        size = fp.stat().st_size
        read_bytes = min(size, 2 * 1024 * 1024)  # Last 2 MB is plenty for live diagnostics
        with fp.open("rb") as fh:
            if size > read_bytes:
                fh.seek(size - read_bytes)
            chunk = fh.read().decode("utf-8", errors="replace")
        lines = chunk.splitlines()
        if size > read_bytes and lines:
            lines = lines[1:]  # Drop possibly partial first line
        return lines[-max_lines:]
    except OSError:
        return []


def read_and_analyze_logs(
    *,
    level: str | None = None,
    query: str | None = None,
    source: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    settings = get_sidecar_settings()
    log_dir = Path(settings.log_dir)
    entries: list[dict[str, Any]] = []
    files_found: list[str] = []

    dt_from = _parse_iso(date_from)
    dt_to = _parse_iso(date_to)
    needle = query.lower().strip() if query else None
    target_level = level.upper().strip() if level else None

    severity_summary = Counter({"CRITICAL": 0, "ERROR": 0, "WARNING": 0, "INFO": 0})
    total_scanned = 0

    if log_dir.is_dir():
        # Include active .jsonl and .log files (skip huge rotated .jsonl.4 unless specifically needed)
        files = sorted(
            [
                p
                for p in log_dir.iterdir()
                if p.is_file()
                and (p.name.endswith(".jsonl") or p.name.endswith(".log"))
                and not p.name.startswith("install_")
            ],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        files_found = [p.name for p in files]

        for fp in files:
            if not _matches_source(fp.name, source):
                continue
            lines = _tail_lines(fp, max_lines=2000)
            for raw_line in reversed(lines):
                if not raw_line.strip():
                    continue
                total_scanned += 1
                try:
                    rec = json.loads(raw_line)
                except json.JSONDecodeError:
                    inferred_lvl = (
                        "ERROR"
                        if re.search(r"\b(error|exception|traceback|failed)\b", raw_line, re.I)
                        else "WARNING"
                        if re.search(r"\bwarn", raw_line, re.I)
                        else "INFO"
                    )
                    rec = {
                        "timestamp": None,
                        "level": inferred_lvl,
                        "service": fp.stem,
                        "message": raw_line,
                    }

                rec_level = str(rec.get("level", "INFO")).upper()
                if rec_level in severity_summary:
                    severity_summary[rec_level] += 1

                if target_level:
                    if target_level == "ERRORS_AND_WARNINGS":
                        if rec_level not in ("ERROR", "CRITICAL", "WARNING"):
                            continue
                    elif rec_level != target_level:
                        continue

                rec_ts = _parse_iso(rec.get("timestamp"))
                if dt_from and rec_ts and rec_ts < dt_from:
                    continue
                if dt_to and rec_ts and rec_ts > dt_to:
                    continue

                haystack = f"{rec.get('message', '')} {rec.get('traceback', '')} {rec.get('service', '')}".lower()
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
                    "Expande el detalle o traceback en las filas marcadas como ERROR/CRITICAL "
                    "para ver el endpoint y el request_id exacto."
                ),
            }
        )

    return {
        "log_dir": str(log_dir),
        "files_found": files_found,
        "summary": {
            "total_scanned": total_scanned,
            "critical": severity_summary["CRITICAL"],
            "error": severity_summary["ERROR"],
            "warning": severity_summary["WARNING"],
            "info": severity_summary["INFO"],
        },
        "total_returned": len(entries),
        "entries": entries,
        "insights": insights,
    }
