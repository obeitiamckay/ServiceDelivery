"""Phase 4 tests: Full Problem & Change lifecycles, configurable CAB workflows, windows & CI conflicts."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.models import ConfigAuditLog
from app.db.session import SessionLocal
from app.main import app


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE change_asset_links, change_ticket_links, change_approvals, "
                "change_requests, change_windows, change_type_configs, "
                "problem_ticket_links, problem_records, "
                "assignment_rules, ticket_escalation_logs, escalation_rules, "
                "ticket_transition_logs, config_audit_logs, "
                "support_group_members, support_groups, sla_policies, "
                "status_transitions, onboarding_wizard_state, email_templates, "
                "email_channels, email_outbox, in_app_notifications, "
                "ticket_approvals, service_catalog_items, priority_matrix, "
                "asset_ticket_links, cmdb_assets, cmdb_asset_types, "
                "ticket_attachments, ticket_comments, tickets, ticket_sequences, "
                "user_catalog_roles, ad_group_role_mappings, ad_domains, "
                "wizard_progress, dynamic_fields, ticket_categories, "
                "ticket_priorities, ticket_statuses, catalog_schedules, "
                "lifecycle_audit_events, media_objects, service_catalogs, "
                "users, roles, system_settings RESTART IDENTITY CASCADE"
            )
        )
        session.commit()
        yield session
    finally:
        session.rollback()
        session.close()


def _bootstrap_phase4(client: TestClient) -> tuple[dict[str, str], str]:
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin_p4@empresa.local",
            "display_name": "Admin Fase 4",
            "password": "Password123!",
        },
    )
    assert boot.status_code == 201
    hdr = {"Authorization": f"Bearer {boot.json()['access_token']}"}
    cat_id = client.post(
        "/api/v1/setup-wizard/ensure-catalog",
        headers=hdr,
        json={"name": "Infraestructura TI", "slug": "infra-ti", "department_code": "TI"},
    ).json()["id"]
    client.post(f"/api/v1/setup-wizard/apply-itil-defaults?catalog_id={cat_id}", headers=hdr)
    return hdr, cat_id


def test_phase4_problem_full_lifecycle_read_edit_and_bulk_resolve_incidents(db: Session) -> None:
    client = TestClient(app)
    hdr, cat_id = _bootstrap_phase4(client)

    # Create 3 incidents (2 open, 1 already resolved)
    t1 = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr,
        json={"ticket_type": "incidente", "title": "Sin VPN sucursal 1", "description": "Timeout IPSec"},
    ).json()
    t2 = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr,
        json={"ticket_type": "incidente", "title": "Sin VPN sucursal 2", "description": "Timeout IPSec"},
    ).json()
    t3 = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr,
        json={"ticket_type": "incidente", "title": "VPN ya resuelto", "description": "Caso anterior"},
    ).json()
    # Move t3 to resuelto so we verify bulk resolve skips already-resolved tickets
    client.post(
        f"/api/v1/tickets/{t3['id']}/transition",
        headers=hdr,
        json={"status_code": "en_progreso"},
    )
    client.post(
        f"/api/v1/tickets/{t3['id']}/transition",
        headers=hdr,
        json={
            "status_code": "resuelto",
            "root_cause": "Reiniciado manualmente",
            "solution": "Túnel restablecido",
        },
    )

    # Create Problem (starts in 'registrado') linked to t1
    prb_res = client.post(
        f"/api/v1/catalogs/{cat_id}/problems",
        headers=hdr,
        json={
            "title": "Fallo recurrente en concentrador VPN",
            "description": "Múltiples sucursales pierden túnel IPSec cada 4 horas",
            "priority_code": "alta",
            "impact": "alto",
            "ticket_ids": [t1["id"]],
        },
    )
    assert prb_res.status_code == 201, prb_res.text
    prb = prb_res.json()
    assert prb["problem_number"] == "PRB-0001"
    assert prb["status"] == "registrado"
    assert prb["linked_incident_count"] == 1

    # Read endpoints (list + detail + edit + link t2 & t3)
    prb_list = client.get(f"/api/v1/catalogs/{cat_id}/problems", headers=hdr).json()
    assert len(prb_list) == 1
    assert client.post(f"/api/v1/problems/{prb['id']}/tickets/{t2['id']}", headers=hdr).status_code == 201
    assert client.post(f"/api/v1/problems/{prb['id']}/tickets/{t3['id']}", headers=hdr).status_code == 201

    patch_res = client.patch(
        f"/api/v1/problems/{prb['id']}",
        headers=hdr,
        json={"description": "Descripción actualizada con trazas de firewall"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["linked_incident_count"] == 3

    # Invalid jump registrado -> resuelto blocked
    bad = client.post(
        f"/api/v1/problems/{prb['id']}/transition",
        headers=hdr,
        json={"status": "resuelto", "solution": "Salto inválido"},
    )
    assert bad.status_code == 422

    # 1) registrado -> investigando
    st1 = client.post(
        f"/api/v1/problems/{prb['id']}/transition",
        headers=hdr,
        json={"status": "investigando"},
    )
    assert st1.status_code == 200
    assert st1.json()["status"] == "investigando"

    # 2) investigando -> causa_raiz_conocida requires root_cause AND workaround
    missing_wa = client.post(
        f"/api/v1/problems/{prb['id']}/transition",
        headers=hdr,
        json={"status": "causa_raiz_conocida", "root_cause": "Memory leak en firmware 7.2"},
    )
    assert missing_wa.status_code == 422

    st2 = client.post(
        f"/api/v1/problems/{prb['id']}/transition",
        headers=hdr,
        json={
            "status": "causa_raiz_conocida",
            "root_cause": "Memory leak en firmware 7.2 del firewall",
            "workaround": "Programar reinicio del servicio ikev2 cada 3 horas",
        },
    )
    assert st2.status_code == 200
    assert st2.json()["status"] == "causa_raiz_conocida"
    assert st2.json()["known_error_code"] == "KE-0001"

    # 3) causa_raiz_conocida -> resuelto with bulk resolve of linked incidents!
    st3 = client.post(
        f"/api/v1/problems/{prb['id']}/transition",
        headers=hdr,
        json={
            "status": "resuelto",
            "solution": "Actualización de firmware a versión 7.4.1 aplicada y verificada",
            "resolve_linked_incidents": True,
        },
    )
    assert st3.status_code == 200, st3.text
    body3 = st3.json()
    assert body3["status"] == "resuelto"
    assert body3["bulk_resolution"]["resolved_count"] == 2
    assert body3["bulk_resolution"]["skipped_count"] == 1

    # Verify both open incidents are now resolved with reference to PRB-0001
    t1_after = client.get(f"/api/v1/tickets/{t1['id']}", headers=hdr).json()
    t2_after = client.get(f"/api/v1/tickets/{t2['id']}", headers=hdr).json()
    assert t1_after["status_code"] == "resuelto"
    assert t2_after["status_code"] == "resuelto"
    assert "PRB-0001" in (t1_after["solution"] or "")

    # 4) resuelto -> cerrado
    st4 = client.post(
        f"/api/v1/problems/{prb['id']}/transition",
        headers=hdr,
        json={"status": "cerrado"},
    )
    assert st4.status_code == 200
    assert st4.json()["status"] == "cerrado"
    assert st4.json()["closed_at"] is not None


def test_phase4_change_lifecycle_types_cab_reject_windows_and_ci_conflicts(db: Session) -> None:
    client = TestClient(app)
    hdr, cat_id = _bootstrap_phase4(client)

    roles = {r["code"]: r["id"] for r in client.get("/api/v1/rbac/roles").json()}

    # Create 2 CAB approvers
    cab1 = client.post(
        "/api/v1/rbac/users",
        headers=hdr,
        json={
            "upn": "cab1@empresa.local",
            "display_name": "Aprobador CAB 1",
            "password": "Password123!",
            "role_id": roles["catalog_admin"],
            "catalog_id": cat_id,
        },
    ).json()
    cab2 = client.post(
        "/api/v1/rbac/users",
        headers=hdr,
        json={
            "upn": "cab2@empresa.local",
            "display_name": "Aprobador CAB 2",
            "password": "Password123!",
            "role_id": roles["catalog_admin"],
            "catalog_id": cat_id,
        },
    ).json()
    tok_cab1 = client.post(
        "/api/v1/auth/login",
        json={"upn": "cab1@empresa.local", "password": "Password123!"},
    ).json()["access_token"]
    tok_cab2 = client.post(
        "/api/v1/auth/login",
        json={"upn": "cab2@empresa.local", "password": "Password123!"},
    ).json()["access_token"]
    hdr_cab1 = {"Authorization": f"Bearer {tok_cab1}"}
    hdr_cab2 = {"Authorization": f"Bearer {tok_cab2}"}

    # Create CMDB asset + ticket
    client.post(f"/api/v1/catalogs/{cat_id}/cmdb/asset-types/apply-defaults", headers=hdr)
    asset = client.post(
        f"/api/v1/catalogs/{cat_id}/cmdb/assets",
        headers=hdr,
        json={
            "asset_tag": "SRV-ERP-01",
            "name": "Servidor Principal ERP",
            "asset_type_code": "red",
        },
    ).json()
    assert len(client.get(f"/api/v1/catalogs/{cat_id}/cmdb/assets", headers=hdr).json()) == 1

    ticket = client.post(
        f"/api/v1/catalogs/{cat_id}/tickets",
        headers=hdr,
        json={"ticket_type": "incidente", "title": "Parche crítico ERP", "description": "CVE-2026"},
    ).json()

    # Configure 'normal' change workflow: 2 CAB approvals, 24h lead time, maintenance window required
    cfgs = client.get(f"/api/v1/catalogs/{cat_id}/change-type-configs", headers=hdr).json()
    assert {c["change_type"] for c in cfgs} == {"estandar", "normal", "emergencia"}

    upd_cfg = client.put(
        f"/api/v1/catalogs/{cat_id}/change-type-configs/normal",
        headers=hdr,
        json={
            "min_approvals_required": 2,
            "approver_user_ids": [cab1["id"], cab2["id"]],
            "min_lead_time_hours": 24,
            "require_change_window": True,
            "allow_conflict_override": False,
            "requires_post_impl_review": True,
        },
    )
    assert upd_cfg.status_code == 200
    assert upd_cfg.json()["min_approvals_required"] == 2

    # Create maintenance window (+48h..+54h) and blackout window (+72h..+76h)
    now = datetime.now(timezone.utc)
    maint_start = now + timedelta(hours=48)
    maint_end = now + timedelta(hours=54)
    blackout_start = now + timedelta(hours=72)
    blackout_end = now + timedelta(hours=76)

    assert (
        client.post(
            f"/api/v1/catalogs/{cat_id}/change-windows",
            headers=hdr,
            json={
                "name": "Ventana Nocturna Fin de Semana",
                "window_type": "maintenance",
                "start_at": maint_start.isoformat(),
                "end_at": maint_end.isoformat(),
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/catalogs/{cat_id}/change-windows",
            headers=hdr,
            json={
                "name": "Congelamiento Cierre Contable",
                "window_type": "blackout",
                "start_at": blackout_start.isoformat(),
                "end_at": blackout_end.isoformat(),
            },
        ).status_code
        == 201
    )

    # 1) Create Normal Change linked to ticket & CMDB asset
    chg1 = client.post(
        f"/api/v1/catalogs/{cat_id}/changes",
        headers=hdr,
        json={
            "title": "Actualización kernel SRV-ERP-01",
            "change_type": "normal",
            "implementation_plan": "1. Snapshot 2. Actualizar kernel 3. Reiniciar",
            "rollback_plan": "Restaurar snapshot previo",
            "ticket_ids": [ticket["id"]],
            "asset_ids": [asset["id"]],
        },
    ).json()
    assert chg1["change_number"] == "CHG-0001"
    assert chg1["status"] == "borrador"
    assert len(chg1["linked_tickets"]) == 1
    assert len(chg1["linked_assets"]) == 1

    # Invalid jump borrador -> programado blocked for normal change
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/transition",
            headers=hdr,
            json={
                "status": "programado",
                "scheduled_start": (maint_start + timedelta(hours=1)).isoformat(),
                "scheduled_end": (maint_start + timedelta(hours=3)).isoformat(),
            },
        ).status_code
        == 422
    )

    # borrador -> evaluacion -> aprobacion (with risk/impact evaluation)
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/transition", headers=hdr, json={"status": "evaluacion"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/transition",
            headers=hdr,
            json={
                "status": "aprobacion",
                "risk_level": "alto",
                "impact_level": "alto",
                "risk_assessment": "Requiere reinicio del nodo ERP (15 min downtime)",
            },
        ).status_code
        == 200
    )

    # CAB rejection requires mandatory reason
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/decision",
            headers=hdr_cab1,
            json={"decision": "rejected", "comment": ""},
        ).status_code
        == 422
    )
    rej = client.post(
        f"/api/v1/changes/{chg1['id']}/decision",
        headers=hdr_cab1,
        json={"decision": "rejected", "comment": "Falta plan de pruebas de regresión"},
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "rechazado"
    assert "regresión" in rej.json()["rejection_reason"]

    # Rework rechazado -> borrador -> evaluacion -> aprobacion
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/transition", headers=hdr, json={"status": "borrador"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/transition", headers=hdr, json={"status": "evaluacion"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/transition", headers=hdr, json={"status": "aprobacion"}
        ).status_code
        == 200
    )

    # Multi-approver CAB quorum (2 required): 1st vote stays 'aprobacion', 2nd vote -> 'aprobado'
    v1 = client.post(
        f"/api/v1/changes/{chg1['id']}/decision",
        headers=hdr_cab1,
        json={"decision": "approved", "comment": "Pruebas de regresión verificadas"},
    )
    assert v1.status_code == 200
    assert v1.json()["status"] == "aprobacion"

    v2 = client.post(
        f"/api/v1/changes/{chg1['id']}/decision",
        headers=hdr_cab2,
        json={"decision": "approved", "comment": "Aprobado para ventana nocturna"},
    )
    assert v2.status_code == 200
    assert v2.json()["status"] == "aprobado"

    # Lead time check (<24h rejected)
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/transition",
            headers=hdr,
            json={
                "status": "programado",
                "scheduled_start": (now + timedelta(hours=2)).isoformat(),
                "scheduled_end": (now + timedelta(hours=3)).isoformat(),
            },
        ).status_code
        == 422
    )

    # Blackout window check (409 conflict)
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/transition",
            headers=hdr,
            json={
                "status": "programado",
                "scheduled_start": (blackout_start + timedelta(hours=1)).isoformat(),
                "scheduled_end": (blackout_start + timedelta(hours=2)).isoformat(),
            },
        ).status_code
        == 409
    )

    # Outside maintenance window check (409 conflict)
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/transition",
            headers=hdr,
            json={
                "status": "programado",
                "scheduled_start": (now + timedelta(hours=60)).isoformat(),
                "scheduled_end": (now + timedelta(hours=62)).isoformat(),
            },
        ).status_code
        == 409
    )

    # Inside maintenance window -> SUCCESS!
    sched1_start = maint_start + timedelta(hours=1)
    sched1_end = maint_start + timedelta(hours=3)
    sched_ok = client.post(
        f"/api/v1/changes/{chg1['id']}/transition",
        headers=hdr,
        json={
            "status": "programado",
            "scheduled_start": sched1_start.isoformat(),
            "scheduled_end": sched1_end.isoformat(),
        },
    )
    assert sched_ok.status_code == 200, sched_ok.text
    assert sched_ok.json()["status"] == "programado"

    # 2) Standard Change (estandar): skips evaluation & CAB, but BLOCKED by CI conflict on SRV-ERP-01!
    chg_std = client.post(
        f"/api/v1/catalogs/{cat_id}/changes",
        headers=hdr,
        json={
            "title": "Rotación de certificados TLS en SRV-ERP-01",
            "change_type": "estandar",
            "implementation_plan": "Reemplazar certificado",
            "rollback_plan": "Restaurar certificado anterior",
            "asset_ids": [asset["id"]],
        },
    ).json()
    assert chg_std["change_number"] == "CHG-0002"
    # Overlapping CHG-0001 on same asset -> 409 Conflict!
    conflict_res = client.post(
        f"/api/v1/changes/{chg_std['id']}/transition",
        headers=hdr,
        json={
            "status": "programado",
            "scheduled_start": (sched1_start + timedelta(minutes=30)).isoformat(),
            "scheduled_end": (sched1_end + timedelta(minutes=30)).isoformat(),
        },
    )
    assert conflict_res.status_code == 409
    assert conflict_res.json()["detail"]["conflicts"]["asset_conflicts"][0]["change_number"] == "CHG-0001"

    # Non-overlapping slot succeeds directly from borrador -> programado -> implementacion -> cerrado (no PIR)!
    std_ok = client.post(
        f"/api/v1/changes/{chg_std['id']}/transition",
        headers=hdr,
        json={
            "status": "programado",
            "scheduled_start": (sched1_end + timedelta(hours=1)).isoformat(),
            "scheduled_end": (sched1_end + timedelta(hours=2)).isoformat(),
        },
    )
    assert std_ok.status_code == 200
    assert (
        client.post(
            f"/api/v1/changes/{chg_std['id']}/transition",
            headers=hdr,
            json={"status": "implementacion"},
        ).status_code
        == 200
    )
    std_close = client.post(
        f"/api/v1/changes/{chg_std['id']}/transition",
        headers=hdr,
        json={"status": "cerrado"},
    )
    assert std_close.status_code == 200
    assert std_close.json()["status"] == "cerrado"

    # 3) Emergency Change (emergencia): 0h lead time + conflict override allowed!
    chg_emg = client.post(
        f"/api/v1/catalogs/{cat_id}/changes",
        headers=hdr,
        json={
            "title": "Hotfix de seguridad crítico en SRV-ERP-01",
            "change_type": "emergencia",
            "implementation_plan": "Aplicar parche urgente",
            "rollback_plan": "Revertir binario",
            "asset_ids": [asset["id"]],
        },
    ).json()
    client.post(f"/api/v1/changes/{chg_emg['id']}/transition", headers=hdr, json={"status": "evaluacion"})
    client.post(
        f"/api/v1/changes/{chg_emg['id']}/transition",
        headers=hdr,
        json={
            "status": "aprobacion",
            "risk_level": "critico",
            "impact_level": "alto",
            "risk_assessment": "Vulnerabilidad explotada activamente",
        },
    )
    # 1 ECAB approval suffices
    emg_app = client.post(
        f"/api/v1/changes/{chg_emg['id']}/decision",
        headers=hdr_cab1,
        json={"decision": "approved", "comment": "ECAB aprobado"},
    )
    assert emg_app.json()["status"] == "aprobado"
    # Can schedule overlapping CHG-0001 with override_conflicts=True!
    emg_sched = client.post(
        f"/api/v1/changes/{chg_emg['id']}/transition",
        headers=hdr,
        json={
            "status": "programado",
            "scheduled_start": (sched1_start + timedelta(minutes=15)).isoformat(),
            "scheduled_end": (sched1_start + timedelta(minutes=45)).isoformat(),
            "override_conflicts": True,
        },
    )
    assert emg_sched.status_code == 200, emg_sched.text

    # Complete CHG-0001 through implementacion -> revision_post -> cerrado (PIR mandatory)
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/transition",
            headers=hdr,
            json={"status": "implementacion"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/transition",
            headers=hdr,
            json={"status": "revision_post"},
        ).status_code
        == 200
    )
    # Missing PIR review rejected
    assert (
        client.post(
            f"/api/v1/changes/{chg1['id']}/transition",
            headers=hdr,
            json={"status": "cerrado"},
        ).status_code
        == 422
    )
    closed1 = client.post(
        f"/api/v1/changes/{chg1['id']}/transition",
        headers=hdr,
        json={
            "status": "cerrado",
            "post_impl_review": "Kernel actualizado sin incidencias; métricas estables.",
            "post_impl_result": "exitoso",
        },
    )
    assert closed1.status_code == 200
    assert closed1.json()["status"] == "cerrado"

    # Calendar endpoint returns windows + scheduled changes
    cal = client.get(f"/api/v1/catalogs/{cat_id}/changes/calendar", headers=hdr).json()
    assert len(cal["windows"]) == 2
    assert len(cal["scheduled_changes"]) == 3

    # Config audit log captured change_type_config & change_window changes
    audits = list(
        db.scalars(select(ConfigAuditLog).where(ConfigAuditLog.section == "changes_cab"))
    )
    assert len(audits) == 3
