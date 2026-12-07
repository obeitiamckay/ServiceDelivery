import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import require_permission
from app.db.models import AdComputer, AdDomain, AdGroupRoleMapping, AdRoom, User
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


@router.post("/ad/group-mappings", status_code=status.HTTP_201_CREATED)
def create_group_mapping(
    payload: GroupMappingCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("rbac.manage")),
) -> dict[str, Any]:
    mapping = AdGroupRoleMapping(**payload.model_dump())
    db.add(mapping)
    db.commit()
    return {"id": str(mapping.id), "group_name": mapping.group_name}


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
