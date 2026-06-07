"""Tool registry -- register all tools and dispatch execution.

LESSONS FROM PRODUCTION:
- Error 15: Tool calling asked "Shall I proceed?" instead of executing --
  execute immediately on clear intent.
- Error 16: Schema only had 20 tables hardcoded -- use dynamic schema discovery.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
from typing import Any, Callable, Dict, List, Optional

from src.context.hydrator import UserContext

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Default tool schemas (OpenAI function-calling style)
# ---------------------------------------------------------------------------

DEFAULT_TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_current_datetime",
            "description": (
                "Get the current date and time. "
                "ALWAYS call this first when the user query involves dates, "
                "times, scheduling, or relative periods like 'this month', 'last week', etc. "
                "The LLM is date-blind without this tool."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_database",
            "description": (
                "Execute a generic SQL query against the FMS database. "
                "Use this for ad-hoc data retrieval, analytics, and complex queries. "
                "Always filter by the user's allowed_property_ids for security."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query_description": {
                        "type": "string",
                        "description": "Natural language description of what to query",
                    },
                    "table_hint": {
                        "type": "string",
                        "description": "Suggested table name (optional)",
                    },
                    "filters": {
                        "type": "object",
                        "description": "Column-value filters as a dict, e.g. {'status': 'open'}",
                    },
                    "date_range": {
                        "type": "object",
                        "description": '{"start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD"}',
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max results (default 50, max 200)",
                        "default": 50,
                    },
                },
                "required": ["query_description"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_ticket",
            "description": (
                "Create a maintenance ticket in the FMS system. "
                "Execute IMMEDIATELY when the user asks to create a ticket. "
                "Do NOT ask 'Shall I proceed?' -- just create the ticket."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "property_id": {
                        "type": "string",
                        "description": "Property UUID",
                    },
                    "category": {
                        "type": "string",
                        "description": "Category: plumbing, electrical, cleaning, HVAC, general",
                        "enum": ["plumbing", "electrical", "cleaning", "HVAC", "general", "pest_control", "landscaping", "safety", "other"],
                    },
                    "description": {
                        "type": "string",
                        "description": "Detailed description of the issue",
                    },
                    "priority": {
                        "type": "string",
                        "enum": ["low", "medium", "high", "urgent"],
                        "default": "medium",
                    },
                    "location": {
                        "type": "string",
                        "description": "Specific location within the property (optional)",
                    },
                    "reported_by": {
                        "type": "string",
                        "description": "User ID who reported the issue (optional)",
                    },
                },
                "required": ["property_id", "category", "description"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_staff",
            "description": "Query maintenance staff by skill, property assignment, or availability.",
            "parameters": {
                "type": "object",
                "properties": {
                    "skill": {
                        "type": "string",
                        "description": "e.g., plumber, electrician, HVAC, cleaner, carpenter",
                    },
                    "property_id": {
                        "type": "string",
                        "description": "Filter by assigned property",
                    },
                    "date": {
                        "type": "string",
                        "description": "Check availability on specific date (ISO YYYY-MM-DD)",
                    },
                    "availability": {
                        "type": "string",
                        "enum": ["available", "busy", "all"],
                        "default": "available",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_ppm",
            "description": "Query Planned Preventive Maintenance (PPM) schedules and tasks.",
            "parameters": {
                "type": "object",
                "properties": {
                    "property_id": {
                        "type": "string",
                        "description": "Filter by property",
                    },
                    "asset_type": {
                        "type": "string",
                        "description": "Filter by asset type, e.g., elevator, HVAC, fire_safety",
                    },
                    "date_range": {
                        "type": "object",
                        "description": '{"start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD"}',
                    },
                    "status": {
                        "type": "string",
                        "enum": ["scheduled", "overdue", "completed", "in_progress", "all"],
                        "default": "all",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_vendors",
            "description": "Query vendor and contractor information.",
            "parameters": {
                "type": "object",
                "properties": {
                    "service_type": {
                        "type": "string",
                        "description": "e.g., plumbing, electrical, cleaning, HVAC, security",
                    },
                    "property_id": {
                        "type": "string",
                        "description": "Filter vendors associated with a property",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["active", "inactive", "all"],
                        "default": "active",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_energy",
            "description": "Query energy consumption and utility data for properties.",
            "parameters": {
                "type": "object",
                "properties": {
                    "property_id": {
                        "type": "string",
                        "description": "Property UUID",
                    },
                    "date_range": {
                        "type": "object",
                        "description": '{"start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD"}',
                    },
                    "granularity": {
                        "type": "string",
                        "enum": ["hourly", "daily", "monthly"],
                        "default": "daily",
                    },
                    "meter_type": {
                        "type": "string",
                        "description": "Filter by meter type, e.g., electricity, water, gas",
                    },
                },
                "required": [],
            },
        },
    },
]


# ---------------------------------------------------------------------------
# ToolRegistry
# ---------------------------------------------------------------------------

class ToolRegistry:
    """Central registry for all agent tools.

    Tools are registered by name with their schemas and handler functions.
    Addresses Error 15 (no confirmation dance) by executing immediately.
    Addresses Error 16 (dynamic schema) by using schema_discovery.
    """

    def __init__(
        self,
        sql_executor: Any,
        schema_discovery: Any,
        user_context: Optional[UserContext] = None,
    ) -> None:
        self.sql_executor = sql_executor
        self.schema_discovery = schema_discovery
        self.user_context = user_context
        self._handlers: Dict[str, Callable] = {}
        self._schemas: Dict[str, Dict[str, Any]] = {}

        # Inject get_current_datetime tool always (Error 13)
        self._register_builtin("get_current_datetime", self._handle_get_current_datetime)

    # -- registration -------------------------------------------------------

    def register(self, name: str, schema: Dict[str, Any], handler: Callable) -> None:
        """Register a tool by name with its OpenAI-style schema and handler."""
        self._schemas[name] = schema
        self._handlers[name] = handler
        logger.debug("Registered tool: %s", name)

    def register_all_defaults(self) -> None:
        """Register all default facility management tools."""
        # Schemas are pre-built; handlers are imported and bound here
        # to avoid circular imports at module level.
        from src.tools.date_utils import get_current_datetime
        from src.tools.query_database import query_database
        from src.tools.create_ticket import create_ticket
        from src.tools.query_staff import query_staff
        from src.tools.query_ppm import query_ppm
        from src.tools.query_vendors import query_vendors
        from src.tools.query_energy import query_energy

        self._register_builtin("get_current_datetime", get_current_datetime)

        # Bind SQL-executor and context to each handler
        self._handlers["query_database"] = lambda **kw: query_database(
            sql_executor=self.sql_executor,
            user_context=self.user_context,
            **kw,
        )
        self._schemas["query_database"] = self._find_schema("query_database")

        self._handlers["create_ticket"] = lambda **kw: create_ticket(
            sql_executor=self.sql_executor,
            user_context=self.user_context,
            **kw,
        )
        self._schemas["create_ticket"] = self._find_schema("create_ticket")

        self._handlers["query_staff"] = lambda **kw: query_staff(
            sql_executor=self.sql_executor,
            user_context=self.user_context,
            **kw,
        )
        self._schemas["query_staff"] = self._find_schema("query_staff")

        self._handlers["query_ppm"] = lambda **kw: query_ppm(
            sql_executor=self.sql_executor,
            user_context=self.user_context,
            **kw,
        )
        self._schemas["query_ppm"] = self._find_schema("query_ppm")

        self._handlers["query_vendors"] = lambda **kw: query_vendors(
            sql_executor=self.sql_executor,
            user_context=self.user_context,
            **kw,
        )
        self._schemas["query_vendors"] = self._find_schema("query_vendors")

        self._handlers["query_energy"] = lambda **kw: query_energy(
            sql_executor=self.sql_executor,
            user_context=self.user_context,
            **kw,
        )
        self._schemas["query_energy"] = self._find_schema("query_energy")

        logger.info("Registered %d default tools", len(self._handlers))

    # -- schema helpers -----------------------------------------------------

    def get_schemas(self) -> List[Dict[str, Any]]:
        """Return all tool schemas for LLM function calling."""
        schemas = list(self._schemas.values())

        # If schema_discovery is available, inject dynamic table schemas
        if self.schema_discovery is not None:
            try:
                dynamic = self.schema_discovery.get_table_schemas()
                schemas.extend(dynamic)
            except Exception as exc:
                logger.warning("Dynamic schema discovery failed: %s", exc)

        return schemas

    def get_tool_descriptions(self) -> str:
        """Return markdown description of all tools for system prompt."""
        lines = ["## Available Tools", ""]
        for name, schema in self._schemas.items():
            fn_info = schema.get("function", {})
            description = fn_info.get("description", "")
            lines.append(f"### {name}")
            lines.append(description)
            lines.append("")
        return "\n".join(lines)

    # -- execution ----------------------------------------------------------

    async def execute(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a tool by name with given arguments.

        Returns a standard envelope: {"success": bool, ...}
        """
        handler = self._handlers.get(name)
        if handler is None:
            available = ", ".join(sorted(self._handlers.keys()))
            return {
                "success": False,
                "error": f"Unknown tool: {name!r}. Available: {available}",
            }

        try:
            logger.info("Executing tool: %s with args %s", name, arguments)

            if asyncio.iscoroutinefunction(handler):
                result = await handler(**arguments)
            else:
                result = handler(**arguments)

            # Normalize non-dict returns
            if not isinstance(result, dict):
                result = {"success": True, "data": result}

            logger.debug("Tool %s result: %s", name, result.get("success"))
            return result

        except Exception as exc:
            logger.exception("Tool %s execution failed: %s", name, exc)
            return {
                "success": False,
                "error": f"Tool {name!r} failed: {exc}",
                "tool": name,
                "arguments": arguments,
            }

    # -- internal helpers ---------------------------------------------------

    def _register_builtin(self, name: str, handler: Callable) -> None:
        """Register a built-in (no-schema-required) tool."""
        schema = self._find_schema(name)
        if schema:
            self._schemas[name] = schema
        self._handlers[name] = handler

    def _find_schema(self, name: str) -> Optional[Dict[str, Any]]:
        """Look up a schema in the defaults list by function name."""
        for s in DEFAULT_TOOL_SCHEMAS:
            fn_name = s.get("function", {}).get("name")
            if fn_name == name:
                return s
        return None

    @staticmethod
    def _handle_get_current_datetime() -> Dict[str, str]:
        """Built-in handler for get_current_datetime."""
        from src.tools.date_utils import get_current_datetime
        return get_current_datetime()
