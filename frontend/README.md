# RivalIQ – AI-Powered Esports Intelligence

> "Every fight has a story. Know yours."

RivalIQ is a dark-themed BGMI esports companion web application that connects in-game match moments with historical rivalries, drop-location disputes, player narratives, and tournament context.

## Architecture

- `frontend/` — React 19 + Vite dark esports dashboard, YouTube IFrame API player, interactive segment timeline, event-driven floating story notification engine, and **Ask RivalIQ** chat UI.
- `backend/` — FastAPI service (`GET /health`, `GET /api/stories`, `POST /api/chat`) powered by Gemini with strict grounding rules and an automatic demo fallback when `GEMINI_API_KEY` is not set.
- `backend/knowledge_base/` — Separated local JSON datasets (`tournaments.json`, `teams.json`, `matches.json`, `stories.json`) structured to scale across 16 tournament teams and multiple matches.

## Setup Instructions

### 1. FastAPI Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

Copy-Item .env.example .env
# Add your GEMINI_API_KEY in backend/.env (or leave blank to run in Demo Fallback mode)

uvicorn app.main:app --reload --port 8000
```

> Security note: `GEMINI_API_KEY` is read strictly on the backend from environment variables and is never exposed in frontend code.

### 2. React Frontend

```powershell
cd frontend
npm install
npm run dev
```

By default, Vite proxies `/api` and `/health` requests to `http://127.0.0.1:8000`. To point to a custom backend URL, set `VITE_API_BASE_URL` in `frontend/.env`.

If the FastAPI backend is not running, **Ask RivalIQ** automatically switches to a clearly labelled local JSON demo fallback so the UI continues working.

## Available Scripts

### Frontend (`frontend/`)
- `npm run dev` — Start the Vite development server
- `npm run build` — Build production bundle
- `npm run lint` — Run Oxlint checks
- `npm test` — Run Story Notification Engine tests

### Backend (`backend/`)
- `pytest tests` — Run FastAPI endpoint, grounding, and demo fallback tests
