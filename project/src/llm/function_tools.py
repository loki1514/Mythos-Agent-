"""LLM function/tool schema definitions for Gemini function calling.

Defines tool schemas in Google's function calling format for Gemini 2.5 Flash Lite.
Each tool specifies its name, description, and parameter schema so the LLM can
choose the right tool and provide correctly-typed arguments.

Also provides a parser to extract function calls from LLM responses.
"""

from typing import Any, Dict, List, Tuple


# ---------------------------------------------------------------------------
# Tool schema builders
# ---------------------------------------------------------------------------

def _query_database_tool() -> Dict[str, Any]:
    """Schema for the generic SQL query tool.

    The LLM generates a SQL SELECT query which is validated by SQLGuard
    and executed against the facility database. The query MUST include
    property filtering.
    """
    return {
        "name": "query_database",
        "description": (
            "Execute a read-only SQL query against the facility database. "
            "Use this to answer questions about tickets, staff, PPM schedules, "
            "vendors, energy data, or any other facility information. "
            "ALWAYS filter queries by the user's allowed properties. "
            "Only SELECT statements are permitted. "
            "Use table and column names from the schema description."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "A valid PostgreSQL SELECT query. Must include a WHERE clause "
                        "filtering by property_id or property short name. "
                        "Use parameterized-style conditions. Maximum 500 characters."
                    ),
                },
                "reason": {
                    "type": "string",
                    "description": (
                        "Brief explanation of what this query retrieves. "
                        "One short phrase, e.g. 'Get open tickets for property X'."
                    ),
                },
            },
            "required": ["query", "reason"],
        },
    }


def _create_ticket_tool() -> Dict[str, Any]:
    """Schema for the maintenance ticket creation tool.

    Creates a new work order or maintenance ticket in the system.
    """
    return {
        "name": "create_ticket",
        "description": (
            "Create a new maintenance ticket or work order. "
            "Use this immediately when the user reports an issue, requests maintenance, "
            "or wants to log a repair. Do NOT ask for permission — just create it. "
            "Always associate the ticket with the correct property from the user's context."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "property_short_name": {
                    "type": "string",
                    "description": (
                        "The short name of the property where the issue is located. "
                        "Use the short name from the user's property list, not a UUID."
                    ),
                },
                "title": {
                    "type": "string",
                    "description": (
                        "A concise title for the ticket. Max 80 characters. "
                        "Example: 'Air conditioning not working in lobby'."
                    ),
                },
                "description": {
                    "type": "string",
                    "description": (
                        "A brief description of the issue or maintenance needed. "
                        "Include relevant details the user provided. Max 200 characters."
                    ),
                },
                "priority": {
                    "type": "string",
                    "enum": ["low", "medium", "high", "urgent"],
                    "description": (
                        "Priority level. Use 'urgent' for safety or critical system failures. "
                        "Use 'high' for issues affecting operations. "
                        "Use 'medium' for standard maintenance. "
                        "Use 'low' for cosmetic or non-urgent items."
                    ),
                },
                "category": {
                    "type": "string",
                    "description": (
                        "Category of the ticket. Examples: HVAC, Electrical, Plumbing, "
                        "Cleaning, Security, General Maintenance, Landscaping."
                    ),
                },
            },
            "required": ["property_short_name", "title", "description", "priority"],
        },
    }


def _query_staff_tool() -> Dict[str, Any]:
    """Schema for querying maintenance staff information."""
    return {
        "name": "query_staff",
        "description": (
            "Query information about maintenance staff, technicians, or contractors. "
            "Use this when the user asks who is assigned, who is available, "
            "staff contact details, or team schedules."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "A SELECT query to retrieve staff information. "
                        "Filter by property and relevant criteria."
                    ),
                },
                "reason": {
                    "type": "string",
                    "description": "Brief explanation of what this query retrieves.",
                },
            },
            "required": ["query", "reason"],
        },
    }


def _query_ppm_tool() -> Dict[str, Any]:
    """Schema for querying Planned Preventive Maintenance (PPM) schedules."""
    return {
        "name": "query_ppm",
        "description": (
            "Query Planned Preventive Maintenance schedules and tasks. "
            "Use this when the user asks about upcoming maintenance, overdue PPM, "
            "maintenance frequencies, or compliance status."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "A SELECT query to retrieve PPM information. "
                        "Filter by property, date range, and asset type as needed."
                    ),
                },
                "reason": {
                    "type": "string",
                    "description": "Brief explanation of what this query retrieves.",
                },
            },
            "required": ["query", "reason"],
        },
    }


def _query_vendors_tool() -> Dict[str, Any]:
    """Schema for querying vendor and supplier information."""
    return {
        "name": "query_vendors",
        "description": (
            "Query vendor, supplier, or contractor information. "
            "Use this when the user asks about vendor contacts, contracts, "
            "pricing, performance, or vendor availability."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "A SELECT query to retrieve vendor information. "
                        "Filter by vendor type, property, or service category."
                    ),
                },
                "reason": {
                    "type": "string",
                    "description": "Brief explanation of what this query retrieves.",
                },
            },
            "required": ["query", "reason"],
        },
    }


def _query_energy_tool() -> Dict[str, Any]:
    """Schema for querying energy consumption and utility data."""
    return {
        "name": "query_energy",
        "description": (
            "Query energy consumption, utility usage, or sustainability data. "
            "Use this when the user asks about electricity usage, water consumption, "
            "energy costs, carbon footprint, or utility trends."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "A SELECT query to retrieve energy/utility data. "
                        "Filter by property, meter, date range, and utility type."
                    ),
                },
                "reason": {
                    "type": "string",
                    "description": "Brief explanation of what this query retrieves.",
                },
            },
            "required": ["query", "reason"],
        },
    }


def _get_current_datetime_tool() -> Dict[str, Any]:
        """Schema for the get_current_datetime tool.

        Allows the LLM to request the current date/time explicitly.
        Usually not needed since datetime is injected in the system prompt,
        but available as a fallback.
        """
        return {
            "name": "get_current_datetime",
            "description": (
                "Get the current date and time. Use this if you need to confirm "
                "the current date for scheduling or date calculations. "
                "The date is already provided in the system prompt, so this is "
                "rarely needed."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def build_tool_definitions() -> List[Dict[str, Any]]:
    """Build all tool schemas in Gemini function calling format.

    Returns a list of tool definition dicts, each with:
        - name: Tool identifier (snake_case)
        - description: Human-readable description for the LLM
        - parameters: JSON Schema object defining arguments

    The order is intentional: most-used tools first so the LLM
    sees them prominently in the context window.
    """
    return [
        _query_database_tool(),
        _create_ticket_tool(),
        _query_staff_tool(),
        _query_ppm_tool(),
        _query_vendors_tool(),
        _query_energy_tool(),
        _get_current_datetime_tool(),
    ]


def parse_function_call(response: Any) -> Tuple[str, Dict[str, Any]]:
    """Extract a function call from a Gemini LLM response.

    Handles both the LiveKit Agents function_call format and raw
    Gemini API response shapes.

    Args:
        response: The LLM response object. May be a FunctionCall model,
            a dict with 'name'/'arguments' keys, or a ChatMessage with
            tool_calls.

    Returns:
        A tuple of (tool_name: str, arguments: dict).

    Raises:
        ValueError: If the response does not contain a parsable function call.
    """
    # LiveKit Agents FunctionCall model
    if hasattr(response, "name") and hasattr(response, "arguments"):
        return str(response.name), dict(response.arguments)

    # LiveKit Agents ChatMessage with tool_calls
    if hasattr(response, "tool_calls") and response.tool_calls:
        tc = response.tool_calls[0]
        if hasattr(tc, "name") and hasattr(tc, "arguments"):
            return str(tc.name), dict(tc.arguments)
        if isinstance(tc, dict):
            return str(tc.get("name", "")), dict(tc.get("arguments", {}))

    # Plain dict with name/arguments
    if isinstance(response, dict):
        name = response.get("name", "")
        args = response.get("arguments", response.get("args", {}))
        if name:
            return str(name), dict(args)

    raise ValueError(
        f"Cannot parse function call from response of type {type(response).__name__}. "
        f"Expected an object with 'name' and 'arguments' attributes, or a dict."
    )


def build_tool_descriptions_text() -> str:
    """Build a human-readable text description of all tools.

    This is injected into the system prompt so the LLM knows what
    tools are available even when not using native function calling.
    """
    descriptions = []
    for tool in build_tool_definitions():
        name = tool["name"]
        desc = tool["description"]
        params = tool.get("parameters", {})
        required = params.get("required", [])

        descriptions.append(f"Tool: {name}")
        descriptions.append(f"  {desc}")
        if required:
            descriptions.append(f"  Required parameters: {', '.join(required)}")
        descriptions.append("")

    return "\n".join(descriptions)
