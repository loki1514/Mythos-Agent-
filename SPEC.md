# Facility Voice Agent — SPEC.md

## 1. Project Overview

A real-time voice AI agent for facility management that deploys on Render, integrates with an existing FMS (Facility Management System) Supabase database, and uses the LiveKit + Deepgram + Gemini pipeline for sub-300ms voice conversations.

**Name**: `facility-voice-agent`
**Stack**: Python 3.12+, LiveKit Agents, Deepgram, Gemini, Supabase
**Deployment**: Render (Web Service)

---

## 2. Architecture

```
┌─────────────┐     WebRTC      ┌──────────────────────────────────────┐
│   Mobile    │◄───────────────►│     facility-voice-agent (Render)    │
│    App      │                 │                                      │
└─────────────┘                 │  ┌──────────┐    ┌──────────────┐   │
                                │  │ LiveKit  │◄──►│    Agent     │   │
                                │  │  Room    │    │   Pipeline   │   │
                                │  └──────────┘    └──────┬───────┘   │
                                │                         │            │
                                │  ┌──────────┐    ┌───────▼───────┐  │
                                │  │ Deepgram │    │   Gemini LLM  │  │
                                │  │STT + TTS │    │  (with tools) │  │
                                │  └──────────┘    └───────┬───────┘  │
                                │                         │            │
                                │  ┌──────────┐    ┌───────▼───────┐  │
                                │  │  Silero  │    │   Supabase    │  │
                                │  │   VAD    │    │   SQL Exec    │  │
                                │  └──────────┘    └───────────────┘  │
                                └──────────────────────────────────────┘
```

**Pipeline**: Microphone → LiveKit Room → BVC Noise Cancellation → Silero VAD → Deepgram STT (Nova-3) → Gemini LLM → Deepgram TTS (Aura) → Speaker

---

## 3. Project Structure

```
facility-voice-agent/
├── .env                          # Environment variables (never commit)
├── .env.example                  # Template for env vars
├── .gitignore
├── pyproject.toml               # Dependencies
├── README.md                     # Setup & deployment guide
├── render.yaml                   # Render deployment config
├── Dockerfile                    # Container for Render
├── src/
│   ├── __init__.py
│   ├── agent.py                  # Main agent: FacilityVoiceAgent + entrypoint
│   ├── config.py                 # Config loader, env var validation
│   ├── server.py                 # HTTP server: health, webhooks, token gen
│   ├── auth/
│   │   ├── __init__.py
│   │   └── jwt_handler.py        # JWT verify with proper base64 decode
│   ├── db/
│   │   ├── __init__.py
│   │   ├── supabase_client.py    # Supabase connection pool
│   │   ├── schema_discovery.py   # Dynamic schema introspection
│   │   ├── sql_guard.py          # Query validation against live schema
│   │   └── sql_executor.py       # Safe SQL execution
│   ├── context/
│   │   ├── __init__.py
│   │   └── hydrator.py           # User context: properties, role, org
│   ├── tools/
│   │   ├── __init__.py
│   │   ├── tool_registry.py      # Tool registration & dispatch
│   │   ├── query_database.py     # Generic SQL query tool
│   │   ├── create_ticket.py      # Ticket creation tool
│   │   ├── query_staff.py        # Staff/maintenance worker queries
│   │   ├── query_ppm.py          # Planned Preventive Maintenance queries
│   │   ├── query_vendors.py      # Vendor queries
│   │   ├── query_energy.py       # Energy data queries
│   │   └── date_utils.py         # Date parsing for natural language
│   └── llm/
│       ├── __init__.py
│       ├── system_prompt.py      # Facility agent system prompt builder
│       └── function_tools.py     # LLM function calling definitions
├── tests/
│   ├── __init__.py
│   ├── test_auth.py
│   ├── test_schema_discovery.py
│   ├── test_sql_guard.py
│   ├── test_hydrator.py
│   └── test_date_utils.py
```

---

## 4. Module Specifications

### 4.1 Config (`src/config.py`)

```python
@dataclass
class Config:
    # LiveKit
    livekit_url: str          # wss://...
    livekit_api_key: str
    livekit_api_secret: str
    # Deepgram
    deepgram_api_key: str
    # Google/Gemini
    google_api_key: str
    # Supabase (FMS database)
    supabase_url: str
    supabase_key: str          # service_role key
    supabase_jwt_secret: str   # For JWT verification, base64-encoded
    # Server
    port: int = 8000
    host: str = "0.0.0.0"
    # Agent
    max_output_tokens: int = 80
    language: str = "en-IN"
    
    @classmethod
    def from_env(cls) -> "Config": ...
```

### 4.2 Auth (`src/auth/jwt_handler.py`)

```python
def verify_jwt(token: str, jwt_secret_b64: str) -> dict:
    """
    Verify Supabase JWT. CRITICAL: The secret is base64-encoded,
    must decode before passing to pyjwt.
    
    Returns: dict with user_id, email, org_id, role
    Raises: jwt.InvalidTokenError
    """
    # 1. Strip "Bearer " prefix
    # 2. base64.b64decode(jwt_secret_b64) -> bytes
    # 3. jwt.decode(token, decoded_secret, algorithms=["HS256"])
    # 4. Extract claims
```

### 4.3 DB — Schema Discovery (`src/db/schema_discovery.py`)

```python
class SchemaDiscovery:
    """
    Dynamically introspect the Supabase/FMS database schema.
    No hardcoded table lists. Fetches ALL tables, columns, FKs on init.
    """
    
    async def refresh(self) -> None:
        """Query information_schema for full schema."""
        
    def get_all_tables(self) -> list[str]: ...
    
    def get_columns(self, table: str) -> list[dict]: ...
    
    def get_foreign_keys(self, table: str) -> list[dict]: ...
    
    def get_schema_description(self) -> str:
        """Generate LLM-friendly schema text for system prompt."""
        
    def is_valid_table(self, table: str) -> bool: ...
    
    def is_valid_column(self, table: str, column: str) -> bool: ...
```

### 4.4 DB — SQL Guard (`src/db/sql_guard.py`)

```python
class SQLGuard:
    """
    Validate SQL against live schema. No hardcoded whitelists.
    All validation uses SchemaDiscovery dynamically.
    """
    
    def validate(self, sql: str) -> tuple[bool, str]:
        """
        Returns: (is_valid, error_message)
        Checks: valid tables, valid columns, no destructive ops
        """
        
    def _is_read_only(self, sql: str) -> bool: ...
    
    def _extract_table_refs(self, sql: str) -> set[str]: ...
```

### 4.5 DB — SQL Executor (`src/db/sql_executor.py`)

```python
class SQLExecutor:
    """
    Execute validated SQL queries against Supabase.
    Uses supabase-py postgrest client.
    """
    
    async def execute(self, sql: str, params: dict = None) -> list[dict]:
        """Execute via Supabase RPC or direct query."""
        
    async def execute_raw(self, sql: str) -> list[dict]:
        """Execute raw SQL via supabase.rpc()."""
```

### 4.6 Context Hydrator (`src/context/hydrator.py`)

```python
class ContextHydrator:
    """
    Build user context from auth claims + database queries.
    Learns from Cassandra Error 6 (empty context) and Error 11 (wrong DB).
    """
    
    async def hydrate(self, user_id: str, org_id: str) -> UserContext:
        """
        1. Fetch user's organization_memberships -> role
        2. Fetch properties the user has access to
        3. Return UserContext with allowed_property_ids, role, org_id
        """
        
@dataclass
class UserContext:
    user_id: str
    org_id: str
    role: str                    # 'admin', 'manager', 'staff', 'tenant'
    allowed_property_ids: list[str]
    property_metadata: dict      # {property_id: {name, address, type}}
```

### 4.7 Tools (`src/tools/`)

Each tool is an async function with a FunctionTool schema for the LLM.

```python
# src/tools/tool_registry.py
class ToolRegistry:
    def __init__(self, db: SQLExecutor, schema: SchemaDiscovery): ...
    
    def get_tools(self) -> list[FunctionTool]: ...
    
    async def execute(self, tool_name: str, arguments: dict) -> dict: ...
```

**Tools**:
- `query_database`: Generic SQL query with natural language. Params: {query_description, table_hint, filters}
- `create_ticket`: Create a maintenance ticket. Params: {property_id, category, description, priority, location}
- `query_staff`: Query maintenance staff availability/skills. Params: {skill, property_id, date}
- `query_ppm`: Query PPM schedules. Params: {property_id, asset_type, date_range}
- `query_vendors`: Query vendor information. Params: {service_type, property_id}
- `query_energy`: Query energy consumption data. Params: {property_id, date_range, granularity}
- `get_current_datetime`: Returns current date/time (learn from Error 13 — date blindness)

### 4.8 Date Utils (`src/tools/date_utils.py`)

```python
def parse_natural_date(text: str, reference: datetime = None) -> dict:
    """
    Parse natural language date expressions.
    Handles: "January", "this month", "last 7 days", "yesterday", ISO dates.
    Returns: {start_date, end_date, parsed_phrase}
    """
    
def get_current_datetime() -> dict:
    """Return current datetime info for LLM context."""
```

### 4.9 System Prompt (`src/llm/system_prompt.py`)

```python
def build_system_prompt(user_context: UserContext, schema_description: str) -> str:
    """
    Build the facility agent system prompt.
    
    Rules (learned from Cassandra errors):
    - Be direct and concise. No verbose markdown formatting.
    - Use tools immediately when user intent is clear. Don't ask "Shall I proceed?"
    - Use get_current_datetime for any date-related queries.
    - Reference properties by their short name, not UUID.
    - Include schema description for ALL 101 tables.
    - Filter queries by allowed_property_ids from user context.
    """
```

### 4.10 Main Agent (`src/agent.py`)

```python
class FacilityVoiceAgent(Agent):
    """
    The voice agent. Handles STT → LLM → TTS pipeline via LiveKit.
    """
    
    def __init__(self, config: Config): ...
    
    async def on_enter(self): ...
    
    async def on_user_turn(self, turn): ...
    
    # Personality: brief, professional, facility-management focused

async def entrypoint(ctx: JobContext):
    """LiveKit entrypoint function."""
    # 1. Connect to room
    # 2. Extract user info from token metadata
    # 3. Hydrate user context
    # 4. Build system prompt with schema
    # 5. Start AgentSession with pipeline
    # 6. Generate greeting

if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint))
```

### 4.11 HTTP Server (`src/server.py`)

```python
# FastAPI server running alongside the agent worker
app = FastAPI(title="Facility Voice Agent")

@app.get("/health")
async def health_check(): ...

@app.post("/webhook/livekit")
async def livekit_webhook(payload: dict): ...

@app.post("/token")
async def generate_token(request: TokenRequest): 
    """Generate LiveKit room token for a user."""
    
@app.get("/schema")
async def get_schema_summary():
    """Return discovered schema summary."""
```

---

## 5. Dependencies (pyproject.toml)

```toml
[project]
name = "facility-voice-agent"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "livekit-agents[deepgram,google,silero,turn-detector]>=1.5.14",
    "livekit-plugins-noise-cancellation>=0.2.5",
    "python-dotenv>=1.0.0",
    "torch>=2.12.0",
    "supabase>=2.0.0",
    "pyjwt>=2.8.0",
    "cryptography>=42.0.0",
    "fastapi>=0.110.0",
    "uvicorn[standard]>=0.27.0",
    "python-multipart>=0.0.9",
    "pydantic>=2.6.0",
    "httpx>=0.27.0",
]
```

---

## 6. Environment Variables

```bash
# LiveKit (cloud.livekit.io)
LIVEKIT_URL=wss://your-project.livekit.cloud
LIVEKIT_API_KEY=APIxxxxxxxx
LIVEKIT_API_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxx

# Deepgram (console.deepgram.com)
DEEPGRAM_API_KEY=xxxxxxxxxxxxxxxx

# Google AI Studio (aistudio.google.com)
GOOGLE_API_KEY=xxxxxxxxxxxxxxxx

# Supabase (FMS project)
SUPABASE_URL=https://xvucakstcmtfoanmgcql.supabase.co
SUPABASE_KEY=service_role_key_here
SUPABASE_JWT_SECRET=base64_encoded_jwt_secret_here

# Server
PORT=8000
HOST=0.0.0.0
```

---

## 7. Deployment (Render)

- **Type**: Web Service
- **Runtime**: Docker
- **Plan**: Standard (for WebRTC + model inference)
- **Health Check**: `/health`
- **Start Command**: `uv run python src/server.py` (HTTP) + worker management
- **Environment**: All vars from .env.example

---

## 8. Critical Anti-Errors (Learned from Cassandra)

1. **Schema**: Dynamic discovery, no hardcoded 20-table whitelist
2. **Auth**: Base64-decode JWT secret before verification
3. **Context**: Always hydrate with real DB queries, never return empty
4. **DB Routing**: FMS DB for properties/tickets/staff, correct DB per query
5. **Port**: Default 8000, never hardcode 8001
6. **Dates**: Always inject current_datetime into context; parse "January" etc.
7. **Tool Calling**: Execute immediately on clear intent, no "confirm" dance
8. **Streaming**: Same validation logic in streaming and non-streaming paths
9. **SQL Guard**: Validate against live schema, not hardcoded list
10. **Verbose Output**: Keep responses concise, no markdown formatting in voice

---

## 9. Test Strategy

- Unit tests for: auth, schema discovery, SQL guard, hydrator, date utils
- Integration test: full pipeline with mocked LiveKit
- Manual test: connect via LiveKit Agent Console
