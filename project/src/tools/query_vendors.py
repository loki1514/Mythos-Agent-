"""Query vendor/contractor information."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Service type synonyms
SERVICE_SYNONYMS = {
    "plumbing": ["plumbing", "plumber", "water", "drainage"],
    "electrical": ["electrical", "electrician", "power", "wiring"],
    "hvac": ["hvac", "air conditioning", "heating", "ventilation", "ac"],
    "cleaning": ["cleaning", "cleaner", "housekeeping", "janitorial"],
    "security": ["security", "guard", "surveillance", "cctv"],
    "landscaping": ["landscaping", "gardening", "grounds"],
    "pest_control": ["pest_control", "pest", "exterminator"],
    "fire_safety": ["fire_safety", "fire", "sprinkler", "alarm"],
    "general": ["general", "handyman", "maintenance"],
    "elevator": ["elevator", "lift"],
}


async def query_vendors(
    sql_executor: Any,
    user_context: Any = None,
    service_type: Optional[str] = None,
    property_id: Optional[str] = None,
    status: str = "active",
) -> Dict[str, Any]:
    """Query vendor and contractor information.

    Args:
        sql_executor: SQLExecutor instance.
        user_context: Current user context for property filtering.
        service_type: Filter by service (plumbing, electrical, HVAC, etc.).
        property_id: Filter vendors associated with a property.
        status: "active", "inactive", or "all".

    Returns:
        {"success": bool, "vendors": [...], "count": int}
    """
    conditions: List[str] = []
    params: List[Any] = []

    sql = """
        SELECT DISTINCT
            v.id,
            v.company_name,
            v.contact_name,
            v.email,
            v.phone,
            v.service_type,
            v.specialties,
            v.status,
            v.rating,
            v.contract_start_date,
            v.contract_end_date,
            array_agg(DISTINCT vp.property_id) as property_ids
        FROM vendors v
        LEFT JOIN vendor_properties vp ON v.id = vp.vendor_id
    """

    # User context property filter
    if user_context and hasattr(user_context, "allowed_property_ids"):
        prop_ids = user_context.allowed_property_ids
        if prop_ids:
            placeholders = ", ".join(f"${i+1}" for i in range(len(prop_ids)))
            conditions.append(f"vp.property_id IN ({placeholders})")
            params.extend(prop_ids)

    # Explicit property filter
    if property_id:
        param_idx = len(params) + 1
        conditions.append(f"vp.property_id = ${param_idx}")
        params.append(property_id)

    # Service type filter with synonyms
    if service_type:
        svc_lower = service_type.lower().strip()
        matched = [svc_lower]
        for canonical, synonyms in SERVICE_SYNONYMS.items():
            if svc_lower in synonyms:
                matched = synonyms
                break
        param_idx = len(params) + 1
        # Use ILIKE with ANY on the service_type column
        placeholders = ", ".join(f"${param_idx + i}" for i in range(len(matched)))
        conditions.append(f"v.service_type ILIKE ANY(ARRAY[{placeholders}])")
        params.extend(matched)

    # Status filter
    if status and status.lower() != "all":
        param_idx = len(params) + 1
        conditions.append(f"v.status = ${param_idx}")
        params.append(status.lower())

    # Build final SQL
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)

    sql += """
        GROUP BY v.id, v.company_name, v.contact_name, v.email, v.phone,
                 v.service_type, v.specialties, v.status, v.rating,
                 v.contract_start_date, v.contract_end_date
        ORDER BY v.rating DESC NULLS LAST, v.company_name
    """

    try:
        logger.info("Querying vendors: service=%s property=%s status=%s", service_type, property_id, status)
        rows = await sql_executor.execute(sql, params)

        vendors = [_format_vendor_row(r) for r in (rows or [])]
        return {
            "success": True,
            "vendors": vendors,
            "count": len(vendors),
        }
    except Exception as exc:
        logger.error("query_vendors failed: %s", exc)
        return {
            "success": False,
            "vendors": [],
            "count": 0,
            "error": str(exc),
        }


def _format_vendor_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a vendor row for API response."""
    return {
        "id": row.get("id"),
        "company_name": row.get("company_name"),
        "contact_name": row.get("contact_name"),
        "email": row.get("email"),
        "phone": row.get("phone"),
        "service_type": row.get("service_type"),
        "specialties": row.get("specialties", []),
        "status": row.get("status"),
        "rating": row.get("rating"),
        "contract_dates": {
            "start": row.get("contract_start_date"),
            "end": row.get("contract_end_date"),
        },
        "property_ids": [p for p in (row.get("property_ids") or []) if p],
    }
