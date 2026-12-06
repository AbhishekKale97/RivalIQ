# RivalIQ – AI-Powered Sports Rivalry Companion

**Fans don't just follow the score. They follow the story behind the game.**

RivalIQ is an AI-powered sports companion that helps fans understand the backstory behind rivalries, arguments, heated exchanges, and trash talk between teams.

It connects important match moments with relevant historical context through short, source-backed story cards. Instead of searching through interviews, livestreams, social media posts, and old matches, fans can explore the story in one place.

**Live Prototype:** https://rival-iq-nine.vercel.app/

---

## The Problem

Sports rivalries often have a history that goes beyond what happens during a match.

A comment in an interview, a heated exchange during a livestream, a social media post, or an incident in an earlier match can explain why two teams have a rivalry.

However, this information is scattered across different platforms. Casual fans may watch a match without knowing the context behind these moments.

## The Solution

RivalIQ brings that missing context closer to the match.

It uses a curated knowledge base of real, sourced information to generate short rivalry story cards that help fans understand what happened and why it matters.

### Key Features

- **Rivalry Story Cards:** Short explanations of the history behind team rivalries and heated exchanges.
- **Match-Moment Context:** Connects relevant moments in recorded match videos with their backstories.
- **Source-Based Information:** Story cards are generated using a curated knowledge base containing sourced information.
- **Claim Transparency:** Information is labelled as "reported" or "claimed" to distinguish different types of statements.
- **No Guessing:** When relevant information is unavailable, RivalIQ communicates that instead of inventing a backstory.
- **Full Backstory:** Fans can explore the broader context behind a rivalry.
- **AI-Powered Q&A:** Fans can ask questions and explore information from the available knowledge base.
- **Multiple Sports:** Currently supports BGMI esports and cricket.
- **Data Studio:** Provides curator tools to manage sports data, tournaments, matches, and rivalry-related information.

## How It Works

1. Curated information about teams, matches, and rivalries is added to the knowledge base.
2. Relevant match moments are associated with the available rivalry context.
3. Gemini helps generate explanations using the available knowledge.
4. RivalIQ displays the context through short story cards.
5. Fans can explore the full backstory or ask follow-up questions.

The knowledge base acts as the source of information, helping prevent unsupported rivalry claims.

## Technology Stack

| Component | Technologies |
|---|---|
| Frontend | React, Vite |
| Backend | Python, FastAPI |
| AI | Google Gemini |
| Database | Supabase PostgreSQL |
| Data Storage | JSON-based knowledge base with Supabase persistence |
| Video Integration | YouTube IFrame API |
| Deployment | Vercel, Render |

## Project Architecture

```text
                 SPORTS FAN
                     |
                     v
              React Frontend
                     |
          +----------+----------+
          |                     |
          v                     v
      Match Center          Data Studio
          |                     |
          +----------+----------+
                     |
                     v
                FastAPI
                     |
          +----------+----------+
          |                     |
          v                     v
     Gemini AI             Knowledge Base
          |                     |
          |                Supabase
          |                     |
          +----------+----------+
                     |
                     v
              Story Cards
              and AI Q&A
```

## Running the Project Locally

### Prerequisites

- Node.js and npm
- Python 3.10 or later
- Google Gemini API key
- Supabase project (for Supabase-backed storage)

### 1. Clone the repository

```bash
git clone https://github.com/AbhishekKale97/RivalIQ.git
cd RivalIQ
```

### 2. Backend Setup

```bash
cd backend
python -m venv venv
```

Activate the virtual environment:

**Windows:**
```powershell
venv\Scripts\activate
```

**macOS/Linux:**
```bash
source venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Configure the backend environment variables using the provided `.env.example` file.

The backend uses the following configuration:

```env
KNOWLEDGE_BASE_STORAGE=supabase
SUPABASE_URL=your_supabase_project_url
SUPABASE_SERVICE_ROLE_KEY=your_supabase_secret_key
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
CORS_ORIGINS=http://localhost:5173
```

Use your own credentials. Never commit API keys or secret credentials to GitHub.

Start the backend:

```bash
uvicorn app.main:app --reload
```

### 3. Frontend Setup

Open another terminal:

```bash
cd frontend
npm install
```

Configure the frontend API URL according to the environment variable used by the frontend configuration.

Start the development server:

```bash
npm run dev
```

Open the local URL displayed by Vite in your browser.

## Data Studio

RivalIQ includes a separate Data Studio interface for managing the underlying sports knowledge base.

Access it through:

```text
http://localhost:5173/studio
```

The deployed version is available at:

https://rival-iq-nine.vercel.app/studio

Data Studio provides tools for managing tournaments, matches, and rivalry-related content through the existing curation workflow.

## Deployment

The current prototype is deployed using:

- **Frontend:** Vercel
- **Backend:** Render
- **Persistent Storage:** Supabase

**Live application:** https://rival-iq-nine.vercel.app/

**Data Studio:** https://rival-iq-nine.vercel.app/studio

## Current Scope and Limitations

RivalIQ is currently a working prototype.

- The current experience uses recorded match videos to demonstrate how rivalry story cards can appear alongside match moments.
- Automatic triggering from actual live match data is not implemented yet because a public live match data feed was not available.
- The intended product experience is to run alongside live matches and surface relevant story cards as key moments happen, using live match data.
- The quality and coverage of rivalry explanations depend on the information available in the curated knowledge base.

## Future Scope

- Integration with reliable live match data feeds.
- Automatic story-card triggering during live matches.
- Expansion to additional sports and tournaments.
- More comprehensive rivalry timelines and historical match context.
- Improved fan interaction and personalized sports storytelling.

## Author

**Abhishek Kale**

B.Tech – Artificial Intelligence and Data Science

GitHub: https://github.com/AbhishekKale97

---

*RivalIQ – Bringing the stories behind sports rivalries closer to the fans.*
