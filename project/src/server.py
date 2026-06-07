"""
HTTP Server for the Facility Voice Agent.

Provides:
- /health — Health check for Render
- /webhook/livekit — LiveKit event webhooks
- /token — Generate LiveKit room tokens
- /schema — Schema summary
- /context — User context endpoint (for debugging)

Runs alongside the LiveKit agent worker.
"""

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("facility-voice-agent")

# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------


class TokenRequest(BaseModel):
    user_id: str = Field(..., description="Unique user identifier")
    org_id: str = Field(..., description="Organization identifier")
    room_name: Optional[str] = Field(
        default=None, description="Optional room name override"
    )


class TokenResponse(BaseModel):
    token: str = Field(..., description="LiveKit JWT access token")
    url: str = Field(..., description="LiveKit server URL")
    room: str = Field(..., description="Room name the token grants access to")


class WebhookPayload(BaseModel):
    event: str = Field(..., description="LiveKit event type")
    room: Optional[Dict[str, Any]] = Field(default=None)
    participant: Optional[Dict[str, Any]] = Field(default=None)


class HealthResponse(BaseModel):
    status: str
    timestamp: str
    version: str


# ---------------------------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Facility Voice Agent",
    description="Real-time voice AI for facility management",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS -- allow mobile app origins.
# In production, restrict this to the specific mobile app / web domain.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Lifecycle events
# ---------------------------------------------------------------------------


@app.on_event("startup")
async def startup_event():
    """Log startup information."""
    port = os.environ.get("PORT", "8000")
    logger.info("Facility Voice Agent HTTP server starting on port %s", port)


@app.on_event("shutdown")
async def shutdown_event():
    """Graceful shutdown."""
    logger.info("Facility Voice Agent HTTP server shutting down")


# ---------------------------------------------------------------------------
# Exception handler
# ---------------------------------------------------------------------------


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    """Catch-all to prevent stack traces leaking in production."""
    logger.exception("Unhandled exception on %s", request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


# ---------------------------------------------------------------------------
# Dependency helpers
# ---------------------------------------------------------------------------


def _load_config():
    """Lazy-load configuration from environment."""
    # Import here to avoid heavy imports at module level
    try:
        from config import Config

        return Config.from_env()
    except ImportError:
        # Fallback when config module is not yet available
        class _FallbackConfig:
            host = os.environ.get("HOST", "0.0.0.0")
            port = int(os.environ.get("PORT", "8000"))
            livekit_url = os.environ.get("LIVEKIT_URL", "")
            livekit_api_key = os.environ.get("LIVEKIT_API_KEY", "")
            livekit_api_secret = os.environ.get("LIVEKIT_API_SECRET", "")
            supabase_url = os.environ.get("SUPABASE_URL", "")
            supabase_key = os.environ.get("SUPABASE_KEY", "")
            supabase_jwt_secret = os.environ.get("SUPABASE_JWT_SECRET", "")

        return _FallbackConfig()


async def get_config():
    """FastAPI dependency that yields the application config."""
    return _load_config()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/health", response_model=HealthResponse)
async def health_check():
    """Health check endpoint for Render.

    Render uses this to verify the service is alive and healthy.
    Must return HTTP 200 with JSON body.
    """
    return HealthResponse(
        status="healthy",
        timestamp=datetime.now(timezone.utc).isoformat(),
        version="0.1.0",
    )


@app.get("/health/ready")
async def readiness_check():
    """Readiness probe -- indicates the server is ready to accept traffic.

    This can be extended to check database connectivity, model loading, etc.
    """
    return {"status": "ready"}


@app.post("/token", response_model=TokenResponse)
async def generate_token(
    request: TokenRequest,
    config=Depends(get_config),
):
    """Generate a LiveKit room token for a user.

    The mobile app calls this **before** connecting to the LiveKit room.
    The returned `token` is passed to the LiveKit SDK on the client side.
    """
    try:
        import livekit.api as lkapi
    except ImportError:
        logger.error("livekit package not installed")
        raise HTTPException(status_code=500, detail="LiveKit SDK not available")

    room_name = request.room_name or f"facility-{request.org_id}"

    try:
        token_builder = (
            lkapi.AccessToken(config.livekit_api_key, config.livekit_api_secret)
            .with_identity(request.user_id)
            .with_name(request.user_id)
        )

        token_builder.with_grants(
            lkapi.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
            )
        ).with_metadata(
            {
                "org_id": request.org_id,
                "user_id": request.user_id,
            }
        )

        jwt_token = token_builder.to_jwt()

        logger.info(
            "Token generated for user=%s org=%s room=%s",
            request.user_id,
            request.org_id,
            room_name,
        )

        return TokenResponse(
            token=jwt_token,
            url=config.livekit_url,
            room=room_name,
        )
    except Exception as exc:
        logger.exception("Token generation failed")
        raise HTTPException(status_code=500, detail=f"Token generation failed: {exc}")


@app.post("/webhook/livekit")
async def livekit_webhook(payload: WebhookPayload):
    """Handle LiveKit webhooks (room events, recordings, etc.).

    LiveKit POSTs event payloads here when rooms start, end, or participants
    join / leave. Extend this handler to update call logs, billing, etc.
    """
    logger.info("LiveKit webhook: event=%s", payload.event)

    if payload.event == "room_started":
        logger.info("Room started: %s", payload.room)
    elif payload.event == "room_finished":
        logger.info("Room finished: %s", payload.room)
    elif payload.event == "participant_joined":
        logger.info("Participant joined: %s", payload.participant)
    elif payload.event == "participant_left":
        logger.info("Participant left: %s", payload.participant)
    else:
        logger.debug("Unhandled LiveKit event: %s", payload.event)

    return {"status": "ok"}


@app.get("/schema")
async def get_schema_summary(
    config=Depends(get_config),
    authorization: Optional[str] = Header(None),
):
    """Return a summary of the discovered database schema.

    **Requires** an `Authorization` header with a valid JWT.
    """
    if not authorization:
        raise HTTPException(status_code=401, detail="Authorization header required")

    try:
        from auth.jwt_handler import JWTHandler
        from db.schema_discovery import SchemaDiscovery
        from db.supabase_client import SupabaseClient
    except ImportError as exc:
        logger.error("Schema dependencies not available: %s", exc)
        raise HTTPException(status_code=503, detail="Schema service unavailable")

    # Verify the JWT
    jwt_handler = JWTHandler(config.supabase_jwt_secret)
    try:
        jwt_handler.verify(authorization)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    if not SupabaseClient.is_initialized():
        SupabaseClient.initialize(config.supabase_url, config.supabase_key)

    schema = SchemaDiscovery(SupabaseClient.get())
    await schema.refresh()

    all_tables = schema.get_all_tables()
    return {
        "tables": all_tables,
        "table_count": schema.get_table_count(),
        "sample_tables": all_tables[:20],
    }


@app.get("/context")
async def get_user_context(
    config=Depends(get_config),
    authorization: Optional[str] = Header(None),
):
    """Return the hydrated user context.

    Useful for debugging context issues. **Requires authentication.**
    """
    if not authorization:
        raise HTTPException(status_code=401, detail="Authorization header required")

    try:
        from auth.jwt_handler import JWTHandler
        from context.hydrator import ContextHydrator
        from db.supabase_client import SupabaseClient
    except ImportError as exc:
        logger.error("Context dependencies not available: %s", exc)
        raise HTTPException(status_code=503, detail="Context service unavailable")

    jwt_handler = JWTHandler(config.supabase_jwt_secret)
    try:
        claims = jwt_handler.verify(authorization)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    if not SupabaseClient.is_initialized():
        SupabaseClient.initialize(config.supabase_url, config.supabase_key)

    hydrator = ContextHydrator(SupabaseClient.get())
    user_context = await hydrator.hydrate(
        claims.get("sub", ""),
        claims.get("org_id", ""),
    )

    return {
        "user_id": user_context.user_id,
        "org_id": user_context.org_id,
        "role": user_context.role,
        "properties": user_context.allowed_property_ids,
        "property_metadata": user_context.property_metadata,
    }


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main():
    """Run the HTTP server.

    Reads HOST and PORT from environment variables (with sensible defaults).
    This is the production entry-point used by Render / Docker.
    """
    config = _load_config()
    port = int(os.environ.get("PORT", str(config.port)))
    host = os.environ.get("HOST", config.host)

    logger.info("Starting Uvicorn on %s:%d", host, port)

    uvicorn.run(
        "server:app",
        host=host,
        port=port,
        reload=False,
        log_level="info",
        access_log=True,
    )


if __name__ == "__main__":
    main()
