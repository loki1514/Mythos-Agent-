"""Ticket creation tool -- executes immediately, no confirmation dance.

LESSON FROM PRODUCTION:
- Error 15: Tool calling asked "Shall I proceed?" instead of executing --
  execute immediately when intent is clear.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Valid categories and priorities
VALID_CATEGORIES = {
    "plumbing", "electrical", "cleaning", "HVAC",
    "general", "pest_control", "landscaping", "safety", "other",
}
VALID_PRIORITIES = {"low", "medium", "high", "urgent"}

DEFAULT_STATUS = "open"


async def create_ticket(
    property_id: str,
    category: str,
    description: str,
    sql_executor: Any,
    user_context: Any = None,
    priority: str = "medium",
    location: Optional[str] = None,
    reported_by: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a maintenance ticket in the FMS system.

    IMPORTANT: Execute immediately when intent is clear.
    Do NOT ask "Shall I proceed?" -- the user said to create a ticket, so create it.

    Args:
        property_id: Property UUID.
        category: e.g., "plumbing", "electrical", "cleaning", "HVAC", "general".
        description: Detailed description of the issue.
        sql_executor: SQLExecutor instance for database operations.
        user_context: Current user context (for reporter ID, property validation).
        priority: "low", "medium", "high", "urgent".
        location: Specific location within property.
        reported_by: User ID who reported (falls back to user_context.user_id).

    Returns:
        {"success": bool, "ticket_id": str, "message": str}
    """
    # -- Validate property access -------------------------------------------
    if user_context and hasattr(user_context, "can_access_property"):
        if not user_context.can_access_property(property_id):
            return {
                "success": False,
                "ticket_id": "",
                "message": f"Access denied: you do not have access to property {property_id}.",
            }

    # -- Normalize and validate inputs --------------------------------------
    category_norm = category.lower().strip()
    if category_norm not in VALID_CATEGORIES:
        return {
            "success": False,
            "ticket_id": "",
            "message": f"Invalid category '{category}'. Valid: {sorted(VALID_CATEGORIES)}",
        }

    priority_norm = priority.lower().strip()
    if priority_norm not in VALID_PRIORITIES:
        priority_norm = "medium"

    reporter_id = reported_by or (user_context.user_id if user_context else None)

    # -- Build and execute INSERT -------------------------------------------
    ticket_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()

    sql = """
        INSERT INTO tickets (
            id, property_id, category, description, priority,
            status, location, reported_by, created_at, updated_at
        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
        RETURNING id, ticket_number, created_at
    """
    params = [
        ticket_id, property_id, category_norm, description, priority_norm,
        DEFAULT_STATUS, location, reporter_id, now, now,
    ]

    try:
        logger.info("Creating ticket for property %s [category=%s, priority=%s]", property_id, category_norm, priority_norm)
        rows = await sql_executor.execute(sql, params)

        if rows:
            row = rows[0]
            ticket_num = row.get("ticket_number", ticket_id[:8])
            return {
                "success": True,
                "ticket_id": ticket_id,
                "ticket_number": ticket_num,
                "message": f"Ticket #{ticket_num} created successfully.",
                "property_id": property_id,
                "category": category_norm,
                "priority": priority_norm,
                "status": DEFAULT_STATUS,
                "created_at": row.get("created_at", now),
            }
        else:
            return {
                "success": False,
                "ticket_id": ticket_id,
                "message": "Ticket insert returned no rows -- possible DB issue.",
            }

    except Exception as exc:
        logger.exception("Failed to create ticket: %s", exc)
        return {
            "success": False,
            "ticket_id": "",
            "message": f"Failed to create ticket: {exc}",
        }
