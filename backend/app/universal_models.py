import re
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator

AttributionType = Literal[
    "verified_fact",
    "reported_event",
    "attributed_claim",
    "attributed_proposal",
    "unverified_information",
]

CurationStatus = Literal["pending", "approved", "rejected"]

TimestampOrigin = Literal["manual_curated", "automatic_detected"]

StoryRelevanceCategory = Literal[
    "rivalry_incident",
    "attributed_statement",
    "social_media_context",
    "ordinary_match",
    "general_commentary",
]

VerificationStatus = Literal[
    "Verified fact",
    "Reported event",
    "Attributed claim",
    "Attributed proposal",
    "Unverified information",
]

ATTRIBUTION_TO_STATUS: dict[str, str] = {
    "verified_fact": "Verified fact",
    "reported_event": "Reported event",
    "attributed_claim": "Attributed claim",
    "attributed_proposal": "Attributed proposal",
    "unverified_information": "Unverified information",
}


class SportRecord(BaseModel):
    sport_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    category: str = Field(..., min_length=1)


class TournamentRecord(BaseModel):
    model_config = ConfigDict(extra="allow")

    tournament_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    sport_id: Optional[str] = None
    season: Optional[str] = None
    stage: Optional[str] = None
    game: Optional[str] = None
    max_teams: Optional[int] = None
    loaded_team_count: Optional[int] = None
    notes: Optional[str] = None
    created_at: Optional[str] = None

    @model_validator(mode="after")
    def populate_sport_from_legacy_game(self) -> "TournamentRecord":
        if not self.sport_id and self.game:
            slug = re.sub(r"[^a-z0-9]+", "-", self.game.strip().lower()).strip("-")
            if slug:
                self.sport_id = slug
        return self


class BroadcastVideoMetadata(BaseModel):
    model_config = ConfigDict(extra="allow")

    provider: Optional[str] = None
    video_id: Optional[str] = None
    broadcast_url: Optional[str] = None
    duration_seconds: Optional[int] = None
    segment_start_seconds: Optional[int] = None
    segment_end_seconds: Optional[int] = None
    segment_start_label: Optional[str] = None
    segment_end_label: Optional[str] = None
    video_analysis_disclaimer: Optional[str] = None


class MatchRecord(BaseModel):
    model_config = ConfigDict(extra="allow")

    match_id: str = Field(..., min_length=1)
    tournament_id: Optional[str] = None
    sport_id: Optional[str] = None
    match_label: Optional[str] = None
    tournament: Optional[str] = None
    stage: Optional[str] = None
    map: Optional[str] = None
    team_ids: list[str] = []
    player_ids: list[str] = []
    duration_seconds: Optional[int] = None
    broadcast_info: Optional[str] = None
    video: Optional[BroadcastVideoMetadata] = None
    created_at: Optional[str] = None


class TeamRecord(BaseModel):
    team_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    sport_id: str = Field(..., min_length=1)
    short_name: Optional[str] = None
    aliases: list[str] = []


class PersonRecord(BaseModel):
    person_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    associated_teams: list[str] = Field(default_factory=list)
    sport_id: Optional[str] = None
    role: Optional[str] = None
    aliases: list[str] = []


SourceOrigin = Literal["original_external", "curated_summary"]


class SourceRecord(BaseModel):
    source_id: str = Field(..., min_length=1)
    source_type: str = Field(..., min_length=1)
    source_origin: SourceOrigin = "curated_summary"
    publisher: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    url: Optional[str] = None
    publication_date: Optional[str] = None

    @model_validator(mode="after")
    def enforce_origin_truthfulness(self) -> "SourceRecord":
        if not self.url and self.source_origin == "original_external":
            raise ValueError(
                "A source without a valid external URL cannot be labeled 'original_external'."
            )
        return self


class IncidentRecord(BaseModel):
    incident_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    sport_id: str = Field(..., min_length=1)
    incident_type: str = Field(..., min_length=1)
    short_summary: str = Field(..., min_length=1)
    detailed_context: str = Field(..., min_length=1)
    involved_people: list[str] = []
    involved_teams: list[str] = []
    incident_date: Optional[str] = None
    source_ids: list[str] = []
    attribution_type: AttributionType
    verification_status: VerificationStatus

    @model_validator(mode="after")
    def enforce_attribution_truthfulness(self) -> "IncidentRecord":
        if (
            self.attribution_type in {"attributed_claim", "attributed_proposal", "unverified_information"}
            and self.verification_status == "Verified fact"
        ):
            raise ValueError(
                "Attributed claims, proposals, or unverified information cannot be labeled 'Verified fact'."
            )
        expected_status = ATTRIBUTION_TO_STATUS.get(self.attribution_type)
        if expected_status and self.verification_status != expected_status:
            raise ValueError(
                f"attribution_type '{self.attribution_type}' must use verification_status '{expected_status}'."
            )
        return self


class MatchEncounterRecord(BaseModel):
    encounter_id: str = Field(..., min_length=1)
    sport_id: str = Field(..., min_length=1)
    match_id: str = Field(..., min_length=1)
    tournament_id: Optional[str] = None
    tournament_name: Optional[str] = None
    match_label: Optional[str] = None
    involved_teams: list[str] = []
    involved_players: list[str] = []
    timestamp: Optional[str] = None
    timestamp_seconds: Optional[int] = None
    end_timestamp_seconds: Optional[int] = None
    timestamp_label: Optional[str] = None
    is_curated_manual_timestamp: bool = True
    timestamp_origin: TimestampOrigin = "manual_curated"
    related_incident_ids: list[str] = []
    source_ids: list[str] = []
    curation_status: CurationStatus = "approved"
    no_story_reason: Optional[str] = None
    review_notes: Optional[str] = None
    reviewed_at: Optional[str] = None
    created_at: Optional[str] = None

    @model_validator(mode="after")
    def sync_timestamp_origin(self) -> "MatchEncounterRecord":
        fields_set = self.model_fields_set
        if "timestamp_origin" in fields_set and "is_curated_manual_timestamp" in fields_set:
            expected_manual = self.timestamp_origin == "manual_curated"
            if self.is_curated_manual_timestamp != expected_manual:
                raise ValueError(
                    "timestamp_origin and is_curated_manual_timestamp must match."
                )
        elif "timestamp_origin" in fields_set:
            self.is_curated_manual_timestamp = self.timestamp_origin == "manual_curated"
        elif "is_curated_manual_timestamp" in fields_set:
            self.timestamp_origin = (
                "manual_curated" if self.is_curated_manual_timestamp else "automatic_detected"
            )
        return self


class HydratedIncidentResponse(BaseModel):
    incident: IncidentRecord
    sources: list[SourceRecord]
    teams: list[TeamRecord]
    people: list[PersonRecord]


class IncidentQueryResponse(BaseModel):
    count: int
    filters: dict[str, Optional[str]]
    incidents: list[HydratedIncidentResponse]


class EncounterBackstoryResponse(BaseModel):
    encounter: MatchEncounterRecord
    teams: list[TeamRecord]
    players: list[PersonRecord]
    related_incidents: list[HydratedIncidentResponse]


class EncounterMatchRequest(BaseModel):
    encounter_id: Optional[str] = None
    sport_id: Optional[str] = None
    match_id: Optional[str] = None
    involved_teams: list[str] = []
    involved_players: list[str] = []
    timestamp: Optional[str] = None


class MatchedIncidentSummary(BaseModel):
    incident_id: str
    title: str
    incident_type: str
    relevance_category: StoryRelevanceCategory = "rivalry_incident"
    short_summary: str
    involved_teams: list[str]
    involved_people: list[str]
    incident_date: Optional[str] = None
    sources: list[SourceRecord]
    attribution_type: AttributionType
    verification_status: VerificationStatus
    connects_both_sides: bool
    relevance_score: int


class StorySentenceTrace(BaseModel):
    text: str
    supporting_incident_ids: list[str]


class StoryCardData(BaseModel):
    title: str
    short_story: str
    involved_teams: list[str]
    incident_date: Optional[str] = None
    attribution_label: str
    sources: list[SourceRecord]
    show_card: bool = True
    sentence_traceability: list[StorySentenceTrace] = []


class StoryIntelligenceDiagnostics(BaseModel):
    evidence_sufficient: bool
    story_generation_mode: str
    included_incident_ids: list[str] = []
    excluded_incident_ids: list[str] = []
    incident_categories: dict[str, str] = {}
    notes: list[str] = []


class EncounterMatchResponse(BaseModel):
    show_card: bool
    has_relevant_backstory: bool
    reason: str
    sport_id: Optional[str] = None
    match_id: Optional[str] = None
    encounter_id: Optional[str] = None
    relevant_incident_ids: list[str] = []
    matched_incidents: list[MatchedIncidentSummary] = []
    involved_teams: list[TeamRecord] = []
    involved_players: list[PersonRecord] = []
    involved_people: list[PersonRecord] = []
    sources: list[SourceRecord] = []
    attribution_labels: list[str] = []
    story_card: Optional[StoryCardData] = None
    intelligence_diagnostics: Optional[StoryIntelligenceDiagnostics] = None


class MatchEncounterTimelineItem(BaseModel):
    encounter_id: str
    sport_id: str
    tournament_id: Optional[str] = None
    tournament_name: Optional[str] = None
    match_id: str
    match_label: Optional[str] = None
    timestamp_seconds: Optional[int] = None
    end_timestamp_seconds: Optional[int] = None
    timestamp_label: Optional[str] = None
    timestamp: Optional[str] = None
    is_curated_manual_timestamp: bool = True
    timestamp_origin: TimestampOrigin = "manual_curated"
    curation_status: CurationStatus = "approved"
    no_story_reason: Optional[str] = None
    involved_teams: list[TeamRecord] = []
    involved_players: list[PersonRecord] = []
    related_incident_ids: list[str] = []
    source_ids: list[str] = []
    show_card: bool
    has_relevant_backstory: bool
    story_card: Optional[StoryCardData] = None


class MatchEncountersTimelineResponse(BaseModel):
    match_id: str
    sport_id: Optional[str] = None
    tournament_name: Optional[str] = None
    segment_start_seconds: Optional[int] = None
    segment_end_seconds: Optional[int] = None
    total_encounters: int
    encounters: list[MatchEncounterTimelineItem] = []


class TournamentCreateRequest(BaseModel):
    tournament_id: Optional[str] = None
    sport_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    season: Optional[str] = None
    stage: Optional[str] = None
    max_teams: Optional[int] = Field(default=None, ge=2, le=256)
    notes: Optional[str] = None


class MatchCreateRequest(BaseModel):
    match_id: Optional[str] = None
    tournament_id: Optional[str] = None
    match_label: str = Field(..., min_length=1)
    stage: Optional[str] = None
    map: Optional[str] = None
    team_ids: list[str] = []
    player_ids: list[str] = []
    duration_seconds: Optional[int] = Field(default=None, gt=0)
    broadcast_info: Optional[str] = None
    video_provider: Optional[str] = None
    video_id: Optional[str] = None
    broadcast_url: Optional[str] = None
    segment_start_seconds: Optional[int] = Field(default=None, ge=0)
    segment_end_seconds: Optional[int] = Field(default=None, ge=0)


class EncounterCreateRequest(BaseModel):
    encounter_id: Optional[str] = None
    match_id: str = Field(..., min_length=1)
    sport_id: Optional[str] = None
    involved_teams: list[str] = []
    involved_players: list[str] = []
    timestamp_seconds: Optional[int] = None
    end_timestamp_seconds: Optional[int] = None
    timestamp_label: Optional[str] = None
    end_timestamp_label: Optional[str] = None
    timestamp_origin: TimestampOrigin = "manual_curated"
    related_incident_ids: list[str] = []
    source_ids: list[str] = []
    no_story_reason: Optional[str] = None
    curation_status: CurationStatus = "pending"


class EncounterReviewRequest(BaseModel):
    action: Literal["approve", "reject"]
    review_notes: Optional[str] = None


class EncounterValidationResult(BaseModel):
    valid: bool
    errors: list[str] = []
    warnings: list[str] = []
    has_rivalry_history: bool = False
    resolved_sport_id: Optional[str] = None
    resolved_team_ids: list[str] = []
    resolved_player_ids: list[str] = []
    normalized_timestamp_seconds: Optional[int] = None
    normalized_end_timestamp_seconds: Optional[int] = None
    normalized_timestamp_label: Optional[str] = None


class ManagedEncounterResponse(BaseModel):
    encounter: MatchEncounterRecord
    validation: EncounterValidationResult
    message: str
    timeline_preview: Optional[EncounterMatchResponse] = None


class TournamentSummary(BaseModel):
    tournament: TournamentRecord
    match_count: int = 0


class TournamentDetailResponse(BaseModel):
    tournament: TournamentRecord
    matches: list[MatchRecord] = []


class MatchCreateResponse(BaseModel):
    match: MatchRecord
    message: str


class IncidentLinkRequest(BaseModel):
    incident_ids: list[str] = []
    source_ids: list[str] = []


class ManagementCatalogResponse(BaseModel):
    sports: list[SportRecord] = []
    teams: list[TeamRecord] = []
    people: list[PersonRecord] = []
    incidents: list[IncidentRecord] = []
    sources: list[SourceRecord] = []
    tournaments: list[TournamentSummary] = []
    matches: list[MatchRecord] = []
    encounters: list[MatchEncounterRecord] = []
