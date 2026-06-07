"""Query maintenance staff, their skills, and availability."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Skill synonyms
SKILL_SYNONYMS = {
    "plumber": ["plumber", "plumbing"],
    "electrician": ["electrician", "electrical"],
    "hvac": ["hvac", "air conditioning", "ac technician", "heating"],
    "cleaner": ["cleaner", "cleaning", "housekeeping"],
    "carpenter": ["carpenter", "carpentry", "woodwork"],
    "painter": ["painter", "painting"],
    "gardener": ["gardener", "gardening", "landscaping"],
    "security": ["security", "guard"],
    "general": ["general", "handyman", "maintenance"],
}


async def query_staff(
    sql_executor: Any,
    user_context: Any = None,
    skill: Optional[str] = None,
    property_id: Optional[str] = None,
    date: Optional[str] = None,
    availability: str = "available",
) -> Dict[str, Any]:
    """Query maintenance staff by skill, property assignment, or availability.

    Args:
        sql_executor: SQLExecutor instance.
        user_context: Current user context for property filtering.
        skill: e.g., "plumber", "electrician", "HVAC", "cleaner".
        property_id: Filter by assigned property.
        date: Check availability on specific date (ISO YYYY-MM-DD).
        availability: "available", "busy", or "all".

    Returns:
        {"success": bool, "staff": [...], "count": int}
    """
    conditions: List[str] = []
    params: List[Any] = []

    # Base query joining employees with their skills
    sql = """
        SELECT DISTINCT
            e.id,
            e.first_name,
            e.last_name,
            e.email,
            e.phone,
            e.status,
            e.role,
            array_agg(DISTINCT es.skill_name) as skills,
            array_agg(DISTINCT sp.property_id) as assigned_properties
        FROM employees e
        LEFT JOIN employee_skills es ON e.id = es.employee_id
        LEFT JOIN staff_properties sp ON e.id = sp.staff_id
    """

    # User context property filter
    if user_context and hasattr(user_context, "allowed_property_ids"):
        prop_ids = user_context.allowed_property_ids
        if prop_ids:
            placeholders = ", ".join(f"${i+1}" for i in range(len(prop_ids)))
            conditions.append(f"sp.property_id IN ({placeholders})")
            params.extend(prop_ids)

    # Property filter (explicit)
    if property_id:
        param_idx = len(params) + 1
        conditions.append(f"sp.property_id = ${param_idx}")
        params.append(property_id)

    # Skill filter (with synonym expansion)
    if skill:
        skill_lower = skill.lower().strip()
        matched_skills = [skill_lower]
        for canonical, synonyms in SKILL_SYNONYMS.items():
            if skill_lower in synonyms:
                matched_skills = synonyms
                break
        param_idx = len(params) + 1
        placeholders = ", ".join(f"${param_idx + i}" for i in range(len(matched_skills)))
        conditions.append(f"es.skill_name ILIKE ANY(ARRAY[{placeholders}])")
        params.extend(matched_skills)

    # Availability filter
    if availability == "available":
        conditions.append("e.status = 'active'")
        if date:
            # Exclude staff with assignments on the given date
            param_idx = len(params) + 1
            conditions.append(
                f"e.id NOT IN ("
                f"  SELECT assigned_to FROM tickets "
                f"  WHERE DATE(created_at) = ${param_idx} AND assigned_to IS NOT NULL"
                f")"
            )
            params.append(date)
    elif availability == "busy":
        if date:
            param_idx = len(params) + 1
            conditions.append(
                f"e.id IN ("
                f"  SELECT assigned_to FROM tickets "
                f"  WHERE DATE(created_at) = ${param_idx} AND assigned_to IS NOT NULL"
                f")"
            )
            params.append(date)

    # Assemble WHERE
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)

    # Group and order
    sql += """
        GROUP BY e.id, e.first_name, e.last_name, e.email, e.phone, e.status, e.role
        ORDER BY e.first_name, e.last_name
    """

    try:
        logger.info("Querying staff: skill=%s property=%s availability=%s", skill, property_id, availability)
        rows = await sql_executor.execute(sql, params)

        staff_list = [_format_staff_row(r) for r in (rows or [])]
        return {
            "success": True,
            "staff": staff_list,
            "count": len(staff_list),
        }
    except Exception as exc:
        logger.error("query_staff failed: %s", exc)
        return {
            "success": False,
            "staff": [],
            "count": 0,
            "error": str(exc),
        }


def _format_staff_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a staff row for API response."""
    return {
        "id": row.get("id"),
        "name": f"{row.get('first_name', '')} {row.get('last_name', '')}".strip(),
        "email": row.get("email"),
        "phone": row.get("phone"),
        "status": row.get("status"),
        "role": row.get("role"),
        "skills": [s for s in (row.get("skills") or []) if s],
        "assigned_properties": [p for p in (row.get("assigned_properties") or []) if p],
    }
