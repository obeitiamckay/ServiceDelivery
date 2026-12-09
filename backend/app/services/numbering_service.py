"""Phase 7: Atomic, concurrency-safe entity numbering (INC, SOL, PRB, CHG, KE, KB).

Uses PostgreSQL `INSERT ... ON CONFLICT (catalog_id, ticket_type) DO UPDATE ... RETURNING`
so simultaneous creations never collide — even on the very first record for a catalog.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import SystemSetting, TicketSequence

DEFAULT_PREFIXES: dict[str, str] = {
    "incidente": "INC",
    "solicitud": "SOL",
    "problema": "PRB",
    "cambio": "CHG",
    "known_error": "KE",
    "kb_article": "KB",
}


def next_atomic_number(db: Session, catalog_id: uuid.UUID, entity_key: str) -> str:
    """Atomically allocates and formats the next sequential number for INC/SOL/PRB/CHG/KE/KB."""
    sys_settings = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
    numbering = (sys_settings.numbering_config or {}) if sys_settings else {}
    cfg = numbering.get(entity_key) or {}
    prefix = str(cfg.get("prefix") or DEFAULT_PREFIXES.get(entity_key, "REC")).upper()
    padding = max(1, int(cfg.get("padding") or 4))

    stmt = (
        pg_insert(TicketSequence)
        .values(catalog_id=catalog_id, ticket_type=entity_key, last_number=1)
        .on_conflict_do_update(
            index_elements=[TicketSequence.catalog_id, TicketSequence.ticket_type],
            set_={"last_number": TicketSequence.last_number + 1},
        )
        .returning(TicketSequence.last_number)
    )
    next_val = db.execute(stmt).scalar_one()
    return f"{prefix}-{int(next_val):0{padding}d}"
