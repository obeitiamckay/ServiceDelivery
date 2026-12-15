from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class SidecarSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    sidecar_host: str = "0.0.0.0"
    sidecar_port: int = 5000

    sidecar_admin_user: str = "ops_admin"
    sidecar_admin_password: str = "CambiaEstaClaveSegura2026!"
    sidecar_jwt_secret: str = "dev-sidecar-secret-change-in-production-32bytes"
    sidecar_jwt_algorithm: str = "HS256"
    sidecar_jwt_expire_minutes: int = 240

    main_app_health_url: str = "http://127.0.0.1:8000/api/v1/health"
    main_app_integrations_url: str = "http://127.0.0.1:8000/api/v1/health/integrations"
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432

    log_dir: str = "/var/log/servicedelivery"
    data_dir: str = "/var/lib/servicedelivery-sidecar"
    scripts_dir: str = "/opt/servicedelivery/scripts"
    app_repo_dir: str = "/opt/servicedelivery"
    backend_venv_python: str = "/opt/servicedelivery/venv/bin/python"
    ssl_cert_path: str = "/etc/servicedelivery/ssl/servicedelivery.crt"
    use_sudo: bool = True


@lru_cache
def get_sidecar_settings() -> SidecarSettings:
    return SidecarSettings()
