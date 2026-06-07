"""Query energy consumption and utility data."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Meter type normalization
METER_TYPE_MAP = {
    "electricity": ["electricity", "electric", "power", "kwh", "energy"],
    "water": ["water", "h2o", "consumption"],
    "gas": ["gas", "natural_gas", "ng"],
    "solar": ["solar", "pv", "photovoltaic"],
    "diesel": ["diesel", "generator"],
}

# Granularity to SQL date truncation
GRANULARITY_TRUNC = {
    "hourly": "hour",
    "daily": "day",
    "monthly": "month",
}


async def query_energy(
    sql_executor: Any,
    user_context: Any = None,
    property_id: Optional[str] = None,
    date_range: Optional[Dict[str, str]] = None,
    granularity: str = "daily",
    meter_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Query energy consumption and utility data.

    Args:
        sql_executor: SQLExecutor instance.
        user_context: Current user context for property filtering.
        property_id: Property UUID.
        date_range: {"start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD"}.
        granularity: "hourly", "daily", or "monthly".
        meter_type: Filter by meter type (electricity, water, gas).

    Returns:
        {"success": bool, "readings": [...], "count": int, "totals": {...}}
    """
    # Normalize granularity
    granularity = granularity.lower().strip()
    if granularity not in GRANULARITY_TRUNC:
        granularity = "daily"

    trunc_unit = GRANULARITY_TRUNC[granularity]

    conditions: List[str] = []
    params: List[Any] = []

    # Build aggregation query
    sql = f"""
        SELECT
            DATE_TRUNC('{trunc_unit}', ec.reading_date) as period,
            ec.property_id,
            p.name as property_name,
            ec.meter_id,
            ec.meter_type,
            SUM(ec.consumption_value) as total_consumption,
            SUM(ec.cost) as total_cost,
            AVG(ec.consumption_value) as avg_consumption,
            MIN(ec.reading_date) as first_reading,
            MAX(ec.reading_date) as last_reading,
            COUNT(*) as reading_count
        FROM energy_consumption ec
        LEFT JOIN properties p ON ec.property_id = p.id
    """

    # User context property filter
    if user_context and hasattr(user_context, "allowed_property_ids"):
        prop_ids = user_context.allowed_property_ids
        if prop_ids:
            placeholders = ", ".join(f"${i+1}" for i in range(len(prop_ids)))
            conditions.append(f"ec.property_id IN ({placeholders})")
            params.extend(prop_ids)

    # Explicit property filter
    if property_id:
        param_idx = len(params) + 1
        conditions.append(f"ec.property_id = ${param_idx}")
        params.append(property_id)

    # Meter type filter
    if meter_type:
        mt_lower = meter_type.lower().strip()
        matched = [mt_lower]
        for canonical, synonyms in METER_TYPE_MAP.items():
            if mt_lower in synonyms:
                matched = synonyms
                break
        param_idx = len(params) + 1
        placeholders = ", ".join(f"${param_idx + i}" for i in range(len(matched)))
        conditions.append(f"ec.meter_type ILIKE ANY(ARRAY[{placeholders}])")
        params.extend(matched)

    # Date range filter
    if date_range:
        start = date_range.get("start_date")
        end = date_range.get("end_date")
        if start and end:
            param_idx = len(params) + 1
            conditions.append(f"ec.reading_date BETWEEN ${param_idx} AND ${param_idx+1}")
            params.extend([start, end])

    # Build final SQL
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)

    sql += f"""
        GROUP BY DATE_TRUNC('{trunc_unit}', ec.reading_date), ec.property_id, p.name,
                 ec.meter_id, ec.meter_type
        ORDER BY period DESC, ec.property_id, ec.meter_type
    """

    try:
        logger.info("Querying energy: property=%s granularity=%s meter=%s", property_id, granularity, meter_type)
        rows = await sql_executor.execute(sql, params)

        readings = [_format_energy_row(r) for r in (rows or [])]

        # Calculate totals
        totals = {
            "total_consumption": sum(r.get("total_consumption", 0) or 0 for r in readings),
            "total_cost": sum(r.get("total_cost", 0) or 0 for r in readings),
            "avg_daily_consumption": (
                sum(r.get("avg_consumption", 0) or 0 for r in readings) / len(readings)
                if readings else 0
            ),
        }

        return {
            "success": True,
            "readings": readings,
            "count": len(readings),
            "totals": totals,
            "granularity": granularity,
        }
    except Exception as exc:
        logger.error("query_energy failed: %s", exc)
        return {
            "success": False,
            "readings": [],
            "count": 0,
            "totals": {},
            "granularity": granularity,
            "error": str(exc),
        }


def _format_energy_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize an energy row for API response."""
    return {
        "period": row.get("period"),
        "property_id": row.get("property_id"),
        "property_name": row.get("property_name"),
        "meter_id": row.get("meter_id"),
        "meter_type": row.get("meter_type"),
        "total_consumption": row.get("total_consumption"),
        "total_cost": row.get("total_cost"),
        "avg_consumption": row.get("avg_consumption"),
        "first_reading": row.get("first_reading"),
        "last_reading": row.get("last_reading"),
        "reading_count": row.get("reading_count"),
    }
