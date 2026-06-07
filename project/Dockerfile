# Dockerfile for facility-voice-agent
# Deploys to Render as a Web Service
#
# Build:
#   docker build -t facility-voice-agent .
# Run:
#   docker run -p 8000:8000 --env-file .env facility-voice-agent

FROM python:3.12-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    gcc \
    libffi-dev \
    libssl-dev \
    && rm -rf /var/lib/apt/lists/*

# Install uv for fast dependency resolution
RUN pip install --no-cache-dir uv

# Copy dependency specification first (for layer caching)
COPY pyproject.toml ./
COPY src/ ./src/

# Install Python dependencies using uv
RUN uv pip install --system -e .

# Pre-download ML models so they are baked into the image.
# These are large downloads; doing them at build time avoids cold-start latency.
RUN python -c "from livekit.plugins import silero; silero.VAD.load()" || true
RUN python -c "from livekit.plugins.turn_detector.multilingual import MultilingualModel; MultilingualModel()" || true

# Expose the HTTP port.
# The application reads the actual port from the PORT env var at runtime.
EXPOSE 8000

# Health check -- Render uses this to determine container health.
# Matches the /health endpoint defined in src/server.py
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1

# Run the HTTP server.
# The agent worker is started separately (e.g. via a process manager like
# supervisord, or as a second Render service).
CMD ["python", "-m", "uvicorn", "src.server:app", "--host", "0.0.0.0", "--port", "8000"]
