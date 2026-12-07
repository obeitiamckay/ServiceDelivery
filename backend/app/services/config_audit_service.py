import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import ConfigAuditLog, User

SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "smtp_password",
    "imap_password",
    "bind_password",
    "auth_token",
}


def sanitize_config_snapshot(value: Any) -> Any:
    """Recursively masks secret/password fields before writing to config_audit_logs."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            if any(sk in k.lower() for sk in SENSITIVE_KEYS):
                cleaned[k] = "***" if v else ""
            else:
                cleaned[k] = sanitize_config_snapshot(v)
        return cleaned
    if isinstance(value, list):
        return [sanitize_config_snapshot(item) for item in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


class ConfigAuditService:
    """Records immutable audit entries for every administrative configuration change."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def record(
        self,
        *,
        section: str,
        entity_type: str,
        action: str,
        entity_id: str | uuid.UUID | None = None,
        catalog_id: uuid.UUID | None = None,
        actor: User | None = None,
        before_value: dict[str, Any] | None = None,
        after_value: dict[str, Any] | None = None,
        summary: str | None = None,
    ) -> ConfigAuditLog:
        entry = ConfigAuditLog(
            catalog_id=catalog_id,
            section=section,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            action=action,
            actor_id=actor.id if actor else None,
            actor_name=actor.display_name if actor else "Sistema",
            actor_upn=actor.upn if actor else None,
            before_value=sanitize_config_snapshot(before_value) if before_value is not None else None,
            after_value=sanitize_config_snapshot(after_value) if after_value is not None else None,
            summary=summary[:300] if summary else None,
        )
        self.db.add(entry)
        self.db.flush()
        return entry
