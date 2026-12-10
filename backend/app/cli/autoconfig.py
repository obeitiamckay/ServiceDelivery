"""CLI to export and import complete ServiceDelivery ITSM autoconfiguration files.

Usage:
    python -m app.cli.autoconfig export -o /ruta/servicedelivery-autoconfig.json [--no-secrets]
    python -m app.cli.autoconfig import /ruta/servicedelivery-autoconfig.json [--sync-ad]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.db.models import SystemSetting
from app.db.session import SessionLocal
from app.services.autoconfig_service import export_autoconfig, import_autoconfig
from sqlalchemy import select


def _detect_deploy_meta(db: Any, *, include_secrets: bool) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    sys_cfg = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
    if sys_cfg and sys_cfg.base_url:
        parsed = urlparse(sys_cfg.base_url)
        if parsed.hostname:
            meta["domain"] = parsed.hostname

    # Read /etc/servicedelivery/ssl-dns.env if present
    dns_env_path = Path("/etc/servicedelivery/ssl-dns.env")
    if dns_env_path.is_file():
        try:
            raw_env = dns_env_path.read_text(encoding="utf-8")
            env_vars: dict[str, str] = {}
            for line in raw_env.splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                env_vars[k.strip()] = v.strip().strip('"').strip("'")
            if "CF_Token" in env_vars:
                meta["ssl_mode"] = "dns"
                meta["dns_provider"] = "dns_cf"
            elif "GD_Key" in env_vars:
                meta["ssl_mode"] = "dns"
                meta["dns_provider"] = "dns_gd"
            elif "AWS_ACCESS_KEY_ID" in env_vars:
                meta["ssl_mode"] = "dns"
                meta["dns_provider"] = "dns_aws"
            if include_secrets and env_vars:
                meta["ssl_dns_env"] = env_vars
        except Exception:
            pass

    # Detect Let's Encrypt account email from acme.sh account.conf if present
    for acct_path in (
        Path("/root/.acme.sh/account.conf"),
        Path("/etc/servicedelivery/ssl.env"),
    ):
        if acct_path.is_file():
            try:
                txt = acct_path.read_text(encoding="utf-8", errors="ignore")
                m = re.search(r"ACCOUNT_EMAIL=['\"]?([^'\"\s]+)['\"]?", txt)
                if m:
                    meta["le_email"] = m.group(1)
                    break
            except Exception:
                pass
    if "le_email" not in meta and meta.get("domain"):
        parts = meta["domain"].split(".", 1)
        if len(parts) == 2:
            meta["le_email"] = f"infraestructura@{parts[1]}"
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli.autoconfig",
        description="Exporta o importa la autoconfiguración completa de ServiceDelivery ITSM.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_exp = sub.add_parser("export", help="Exporta toda la configuración actual a JSON")
    p_exp.add_argument("-o", "--output", required=True, help="Ruta del archivo JSON de salida")
    p_exp.add_argument(
        "--no-secrets",
        action="store_true",
        help="Omitir contraseñas y secretos (genera plantilla sanitizada)",
    )
    p_exp.add_argument("--le-email", default="", help="Correo Let's Encrypt a incluir en deploy")

    p_imp = sub.add_parser("import", help="Aplica un archivo de autoconfiguración JSON")
    p_imp.add_argument("input_file", help="Ruta del archivo JSON a importar")
    p_imp.add_argument(
        "--sync-ad",
        action="store_true",
        help="Ejecutar sincronización inicial de Active Directory tras importar",
    )

    args = parser.parse_args(argv)
    db = SessionLocal()
    try:
        if args.command == "export":
            include_secrets = not args.no_secrets
            deploy_meta = _detect_deploy_meta(db, include_secrets=include_secrets)
            if args.le_email:
                deploy_meta["le_email"] = args.le_email
            payload = export_autoconfig(
                db, include_secrets=include_secrets, deploy_meta=deploy_meta
            )
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            try:
                os.chmod(out_path, 0o600)
            except Exception:
                pass
            print(
                json.dumps(
                    {
                        "ok": True,
                        "output": str(out_path),
                        "catalogs": len(payload.get("catalogs") or []),
                        "email_channels": len(payload.get("email_channels") or []),
                        "ad_domains": len(payload.get("ad_domains") or []),
                        "sso_enabled": bool(
                            (payload.get("system_settings") or {}).get("sso_config", {}).get("enabled")
                        ),
                    },
                    ensure_ascii=False,
                )
            )
            return 0

        if args.command == "import":
            in_path = Path(args.input_file)
            if not in_path.is_file():
                print(f"ERROR: No existe el archivo {in_path}", file=sys.stderr)
                return 2
            payload = json.loads(in_path.read_text(encoding="utf-8"))
            res = import_autoconfig(db, payload, run_ad_sync=bool(args.sync_ad))
            print(json.dumps({"ok": True, **res}, ensure_ascii=False))
            return 0
    finally:
        db.close()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
