"""Phase 5 API: Agent productivity — parent/child/merge, subtasks, worklog, canned responses, templates & CSAT."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.v1.tickets import _detect_client_ip, _detect_device_name, _serialize_ticket
from app.core.security import get_current_user, require_permission
from app.db.models import (
    CannedResponse,
    CsatSurveyConfig,
    LifecycleAuditEvent,
    SupportGroup,
    Ticket,
    TicketComment,
    TicketCsatResponse,
    TicketRelation,
    TicketTask,
    TicketTemplate,
    TicketWorklog,
    User,
)
from app.db.session import get_db
from app.services.config_audit_service import ConfigAuditService
from app.services.ticket_service import TicketService

router = APIRouter()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def get_or_create_productivity_config(db: Session, catalog_id: uuid.UUID) -> CsatSurveyConfig:
    cfg = db.scalar(select(CsatSurveyConfig).where(CsatSurveyConfig.catalog_id == catalog_id))
    if cfg is None:
        cfg = CsatSurveyConfig(catalog_id=catalog_id)
        db.add(cfg)
        db.flush()
    return cfg


def _serialize_productivity_config(cfg: CsatSurveyConfig) -> dict[str, Any]:
    return {
        "id": str(cfg.id),
        "catalog_id": str(cfg.catalog_id),
        "enabled": cfg.enabled,
        "scale_max": cfg.scale_max,
        "scale_labels": cfg.scale_labels or {"1": "Muy insatisfecho", str(cfg.scale_max): "Muy satisfecho"},
        "question_text": cfg.question_text,
        "comment_prompt": cfg.comment_prompt,
        "block_resolve_with_open_tasks": cfg.block_resolve_with_open_tasks,
    }


def _serialize_task(db: Session, task: TicketTask) -> dict[str, Any]:
    assignee_name = None
    if task.assignee_id:
        u = db.scalar(select(User).where(User.id == task.assignee_id))
        assignee_name = u.display_name if u else None
    return {
        "id": str(task.id),
        "ticket_id": str(task.ticket_id),
        "title": task.title,
        "description": task.description,
        "status": task.status,
        "assignee_id": str(task.assignee_id) if task.assignee_id else None,
        "assignee_name": assignee_name,
        "due_at": task.due_at.isoformat() if task.due_at else None,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "sort_order": task.sort_order,
        "created_at": task.created_at.isoformat(),
    }


def _recompute_worklog_total(db: Session, ticket: Ticket) -> int:
    total = (
        db.scalar(
            select(func.coalesce(func.sum(TicketWorklog.minutes_spent), 0)).where(
                TicketWorklog.ticket_id == ticket.id
            )
        )
        or 0
    )
    ticket.worklog_total_minutes = int(total)
    return int(total)


def _serialize_worklogs(db: Session, ticket: Ticket) -> dict[str, Any]:
    rows = db.execute(
        select(TicketWorklog, User)
        .join(User, User.id == TicketWorklog.agent_id)
        .where(TicketWorklog.ticket_id == ticket.id)
        .order_by(TicketWorklog.worked_at.desc())
    ).all()
    by_agent: dict[str, dict[str, Any]] = {}
    entries: list[dict[str, Any]] = []
    total_min = 0
    for wl, usr in rows:
        total_min += wl.minutes_spent
        aid = str(usr.id)
        if aid not in by_agent:
            by_agent[aid] = {
                "agent_id": aid,
                "agent_name": usr.display_name,
                "total_minutes": 0,
            }
        by_agent[aid]["total_minutes"] += wl.minutes_spent
        entries.append(
            {
                "id": str(wl.id),
                "ticket_id": str(wl.ticket_id),
                "agent_id": aid,
                "agent_name": usr.display_name,
                "minutes_spent": wl.minutes_spent,
                "description": wl.description,
                "is_billable": wl.is_billable,
                "worked_at": wl.worked_at.isoformat(),
            }
        )
    return {
        "ticket_id": str(ticket.id),
        "total_minutes": total_min,
        "by_agent": list(by_agent.values()),
        "entries": entries,
    }


def _serialize_relations_bundle(db: Session, ticket: Ticket) -> dict[str, Any]:
    parent_info = None
    if ticket.parent_ticket_id:
        p = db.scalar(select(Ticket).where(Ticket.id == ticket.parent_ticket_id))
        if p:
            parent_info = {
                "id": str(p.id),
                "ticket_number": p.ticket_number,
                "title": p.title,
                "status_code": p.status_code,
            }
    merged_into = None
    if ticket.merged_into_ticket_id:
        m = db.scalar(select(Ticket).where(Ticket.id == ticket.merged_into_ticket_id))
        if m:
            merged_into = {
                "id": str(m.id),
                "ticket_number": m.ticket_number,
                "title": m.title,
                "status_code": m.status_code,
            }
    children = list(
        db.scalars(
            select(Ticket)
            .where(Ticket.parent_ticket_id == ticket.id)
            .order_by(Ticket.created_at.asc())
        )
    )
    rels = list(
        db.scalars(
            select(TicketRelation).where(
                or_(
                    TicketRelation.source_ticket_id == ticket.id,
                    TicketRelation.target_ticket_id == ticket.id,
                )
            )
        )
    )
    other_ids = {
        r.target_ticket_id if r.source_ticket_id == ticket.id else r.source_ticket_id
        for r in rels
    }
    others_map = (
        {t.id: t for t in db.scalars(select(Ticket).where(Ticket.id.in_(other_ids)))}
        if other_ids
        else {}
    )
    group_ids = {t.support_group_id for t in others_map.values() if t.support_group_id}
    groups_map = (
        {g.id: g.name for g in db.scalars(select(SupportGroup).where(SupportGroup.id.in_(group_ids)))}
        if group_ids
        else {}
    )

    _REL_LABELS: dict[str, tuple[str, str]] = {
        "depends_on": ("Depende de", "Requerido por (Bloquea a)"),
        "blocks": ("Bloquea a", "Depende de"),
        "caused_by": ("Causado por", "Originó a"),
        "duplicate_of": ("Duplicado de", "Tiene duplicado"),
        "related": ("Relacionado con", "Relacionado con"),
    }

    relations_out: list[dict[str, Any]] = []
    for r in rels:
        is_src = r.source_ticket_id == ticket.id
        other_id = r.target_ticket_id if is_src else r.source_ticket_id
        other = others_map.get(other_id)
        if other is None:
            continue
        out_lbl, in_lbl = _REL_LABELS.get(r.relation_type, (r.relation_type, r.relation_type))
        relations_out.append(
            {
                "id": str(r.id),
                "relation_type": r.relation_type,
                "display_label": out_lbl if is_src else in_lbl,
                "direction": "outgoing" if is_src else "incoming",
                "notes": r.notes,
                "ticket_id": str(other.id),
                "ticket_number": other.ticket_number,
                "title": other.title,
                "status_code": other.status_code,
                "priority_code": other.priority_code,
                "support_group_name": (
                    groups_map.get(other.support_group_id) if other.support_group_id else None
                ),
            }
        )
    return {
        "parent": parent_info,
        "merged_into": merged_into,
        "children": [
            {
                "id": str(c.id),
                "ticket_number": c.ticket_number,
                "title": c.title,
                "status_code": c.status_code,
            }
            for c in children
        ],
        "relations": relations_out,
    }


# ---------------------------------------------------------------------------
# 1. Parent / Child, Related Tickets & Duplicate Merge
# ---------------------------------------------------------------------------


class SetParentRequest(BaseModel):
    parent_ticket_id: uuid.UUID | None = None


class CreateRelationRequest(BaseModel):
    target_ticket_id: uuid.UUID
    relation_type: Literal["depends_on", "blocks", "caused_by", "duplicate_of", "related"] = "depends_on"
    notes: str | None = Field(default=None, max_length=500)


class MergeDuplicateRequest(BaseModel):
    target_ticket_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=1000)


@router.get("/tickets/{ticket_id}/relations")
def get_ticket_relations(
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    return _serialize_relations_bundle(db, ticket)


@router.patch("/tickets/{ticket_id}/parent")
def set_ticket_parent(
    ticket_id: uuid.UUID,
    payload: SetParentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    if payload.parent_ticket_id is not None:
        if payload.parent_ticket_id == ticket.id:
            raise HTTPException(status_code=422, detail="Un ticket no puede ser padre de sí mismo")
        parent = db.scalar(select(Ticket).where(Ticket.id == payload.parent_ticket_id))
        if parent is None:
            raise HTTPException(status_code=404, detail="Ticket padre no encontrado")
        # Prevent cycle (walk up parent chain)
        cursor = parent
        while cursor is not None and cursor.parent_ticket_id is not None:
            if cursor.parent_ticket_id == ticket.id:
                raise HTTPException(
                    status_code=422, detail="Relación circular padre/hijo no permitida"
                )
            cursor = db.scalar(select(Ticket).where(Ticket.id == cursor.parent_ticket_id))
        ticket.parent_ticket_id = parent.id
    else:
        ticket.parent_ticket_id = None

    db.add(
        LifecycleAuditEvent(
            catalog_id=ticket.catalog_id,
            entity_type="ticket",
            entity_id=str(ticket.id),
            event_type="ticket.parent_updated",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            new_state={"parent_ticket_id": str(ticket.parent_ticket_id) if ticket.parent_ticket_id else None},
        )
    )
    db.commit()
    return _serialize_relations_bundle(db, ticket)


@router.post("/tickets/{ticket_id}/relations", status_code=status.HTTP_201_CREATED)
def add_ticket_relation(
    ticket_id: uuid.UUID,
    payload: CreateRelationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    if payload.target_ticket_id == ticket.id:
        raise HTTPException(status_code=422, detail="No puedes relacionar un ticket consigo mismo")
    target = db.scalar(select(Ticket).where(Ticket.id == payload.target_ticket_id))
    if target is None:
        raise HTTPException(status_code=404, detail="Ticket destino no encontrado")

    existing = db.scalar(
        select(TicketRelation).where(
            TicketRelation.source_ticket_id == ticket.id,
            TicketRelation.target_ticket_id == target.id,
            TicketRelation.relation_type == payload.relation_type,
        )
    )
    clean_notes = payload.notes.strip() if payload.notes and payload.notes.strip() else None
    rel_labels_map = {
        "depends_on": "Depende de",
        "blocks": "Bloquea a",
        "caused_by": "Causado por",
        "duplicate_of": "Duplicado de",
        "related": "Relacionado con",
    }
    if existing is None:
        db.add(
            TicketRelation(
                source_ticket_id=ticket.id,
                target_ticket_id=target.id,
                relation_type=payload.relation_type,
                notes=clean_notes,
                created_by_id=current_user.id,
            )
        )
        db.add(
            LifecycleAuditEvent(
                catalog_id=ticket.catalog_id,
                entity_type="ticket",
                entity_id=str(ticket.id),
                event_type="ticket.relation_added",
                actor_id=str(current_user.id),
                actor_name=current_user.display_name,
                new_state={
                    "relation_type": payload.relation_type,
                    "relation_label": rel_labels_map.get(payload.relation_type, payload.relation_type),
                    "target_ticket_number": target.ticket_number,
                    "notes": clean_notes,
                },
            )
        )
        db.commit()
    elif clean_notes and existing.notes != clean_notes:
        existing.notes = clean_notes
        db.commit()
    return _serialize_relations_bundle(db, ticket)


@router.delete("/tickets/{ticket_id}/relations/{relation_id}")
def delete_ticket_relation(
    ticket_id: uuid.UUID,
    relation_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    rel = db.scalar(select(TicketRelation).where(TicketRelation.id == relation_id))
    if rel is not None:
        other_id = rel.target_ticket_id if rel.source_ticket_id == ticket.id else rel.source_ticket_id
        other = db.scalar(select(Ticket).where(Ticket.id == other_id))
        db.add(
            LifecycleAuditEvent(
                catalog_id=ticket.catalog_id,
                entity_type="ticket",
                entity_id=str(ticket.id),
                event_type="ticket.relation_removed",
                actor_id=str(current_user.id),
                actor_name=current_user.display_name,
                new_state={
                    "relation_type": rel.relation_type,
                    "target_ticket_number": other.ticket_number if other else str(other_id),
                },
            )
        )
        db.delete(rel)
        db.commit()
    return _serialize_relations_bundle(db, ticket)


@router.post("/tickets/{ticket_id}/merge")
def merge_duplicate_ticket(
    ticket_id: uuid.UUID,
    payload: MergeDuplicateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    """Merges ticket_id (duplicate) into target_ticket_id (master), linking & closing duplicate."""
    dup = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if dup is None:
        raise HTTPException(status_code=404, detail="Ticket duplicado no encontrado")
    if payload.target_ticket_id == dup.id:
        raise HTTPException(status_code=422, detail="No puedes fusionar un ticket consigo mismo")
    master = db.scalar(select(Ticket).where(Ticket.id == payload.target_ticket_id))
    if master is None:
        raise HTTPException(status_code=404, detail="Ticket principal destino no encontrado")
    if dup.merged_into_ticket_id is not None:
        raise HTTPException(status_code=409, detail="Este ticket ya fue fusionado previamente")

    ts = datetime.now(timezone.utc)
    prev_status = dup.status_code

    # Link duplicate -> master
    existing_rel = db.scalar(
        select(TicketRelation).where(
            TicketRelation.source_ticket_id == dup.id,
            TicketRelation.target_ticket_id == master.id,
            TicketRelation.relation_type == "duplicate_of",
        )
    )
    if existing_rel is None:
        db.add(
            TicketRelation(
                source_ticket_id=dup.id,
                target_ticket_id=master.id,
                relation_type="duplicate_of",
                created_by_id=current_user.id,
            )
        )

    # Close duplicate with clear reference to master
    dup.merged_into_ticket_id = master.id
    dup.status_code = "cerrado"
    dup.cancel_reason = f"Fusionado como duplicado en {master.ticket_number}: {payload.reason.strip()}"
    dup.closed_at = ts
    dup.sla_paused_at = None
    dup.excluded_from_stats = True
    dup.last_state_changed_at = ts
    dup.updated_at = ts

    # Add cross-reference comments on both tickets
    db.add(
        TicketComment(
            ticket_id=dup.id,
            author_id=current_user.id,
            body=f"Ticket fusionado y cerrado como duplicado de {master.ticket_number} ({master.title}). Motivo: {payload.reason.strip()}",
            is_internal=False,
        )
    )
    db.add(
        TicketComment(
            ticket_id=master.id,
            author_id=current_user.id,
            body=f"Se fusionó el ticket duplicado {dup.ticket_number} ({dup.title}) en este ticket. Motivo: {payload.reason.strip()}",
            is_internal=True,
        )
    )

    db.add(
        LifecycleAuditEvent(
            catalog_id=dup.catalog_id,
            entity_type="ticket",
            entity_id=str(dup.id),
            event_type="ticket.merged",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            previous_state={"status_code": prev_status},
            new_state={
                "status_code": "cerrado",
                "merged_into_ticket_id": str(master.id),
                "merged_into_ticket_number": master.ticket_number,
                "reason": payload.reason.strip(),
            },
            occurred_at=ts,
        )
    )
    db.commit()
    out = _serialize_ticket(dup, db=db)
    out["merged_into_ticket_number"] = master.ticket_number
    return out


# ---------------------------------------------------------------------------
# 2. Ticket Subtasks (with configurable resolve-block)
# ---------------------------------------------------------------------------


class TaskCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str | None = None
    assignee_id: uuid.UUID | None = None
    due_at: datetime | None = None


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    status: Literal["pendiente", "en_progreso", "completada", "cancelada"] | None = None
    assignee_id: uuid.UUID | None = None
    due_at: datetime | None = None


@router.get("/tickets/{ticket_id}/tasks")
def list_ticket_tasks(
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(TicketTask)
            .where(TicketTask.ticket_id == ticket_id)
            .order_by(TicketTask.sort_order.asc(), TicketTask.created_at.asc())
        )
    )
    return [_serialize_task(db, t) for t in rows]


@router.post("/tickets/{ticket_id}/tasks", status_code=status.HTTP_201_CREATED)
def create_ticket_task(
    ticket_id: uuid.UUID,
    payload: TaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    task = TicketTask(
        ticket_id=ticket.id,
        title=payload.title.strip(),
        description=payload.description,
        assignee_id=payload.assignee_id,
        due_at=payload.due_at,
        created_by_id=current_user.id,
    )
    db.add(task)
    db.commit()
    return _serialize_task(db, task)


@router.patch("/tickets/{ticket_id}/tasks/{task_id}")
def update_ticket_task(
    ticket_id: uuid.UUID,
    task_id: uuid.UUID,
    payload: TaskUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    task = db.scalar(
        select(TicketTask).where(TicketTask.ticket_id == ticket_id, TicketTask.id == task_id)
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Tarea no encontrada")
    updates = payload.model_dump(exclude_unset=True)
    for k, v in updates.items():
        setattr(task, k, v)
    if updates.get("status") == "completada":
        task.completed_at = datetime.now(timezone.utc)
    elif "status" in updates and updates["status"] != "completada":
        task.completed_at = None
    db.commit()
    return _serialize_task(db, task)


@router.delete("/tickets/{ticket_id}/tasks/{task_id}")
def delete_ticket_task(
    ticket_id: uuid.UUID,
    task_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    task = db.scalar(
        select(TicketTask).where(TicketTask.ticket_id == ticket_id, TicketTask.id == task_id)
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Tarea no encontrada")
    db.delete(task)
    db.commit()
    return {"deleted": True, "id": str(task_id)}


# ---------------------------------------------------------------------------
# 3. Worklog (Time Worked per Agent & Ticket Totals)
# ---------------------------------------------------------------------------


class WorklogCreate(BaseModel):
    minutes_spent: int = Field(ge=1, le=10080)
    description: str = Field(min_length=2, max_length=1000)
    is_billable: bool = False
    worked_at: datetime | None = None


@router.get("/tickets/{ticket_id}/worklogs")
def list_ticket_worklogs(
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    return _serialize_worklogs(db, ticket)


@router.post("/tickets/{ticket_id}/worklogs", status_code=status.HTTP_201_CREATED)
def add_ticket_worklog(
    ticket_id: uuid.UUID,
    payload: WorklogCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    wl = TicketWorklog(
        ticket_id=ticket.id,
        catalog_id=ticket.catalog_id,
        agent_id=current_user.id,
        minutes_spent=payload.minutes_spent,
        description=payload.description.strip(),
        is_billable=payload.is_billable,
        worked_at=payload.worked_at or datetime.now(timezone.utc),
    )
    db.add(wl)
    db.flush()
    total = _recompute_worklog_total(db, ticket)
    db.add(
        LifecycleAuditEvent(
            catalog_id=ticket.catalog_id,
            entity_type="ticket",
            entity_id=str(ticket.id),
            event_type="ticket.worklog_added",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            new_state={
                "minutes_spent": payload.minutes_spent,
                "total_minutes": total,
                "description": payload.description.strip(),
            },
        )
    )
    db.commit()
    return _serialize_worklogs(db, ticket)


@router.delete("/tickets/{ticket_id}/worklogs/{worklog_id}")
def delete_ticket_worklog(
    ticket_id: uuid.UUID,
    worklog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    wl = db.scalar(
        select(TicketWorklog).where(
            TicketWorklog.ticket_id == ticket_id, TicketWorklog.id == worklog_id
        )
    )
    if wl is None:
        raise HTTPException(status_code=404, detail="Registro de tiempo no encontrado")
    db.delete(wl)
    db.flush()
    _recompute_worklog_total(db, ticket)
    db.commit()
    return _serialize_worklogs(db, ticket)


# ---------------------------------------------------------------------------
# 4. Canned Responses & Ticket Templates (Admin CRUD)
# ---------------------------------------------------------------------------


class CannedResponseCreate(BaseModel):
    title: str = Field(min_length=2, max_length=150)
    shortcut: str | None = Field(default=None, max_length=64)
    category_tag: str | None = Field(default=None, max_length=64)
    body: str = Field(min_length=2)
    is_internal_default: bool = False


class CannedResponseUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=150)
    shortcut: str | None = None
    category_tag: str | None = None
    body: str | None = None
    is_internal_default: bool | None = None
    is_active: bool | None = None


def _serialize_canned(c: CannedResponse) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "catalog_id": str(c.catalog_id),
        "title": c.title,
        "shortcut": c.shortcut,
        "category_tag": c.category_tag,
        "body": c.body,
        "is_internal_default": c.is_internal_default,
        "is_active": c.is_active,
    }


@router.get("/catalogs/{catalog_id}/canned-responses")
def list_canned_responses(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(CannedResponse)
            .where(CannedResponse.catalog_id == catalog_id, CannedResponse.is_active.is_(True))
            .order_by(CannedResponse.title.asc())
        )
    )
    return [_serialize_canned(c) for c in rows]


@router.post("/catalogs/{catalog_id}/canned-responses", status_code=status.HTTP_201_CREATED)
def create_canned_response(
    catalog_id: uuid.UUID,
    payload: CannedResponseCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    item = CannedResponse(
        catalog_id=catalog_id,
        created_by_id=current_user.id,
        **payload.model_dump(),
    )
    db.add(item)
    db.flush()
    after = _serialize_canned(item)
    ConfigAuditService(db).record(
        section="productivity",
        entity_type="canned_response",
        entity_id=item.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value=after,
        summary=f"Respuesta predefinida '{item.title}' creada",
    )
    db.commit()
    return after


@router.patch("/catalogs/{catalog_id}/canned-responses/{item_id}")
def update_canned_response(
    catalog_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: CannedResponseUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    item = db.scalar(
        select(CannedResponse).where(
            CannedResponse.catalog_id == catalog_id, CannedResponse.id == item_id
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Respuesta predefinida no encontrada")
    before = _serialize_canned(item)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(item, k, v)
    after = _serialize_canned(item)
    ConfigAuditService(db).record(
        section="productivity",
        entity_type="canned_response",
        entity_id=item.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Respuesta predefinida '{item.title}' actualizada",
    )
    db.commit()
    return after


@router.delete("/catalogs/{catalog_id}/canned-responses/{item_id}")
def delete_canned_response(
    catalog_id: uuid.UUID,
    item_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    item = db.scalar(
        select(CannedResponse).where(
            CannedResponse.catalog_id == catalog_id, CannedResponse.id == item_id
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Respuesta predefinida no encontrada")
    before = _serialize_canned(item)
    db.delete(item)
    ConfigAuditService(db).record(
        section="productivity",
        entity_type="canned_response",
        entity_id=item_id,
        catalog_id=catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Respuesta predefinida '{item.title}' eliminada",
    )
    db.commit()
    return {"deleted": True, "id": str(item_id)}


class TicketTemplateCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None
    ticket_type: Literal["incidente", "solicitud"] = "incidente"
    default_title: str = Field(min_length=3, max_length=255)
    default_description: str = Field(min_length=3)
    default_priority_code: str = "media"
    default_category_id: uuid.UUID | None = None
    default_support_group_id: uuid.UUID | None = None
    default_tasks: list[dict[str, Any]] = Field(default_factory=list)


class TicketTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    ticket_type: Literal["incidente", "solicitud"] | None = None
    default_title: str | None = None
    default_description: str | None = None
    default_priority_code: str | None = None
    default_category_id: uuid.UUID | None = None
    default_support_group_id: uuid.UUID | None = None
    default_tasks: list[dict[str, Any]] | None = None
    is_active: bool | None = None


class CreateFromTemplateRequest(BaseModel):
    title: str | None = None
    description: str | None = None


def _serialize_template(t: TicketTemplate) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "catalog_id": str(t.catalog_id),
        "name": t.name,
        "description": t.description,
        "ticket_type": t.ticket_type,
        "default_title": t.default_title,
        "default_description": t.default_description,
        "default_priority_code": t.default_priority_code,
        "default_category_id": str(t.default_category_id) if t.default_category_id else None,
        "default_support_group_id": (
            str(t.default_support_group_id) if t.default_support_group_id else None
        ),
        "default_tasks": t.default_tasks or [],
        "is_active": t.is_active,
    }


@router.get("/catalogs/{catalog_id}/ticket-templates")
def list_ticket_templates(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(TicketTemplate)
            .where(TicketTemplate.catalog_id == catalog_id, TicketTemplate.is_active.is_(True))
            .order_by(TicketTemplate.name.asc())
        )
    )
    return [_serialize_template(t) for t in rows]


@router.post("/catalogs/{catalog_id}/ticket-templates", status_code=status.HTTP_201_CREATED)
def create_ticket_template(
    catalog_id: uuid.UUID,
    payload: TicketTemplateCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    tpl = TicketTemplate(catalog_id=catalog_id, **payload.model_dump())
    db.add(tpl)
    db.flush()
    after = _serialize_template(tpl)
    ConfigAuditService(db).record(
        section="productivity",
        entity_type="ticket_template",
        entity_id=tpl.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value=after,
        summary=f"Plantilla de ticket '{tpl.name}' creada",
    )
    db.commit()
    return after


@router.patch("/catalogs/{catalog_id}/ticket-templates/{template_id}")
def update_ticket_template(
    catalog_id: uuid.UUID,
    template_id: uuid.UUID,
    payload: TicketTemplateUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    tpl = db.scalar(
        select(TicketTemplate).where(
            TicketTemplate.catalog_id == catalog_id, TicketTemplate.id == template_id
        )
    )
    if tpl is None:
        raise HTTPException(status_code=404, detail="Plantilla no encontrada")
    before = _serialize_template(tpl)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(tpl, k, v)
    after = _serialize_template(tpl)
    ConfigAuditService(db).record(
        section="productivity",
        entity_type="ticket_template",
        entity_id=tpl.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Plantilla de ticket '{tpl.name}' actualizada",
    )
    db.commit()
    return after


@router.delete("/catalogs/{catalog_id}/ticket-templates/{template_id}")
def delete_ticket_template(
    catalog_id: uuid.UUID,
    template_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    tpl = db.scalar(
        select(TicketTemplate).where(
            TicketTemplate.catalog_id == catalog_id, TicketTemplate.id == template_id
        )
    )
    if tpl is None:
        raise HTTPException(status_code=404, detail="Plantilla no encontrada")
    before = _serialize_template(tpl)
    db.delete(tpl)
    ConfigAuditService(db).record(
        section="productivity",
        entity_type="ticket_template",
        entity_id=template_id,
        catalog_id=catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Plantilla de ticket '{tpl.name}' eliminada",
    )
    db.commit()
    return {"deleted": True, "id": str(template_id)}


@router.post(
    "/catalogs/{catalog_id}/tickets/from-template/{template_id}",
    status_code=status.HTTP_201_CREATED,
)
def create_ticket_from_template(
    catalog_id: uuid.UUID,
    template_id: uuid.UUID,
    request: Request,
    payload: CreateFromTemplateRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.create")),
) -> dict[str, Any]:
    tpl = db.scalar(
        select(TicketTemplate).where(
            TicketTemplate.catalog_id == catalog_id,
            TicketTemplate.id == template_id,
            TicketTemplate.is_active.is_(True),
        )
    )
    if tpl is None:
        raise HTTPException(status_code=404, detail="Plantilla de ticket no encontrada")

    req = payload or CreateFromTemplateRequest()
    client_ip = _detect_client_ip(request)
    device_name = _detect_device_name(request, client_ip)
    ticket = TicketService(db).create_ticket(
        catalog_id=catalog_id,
        ticket_type=tpl.ticket_type,
        title=(req.title or tpl.default_title).strip(),
        description=(req.description or tpl.default_description).strip(),
        requester=current_user,
        priority_code=tpl.default_priority_code,
        category_id=tpl.default_category_id,
        support_group_id=tpl.default_support_group_id,
        client_ip=client_ip,
        device_name=device_name,
        custom_fields={"template_id": str(tpl.id), "template_name": tpl.name},
    )
    for idx, tdef in enumerate(tpl.default_tasks or []):
        t_title = str(tdef.get("title") or "").strip()
        if t_title:
            db.add(
                TicketTask(
                    ticket_id=ticket.id,
                    title=t_title,
                    description=tdef.get("description"),
                    sort_order=idx,
                    created_by_id=current_user.id,
                )
            )
    db.commit()
    return _serialize_ticket(ticket, db=db)


# ---------------------------------------------------------------------------
# 5. Productivity & CSAT Config + Satisfaction Survey Submission
# ---------------------------------------------------------------------------


class ProductivityConfigUpdate(BaseModel):
    enabled: bool | None = None
    scale_max: int | None = Field(default=None, ge=3, le=10)
    scale_labels: dict[str, str] | None = None
    question_text: str | None = Field(default=None, min_length=5, max_length=300)
    comment_prompt: str | None = Field(default=None, max_length=300)
    block_resolve_with_open_tasks: bool | None = None


class CsatSubmitRequest(BaseModel):
    score: int = Field(ge=1, le=10)
    comment: str | None = Field(default=None, max_length=2000)


@router.get("/catalogs/{catalog_id}/productivity-config")
def get_productivity_config(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    cfg = get_or_create_productivity_config(db, catalog_id)
    db.commit()
    return _serialize_productivity_config(cfg)


@router.put("/catalogs/{catalog_id}/productivity-config")
def update_productivity_config(
    catalog_id: uuid.UUID,
    payload: ProductivityConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    cfg = get_or_create_productivity_config(db, catalog_id)
    before = _serialize_productivity_config(cfg)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(cfg, k, v)
    after = _serialize_productivity_config(cfg)
    ConfigAuditService(db).record(
        section="productivity",
        entity_type="csat_survey_config",
        entity_id=cfg.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Configuración de productividad/CSAT actualizada (escala 1–{cfg.scale_max}, bloquear tareas={cfg.block_resolve_with_open_tasks})",
    )
    db.commit()
    return after


@router.get("/tickets/{ticket_id}/csat")
def get_ticket_csat(
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    cfg = get_or_create_productivity_config(db, ticket.catalog_id)
    resp = db.scalar(
        select(TicketCsatResponse).where(TicketCsatResponse.ticket_id == ticket.id)
    )
    db.commit()
    return {
        "config": _serialize_productivity_config(cfg),
        "eligible": cfg.enabled and ticket.status_code in ("resuelto", "cerrado"),
        "response": (
            {
                "id": str(resp.id),
                "score": resp.score,
                "scale_max": resp.scale_max,
                "comment": resp.comment,
                "submitted_at": resp.submitted_at.isoformat(),
            }
            if resp
            else None
        ),
    }


@router.post("/tickets/{ticket_id}/csat", status_code=status.HTTP_201_CREATED)
def submit_ticket_csat(
    ticket_id: uuid.UUID,
    payload: CsatSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    cfg = get_or_create_productivity_config(db, ticket.catalog_id)
    if not cfg.enabled:
        raise HTTPException(
            status_code=422, detail="La encuesta de satisfacción está deshabilitada para este catálogo"
        )
    if ticket.status_code not in ("resuelto", "cerrado"):
        raise HTTPException(
            status_code=422,
            detail="Solo se puede responder la encuesta cuando el ticket está resuelto o cerrado",
        )
    if payload.score < 1 or payload.score > cfg.scale_max:
        raise HTTPException(
            status_code=422,
            detail=f"La calificación debe estar entre 1 y {cfg.scale_max}",
        )
    existing = db.scalar(
        select(TicketCsatResponse).where(TicketCsatResponse.ticket_id == ticket.id)
    )
    if existing is not None:
        raise HTTPException(
            status_code=409, detail="Ya se registró una encuesta de satisfacción para este ticket"
        )

    resp = TicketCsatResponse(
        ticket_id=ticket.id,
        catalog_id=ticket.catalog_id,
        respondent_id=current_user.id,
        assignee_id=ticket.assignee_id,
        score=payload.score,
        scale_max=cfg.scale_max,
        comment=(payload.comment or "").strip() or None,
    )
    db.add(resp)
    db.add(
        LifecycleAuditEvent(
            catalog_id=ticket.catalog_id,
            entity_type="ticket",
            entity_id=str(ticket.id),
            event_type="ticket.csat_submitted",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            new_state={"score": resp.score, "scale_max": resp.scale_max},
        )
    )
    db.commit()
    return {
        "id": str(resp.id),
        "ticket_id": str(ticket.id),
        "score": resp.score,
        "scale_max": resp.scale_max,
        "comment": resp.comment,
        "submitted_at": resp.submitted_at.isoformat(),
    }
