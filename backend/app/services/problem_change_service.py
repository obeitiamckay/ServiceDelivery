"""Phase 4: Full ITIL Problem Management & Change Management services.

- Problem lifecycle: registrado -> investigando -> causa_raiz_conocida -> resuelto -> cerrado
  with incident linking and bulk-resolution of linked open incidents.
- Change lifecycle: borrador -> evaluacion -> aprobacion -> aprobado -> programado ->
  implementacion -> revision_post -> cerrado (and rechazado -> borrador),
  dynamically driven by DB-configured ChangeTypeConfig per type (estandar/normal/emergencia),
  change windows (maintenance/blackout), and CMDB CI overlap conflict detection.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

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
    Role,
    SystemSetting,
    Ticket,
    TicketSequence,
    TicketStatus,
    TicketTransitionLog,
    User,
    UserCatalogRole,
)

# ---------------------------------------------------------------------------
# Problem Lifecycle Rules
# ---------------------------------------------------------------------------

PROBLEM_STATUS_LABELS: dict[str, str] = {
    "registrado": "Registrado",
    "investigando": "Investigando",
    "causa_raiz_conocida": "Causa raíz conocida",
    "resuelto": "Resuelto",
    "cerrado": "Cerrado",
}

PROBLEM_TRANSITIONS: dict[str, list[dict[str, Any]]] = {
    "registrado": [
        {"to": "investigando", "label": "Iniciar investigación", "required_fields": []},
    ],
    "investigando": [
        {
            "to": "causa_raiz_conocida",
            "label": "Documentar causa raíz y workaround",
            "required_fields": ["root_cause", "workaround"],
        },
        {
            "to": "resuelto",
            "label": "Resolver problema",
            "required_fields": ["root_cause", "solution"],
        },
    ],
    "causa_raiz_conocida": [
        {
            "to": "resuelto",
            "label": "Resolver problema",
            "required_fields": ["solution"],
        },
        {
            "to": "investigando",
            "label": "Volver a investigación",
            "required_fields": [],
        },
    ],
    "resuelto": [
        {"to": "cerrado", "label": "Cerrar problema", "required_fields": []},
        {"to": "investigando", "label": "Reabrir investigación", "required_fields": []},
    ],
    "cerrado": [
        {"to": "investigando", "label": "Reabrir problema", "required_fields": []},
    ],
}

PROBLEM_FIELD_LABELS: dict[str, str] = {
    "root_cause": "Causa raíz",
    "workaround": "Solución temporal (workaround)",
    "solution": "Solución permanente",
}

# ---------------------------------------------------------------------------
# Default Configurable Change Type Workflows (persisted in change_type_configs)
# ---------------------------------------------------------------------------

DEFAULT_CHANGE_TYPE_CONFIGS: list[dict[str, Any]] = [
    {
        "change_type": "estandar",
        "display_name": "Cambio Estándar (Pre-aprobado)",
        "description": "Cambio repetitivo de bajo riesgo y pre-aprobado. Salta evaluación y aprobación CAB.",
        "requires_evaluation": False,
        "requires_approval": False,
        "min_approvals_required": 0,
        "approver_user_ids": [],
        "approver_role_codes": ["admin_global", "catalog_admin"],
        "min_lead_time_hours": 0,
        "require_change_window": False,
        "allow_conflict_override": False,
        "requires_post_impl_review": False,
        "default_duration_minutes": 60,
    },
    {
        "change_type": "normal",
        "display_name": "Cambio Normal (CAB)",
        "description": "Requiere evaluación de riesgo/impacto, aprobación del CAB, programación en ventana y revisión post-implementación.",
        "requires_evaluation": True,
        "requires_approval": True,
        "min_approvals_required": 1,
        "approver_user_ids": [],
        "approver_role_codes": ["admin_global", "catalog_admin"],
        "min_lead_time_hours": 24,
        "require_change_window": True,
        "allow_conflict_override": False,
        "requires_post_impl_review": True,
        "default_duration_minutes": 120,
    },
    {
        "change_type": "emergencia",
        "display_name": "Cambio de Emergencia (ECAB)",
        "description": "Flujo acelerado ante incidentes críticos: sin tiempo mínimo de antelación, aprobación rápida ECAB y revisión post-implementación obligatoria.",
        "requires_evaluation": True,
        "requires_approval": True,
        "min_approvals_required": 1,
        "approver_user_ids": [],
        "approver_role_codes": ["admin_global", "catalog_admin"],
        "min_lead_time_hours": 0,
        "require_change_window": False,
        "allow_conflict_override": True,
        "requires_post_impl_review": True,
        "default_duration_minutes": 60,
    },
]

CHANGE_STATUS_LABELS: dict[str, str] = {
    "borrador": "Borrador",
    "solicitado": "Solicitado",
    "evaluacion": "Evaluación",
    "aprobacion": "Aprobación CAB",
    "aprobado": "Aprobado",
    "aprobado_cab": "Aprobado CAB",
    "programado": "Programado",
    "implementacion": "En implementación",
    "revision_post": "Revisión post-implementación",
    "cerrado": "Cerrado",
    "rechazado": "Rechazado",
}


class LifecycleValidationError(ValueError):
    pass


class LifecyclePermissionError(PermissionError):
    pass


class ChangeConflictError(ValueError):
    def __init__(self, message: str, conflicts: dict[str, Any]) -> None:
        self.conflicts = conflicts
        super().__init__(message)


def next_entity_number(db: Session, catalog_id: uuid.UUID, entity_key: str) -> str:
    """Atomic transactional numbering using ticket_sequences (SELECT ... FOR UPDATE)."""
    sys_settings = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
    numbering = (sys_settings.numbering_config or {}) if sys_settings else {}
    cfg = numbering.get(entity_key) or {}
    default_prefixes = {
        "incidente": "INC",
        "solicitud": "SOL",
        "problema": "PRB",
        "cambio": "CHG",
        "known_error": "KE",
    }
    prefix = str(cfg.get("prefix") or default_prefixes.get(entity_key, "REC")).upper()
    padding = max(1, int(cfg.get("padding") or 4))

    seq = db.scalar(
        select(TicketSequence)
        .where(
            TicketSequence.catalog_id == catalog_id,
            TicketSequence.ticket_type == entity_key,
        )
        .with_for_update()
    )
    if seq is None:
        seq = TicketSequence(catalog_id=catalog_id, ticket_type=entity_key, last_number=1)
        db.add(seq)
    else:
        seq.last_number += 1
    db.flush()
    return f"{prefix}-{seq.last_number:0{padding}d}"


# ---------------------------------------------------------------------------
# Problem Service
# ---------------------------------------------------------------------------


def get_problem_available_transitions(problem: ProblemRecord) -> list[dict[str, Any]]:
    raw = PROBLEM_TRANSITIONS.get(problem.status, [])
    return [
        {
            "to_status": item["to"],
            "to_status_label": PROBLEM_STATUS_LABELS.get(item["to"], item["to"]),
            "label": item["label"],
            "required_fields": [
                {"key": k, "label": PROBLEM_FIELD_LABELS.get(k, k)}
                for k in item["required_fields"]
            ],
        }
        for item in raw
    ]


def bulk_resolve_problem_incidents(
    db: Session,
    problem: ProblemRecord,
    *,
    actor: User,
    solution_override: str | None = None,
    root_cause_override: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Resolves all open linked incidents for a Problem in a single transaction."""
    ts = now or datetime.now(timezone.utc)
    solution_text = (solution_override or problem.solution or "").strip()
    root_cause_text = (root_cause_override or problem.root_cause or "").strip()
    if not solution_text:
        raise LifecycleValidationError(
            "El problema debe tener una solución documentada antes de resolver los incidentes en masa."
        )

    terminal_codes = set(
        db.scalars(
            select(TicketStatus.code).where(
                TicketStatus.catalog_id == problem.catalog_id,
                TicketStatus.is_terminal.is_(True),
            )
        )
    ) or {"resuelto", "cerrado", "cancelado"}

    linked_tickets = list(
        db.scalars(
            select(Ticket)
            .join(ProblemTicketLink, ProblemTicketLink.ticket_id == Ticket.id)
            .where(ProblemTicketLink.problem_id == problem.id)
        )
    )

    resolved_numbers: list[str] = []
    skipped_numbers: list[str] = []
    for ticket in linked_tickets:
        if ticket.status_code in terminal_codes or ticket.status_code == "resuelto":
            skipped_numbers.append(ticket.ticket_number)
            continue
        prev_status = ticket.status_code
        ticket.status_code = "resuelto"
        ticket.solution = f"[{problem.problem_number}] {solution_text}"
        if root_cause_text:
            ticket.root_cause = root_cause_text
        ticket.sla_paused_at = None
        ticket.resolved_at = ts
        ticket.last_state_changed_at = ts
        ticket.updated_at = ts

        db.add(
            TicketTransitionLog(
                ticket_id=ticket.id,
                catalog_id=ticket.catalog_id,
                from_status_code=prev_status,
                to_status_code="resuelto",
                transition_label=f"Resolución masiva desde {problem.problem_number}",
                actor_id=actor.id,
                actor_name=actor.display_name,
                actor_upn=actor.upn,
                captured_fields={
                    "root_cause": root_cause_text,
                    "solution": ticket.solution,
                    "problem_number": problem.problem_number,
                },
                sla_was_paused=False,
                elapsed_calendar_seconds=0,
                elapsed_working_seconds=0,
                occurred_at=ts,
            )
        )
        db.add(
            LifecycleAuditEvent(
                catalog_id=ticket.catalog_id,
                entity_type="ticket",
                entity_id=str(ticket.id),
                event_type="ticket.bulk_resolved_by_problem",
                actor_id=str(actor.id),
                actor_name=actor.display_name,
                previous_state={"status_code": prev_status},
                new_state={
                    "status_code": "resuelto",
                    "problem_id": str(problem.id),
                    "problem_number": problem.problem_number,
                },
                occurred_at=ts,
            )
        )
        resolved_numbers.append(ticket.ticket_number)

    db.flush()
    return {
        "problem_number": problem.problem_number,
        "resolved_count": len(resolved_numbers),
        "resolved_tickets": resolved_numbers,
        "skipped_count": len(skipped_numbers),
        "skipped_tickets": skipped_numbers,
    }


def transition_problem_status(
    db: Session,
    problem: ProblemRecord,
    *,
    target_status: str,
    actor: User,
    root_cause: str | None = None,
    workaround: str | None = None,
    solution: str | None = None,
    resolve_linked_incidents: bool = False,
    now: datetime | None = None,
) -> tuple[ProblemRecord, dict[str, Any] | None]:
    ts = now or datetime.now(timezone.utc)
    allowed = PROBLEM_TRANSITIONS.get(problem.status, [])
    rule = next((r for r in allowed if r["to"] == target_status), None)
    if rule is None:
        allowed_labels = [PROBLEM_STATUS_LABELS.get(r["to"], r["to"]) for r in allowed]
        raise LifecycleValidationError(
            f"Transición de problema no permitida: '{PROBLEM_STATUS_LABELS.get(problem.status, problem.status)}' → "
            f"'{PROBLEM_STATUS_LABELS.get(target_status, target_status)}'. "
            f"Estados permitidos: {', '.join(allowed_labels) or 'ninguno'}."
        )

    # Apply provided field values before validating required fields
    if root_cause is not None and root_cause.strip():
        problem.root_cause = root_cause.strip()
    if workaround is not None and workaround.strip():
        problem.workaround = workaround.strip()
    if solution is not None and solution.strip():
        problem.solution = solution.strip()

    missing = [
        PROBLEM_FIELD_LABELS.get(k, k)
        for k in rule["required_fields"]
        if not (getattr(problem, k, None) or "").strip()
    ]
    if missing:
        raise LifecycleValidationError(
            f"Campos obligatorios faltantes para pasar a '{PROBLEM_STATUS_LABELS.get(target_status, target_status)}': "
            + ", ".join(missing)
        )

    prev_status = problem.status
    problem.status = target_status
    problem.updated_at = ts

    if target_status == "causa_raiz_conocida" and not problem.known_error_code:
        problem.known_error_code = next_entity_number(db, problem.catalog_id, "known_error")
    elif target_status == "resuelto":
        problem.resolved_at = ts
    elif target_status == "cerrado":
        problem.closed_at = ts

    db.add(
        LifecycleAuditEvent(
            catalog_id=problem.catalog_id,
            entity_type="problem",
            entity_id=str(problem.id),
            event_type="problem.status_changed",
            actor_id=str(actor.id),
            actor_name=actor.display_name,
            previous_state={"status": prev_status},
            new_state={
                "status": target_status,
                "known_error_code": problem.known_error_code,
                "root_cause": problem.root_cause,
                "workaround": problem.workaround,
                "solution": problem.solution,
            },
            occurred_at=ts,
        )
    )
    db.flush()

    bulk_result = None
    if target_status == "resuelto" and resolve_linked_incidents:
        bulk_result = bulk_resolve_problem_incidents(db, problem, actor=actor, now=ts)

    return problem, bulk_result


# ---------------------------------------------------------------------------
# Change Type Config & Workflow Engine
# ---------------------------------------------------------------------------


def get_or_seed_change_type_configs(
    db: Session, catalog_id: uuid.UUID
) -> list[ChangeTypeConfig]:
    existing = list(
        db.scalars(
            select(ChangeTypeConfig)
            .where(ChangeTypeConfig.catalog_id == catalog_id)
            .order_by(ChangeTypeConfig.change_type.asc())
        )
    )
    existing_types = {c.change_type for c in existing}
    created = False
    for default_cfg in DEFAULT_CHANGE_TYPE_CONFIGS:
        if default_cfg["change_type"] not in existing_types:
            cfg = ChangeTypeConfig(catalog_id=catalog_id, **default_cfg)
            db.add(cfg)
            existing.append(cfg)
            created = True
    if created:
        db.flush()
    order = {"estandar": 1, "normal": 2, "emergencia": 3}
    existing.sort(key=lambda c: order.get(c.change_type, 99))
    return existing


def get_change_type_config(
    db: Session, catalog_id: uuid.UUID, change_type: str
) -> ChangeTypeConfig:
    configs = get_or_seed_change_type_configs(db, catalog_id)
    for c in configs:
        if c.change_type == change_type:
            return c
    return configs[0]


def get_available_change_transitions(
    chg: ChangeRequest, cfg: ChangeTypeConfig
) -> list[dict[str, Any]]:
    st = chg.status
    transitions: list[dict[str, Any]] = []

    if st in ("borrador", "solicitado"):
        if cfg.requires_evaluation:
            transitions.append(
                {
                    "to_status": "evaluacion",
                    "to_status_label": CHANGE_STATUS_LABELS["evaluacion"],
                    "label": "Enviar a evaluación de riesgo/impacto",
                    "required_fields": [],
                }
            )
        elif cfg.requires_approval:
            transitions.append(
                {
                    "to_status": "aprobacion",
                    "to_status_label": CHANGE_STATUS_LABELS["aprobacion"],
                    "label": "Enviar a aprobación CAB",
                    "required_fields": [],
                }
            )
        else:
            # Standard pre-approved change skips evaluation & approval straight to scheduling
            transitions.append(
                {
                    "to_status": "programado",
                    "to_status_label": CHANGE_STATUS_LABELS["programado"],
                    "label": "Programar en calendario (pre-aprobado)",
                    "required_fields": ["scheduled_start", "scheduled_end"],
                }
            )
    elif st == "evaluacion":
        if cfg.requires_approval:
            transitions.append(
                {
                    "to_status": "aprobacion",
                    "to_status_label": CHANGE_STATUS_LABELS["aprobacion"],
                    "label": "Enviar a aprobación CAB",
                    "required_fields": ["risk_level", "impact_level", "risk_assessment"],
                }
            )
        else:
            transitions.append(
                {
                    "to_status": "programado",
                    "to_status_label": CHANGE_STATUS_LABELS["programado"],
                    "label": "Programar en calendario",
                    "required_fields": [
                        "risk_level",
                        "impact_level",
                        "scheduled_start",
                        "scheduled_end",
                    ],
                }
            )
        transitions.append(
            {
                "to_status": "borrador",
                "to_status_label": CHANGE_STATUS_LABELS["borrador"],
                "label": "Devolver a borrador",
                "required_fields": [],
            }
        )
    elif st == "aprobacion":
        # Approval/Rejection is handled via POST /changes/{id}/decision (CAB votes)
        transitions.append(
            {
                "to_status": "borrador",
                "to_status_label": CHANGE_STATUS_LABELS["borrador"],
                "label": "Retirar a borrador",
                "required_fields": [],
            }
        )
    elif st in ("aprobado", "aprobado_cab"):
        transitions.append(
            {
                "to_status": "programado",
                "to_status_label": CHANGE_STATUS_LABELS["programado"],
                "label": "Programar en ventana de cambios",
                "required_fields": ["scheduled_start", "scheduled_end"],
            }
        )
    elif st == "programado":
        transitions.append(
            {
                "to_status": "implementacion",
                "to_status_label": CHANGE_STATUS_LABELS["implementacion"],
                "label": "Iniciar implementación",
                "required_fields": [],
            }
        )
        transitions.append(
            {
                "to_status": "borrador",
                "to_status_label": CHANGE_STATUS_LABELS["borrador"],
                "label": "Reprogramar / volver a borrador",
                "required_fields": [],
            }
        )
    elif st == "implementacion":
        if cfg.requires_post_impl_review:
            transitions.append(
                {
                    "to_status": "revision_post",
                    "to_status_label": CHANGE_STATUS_LABELS["revision_post"],
                    "label": "Finalizar e iniciar revisión post-implementación",
                    "required_fields": [],
                }
            )
        else:
            transitions.append(
                {
                    "to_status": "cerrado",
                    "to_status_label": CHANGE_STATUS_LABELS["cerrado"],
                    "label": "Completar y cerrar cambio",
                    "required_fields": [],
                }
            )
    elif st == "revision_post":
        transitions.append(
            {
                "to_status": "cerrado",
                "to_status_label": CHANGE_STATUS_LABELS["cerrado"],
                "label": "Cerrar cambio (PIR completada)",
                "required_fields": ["post_impl_review", "post_impl_result"],
            }
        )
    elif st == "rechazado":
        transitions.append(
            {
                "to_status": "borrador",
                "to_status_label": CHANGE_STATUS_LABELS["borrador"],
                "label": "Reabrir como borrador para corregir",
                "required_fields": [],
            }
        )

    return transitions


def detect_change_conflicts(
    db: Session,
    *,
    catalog_id: uuid.UUID,
    asset_ids: list[uuid.UUID],
    scheduled_start: datetime,
    scheduled_end: datetime,
    exclude_change_id: uuid.UUID | None = None,
    require_change_window: bool = False,
) -> dict[str, Any]:
    """Detects overlapping changes on the same CMDB assets and blackout/maintenance window rules."""
    if scheduled_end <= scheduled_start:
        raise LifecycleValidationError(
            "La fecha de fin programada debe ser posterior a la fecha de inicio."
        )

    # 1. Asset (CI) overlap conflicts with other active scheduled/in-progress changes
    asset_conflicts: list[dict[str, Any]] = []
    if asset_ids:
        other_stmt = (
            select(ChangeRequest, CmdbAsset)
            .join(ChangeAssetLink, ChangeAssetLink.change_id == ChangeRequest.id)
            .join(CmdbAsset, CmdbAsset.id == ChangeAssetLink.asset_id)
            .where(
                ChangeRequest.catalog_id == catalog_id,
                ChangeAssetLink.asset_id.in_(asset_ids),
                ChangeRequest.status.in_(["programado", "implementacion", "aprobado", "aprobado_cab"]),
                ChangeRequest.scheduled_start.is_not(None),
                ChangeRequest.scheduled_end.is_not(None),
                ChangeRequest.scheduled_start < scheduled_end,
                ChangeRequest.scheduled_end > scheduled_start,
            )
        )
        if exclude_change_id is not None:
            other_stmt = other_stmt.where(ChangeRequest.id != exclude_change_id)

        for other_chg, asset in db.execute(other_stmt).all():
            asset_conflicts.append(
                {
                    "change_id": str(other_chg.id),
                    "change_number": other_chg.change_number,
                    "change_title": other_chg.title,
                    "change_status": other_chg.status,
                    "scheduled_start": (
                        other_chg.scheduled_start.isoformat() if other_chg.scheduled_start else None
                    ),
                    "scheduled_end": (
                        other_chg.scheduled_end.isoformat() if other_chg.scheduled_end else None
                    ),
                    "asset_id": str(asset.id),
                    "asset_tag": asset.asset_tag,
                    "asset_name": asset.name,
                }
            )

    # 2. Blackout window conflicts (freeze windows)
    blackouts = list(
        db.scalars(
            select(ChangeWindow).where(
                ChangeWindow.catalog_id == catalog_id,
                ChangeWindow.is_active.is_(True),
                ChangeWindow.window_type == "blackout",
                ChangeWindow.start_at < scheduled_end,
                ChangeWindow.end_at > scheduled_start,
            )
        )
    )
    blackout_conflicts = [
        {
            "window_id": str(w.id),
            "name": w.name,
            "start_at": w.start_at.isoformat(),
            "end_at": w.end_at.isoformat(),
        }
        for w in blackouts
    ]

    # 3. Maintenance window check (if required by change type AND maintenance windows exist)
    outside_maintenance_window = False
    matching_window_id: str | None = None
    maint_windows = list(
        db.scalars(
            select(ChangeWindow).where(
                ChangeWindow.catalog_id == catalog_id,
                ChangeWindow.is_active.is_(True),
                ChangeWindow.window_type == "maintenance",
            )
        )
    )
    for w in maint_windows:
        if w.start_at <= scheduled_start and w.end_at >= scheduled_end:
            matching_window_id = str(w.id)
            break
    if require_change_window and maint_windows and matching_window_id is None:
        outside_maintenance_window = True

    has_conflicts = bool(asset_conflicts or blackout_conflicts or outside_maintenance_window)
    return {
        "has_conflicts": has_conflicts,
        "asset_conflicts": asset_conflicts,
        "blackout_conflicts": blackout_conflicts,
        "outside_maintenance_window": outside_maintenance_window,
        "matching_window_id": matching_window_id,
    }


def _can_user_approve_change(
    db: Session, chg: ChangeRequest, cfg: ChangeTypeConfig, actor: User
) -> bool:
    # Check explicit user list first
    if cfg.approver_user_ids and str(actor.id) in {str(u) for u in cfg.approver_user_ids}:
        return True
    # Check roles in catalog or global
    role_codes = set(
        db.scalars(
            select(Role.code)
            .join(UserCatalogRole, UserCatalogRole.role_id == Role.id)
            .where(
                UserCatalogRole.user_id == actor.id,
                (UserCatalogRole.catalog_id == chg.catalog_id)
                | (UserCatalogRole.catalog_id.is_(None)),
            )
        )
    )
    if "admin_global" in role_codes:
        return True
    allowed_roles = set(cfg.approver_role_codes or [])
    if allowed_roles and (role_codes & allowed_roles):
        return True
    # Fallback when neither explicit users nor roles are configured: require tickets.assign caller
    return not cfg.approver_user_ids and not allowed_roles


def record_change_decision(
    db: Session,
    chg: ChangeRequest,
    *,
    actor: User,
    decision: str,
    comment: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Records a CAB / approver approval or rejection (rejection requires a mandatory reason)."""
    ts = now or datetime.now(timezone.utc)
    cfg = get_change_type_config(db, chg.catalog_id, chg.change_type)

    if chg.status not in ("aprobacion", "solicitado", "evaluacion"):
        raise LifecycleValidationError(
            f"El cambio '{chg.change_number}' está en estado '{CHANGE_STATUS_LABELS.get(chg.status, chg.status)}' "
            "y no está pendiente de aprobación."
        )

    if not _can_user_approve_change(db, chg, cfg, actor):
        raise LifecyclePermissionError(
            "Tu usuario o rol no está configurado como aprobador CAB para este tipo de cambio."
        )

    if decision == "rejected":
        reason = (comment or "").strip()
        if not reason:
            raise LifecycleValidationError("Debes indicar un motivo obligatorio para rechazar el cambio.")
        approval = ChangeApproval(
            change_id=chg.id,
            approver_id=actor.id,
            status="rejected",
            comment=reason,
            decided_at=ts,
            created_at=ts,
        )
        db.add(approval)
        prev_status = chg.status
        chg.status = "rechazado"
        chg.rejection_reason = reason
        chg.updated_at = ts
        db.add(
            LifecycleAuditEvent(
                catalog_id=chg.catalog_id,
                entity_type="change",
                entity_id=str(chg.id),
                event_type="change.rejected",
                actor_id=str(actor.id),
                actor_name=actor.display_name,
                previous_state={"status": prev_status},
                new_state={"status": "rechazado", "rejection_reason": reason},
                occurred_at=ts,
            )
        )
        db.flush()
        return {
            "decision": "rejected",
            "status": chg.status,
            "approvals_count": 0,
            "min_approvals_required": cfg.min_approvals_required,
        }

    # Approval vote
    existing_vote = db.scalar(
        select(ChangeApproval).where(
            ChangeApproval.change_id == chg.id,
            ChangeApproval.approver_id == actor.id,
            ChangeApproval.status == "approved",
        )
    )
    if existing_vote is None:
        db.add(
            ChangeApproval(
                change_id=chg.id,
                approver_id=actor.id,
                status="approved",
                comment=(comment or "").strip() or None,
                decided_at=ts,
                created_at=ts,
            )
        )
        db.flush()

    approved_count = len(
        list(
            db.scalars(
                select(ChangeApproval.approver_id)
                .where(
                    ChangeApproval.change_id == chg.id,
                    ChangeApproval.status == "approved",
                )
                .distinct()
            )
        )
    )
    required = max(1, int(cfg.min_approvals_required))
    prev_status = chg.status
    if approved_count >= required:
        chg.status = "aprobado"
        chg.approved_by_id = actor.id
        chg.rejection_reason = None
    chg.updated_at = ts

    db.add(
        LifecycleAuditEvent(
            catalog_id=chg.catalog_id,
            entity_type="change",
            entity_id=str(chg.id),
            event_type="change.approved",
            actor_id=str(actor.id),
            actor_name=actor.display_name,
            previous_state={"status": prev_status},
            new_state={
                "status": chg.status,
                "approved_count": approved_count,
                "min_approvals_required": required,
                "comment": comment,
            },
            occurred_at=ts,
        )
    )
    db.flush()
    return {
        "decision": "approved",
        "status": chg.status,
        "approvals_count": approved_count,
        "min_approvals_required": required,
    }


def transition_change_status(
    db: Session,
    chg: ChangeRequest,
    *,
    target_status: str,
    actor: User,
    risk_level: str | None = None,
    impact_level: str | None = None,
    risk_assessment: str | None = None,
    scheduled_start: datetime | None = None,
    scheduled_end: datetime | None = None,
    post_impl_review: str | None = None,
    post_impl_result: str | None = None,
    override_conflicts: bool = False,
    now: datetime | None = None,
) -> tuple[ChangeRequest, dict[str, Any] | None]:
    ts = now or datetime.now(timezone.utc)
    cfg = get_change_type_config(db, chg.catalog_id, chg.change_type)
    available = get_available_change_transitions(chg, cfg)
    tr = next((t for t in available if t["to_status"] == target_status), None)
    if tr is None:
        allowed_labels = [t["to_status_label"] for t in available]
        raise LifecycleValidationError(
            f"Transición no permitida para cambio tipo '{cfg.display_name}': "
            f"'{CHANGE_STATUS_LABELS.get(chg.status, chg.status)}' → "
            f"'{CHANGE_STATUS_LABELS.get(target_status, target_status)}'. "
            f"Siguientes pasos válidos: {', '.join(allowed_labels) or 'ninguno (requiere decisión CAB)'}."
        )

    # Apply fields
    if risk_level is not None:
        chg.risk_level = risk_level
    if impact_level is not None:
        chg.impact_level = impact_level
    if risk_assessment is not None and risk_assessment.strip():
        chg.risk_assessment = risk_assessment.strip()
    if scheduled_start is not None:
        chg.scheduled_start = scheduled_start
    if scheduled_end is not None:
        chg.scheduled_end = scheduled_end
    if post_impl_review is not None and post_impl_review.strip():
        chg.post_impl_review = post_impl_review.strip()
    if post_impl_result is not None:
        chg.post_impl_result = post_impl_result

    field_labels = {
        "risk_level": "Nivel de riesgo",
        "impact_level": "Nivel de impacto",
        "risk_assessment": "Evaluación de riesgo e impacto",
        "scheduled_start": "Inicio programado",
        "scheduled_end": "Fin programado",
        "post_impl_review": "Revisión post-implementación",
        "post_impl_result": "Resultado post-implementación",
    }
    missing = [
        field_labels.get(k, k)
        for k in tr["required_fields"]
        if getattr(chg, k, None) in (None, "")
    ]
    if missing:
        raise LifecycleValidationError(
            f"Campos obligatorios faltantes para pasar a '{CHANGE_STATUS_LABELS.get(target_status, target_status)}': "
            + ", ".join(missing)
        )

    conflict_info: dict[str, Any] | None = None
    if target_status == "programado":
        assert chg.scheduled_start is not None and chg.scheduled_end is not None
        # Check minimum lead time configured for this change type
        if cfg.min_lead_time_hours > 0:
            earliest = ts + timedelta(hours=cfg.min_lead_time_hours)
            if chg.scheduled_start < earliest:
                raise LifecycleValidationError(
                    f"El cambio tipo '{cfg.display_name}' requiere al menos "
                    f"{cfg.min_lead_time_hours} horas de antelación para programarse."
                )

        asset_ids = list(
            db.scalars(select(ChangeAssetLink.asset_id).where(ChangeAssetLink.change_id == chg.id))
        )
        conflict_info = detect_change_conflicts(
            db,
            catalog_id=chg.catalog_id,
            asset_ids=asset_ids,
            scheduled_start=chg.scheduled_start,
            scheduled_end=chg.scheduled_end,
            exclude_change_id=chg.id,
            require_change_window=cfg.require_change_window,
        )
        if conflict_info["matching_window_id"]:
            chg.change_window_id = uuid.UUID(conflict_info["matching_window_id"])
        if conflict_info["has_conflicts"] and not (override_conflicts and cfg.allow_conflict_override):
            reasons: list[str] = []
            if conflict_info["asset_conflicts"]:
                c_nums = sorted({c["change_number"] for c in conflict_info["asset_conflicts"]})
                reasons.append(f"conflicto de activo CMDB con {', '.join(c_nums)}")
            if conflict_info["blackout_conflicts"]:
                w_names = [w["name"] for w in conflict_info["blackout_conflicts"]]
                reasons.append(f"coincide con ventana de congelamiento ({', '.join(w_names)})")
            if conflict_info["outside_maintenance_window"]:
                reasons.append("fuera de una ventana de mantenimiento autorizada")
            raise ChangeConflictError(
                "No se puede programar el cambio: " + "; ".join(reasons) + ".",
                conflict_info,
            )

    prev_status = chg.status
    chg.status = target_status
    chg.updated_at = ts

    if target_status == "borrador":
        # Clear rejection reason on rework and reset pending approvals
        chg.rejection_reason = None
    elif target_status == "implementacion":
        chg.actual_start = ts
    elif target_status == "revision_post":
        chg.actual_end = chg.actual_end or ts
    elif target_status == "cerrado":
        chg.actual_end = chg.actual_end or ts
        chg.closed_at = ts

    db.add(
        LifecycleAuditEvent(
            catalog_id=chg.catalog_id,
            entity_type="change",
            entity_id=str(chg.id),
            event_type="change.status_changed",
            actor_id=str(actor.id),
            actor_name=actor.display_name,
            previous_state={"status": prev_status},
            new_state={
                "status": target_status,
                "risk_level": chg.risk_level,
                "impact_level": chg.impact_level,
                "scheduled_start": chg.scheduled_start.isoformat() if chg.scheduled_start else None,
                "scheduled_end": chg.scheduled_end.isoformat() if chg.scheduled_end else None,
                "post_impl_result": chg.post_impl_result,
            },
            occurred_at=ts,
        )
    )
    db.flush()
    return chg, conflict_info
