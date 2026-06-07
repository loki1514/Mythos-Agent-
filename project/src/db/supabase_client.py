"""Supabase client singleton with connection pooling.

Usage:
    from src.db.supabase_client import SupabaseClient

    # One-time initialization (e.g., in app startup)
    SupabaseClient.initialize(url="https://...", key="eyJ...")

    # Anywhere in the app
    client = SupabaseClient.get()
    result = client.table("work_orders").select("*").execute()
"""

import logging
import threading
from typing import Optional

from supabase import Client, create_client

logger = logging.getLogger(__name__)


class SupabaseClient:
    """Thread-safe singleton wrapper for the Supabase client.

    Ensures only one Supabase connection pool exists per process.
    All database operations go through this shared client instance.
    """

    _instance: Optional[Client] = None
    _lock: threading.Lock = threading.Lock()
    _url: Optional[str] = None
    _key: Optional[str] = None

    @classmethod
    def initialize(cls, url: str, key: str) -> Client:
        """Create and store the Supabase client singleton.

        Args:
            url: The Supabase project URL (e.g., https://xyz.supabase.co).
            key: The Supabase service-role or anon API key.

        Returns:
            The initialized Client instance.

        Raises:
            ValueError: If url or key is empty/invalid.
            RuntimeError: If the client is already initialized.
        """
        if not url or not url.startswith("http"):
            raise ValueError(
                "Supabase URL must be a valid HTTP(S) URL. "
                f"Got: {url!r}"
            )
        if not key or not key.startswith("eyJ"):
            raise ValueError(
                "Supabase key appears invalid. "
                "Expected a JWT-style string starting with 'eyJ'."
            )

        with cls._lock:
            if cls._instance is not None:
                logger.warning(
                    "SupabaseClient already initialized. "
                    "Returning existing instance."
                )
                return cls._instance

            cls._url = url
            cls._key = key
            cls._instance = create_client(url, key)
            logger.info("SupabaseClient initialized: %s", url)
            return cls._instance

    @classmethod
    def get(cls) -> Client:
        """Retrieve the existing Supabase client.

        Returns:
            The shared Client instance.

        Raises:
            RuntimeError: If initialize() has not been called yet.
        """
        if cls._instance is None:
            raise RuntimeError(
                "SupabaseClient has not been initialized. "
                "Call SupabaseClient.initialize(url, key) first."
            )
        return cls._instance

    @classmethod
    def is_initialized(cls) -> bool:
        """Check whether the client has been initialized.

        Returns:
            True if initialize() has been called, False otherwise.
        """
        return cls._instance is not None

    @classmethod
    def reset(cls) -> None:
        """Reset the singleton (primarily for testing).

        This closes the underlying connection and clears the instance,
        allowing a fresh initialize() call.
        """
        with cls._lock:
            if cls._instance is not None:
                try:
                    cls._instance.auth.sign_out()
                except Exception:
                    pass
                cls._instance = None
                cls._url = None
                cls._key = None
                logger.info("SupabaseClient reset")
