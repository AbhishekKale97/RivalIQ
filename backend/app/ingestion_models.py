from typing import Literal, Optional
from pydantic import BaseModel, Field, model_validator

from .universal_models import ATTRIBUTION_TO_STATUS, AttributionType, VerificationStatus

ReviewStatus = Literal["pending", "approved", "rejected"]


class SourceIngestionRequest(BaseModel):
    source_url: str = Field(..., min_length=8, max_length=1000)
    source_type: Optional[str] = Field(default=None, max_length=64)
    publisher: Optional[str] = Field(default=None, max_length=120)
    sport_hint: Optional[str] = Field(default=None, max_length=64)
    notes: Optional[str] = Field(default=None, max_length=400)


class CandidateIncident(BaseModel):
    candidate_id: str = Field(..., min_length=1)
    submission_id: str = Field(..., min_length=1)
    review_status: ReviewStatus = "pending"
    sport_id: str = Field(..., min_length=1)
    sport_name: str = Field(..., min_length=1)
    sport_category: str = Field(default="esports")
    title: str = Field(..., min_length=1)
    incident_type: str = Field(..., min_length=1)
    short_summary: str = Field(..., min_length=1)
    detailed_context: str = Field(..., min_length=1)
    involved_teams: list[str] = []
    involved_people: list[str] = []
    incident_date: Optional[str] = None
    publication_date: Optional[str] = None
    exact_quotation: Optional[str] = None
    source_url: str = Field(..., min_length=1)
    publisher: str = Field(..., min_length=1)
    source_title: str = Field(..., min_length=1)
    source_type: str = Field(default="article")
    attribution: Optional[str] = None
    attribution_type: AttributionType
    verification_status: VerificationStatus
    duplicate_warning: Optional[str] = None
    created_at: str
    reviewed_at: Optional[str] = None
    approved_incident_id: Optional[str] = None

    @model_validator(mode="after")
    def enforce_attribution_safety(self) -> "CandidateIncident":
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


class SourceIngestionResponse(BaseModel):
    submission_id: str
    source_url: str
    accessible: bool
    access_status: str
    error_message: Optional[str] = None
    extraction_mode: str
    extracted_count: int
    candidates: list[CandidateIncident] = []


class CandidateListResponse(BaseModel):
    total: int
    pending_count: int
    approved_count: int
    rejected_count: int
    candidates: list[CandidateIncident]


class CandidateActionResponse(BaseModel):
    candidate: CandidateIncident
    persisted: bool
    message: str
    approved_incident_id: Optional[str] = None
    approved_source_id: Optional[str] = None
