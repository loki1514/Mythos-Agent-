# Facility Voice Agent — Build Plan

## Overview
Build a production-ready Python facility management voice agent that deploys to Render, integrates with the existing FMS Supabase database (101 tables), and uses the LiveKit + Deepgram + Gemini real-time voice pipeline. All Cassandra errors are addressed proactively.

## Architecture
- **Voice Transport**: LiveKit Cloud (WebRTC) — sub-300ms pipeline
- **STT**: Deepgram Nova-3
- **TTS**: Deepgram Aura
- **LLM**: Gemini 2.5 Flash Lite
- **VAD**: Silero (local)
- **Turn Detection**: MultilingualModel (local)
- **Noise Cancellation**: LiveKit BVC
- **Database**: Supabase (existing FMS DB — 101 tables)
- **Deployment**: Render (Web Service)
- **Auth**: JWT verification with Supabase

## Stage 1: Project Foundation & Config
- Initialize Python project with uv
- Install livekit-agents[deepgram,google,silero,turn-detector], noise-cancellation, torch, python-dotenv, supabase-py, pyjwt
- Create .env template with all 5 keys
- Create .gitignore
- Project structure matching Render requirements

## Stage 2: Database Schema Integration
- Schema discovery module (learn from Error 16/17 — hardcoded 20-table whitelist)
- Dynamic schema introspection from Supabase
- SQL guard with dynamic table discovery (all 101 tables)
- Full schema injection into LLM context (learn from Error 16)
- Proper FK relationship handling (207 relationships)

## Stage 3: Authentication & Context Hydration
- JWT verification with proper base64 decoding (learn from Error 15)
- Multi-database awareness: FMS DB for properties/tickets/staff, correct DB for each query (learn from Error 11/14)
- Context hydration: fetch user's properties, roles from organization_memberships
- Property metadata resolution (learn from Error 19 — ETPL failure from empty context)

## Stage 4: Core Agent (Voice Pipeline)
- Build FacilityAgent class extending livekit.agents.Agent
- Integrate STT (Deepgram Nova-3), LLM (Gemini), TTS (Deepgram Aura), VAD (Silero), Turn Detection (MultilingualModel), Noise Cancellation (BVC)
- Facility management personality: brief, direct, professional
- Tool definitions for: query_tickets, create_ticket, query_staff, query_properties, query_ppm, query_vendors, query_energy, calculate_date (learn from Error 13 — date blindness)

## Stage 5: Tools & SQL Execution
- SQL executor with dynamic schema awareness
- SQL guard using actual introspected schema (not hardcoded whitelist)
- Tool calling with immediate execution (not "confirm first" pattern — learn from Error 15 part 1)
- Date parsing: "January", "this month", "last N days", ISO dates, "yesterday" (learn from Error 21/22)
- Consistent tool behavior between streaming and non-streaming paths (learn from Error 22)

## Stage 6: API Server (Render-Ready)
- FastAPI/uvicorn server (port from env, default 8000 — learn from Error 3)
- Health check endpoint
- Webhook endpoint for LiveKit room events
- CORS properly configured (learn from Error 4)
- All env vars loaded correctly (learn from Error 8)
- Proper Authorization header forwarding (learn from Error 7)

## Stage 7: Render Deployment Config
- render.yaml
- Dockerfile
- Start command configured
- Environment variable setup docs

## Stage 8: Integration Guide
- How to connect from mobile app
- LiveKit room creation API
- Token generation endpoint
- WebSocket connection flow

## Skill: vibecoding-general-swarm (all stages)
