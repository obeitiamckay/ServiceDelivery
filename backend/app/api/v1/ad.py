import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import require_permission
from app.db.models import AdComputer, AdDomain, AdGroupRoleMapping, AdRoom, Role, User
from app.db.session import get_db
from app.services.config_audit_service import ConfigAuditService
from app.services.ldap_service import LdapService

router = APIRouter()


class AdDomainCreate(BaseModel):
    domain_name: str = Field(min_length=2, max_length=150)
    ldap_url: str = Field(min_length=5, max_length=255)
    use_ssl: bool = True
    base_dn: str = Field(min_length=3, max_length=255)
    bind_dn: str = Field(min_length=3, max_length=255)
    bind_password: str = Field(min_length=1, max_length=255)
    room_discovery_mode: Literal["resource_mailbox", "ou_objects", "user_attribute", "all"] = "all"
    room_ou_dn: str | None = None
    room_attribute: str | None = None
    extra_attributes: list[str] = Field(default_factory=list)
    allowed_access_group_dn: str | None = None
    allowed_access_group_name: str | None = None


class AdAccessGroupUpdate(BaseModel):
    allowed_access_group_dn: str | None = None
    allowed_access_group_name: str | None = None


class GroupMappingCreate(BaseModel):
    ad_domain_id: uuid.UUID
    group_dn: str = Field(min_length=3, max_length=512)
    group_name: str = Field(min_length=2, max_length=200)
    role_id: uuid.UUID
    catalog_id: uuid.UUID | None = None


class AdAutoDiscoverRequest(BaseModel):
    domain_name: str = Field(min_length=2, max_length=150)
    pdc_ip: str = Field(min_length=3, max_length=150)
    use_ssl: bool = True
    bind_dn: str | None = None
    bind_password: str | None = None


@router.post("/ad/autodiscover")
def autodiscover_ad(payload: AdAutoDiscoverRequest) -> dict[str, Any]:
    domain_clean = payload.domain_name.strip().lower()
    computed_base_dn = ",".join(f"DC={part}" for part in domain_clean.split(".") if part)
    port = 636 if payload.use_ssl else 389
    scheme = "ldaps" if payload.use_ssl else "ldap"
    ldap_url = f"{scheme}://{payload.pdc_ip.strip()}:{port}"

    root_dse_ok = False
    discovered_base_dn = computed_base_dn
    error_detail: str | None = None

    try:
        from ldap3 import ALL, Connection, Server

        srv = Server(payload.pdc_ip.strip(), port=port, use_ssl=payload.use_ssl, get_info=ALL, connect_timeout=3)
        conn = Connection(
            srv,
            user=payload.bind_dn or None,
            password=payload.bind_password or None,
            auto_bind=True,
        )
        root_dse_ok = conn.bound
        if srv.info and srv.info.other and "defaultNamingContext" in srv.info.other:
            vals = srv.info.other["defaultNamingContext"]
            if vals:
                discovered_base_dn = str(vals[0])
        conn.unbind()
    except Exception as exc:
        error_detail = str(exc)

    return {
        "domain_name": domain_clean,
        "pdc_ip": payload.pdc_ip.strip(),
        "ldap_url": ldap_url,
        "base_dn": discovered_base_dn,
        "connected": root_dse_ok,
        "error": error_detail,
    }


@router.get("/ad/domains")
def list_ad_domains(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("ad.sync")),
) -> list[dict[str, Any]]:
    domains = list(db.scalars(select(AdDomain).order_by(AdDomain.domain_name.asc())))
    return [
        {
            "id": str(d.id),
            "domain_name": d.domain_name,
            "ldap_url": d.ldap_url,
            "use_ssl": d.use_ssl,
            "base_dn": d.base_dn,
            "room_discovery_mode": d.room_discovery_mode,
            "extra_attributes": d.extra_attributes,
            "allowed_access_group_dn": d.allowed_access_group_dn,
            "allowed_access_group_name": d.allowed_access_group_name,
            "is_active": d.is_active,
            "last_sync_at": d.last_sync_at.isoformat() if d.last_sync_at else None,
        }
        for d in domains
    ]


@router.post("/ad/domains", status_code=status.HTTP_201_CREATED)
def create_ad_domain(
    payload: AdDomainCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("ad.sync")),
) -> dict[str, Any]:
    domain = AdDomain(**payload.model_dump())
    db.add(domain)
    db.flush()
    ConfigAuditService(db).record(
        section="directory",
        entity_type="ad_domain",
        entity_id=domain.id,
        action="create",
        actor=current_user,
        after_value={"domain_name": domain.domain_name, "ldap_url": domain.ldap_url, "base_dn": domain.base_dn},
        summary=f"Dominio Active Directory '{domain.domain_name}' registrado",
    )
    db.commit()
    return {"id": str(domain.id), "domain_name": domain.domain_name}


@router.patch("/ad/domains/{domain_id}/access-group")
def set_ad_domain_access_group(
    domain_id: uuid.UUID,
    payload: AdAccessGroupUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("ad.sync")),
) -> dict[str, Any]:
    """Sets or clears the AD Security Group required to access the Service Catalog & create tickets."""
    domain = db.scalar(select(AdDomain).where(AdDomain.id == domain_id))
    if domain is None:
        raise HTTPException(status_code=404, detail="Dominio AD no encontrado")
    before = {
        "allowed_access_group_dn": domain.allowed_access_group_dn,
        "allowed_access_group_name": domain.allowed_access_group_name,
    }
    domain.allowed_access_group_dn = (payload.allowed_access_group_dn or "").strip() or None
    domain.allowed_access_group_name = (payload.allowed_access_group_name or "").strip() or None
    ConfigAuditService(db).record(
        section="directory",
        entity_type="ad_domain",
        entity_id=domain.id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value={
            "allowed_access_group_dn": domain.allowed_access_group_dn,
            "allowed_access_group_name": domain.allowed_access_group_name,
        },
        summary=(
            f"Grupo de acceso al Portal configurado: '{domain.allowed_access_group_name}'"
            if domain.allowed_access_group_dn
            else "Restricción de grupo de acceso al Portal removida"
        ),
    )
    db.commit()
    return {
        "id": str(domain.id),
        "domain_name": domain.domain_name,
        "allowed_access_group_dn": domain.allowed_access_group_dn,
        "allowed_access_group_name": domain.allowed_access_group_name,
    }


@router.post("/ad/domains/{domain_id}/test")
def test_ad_domain(
    domain_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("ad.sync")),
) -> dict[str, Any]:
    domain = db.scalar(select(AdDomain).where(AdDomain.id == domain_id))
    if domain is None:
        raise HTTPException(status_code=404, detail="Dominio AD no encontrado")
    svc = LdapService(db)
    try:
        return svc.test_connection(domain)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error LDAP: {exc}") from exc


@router.post("/ad/domains/{domain_id}/sync")
def sync_ad_domain(
    domain_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("ad.sync")),
) -> dict[str, Any]:
    domain = db.scalar(select(AdDomain).where(AdDomain.id == domain_id))
    if domain is None:
        raise HTTPException(status_code=404, detail="Dominio AD no encontrado")
    svc = LdapService(db)
    result = svc.sync_domain(domain)
    db.commit()
    return result


@router.get("/ad/domains/{domain_id}/groups")
def search_ad_security_groups(
    domain_id: uuid.UUID,
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("rbac.manage")),
) -> list[dict[str, Any]]:
    """Read-only LDAP search of Active Directory security groups."""
    domain = db.scalar(select(AdDomain).where(AdDomain.id == domain_id))
    if domain is None:
        raise HTTPException(status_code=404, detail="Dominio AD no encontrado")
    svc = LdapService(db)
    try:
        return svc.search_security_groups(domain, query=q, limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error LDAP al buscar grupos: {exc}") from exc


@router.get("/ad/group-mappings")
def list_group_mappings(
    ad_domain_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("rbac.manage")),
) -> list[dict[str, Any]]:
    stmt = select(AdGroupRoleMapping)
    if ad_domain_id is not None:
        stmt = stmt.where(AdGroupRoleMapping.ad_domain_id == ad_domain_id)
    rows = list(db.scalars(stmt.order_by(AdGroupRoleMapping.group_name.asc())))
    roles_by_id = {r.id: r for r in db.scalars(select(Role))}
    domains_by_id = {d.id: d for d in db.scalars(select(AdDomain))}
    return [
        {
            "id": str(m.id),
            "ad_domain_id": str(m.ad_domain_id),
            "domain_name": domains_by_id[m.ad_domain_id].domain_name
            if m.ad_domain_id in domains_by_id
            else "",
            "group_dn": m.group_dn,
            "group_name": m.group_name,
            "role_id": str(m.role_id),
            "role_code": roles_by_id[m.role_id].code if m.role_id in roles_by_id else "",
            "role_name": roles_by_id[m.role_id].name if m.role_id in roles_by_id else "",
            "catalog_id": str(m.catalog_id) if m.catalog_id else None,
        }
        for m in rows
    ]


@router.post("/ad/group-mappings", status_code=status.HTTP_201_CREATED)
def create_group_mapping(
    payload: GroupMappingCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("rbac.manage")),
) -> dict[str, Any]:
    mapping = AdGroupRoleMapping(**payload.model_dump())
    db.add(mapping)
    db.flush()
    ConfigAuditService(db).record(
        section="directory",
        entity_type="ad_group_role_mapping",
        entity_id=mapping.id,
        catalog_id=mapping.catalog_id,
        action="create",
        actor=current_user,
        after_value={
            "group_dn": mapping.group_dn,
            "group_name": mapping.group_name,
            "role_id": str(mapping.role_id),
        },
        summary=f"Grupo AD '{mapping.group_name}' vinculado a rol ITSM",
    )
    db.commit()
    return {"id": str(mapping.id), "group_name": mapping.group_name, "group_dn": mapping.group_dn}


@router.delete("/ad/group-mappings/{mapping_id}")
def delete_group_mapping(
    mapping_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("rbac.manage")),
) -> dict[str, Any]:
    mapping = db.scalar(select(AdGroupRoleMapping).where(AdGroupRoleMapping.id == mapping_id))
    if mapping is None:
        raise HTTPException(status_code=404, detail="Mapeo de grupo AD no encontrado")
    before = {"group_dn": mapping.group_dn, "group_name": mapping.group_name}
    db.delete(mapping)
    ConfigAuditService(db).record(
        section="directory",
        entity_type="ad_group_role_mapping",
        entity_id=mapping_id,
        catalog_id=mapping.catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Mapeo de grupo AD '{before['group_name']}' eliminado",
    )
    db.commit()
    return {"deleted": True, "id": str(mapping_id)}


@router.get("/ad/directory")
def get_synced_directory(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.view_catalog")),
) -> dict[str, Any]:
    users = list(db.scalars(select(User).order_by(User.display_name.asc())))
    computers = list(db.scalars(select(AdComputer).order_by(AdComputer.cn.asc())))
    rooms = list(db.scalars(select(AdRoom).order_by(AdRoom.name.asc())))
    return {
        "users": [
            {
                "id": str(u.id),
                "upn": u.upn,
                "display_name": u.display_name,
                "department": u.department,
                "location": u.location,
                "ip_phone": u.ip_phone,
                "manager_user_id": str(u.manager_user_id) if u.manager_user_id else None,
                "ad_attributes": u.ad_attributes,
            }
            for u in users
        ],
        "computers": [
            {
                "id": str(c.id),
                "cn": c.cn,
                "dns_hostname": c.dns_hostname,
                "operating_system": c.operating_system,
                "location": c.location,
            }
            for c in computers
        ],
        "rooms": [
            {
                "id": str(r.id),
                "name": r.name,
                "source_mode": r.source_mode,
                "location": r.location,
            }
            for r in rooms
        ],
    }
