"""Configuration management for the facility voice agent.

Loads and validates environment variables, providing typed access
to all application settings.
"""

import os
from dataclasses import dataclass
from typing import Optional


@dataclass
class Config:
    """Application configuration loaded from environment variables.

    Required environment variables (must be set):
        - LIVEKIT_URL: LiveKit server WebSocket URL
        - LIVEKIT_API_KEY: LiveKit API key
        - LIVEKIT_API_SECRET: LiveKit API secret
        - DEEPGRAM_API_KEY: Deepgram API key for speech-to-text
        - GOOGLE_API_KEY: Google AI API key
        - SUPABASE_URL: Supabase project URL
        - SUPABASE_KEY: Supabase service role key
        - SUPABASE_JWT_SECRET: Base64-encoded JWT secret for auth verification

    Optional environment variables (have defaults):
        - PORT: HTTP server port (default: 8000)
        - HOST: HTTP server bind address (default: "0.0.0.0")
        - MAX_OUTPUT_TOKENS: Max LLM output tokens per response (default: 80)
        - LANGUAGE: Language code for speech recognition (default: "en-IN")
    """

    # LiveKit
    livekit_url: str
    livekit_api_key: str
    livekit_api_secret: str

    # Deepgram
    deepgram_api_key: str

    # Google AI
    google_api_key: str

    # Supabase (FMS Database)
    supabase_url: str
    supabase_key: str
    supabase_jwt_secret: str  # base64-encoded; decoded by auth module

    # Server
    port: int = 8000
    host: str = "0.0.0.0"

    # LLM / Agent tuning
    max_output_tokens: int = 80
    language: str = "en-IN"

    @classmethod
    def from_env(cls) -> "Config":
        """Load configuration from environment variables.

        Returns:
            Config: Validated configuration instance.

        Raises:
            ValueError: If any required environment variable is missing.
        """
        required_vars = [
            ("LIVEKIT_URL", "livekit_url"),
            ("LIVEKIT_API_KEY", "livekit_api_key"),
            ("LIVEKIT_API_SECRET", "livekit_api_secret"),
            ("DEEPGRAM_API_KEY", "deepgram_api_key"),
            ("GOOGLE_API_KEY", "google_api_key"),
            ("SUPABASE_URL", "supabase_url"),
            ("SUPABASE_KEY", "supabase_key"),
            ("SUPABASE_JWT_SECRET", "supabase_jwt_secret"),
        ]

        missing: list[str] = []
        values: dict[str, object] = {}

        for env_var, field_name in required_vars:
            value = os.environ.get(env_var)
            if value is None or value.strip() == "":
                missing.append(env_var)
            else:
                values[field_name] = value

        if missing:
            raise ValueError(
                f"Missing required environment variables: {', '.join(missing)}"
            )

        # Parse optional integer fields
        port = int(os.environ.get("PORT", "8000"))
        max_output_tokens = int(os.environ.get("MAX_OUTPUT_TOKENS", "80"))

        return cls(
            livekit_url=str(values["livekit_url"]),
            livekit_api_key=str(values["livekit_api_key"]),
            livekit_api_secret=str(values["livekit_api_secret"]),
            deepgram_api_key=str(values["deepgram_api_key"]),
            google_api_key=str(values["google_api_key"]),
            supabase_url=str(values["supabase_url"]),
            supabase_key=str(values["supabase_key"]),
            supabase_jwt_secret=str(values["supabase_jwt_secret"]),
            port=port,
            host=os.environ.get("HOST", "0.0.0.0"),
            max_output_tokens=max_output_tokens,
            language=os.environ.get("LANGUAGE", "en-IN"),
        )
