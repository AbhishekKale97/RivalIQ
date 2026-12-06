import logging
from typing import Optional
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .encounter_matching_service import EncounterMatchingService
from .gemini_service import CompanionAIService
from .ingestion_models import (
    CandidateActionResponse,
    CandidateListResponse,
    SourceIngestionRequest,
    SourceIngestionResponse,
)
from .ingestion_service import KnowledgeIngestionService
from .kb_storage import StorageError, create_kb_storage
from .knowledge_service import KnowledgeBaseService
from .management_service import ConflictError, TournamentEncounterManagementService
from .models import ChatRequest, ChatResponse, HealthResponse, StoriesResponse, StoryEntry
from .universal_kb_service import UniversalKnowledgeBaseService
from .universal_models import (
    CurationStatus,
    EncounterBackstoryResponse,
    EncounterCreateRequest,
    EncounterMatchRequest,
    EncounterMatchResponse,
    EncounterReviewRequest,
    EncounterValidationResult,
    IncidentLinkRequest,
    IncidentQueryResponse,
    ManagedEncounterResponse,
    ManagementCatalogResponse,
    MatchCreateRequest,
    MatchCreateResponse,
    MatchEncountersTimelineResponse,
    SportRecord,
    TournamentCreateRequest,
    TournamentDetailResponse,
    TournamentRecord,
    TournamentSummary,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("rivaliq.api")

initial_settings = get_settings()
kb_storage = create_kb_storage(initial_settings)
if initial_settings.knowledge_base_storage == "supabase":
    kb_storage.seed_missing_docs(initial_settings.knowledge_base_dir)

knowledge_base = KnowledgeBaseService(initial_settings.knowledge_base_dir, storage=kb_storage)
universal_kb = UniversalKnowledgeBaseService(initial_settings.knowledge_base_dir, storage=kb_storage)
encounter_matcher = EncounterMatchingService(universal_kb)
ingestion_service = KnowledgeIngestionService(
    initial_settings,
    universal_kb,
    on_kb_updated=encounter_matcher.invalidate_cache,
)
management_service = TournamentEncounterManagementService(
    universal_kb,
    encounter_matcher,
    on_kb_updated=knowledge_base.reload,
)
ai_service = CompanionAIService(
    initial_settings,
    knowledge_base,
    universal_kb=universal_kb,
)


def _run_managed(fn):
    try:
        return fn()
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except StorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

logger.info(
    "RivalIQ backend initialized | env_file_exists=%s | storage=%s | gemini_configured=%s | model=%s | universal_incidents=%d",
    initial_settings.env_file_exists,
    kb_storage.mode,
    initial_settings.gemini_configured,
    initial_settings.gemini_model,
    len(universal_kb.incidents),
)

app = FastAPI(
    title="RivalIQ API",
    description="AI-Powered Universal Sports & Esports Rivalry Intelligence backend for RivalIQ",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=initial_settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    current_settings = get_settings()
    ai_service.settings = current_settings
    counts = knowledge_base.get_summary_counts()
    return HealthResponse(
        status="ok",
        service="RivalIQ FastAPI Backend",
        mode="gemini" if current_settings.gemini_configured else "demo-fallback",
        storage_mode=kb_storage.mode,
        gemini_configured=current_settings.gemini_configured,
        model=current_settings.gemini_model,
        tournament_capacity=counts["tournament_capacity"],
        loaded_teams=counts["loaded_teams"],
        loaded_matches=counts["loaded_matches"],
        loaded_stories=counts["loaded_stories"],
    )


_CLAIM_TYPE_MAP = {
    "attributed_claim": "attributed_claim",
    "attributed_proposal": "attributed_proposal",
    "unverified_information": "clarification",
    "verified_fact": "reported_fact",
    "reported_event": "reported_fact",
}

_CATEGORY_LABEL_MAP = {
    "match_confrontation": "Match Event",
    "livestream_statement": "Attributed Statement",
    "interview_statement": "Interview Statement",
    "banter": "Banter Highlight",
    "territorial_dispute": "Rivalry Context",
    "social_media_post": "Community Post",
}

_MATCH_SUGGESTED_QUESTIONS = {
    "bgmi-bmsd-gf-d3-m6": [
        "Why did Aadi say Nebula targeted Team SouL?",
        "How did Sid respond to Aadi's poaching claims?",
        "Did Team SouL still win BMSD 2026?",
    ],
    "bgmi-miramar-pecado-rntx-vasista": [
        "Which match did RNTX vs Vasista's Pecado banter happen in?",
        "Is 'Welcome to Pecado' spoken dialogue or a highlight title?",
        "What happened between RNTX and Vasista in BMPS 2026?",
    ],
    "bgt-2024-test4-aus-ind": [
        "Why did Virat Kohli bump shoulders with Sam Konstas on Boxing Day?",
        "What ICC sanction did Virat Kohli receive for the Konstas clash?",
        "What did Ricky Ponting and Ravi Shastri say about the MCG collision?",
    ],
    "ipl-2023-m43-rcb-lsg": [
        "What happened between Virat Kohli and Naveen-ul-Haq in the 17th over?",
        "Why did Virat Kohli and Gautam Gambhir argue after the RCB vs LSG match?",
        "What IPL Code of Conduct fines did Kohli, Gambhir, and Naveen receive?",
    ],
    "ipl-2014-m27-mi-rcb": [
        "Why did Kieron Pollard throw his bat near Mitchell Starc in IPL 2014?",
        "How did the umpires and Chris Gayle intervene during MI vs RCB?",
        "What penalties did match referee Andy Pycroft give Starc and Pollard?",
    ],
}


def _universal_stories_for_match(
    match_id: str,
    team_id: Optional[str] = None,
    classification: Optional[str] = None,
) -> tuple[list[StoryEntry], Optional[str]]:
    approved_encs = universal_kb.get_encounters_for_match(match_id, include_unapproved=False)
    if not approved_encs:
        return [], None

    match_meta = universal_kb.get_match_metadata(match_id) or {}
    tournament_name = (
        match_meta.get("tournament")
        or approved_encs[0].tournament_name
        or None
    )
    seen_inc_ids: set[str] = set()
    entries: list[StoryEntry] = []

    for enc in approved_encs:
        for inc_id in enc.related_incident_ids:
            if inc_id in seen_inc_ids:
                continue
            inc = universal_kb.incidents_by_id.get(inc_id)
            if inc is None:
                continue
            if team_id and team_id not in inc.involved_teams:
                continue
            claim_type = _CLAIM_TYPE_MAP.get(inc.attribution_type, "reported_fact")
            if classification and claim_type != classification:
                continue
            seen_inc_ids.add(inc_id)
            hydrated = universal_kb.hydrate_incident(inc)
            primary_src = hydrated.sources[0] if hydrated.sources else None
            source_dict = {
                "title": primary_src.title if primary_src else inc.title,
                "origin": primary_src.publisher if primary_src else "RivalIQ Knowledge Base",
                "url": (primary_src.url or "") if primary_src else "",
            }
            entries.append(
                StoryEntry(
                    story_id=inc.incident_id,
                    tournament_id=enc.tournament_id or str(match_meta.get("tournament_id") or "unknown"),
                    match_id=match_id,
                    teams=[
                        universal_kb.teams_by_id[tid].name
                        for tid in inc.involved_teams
                        if tid in universal_kb.teams_by_id
                    ],
                    title=inc.title,
                    category=_CATEGORY_LABEL_MAP.get(inc.incident_type, inc.incident_type.replace("_", " ").title()),
                    claim_type=claim_type,
                    status_label=inc.verification_status,
                    summary=inc.short_summary,
                    details=inc.detailed_context,
                    source=source_dict,
                )
            )
    return entries, tournament_name


@app.get("/api/stories", response_model=StoriesResponse)
def list_stories(
    match_id: Optional[str] = Query(default=None),
    team_id: Optional[str] = Query(default=None),
    classification: Optional[str] = Query(default=None),
) -> StoriesResponse:
    stories = knowledge_base.get_stories(
        match_id=match_id,
        team_id=team_id,
        classification=classification,
    )
    counts = knowledge_base.get_summary_counts()
    tournament_name = (
        knowledge_base.tournaments[0]["stage"]
        if knowledge_base.tournaments
        else "BGMS Season 5 Grand Finals"
    )
    suggested_questions = knowledge_base.suggested_questions

    if match_id and not stories:
        universal_stories, uni_tournament = _universal_stories_for_match(
            match_id=match_id,
            team_id=team_id,
            classification=classification,
        )
        if universal_stories:
            stories = universal_stories
            if uni_tournament:
                tournament_name = uni_tournament
            suggested_questions = _MATCH_SUGGESTED_QUESTIONS.get(match_id, [])

    return StoriesResponse(
        tournament=tournament_name,
        max_teams=counts["tournament_capacity"],
        loaded_teams=counts["loaded_teams"],
        suggested_questions=suggested_questions,
        stories=stories,
    )


@app.get("/api/kb/sports", response_model=list[SportRecord])
def list_universal_sports() -> list[SportRecord]:
    return universal_kb.sports


@app.get("/api/kb/incidents", response_model=IncidentQueryResponse)
def query_universal_incidents(
    sport_id: Optional[str] = Query(default=None),
    team_id: Optional[str] = Query(default=None),
    team_ids: Optional[str] = Query(default=None, description="Comma-separated team IDs or names"),
    person_id: Optional[str] = Query(default=None),
    verification_status: Optional[str] = Query(default=None),
) -> IncidentQueryResponse:
    parsed_team_ids = (
        [t.strip() for t in team_ids.split(",") if t.strip()]
        if team_ids
        else None
    )
    incidents = universal_kb.get_incidents(
        sport_id=sport_id,
        team_id=team_id,
        team_ids=parsed_team_ids,
        person_id=person_id,
        verification_status=verification_status,
    )
    return IncidentQueryResponse(
        count=len(incidents),
        filters={
            "sport_id": sport_id,
            "team_id": team_id,
            "team_ids": team_ids,
            "person_id": person_id,
            "verification_status": verification_status,
        },
        incidents=incidents,
    )


@app.get("/api/kb/encounters", response_model=list[EncounterBackstoryResponse])
def query_match_encounters(
    match_id: Optional[str] = Query(default=None),
    encounter_id: Optional[str] = Query(default=None),
) -> list[EncounterBackstoryResponse]:
    return universal_kb.get_encounter_backstory(
        match_id=match_id,
        encounter_id=encounter_id,
    )


@app.get("/api/matches/{match_id}/encounters", response_model=MatchEncountersTimelineResponse)
def get_match_encounters(match_id: str) -> MatchEncountersTimelineResponse:
    return encounter_matcher.get_match_encounters_timeline(
        match_id=match_id,
        use_gemini_story=True,
    )


@app.get("/api/encounters/{encounter_id}/backstory", response_model=EncounterMatchResponse)
def get_encounter_matched_backstory(encounter_id: str) -> EncounterMatchResponse:
    return encounter_matcher.match_encounter(
        EncounterMatchRequest(encounter_id=encounter_id),
        use_gemini_story=True,
    )


@app.post("/api/encounters/match", response_model=EncounterMatchResponse)
def match_encounter_backstory(payload: EncounterMatchRequest) -> EncounterMatchResponse:
    return encounter_matcher.match_encounter(payload)


@app.post("/api/ingestion/extract", response_model=SourceIngestionResponse)
async def extract_incidents_from_source(payload: SourceIngestionRequest) -> SourceIngestionResponse:
    ingestion_service.settings = get_settings()
    try:
        return await ingestion_service.ingest_source(payload)
    except StorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/ingestion/candidates", response_model=CandidateListResponse)
def list_ingestion_candidates(
    review_status: Optional[str] = Query(default=None),
) -> CandidateListResponse:
    return _run_managed(lambda: ingestion_service.list_candidates(review_status=review_status))


@app.post("/api/ingestion/candidates/{candidate_id}/approve", response_model=CandidateActionResponse)
def approve_ingestion_candidate(candidate_id: str) -> CandidateActionResponse:
    try:
        return ingestion_service.approve_candidate(candidate_id)
    except StorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/ingestion/candidates/{candidate_id}/reject", response_model=CandidateActionResponse)
def reject_ingestion_candidate(candidate_id: str) -> CandidateActionResponse:
    try:
        return ingestion_service.reject_candidate(candidate_id)
    except StorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/manage/catalog", response_model=ManagementCatalogResponse)
def get_management_catalog() -> ManagementCatalogResponse:
    return management_service.get_catalog()


@app.get("/api/tournaments", response_model=list[TournamentSummary])
def list_tournaments(sport_id: Optional[str] = Query(default=None)) -> list[TournamentSummary]:
    return management_service.list_tournaments(sport_id=sport_id)


@app.post("/api/tournaments", response_model=TournamentRecord)
def create_tournament(payload: TournamentCreateRequest) -> TournamentRecord:
    return _run_managed(lambda: management_service.create_tournament(payload))


@app.get("/api/tournaments/{tournament_id}/matches", response_model=TournamentDetailResponse)
def get_tournament_matches(tournament_id: str) -> TournamentDetailResponse:
    return _run_managed(lambda: management_service.get_tournament_detail(tournament_id))


@app.post("/api/tournaments/{tournament_id}/matches", response_model=MatchCreateResponse)
def create_match_for_tournament(
    tournament_id: str,
    payload: MatchCreateRequest,
) -> MatchCreateResponse:
    if payload.tournament_id and payload.tournament_id != tournament_id:
        raise HTTPException(
            status_code=400,
            detail="Path tournament_id does not match payload tournament_id.",
        )
    merged = payload.model_copy(update={"tournament_id": tournament_id})
    return _run_managed(lambda: management_service.create_match(merged))


@app.post("/api/matches", response_model=MatchCreateResponse)
def create_match(payload: MatchCreateRequest) -> MatchCreateResponse:
    return _run_managed(lambda: management_service.create_match(payload))


@app.get("/api/manage/encounters", response_model=list[ManagedEncounterResponse])
def list_managed_encounters(
    match_id: Optional[str] = Query(default=None),
    curation_status: Optional[CurationStatus] = Query(default=None),
) -> list[ManagedEncounterResponse]:
    return management_service.list_managed_encounters(
        match_id=match_id,
        curation_status=curation_status,
    )


@app.post("/api/manage/encounters", response_model=ManagedEncounterResponse)
def create_managed_encounter(payload: EncounterCreateRequest) -> ManagedEncounterResponse:
    return _run_managed(lambda: management_service.create_encounter(payload))


@app.post(
    "/api/manage/encounters/{encounter_id}/validate",
    response_model=EncounterValidationResult,
)
def validate_managed_encounter(encounter_id: str) -> EncounterValidationResult:
    return _run_managed(lambda: management_service.validate_encounter_by_id(encounter_id))


@app.post(
    "/api/manage/encounters/{encounter_id}/approve",
    response_model=ManagedEncounterResponse,
)
def approve_managed_encounter(
    encounter_id: str,
    payload: Optional[EncounterReviewRequest] = None,
) -> ManagedEncounterResponse:
    return _run_managed(
        lambda: management_service.review_encounter(
            encounter_id,
            action="approve",
            review_notes=payload.review_notes if payload else None,
        )
    )


@app.post(
    "/api/manage/encounters/{encounter_id}/reject",
    response_model=ManagedEncounterResponse,
)
def reject_managed_encounter(
    encounter_id: str,
    payload: Optional[EncounterReviewRequest] = None,
) -> ManagedEncounterResponse:
    return _run_managed(
        lambda: management_service.review_encounter(
            encounter_id,
            action="reject",
            review_notes=payload.review_notes if payload else None,
        )
    )


@app.post(
    "/api/manage/encounters/{encounter_id}/link-incidents",
    response_model=ManagedEncounterResponse,
)
def link_incidents_to_managed_encounter(
    encounter_id: str,
    payload: IncidentLinkRequest,
) -> ManagedEncounterResponse:
    return _run_managed(
        lambda: management_service.link_incidents_to_encounter(
            encounter_id,
            incident_ids=payload.incident_ids,
            source_ids=payload.source_ids,
        )
    )


@app.post("/api/chat", response_model=ChatResponse)
async def chat_with_rivaliq(payload: ChatRequest) -> ChatResponse:
    current_settings = get_settings()
    ai_service.settings = current_settings
    explicit_match = "match_id" in payload.model_fields_set
    return await ai_service.answer_question(
        question=payload.question,
        match_id=payload.match_id if explicit_match else (None if payload.sport_id else payload.match_id),
        team_id=payload.team_id,
        sport_id=payload.sport_id,
        allow_universal_fallback=not explicit_match,
    )
