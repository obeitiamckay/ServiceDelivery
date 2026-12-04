from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ServiceDelivery ITSM"
    app_version: str = "0.1.0"
    environment: Literal["development", "staging", "production", "test"] = "development"
    api_v1_prefix: str = "/api/v1"

    database_url: str = (
        "postgresql+psycopg://servicedesk:servicedesk_dev@localhost:5432/servicedesk"
    )
    db_pool_size: int = 10
    db_max_overflow: int = 20

    # Parametrización global por defecto
    default_language: Literal["es", "en"] = "es"
    default_language_mode: Literal["es_only", "bilingual"] = "es_only"
    max_service_catalogs: int = 5
    max_technicians_per_catalog: int = 50

    # Seguridad y JWT
    jwt_secret_key: str = "dev-change-in-production-servicedelivery-secret-key-32bytes"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480

    # Límite de subida multimedia (ej. 250 MB para videos de evidencia)
    max_media_upload_bytes: int = 250 * 1024 * 1024
    media_chunk_size: int = 64 * 1024  # 64 KiB streaming chunks

    # Observabilidad y logs estructurados
    log_dir: str = "logs"
    log_level: str = "INFO"
    log_max_bytes: int = 20 * 1024 * 1024  # 20 MB por archivo
    log_backup_count: int = 10


@lru_cache
def get_settings() -> Settings:
    return Settings()
