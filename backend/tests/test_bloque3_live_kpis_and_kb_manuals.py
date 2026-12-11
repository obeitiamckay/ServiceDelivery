import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.security import create_access_token
from app.db.models import TicketStatus, User
from app.db.session import SessionLocal
from app.main import app
from app.services.parameterization_service import ParameterizationService
from app.services.rbac_service import RbacService
from app.services.ticket_service import TicketService, compute_ticket_live_kpis


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE ticket_escalation_logs, escalation_rules, ticket_transition_logs, "
                "scheduled_reports, custom_report_templates, change_requests, problem_ticket_links, "
                "problem_records, asset_ticket_links, cmdb_licenses, cmdb_assets, cmdb_asset_types, "
                "kb_articles, ticket_csat_responses, csat_survey_configs, ticket_worklogs, "
                "ticket_tasks, ticket_relations, support_group_members, support_groups, sla_policies, "
                "status_transitions, email_outbox, in_app_notifications, ticket_attachments, "
                "ticket_comments, ticket_approvals, service_catalog_items, tickets, ticket_sequences, "
                "ad_computers, ad_rooms, ad_group_role_mappings, ad_domains, "
                "user_catalog_roles, users, roles, ticket_categories, ticket_priorities, "
                "ticket_statuses, catalog_schedules, lifecycle_audit_events, service_catalogs, "
                "system_settings RESTART IDENTITY CASCADE"
            )
        )
        session.commit()
        yield session
    finally:
        session.rollback()
        session.close()


def test_live_per_ticket_kpis_and_12_kb_manuals_seed_edit_regenerate(db):
    client = TestClient(app)
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "upn": "admin@mayszl.com",
            "display_name": "Admin B3",
            "password": "AdminPassword123!",
        },
    ).json()
    admin_hdr = {"Authorization": f"Bearer {boot['access_token']}"}

    cat_id = uuid.UUID(
        client.post(
            "/api/v1/catalogs",
            json={"slug": "ti-b3", "name": "TI Bloque 3", "department_code": "TI"},
        ).json()["id"]
    )
    param = ParameterizationService(db)
    sched = param.upsert_schedule(
        cat_id,
        timezone="America/Panama",
        weekly_hours={
            "mon": {"enabled": True, "start": "08:00", "end": "17:00"},
            "tue": {"enabled": True, "start": "08:00", "end": "17:00"},
            "wed": {"enabled": True, "start": "08:00", "end": "17:00"},
            "thu": {"enabled": True, "start": "08:00", "end": "17:00"},
            "fri": {"enabled": True, "start": "08:00", "end": "17:00"},
        },
        holidays=[],
        daily_work_hours=7.5,
    )
    param.apply_recommended_statuses(cat_id)
    param.apply_recommended_priorities(cat_id)

    rbac = RbacService(db)
    roles = {r.code: r for r in rbac.seed_system_roles()}
    end_u = User(username="usr_b3", upn="usr@mayszl.com", display_name="Usuario Final", auth_source="local")
    tech_u = User(username="tech_b3", upn="tech@mayszl.com", display_name="Ingeniero B3", auth_source="local")
    db.add_all([end_u, tech_u])
    db.flush()
    rbac.assign_user_role(user_id=end_u.id, role_id=roles["end_user"].id, catalog_id=None)
    rbac.assign_user_role(user_id=tech_u.id, role_id=roles["technician"].id, catalog_id=cat_id)
    db.commit()

    # 1. Live per-ticket KPIs check (exact formulas on base 7.5h in America/Panama)
    panama = ZoneInfo("America/Panama")
    t_svc = TicketService(db)
    t = t_svc.create_ticket(
        catalog_id=cat_id,
        ticket_type="incidente",
        title="Falla correo",
        description="No envía correos",
        requester=end_u,
        priority_code="alta",
        now=datetime(2026, 12, 9, 9, 0, tzinfo=panama),
    )
    t.sla_target_minutes = 240  # 4.0h
    db.commit()

    st_nuevo = db.query(TicketStatus).filter_by(catalog_id=cat_id, code="nuevo").one()
    st_prog = db.query(TicketStatus).filter_by(catalog_id=cat_id, code="en_progreso").one()

    # 30 minutes later while still in 'nuevo' -> live time_to_assign = 1800s without state transition
    live_nuevo = compute_ticket_live_kpis(
        t, status_cfg=st_nuevo, schedule=sched, now=datetime(2026, 12, 9, 9, 30, tzinfo=panama)
    )
    assert live_nuevo["active_metric"] == "time_to_assign"
    assert live_nuevo["is_ticking_now"] is True
    assert live_nuevo["time_to_assign_seconds"] == 1800
    assert live_nuevo["workload_hours"] == 3.5  # 4.0h - 0.5h

    # Outside working hours (22:00 Panama) -> not ticking
    live_night = compute_ticket_live_kpis(
        t, status_cfg=st_nuevo, schedule=sched, now=datetime(2026, 12, 9, 22, 0, tzinfo=panama)
    )
    assert live_night["is_ticking_now"] is False
    assert live_night["within_working_hours"] is False

    # Assign at 09:30 -> transitions to en_progreso; check live active_handling at 11:00 (1.5h = 5400s)
    t_svc.assign_ticket(t, assignee_id=tech_u.id, actor=tech_u, now=datetime(2026, 12, 9, 9, 30, tzinfo=panama))
    db.commit()
    live_prog = compute_ticket_live_kpis(
        t, status_cfg=st_prog, schedule=sched, now=datetime(2026, 12, 9, 11, 0, tzinfo=panama)
    )
    assert live_prog["active_metric"] == "active_handling"
    assert live_prog["time_to_assign_seconds"] == 1800
    assert live_prog["active_handling_seconds"] == 5400
    assert live_prog["work_time_hours"] == 1.5
    assert live_prog["utilization_pct"] == 20.0  # 1.5 / 7.5 * 100
    assert live_prog["workload_hours"] == 3.5
    assert live_prog["workload_pct"] == 46.7  # 3.5 / 7.5 * 100
    assert live_prog["effectiveness_pct"] == 233.3  # 3.5 / 1.5 * 100

    # API response includes live_kpis, milestones & full human-readable timeline
    api_ticket = client.get(f"/api/v1/tickets/{t.id}", headers=admin_hdr)
    assert api_ticket.status_code == 200
    body = api_ticket.json()
    assert "live_kpis" in body
    assert body["live_kpis"]["daily_work_hours"] == 7.5
    assert body["milestones"]["created_at"] is not None
    assert body["milestones"]["assigned_at"] is not None
    assert body["milestones"]["work_started_at"] is not None
    ev_types = [ev["event_type"] for ev in body["timeline"]]
    assert "ticket.created" in ev_types
    assert "ticket.assigned" in ev_types
    assert all(ev.get("event_label") for ev in body["timeline"])

    # 2. Bloque 3: Seed all editable Spanish KB manuals (internal + 1 public)
    from app.services.kb_manuals_seeder import SYSTEM_KB_MANUALS

    expected_total = len(SYSTEM_KB_MANUALS)
    expected_internal = sum(1 for m in SYSTEM_KB_MANUALS if m["visibility"] == "internal")
    expected_public = sum(1 for m in SYSTEM_KB_MANUALS if m["visibility"] == "public")

    seed_resp = client.post(
        f"/api/v1/catalogs/{cat_id}/kb/manuals/seed",
        headers=admin_hdr,
        json={"overwrite": False},
    )
    assert seed_resp.status_code == 200
    sd = seed_resp.json()
    assert sd["total_manuals"] == expected_total
    assert sd["internal_count"] == expected_internal
    assert sd["public_count"] == expected_public
    assert sd["created"] == expected_total
    assert sd["updated"] == 0

    # End user sees ONLY the 1 public manual in portal KB
    end_hdr = {"Authorization": f"Bearer {create_access_token(user_id=end_u.id, upn=end_u.upn)}"}
    end_kb = client.get(f"/api/v1/catalogs/{cat_id}/kb/articles", headers=end_hdr).json()
    assert len(end_kb) == 1
    assert end_kb[0]["visibility"] == "public"
    assert "Usuarios Finales" in end_kb[0]["title"]

    # Admin sees all manuals
    admin_kb = client.get(f"/api/v1/catalogs/{cat_id}/kb/articles", headers=admin_hdr).json()
    assert len(admin_kb) == expected_total

    # Edit one manual -> seed(overwrite=False) preserves edits -> seed(overwrite=True) regenerates all
    target_id = admin_kb[0]["id"]
    edited = client.patch(
        f"/api/v1/kb/articles/{target_id}",
        headers=admin_hdr,
        json={"title": "Título personalizado por admin"},
    )
    assert edited.status_code == 200
    assert edited.json()["title"] == "Título personalizado por admin"

    seed_keep = client.post(
        f"/api/v1/catalogs/{cat_id}/kb/manuals/seed",
        headers=admin_hdr,
        json={"overwrite": False},
    ).json()
    assert seed_keep["created"] == 0
    assert seed_keep["skipped"] == expected_total
    assert client.get(f"/api/v1/kb/articles/{target_id}", headers=admin_hdr).json()["title"] == "Título personalizado por admin"

    # Also add a custom user article and verify overwrite=True never deletes or overwrites it
    custom = client.post(
        f"/api/v1/catalogs/{cat_id}/kb/articles",
        headers=admin_hdr,
        json={
            "title": "Procedimiento propio de impresoras",
            "content": "Pasos internos propios.",
            "visibility": "internal",
        },
    ).json()

    seed_regen = client.post(
        f"/api/v1/catalogs/{cat_id}/kb/manuals/seed",
        headers=admin_hdr,
        json={"overwrite": True},
    ).json()
    assert seed_regen["updated"] == expected_total
    assert client.get(f"/api/v1/kb/articles/{target_id}", headers=admin_hdr).json()["title"] != "Título personalizado por admin"
    assert client.get(f"/api/v1/kb/articles/{custom['id']}", headers=admin_hdr).status_code == 200
