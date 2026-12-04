import contextvars
import json
import logging
import sys
import traceback
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from app.core.config import get_settings

request_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
user_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar("user_id", default=None)


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON with ISO-8601 timestamp and correlation context."""

    def __init__(self, service_name: str) -> None:
        super().__init__()
        self.service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        req_id = getattr(record, "request_id", None) or request_id_ctx.get()
        usr_id = getattr(record, "user_id", None) or user_id_ctx.get()

        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "service": self.service_name,
            "request_id": req_id,
            "correlation_id": req_id,
            "user_id": usr_id,
            "logger": record.name,
            "message": record.getMessage(),
        }

        extra_ctx = getattr(record, "context", None)
        if isinstance(extra_ctx, dict) and extra_ctx:
            payload["context"] = extra_ctx

        if record.exc_info:
            payload["traceback"] = "".join(traceback.format_exception(*record.exc_info))

        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(
    service_name: str,
    log_filename: str,
    *,
    log_dir_override: str | None = None,
    max_bytes_override: int | None = None,
    backup_count_override: int | None = None,
) -> logging.Logger:
    settings = get_settings()
    log_dir = Path(log_dir_override or settings.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / log_filename

    formatter = JsonLogFormatter(service_name)
    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=max_bytes_override or settings.log_max_bytes,
        backupCount=backup_count_override or settings.log_backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    root_logger.handlers.clear()
    root_logger.addHandler(file_handler)
    root_logger.addHandler(stream_handler)

    return logging.getLogger(service_name)
