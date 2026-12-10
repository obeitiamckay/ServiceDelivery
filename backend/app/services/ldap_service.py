from collections.abc import Callable
from datetime import datetime, timezone
import socket
from typing import Any

from ldap3 import ALL, SUBTREE, Connection, Server
from ldap3.utils.conv import escape_filter_chars
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.db.models import (
    AdComputer,
    AdDomain,
    AdGroupRoleMapping,
    AdRoom,
    LifecycleAuditEvent,
    Role,
    SupportGroup,
    SupportGroupMember,
    User,
    UserCatalogRole,
)
from app.services.rbac_service import RbacService, TechnicianLimitReachedError

ConnectionFactory = Callable[[AdDomain, str | None, str | None], Connection]


class AdAccessDeniedError(PermissionError):
    """Raised when an AD user authenticates validly but is not in the authorized access security group."""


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

    def _is_member_of_group(
        self,
        conn: Connection,
        domain: AdDomain,
        user_dn: str,
        direct_member_of: set[str],
        target_group_dn: str,
    ) -> bool:
        if target_group_dn.lower() in direct_member_of:
            return True
        # Check nested AD security group membership via LDAP_MATCHING_RULE_IN_CHAIN (read-only)
        try:
            esc_user = escape_filter_chars(user_dn)
            esc_grp = escape_filter_chars(target_group_dn)
            conn.search(
                domain.base_dn,
                f"(&(distinguishedName={esc_user})(memberOf:1.2.840.113556.1.4.1941:={esc_grp}))",
                search_scope=SUBTREE,
                attributes=["distinguishedName"],
                size_limit=1,
            )
            return bool(conn.entries)
        except Exception:
            return False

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
            in_allowed_group = True
            member_of: set[str] = set()
            matched_mappings: list[AdGroupRoleMapping] = []
            try:
                conn.search(
                    domain.base_dn,
                    f"(&(objectClass=user)(userPrincipalName={escape_filter_chars(upn)}))",
                    attributes=[
                        "distinguishedName",
                        "sAMAccountName",
                        "displayName",
                        "mail",
                        "department",
                        "physicalDeliveryOfficeName",
                        "ipPhone",
                        "telephoneNumber",
                        "manager",
                        "memberOf",
                    ],
                )
                if not conn.entries:
                    continue
                entry = conn.entries[0]
                user_dn = str(entry.entry_dn)
                member_of = {g.lower() for g in _attr_list(entry, "memberOf")}

                mappings = list(
                    self.db.scalars(
                        select(AdGroupRoleMapping).where(
                            AdGroupRoleMapping.ad_domain_id == domain.id
                        )
                    )
                )
                for m in mappings:
                    if self._is_member_of_group(conn, domain, user_dn, member_of, m.group_dn):
                        matched_mappings.append(m)

                if domain.allowed_access_group_dn:
                    in_allowed_group = bool(matched_mappings) or self._is_member_of_group(
                        conn, domain, user_dn, member_of, domain.allowed_access_group_dn
                    )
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

            if domain.allowed_access_group_dn and not in_allowed_group:
                grp_label = domain.allowed_access_group_name or domain.allowed_access_group_dn
                raise AdAccessDeniedError(
                    f"Acceso restringido: tu cuenta no pertenece al grupo de seguridad autorizado ({grp_label}) "
                    "para acceder al catálogo o crear tickets."
                )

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
            user.email = _attr_str(entry, "mail") or user.email or upn.lower()
            user.display_name = _attr_str(entry, "displayName") or user.display_name
            user.department = _attr_str(entry, "department") or user.department
            user.location = _attr_str(entry, "physicalDeliveryOfficeName") or user.location
            user.ip_phone = (
                _attr_str(entry, "ipPhone")
                or _attr_str(entry, "telephoneNumber")
                or user.ip_phone
            )
            user.distinguished_name = user_dn
            mgr_dn = _attr_str(entry, "manager")
            if mgr_dn:
                user.manager_dn = mgr_dn
                mgr_user = self.db.scalar(select(User).where(User.distinguished_name == mgr_dn))
                if mgr_user is not None:
                    user.manager_user_id = mgr_user.id
            user.last_login_at = datetime.now(timezone.utc)
            self.db.flush()

            # Sync user's effective roles on login
            rbac = RbacService(self.db)
            sys_roles = {r.code: r for r in rbac.seed_system_roles()}
            if in_allowed_group and "end_user" in sys_roles:
                rbac.assign_user_role(
                    user_id=user.id,
                    role_id=sys_roles["end_user"].id,
                    catalog_id=None,
                    assigned_via="ad_sync",
                )
            for m in matched_mappings:
                try:
                    rbac.assign_user_role(
                        user_id=user.id,
                        role_id=m.role_id,
                        catalog_id=m.catalog_id,
                        assigned_via="ad_group",
                    )
                except TechnicianLimitReachedError:
                    pass
            return user
        return None

    def sync_and_authorize_sso_user(
        self,
        *,
        upn: str,
        display_name: str | None = None,
        email: str | None = None,
    ) -> User:
        """Authorizes an SSO-authenticated user against active AD domains (read-only) and syncs attributes & roles."""
        clean_upn = upn.strip().lower()
        clean_email = (email or clean_upn).strip().lower()
        domains = list(
            self.db.scalars(select(AdDomain).where(AdDomain.is_active.is_(True)))
        )
        suffix = clean_upn.split("@")[-1] if "@" in clean_upn else ""
        domains.sort(key=lambda d: 0 if d.domain_name.lower() == suffix else 1)

        rbac = RbacService(self.db)
        sys_roles = {r.code: r for r in rbac.seed_system_roles()}

        ad_found = False
        ad_reachable_domain: AdDomain | None = None
        for domain in domains:
            try:
                conn = self.connection_factory(domain, None, None)
            except Exception:
                continue
            ad_reachable_domain = domain
            in_allowed_group = True
            matched_mappings: list[AdGroupRoleMapping] = []
            entry = None
            user_dn = None
            try:
                esc_upn = escape_filter_chars(clean_upn)
                esc_email = escape_filter_chars(clean_email)
                sam_guess = escape_filter_chars(clean_upn.split("@")[0])
                conn.search(
                    domain.base_dn,
                    f"(&(objectClass=user)(|(userPrincipalName={esc_upn})(mail={esc_email})(sAMAccountName={sam_guess})))",
                    attributes=[
                        "distinguishedName",
                        "sAMAccountName",
                        "userPrincipalName",
                        "displayName",
                        "mail",
                        "department",
                        "physicalDeliveryOfficeName",
                        "ipPhone",
                        "telephoneNumber",
                        "manager",
                        "memberOf",
                    ],
                )
                if not conn.entries:
                    continue
                ad_found = True
                entry = conn.entries[0]
                user_dn = str(entry.entry_dn)
                member_of = {g.lower() for g in _attr_list(entry, "memberOf")}

                mappings = list(
                    self.db.scalars(
                        select(AdGroupRoleMapping).where(
                            AdGroupRoleMapping.ad_domain_id == domain.id
                        )
                    )
                )
                for m in mappings:
                    if self._is_member_of_group(conn, domain, user_dn, member_of, m.group_dn):
                        matched_mappings.append(m)

                if domain.allowed_access_group_dn:
                    in_allowed_group = bool(matched_mappings) or self._is_member_of_group(
                        conn, domain, user_dn, member_of, domain.allowed_access_group_dn
                    )
            finally:
                conn.unbind()

            if domain.allowed_access_group_dn and not in_allowed_group:
                grp_label = domain.allowed_access_group_name or domain.allowed_access_group_dn
                raise AdAccessDeniedError(
                    f"Acceso restringido: tu cuenta ({clean_upn}) no pertenece al grupo de seguridad autorizado "
                    f"({grp_label}) para acceder al catálogo o crear tickets."
                )

            resolved_upn = (_attr_str(entry, "userPrincipalName") or clean_upn).strip().lower()
            user = self.db.scalar(
                select(User).where(
                    or_(User.upn == clean_upn, User.upn == resolved_upn, User.email == clean_email)
                )
            )
            if user is None:
                user = User(
                    username=_attr_str(entry, "sAMAccountName") or clean_upn.split("@")[0],
                    upn=clean_upn,
                    email=_attr_str(entry, "mail") or clean_email,
                    display_name=_attr_str(entry, "displayName") or display_name or clean_upn,
                    distinguished_name=user_dn,
                    auth_source="sso",
                )
                self.db.add(user)
            user.email = _attr_str(entry, "mail") or user.email or clean_email
            user.display_name = _attr_str(entry, "displayName") or display_name or user.display_name
            user.department = _attr_str(entry, "department") or user.department
            user.location = _attr_str(entry, "physicalDeliveryOfficeName") or user.location
            user.ip_phone = (
                _attr_str(entry, "ipPhone")
                or _attr_str(entry, "telephoneNumber")
                or user.ip_phone
            )
            user.distinguished_name = user_dn
            mgr_dn = _attr_str(entry, "manager")
            if mgr_dn:
                user.manager_dn = mgr_dn
                mgr_user = self.db.scalar(select(User).where(User.distinguished_name == mgr_dn))
                if mgr_user is not None:
                    user.manager_user_id = mgr_user.id
            user.last_login_at = datetime.now(timezone.utc)
            self.db.flush()

            if in_allowed_group and "end_user" in sys_roles:
                rbac.assign_user_role(
                    user_id=user.id,
                    role_id=sys_roles["end_user"].id,
                    catalog_id=None,
                    assigned_via="sso_ad_sync",
                )
            for m in matched_mappings:
                try:
                    rbac.assign_user_role(
                        user_id=user.id,
                        role_id=m.role_id,
                        catalog_id=m.catalog_id,
                        assigned_via="ad_group",
                    )
                except TechnicianLimitReachedError:
                    pass
            return user

        # If an active AD domain enforces an access group and user wasn't found in AD, deny access
        if ad_reachable_domain is not None and not ad_found and ad_reachable_domain.allowed_access_group_dn:
            grp_label = (
                ad_reachable_domain.allowed_access_group_name
                or ad_reachable_domain.allowed_access_group_dn
            )
            raise AdAccessDeniedError(
                f"Acceso restringido: tu cuenta ({clean_upn}) no se encontró en Active Directory "
                f"ni en el grupo autorizado ({grp_label})."
            )

        # Fallback when no AD domain is configured (pure Entra ID / local test environment)
        user = self.db.scalar(
            select(User).where(or_(User.upn == clean_upn, User.email == clean_email))
        )
        if user is None:
            user = User(
                username=clean_upn.split("@")[0],
                upn=clean_upn,
                email=clean_email,
                display_name=(display_name or clean_upn).strip(),
                auth_source="sso",
                is_active=True,
            )
            self.db.add(user)
            self.db.flush()
            if "end_user" in sys_roles:
                rbac.assign_user_role(
                    user_id=user.id,
                    role_id=sys_roles["end_user"].id,
                    catalog_id=None,
                    assigned_via="sso",
                )
        user.last_login_at = datetime.now(timezone.utc)
        self.db.flush()
        return user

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
            "telephoneNumber",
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
                user.ip_phone = _attr_str(entry, "ipPhone") or _attr_str(entry, "telephoneNumber")
                user.distinguished_name = user_dn
                user.manager_dn = _attr_str(entry, "manager")
                user.ad_attributes = extra_data
                self.db.flush()
                dn_to_user[user_dn.lower()] = user
                users_synced += 1

                # Security Group -> Role mapping + Portal Access Group gate
                member_of = {g.lower() for g in _attr_list(entry, "memberOf")}
                matched_any_staff_mapping = False
                for mapping in mappings:
                    if mapping.group_dn.lower() in member_of:
                        matched_any_staff_mapping = True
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

                # Grant end_user role (portal/catalog/ticket creation) only if allowed_access_group_dn is unset OR user is a member
                allowed_portal = True
                if domain.allowed_access_group_dn:
                    allowed_portal = matched_any_staff_mapping or (
                        domain.allowed_access_group_dn.lower() in member_of
                    )
                if allowed_portal:
                    rbac.assign_user_role(
                        user_id=user.id,
                        role_id=end_user_role.id,
                        catalog_id=None,
                        assigned_via="ad_sync",
                    )
                else:
                    # Revoke auto-synced end_user role if user is no longer in authorized access group
                    self.db.execute(
                        delete(UserCatalogRole).where(
                            UserCatalogRole.user_id == user.id,
                            UserCatalogRole.role_id == end_user_role.id,
                            UserCatalogRole.assigned_via == "ad_sync",
                        )
                    )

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

            # 2) Sync Computers (read-only: hostname, OS, location, managedBy -> user PC/IP enrichment)
            conn.search(
                domain.base_dn,
                "(objectClass=computer)",
                attributes=[
                    "cn",
                    "dNSHostName",
                    "operatingSystem",
                    "operatingSystemVersion",
                    "location",
                    "managedBy",
                    "description",
                ],
            )
            users_by_sam = {u.username.lower(): u for u in dn_to_user.values() if u.username}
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
                managed_by = _attr_str(entry, "managedBy")
                comp.managed_by_dn = managed_by

                # Best-effort read-only IP lookup if DNS hostname is present
                if comp.dns_hostname and not comp.ip_address:
                    try:
                        prev_to = socket.getdefaulttimeout()
                        socket.setdefaulttimeout(0.35)
                        try:
                            resolved_ip = socket.gethostbyname(comp.dns_hostname)
                            if resolved_ip and not resolved_ip.startswith("127."):
                                comp.ip_address = resolved_ip
                        finally:
                            socket.setdefaulttimeout(prev_to)
                    except OSError:
                        pass

                owner: User | None = None
                if managed_by and managed_by.lower() in dn_to_user:
                    owner = dn_to_user[managed_by.lower()]
                else:
                    desc = (_attr_str(entry, "description") or "").strip().lower()
                    if desc and desc in users_by_sam:
                        owner = users_by_sam[desc]
                if owner is not None:
                    comp.owner_user_id = owner.id
                    if not owner.device_name:
                        owner.device_name = comp.cn
                    if comp.ip_address and not owner.device_ip:
                        owner.device_ip = comp.ip_address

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

    def search_security_groups(
        self, domain: AdDomain, *, query: str = "", limit: int = 30
    ) -> list[dict[str, Any]]:
        """Read-only LDAP search of AD security groups matching query."""
        conn = self.connection_factory(domain, None, None)
        term = escape_filter_chars(query.strip())
        ldap_filter = (
            f"(&(objectClass=group)(|(cn=*{term}*)(sAMAccountName=*{term}*)))"
            if term
            else "(objectClass=group)"
        )
        results: list[dict[str, Any]] = []
        try:
            conn.search(
                domain.base_dn,
                ldap_filter,
                search_scope=SUBTREE,
                attributes=["cn", "description", "sAMAccountName"],
                size_limit=max(1, min(limit, 100)),
            )
            for entry in conn.entries:
                cn = _attr_str(entry, "cn") or _attr_str(entry, "sAMAccountName") or ""
                if not cn:
                    continue
                results.append(
                    {
                        "dn": str(entry.entry_dn),
                        "cn": cn,
                        "description": _attr_str(entry, "description"),
                    }
                )
        finally:
            conn.unbind()
        results.sort(key=lambda g: g["cn"].lower())
        return results[:limit]

    def sync_support_group_members(
        self, domain: AdDomain, group: SupportGroup
    ) -> dict[str, Any]:
        """Read-only LDAP lookup of an AD security group's members -> syncs SupportGroupMember & agent roles."""
        if not group.ad_group_dn:
            raise ValueError("El grupo de soporte no tiene un Grupo de Seguridad AD vinculado.")

        conn = self.connection_factory(domain, None, None)
        rbac = RbacService(self.db)
        roles = {r.code: r for r in rbac.seed_system_roles()}
        tech_role = roles["technician"]
        escaped_group_dn = escape_filter_chars(group.ad_group_dn)
        user_attrs = [
            "sAMAccountName",
            "userPrincipalName",
            "mail",
            "displayName",
            "department",
            "physicalDeliveryOfficeName",
            "ipPhone",
            "telephoneNumber",
            "manager",
        ]

        synced_users: list[User] = []
        warnings: list[str] = []
        try:
            conn.search(
                domain.base_dn,
                f"(&(objectClass=user)(memberOf={escaped_group_dn}))",
                search_scope=SUBTREE,
                attributes=user_attrs,
            )
            for entry in conn.entries:
                upn = (_attr_str(entry, "userPrincipalName") or _attr_str(entry, "mail") or "").lower()
                if not upn:
                    sam = _attr_str(entry, "sAMAccountName")
                    if sam:
                        upn = f"{sam}@{domain.domain_name}".lower()
                    else:
                        continue
                user_dn = str(entry.entry_dn)
                user = self.db.scalar(select(User).where(User.upn == upn))
                if user is None:
                    user = User(
                        username=_attr_str(entry, "sAMAccountName") or upn.split("@")[0],
                        upn=upn,
                        display_name=_attr_str(entry, "displayName") or upn,
                        auth_source="ldap",
                    )
                    self.db.add(user)
                user.email = _attr_str(entry, "mail") or user.email or upn
                user.display_name = _attr_str(entry, "displayName") or user.display_name
                user.department = _attr_str(entry, "department") or user.department
                user.location = _attr_str(entry, "physicalDeliveryOfficeName") or user.location
                user.ip_phone = (
                    _attr_str(entry, "ipPhone")
                    or _attr_str(entry, "telephoneNumber")
                    or user.ip_phone
                )
                user.distinguished_name = user_dn
                user.manager_dn = _attr_str(entry, "manager") or user.manager_dn
                self.db.flush()
                synced_users.append(user)

                # Ensure member has an authorized support role in this catalog
                has_support_role = self.db.scalar(
                    select(UserCatalogRole)
                    .join(Role, Role.id == UserCatalogRole.role_id)
                    .where(
                        UserCatalogRole.user_id == user.id,
                        or_(
                            Role.is_technician_role.is_(True),
                            Role.code.in_(("admin_global", "supervisor", "technician")),
                        ),
                        or_(
                            UserCatalogRole.catalog_id == group.catalog_id,
                            UserCatalogRole.catalog_id.is_(None),
                        ),
                    )
                )
                if has_support_role is None:
                    try:
                        rbac.assign_user_role(
                            user_id=user.id,
                            role_id=tech_role.id,
                            catalog_id=group.catalog_id,
                            assigned_via="ad_group",
                        )
                    except TechnicianLimitReachedError as exc:
                        warnings.append(f"{upn}: {exc}")
        finally:
            conn.unbind()

        # Replace group membership with synced AD security group members
        self.db.execute(delete(SupportGroupMember).where(SupportGroupMember.group_id == group.id))
        seen_ids: set[Any] = set()
        for u in synced_users:
            if u.id not in seen_ids:
                seen_ids.add(u.id)
                self.db.add(SupportGroupMember(group_id=group.id, user_id=u.id, is_lead=False))
        self.db.flush()

        return {
            "group_id": str(group.id),
            "group_name": group.name,
            "ad_group_dn": group.ad_group_dn,
            "ad_group_name": group.ad_group_name,
            "synced_count": len(seen_ids),
            "warnings": warnings,
            "members": [
                {
                    "user_id": str(u.id),
                    "upn": u.upn,
                    "display_name": u.display_name,
                    "email": u.email,
                    "department": u.department,
                }
                for u in synced_users
            ],
        }
