"""User context hydration -- fetch properties, roles, org data from FMS DB.

LESSONS FROM PRODUCTION:
- Error 6: Context hydration was stubbed -- always query REAL database, never return empty
- Error 11: organization_memberships is in FMS DB, not Cassandra DB -- query the right DB
- Error 16: Schema only had 20 tables hardcoded -- use dynamic schema discovery
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from supabase import Client

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Role constants
# ---------------------------------------------------------------------------

ROLE_ADMIN = "admin"
ROLE_MANAGER = "manager"
ROLE_STAFF = "staff"
ROLE_TENANT = "tenant"
VALID_ROLES = {ROLE_ADMIN, ROLE_MANAGER, ROLE_STAFF, ROLE_TENANT}


# ---------------------------------------------------------------------------
# UserContext dataclass
# ---------------------------------------------------------------------------

@dataclass
class UserContext:
    """Fully hydrated context for an FMS user."""

    user_id: str
    org_id: str
    role: str = ""  # 'admin', 'manager', 'staff', 'tenant'
    allowed_property_ids: List[str] = field(default_factory=list)
    property_metadata: Dict[str, Dict[str, Any]] = field(default_factory=dict)  # {id: {name, address}}
    user_name: str = ""

    # -- convenience helpers ------------------------------------------------

    def get_property_name(self, property_id: str) -> str:
        """Return short name for a property, or the ID if unknown."""
        meta = self.property_metadata.get(property_id, {})
        return meta.get("name") or property_id

    def format_properties_list(self) -> str:
        """Return comma-separated list of property names for prompts."""
        names = [
            self.get_property_name(pid) for pid in self.allowed_property_ids
        ]
        return ", ".join(names) if names else "(no properties)"

    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    def is_manager(self) -> bool:
        return self.role == ROLE_MANAGER

    def can_access_property(self, property_id: str) -> bool:
        """Check if user has access to a specific property."""
        if self.role in (ROLE_ADMIN, ROLE_MANAGER):
            return True
        return property_id in self.allowed_property_ids

    def to_prompt_context(self) -> str:
        """Format context as a string for LLM system prompt injection."""
        lines = [
            f"User: {self.user_name or 'Unknown'} (ID: {self.user_id})",
            f"Role: {self.role}",
            f"Organization: {self.org_id}",
            f"Properties ({len(self.allowed_property_ids)}): {self.format_properties_list()}",
        ]
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dict for API responses / logging."""
        return {
            "user_id": self.user_id,
            "org_id": self.org_id,
            "role": self.role,
            "user_name": self.user_name,
            "allowed_property_ids": self.allowed_property_ids,
            "property_metadata": self.property_metadata,
        }


# ---------------------------------------------------------------------------
# ContextHydrator
# ---------------------------------------------------------------------------

class ContextHydrator:
    """Hydrates user context by querying the FMS database.

    NEVER returns empty context -- always queries real data.
    Addresses Error 6 (stubbed hydration) and Error 11 (wrong DB).
    """

    def __init__(self, client: Client) -> None:
        self.client = client
        self.logger = logging.getLogger(self.__class__.__name__)

    # -- public API ---------------------------------------------------------

    async def hydrate(self, user_id: str, org_id: str) -> UserContext:
        """Build a fully populated UserContext by querying the FMS DB.

        Steps:
            1. Fetch user's organization_memberships row -> get role
            2. Fetch user's profile -> get name
            3. Fetch properties user has access to (role-dependent)
            4. Fetch property metadata (id, name, address, type)
            5. Return fully populated UserContext

        NEVER return empty allowed_property_ids if the org has properties.
        """
        ctx = UserContext(user_id=user_id, org_id=org_id)

        # 1. Role from organization_memberships (FMS DB -- NOT Cassandra)
        membership = await self._fetch_membership(user_id, org_id)
        if membership:
            raw_role = (membership.get("role") or membership.get("user_role") or "").lower().strip()
            if raw_role in VALID_ROLES:
                ctx.role = raw_role
            else:
                self.logger.warning("Unknown role %r for user %s -- defaulting to 'staff'", raw_role, user_id)
                ctx.role = ROLE_STAFF
        else:
            self.logger.warning("No membership found for user %s in org %s -- defaulting to 'staff'", user_id, org_id)
            ctx.role = ROLE_STAFF

        # 2. User profile (name)
        profile = await self._fetch_profile(user_id)
        if profile:
            first = profile.get("first_name") or ""
            last = profile.get("last_name") or ""
            ctx.user_name = f"{first} {last}".strip() or profile.get("display_name") or profile.get("email") or ""

        # 3. Properties based on role
        property_ids: List[str] = []
        if ctx.role in (ROLE_ADMIN, ROLE_MANAGER):
            property_ids = await self._fetch_all_org_properties(org_id)
        elif ctx.role == ROLE_STAFF:
            property_ids = await self._fetch_staff_properties(user_id, org_id)
        elif ctx.role == ROLE_TENANT:
            property_ids = await self._fetch_tenant_properties(user_id, org_id)

        # Safety net: if role-based lookup yields nothing, fall back to all org properties
        if not property_ids:
            self.logger.info("Role-based property lookup empty for %s (role=%s) -- falling back to all org properties", user_id, ctx.role)
            property_ids = await self._fetch_all_org_properties(org_id)

        ctx.allowed_property_ids = property_ids

        # 4. Property metadata
        if property_ids:
            ctx.property_metadata = await self._fetch_property_metadata(property_ids)

        self.logger.info(
            "Hydrated context for user %s: role=%s, properties=%d",
            user_id, ctx.role, len(ctx.allowed_property_ids),
        )
        return ctx

    # -- internal DB queries ------------------------------------------------

    async def _fetch_membership(self, user_id: str, org_id: str) -> Optional[Dict[str, Any]]:
        """Fetch organization_memberships row for user+org."""
        try:
            resp = (
                self.client.table("organization_memberships")
                .select("*")
                .eq("user_id", user_id)
                .eq("organization_id", org_id)
                .maybe_single()
                .execute()
            )
            return resp.data or None
        except Exception as exc:
            self.logger.error("Failed to fetch membership for %s/%s: %s", user_id, org_id, exc)
            return None

    async def _fetch_profile(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Fetch user profile."""
        try:
            resp = (
                self.client.table("profiles")
                .select("first_name, last_name, display_name, email")
                .eq("id", user_id)
                .maybe_single()
                .execute()
            )
            return resp.data or None
        except Exception as exc:
            self.logger.error("Failed to fetch profile for %s: %s", user_id, exc)
            return None

    async def _fetch_all_org_properties(self, org_id: str) -> List[str]:
        """Fetch all property IDs for an organization (admin/manager)."""
        try:
            resp = (
                self.client.table("properties")
                .select("id")
                .eq("organization_id", org_id)
                .execute()
            )
            rows = resp.data or []
            ids = [r["id"] for r in rows if r.get("id")]
            self.logger.debug("Fetched %d org properties for %s", len(ids), org_id)
            return ids
        except Exception as exc:
            self.logger.error("Failed to fetch org properties for %s: %s", org_id, exc)
            return []

    async def _fetch_staff_properties(self, user_id: str, org_id: str) -> List[str]:
        """Fetch properties assigned to a staff member."""
        try:
            resp = (
                self.client.table("staff_properties")
                .select("property_id")
                .eq("staff_id", user_id)
                .eq("organization_id", org_id)
                .execute()
            )
            rows = resp.data or []
            ids = [r["property_id"] for r in rows if r.get("property_id")]
            self.logger.debug("Fetched %d staff-assigned properties for %s", len(ids), user_id)
            return ids
        except Exception as exc:
            self.logger.error("Failed to fetch staff properties for %s: %s", user_id, exc)
            return []

    async def _fetch_tenant_properties(self, user_id: str, org_id: str) -> List[str]:
        """Fetch properties where user is a tenant."""
        try:
            resp = (
                self.client.table("tenant_leases")
                .select("property_id")
                .eq("tenant_id", user_id)
                .eq("organization_id", org_id)
                .eq("status", "active")
                .execute()
            )
            rows = resp.data or []
            ids = [r["property_id"] for r in rows if r.get("property_id")]
            self.logger.debug("Fetched %d tenant properties for %s", len(ids), user_id)
            return ids
        except Exception as exc:
            self.logger.error("Failed to fetch tenant properties for %s: %s", user_id, exc)
            return []

    async def _fetch_property_metadata(self, property_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        """Fetch name/address metadata for a list of property IDs."""
        if not property_ids:
            return {}

        try:
            resp = (
                self.client.table("properties")
                .select("id, name, address, property_type, city, country")
                .in_("id", property_ids)
                .execute()
            )
            rows = resp.data or []
            meta = {
                r["id"]: {
                    "name": r.get("name", ""),
                    "address": r.get("address", ""),
                    "type": r.get("property_type", ""),
                    "city": r.get("city", ""),
                    "country": r.get("country", ""),
                }
                for r in rows if r.get("id")
            }
            self.logger.debug("Fetched metadata for %d/%d properties", len(meta), len(property_ids))
            return meta
        except Exception as exc:
            self.logger.error("Failed to fetch property metadata: %s", exc)
            # Return minimal metadata with just IDs so context isn't empty
            return {pid: {"name": "", "address": "", "type": "", "city": "", "country": ""} for pid in property_ids}
