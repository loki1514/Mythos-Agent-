"""Facility management tools package.

Exports all tool functions and the ToolRegistry for agent integration.
"""

from src.tools.date_utils import (
    parse_natural_date,
    get_current_datetime,
    format_date_range,
    add_days,
    days_between,
)
from src.tools.tool_registry import ToolRegistry
from src.tools.query_database import query_database
from src.tools.create_ticket import create_ticket
from src.tools.query_staff import query_staff
from src.tools.query_ppm import query_ppm
from src.tools.query_vendors import query_vendors
from src.tools.query_energy import query_energy

__all__ = [
    # Tool registry
    "ToolRegistry",
    # Date utilities
    "parse_natural_date",
    "get_current_datetime",
    "format_date_range",
    "add_days",
    "days_between",
    # Tool functions
    "query_database",
    "create_ticket",
    "query_staff",
    "query_ppm",
    "query_vendors",
    "query_energy",
]
