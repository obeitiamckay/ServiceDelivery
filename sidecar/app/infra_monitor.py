import os
import socket
import subprocess
import time
from typing import Any

import httpx
import psutil

from app.config import get_sidecar_settings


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
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(settings.main_app_health_url)
            if resp.status_code == 200:
                return {"status": "healthy", "http_status": 200, "details": resp.json()}
            return {"status": "degraded", "http_status": resp.status_code}
    except Exception as exc:
        return {"status": "unreachable", "error": str(exc)}


def check_postgres_tcp() -> dict[str, Any]:
    settings = get_sidecar_settings()
    try:
        with socket.create_connection((settings.postgres_host, settings.postgres_port), timeout=2.0):
            return {"status": "healthy", "host": settings.postgres_host, "port": settings.postgres_port}
    except OSError as exc:
        return {"status": "unreachable", "error": str(exc)}


def check_systemd_units() -> dict[str, str]:
    units = [
        "servicedelivery-api.service",
        "servicedelivery-scheduler.timer",
        "nginx.service",
        "postgresql-17.service",
    ]
    statuses: dict[str, str] = {}
    for unit in units:
        try:
            proc = subprocess.run(
                ["systemctl", "is-active", unit],
                capture_output=True,
                text=True,
                timeout=3,
                shell=False,
                check=False,
            )
            statuses[unit] = proc.stdout.strip() or "inactive"
        except FileNotFoundError:
            statuses[unit] = "systemd_not_present"
        except Exception:
            statuses[unit] = "unknown"
    return statuses


def get_infrastructure_snapshot() -> dict[str, Any]:
    return {
        "metrics": get_system_metrics(),
        "services": {
            "main_app": check_main_app_health(),
            "postgresql": check_postgres_tcp(),
            "systemd": check_systemd_units(),
        },
    }
