"""Phase 6 services: KB suggestions, CMDB CI impact analysis, and automatic ticket-CI linking."""

from __future__ import annotations

import re
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    AssetTicketLink,
    CmdbAsset,
    CmdbCiRelation,
    KbArticle,
    LifecycleAuditEvent,
    Ticket,
    User,
)

STOPWORDS_ES = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "en",
    "con", "por", "para", "sin", "sobre", "entre", "que", "como", "cuando",
    "donde", "este", "esta", "estos", "estas", "mi", "mis", "tu", "su", "no",
    "si", "al", "se", "es", "son", "fue", "hay", "muy", "mas", "pero", "o", "y",
}


def _tokenize(text: str) -> set[str]:
    words = re.findall(r"[a-zA-Z0-9áéíóúñÁÉÍÓÚÑ_-]{3,}", text.lower())
    return {w for w in words if w not in STOPWORDS_ES}


def suggest_kb_articles(
    db: Session,
    *,
    catalog_id: uuid.UUID,
    query: str = "",
    category_id: uuid.UUID | None = None,
    include_internal: bool = False,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Suggests relevant published KB articles by ticket title/keywords and/or category."""
    stmt = select(KbArticle).where(
        KbArticle.catalog_id == catalog_id,
        KbArticle.status == "publicado",
    )
    if not include_internal:
        stmt = stmt.where(KbArticle.visibility == "public")
    articles = list(db.scalars(stmt))
    if not articles:
        return []

    tokens = _tokenize(query)
    scored: list[tuple[float, KbArticle]] = []
    for art in articles:
        score = 0.0
        if category_id is not None and art.ticket_category_id == category_id:
            score += 4.0
        if tokens:
            title_l = art.title.lower()
            summary_l = (art.summary or "").lower()
            content_l = art.content.lower()
            tags_l = " ".join(str(t).lower() for t in (art.tags or []))
            for tok in tokens:
                if tok in title_l:
                    score += 3.0
                if tok in tags_l:
                    score += 2.5
                if tok in summary_l:
                    score += 1.5
                if tok in content_l:
                    score += 1.0
        elif category_id is None:
            # No query and no category -> rank by helpfulness & views
            score = 0.1 + art.helpful_count * 0.2 + art.view_count * 0.01

        if score > 0:
            scored.append((score, art))

    scored.sort(key=lambda pair: (-pair[0], -pair[1].helpful_count, -pair[1].view_count))
    return [
        {
            "id": str(art.id),
            "article_number": art.article_number,
            "title": art.title,
            "summary": art.summary or art.content[:180],
            "category_name": art.category_name,
            "visibility": art.visibility,
            "tags": art.tags or [],
            "helpful_count": art.helpful_count,
            "relevance_score": round(sc, 2),
        }
        for sc, art in scored[:limit]
    ]


def auto_link_ticket_cis(
    db: Session,
    ticket: Ticket,
    requester: User | None,
    *,
    now: datetime | None = None,
) -> list[uuid.UUID]:
    """Automatically links matching active CMDB CIs when a ticket is created.

    Matches by:
    1) ticket.device_name == asset.asset_tag or asset.name (case-insensitive)
    2) ticket.title or ticket.description mentioning an active asset.asset_tag (len >= 4)
    3) requester owning an active CI (owner_user_id == requester.id)
    """
    assets = list(
        db.scalars(
            select(CmdbAsset).where(
                CmdbAsset.catalog_id == ticket.catalog_id,
                CmdbAsset.status != "retirado",
            )
        )
    )
    if not assets:
        return []

    dev_lower = (ticket.device_name or "").strip().lower()
    text_blob = f"{ticket.title or ''} {ticket.description or ''}".lower()
    matched: list[tuple[CmdbAsset, str]] = []

    for asset in assets:
        tag_l = asset.asset_tag.strip().lower()
        name_l = asset.name.strip().lower()
        reason: str | None = None
        if dev_lower and (dev_lower == tag_l or dev_lower == name_l):
            reason = "device_name"
        elif len(tag_l) >= 4 and re.search(r"(?<![a-z0-9])" + re.escape(tag_l) + r"(?![a-z0-9])", text_blob):
            reason = "asset_tag_mention"
        elif requester is not None and asset.owner_user_id == requester.id:
            reason = "requester_owner"
        if reason:
            matched.append((asset, reason))

    if not matched:
        return []

    ts = now or datetime.now(timezone.utc)
    linked_ids: list[uuid.UUID] = []
    for asset, reason in matched:
        exists = db.scalar(
            select(AssetTicketLink).where(
                AssetTicketLink.asset_id == asset.id,
                AssetTicketLink.ticket_id == ticket.id,
            )
        )
        if exists is None:
            db.add(AssetTicketLink(asset_id=asset.id, ticket_id=ticket.id))
            linked_ids.append(asset.id)
            db.add(
                LifecycleAuditEvent(
                    catalog_id=ticket.catalog_id,
                    entity_type="ticket",
                    entity_id=str(ticket.id),
                    event_type="ticket.auto_linked_ci",
                    actor_name="Motor CMDB",
                    new_state={
                        "asset_id": str(asset.id),
                        "asset_tag": asset.asset_tag,
                        "asset_name": asset.name,
                        "match_reason": reason,
                    },
                    occurred_at=ts,
                )
            )
    if linked_ids:
        db.flush()
    return linked_ids


def analyze_ci_impact(db: Session, root_asset: CmdbAsset) -> dict[str, Any]:
    """Traverses CMDB CI relationships to determine downstream & business service impact.

    Impact propagates from `cur` to `other` when:
    - `other --depende_de--> cur` (other depends on cur)
    - `cur --aloja_a--> other` (cur hosts other)
    - `other --conecta_con--> cur` or `cur --conecta_con--> other` (direct connectivity)
    """
    all_assets = {
        a.id: a
        for a in db.scalars(select(CmdbAsset).where(CmdbAsset.catalog_id == root_asset.catalog_id))
    }
    all_rels = list(
        db.scalars(
            select(CmdbCiRelation).where(CmdbCiRelation.catalog_id == root_asset.catalog_id)
        )
    )

    # Build directed impact adjacency: affected_by[cur] -> list[(affected_id, via_relation)]
    adj: dict[uuid.UUID, list[tuple[uuid.UUID, str]]] = {aid: [] for aid in all_assets}
    for rel in all_rels:
        if rel.relation_type == "depende_de":
            # source depends on target -> if target fails, source is impacted
            if rel.target_asset_id in adj:
                adj[rel.target_asset_id].append((rel.source_asset_id, "depende_de"))
        elif rel.relation_type == "aloja_a":
            # source hosts target -> if source fails, target is impacted
            if rel.source_asset_id in adj:
                adj[rel.source_asset_id].append((rel.target_asset_id, "aloja_a"))
        elif rel.relation_type == "conecta_con":
            # symmetric connectivity impact
            if rel.source_asset_id in adj:
                adj[rel.source_asset_id].append((rel.target_asset_id, "conecta_con"))
            if rel.target_asset_id in adj:
                adj[rel.target_asset_id].append((rel.source_asset_id, "conecta_con"))

    visited: dict[uuid.UUID, tuple[int, str]] = {root_asset.id: (0, "root")}
    queue: deque[uuid.UUID] = deque([root_asset.id])

    while queue:
        cur = queue.popleft()
        cur_depth = visited[cur][0]
        for nxt, via in adj.get(cur, []):
            if nxt not in visited:
                visited[nxt] = (cur_depth + 1, via)
                queue.append(nxt)

    impacted_cis: list[dict[str, Any]] = []
    impacted_services: list[dict[str, Any]] = []
    for aid, (depth, via) in visited.items():
        if aid == root_asset.id:
            continue
        asset = all_assets.get(aid)
        if asset is None:
            continue
        entry = {
            "id": str(asset.id),
            "asset_tag": asset.asset_tag,
            "name": asset.name,
            "asset_type_code": asset.asset_type_code,
            "criticality": asset.criticality,
            "is_business_service": asset.is_business_service,
            "status": asset.status,
            "depth": depth,
            "via_relation": via,
        }
        impacted_cis.append(entry)
        if asset.is_business_service:
            impacted_services.append(entry)

    impacted_cis.sort(key=lambda x: (x["depth"], x["name"]))
    impacted_services.sort(key=lambda x: (x["depth"], x["name"]))

    return {
        "root_asset_id": str(root_asset.id),
        "root_asset_tag": root_asset.asset_tag,
        "root_asset_name": root_asset.name,
        "total_impacted_cis": len(impacted_cis),
        "total_impacted_services": len(impacted_services),
        "impacted_services": impacted_services,
        "impacted_cis": impacted_cis,
    }
