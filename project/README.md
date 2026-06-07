# Facility Voice Agent

Real-time voice AI for facility management. Users speak naturally to query work
orders, invoices, properties, and tenant data. The agent translates speech into
structured database queries and speaks the results back -- all in a single
conversational flow.

## Architecture

```
+-------------------+     +---------------------+     +------------------+
|   Mobile App      |     |   LiveKit Cloud     |     |   Render (Docker)|
| (iOS / Android)   |---->|   (WebRTC + TURN)   |<--->|  FastAPI Server  |
|                   |     |                     |     |  + Agent Worker  |
+-------------------+     +---------------------+     +--------+---------+
                                                               |
                                              +----------------v----------------+
                                              |                                  |
                                              |  +-----------+   +-----------+  |
                                              |  | Deepgram  |   |  Google   |  |
                                              |  |  (STT)    |   |  Gemini   |  |
                                              |  +-----------+   +-----------+  |
                                              |                                  |
                                              |  +-----------+   +-----------+  |
                                              |  | Supabase  |   |  LiveKit  |  |
                                              |  |  (DB/JWT) |   |   (SDK)   |  |
                                              |  +-----------+   +-----------+  |
                                              +----------------------------------+
```

### Data Flow

1. **User speaks** into the mobile app
2. **LiveKit** streams audio to the agent worker via WebRTC
3. **Deepgram** transcribes speech to text (STT)
4. **Gemini** (Google AI) processes the text, decides which tools to call
5. **Supabase** executes SQL queries and returns results
6. **Gemini** synthesizes a natural language response
7. **Cartesia (TTS)** speaks the response back to the user

## Prerequisites

| Requirement | Version | Purpose |
|-------------|---------|---------|
| Python | 3.12+ | Runtime |
| `uv` | latest | Package manager |
| LiveKit Cloud account | -- | WebRTC infrastructure |
| Deepgram account | -- | Speech-to-text |
| Google AI Studio key | -- | LLM (Gemini) |
| Supabase project | -- | Database + Auth |
| Render account | -- | Hosting |

## Installation

### 1. Clone and enter the repository

```bash
git clone <your-repo-url>
cd facility-voice-agent
```

### 2. Install dependencies with uv

```bash
# Install uv if you don't have it
curl -LsSf https://astral.sh/uv/install.sh | sh

# Create virtual environment and install dependencies
uv venv
source .venv/bin/activate   # Linux/macOS
# .venv\Scripts\activate    # Windows

uv pip install -e .
```

### 3. Download ML model files

```bash
python -c "from livekit.plugins import silero; silero.VAD.load()"
python -c "from livekit.plugins.turn_detector.multilingual import MultilingualModel; MultilingualModel()"
```

### 4. Configure environment variables

```bash
cp .env.example .env
# Edit .env with your real credentials
```

Required environment variables:

| Variable | Description | Example |
|----------|-------------|---------|
| `LIVEKIT_URL` | LiveKit Cloud URL | `wss://facility-agent-xxxx.livekit.cloud` |
| `LIVEKIT_API_KEY` | LiveKit API key | `APIxxxxxxxx` |
| `LIVEKIT_API_SECRET` | LiveKit API secret | `xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx` |
| `DEEPGRAM_API_KEY` | Deepgram API key | `xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx` |
| `GOOGLE_API_KEY` | Google AI Studio key | `AIzaSyxxxxxxxxxxxxxxxxxxxxxxxx` |
| `SUPABASE_URL` | Supabase project URL | `https://xxxxxx.supabase.co` |
| `SUPABASE_KEY` | Supabase service role key | `eyJ...` |
| `SUPABASE_JWT_SECRET` | Supabase JWT secret (base64) | `base64:xxxxxxxx...` |
| `HOST` | Server bind address | `0.0.0.0` |
| `PORT` | Server port (**never hardcode 8001**) | `8000` |

## Running Locally

### Start the HTTP server

```bash
python -m uvicorn src.server:app --host 0.0.0.0 --port 8000 --reload
```

### Start the agent worker (in another terminal)

```bash
python -m src.agent
```

### Verify the server is running

```bash
curl http://localhost:8000/health
```

Expected response:
```json
{
  "status": "healthy",
  "timestamp": "2026-01-15T10:30:00+00:00",
  "version": "0.1.0"
}
```

### View API documentation

Open http://localhost:8000/docs in your browser for interactive Swagger UI.

## Testing with LiveKit Agent Console

1. Start both the HTTP server and agent worker locally
2. Open the [LiveKit Agent Console](https://agents.livekit.io/)
3. Connect to your LiveKit Cloud project
4. Join a room -- the agent should automatically connect
5. Speak a query like:
   - "How many open work orders does property 123 have?"
   - "Show me invoices from last month"
   - "What properties are in organization ABC?"

## API Endpoints

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `GET` | `/health` | No | Health check for Render |
| `GET` | `/health/ready` | No | Readiness probe |
| `POST` | `/token` | No | Generate a LiveKit room token |
| `POST` | `/webhook/livekit` | No | Receive LiveKit event webhooks |
| `GET` | `/schema` | Yes (JWT) | Database schema summary |
| `GET` | `/context` | Yes (JWT) | Hydrated user context (debug) |
| `GET` | `/docs` | No | Swagger UI (auto-generated) |
| `GET` | `/redoc` | No | ReDoc documentation |

### POST /token

Generate a LiveKit room token for the mobile app.

**Request body:**
```json
{
  "user_id": "user-123",
  "org_id": "org-456",
  "room_name": "optional-custom-room"
}
```

**Response:**
```json
{
  "token": "eyJhbGciOiJIUzI1NiIs...",
  "url": "wss://facility-agent-xxxx.livekit.cloud",
  "room": "facility-org-456"
}
```

### POST /webhook/livekit

Receive LiveKit webhook events. The payload follows
[LiveKit's webhook format](https://docs.livekit.io/realtime/server/webhooks/).

### GET /schema

Return a summary of the discovered database schema. Requires an
`Authorization: Bearer <jwt>` header.

**Response:**
```json
{
  "tables": ["invoices", "organizations", "properties", "users", "work_orders"],
  "table_count": 5,
  "sample_tables": ["invoices", "organizations", "properties"]
}
```

## Deployment to Render

### Step 1: Create a Blueprint

1. Push your code to GitHub
2. In Render dashboard, click **New +** > **Blueprint**
3. Connect your GitHub repository
4. Render reads `render.yaml` automatically

### Step 2: Add Secret Environment Variables

In the Render dashboard for your service, go to **Environment** and add:

```
LIVEKIT_URL=wss://your-project.livekit.cloud
LIVEKIT_API_KEY=APIxxxxxxxx
LIVEKIT_API_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
DEEPGRAM_API_KEY=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
GOOGLE_API_KEY=AIzaSyxxxxxxxxxxxxxxxxxxxxxxxx
SUPABASE_URL=https://xxxxxx.supabase.co
SUPABASE_KEY=eyJ...
SUPABASE_JWT_SECRET=base64:xxxxxxxx...
```

### Step 3: Deploy

Render automatically deploys on every push to `main`. The first deploy
takes ~3-5 minutes (Docker build + model download).

### Step 4: Verify

```bash
curl https://your-service.onrender.com/health
```

## Troubleshooting

### Server starts but mobile app cannot connect

| Symptom | Cause | Fix |
|---------|-------|-----|
| `Connection refused` | Wrong port | Ensure `PORT` env var matches the port Uvicorn binds to. Default is 8000. **Never use 8001.** |
| CORS errors in browser | CORS not configured | CORS is set to `allow_origins=["*"]` in development. In production, set specific origins. |
| `401 Unauthorized` on /schema | Missing auth header | Always pass `Authorization: Bearer <token>` for protected endpoints. |
| `Invalid token` | Base64 secret not decoded | The `JWTHandler` must base64-decode the Supabase JWT secret before verifying. |
| Slow first response | Cold start | ML models are pre-downloaded at build time in Dockerfile. Ensure the `RUN python -c "..."` lines execute successfully. |

### Common Environment Variable Issues

```bash
# Check PORT is set correctly (should be 8000, never 8001)
echo $PORT

# Verify all required vars are present
python -c "
import os
required = ['LIVEKIT_URL', 'LIVEKIT_API_KEY', 'LIVEKIT_API_SECRET',
            'DEEPGRAM_API_KEY', 'GOOGLE_API_KEY', 'SUPABASE_URL',
            'SUPABASE_KEY', 'SUPABASE_JWT_SECRET']
missing = [v for v in required if not os.environ.get(v)]
if missing:
    print(f'MISSING: {missing}')
else:
    print('All required env vars are set')
"
```

### Docker build fails

```bash
# Build with no cache to rule out layer issues
docker build --no-cache -t facility-voice-agent .

# Check the ML model download step
docker build --progress=plain -t facility-voice-agent . 2>&1 | grep -E "(VAD|turn_detector|ERROR)"
```

## Project Structure

```
.
├── Dockerfile              # Docker image for Render
├── render.yaml             # Render Blueprint specification
├── pyproject.toml          # Python dependencies
├── .env.example            # Template for env vars
├── README.md               # This file
├── src/
│   ├── __init__.py
│   ├── server.py           # FastAPI HTTP server (this branch)
│   ├── agent.py            # LiveKit agent worker (entry point)
│   ├── pipeline.py         # Voice pipeline orchestration
│   ├── config.py           # Configuration / env var loader
│   ├── auth/
│   │   ├── __init__.py
│   │   └── jwt_handler.py  # JWT verification (base64-aware)
│   ├── db/
│   │   ├── __init__.py
│   │   ├── supabase_client.py   # Supabase connection
│   │   └── schema_discovery.py  # Auto-discover DB schema
│   ├── context/
│   │   ├── __init__.py
│   │   └── hydrator.py     # User context hydration
│   └── tools/
│       ├── __init__.py
│       ├── date_utils.py   # Natural language date parsing
│       └── sql_executor.py # SQL generation + execution
└── tests/
    ├── __init__.py
    ├── test_auth.py            # JWT auth tests
    ├── test_date_utils.py      # Date parsing tests
    └── test_schema_discovery.py # Schema discovery tests
```

## License

Proprietary -- all rights reserved.
