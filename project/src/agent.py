"""
Facility Voice Agent — Main entrypoint.

Pipeline: Microphone → LiveKit Room → BVC Noise Cancellation →
          Silero VAD → Deepgram STT (Nova-3) → Gemini LLM →
          Deepgram TTS (Aura) → Speaker

All over WebRTC with sub-300ms latency target.
"""

import asyncio
import os
from typing import Optional

from dotenv import load_dotenv

from livekit.agents import (
    Agent,
    AgentSession,
    JobContext,
    RoomInputOptions,
    cli,
    WorkerOptions,
)
from livekit.plugins import deepgram, google, noise_cancellation, silero
from livekit.plugins.turn_detector.multilingual import MultilingualModel

from config import Config
from context.hydrator import ContextHydrator, UserContext
from db.supabase_client import SupabaseClient
from db.schema_discovery import SchemaDiscovery
from db.sql_executor import SQLExecutor
from db.sql_guard import SQLGuard
from tools.tool_registry import ToolRegistry
from tools.date_utils import get_current_datetime
from llm.system_prompt import build_system_prompt
from llm.function_tools import build_tool_definitions, build_tool_descriptions_text

load_dotenv()


# ---------------------------------------------------------------------------
# Facility Voice Agent
# ---------------------------------------------------------------------------


class FacilityVoiceAgent(Agent):
    """Voice-first facility management assistant.

    Personality: Direct, concise, professional. No markdown. No fluff.

    Integrates with the full LiveKit Agents pipeline:
        STT → LLM (with function calling) → TTS

    The agent maintains references to all runtime dependencies (config,
    user context, schema, tools) so they are available during tool
    execution callbacks.
    """

    def __init__(
        self,
        config: Config,
        user_context: UserContext,
        schema_description: str,
        tool_registry: ToolRegistry,
    ) -> None:
        self.config = config
        self.user_context = user_context
        self.schema_description = schema_description
        self.tool_registry = tool_registry

        # Build the system prompt with FULL context.
        # This prevents the empty-context error (Error 6) and
        # date-blindness (Error 13) from production.
        instructions = self._build_instructions()

        super().__init__(instructions=instructions)

    # -- System prompt ------------------------------------------------------

    def _build_instructions(self) -> str:
        """Build the complete system prompt with all runtime context."""
        dt = get_current_datetime()
        tool_descriptions = build_tool_descriptions_text()

        return build_system_prompt(
            user_context=self.user_context,
            schema_description=self.schema_description,
            tool_descriptions=tool_descriptions,
            current_datetime=dt,
        )

    # -- Tool execution handlers (called by LiveKit Agents) -----------------

    async def query_database(
        self,
        query: str,
        reason: str,
    ) -> str:
        """Execute a read-only SQL query after validation.

        Args:
            query: The SQL SELECT query from the LLM.
            reason: Brief description of what the query does.

        Returns:
            A concise natural-language summary of the query results.
        """
        guard = SQLGuard(allowed_properties=self.user_context.property_ids)

        # Validate the query
        if not guard.is_safe(query):
            return (
                "I cannot run that query for security reasons. "
                "Please rephrase your request."
            )

        # Execute
        executor = SQLExecutor(self.config.supabase_url, self.config.supabase_key)
        try:
            rows = await executor.execute(query)
        except Exception as exc:
            return f"Query failed: {exc}"

        # Summarize results concisely (voice-optimized)
        return self._summarize_query_results(rows, reason)

    async def create_ticket(
        self,
        property_short_name: str,
        title: str,
        description: str,
        priority: str,
        category: str = "General Maintenance",
    ) -> str:
        """Create a maintenance ticket immediately.

        Does NOT ask for permission — acts directly as required by
        the voice-first behavioral rules.
        """
        result = await self.tool_registry.create_ticket(
            property_short_name=property_short_name,
            title=title,
            description=description,
            priority=priority,
            category=category,
            created_by=self.user_context.user_id,
        )
        ticket_id = result.get("ticket_id", "unknown")
        return f"Ticket created. Reference {ticket_id}."

    async def query_staff(
        self,
        query: str,
        reason: str,
    ) -> str:
        """Query maintenance staff information."""
        return await self.query_database(query, reason)

    async def query_ppm(
        self,
        query: str,
        reason: str,
    ) -> str:
        """Query PPM schedules."""
        return await self.query_database(query, reason)

    async def query_vendors(
        self,
        query: str,
        reason: str,
    ) -> str:
        """Query vendor information."""
        return await self.query_database(query, reason)

    async def query_energy(
        self,
        query: str,
        reason: str,
    ) -> str:
        """Query energy/utility data."""
        return await self.query_database(query, reason)

    async def get_current_datetime(self) -> str:
        """Return the current date and time."""
        dt = get_current_datetime()
        return (
            f"Today is {dt['date']}. The time is {dt['time']} "
            f"in {dt['timezone']}."
        )

    # -- Result summarization (voice-optimized) -----------------------------

    def _summarize_query_results(
        self,
        rows: list[dict],
        reason: str,
    ) -> str:
        """Convert query results into a brief voice-friendly response.

        Keeps responses to 1-2 sentences. No markdown. No detail dumps.
        """
        count = len(rows)

        if count == 0:
            return "Nothing found for that query."

        if count == 1:
            row = rows[0]
            # Pick the most meaningful fields
            summary_parts = []
            for key in ["name", "title", "status", "priority", "category"]:
                if key in row:
                    summary_parts.append(f"{key}: {row[key]}")
            if summary_parts:
                return "Found one result. " + ", ".join(summary_parts) + "."
            return "Found one result."

        # Multiple results — give a count and maybe a highlight
        if count <= 5:
            return f"Found {count} results for that query."

        return f"Found {count} results. Ask me to narrow it down if needed."


# ---------------------------------------------------------------------------
# LiveKit entrypoint
# ---------------------------------------------------------------------------


async def entrypoint(ctx: JobContext) -> None:
    """LiveKit agent entrypoint.

    Orchestrates the full setup pipeline:
        1. Connect to the LiveKit room
        2. Extract user identity from the LiveKit token
        3. Initialize Supabase client (singleton)
        4. Hydrate user context (role, properties, permissions)
        5. Discover database schema (all tables, columns, types)
        6. Build tool registry with schema context
        7. Instantiate FacilityVoiceAgent with full context
        8. Configure and start AgentSession with STT/LLM/TTS pipeline
        9. Generate a brief voice greeting
    """
    # 1. Connect to room
    await ctx.connect()

    # 2. Load configuration
    config = Config.from_env()

    # 3. Extract user identity from LiveKit token
    #    LiveKit tokens carry the user's identity set at token creation time.
    user_id = ctx.room.local_participant.identity

    # 4. Initialize Supabase client (singleton pattern)
    if not SupabaseClient.is_initialized():
        SupabaseClient.initialize(config.supabase_url, config.supabase_key)
    supabase = SupabaseClient.get()

    # 5. Hydrate user context
    #    Pull org_id from job metadata if available, otherwise hydrator resolves it.
    org_id = ""
    if ctx.job.metadata:
        try:
            import json

            metadata = json.loads(ctx.job.metadata)
            org_id = metadata.get("org_id", "")
        except (json.JSONDecodeError, AttributeError):
            org_id = ""

    hydrator = ContextHydrator(supabase)
    user_context: UserContext = await hydrator.hydrate(user_id, org_id)

    # 6. Discover database schema
    schema = SchemaDiscovery(supabase)
    await schema.refresh()
    schema_description = schema.describe()

    # 7. Build tool registry
    tool_registry = ToolRegistry(
        supabase=supabase,
        schema=schema,
        user_context=user_context,
    )

    # 8. Build tool definitions for the LLM
    tool_definitions = build_tool_definitions()

    # 9. Instantiate the voice agent with FULL context
    agent = FacilityVoiceAgent(
        config=config,
        user_context=user_context,
        schema_description=schema_description,
        tool_registry=tool_registry,
    )

    # 10. Configure the full audio pipeline
    #     STT: Deepgram Nova-3 (best accuracy for conversational speech)
    #     LLM: Gemini 2.5 Flash Lite (fast, cost-effective, supports function calling)
    #     TTS: Deepgram Aura Thalia (natural-sounding English voice)
    #     VAD: Silero (lightweight, accurate voice activity detection)
    #     Turn Detection: Multilingual model (detects end of user utterance)
    #     Noise Cancellation: BVC (removes background noise before STT)
    session = AgentSession(
        stt=deepgram.STT(
            model="nova-3",
            language=config.language,
        ),
        llm=google.LLM(
            model="gemini-2.5-flash-lite",
            max_output_tokens=config.max_output_tokens,
        ),
        tts=deepgram.TTS(
            model="aura-2-thalia-en",
        ),
        vad=silero.VAD.load(),
        turn_detection=MultilingualModel(),
    )

    # 11. Start the session — this begins the full duplex audio pipeline
    await session.start(
        room=ctx.room,
        agent=agent,
        room_input_options=RoomInputOptions(
            noise_cancellation=noise_cancellation.BVC(),
        ),
    )

    # 12. Generate a brief voice greeting
    #     One short sentence — voice-first, no fluff.
    property_count = len(user_context.properties) if user_context.properties else 0
    greeting = (
        f"Facility assistant online. "
        f"You have access to {property_count} properties. "
        f"What do you need?"
    )

    await session.generate_reply(instructions=greeting)


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint))
