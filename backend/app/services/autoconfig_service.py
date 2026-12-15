"""Export & idempotent import of complete ServiceDelivery ITSM configuration for zero-touch reinstalls."""

from __future__ import annotations

import base64
import io
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    AdDomain,
    AdGroupRoleMapping,
    AssignmentRule,
    AutomationRule,
    CannedResponse,
    CatalogSchedule,
    ChangeTypeConfig,
    CmdbOracleDbConfig,
    EmailChannel,
    EmailTemplate,
    EscalationRule,
    OnboardingWizardState,
    PriorityMatrix,
    Role,
    ServiceCatalog,
    ServiceCatalogItem,
    SlaPolicy,
    StatusTransition,
    SupportGroup,
    SystemSetting,
    TicketCategory,
    TicketPriority,
    TicketStatus,
    TicketTemplate,
    User,
    UserCatalogRole,
)
from app.services.kb_manuals_seeder import seed_or_regenerate_kb_manuals
from app.services.rbac_service import RbacService


def export_autoconfig(
    db: Session,
    *,
    include_secrets: bool = True,
    deploy_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Exports all administrative configuration into a self-contained JSON-serializable dict."""
    sys_cfg = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
    sso_raw = dict((sys_cfg.sso_config or {}) if sys_cfg else {})
    if not include_secrets and "client_secret" in sso_raw:
        sso_raw["client_secret"] = ""

    system_settings_data: dict[str, Any] = {}
    if sys_cfg is not None:
        system_settings_data = {
            "organization_name": sys_cfg.organization_name,
            "language_mode": sys_cfg.language_mode,
            "default_language": sys_cfg.default_language,
            "max_catalogs": sys_cfg.max_catalogs,
            "setup_completed": sys_cfg.setup_completed,
            "timezone": sys_cfg.timezone,
            "date_format": sys_cfg.date_format,
            "time_format": sys_cfg.time_format,
            "currency": sys_cfg.currency,
            "base_url": sys_cfg.base_url,
            "default_notification_email": sys_cfg.default_notification_email,
            "show_sla_to_end_user": sys_cfg.show_sla_to_end_user,
            "attachment_policy": sys_cfg.attachment_policy or {},
            "numbering_config": sys_cfg.numbering_config or {},
            "sla_thresholds": sys_cfg.sla_thresholds or {},
            "sso_config": sso_raw,
        }

    # Custom roles
    custom_roles = [
        {
            "code": r.code,
            "name": r.name,
            "description": r.description,
            "is_technician_role": r.is_technician_role,
            "permissions": list(r.permissions or []),
        }
        for r in db.scalars(select(Role).where(Role.is_system.is_(False)).order_by(Role.code.asc()))
    ]

    # Local admin/break-glass users
    local_users: list[dict[str, Any]] = []
    for u in db.scalars(
        select(User).where(User.auth_source == "local", User.is_active.is_(True)).order_by(User.created_at.asc())
    ):
        role_links = list(
            db.execute(
                select(Role.code, ServiceCatalog.slug)
                .join(UserCatalogRole, UserCatalogRole.role_id == Role.id)
                .outerjoin(ServiceCatalog, ServiceCatalog.id == UserCatalogRole.catalog_id)
                .where(UserCatalogRole.user_id == u.id)
            ).all()
        )
        local_users.append(
            {
                "username": u.username,
                "upn": u.upn,
                "email": u.email,
                "display_name": u.display_name,
                "department": u.department,
                "location": u.location,
                "password_hash": u.password_hash if include_secrets else None,
                "roles": [{"role_code": rc, "catalog_slug": cslug} for rc, cslug in role_links],
            }
        )

    # Catalogs & all per-catalog entities
    catalogs_out: list[dict[str, Any]] = []
    catalog_slug_by_id: dict[Any, str] = {}
    for cat in db.scalars(select(ServiceCatalog).order_by(ServiceCatalog.created_at.asc())):
        catalog_slug_by_id[cat.id] = cat.slug

        sched = db.scalar(select(CatalogSchedule).where(CatalogSchedule.catalog_id == cat.id))
        schedule_data = (
            {
                "timezone": sched.timezone,
                "weekly_hours": sched.weekly_hours,
                "holidays": sched.holidays,
                "daily_work_hours": sched.daily_work_hours,
            }
            if sched
            else None
        )

        statuses_data = [
            {
                "code": s.code,
                "name": s.name,
                "color": s.color,
                "clock_behavior": s.clock_behavior,
                "tracks_metric": s.tracks_metric,
                "followup_trigger_minutes": s.followup_trigger_minutes,
                "auto_close_minutes": s.auto_close_minutes,
                "require_end_user_close": s.require_end_user_close,
                "is_terminal": s.is_terminal,
                "is_initial": s.is_initial,
                "is_reopen_status": s.is_reopen_status,
                "description": s.description,
                "sort_order": s.sort_order,
                "is_active": s.is_active,
            }
            for s in db.scalars(
                select(TicketStatus)
                .where(TicketStatus.catalog_id == cat.id)
                .order_by(TicketStatus.sort_order.asc())
            )
        ]

        transitions_data = [
            {
                "from_status_code": t.from_status_code,
                "to_status_code": t.to_status_code,
                "label": t.label,
                "allowed_role_codes": list(t.allowed_role_codes or []),
                "required_fields": list(t.required_fields or []),
                "is_active": t.is_active,
                "sort_order": t.sort_order,
            }
            for t in db.scalars(
                select(StatusTransition)
                .where(StatusTransition.catalog_id == cat.id)
                .order_by(StatusTransition.sort_order.asc())
            )
        ]

        priorities_data = [
            {
                "code": p.code,
                "name": p.name,
                "level": p.level,
                "color": p.color,
                "response_target_minutes": p.response_target_minutes,
                "resolution_target_minutes": p.resolution_target_minutes,
            }
            for p in db.scalars(
                select(TicketPriority)
                .where(TicketPriority.catalog_id == cat.id)
                .order_by(TicketPriority.level.asc())
            )
        ]

        groups_rows = list(
            db.scalars(
                select(SupportGroup)
                .where(SupportGroup.catalog_id == cat.id)
                .order_by(SupportGroup.code.asc())
            )
        )
        group_code_by_id = {g.id: g.code for g in groups_rows}
        groups_data = [
            {
                "code": g.code,
                "name": g.name,
                "description": g.description,
                "support_level": g.support_level,
                "assignment_mode": g.assignment_mode,
                "email": g.email,
                "ad_group_dn": g.ad_group_dn,
                "ad_group_name": g.ad_group_name,
                "is_active": g.is_active,
            }
            for g in groups_rows
        ]

        sla_rows = list(
            db.scalars(
                select(SlaPolicy)
                .where(SlaPolicy.catalog_id == cat.id)
                .order_by(SlaPolicy.apply_order.asc(), SlaPolicy.name.asc())
            )
        )
        sla_name_by_id = {p.id: p.name for p in sla_rows}

        cat_rows = list(
            db.scalars(
                select(TicketCategory)
                .where(TicketCategory.catalog_id == cat.id)
                .order_by(TicketCategory.parent_id.is_not(None), TicketCategory.sort_order.asc(), TicketCategory.name.asc())
            )
        )
        cat_key_by_id: dict[Any, str] = {}
        for c in cat_rows:
            if c.parent_id is None:
                cat_key_by_id[c.id] = c.name
        for c in cat_rows:
            if c.parent_id is not None:
                p_name = cat_key_by_id.get(c.parent_id, "")
                cat_key_by_id[c.id] = f"{p_name}::{c.name}" if p_name else c.name

        categories_data = [
            {
                "key": cat_key_by_id[c.id],
                "parent_key": cat_key_by_id.get(c.parent_id) if c.parent_id else None,
                "name": c.name,
                "description": c.description,
                "default_ticket_type": c.default_ticket_type,
                "default_priority_code": c.default_priority_code,
                "default_sla_policy_name": sla_name_by_id.get(c.default_sla_policy_id)
                if c.default_sla_policy_id
                else None,
                "default_sla_response_minutes": c.default_sla_response_minutes,
                "default_sla_resolution_minutes": c.default_sla_resolution_minutes,
                "default_support_group_code": group_code_by_id.get(c.default_support_group_id)
                if c.default_support_group_id
                else None,
                "script_template": c.script_template,
                "sort_order": c.sort_order,
                "is_active": c.is_active,
            }
            for c in cat_rows
        ]

        svc_rows = list(
            db.scalars(
                select(ServiceCatalogItem)
                .where(ServiceCatalogItem.catalog_id == cat.id)
                .order_by(ServiceCatalogItem.sort_order.asc(), ServiceCatalogItem.name.asc())
            )
        )
        svc_name_by_id = {s.id: s.name for s in svc_rows}
        from app.services.media_storage import MediaStorageService

        media_storage = MediaStorageService(db)
        services_data = []
        for s in svc_rows:
            image_blob = None
            if s.image_media_id is not None:
                try:
                    meta = media_storage.get_metadata(s.image_media_id)
                    if meta.size_bytes <= 512 * 1024:
                        raw_bytes = b"".join(media_storage.iter_chunks(meta))
                        image_blob = {
                            "filename": meta.filename,
                            "mime_type": meta.mime_type,
                            "data_b64": base64.b64encode(raw_bytes).decode("ascii"),
                        }
                except Exception:
                    image_blob = None
            services_data.append(
                {
                    "name": s.name,
                    "description": s.description,
                    "category_key": cat_key_by_id.get(s.category_id) if s.category_id else None,
                    "icon_name": s.icon_name,
                    "visual_style": s.visual_style or "icon",
                    "accent_color": s.accent_color,
                    "image_media_blob": image_blob,
                    "requires_approval": s.requires_approval,
                    "default_priority_code": s.default_priority_code,
                    "estimated_sla_label": s.estimated_sla_label,
                    "form_schema": list(s.form_schema or []),
                    "approval_config": dict(s.approval_config or {}),
                    "is_active": s.is_active,
                    "sort_order": s.sort_order,
                }
            )

        sla_policies_data = []
        for p in sla_rows:
            mc = dict(p.match_conditions or {})
            if mc.get("category_ids"):
                mc["category_keys"] = [
                    cat_key_by_id[k]
                    for k in cat_key_by_id
                    if str(k) in [str(x) for x in mc["category_ids"]]
                ]
                mc.pop("category_ids", None)
            if mc.get("service_item_ids"):
                mc["service_item_names"] = [
                    svc_name_by_id[k]
                    for k in svc_name_by_id
                    if str(k) in [str(x) for x in mc["service_item_ids"]]
                ]
                mc.pop("service_item_ids", None)
            sla_policies_data.append(
                {
                    "name": p.name,
                    "description": p.description,
                    "calendar_mode": p.calendar_mode,
                    "is_default": p.is_default,
                    "apply_order": p.apply_order,
                    "match_conditions": mc,
                    "targets_by_priority": dict(p.targets_by_priority or {}),
                    "warning_threshold_pct": p.warning_threshold_pct,
                    "escalation_config": dict(p.escalation_config or {}),
                    "is_active": p.is_active,
                }
            )

        matrix_data = [
            {
                "category_key": cat_key_by_id.get(m.category_id) if m.category_id else None,
                "impact": m.impact,
                "urgency": m.urgency,
                "priority_code": m.priority_code,
                "sla_response_minutes": m.sla_response_minutes,
                "sla_resolution_minutes": m.sla_resolution_minutes,
            }
            for m in db.scalars(
                select(PriorityMatrix).where(PriorityMatrix.catalog_id == cat.id)
            )
        ]

        escalations_data = [
            {
                "name": e.name,
                "description": e.description,
                "trigger_type": e.trigger_type,
                "trigger_status_code": e.trigger_status_code,
                "trigger_minutes": e.trigger_minutes,
                "trigger_pct": e.trigger_pct,
                "match_priority_codes": list(e.match_priority_codes or []),
                "match_support_levels": list(e.match_support_levels or []),
                "escalation_type": e.escalation_type,
                "target_group_code": group_code_by_id.get(e.target_group_id)
                if e.target_group_id
                else None,
                "target_support_level": e.target_support_level,
                "notify_emails": list(e.notify_emails or []),
                "is_active": e.is_active,
                "sort_order": e.sort_order,
            }
            for e in db.scalars(
                select(EscalationRule)
                .where(EscalationRule.catalog_id == cat.id)
                .order_by(EscalationRule.sort_order.asc())
            )
        ]

        assignment_rules_data = [
            {
                "name": a.name,
                "description": a.description,
                "apply_order": a.apply_order,
                "is_active": a.is_active,
                "match_ticket_types": list(a.match_ticket_types or []),
                "match_category_keys": [
                    cat_key_by_id[k]
                    for k in cat_key_by_id
                    if str(k) in [str(x) for x in (a.match_category_ids or [])]
                ],
                "match_service_names": [
                    svc_name_by_id[k]
                    for k in svc_name_by_id
                    if str(k) in [str(x) for x in (a.match_service_item_ids or [])]
                ],
                "match_locations": list(a.match_locations or []),
                "match_departments": list(a.match_departments or []),
                "match_vip_only": a.match_vip_only,
                "target_group_code": group_code_by_id.get(a.target_group_id)
                if a.target_group_id
                else None,
                "assignment_mode_override": a.assignment_mode_override,
                "auto_transition_on_assign": a.auto_transition_on_assign,
            }
            for a in db.scalars(
                select(AssignmentRule)
                .where(AssignmentRule.catalog_id == cat.id)
                .order_by(AssignmentRule.apply_order.asc())
            )
        ]

        automation_rules_data = [
            {
                "name": ar.name,
                "description": ar.description,
                "trigger_event": ar.trigger_event,
                "conditions": dict(ar.conditions or {}),
                "actions": dict(ar.actions or {}),
                "is_active": ar.is_active,
                "stop_on_match": ar.stop_on_match,
                "sort_order": ar.sort_order,
            }
            for ar in db.scalars(
                select(AutomationRule)
                .where(AutomationRule.catalog_id == cat.id)
                .order_by(AutomationRule.sort_order.asc())
            )
        ]

        canned_data = [
            {
                "title": cr.title,
                "shortcut": cr.shortcut,
                "category_tag": cr.category_tag,
                "body": cr.body,
                "is_internal_default": cr.is_internal_default,
                "is_active": cr.is_active,
            }
            for cr in db.scalars(
                select(CannedResponse).where(CannedResponse.catalog_id == cat.id)
            )
        ]

        templates_data = [
            {
                "name": tt.name,
                "description": tt.description,
                "ticket_type": tt.ticket_type,
                "default_title": tt.default_title,
                "default_description": tt.default_description,
                "default_category_key": cat_key_by_id.get(tt.default_category_id)
                if tt.default_category_id
                else None,
                "default_support_group_code": group_code_by_id.get(tt.default_support_group_id)
                if tt.default_support_group_id
                else None,
                "default_impact": tt.default_impact,
                "default_urgency": tt.default_urgency,
                "default_tasks": list(tt.default_tasks or []),
                "is_active": tt.is_active,
            }
            for tt in db.scalars(
                select(TicketTemplate).where(TicketTemplate.catalog_id == cat.id)
            )
        ]

        change_types_data = [
            {
                "change_type": ct.change_type,
                "display_name": ct.display_name,
                "description": ct.description,
                "requires_evaluation": ct.requires_evaluation,
                "requires_approval": ct.requires_approval,
                "min_approvals_required": ct.min_approvals_required,
                "approver_role_codes": list(ct.approver_role_codes or []),
                "min_lead_time_hours": ct.min_lead_time_hours,
                "require_change_window": ct.require_change_window,
                "allow_conflict_override": ct.allow_conflict_override,
                "requires_post_impl_review": ct.requires_post_impl_review,
                "default_duration_minutes": ct.default_duration_minutes,
            }
            for ct in db.scalars(
                select(ChangeTypeConfig).where(ChangeTypeConfig.catalog_id == cat.id)
            )
        ]

        oracle_db_configs_data = [
            {
                "name": oc.name,
                "host": oc.host,
                "port": oc.port,
                "service_name": oc.service_name,
                "sid": oc.sid,
                "use_thick_mode": oc.use_thick_mode,
                "instant_client_dir": oc.instant_client_dir,
                "username": oc.username,
                "password": oc.password if include_secrets else "",
                "sql_query": oc.sql_query,
                "column_mapping": dict(oc.column_mapping or {}),
                "status_mapping": dict(oc.status_mapping or {}),
                "auto_sync_enabled": oc.auto_sync_enabled,
                "sync_interval_minutes": oc.sync_interval_minutes,
                "is_active": oc.is_active,
            }
            for oc in db.scalars(
                select(CmdbOracleDbConfig)
                .where(CmdbOracleDbConfig.catalog_id == cat.id)
                .order_by(CmdbOracleDbConfig.created_at.asc())
            )
        ]

        catalogs_out.append(
            {
                "slug": cat.slug,
                "name": cat.name,
                "department_code": cat.department_code,
                "description": cat.description,
                "is_active": cat.is_active,
                "wizard_completed": cat.wizard_completed,
                "config": dict(cat.config or {}),
                "schedule": schedule_data,
                "statuses": statuses_data,
                "transitions": transitions_data,
                "priorities": priorities_data,
                "support_groups": groups_data,
                "sla_policies": sla_policies_data,
                "categories": categories_data,
                "service_catalog_items": services_data,
                "priority_matrix": matrix_data,
                "escalation_rules": escalations_data,
                "assignment_rules": assignment_rules_data,
                "automation_rules": automation_rules_data,
                "canned_responses": canned_data,
                "ticket_templates": templates_data,
                "change_type_configs": change_types_data,
                "cmdb_oracle_db_configs": oracle_db_configs_data,
            }
        )

    # Email Channels & Templates
    email_channels_data = [
        {
            "catalog_slug": catalog_slug_by_id.get(ch.catalog_id) if ch.catalog_id else None,
            "name": ch.name,
            "smtp_host": ch.smtp_host,
            "smtp_port": ch.smtp_port,
            "smtp_use_tls": ch.smtp_use_tls,
            "smtp_username": ch.smtp_username,
            "smtp_password": ch.smtp_password if include_secrets else "",
            "from_address": ch.from_address,
            "inbound_protocol": ch.inbound_protocol,
            "imap_host": ch.imap_host,
            "imap_port": ch.imap_port,
            "imap_use_ssl": ch.imap_use_ssl,
            "imap_username": ch.imap_username,
            "imap_password": ch.imap_password if include_secrets else None,
            "imap_folder": ch.imap_folder,
            "oauth_tenant_id": ch.oauth_tenant_id,
            "oauth_client_id": ch.oauth_client_id,
            "oauth_client_secret": ch.oauth_client_secret if include_secrets else None,
            "oauth_mailbox": ch.oauth_mailbox,
            "is_active": ch.is_active,
        }
        for ch in db.scalars(select(EmailChannel).order_by(EmailChannel.created_at.asc()))
    ]

    email_templates_data = [
        {
            "catalog_slug": catalog_slug_by_id.get(t.catalog_id) if t.catalog_id else None,
            "template_code": t.template_code,
            "name": t.name,
            "event_trigger": t.event_trigger,
            "subject_template": t.subject_template,
            "body_template": t.body_template,
            "available_variables": list(t.available_variables or []),
            "is_active": t.is_active,
        }
        for t in db.scalars(select(EmailTemplate).order_by(EmailTemplate.template_code.asc()))
    ]

    # Active Directory Domains & Group Role Mappings
    ad_domains_rows = list(db.scalars(select(AdDomain).order_by(AdDomain.domain_name.asc())))
    domain_name_by_id = {d.id: d.domain_name for d in ad_domains_rows}
    ad_domains_data = [
        {
            "domain_name": d.domain_name,
            "ldap_url": d.ldap_url,
            "use_ssl": d.use_ssl,
            "base_dn": d.base_dn,
            "bind_dn": d.bind_dn,
            "bind_password": d.bind_password if include_secrets else "",
            "room_discovery_mode": d.room_discovery_mode,
            "room_ou_dn": d.room_ou_dn,
            "room_attribute": d.room_attribute,
            "extra_attributes": list(d.extra_attributes or []),
            "allowed_access_group_dn": d.allowed_access_group_dn,
            "allowed_access_group_name": d.allowed_access_group_name,
            "is_active": d.is_active,
        }
        for d in ad_domains_rows
    ]

    role_code_by_id = {r.id: r.code for r in db.scalars(select(Role))}
    ad_mappings_data = [
        {
            "domain_name": domain_name_by_id.get(m.ad_domain_id),
            "group_dn": m.group_dn,
            "group_name": m.group_name,
            "role_code": role_code_by_id.get(m.role_id),
            "catalog_slug": catalog_slug_by_id.get(m.catalog_id) if m.catalog_id else None,
        }
        for m in db.scalars(select(AdGroupRoleMapping))
        if domain_name_by_id.get(m.ad_domain_id) and role_code_by_id.get(m.role_id)
    ]

    wiz = db.scalar(select(OnboardingWizardState).where(OnboardingWizardState.id == 1))
    wizard_data = (
        {
            "active_catalog_slug": catalog_slug_by_id.get(wiz.active_catalog_id)
            if wiz.active_catalog_id
            else None,
            "current_step": wiz.current_step,
            "completed_steps": list(wiz.completed_steps or []),
            "skipped_steps": list(wiz.skipped_steps or []),
            "status": wiz.status,
        }
        if wiz
        else None
    )

    return {
        "schema_version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "include_secrets": include_secrets,
        "deploy": deploy_meta or {},
        "system_settings": system_settings_data,
        "custom_roles": custom_roles,
        "local_users": local_users,
        "catalogs": catalogs_out,
        "email_channels": email_channels_data,
        "email_templates": email_templates_data,
        "ad_domains": ad_domains_data,
        "ad_group_role_mappings": ad_mappings_data,
        "onboarding_wizard_state": wizard_data,
        "seed_kb_manuals": True,
    }


def import_autoconfig(
    db: Session,
    data: dict[str, Any],
    *,
    run_ad_sync: bool = False,
) -> dict[str, Any]:
    """Idempotently applies an exported autoconfig JSON to a clean or existing database."""
    rbac = RbacService(db)
    roles_by_code = {r.code: r for r in rbac.seed_system_roles()}

    # 1. Custom roles
    for cr in data.get("custom_roles") or []:
        code = cr["code"]
        role = roles_by_code.get(code)
        if role is None:
            role = Role(
                code=code,
                name=cr["name"],
                description=cr.get("description"),
                is_system=False,
                is_technician_role=bool(cr.get("is_technician_role", True)),
                permissions=list(cr.get("permissions") or []),
            )
            db.add(role)
            db.flush()
            roles_by_code[code] = role
        else:
            role.name = cr["name"]
            role.description = cr.get("description")
            role.permissions = list(cr.get("permissions") or [])

    # 2. SystemSettings
    ss_in = data.get("system_settings") or {}
    sys_cfg = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
    if sys_cfg is None:
        sys_cfg = SystemSetting(id=1)
        db.add(sys_cfg)
        db.flush()
    for field in (
        "organization_name",
        "language_mode",
        "default_language",
        "max_catalogs",
        "setup_completed",
        "timezone",
        "date_format",
        "time_format",
        "currency",
        "base_url",
        "default_notification_email",
        "show_sla_to_end_user",
        "attachment_policy",
        "numbering_config",
        "sla_thresholds",
        "sso_config",
    ):
        if field in ss_in and ss_in[field] is not None:
            setattr(sys_cfg, field, ss_in[field])
    db.flush()

    # 3. Catalogs + all nested configuration
    catalog_by_slug: dict[str, ServiceCatalog] = {}
    kb_manuals_seeded = 0

    for c_in in data.get("catalogs") or []:
        slug = c_in["slug"]
        cat = db.scalar(select(ServiceCatalog).where(ServiceCatalog.slug == slug))
        if cat is None:
            cat = ServiceCatalog(
                slug=slug,
                name=c_in["name"],
                department_code=c_in.get("department_code") or "TI",
                description=c_in.get("description"),
                is_active=bool(c_in.get("is_active", True)),
                wizard_completed=bool(c_in.get("wizard_completed", True)),
                config=dict(c_in.get("config") or {}),
            )
            db.add(cat)
            db.flush()
        else:
            cat.name = c_in["name"]
            cat.department_code = c_in.get("department_code") or cat.department_code
            cat.description = c_in.get("description")
            cat.is_active = bool(c_in.get("is_active", True))
            cat.wizard_completed = bool(c_in.get("wizard_completed", True))
            cat.config = dict(c_in.get("config") or {})
        catalog_by_slug[slug] = cat

        # Schedule
        sched_in = c_in.get("schedule")
        if sched_in:
            sched = db.scalar(select(CatalogSchedule).where(CatalogSchedule.catalog_id == cat.id))
            if sched is None:
                sched = CatalogSchedule(
                    catalog_id=cat.id,
                    timezone=sched_in.get("timezone") or "America/Panama",
                    weekly_hours=sched_in.get("weekly_hours") or {},
                    holidays=sched_in.get("holidays") or [],
                    daily_work_hours=float(sched_in.get("daily_work_hours") or 7.5),
                )
                db.add(sched)
            else:
                sched.timezone = sched_in.get("timezone") or sched.timezone
                sched.weekly_hours = sched_in.get("weekly_hours") or sched.weekly_hours
                sched.holidays = sched_in.get("holidays") or []
                sched.daily_work_hours = float(sched_in.get("daily_work_hours") or 7.5)

        # Statuses
        for s_in in c_in.get("statuses") or []:
            st = db.scalar(
                select(TicketStatus).where(
                    TicketStatus.catalog_id == cat.id, TicketStatus.code == s_in["code"]
                )
            )
            if st is None:
                st = TicketStatus(catalog_id=cat.id, **s_in)
                db.add(st)
            else:
                for k, v in s_in.items():
                    setattr(st, k, v)

        # Transitions
        for t_in in c_in.get("transitions") or []:
            tr = db.scalar(
                select(StatusTransition).where(
                    StatusTransition.catalog_id == cat.id,
                    StatusTransition.from_status_code == t_in["from_status_code"],
                    StatusTransition.to_status_code == t_in["to_status_code"],
                )
            )
            if tr is None:
                db.add(StatusTransition(catalog_id=cat.id, **t_in))
            else:
                for k, v in t_in.items():
                    setattr(tr, k, v)

        # Priorities
        for p_in in c_in.get("priorities") or []:
            pr = db.scalar(
                select(TicketPriority).where(
                    TicketPriority.catalog_id == cat.id, TicketPriority.code == p_in["code"]
                )
            )
            if pr is None:
                db.add(TicketPriority(catalog_id=cat.id, **p_in))
            else:
                for k, v in p_in.items():
                    setattr(pr, k, v)

        # Support Groups
        group_by_code: dict[str, SupportGroup] = {}
        for g_in in c_in.get("support_groups") or []:
            grp = db.scalar(
                select(SupportGroup).where(
                    SupportGroup.catalog_id == cat.id, SupportGroup.code == g_in["code"]
                )
            )
            if grp is None:
                grp = SupportGroup(catalog_id=cat.id, **g_in)
                db.add(grp)
                db.flush()
            else:
                for k, v in g_in.items():
                    setattr(grp, k, v)
            group_by_code[grp.code] = grp

        # SLA Policies (first pass without category/service IDs in match_conditions)
        sla_by_name: dict[str, SlaPolicy] = {}
        for sp_in in c_in.get("sla_policies") or []:
            pol = db.scalar(
                select(SlaPolicy).where(
                    SlaPolicy.catalog_id == cat.id, SlaPolicy.name == sp_in["name"]
                )
            )
            clean_mc = {
                k: v
                for k, v in (sp_in.get("match_conditions") or {}).items()
                if k not in ("category_keys", "service_item_names")
            }
            fields = {
                "name": sp_in["name"],
                "description": sp_in.get("description"),
                "calendar_mode": sp_in.get("calendar_mode") or "business_hours",
                "is_default": bool(sp_in.get("is_default", False)),
                "apply_order": int(sp_in.get("apply_order", 100)),
                "match_conditions": clean_mc,
                "targets_by_priority": dict(sp_in.get("targets_by_priority") or {}),
                "warning_threshold_pct": int(sp_in.get("warning_threshold_pct", 75)),
                "escalation_config": dict(sp_in.get("escalation_config") or {}),
                "is_active": bool(sp_in.get("is_active", True)),
            }
            if pol is None:
                pol = SlaPolicy(catalog_id=cat.id, **fields)
                db.add(pol)
                db.flush()
            else:
                for k, v in fields.items():
                    setattr(pol, k, v)
            sla_by_name[pol.name] = pol

        # Categories (parents first, then children)
        cat_by_key: dict[str, TicketCategory] = {}
        raw_cats = list(c_in.get("categories") or [])
        ordered_cats = [x for x in raw_cats if not x.get("parent_key")] + [
            x for x in raw_cats if x.get("parent_key")
        ]
        for tc_in in ordered_cats:
            parent_obj = (
                cat_by_key.get(tc_in["parent_key"]) if tc_in.get("parent_key") else None
            )
            parent_id = parent_obj.id if parent_obj else None
            existing_tc = db.scalar(
                select(TicketCategory).where(
                    TicketCategory.catalog_id == cat.id,
                    TicketCategory.parent_id == parent_id,
                    TicketCategory.name == tc_in["name"],
                )
            )
            sla_obj = (
                sla_by_name.get(tc_in["default_sla_policy_name"])
                if tc_in.get("default_sla_policy_name")
                else None
            )
            grp_obj = (
                group_by_code.get(tc_in["default_support_group_code"])
                if tc_in.get("default_support_group_code")
                else None
            )
            tc_fields = {
                "parent_id": parent_id,
                "name": tc_in["name"],
                "description": tc_in.get("description"),
                "default_ticket_type": tc_in.get("default_ticket_type") or "incidente",
                "default_priority_code": tc_in.get("default_priority_code") or "media",
                "default_sla_policy_id": sla_obj.id if sla_obj else None,
                "default_sla_response_minutes": tc_in.get("default_sla_response_minutes"),
                "default_sla_resolution_minutes": tc_in.get("default_sla_resolution_minutes"),
                "default_support_group_id": grp_obj.id if grp_obj else None,
                "script_template": tc_in.get("script_template"),
                "sort_order": int(tc_in.get("sort_order", 0)),
                "is_active": bool(tc_in.get("is_active", True)),
            }
            if existing_tc is None:
                existing_tc = TicketCategory(catalog_id=cat.id, **tc_fields)
                db.add(existing_tc)
                db.flush()
            else:
                for k, v in tc_fields.items():
                    setattr(existing_tc, k, v)
            cat_by_key[tc_in.get("key") or tc_in["name"]] = existing_tc

        # Service Catalog Items
        from app.services.media_storage import MediaStorageService

        media_storage_in = MediaStorageService(db)
        svc_by_name: dict[str, ServiceCatalogItem] = {}
        for sv_in in c_in.get("service_catalog_items") or []:
            linked_cat = (
                cat_by_key.get(sv_in["category_key"]) if sv_in.get("category_key") else None
            )
            existing_sv = db.scalar(
                select(ServiceCatalogItem).where(
                    ServiceCatalogItem.catalog_id == cat.id,
                    ServiceCatalogItem.name == sv_in["name"],
                )
            )
            restored_media_id = None
            blob = sv_in.get("image_media_blob")
            if isinstance(blob, dict) and blob.get("data_b64"):
                try:
                    raw = base64.b64decode(blob["data_b64"])
                    media_obj = media_storage_in.store_stream(
                        io.BytesIO(raw),
                        filename=blob.get("filename") or "catalog_visual.png",
                        mime_type=blob.get("mime_type") or "image/png",
                        catalog_id=cat.id,
                    )
                    restored_media_id = media_obj.id
                except Exception:
                    restored_media_id = None
            sv_fields = {
                "name": sv_in["name"],
                "description": sv_in.get("description"),
                "category_id": linked_cat.id if linked_cat else None,
                "icon_name": sv_in.get("icon_name") or "laptop",
                "visual_style": sv_in.get("visual_style") or "icon",
                "accent_color": sv_in.get("accent_color"),
                "requires_approval": bool(sv_in.get("requires_approval", False)),
                "default_priority_code": sv_in.get("default_priority_code") or "media",
                "estimated_sla_label": sv_in.get("estimated_sla_label") or "4 horas",
                "form_schema": list(sv_in.get("form_schema") or []),
                "approval_config": dict(sv_in.get("approval_config") or {}),
                "is_active": bool(sv_in.get("is_active", True)),
                "sort_order": int(sv_in.get("sort_order", 0)),
            }
            if restored_media_id is not None:
                sv_fields["image_media_id"] = restored_media_id
            if existing_sv is None:
                existing_sv = ServiceCatalogItem(catalog_id=cat.id, **sv_fields)
                db.add(existing_sv)
                db.flush()
            else:
                for k, v in sv_fields.items():
                    setattr(existing_sv, k, v)
            svc_by_name[existing_sv.name] = existing_sv

        # Second pass on SLA match_conditions to resolve category_keys & service_item_names
        for sp_in in c_in.get("sla_policies") or []:
            pol = sla_by_name.get(sp_in["name"])
            if pol is None:
                continue
            raw_mc = sp_in.get("match_conditions") or {}
            resolved_mc = dict(pol.match_conditions or {})
            if raw_mc.get("category_keys"):
                resolved_mc["category_ids"] = [
                    str(cat_by_key[k].id) for k in raw_mc["category_keys"] if k in cat_by_key
                ]
            if raw_mc.get("service_item_names"):
                resolved_mc["service_item_ids"] = [
                    str(svc_by_name[n].id) for n in raw_mc["service_item_names"] if n in svc_by_name
                ]
            pol.match_conditions = resolved_mc

        # Priority Matrix
        for pm_in in c_in.get("priority_matrix") or []:
            c_obj = cat_by_key.get(pm_in["category_key"]) if pm_in.get("category_key") else None
            c_id = c_obj.id if c_obj else None
            existing_pm = db.scalar(
                select(PriorityMatrix).where(
                    PriorityMatrix.catalog_id == cat.id,
                    PriorityMatrix.category_id == c_id,
                    PriorityMatrix.impact == pm_in["impact"],
                    PriorityMatrix.urgency == pm_in["urgency"],
                )
            )
            if existing_pm is None:
                db.add(
                    PriorityMatrix(
                        catalog_id=cat.id,
                        category_id=c_id,
                        impact=pm_in["impact"],
                        urgency=pm_in["urgency"],
                        priority_code=pm_in["priority_code"],
                        sla_response_minutes=int(pm_in.get("sla_response_minutes", 60)),
                        sla_resolution_minutes=int(pm_in.get("sla_resolution_minutes", 480)),
                    )
                )
            else:
                existing_pm.priority_code = pm_in["priority_code"]
                existing_pm.sla_response_minutes = int(pm_in.get("sla_response_minutes", 60))
                existing_pm.sla_resolution_minutes = int(pm_in.get("sla_resolution_minutes", 480))

        # Escalation Rules
        for er_in in c_in.get("escalation_rules") or []:
            grp_obj = (
                group_by_code.get(er_in["target_group_code"])
                if er_in.get("target_group_code")
                else None
            )
            existing_er = db.scalar(
                select(EscalationRule).where(
                    EscalationRule.catalog_id == cat.id, EscalationRule.name == er_in["name"]
                )
            )
            er_fields = {
                "name": er_in["name"],
                "description": er_in.get("description"),
                "trigger_type": er_in["trigger_type"],
                "trigger_status_code": er_in.get("trigger_status_code"),
                "trigger_minutes": er_in.get("trigger_minutes"),
                "trigger_pct": er_in.get("trigger_pct"),
                "match_priority_codes": list(er_in.get("match_priority_codes") or []),
                "match_support_levels": list(er_in.get("match_support_levels") or []),
                "escalation_type": er_in.get("escalation_type") or "functional",
                "target_group_id": grp_obj.id if grp_obj else None,
                "target_support_level": er_in.get("target_support_level"),
                "notify_emails": list(er_in.get("notify_emails") or []),
                "is_active": bool(er_in.get("is_active", True)),
                "sort_order": int(er_in.get("sort_order", 0)),
            }
            if existing_er is None:
                db.add(EscalationRule(catalog_id=cat.id, **er_fields))
            else:
                for k, v in er_fields.items():
                    setattr(existing_er, k, v)

        # Assignment Rules
        for ar_in in c_in.get("assignment_rules") or []:
            grp_obj = (
                group_by_code.get(ar_in["target_group_code"])
                if ar_in.get("target_group_code")
                else None
            )
            existing_ar = db.scalar(
                select(AssignmentRule).where(
                    AssignmentRule.catalog_id == cat.id, AssignmentRule.name == ar_in["name"]
                )
            )
            ar_fields = {
                "name": ar_in["name"],
                "description": ar_in.get("description"),
                "apply_order": int(ar_in.get("apply_order", 100)),
                "is_active": bool(ar_in.get("is_active", True)),
                "match_ticket_types": list(ar_in.get("match_ticket_types") or []),
                "match_category_ids": [
                    str(cat_by_key[k].id)
                    for k in (ar_in.get("match_category_keys") or [])
                    if k in cat_by_key
                ],
                "match_service_item_ids": [
                    str(svc_by_name[n].id)
                    for n in (ar_in.get("match_service_names") or [])
                    if n in svc_by_name
                ],
                "match_locations": list(ar_in.get("match_locations") or []),
                "match_departments": list(ar_in.get("match_departments") or []),
                "match_vip_only": bool(ar_in.get("match_vip_only", False)),
                "target_group_id": grp_obj.id if grp_obj else None,
                "assignment_mode_override": ar_in.get("assignment_mode_override"),
                "auto_transition_on_assign": bool(ar_in.get("auto_transition_on_assign", False)),
            }
            if existing_ar is None:
                db.add(AssignmentRule(catalog_id=cat.id, **ar_fields))
            else:
                for k, v in ar_fields.items():
                    setattr(existing_ar, k, v)

        # Automation / Workflow Rules
        for wf_in in c_in.get("automation_rules") or []:
            existing_wf = db.scalar(
                select(AutomationRule).where(
                    AutomationRule.catalog_id == cat.id, AutomationRule.name == wf_in["name"]
                )
            )
            if existing_wf is None:
                db.add(AutomationRule(catalog_id=cat.id, **wf_in))
            else:
                for k, v in wf_in.items():
                    setattr(existing_wf, k, v)

        # Canned Responses
        for cr_in in c_in.get("canned_responses") or []:
            existing_cr = db.scalar(
                select(CannedResponse).where(
                    CannedResponse.catalog_id == cat.id, CannedResponse.title == cr_in["title"]
                )
            )
            if existing_cr is None:
                db.add(CannedResponse(catalog_id=cat.id, **cr_in))
            else:
                for k, v in cr_in.items():
                    setattr(existing_cr, k, v)

        # Ticket Templates
        for tt_in in c_in.get("ticket_templates") or []:
            c_obj = (
                cat_by_key.get(tt_in["default_category_key"])
                if tt_in.get("default_category_key")
                else None
            )
            g_obj = (
                group_by_code.get(tt_in["default_support_group_code"])
                if tt_in.get("default_support_group_code")
                else None
            )
            existing_tt = db.scalar(
                select(TicketTemplate).where(
                    TicketTemplate.catalog_id == cat.id, TicketTemplate.name == tt_in["name"]
                )
            )
            tt_fields = {
                "name": tt_in["name"],
                "description": tt_in.get("description"),
                "ticket_type": tt_in.get("ticket_type") or "incidente",
                "default_title": tt_in.get("default_title") or tt_in["name"],
                "default_description": tt_in.get("default_description") or "",
                "default_category_id": c_obj.id if c_obj else None,
                "default_support_group_id": g_obj.id if g_obj else None,
                "default_impact": tt_in.get("default_impact") or "medio",
                "default_urgency": tt_in.get("default_urgency") or "moderada",
                "default_tasks": list(tt_in.get("default_tasks") or []),
                "is_active": bool(tt_in.get("is_active", True)),
            }
            if existing_tt is None:
                db.add(TicketTemplate(catalog_id=cat.id, **tt_fields))
            else:
                for k, v in tt_fields.items():
                    setattr(existing_tt, k, v)

        # Change Type Configs
        for ct_in in c_in.get("change_type_configs") or []:
            existing_ct = db.scalar(
                select(ChangeTypeConfig).where(
                    ChangeTypeConfig.catalog_id == cat.id,
                    ChangeTypeConfig.change_type == ct_in["change_type"],
                )
            )
            if existing_ct is None:
                db.add(ChangeTypeConfig(catalog_id=cat.id, **ct_in))
            else:
                for k, v in ct_in.items():
                    setattr(existing_ct, k, v)

        # CMDB Oracle DB Connectors (Read-Only)
        for oc_in in c_in.get("cmdb_oracle_db_configs") or []:
            existing_oc = db.scalar(
                select(CmdbOracleDbConfig).where(
                    CmdbOracleDbConfig.catalog_id == cat.id,
                    CmdbOracleDbConfig.name == oc_in["name"],
                )
            )
            oc_fields = {
                "name": oc_in["name"],
                "host": oc_in["host"],
                "port": int(oc_in.get("port", 1521)),
                "service_name": oc_in.get("service_name"),
                "sid": oc_in.get("sid"),
                "use_thick_mode": bool(oc_in.get("use_thick_mode", True)),
                "instant_client_dir": oc_in.get("instant_client_dir")
                or "/opt/oracle/instantclient_19",
                "username": oc_in["username"],
                "password": oc_in.get("password") or "",
                "sql_query": oc_in["sql_query"],
                "column_mapping": dict(oc_in.get("column_mapping") or {}),
                "status_mapping": dict(oc_in.get("status_mapping") or {}),
                "auto_sync_enabled": bool(oc_in.get("auto_sync_enabled", False)),
                "sync_interval_minutes": int(oc_in.get("sync_interval_minutes", 360)),
                "is_active": bool(oc_in.get("is_active", True)),
            }
            if existing_oc is None:
                db.add(CmdbOracleDbConfig(catalog_id=cat.id, **oc_fields))
            else:
                for k, v in oc_fields.items():
                    if k == "password" and not v:
                        continue
                    setattr(existing_oc, k, v)

        # Seed 12 KB manuals if requested
        if data.get("seed_kb_manuals", True):
            res_kb = seed_or_regenerate_kb_manuals(db, cat.id, overwrite=False)
            kb_manuals_seeded += res_kb.get("created", 0)

    db.flush()

    # 4. Local Admin / Break-Glass Users
    for u_in in data.get("local_users") or []:
        upn = u_in["upn"].strip().lower()
        user = db.scalar(select(User).where(User.upn == upn))
        if user is None:
            user = User(
                username=u_in.get("username") or upn.split("@")[0],
                upn=upn,
                email=u_in.get("email") or upn,
                display_name=u_in.get("display_name") or upn,
                department=u_in.get("department"),
                location=u_in.get("location"),
                auth_source="local",
                password_hash=u_in.get("password_hash"),
                is_active=True,
            )
            db.add(user)
            db.flush()
        else:
            user.display_name = u_in.get("display_name") or user.display_name
            if u_in.get("password_hash"):
                user.password_hash = u_in["password_hash"]
            user.is_active = True

        for rl in u_in.get("roles") or []:
            role = roles_by_code.get(rl["role_code"])
            if role is None:
                continue
            cat_obj = catalog_by_slug.get(rl["catalog_slug"]) if rl.get("catalog_slug") else None
            rbac.assign_user_role(
                user_id=user.id,
                role_id=role.id,
                catalog_id=cat_obj.id if cat_obj else None,
                assigned_via="autoconfig",
            )

    # 5. Email Channels
    for ch_in in data.get("email_channels") or []:
        cat_obj = (
            catalog_by_slug.get(ch_in["catalog_slug"]) if ch_in.get("catalog_slug") else None
        )
        existing_ch = db.scalar(select(EmailChannel).where(EmailChannel.name == ch_in["name"]))
        ch_fields = {
            "catalog_id": cat_obj.id if cat_obj else None,
            "name": ch_in["name"],
            "smtp_host": ch_in["smtp_host"],
            "smtp_port": int(ch_in.get("smtp_port", 587)),
            "smtp_use_tls": bool(ch_in.get("smtp_use_tls", True)),
            "smtp_username": ch_in.get("smtp_username") or "",
            "smtp_password": ch_in.get("smtp_password") or "",
            "from_address": ch_in["from_address"],
            "inbound_protocol": ch_in.get("inbound_protocol") or "none",
            "imap_host": ch_in.get("imap_host"),
            "imap_port": int(ch_in.get("imap_port", 993)),
            "imap_use_ssl": bool(ch_in.get("imap_use_ssl", True)),
            "imap_username": ch_in.get("imap_username"),
            "imap_password": ch_in.get("imap_password"),
            "imap_folder": ch_in.get("imap_folder") or "INBOX",
            "oauth_tenant_id": ch_in.get("oauth_tenant_id"),
            "oauth_client_id": ch_in.get("oauth_client_id"),
            "oauth_client_secret": ch_in.get("oauth_client_secret"),
            "oauth_mailbox": ch_in.get("oauth_mailbox"),
            "is_active": bool(ch_in.get("is_active", True)),
        }
        if existing_ch is None:
            db.add(EmailChannel(**ch_fields))
        else:
            for k, v in ch_fields.items():
                if k in ("smtp_password", "imap_password", "oauth_client_secret") and not v:
                    continue
                setattr(existing_ch, k, v)

    # 6. Email Templates
    for et_in in data.get("email_templates") or []:
        cat_obj = (
            catalog_by_slug.get(et_in["catalog_slug"]) if et_in.get("catalog_slug") else None
        )
        cat_id = cat_obj.id if cat_obj else None
        existing_et = db.scalar(
            select(EmailTemplate).where(
                EmailTemplate.catalog_id == cat_id,
                EmailTemplate.template_code == et_in["template_code"],
            )
        )
        et_fields = {
            "catalog_id": cat_id,
            "template_code": et_in["template_code"],
            "name": et_in.get("name") or et_in["template_code"],
            "event_trigger": et_in.get("event_trigger") or "",
            "subject_template": et_in["subject_template"],
            "body_template": et_in["body_template"],
            "available_variables": list(et_in.get("available_variables") or []),
            "is_active": bool(et_in.get("is_active", True)),
        }
        if existing_et is None:
            db.add(EmailTemplate(**et_fields))
        else:
            for k, v in et_fields.items():
                setattr(existing_et, k, v)

    # 7. Active Directory Domains & Group Role Mappings
    domain_by_name: dict[str, AdDomain] = {}
    for ad_in in data.get("ad_domains") or []:
        dom = db.scalar(select(AdDomain).where(AdDomain.domain_name == ad_in["domain_name"]))
        if dom is None:
            dom = AdDomain(**ad_in)
            db.add(dom)
            db.flush()
        else:
            for k, v in ad_in.items():
                if k == "bind_password" and not v:
                    continue
                setattr(dom, k, v)
        domain_by_name[dom.domain_name] = dom

    for gm_in in data.get("ad_group_role_mappings") or []:
        dom = domain_by_name.get(gm_in.get("domain_name") or "")
        role = roles_by_code.get(gm_in.get("role_code") or "")
        if dom is None or role is None:
            continue
        cat_obj = (
            catalog_by_slug.get(gm_in["catalog_slug"]) if gm_in.get("catalog_slug") else None
        )
        cat_id = cat_obj.id if cat_obj else None
        existing_gm = db.scalar(
            select(AdGroupRoleMapping).where(
                AdGroupRoleMapping.ad_domain_id == dom.id,
                AdGroupRoleMapping.group_dn == gm_in["group_dn"],
                AdGroupRoleMapping.role_id == role.id,
                AdGroupRoleMapping.catalog_id == cat_id,
            )
        )
        if existing_gm is None:
            db.add(
                AdGroupRoleMapping(
                    ad_domain_id=dom.id,
                    group_dn=gm_in["group_dn"],
                    group_name=gm_in.get("group_name") or gm_in["group_dn"],
                    role_id=role.id,
                    catalog_id=cat_id,
                )
            )

    # 8. Onboarding Wizard State
    wiz_in = data.get("onboarding_wizard_state")
    if wiz_in:
        wiz = db.scalar(select(OnboardingWizardState).where(OnboardingWizardState.id == 1))
        if wiz is None:
            wiz = OnboardingWizardState(id=1)
            db.add(wiz)
        act_cat = (
            catalog_by_slug.get(wiz_in["active_catalog_slug"])
            if wiz_in.get("active_catalog_slug")
            else next(iter(catalog_by_slug.values()), None)
        )
        wiz.active_catalog_id = act_cat.id if act_cat else None
        wiz.current_step = int(wiz_in.get("current_step", 10))
        wiz.completed_steps = list(wiz_in.get("completed_steps") or list(range(1, 11)))
        wiz.skipped_steps = list(wiz_in.get("skipped_steps") or [])
        wiz.status = wiz_in.get("status") or "completed"
        if wiz.status == "completed" and wiz.completed_at is None:
            wiz.completed_at = datetime.now(timezone.utc)

    db.flush()

    ad_sync_results: list[dict[str, Any]] = []
    if run_ad_sync and domain_by_name:
        from app.services.ldap_service import LdapService

        ldap_svc = LdapService(db)
        for dom in domain_by_name.values():
            if not dom.is_active or not dom.bind_password:
                continue
            try:
                res = ldap_svc.sync_domain(dom)
                ad_sync_results.append({"domain": dom.domain_name, "ok": True, **res})
            except Exception as exc:
                ad_sync_results.append({"domain": dom.domain_name, "ok": False, "error": str(exc)})

    db.commit()
    return {
        "catalogs_imported": len(catalog_by_slug),
        "email_channels_imported": len(data.get("email_channels") or []),
        "ad_domains_imported": len(domain_by_name),
        "kb_manuals_seeded": kb_manuals_seeded,
        "ad_sync_results": ad_sync_results,
    }
