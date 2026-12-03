from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from ldap3 import ALL, SUBTREE, Connection, Server
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    AdComputer,
    AdDomain,
    AdGroupRoleMapping,
    AdRoom,
    LifecycleAuditEvent,
    User,
)
from app.services.rbac_service import RbacService, TechnicianLimitReachedError

ConnectionFactory = Callable[[AdDomain, str | None, str | None], Connection]


def default_ldap_connection_factory(
    domain: AdDomain, user_dn: str | None = None, password: str | None = None
) -> Connection:
    server = Server(domain.ldap_url, use_ssl=domain.use_ssl, get_info=ALL)
    return Connection(
        server,
        user=user_dn or domain.bind_dn,
        password=password or domain.bind_password,
        auto_bind=True,
    )


def _attr_str(entry: Any, name: str) -> str | None:
    if not hasattr(entry, name):
        return None
    val = getattr(entry, name).value
    if isinstance(val, list):
        return str(val[0]) if val else None
    return str(val) if val is not None else None


def _attr_list(entry: Any, name: str) -> list[str]:
    if not hasattr(entry, name):
        return []
    val = getattr(entry, name).value
    if val is None:
        return []
    if isinstance(val, list):
        return [str(v) for v in val]
    return [str(val)]


class LdapService:
    def __init__(
        self,
        db: Session,
        connection_factory: ConnectionFactory = default_ldap_connection_factory,
    ) -> None:
        self.db = db
        self.connection_factory = connection_factory

    def test_connection(self, domain: AdDomain) -> dict[str, Any]:
        conn = self.connection_factory(domain, None, None)
        try:
            ok = conn.bound
            conn.search(domain.base_dn, "(objectClass=*)", search_scope=SUBTREE, size_limit=1)
            return {
                "connected": ok,
                "domain_name": domain.domain_name,
                "base_dn": domain.base_dn,
            }
        finally:
            conn.unbind()

    def authenticate_upn(self, upn: str, password: str) -> User | None:
        if not password:
            return None
        domains = list(
            self.db.scalars(select(AdDomain).where(AdDomain.is_active.is_(True)))
        )
        # Prioritize domain whose domain_name matches UPN suffix
        suffix = upn.split("@")[-1].lower() if "@" in upn else ""
        domains.sort(key=lambda d: 0 if d.domain_name.lower() == suffix else 1)

        for domain in domains:
            conn = self.connection_factory(domain, None, None)
            try:
                conn.search(
                    domain.base_dn,
                    f"(&(objectClass=user)(userPrincipalName={upn}))",
                    attributes=["distinguishedName", "sAMAccountName", "displayName", "mail"],
                )
                if not conn.entries:
                    continue
                entry = conn.entries[0]
                user_dn = str(entry.entry_dn)
            finally:
                conn.unbind()

            # Attempt bind as the user
            try:
                user_conn = self.connection_factory(domain, user_dn, password)
                bound = user_conn.bound
                user_conn.unbind()
                if not bound:
                    continue
            except Exception:
                continue

            user = self.db.scalar(select(User).where(User.upn == upn.lower()))
            if user is None:
                user = User(
                    username=_attr_str(entry, "sAMAccountName") or upn.split("@")[0],
                    upn=upn.lower(),
                    email=_attr_str(entry, "mail") or upn.lower(),
                    display_name=_attr_str(entry, "displayName") or upn,
                    distinguished_name=user_dn,
                    auth_source="ldap",
                )
                self.db.add(user)
            user.last_login_at = datetime.now(timezone.utc)
            self.db.flush()
            return user
        return None

    def sync_domain(self, domain: AdDomain) -> dict[str, Any]:
        conn = self.connection_factory(domain, None, None)
        rbac = RbacService(self.db)
        rbac.seed_system_roles()
        mappings = list(
            self.db.scalars(
                select(AdGroupRoleMapping).where(AdGroupRoleMapping.ad_domain_id == domain.id)
            )
        )
        end_user_role = next(r for r in rbac.seed_system_roles() if r.code == "end_user")

        base_attrs = [
            "sAMAccountName",
            "userPrincipalName",
            "mail",
            "displayName",
            "department",
            "physicalDeliveryOfficeName",
            "ipPhone",
            "manager",
            "memberOf",
            "msExchResourceDisplay",
        ]
        if domain.room_attribute and domain.room_attribute not in base_attrs:
            base_attrs.append(domain.room_attribute)
        for extra in domain.extra_attributes or []:
            if extra not in base_attrs:
                base_attrs.append(extra)

        users_synced = 0
        computers_synced = 0
        rooms_synced = 0
        roles_assigned = 0
        role_warnings: list[str] = []
        dn_to_user: dict[str, User] = {}
        seen_rooms: set[tuple[str, str]] = set()

        try:
            # 1) Sync Users
            conn.search(domain.base_dn, "(objectClass=user)", attributes=base_attrs)
            for entry in conn.entries:
                upn = (_attr_str(entry, "userPrincipalName") or "").lower()
                if not upn:
                    continue
                user_dn = str(entry.entry_dn)
                extra_data = {
                    attr: _attr_str(entry, attr)
                    for attr in (domain.extra_attributes or [])
                    if _attr_str(entry, attr) is not None
                }

                user = self.db.scalar(select(User).where(User.upn == upn))
                if user is None:
                    user = User(
                        username=_attr_str(entry, "sAMAccountName") or upn.split("@")[0],
                        upn=upn,
                        display_name=_attr_str(entry, "displayName") or upn,
                        auth_source="ldap",
                    )
                    self.db.add(user)

                user.email = _attr_str(entry, "mail") or upn
                user.display_name = _attr_str(entry, "displayName") or user.display_name
                user.department = _attr_str(entry, "department")
                user.location = _attr_str(entry, "physicalDeliveryOfficeName")
                user.ip_phone = _attr_str(entry, "ipPhone")
                user.distinguished_name = user_dn
                user.manager_dn = _attr_str(entry, "manager")
                user.ad_attributes = extra_data
                self.db.flush()
                dn_to_user[user_dn.lower()] = user
                users_synced += 1

                # Default End-User role
                rbac.assign_user_role(
                    user_id=user.id,
                    role_id=end_user_role.id,
                    catalog_id=None,
                    assigned_via="ad_sync",
                )

                # Security Group -> Role mapping
                member_of = {g.lower() for g in _attr_list(entry, "memberOf")}
                for mapping in mappings:
                    if mapping.group_dn.lower() in member_of:
                        try:
                            rbac.assign_user_role(
                                user_id=user.id,
                                role_id=mapping.role_id,
                                catalog_id=mapping.catalog_id,
                                assigned_via="ad_group",
                            )
                            roles_assigned += 1
                        except TechnicianLimitReachedError as exc:
                            role_warnings.append(f"{upn}: {exc}")

                # Room discovery mode 1: resource_mailbox
                if domain.room_discovery_mode in ("resource_mailbox", "all"):
                    res_display = _attr_str(entry, "msExchResourceDisplay")
                    if res_display and res_display.lower() == "room":
                        room_name = _attr_str(entry, "displayName") or upn
                        key = (room_name, "resource_mailbox")
                        if key not in seen_rooms:
                            seen_rooms.add(key)
                            self.db.add(
                                AdRoom(
                                    ad_domain_id=domain.id,
                                    name=room_name,
                                    source_mode="resource_mailbox",
                                    distinguished_name=user_dn,
                                    location=user.location,
                                )
                            )
                            rooms_synced += 1

                # Room discovery mode 3: user_attribute
                if domain.room_discovery_mode in ("user_attribute", "all") and domain.room_attribute:
                    room_val = _attr_str(entry, domain.room_attribute)
                    if room_val:
                        key = (room_val, "user_attribute")
                        if key not in seen_rooms:
                            seen_rooms.add(key)
                            self.db.add(
                                AdRoom(
                                    ad_domain_id=domain.id,
                                    name=room_val,
                                    source_mode="user_attribute",
                                    location=user.location,
                                )
                            )
                            rooms_synced += 1

            # Resolve manager_dn -> manager_user_id
            for u in dn_to_user.values():
                if u.manager_dn and u.manager_dn.lower() in dn_to_user:
                    u.manager_user_id = dn_to_user[u.manager_dn.lower()].id

            # 2) Sync Computers
            conn.search(
                domain.base_dn,
                "(objectClass=computer)",
                attributes=["cn", "dNSHostName", "operatingSystem", "operatingSystemVersion", "location"],
            )
            for entry in conn.entries:
                comp_dn = str(entry.entry_dn)
                comp = self.db.scalar(
                    select(AdComputer).where(AdComputer.distinguished_name == comp_dn)
                )
                if comp is None:
                    comp = AdComputer(
                        ad_domain_id=domain.id,
                        cn=_attr_str(entry, "cn") or comp_dn,
                        distinguished_name=comp_dn,
                    )
                    self.db.add(comp)
                comp.dns_hostname = _attr_str(entry, "dNSHostName")
                comp.operating_system = _attr_str(entry, "operatingSystem")
                comp.os_version = _attr_str(entry, "operatingSystemVersion")
                comp.location = _attr_str(entry, "location")
                comp.synced_at = datetime.now(timezone.utc)
                computers_synced += 1

            # 3) Room discovery mode 2: ou_objects
            if domain.room_discovery_mode in ("ou_objects", "all") and domain.room_ou_dn:
                conn.search(
                    domain.room_ou_dn,
                    "(|(objectClass=organizationalUnit)(objectClass=room)(objectClass=group))",
                    attributes=["cn", "ou", "name", "location"],
                )
                for entry in conn.entries:
                    if str(entry.entry_dn).lower() == domain.room_ou_dn.lower():
                        continue
                    rname = (
                        _attr_str(entry, "name")
                        or _attr_str(entry, "cn")
                        or _attr_str(entry, "ou")
                    )
                    if rname:
                        key = (rname, "ou_objects")
                        if key not in seen_rooms:
                            seen_rooms.add(key)
                            self.db.add(
                                AdRoom(
                                    ad_domain_id=domain.id,
                                    name=rname,
                                    source_mode="ou_objects",
                                    distinguished_name=str(entry.entry_dn),
                                    location=_attr_str(entry, "location"),
                                )
                            )
                            rooms_synced += 1

            domain.last_sync_at = datetime.now(timezone.utc)
            self.db.add(
                LifecycleAuditEvent(
                    entity_type="ad_domain",
                    entity_id=str(domain.id),
                    event_type="ad.sync_completed",
                    actor_name="system",
                    new_state={
                        "users_synced": users_synced,
                        "computers_synced": computers_synced,
                        "rooms_synced": rooms_synced,
                        "roles_assigned": roles_assigned,
                    },
                )
            )
            self.db.flush()
        finally:
            conn.unbind()

        return {
            "domain_name": domain.domain_name,
            "users_synced": users_synced,
            "computers_synced": computers_synced,
            "rooms_synced": rooms_synced,
            "roles_assigned": roles_assigned,
            "warnings": role_warnings,
        }
