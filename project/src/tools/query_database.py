"""Generic database query tool for natural language queries.

Uses the SQLExecutor (built by another agent) for safe, read-only
SQL execution against the FMS database.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from src.tools.date_utils import parse_natural_date

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Table suggestion map -- maps common query intents to tables
# ---------------------------------------------------------------------------

TABLE_HINT_MAP = {
    "ticket": "tickets",
    "maintenance": "tickets",
    "work order": "tickets",
    "repair": "tickets",
    "staff": "employees",
    "employee": "employees",
    "worker": "employees",
    "vendor": "vendors",
    "contractor": "vendors",
    "supplier": "vendors",
    "property": "properties",
    "building": "properties",
    "asset": "assets",
    "equipment": "assets",
    "ppm": "ppm_schedules",
    "preventive": "ppm_schedules",
    "inspection": "inspections",
    "checklist": "checklists",
    "sop": "sops",
    "energy": "energy_consumption",
    "utility": "energy_consumption",
    "invoice": "invoices",
    "payment": "payments",
    "lease": "leases",
    "tenant": "tenants",
    "visitor": "visitors",
    "incident": "incidents",
}

# ---------------------------------------------------------------------------
# Public tool function
# ---------------------------------------------------------------------------

async def query_database(
    query_description: str,
    sql_executor: Any,
    user_context: Any = None,
    table_hint: Optional[str] = None,
    filters: Optional[Dict[str, Any]] = None,
    date_range: Optional[Dict[str, str]] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Generic tool to query the FMS database.

    Args:
        query_description: Natural language description of what to query.
        sql_executor: SQLExecutor instance for safe query execution.
        user_context: Current user context for property filtering.
        table_hint: Suggested table name (optional).
        filters: Column-value filters as dict.
        date_range: {"start_date", "end_date"} in ISO format.
        limit: Max results (default 50, max 200).

    Returns:
        {"success": bool, "data": [...], "count": int, "sql": str}
    """
    # Clamp limit
    limit = max(1, min(limit, 200))

    # Resolve table hint
    resolved_table = _resolve_table(table_hint, query_description)

    # Build the SQL query
    sql, params = _build_query(
        description=query_description,
        table=resolved_table,
        filters=filters or {},
        date_range=date_range,
        limit=limit,
        user_context=user_context,
    )

    try:
        logger.info("Executing query: %s | params: %s", sql, params)
        rows = await sql_executor.execute(sql, params)

        return {
            "success": True,
            "data": rows,
            "count": len(rows),
            "sql": sql,
            "table": resolved_table,
        }
    except Exception as exc:
        logger.error("Query failed: %s | error: %s", sql, exc)
        return {
            "success": False,
            "error": str(exc),
            "sql": sql,
            "data": [],
            "count": 0,
        }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _resolve_table(table_hint: Optional[str], description: str) -> Optional[str]:
    """Resolve table hint to a known table name."""
    if table_hint:
        hint_lower = table_hint.lower().strip()
        # Direct match
        if hint_lower in TABLE_HINT_MAP.values():
            return hint_lower
        # Mapped hint
        return TABLE_HINT_MAP.get(hint_lower, hint_lower)

    # Try to infer from description
    desc_lower = description.lower()
    for keyword, table in TABLE_HINT_MAP.items():
        if keyword in desc_lower:
            return table
    return None


def _build_query(
    description: str,
    table: Optional[str],
    filters: Dict[str, Any],
    date_range: Optional[Dict[str, str]],
    limit: int,
    user_context: Any,
) -> tuple:
    """Build a safe parameterized SELECT query.

    Returns (sql_string, params_list).
    """
    # Default to a generic search if no table identified
    if not table:
        table = "tickets"  # Most common query target

    # Base query
    sql = f"SELECT * FROM {table}"
    conditions: List[str] = []
    params: List[Any] = []

    # Apply user context property filter (security)
    if user_context and hasattr(user_context, "allowed_property_ids"):
        prop_ids = user_context.allowed_property_ids
        if prop_ids:
            placeholders = ", ".join(f"${i+1}" for i in range(len(prop_ids)))
            conditions.append(f"property_id IN ({placeholders})")
            params.extend(prop_ids)

    # Apply explicit filters
    param_idx = len(params) + 1
    for col, val in filters.items():
        if val is None:
            continue
        # Skip property_id filter if already applied via context
        if col == "property_id" and user_context and hasattr(user_context, "is_admin"):
            if user_context.is_admin() or user_context.is_manager():
                # Admin/manager can filter to specific property
                pass
            elif hasattr(user_context, "allowed_property_ids"):
                continue  # Already filtered
        conditions.append(f"{col} = ${param_idx}")
        params.append(val)
        param_idx += 1

    # Apply date range
    if date_range:
        start = date_range.get("start_date")
        end = date_range.get("end_date")
        date_col = _infer_date_column(table)
        if start and end and date_col:
            conditions.append(f"{date_col} BETWEEN ${param_idx} AND ${param_idx+1}")
            params.extend([start, end])
            param_idx += 2

    # WHERE clause
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)

    # ORDER BY -- prefer created_at desc
    order_col = _infer_date_column(table) or "created_at"
    sql += f" ORDER BY {order_col} DESC"

    # LIMIT
    sql += f" LIMIT ${param_idx}"
    params.append(limit)

    return sql, params


def _infer_date_column(table: str) -> Optional[str]:
    """Infer the date column name for a given table."""
    col_map = {
        "tickets": "created_at",
        "ppm_schedules": "scheduled_date",
        "inspections": "inspection_date",
        "energy_consumption": "reading_date",
        "invoices": "invoice_date",
        "payments": "payment_date",
        "incidents": "incident_date",
        "visitors": "visit_date",
        "assets": "created_at",
        "employees": "created_at",
        "vendors": "created_at",
        "properties": "created_at",
        "leases": "lease_start_date",
    }
    return col_map.get(table)
