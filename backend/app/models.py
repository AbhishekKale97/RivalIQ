from typing import Literal, Optional
from pydantic import BaseModel, Field


class SourceReference(BaseModel):
    story_id: str
    title: str
    origin: str
    claim_type: Literal["reported_fact", "attributed_claim", "attributed_proposal", "clarification"]
    status_label: str
    url: Optional[str] = None


class StoryEntry(BaseModel):
    story_id: str
    tournament_id: str
    match_id: str
    teams: list[str]
    title: str
    category: str
    claim_type: Literal["reported_fact", "attributed_claim", "attributed_proposal", "clarification"]
    status_label: str
    summary: str
    details: str
    source: dict[str, str]


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    mode: Literal["gemini", "demo-fallback"]
    storage_mode: str = "local"
    gemini_configured: bool
    model: str
    tournament_capacity: int
    loaded_teams: int
    loaded_matches: int
    loaded_stories: int


class StoriesResponse(BaseModel):
    tournament: str
    max_teams: int
    loaded_teams: int
    suggested_questions: list[str]
    stories: list[StoryEntry]


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=600)
    match_id: Optional[str] = "bgms-s5-gf-d1-m6"
    team_id: Optional[str] = None
    sport_id: Optional[str] = None


class AnswerSection(BaseModel):
    key: Literal[
        "backstory",
        "what_happened",
        "why_it_matters",
        "the_bigger_picture",
        "sources_and_confidence",
    ]
    heading: str
    content: str


class ChatResponse(BaseModel):
    answer: str
    sections: list[AnswerSection] = []
    mode: Literal["gemini", "demo-fallback"]
    provider_label: str
    classification: str
    grounded: bool
    sources: list[SourceReference]
    disclaimer: str
