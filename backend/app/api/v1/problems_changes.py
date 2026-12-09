"""Phase 4 API: Full Problem Management & Change Management endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.security import get_current_user, require_permission
from app.db.models import (
    ChangeApproval,
    ChangeAssetLink,
    ChangeRequest,
    ChangeTicketLink,
    ChangeTypeConfig,
    ChangeWindow,
    CmdbAsset,
    LifecycleAuditEvent,
    ProblemRecord,
    ProblemTicketLink,
    SupportGroup,
    Ticket,
    User,
)
from app.db.session import get_db
from app.services.config_audit_service import ConfigAuditService
from app.services.problem_change_service import (
    CHANGE_STATUS_LABELS,
    PROBLEM_STATUS_LABELS,
    ChangeConflictError,
    LifecyclePermissionError,
    LifecycleValidationError,
    bulk_resolve_problem_incidents,
    detect_change_conflicts,
    get_available_change_transitions,
    get_change_type_config,
    get_or_seed_change_type_configs,
    get_problem_available_transitions,
    next_entity_number,
    record_change_decision,
    transition_change_status,
    transition_problem_status,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# Problem Schemas & Serializers
# ---------------------------------------------------------------------------


class ProblemCreate(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str | None = None
    priority_code: str = "media"
    impact: Literal["alto", "medio", "bajo"] | None = None
    root_cause: str | None = None
    workaround: str | None = None
    assignee_id: uuid.UUID | None = None
    support_group_id: uuid.UUID | None = None
    ticket_ids: list[uuid.UUID] = Field(default_factory=list)


class ProblemUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = None
    priority_code: str | None = None
    impact: Literal["alto", "medio", "bajo"] | None = None
    root_cause: str | None = None
    workaround: str | None = None
    solution: str | None = None
    assignee_id: uuid.UUID | None = None
    support_group_id: uuid.UUID | None = None


class ProblemTransitionRequest(BaseModel):
    status: Literal["registrado", "investigando", "causa_raiz_conocida", "resuelto", "cerrado"]
    root_cause: str | None = None
    workaround: str | None = None
    solution: str | None = None
    resolve_linked_incidents: bool = False


class ProblemBulkResolveRequest(BaseModel):
    solution_override: str | None = None
    root_cause_override: str | None = None


def _serialize_problem(
    db: Session, prb: ProblemRecord, *, include_detail: bool = False
) -> dict[str, Any]:
    assignee_name = None
    if prb.assignee_id:
        u = db.scalar(select(User).where(User.id == prb.assignee_id))
        assignee_name = u.display_name if u else None
    group_name = None
    if prb.support_group_id:
        g = db.scalar(select(SupportGroup).where(SupportGroup.id == prb.support_group_id))
        group_name = g.name if g else None

    linked_count = (
        db.scalar(
            select(func.count())
            .select_from(ProblemTicketLink)
            .where(ProblemTicketLink.problem_id == prb.id)
        )
        or 0
    )

    out: dict[str, Any] = {
        "id": str(prb.id),
        "catalog_id": str(prb.catalog_id),
        "problem_number": prb.problem_number,
        "title": prb.title,
        "description": prb.description,
        "priority_code": prb.priority_code,
        "impact": prb.impact,
        "root_cause": prb.root_cause,
        "workaround": prb.workaround,
        "known_error_code": prb.known_error_code,
        "solution": prb.solution,
        "status": prb.status,
        "status_label": PROBLEM_STATUS_LABELS.get(prb.status, prb.status),
        "assignee_id": str(prb.assignee_id) if prb.assignee_id else None,
        "assignee_name": assignee_name,
        "support_group_id": str(prb.support_group_id) if prb.support_group_id else None,
        "support_group_name": group_name,
        "linked_incident_count": int(linked_count),
        "resolved_at": prb.resolved_at.isoformat() if prb.resolved_at else None,
        "closed_at": prb.closed_at.isoformat() if prb.closed_at else None,
        "created_at": prb.created_at.isoformat(),
        "updated_at": prb.updated_at.isoformat() if prb.updated_at else prb.created_at.isoformat(),
    }

    if include_detail:
        linked_tickets = list(
            db.scalars(
                select(Ticket)
                .join(ProblemTicketLink, ProblemTicketLink.ticket_id == Ticket.id)
                .where(ProblemTicketLink.problem_id == prb.id)
                .order_by(Ticket.created_at.desc())
            )
        )
        timeline = list(
            db.scalars(
                select(LifecycleAuditEvent)
                .where(
                    LifecycleAuditEvent.entity_type == "problem",
                    LifecycleAuditEvent.entity_id == str(prb.id),
                )
                .order_by(LifecycleAuditEvent.occurred_at.asc())
            )
        )
        out["available_transitions"] = get_problem_available_transitions(prb)
        out["linked_tickets"] = [
            {
                "id": str(t.id),
                "ticket_number": t.ticket_number,
                "title": t.title,
                "status_code": t.status_code,
                "priority_code": t.priority_code,
                "created_at": t.created_at.isoformat(),
            }
            for t in linked_tickets
        ]
        out["timeline"] = [
            {
                "id": str(ev.id),
                "event_type": ev.event_type,
                "actor_name": ev.actor_name,
                "previous_state": ev.previous_state,
                "new_state": ev.new_state,
                "occurred_at": ev.occurred_at.isoformat(),
            }
            for ev in timeline
        ]
    return out


# ---------------------------------------------------------------------------
# Problem Endpoints
# ---------------------------------------------------------------------------


@router.get("/catalogs/{catalog_id}/problems")
def list_problems(
    catalog_id: uuid.UUID,
    status_filter: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    stmt = select(ProblemRecord).where(ProblemRecord.catalog_id == catalog_id)
    if status_filter and status_filter != "all":
        stmt = stmt.where(ProblemRecord.status == status_filter)
    rows = list(db.scalars(stmt.order_by(ProblemRecord.created_at.desc())))
    return [_serialize_problem(db, p) for p in rows]


@router.post("/catalogs/{catalog_id}/problems", status_code=status.HTTP_201_CREATED)
def create_problem(
    catalog_id: uuid.UUID,
    payload: ProblemCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    number = next_entity_number(db, catalog_id, "problema")
    prb = ProblemRecord(
        catalog_id=catalog_id,
        problem_number=number,
        title=payload.title,
        description=payload.description,
        priority_code=payload.priority_code,
        impact=payload.impact,
        root_cause=payload.root_cause,
        workaround=payload.workaround,
        status="registrado",
        assignee_id=payload.assignee_id,
        support_group_id=payload.support_group_id,
        created_by_id=current_user.id,
    )
    db.add(prb)
    db.flush()
    for tid in payload.ticket_ids:
        db.add(ProblemTicketLink(problem_id=prb.id, ticket_id=tid))
    db.add(
        LifecycleAuditEvent(
            catalog_id=catalog_id,
            entity_type="problem",
            entity_id=str(prb.id),
            event_type="problem.created",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            new_state={
                "problem_number": prb.problem_number,
                "status": prb.status,
                "linked_ticket_count": len(payload.ticket_ids),
            },
        )
    )
    db.commit()
    return _serialize_problem(db, prb, include_detail=True)


@router.get("/problems/{problem_id}")
def get_problem_detail(
    problem_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    prb = db.scalar(select(ProblemRecord).where(ProblemRecord.id == problem_id))
    if prb is None:
        raise HTTPException(status_code=404, detail="Problema no encontrado")
    return _serialize_problem(db, prb, include_detail=True)


@router.patch("/problems/{problem_id}")
def update_problem(
    problem_id: uuid.UUID,
    payload: ProblemUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    prb = db.scalar(select(ProblemRecord).where(ProblemRecord.id == problem_id))
    if prb is None:
        raise HTTPException(status_code=404, detail="Problema no encontrado")
    updates = payload.model_dump(exclude_unset=True)
    for k, v in updates.items():
        setattr(prb, k, v)
    db.add(
        LifecycleAuditEvent(
            catalog_id=prb.catalog_id,
            entity_type="problem",
            entity_id=str(prb.id),
            event_type="problem.updated",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            new_state={k: str(v) if isinstance(v, uuid.UUID) else v for k, v in updates.items()},
        )
    )
    db.commit()
    return _serialize_problem(db, prb, include_detail=True)


@router.post("/problems/{problem_id}/transition")
def transition_problem(
    problem_id: uuid.UUID,
    payload: ProblemTransitionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    prb = db.scalar(select(ProblemRecord).where(ProblemRecord.id == problem_id))
    if prb is None:
        raise HTTPException(status_code=404, detail="Problema no encontrado")
    try:
        updated, bulk_result = transition_problem_status(
            db,
            prb,
            target_status=payload.status,
            actor=current_user,
            root_cause=payload.root_cause,
            workaround=payload.workaround,
            solution=payload.solution,
            resolve_linked_incidents=payload.resolve_linked_incidents,
        )
        db.commit()
    except LifecycleValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    out = _serialize_problem(db, updated, include_detail=True)
    if bulk_result is not None:
        out["bulk_resolution"] = bulk_result
    return out


@router.post("/problems/{problem_id}/tickets/{ticket_id}", status_code=status.HTTP_201_CREATED)
def link_incident_to_problem(
    problem_id: uuid.UUID,
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    prb = db.scalar(select(ProblemRecord).where(ProblemRecord.id == problem_id))
    if prb is None:
        raise HTTPException(status_code=404, detail="Problema no encontrado")
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    existing = db.scalar(
        select(ProblemTicketLink).where(
            ProblemTicketLink.problem_id == problem_id,
            ProblemTicketLink.ticket_id == ticket_id,
        )
    )
    if existing is None:
        db.add(ProblemTicketLink(problem_id=problem_id, ticket_id=ticket_id))
        db.add(
            LifecycleAuditEvent(
                catalog_id=prb.catalog_id,
                entity_type="problem",
                entity_id=str(prb.id),
                event_type="problem.ticket_linked",
                actor_id=str(current_user.id),
                actor_name=current_user.display_name,
                new_state={"ticket_id": str(ticket.id), "ticket_number": ticket.ticket_number},
            )
        )
        db.commit()
    return _serialize_problem(db, prb, include_detail=True)


@router.delete("/problems/{problem_id}/tickets/{ticket_id}")
def unlink_incident_from_problem(
    problem_id: uuid.UUID,
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    prb = db.scalar(select(ProblemRecord).where(ProblemRecord.id == problem_id))
    if prb is None:
        raise HTTPException(status_code=404, detail="Problema no encontrado")
    db.execute(
        delete(ProblemTicketLink).where(
            ProblemTicketLink.problem_id == problem_id,
            ProblemTicketLink.ticket_id == ticket_id,
        )
    )
    db.commit()
    return _serialize_problem(db, prb, include_detail=True)


@router.post("/problems/{problem_id}/resolve-incidents")
def bulk_resolve_incidents_endpoint(
    problem_id: uuid.UUID,
    payload: ProblemBulkResolveRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    prb = db.scalar(select(ProblemRecord).where(ProblemRecord.id == problem_id))
    if prb is None:
        raise HTTPException(status_code=404, detail="Problema no encontrado")
    req = payload or ProblemBulkResolveRequest()
    try:
        res = bulk_resolve_problem_incidents(
            db,
            prb,
            actor=current_user,
            solution_override=req.solution_override,
            root_cause_override=req.root_cause_override,
        )
        db.commit()
    except LifecycleValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return res


# ---------------------------------------------------------------------------
# Change Type Configs & Change Windows Schemas / Endpoints
# ---------------------------------------------------------------------------


class ChangeTypeConfigUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = None
    requires_evaluation: bool | None = None
    requires_approval: bool | None = None
    min_approvals_required: int | None = Field(default=None, ge=0, le=20)
    approver_user_ids: list[str] | None = None
    approver_role_codes: list[str] | None = None
    min_lead_time_hours: int | None = Field(default=None, ge=0, le=720)
    require_change_window: bool | None = None
    allow_conflict_override: bool | None = None
    requires_post_impl_review: bool | None = None
    default_duration_minutes: int | None = Field(default=None, ge=15, le=10080)


class ChangeWindowCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    window_type: Literal["maintenance", "blackout"] = "maintenance"
    start_at: datetime
    end_at: datetime
    description: str | None = None
    is_active: bool = True


def _serialize_change_type_config(cfg: ChangeTypeConfig) -> dict[str, Any]:
    return {
        "id": str(cfg.id),
        "catalog_id": str(cfg.catalog_id),
        "change_type": cfg.change_type,
        "display_name": cfg.display_name,
        "description": cfg.description,
        "requires_evaluation": cfg.requires_evaluation,
        "requires_approval": cfg.requires_approval,
        "min_approvals_required": cfg.min_approvals_required,
        "approver_user_ids": cfg.approver_user_ids or [],
        "approver_role_codes": cfg.approver_role_codes or [],
        "min_lead_time_hours": cfg.min_lead_time_hours,
        "require_change_window": cfg.require_change_window,
        "allow_conflict_override": cfg.allow_conflict_override,
        "requires_post_impl_review": cfg.requires_post_impl_review,
        "default_duration_minutes": cfg.default_duration_minutes,
    }


def _serialize_change_window(w: ChangeWindow) -> dict[str, Any]:
    return {
        "id": str(w.id),
        "catalog_id": str(w.catalog_id),
        "name": w.name,
        "window_type": w.window_type,
        "start_at": w.start_at.isoformat(),
        "end_at": w.end_at.isoformat(),
        "description": w.description,
        "is_active": w.is_active,
    }


@router.get("/catalogs/{catalog_id}/change-type-configs")
def list_change_type_configs(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    configs = get_or_seed_change_type_configs(db, catalog_id)
    db.commit()
    return [_serialize_change_type_config(c) for c in configs]


@router.put("/catalogs/{catalog_id}/change-type-configs/{change_type}")
def update_change_type_config(
    catalog_id: uuid.UUID,
    change_type: Literal["estandar", "normal", "emergencia"],
    payload: ChangeTypeConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    cfg = get_change_type_config(db, catalog_id, change_type)
    before = _serialize_change_type_config(cfg)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(cfg, k, v)
    after = _serialize_change_type_config(cfg)
    ConfigAuditService(db).record(
        section="changes_cab",
        entity_type="change_type_config",
        entity_id=cfg.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Flujo de cambio '{cfg.display_name}' actualizado",
    )
    db.commit()
    return after


@router.get("/catalogs/{catalog_id}/change-windows")
def list_change_windows(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(ChangeWindow)
            .where(ChangeWindow.catalog_id == catalog_id)
            .order_by(ChangeWindow.start_at.asc())
        )
    )
    return [_serialize_change_window(w) for w in rows]


@router.post("/catalogs/{catalog_id}/change-windows", status_code=status.HTTP_201_CREATED)
def create_change_window(
    catalog_id: uuid.UUID,
    payload: ChangeWindowCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    if payload.end_at <= payload.start_at:
        raise HTTPException(
            status_code=422, detail="La fecha de fin debe ser posterior a la fecha de inicio"
        )
    w = ChangeWindow(catalog_id=catalog_id, **payload.model_dump())
    db.add(w)
    db.flush()
    after = _serialize_change_window(w)
    ConfigAuditService(db).record(
        section="changes_cab",
        entity_type="change_window",
        entity_id=w.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value=after,
        summary=f"Ventana de cambios '{w.name}' ({w.window_type}) creada",
    )
    db.commit()
    return after


@router.delete("/catalogs/{catalog_id}/change-windows/{window_id}")
def delete_change_window(
    catalog_id: uuid.UUID,
    window_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    w = db.scalar(
        select(ChangeWindow).where(
            ChangeWindow.catalog_id == catalog_id, ChangeWindow.id == window_id
        )
    )
    if w is None:
        raise HTTPException(status_code=404, detail="Ventana de cambios no encontrada")
    before = _serialize_change_window(w)
    db.delete(w)
    ConfigAuditService(db).record(
        section="changes_cab",
        entity_type="change_window",
        entity_id=window_id,
        catalog_id=catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Ventana de cambios '{w.name}' eliminada",
    )
    db.commit()
    return {"deleted": True, "id": str(window_id)}


# ---------------------------------------------------------------------------
# Change Request Schemas, Serializer & Endpoints
# ---------------------------------------------------------------------------


class ChangeCreate(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str | None = None
    change_type: Literal["estandar", "normal", "emergencia"] = "normal"
    implementation_plan: str = Field(min_length=3)
    rollback_plan: str = Field(min_length=3)
    risk_level: Literal["bajo", "medio", "alto", "critico"] | None = None
    impact_level: Literal["bajo", "medio", "alto"] | None = None
    risk_assessment: str | None = None
    justification: str | None = None
    assignee_id: uuid.UUID | None = None
    support_group_id: uuid.UUID | None = None
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    ticket_ids: list[uuid.UUID] = Field(default_factory=list)
    asset_ids: list[uuid.UUID] = Field(default_factory=list)


class ChangeUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = None
    change_type: Literal["estandar", "normal", "emergencia"] | None = None
    implementation_plan: str | None = Field(default=None, min_length=3)
    rollback_plan: str | None = Field(default=None, min_length=3)
    risk_level: Literal["bajo", "medio", "alto", "critico"] | None = None
    impact_level: Literal["bajo", "medio", "alto"] | None = None
    risk_assessment: str | None = None
    justification: str | None = None
    assignee_id: uuid.UUID | None = None
    support_group_id: uuid.UUID | None = None
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    post_impl_review: str | None = None
    post_impl_result: Literal["exitoso", "exitoso_con_incidencias", "revertido", "fallido"] | None = None


class ChangeTransitionRequest(BaseModel):
    status: Literal[
        "borrador",
        "evaluacion",
        "aprobacion",
        "programado",
        "implementacion",
        "revision_post",
        "cerrado",
    ]
    risk_level: Literal["bajo", "medio", "alto", "critico"] | None = None
    impact_level: Literal["bajo", "medio", "alto"] | None = None
    risk_assessment: str | None = None
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    post_impl_review: str | None = None
    post_impl_result: Literal["exitoso", "exitoso_con_incidencias", "revertido", "fallido"] | None = None
    override_conflicts: bool = False


class ChangeDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    comment: str | None = None


class ConflictCheckRequest(BaseModel):
    asset_ids: list[uuid.UUID] = Field(default_factory=list)
    scheduled_start: datetime
    scheduled_end: datetime
    exclude_change_id: uuid.UUID | None = None
    change_type: Literal["estandar", "normal", "emergencia"] = "normal"


def _serialize_change(
    db: Session, chg: ChangeRequest, *, include_detail: bool = False
) -> dict[str, Any]:
    cfg = get_change_type_config(db, chg.catalog_id, chg.change_type)
    assignee_name = None
    if chg.assignee_id:
        u = db.scalar(select(User).where(User.id == chg.assignee_id))
        assignee_name = u.display_name if u else None
    group_name = None
    if chg.support_group_id:
        g = db.scalar(select(SupportGroup).where(SupportGroup.id == chg.support_group_id))
        group_name = g.name if g else None

    linked_ticket_count = (
        db.scalar(
            select(func.count())
            .select_from(ChangeTicketLink)
            .where(ChangeTicketLink.change_id == chg.id)
        )
        or 0
    )
    linked_asset_count = (
        db.scalar(
            select(func.count())
            .select_from(ChangeAssetLink)
            .where(ChangeAssetLink.change_id == chg.id)
        )
        or 0
    )

    out: dict[str, Any] = {
        "id": str(chg.id),
        "catalog_id": str(chg.catalog_id),
        "change_number": chg.change_number,
        "title": chg.title,
        "description": chg.description,
        "change_type": chg.change_type,
        "change_type_label": cfg.display_name,
        "implementation_plan": chg.implementation_plan,
        "rollback_plan": chg.rollback_plan,
        "risk_level": chg.risk_level,
        "impact_level": chg.impact_level,
        "risk_assessment": chg.risk_assessment,
        "justification": chg.justification,
        "status": chg.status,
        "status_label": CHANGE_STATUS_LABELS.get(chg.status, chg.status),
        "assignee_id": str(chg.assignee_id) if chg.assignee_id else None,
        "assignee_name": assignee_name,
        "support_group_id": str(chg.support_group_id) if chg.support_group_id else None,
        "support_group_name": group_name,
        "approved_by_id": str(chg.approved_by_id) if chg.approved_by_id else None,
        "change_window_id": str(chg.change_window_id) if chg.change_window_id else None,
        "scheduled_start": chg.scheduled_start.isoformat() if chg.scheduled_start else None,
        "scheduled_end": chg.scheduled_end.isoformat() if chg.scheduled_end else None,
        "actual_start": chg.actual_start.isoformat() if chg.actual_start else None,
        "actual_end": chg.actual_end.isoformat() if chg.actual_end else None,
        "rejection_reason": chg.rejection_reason,
        "post_impl_review": chg.post_impl_review,
        "post_impl_result": chg.post_impl_result,
        "linked_ticket_count": int(linked_ticket_count),
        "linked_asset_count": int(linked_asset_count),
        "closed_at": chg.closed_at.isoformat() if chg.closed_at else None,
        "created_at": chg.created_at.isoformat(),
        "updated_at": chg.updated_at.isoformat() if chg.updated_at else chg.created_at.isoformat(),
    }

    if include_detail:
        linked_tickets = list(
            db.scalars(
                select(Ticket)
                .join(ChangeTicketLink, ChangeTicketLink.ticket_id == Ticket.id)
                .where(ChangeTicketLink.change_id == chg.id)
                .order_by(Ticket.created_at.desc())
            )
        )
        linked_assets = list(
            db.scalars(
                select(CmdbAsset)
                .join(ChangeAssetLink, ChangeAssetLink.asset_id == CmdbAsset.id)
                .where(ChangeAssetLink.change_id == chg.id)
                .order_by(CmdbAsset.name.asc())
            )
        )
        approvals = db.execute(
            select(ChangeApproval, User)
            .join(User, User.id == ChangeApproval.approver_id)
            .where(ChangeApproval.change_id == chg.id)
            .order_by(ChangeApproval.created_at.asc())
        ).all()
        timeline = list(
            db.scalars(
                select(LifecycleAuditEvent)
                .where(
                    LifecycleAuditEvent.entity_type == "change",
                    LifecycleAuditEvent.entity_id == str(chg.id),
                )
                .order_by(LifecycleAuditEvent.occurred_at.asc())
            )
        )

        conflicts = None
        if chg.scheduled_start and chg.scheduled_end and linked_assets:
            try:
                conflicts = detect_change_conflicts(
                    db,
                    catalog_id=chg.catalog_id,
                    asset_ids=[a.id for a in linked_assets],
                    scheduled_start=chg.scheduled_start,
                    scheduled_end=chg.scheduled_end,
                    exclude_change_id=chg.id,
                    require_change_window=cfg.require_change_window,
                )
            except LifecycleValidationError:
                conflicts = None

        out["workflow_config"] = _serialize_change_type_config(cfg)
        out["available_transitions"] = get_available_change_transitions(chg, cfg)
        out["conflicts"] = conflicts
        out["approvals"] = [
            {
                "id": str(ap.id),
                "approver_id": str(ap.approver_id),
                "approver_name": usr.display_name,
                "approver_upn": usr.upn,
                "status": ap.status,
                "comment": ap.comment,
                "decided_at": ap.decided_at.isoformat() if ap.decided_at else None,
            }
            for ap, usr in approvals
        ]
        out["linked_tickets"] = [
            {
                "id": str(t.id),
                "ticket_number": t.ticket_number,
                "title": t.title,
                "status_code": t.status_code,
                "priority_code": t.priority_code,
            }
            for t in linked_tickets
        ]
        out["linked_assets"] = [
            {
                "id": str(a.id),
                "asset_tag": a.asset_tag,
                "name": a.name,
                "asset_type_code": a.asset_type_code,
                "status": a.status,
            }
            for a in linked_assets
        ]
        out["timeline"] = [
            {
                "id": str(ev.id),
                "event_type": ev.event_type,
                "actor_name": ev.actor_name,
                "previous_state": ev.previous_state,
                "new_state": ev.new_state,
                "occurred_at": ev.occurred_at.isoformat(),
            }
            for ev in timeline
        ]
    return out


@router.get("/catalogs/{catalog_id}/changes/calendar")
def get_changes_calendar(
    catalog_id: uuid.UUID,
    start: datetime | None = None,
    end: datetime | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    c_stmt = select(ChangeRequest).where(
        ChangeRequest.catalog_id == catalog_id,
        ChangeRequest.scheduled_start.is_not(None),
        ChangeRequest.scheduled_end.is_not(None),
    )
    w_stmt = select(ChangeWindow).where(
        ChangeWindow.catalog_id == catalog_id,
        ChangeWindow.is_active.is_(True),
    )
    if start is not None:
        c_stmt = c_stmt.where(ChangeRequest.scheduled_end >= start)
        w_stmt = w_stmt.where(ChangeWindow.end_at >= start)
    if end is not None:
        c_stmt = c_stmt.where(ChangeRequest.scheduled_start <= end)
        w_stmt = w_stmt.where(ChangeWindow.start_at <= end)

    changes = list(db.scalars(c_stmt.order_by(ChangeRequest.scheduled_start.asc())))
    windows = list(db.scalars(w_stmt.order_by(ChangeWindow.start_at.asc())))

    # Compute conflicts for every scheduled item
    items_out: list[dict[str, Any]] = []
    for chg in changes:
        asset_rows = list(
            db.scalars(
                select(CmdbAsset)
                .join(ChangeAssetLink, ChangeAssetLink.asset_id == CmdbAsset.id)
                .where(ChangeAssetLink.change_id == chg.id)
            )
        )
        cfg = get_change_type_config(db, catalog_id, chg.change_type)
        conf = (
            detect_change_conflicts(
                db,
                catalog_id=catalog_id,
                asset_ids=[a.id for a in asset_rows],
                scheduled_start=chg.scheduled_start,
                scheduled_end=chg.scheduled_end,
                exclude_change_id=chg.id,
                require_change_window=cfg.require_change_window,
            )
            if chg.scheduled_start and chg.scheduled_end
            else {"has_conflicts": False, "asset_conflicts": [], "blackout_conflicts": []}
        )
        items_out.append(
            {
                "id": str(chg.id),
                "change_number": chg.change_number,
                "title": chg.title,
                "change_type": chg.change_type,
                "status": chg.status,
                "status_label": CHANGE_STATUS_LABELS.get(chg.status, chg.status),
                "scheduled_start": chg.scheduled_start.isoformat() if chg.scheduled_start else None,
                "scheduled_end": chg.scheduled_end.isoformat() if chg.scheduled_end else None,
                "assets": [
                    {"id": str(a.id), "asset_tag": a.asset_tag, "name": a.name} for a in asset_rows
                ],
                "has_conflicts": conf["has_conflicts"],
                "conflicts": conf,
            }
        )

    db.commit()
    return {
        "catalog_id": str(catalog_id),
        "windows": [_serialize_change_window(w) for w in windows],
        "scheduled_changes": items_out,
    }


@router.post("/catalogs/{catalog_id}/changes/check-conflicts")
def check_change_conflicts(
    catalog_id: uuid.UUID,
    payload: ConflictCheckRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    cfg = get_change_type_config(db, catalog_id, payload.change_type)
    try:
        res = detect_change_conflicts(
            db,
            catalog_id=catalog_id,
            asset_ids=payload.asset_ids,
            scheduled_start=payload.scheduled_start,
            scheduled_end=payload.scheduled_end,
            exclude_change_id=payload.exclude_change_id,
            require_change_window=cfg.require_change_window,
        )
    except LifecycleValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return res


@router.get("/catalogs/{catalog_id}/changes")
def list_changes(
    catalog_id: uuid.UUID,
    status_filter: str | None = None,
    change_type: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    stmt = select(ChangeRequest).where(ChangeRequest.catalog_id == catalog_id)
    if status_filter and status_filter != "all":
        stmt = stmt.where(ChangeRequest.status == status_filter)
    if change_type and change_type != "all":
        stmt = stmt.where(ChangeRequest.change_type == change_type)
    rows = list(db.scalars(stmt.order_by(ChangeRequest.created_at.desc())))
    out = [_serialize_change(db, c) for c in rows]
    db.commit()
    return out


@router.post("/catalogs/{catalog_id}/changes", status_code=status.HTTP_201_CREATED)
def create_change(
    catalog_id: uuid.UUID,
    payload: ChangeCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    number = next_entity_number(db, catalog_id, "cambio")
    chg = ChangeRequest(
        catalog_id=catalog_id,
        change_number=number,
        title=payload.title,
        description=payload.description,
        change_type=payload.change_type,
        implementation_plan=payload.implementation_plan,
        rollback_plan=payload.rollback_plan,
        risk_level=payload.risk_level,
        impact_level=payload.impact_level,
        risk_assessment=payload.risk_assessment,
        justification=payload.justification,
        status="borrador",
        requester_id=current_user.id,
        assignee_id=payload.assignee_id,
        support_group_id=payload.support_group_id,
        scheduled_start=payload.scheduled_start,
        scheduled_end=payload.scheduled_end,
    )
    db.add(chg)
    db.flush()

    for tid in payload.ticket_ids:
        db.add(ChangeTicketLink(change_id=chg.id, ticket_id=tid))
    for aid in payload.asset_ids:
        db.add(ChangeAssetLink(change_id=chg.id, asset_id=aid))

    db.add(
        LifecycleAuditEvent(
            catalog_id=catalog_id,
            entity_type="change",
            entity_id=str(chg.id),
            event_type="change.created",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            new_state={
                "change_number": chg.change_number,
                "change_type": chg.change_type,
                "status": chg.status,
            },
        )
    )
    db.commit()
    return _serialize_change(db, chg, include_detail=True)


@router.get("/changes/{change_id}")
def get_change_detail(
    change_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    chg = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_id))
    if chg is None:
        raise HTTPException(status_code=404, detail="Cambio no encontrado")
    out = _serialize_change(db, chg, include_detail=True)
    db.commit()
    return out


@router.patch("/changes/{change_id}")
def update_change(
    change_id: uuid.UUID,
    payload: ChangeUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    chg = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_id))
    if chg is None:
        raise HTTPException(status_code=404, detail="Cambio no encontrado")
    updates = payload.model_dump(exclude_unset=True)
    for k, v in updates.items():
        setattr(chg, k, v)
    db.add(
        LifecycleAuditEvent(
            catalog_id=chg.catalog_id,
            entity_type="change",
            entity_id=str(chg.id),
            event_type="change.updated",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            new_state={
                k: v.isoformat() if isinstance(v, datetime) else str(v) if isinstance(v, uuid.UUID) else v
                for k, v in updates.items()
            },
        )
    )
    db.commit()
    return _serialize_change(db, chg, include_detail=True)


@router.post("/changes/{change_id}/transition")
def transition_change(
    change_id: uuid.UUID,
    payload: ChangeTransitionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    chg = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_id))
    if chg is None:
        raise HTTPException(status_code=404, detail="Cambio no encontrado")
    try:
        updated, conflicts = transition_change_status(
            db,
            chg,
            target_status=payload.status,
            actor=current_user,
            risk_level=payload.risk_level,
            impact_level=payload.impact_level,
            risk_assessment=payload.risk_assessment,
            scheduled_start=payload.scheduled_start,
            scheduled_end=payload.scheduled_end,
            post_impl_review=payload.post_impl_review,
            post_impl_result=payload.post_impl_result,
            override_conflicts=payload.override_conflicts,
        )
        db.commit()
    except ChangeConflictError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"message": str(exc), "conflicts": exc.conflicts},
        ) from exc
    except LifecycleValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    out = _serialize_change(db, updated, include_detail=True)
    if conflicts is not None:
        out["conflicts"] = conflicts
    return out


@router.post("/changes/{change_id}/decision")
def decide_change_cab(
    change_id: uuid.UUID,
    payload: ChangeDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    chg = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_id))
    if chg is None:
        raise HTTPException(status_code=404, detail="Cambio no encontrado")
    try:
        decision_info = record_change_decision(
            db,
            chg,
            actor=current_user,
            decision=payload.decision,
            comment=payload.comment,
        )
        db.commit()
    except LifecyclePermissionError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LifecycleValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    out = _serialize_change(db, chg, include_detail=True)
    out["decision_result"] = decision_info
    return out


@router.post("/changes/{change_id}/approve-cab")
def approve_change_cab_legacy(
    change_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.assign")),
) -> dict[str, Any]:
    """Backwards-compatible CAB fast-approval endpoint."""
    chg = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_id))
    if chg is None:
        raise HTTPException(status_code=404, detail="Cambio no encontrado")
    chg.status = "aprobado_cab"
    chg.approved_by_id = current_user.id
    db.add(
        ChangeApproval(
            change_id=chg.id,
            approver_id=current_user.id,
            status="approved",
            comment="Aprobación CAB directa",
        )
    )
    db.commit()
    return {"change_number": chg.change_number, "status": chg.status}


@router.post("/changes/{change_id}/tickets/{ticket_id}", status_code=status.HTTP_201_CREATED)
def link_ticket_to_change(
    change_id: uuid.UUID,
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    chg = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_id))
    if chg is None:
        raise HTTPException(status_code=404, detail="Cambio no encontrado")
    if db.scalar(select(Ticket).where(Ticket.id == ticket_id)) is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    exists = db.scalar(
        select(ChangeTicketLink).where(
            ChangeTicketLink.change_id == change_id, ChangeTicketLink.ticket_id == ticket_id
        )
    )
    if exists is None:
        db.add(ChangeTicketLink(change_id=change_id, ticket_id=ticket_id))
        db.commit()
    return _serialize_change(db, chg, include_detail=True)


@router.delete("/changes/{change_id}/tickets/{ticket_id}")
def unlink_ticket_from_change(
    change_id: uuid.UUID,
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    chg = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_id))
    if chg is None:
        raise HTTPException(status_code=404, detail="Cambio no encontrado")
    db.execute(
        delete(ChangeTicketLink).where(
            ChangeTicketLink.change_id == change_id, ChangeTicketLink.ticket_id == ticket_id
        )
    )
    db.commit()
    return _serialize_change(db, chg, include_detail=True)


@router.post("/changes/{change_id}/assets/{asset_id}", status_code=status.HTTP_201_CREATED)
def link_asset_to_change(
    change_id: uuid.UUID,
    asset_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    chg = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_id))
    if chg is None:
        raise HTTPException(status_code=404, detail="Cambio no encontrado")
    if db.scalar(select(CmdbAsset).where(CmdbAsset.id == asset_id)) is None:
        raise HTTPException(status_code=404, detail="Activo CMDB no encontrado")
    exists = db.scalar(
        select(ChangeAssetLink).where(
            ChangeAssetLink.change_id == change_id, ChangeAssetLink.asset_id == asset_id
        )
    )
    if exists is None:
        db.add(ChangeAssetLink(change_id=change_id, asset_id=asset_id))
        db.commit()
    return _serialize_change(db, chg, include_detail=True)


@router.delete("/changes/{change_id}/assets/{asset_id}")
def unlink_asset_from_change(
    change_id: uuid.UUID,
    asset_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    chg = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_id))
    if chg is None:
        raise HTTPException(status_code=404, detail="Cambio no encontrado")
    db.execute(
        delete(ChangeAssetLink).where(
            ChangeAssetLink.change_id == change_id, ChangeAssetLink.asset_id == asset_id
        )
    )
    db.commit()
    return _serialize_change(db, chg, include_detail=True)
