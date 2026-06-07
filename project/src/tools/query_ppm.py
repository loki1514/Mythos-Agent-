"""Query Planned Preventive Maintenance schedules."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Asset type normalization
ASSET_TYPE_MAP = {
    "elevator": ["elevator", "lift"],
    "hvac": ["hvac", "air_conditioning", "ac", "heating", "ventilation"],
    "fire_safety": ["fire_safety", "fire_alarm", "sprinkler", "extinguisher"],
    "electrical": ["electrical", "generator", "ups", "panel"],
    "plumbing": ["plumbing", "pump", "water_tank", "sewage"],
    "security": ["security", "cctv", "access_control"],
    "cleaning": ["cleaning", "waste"],
    "landscaping": ["landscaping", "garden"],
}


async def query_ppm(
    sql_executor: Any,
    user_context: Any = None,
    property_id: Optional[str] = None,
    asset_type: Optional[str] = None,
    date_range: Optional[Dict[str, str]] = None,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    """Query Planned Preventive Maintenance schedules.

    Args:
        sql_executor: SQLExecutor instance.
        user_context: Current user context for property filtering.
        property_id: Filter by property UUID.
        asset_type: Filter by asset type (elevator, HVAC, fire_safety, etc.).
        date_range: {"start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD"}.
        status: "scheduled", "overdue", "completed", "in_progress", or "all".

    Returns:
        {"success": bool, "schedules": [...], "count": int, "overdue_count": int}
    """
    conditions: List[str] = ["1=1"]
    params: List[Any] = []

    sql = """
        SELECT
            ps.id,
            ps.property_id,
            ps.asset_id,
            ps.asset_type,
            ps.task_name,
            ps.task_description,
            ps.frequency,
            ps.frequency_unit,
            ps.scheduled_date,
            ps.due_date,
            ps.status,
            ps.assigned_to,
            ps.vendor_id,
            ps.priority,
            p.name as property_name,
            a.name as asset_name,
            a.location as asset_location
        FROM ppm_schedules ps
        LEFT JOIN properties p ON ps.property_id = p.id
        LEFT JOIN assets a ON ps.asset_id = a.id
    """

    # User context property filter
    if user_context and hasattr(user_context, "allowed_property_ids"):
        prop_ids = user_context.allowed_property_ids
        if prop_ids and not (hasattr(user_context, "is_admin") and user_context.is_admin()):
            placeholders = ", ".join(f"${i+1}" for i in range(len(prop_ids)))
            conditions.append(f"ps.property_id IN ({placeholders})")
            params.extend(prop_ids)

    # Explicit property filter
    if property_id:
        param_idx = len(params) + 1
        conditions.append(f"ps.property_id = ${param_idx}")
        params.append(property_id)

    # Asset type filter with synonym expansion
    if asset_type:
        asset_lower = asset_type.lower().strip()
        matched = [asset_lower]
        for canonical, synonyms in ASSET_TYPE_MAP.items():
            if asset_lower in synonyms:
                matched = synonyms
                break
        param_idx = len(params) + 1
        placeholders = ", ".join(f"${param_idx + i}" for i in range(len(matched)))
        conditions.append(f"ps.asset_type ILIKE ANY(ARRAY[{placeholders}])")
        params.extend(matched)

    # Date range filter
    if date_range:
        start = date_range.get("start_date")
        end = date_range.get("end_date")
        if start and end:
            param_idx = len(params) + 1
            conditions.append(f"ps.scheduled_date BETWEEN ${param_idx} AND ${param_idx+1}")
            params.extend([start, end])

    # Status filter
    if status and status.lower() != "all":
        param_idx = len(params) + 1
        conditions.append(f"ps.status = ${param_idx}")
        params.append(status.lower())

    # Build final SQL
    sql += " WHERE " + " AND ".join(conditions)
    sql += " ORDER BY ps.scheduled_date ASC, ps.priority DESC"

    try:
        logger.info("Querying PPM: property=%s asset=%s status=%s", property_id, asset_type, status)
        rows = await sql_executor.execute(sql, params)

        schedules = [_format_ppm_row(r) for r in (rows or [])]
        overdue_count = sum(1 for s in schedules if s.get("status") == "overdue")

        return {
            "success": True,
            "schedules": schedules,
            "count": len(schedules),
            "overdue_count": overdue_count,
        }
    except Exception as exc:
        logger.error("query_ppm failed: %s", exc)
        return {
            "success": False,
            "schedules": [],
            "count": 0,
            "overdue_count": 0,
            "error": str(exc),
        }


def _format_ppm_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a PPM row for API response."""
    return {
        "id": row.get("id"),
        "property_id": row.get("property_id"),
        "property_name": row.get("property_name"),
        "asset_id": row.get("asset_id"),
        "asset_name": row.get("asset_name"),
        "asset_location": row.get("asset_location"),
        "asset_type": row.get("asset_type"),
        "task_name": row.get("task_name"),
        "task_description": row.get("task_description"),
        "frequency": row.get("frequency"),
        "frequency_unit": row.get("frequency_unit"),
        "scheduled_date": row.get("scheduled_date"),
        "due_date": row.get("due_date"),
        "status": row.get("status"),
        "priority": row.get("priority"),
        "assigned_to": row.get("assigned_to"),
        "vendor_id": row.get("vendor_id"),
    }
