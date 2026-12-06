# RivalIQ FastAPI Backend

AI-Powered Esports Intelligence API serving grounded BGMI story context and Gemini-powered Q&A (with an automatic demo fallback when `GEMINI_API_KEY` is not configured).

## Architecture

- `app/main.py` — FastAPI application (`GET /health`, `GET /api/stories`, `POST /api/chat`, `GET /api/kb/sports`, `GET /api/kb/incidents`, `GET /api/kb/encounters`, `GET /api/matches/{match_id}/encounters`, `GET /api/encounters/{encounter_id}/backstory`, `POST /api/encounters/match`, `POST /api/ingestion/extract`, `GET /api/ingestion/candidates`, `POST /api/ingestion/candidates/{candidate_id}/approve`, `POST /api/ingestion/candidates/{candidate_id}/reject`, plus Phase 6 `/api/tournaments`, `/api/matches`, and `/api/manage/*` curation routes)
- `app/config.py` — Environment configuration (`GEMINI_API_KEY`, `GEMINI_MODEL`, `CORS_ORIGINS`, `KNOWLEDGE_BASE_STORAGE`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`)
- `app/kb_storage.py` — Knowledge-base storage abstraction supporting `local` JSON files and persistent `supabase` PostgreSQL storage (`knowledge_base_documents` table with startup seeding and no silent local fallback)
- `app/knowledge_service.py` — Story & Ask RivalIQ loader/retriever (independent from API and UI)
- `app/universal_models.py` & `app/universal_kb_service.py` — Phase 1 Universal Rivalry Knowledge Base validation & multi-sport retrieval (`sport_id`, `team_id`, `person_id`, `match_id`, tournaments)
- `app/encounter_matching_service.py` — Phase 2 Encounter Matching Engine (relevance scoring, third-party filtering, `show_card` gating, story caching)
- `app/story_intelligence_service.py` — Phase 4 Rivalry Story Intelligence Engine (5-category relevance classification, evidence safeguards, chronology grouping, and 40–60 word Gemini + deterministic story composition)
- `app/ingestion_models.py` & `app/ingestion_service.py` — Phase 3 Source-Based Knowledge Ingestion (URL fetch, Gemini extraction, pending review queue in `pending_ingestion.json`, and approve/reject persistence)
- `app/management_service.py` — Phase 6 Tournament, Match, & Curated Encounter management, validation, duplicate checks, approval workflow, and story cache invalidation
- `app/gemini_service.py` — Grounded Gemini integration + demo fallback
- `knowledge_base/` — Separated local JSON datasets:
  - Universal entities: `sports.json`, `teams.json`, `people.json`, `incidents.json`, `sources.json`, `encounters.json`
  - Tournament/story compatibility: `tournaments.json`, `matches.json`, `stories.json`

## Setup

1. Create and activate a virtual environment (recommended) or use Python 3.12+:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

2. Configure environment variables:

```powershell
Copy-Item .env.example .env
# Edit .env and add your GEMINI_API_KEY (leave blank to test Demo Fallback mode)
```

3. Run the FastAPI server:

```powershell
uvicorn app.main:app --reload --port 8000
```

4. Run backend tests:

```powershell
pytest tests
```

## Endpoints

- `GET /health` — Service health, active mode (`gemini` or `demo-fallback`), and loaded KB stats
- `GET /api/stories` — Structured story entries and suggested questions (supports `?match_id=...&team_id=...&classification=...`)
- `POST /api/chat` — Accepts `{ "question": "...", "match_id": "bgms-s5-gf-d1-m6" }` and returns a grounded answer with source references
- `GET /api/matches/{match_id}/encounters` — Returns chronologically ordered encounters and cached story cards for a match
- `GET /api/encounters/{encounter_id}/backstory` — Evaluates a stored encounter against the Universal KB and returns `show_card`, matched incidents, sources, attribution labels, and a 40–60 word story card
- `POST /api/encounters/match` — Evaluates an encounter by `encounter_id` or inline `{ sport_id, match_id, involved_teams, involved_players }`
- `POST /api/ingestion/extract` — Fetches an accessible source URL and extracts pending candidate incidents via Gemini
- `GET /api/ingestion/candidates` — Lists pending/approved/rejected extracted candidates
- `POST /api/ingestion/candidates/{candidate_id}/approve` — Approves and persists a candidate incident into the Universal Knowledge Base
- `POST /api/ingestion/candidates/{candidate_id}/reject` — Rejects a candidate incident without modifying the live knowledge base
- `GET /api/manage/catalog` — Returns registered sports, teams, people, incidents, sources, tournaments, matches, and encounters for curation UI
- `GET /api/tournaments` & `POST /api/tournaments` — Lists and creates multi-sport tournaments
- `GET /api/tournaments/{tournament_id}/matches` & `POST /api/tournaments/{tournament_id}/matches` (`POST /api/matches`) — Lists and creates matches associated with a tournament
- `GET /api/manage/encounters` & `POST /api/manage/encounters` — Lists pending/approved/rejected encounters and creates validated pending encounters
- `POST /api/manage/encounters/{encounter_id}/validate` — Validates participants, timestamps, incidents, sources, and duplicates
- `POST /api/manage/encounters/{encounter_id}/approve` & `/reject` — Publishes or excludes encounters from `GET /api/matches/{match_id}/encounters`
- `POST /api/manage/encounters/{encounter_id}/link-incidents` — Updates incident/source links and invalidates cached story cards

## Production Persistence (Supabase PostgreSQL)

1. Run [supabase_schema.sql](supabase_schema.sql) in your Supabase SQL Editor to create `public.knowledge_base_documents` with Row Level Security enabled and anonymous/authenticated writes blocked.
2. Configure backend environment variables on your host:
   - `KNOWLEDGE_BASE_STORAGE=supabase`
   - `SUPABASE_URL=https://<your-project>.supabase.co`
   - `SUPABASE_SERVICE_ROLE_KEY=<your-service-role-key>` (server-side only; never expose to frontend)
   - `GEMINI_API_KEY=<your-gemini-key>`
   - `CORS_ORIGINS=https://<your-frontend-domain>`
3. Start the server with `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. On first startup, missing document rows are automatically seeded from `knowledge_base/*.json` without overwriting any rows already stored in Supabase.
