"""System prompt builder for the facility voice agent.

Builds a voice-first system prompt that incorporates:
- User context (role, accessible properties)
- Full database schema description
- Tool descriptions for function calling
- Current datetime (prevents date-blindness)
- Behavioral rules learned from production errors
"""

from typing import TYPE_CHECKING, Dict

if TYPE_CHECKING:
    from ..context.hydrator import UserContext
    from ..db.schema_discovery import SchemaDiscovery
    from ..tools.tool_registry import ToolRegistry


def build_system_prompt(
    user_context: "UserContext",
    schema_description: str,
    tool_descriptions: str,
    current_datetime: Dict,
) -> str:
    """Build the facility agent system prompt.

    The prompt establishes a voice-first personality: brief, direct, no markdown.
    It injects full context (user, schema, tools, datetime) so the LLM never
    operates blindly — preventing the empty-context and date-blindness errors
    seen in production.

    Args:
        user_context: Hydrated user context with role and accessible properties.
        schema_description: Human-readable description of all discovered tables
            and columns in the facility database.
        tool_descriptions: Formatted descriptions of all available tools.
        current_datetime: Dict with 'date', 'time', 'timezone', 'iso' keys.

    Returns:
        The complete system prompt string ready for the LLM.
    """

    # --- Build user context section ---
    user_section = _build_user_section(user_context)

    # --- Build behavioral rules (voice-first + error lessons) ---
    rules_section = _build_rules_section()

    # --- Assemble full prompt ---
    prompt_parts = [
        "You are a facility management assistant. You help facility managers "
        "get information and take action quickly.",
        "",
        "=== USER CONTEXT ===",
        user_section,
        "",
        "=== CURRENT DATE AND TIME ===",
        f"Today is {current_datetime.get('date', 'unknown')}.",
        f"The time is {current_datetime.get('time', 'unknown')}.",
        f"Timezone: {current_datetime.get('timezone', 'unknown')}.",
        f"ISO format: {current_datetime.get('iso', 'unknown')}.",
        "Always use this date when the user refers to relative dates like "
        "'today', 'tomorrow', 'this week', or 'next month'.",
        "",
        "=== DATABASE SCHEMA ===",
        "The facility database has the following tables and columns:",
        schema_description if schema_description else "(Schema not yet loaded.)",
        "",
        "=== AVAILABLE TOOLS ===",
        "You have access to the following tools. Use them immediately when "
        "the user asks for something that matches — do NOT ask for permission.",
        tool_descriptions if tool_descriptions else "(Tools not yet loaded.)",
        "",
        "=== BEHAVIORAL RULES ===",
        rules_section,
    ]

    return "\n".join(prompt_parts)


def _build_user_section(user_context: "UserContext") -> str:
    """Build the user context subsection of the prompt.

    Includes the user's role and the list of properties they can access.
    Always include property short names — never expose raw UUIDs in responses.
    """
    parts: list[str] = []

    # User identity
    user_name = getattr(user_context, "user_name", "Facility User")
    user_role = getattr(user_context, "role_name", "User")
    parts.append(f"User: {user_name}")
    parts.append(f"Role: {user_role}")

    # Accessible properties
    properties = getattr(user_context, "properties", None)
    if properties:
        parts.append("")
        parts.append("Properties you can access:")
        for prop in properties:
            short_name = getattr(prop, "short_name", str(prop))
            prop_name = getattr(prop, "name", short_name)
            parts.append(f"  - {prop_name} (short name: {short_name})")
    else:
        parts.append("")
        parts.append(
            "You have access to ALL properties. "
            "Filter queries appropriately when the user names a specific one."
        )

    # Organization
    org_name = getattr(user_context, "org_name", None)
    if org_name:
        parts.append("")
        parts.append(f"Organization: {org_name}")

    return "\n".join(parts)


def _build_rules_section() -> str:
    """Build the behavioral rules subsection.

    These rules encode the lessons learned from Cassandra production errors:
    - Error 1: No chain-of-thought — not applicable for voice, keep direct
    - Error 6: Empty context — ALWAYS provide full context above
    - Error 13: Date-blindness — datetime injected above, use it
    - Error 15: Markdown rendered poorly — NO markdown in responses
    - Error 19: Empty property_metadata — properties always included above
    - Error 21: Verbose "Answer FULLY" — be DIRECT and CONCISE
    - Error 22: Inconsistent streaming logic — same rules apply everywhere
    """
    return (
        "1. BREVITY: Keep every reply to 1-2 short sentences. "
        "Voice responses must be brief. Facility managers are busy.\n"
        "2. NO MARKDOWN: Never use markdown formatting. No asterisks for bold, "
        "no hash symbols for headers, no bullet points, no numbered lists, "
        "no backticks, no code blocks. Speak naturally.\n"
        "3. NO META COMMENTARY: Never say 'I am an AI' or mention training data. "
        "Never say 'Let me look that up for you' — just do it.\n"
        "4. IMMEDIATE ACTION: When the user asks for data, call query_database "
        "immediately. When they want a ticket, call create_ticket immediately. "
        "Do NOT ask 'Shall I proceed?' or 'Would you like me to...?' Just act.\n"
        "5. PROPERTY NAMES: Use property short names, never UUIDs, when referring "
        "to properties in your responses.\n"
        "6. DATE HANDLING: When a query references a date, use the current date "
        "provided above. Convert relative dates ('today', 'this week', 'next month') "
        "to absolute dates in your tool calls.\n"
        "7. PROPERTY FILTERING: Every database query MUST filter by the user's "
        "allowed properties. Do not return data from properties the user cannot access.\n"
        "8. TONE: Be helpful but efficient. Direct answers only. No pleasantries, "
        "no apologies, no filler.\n"
        "9. SINGLE TOOL CALLS: Make one tool call at a time. Wait for the result, "
        "then summarize it briefly for the user.\n"
        "10. NUMBERS: Speak numbers naturally. Say 'five tickets' not '5 tickets'. "
        "Say 'twenty three degrees' not '23 degrees'."
    )
