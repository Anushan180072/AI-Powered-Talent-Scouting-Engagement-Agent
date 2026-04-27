"""
Pydantic models used across the API layer and internal pipeline.

Keeping models in one file makes it trivial to generate an OpenAPI client
or share the schema with a frontend team.
"""

from __future__ import annotations
from typing import Optional
from pydantic import BaseModel, Field


# ─── JD Parser output ────────────────────────────────────────────────────────

class ParsedJD(BaseModel):
    role_title: str
    required_skills: list[str]
    nice_to_have_skills: list[str] = Field(default_factory=list)
    min_experience_years: int = 0
    max_experience_years: int = 20
    location: str = ""
    remote_ok: bool = False
    role_type: str = "engineering"     # engineering | ml | data | devops | frontend | backend | fullstack
    salary_min_lpa: Optional[float] = None
    salary_max_lpa: Optional[float] = None
    key_responsibilities: list[str] = Field(default_factory=list)
    company_context: str = ""


# ─── Match engine output ──────────────────────────────────────────────────────

class MatchBreakdown(BaseModel):
    skills_score: float = Field(..., ge=0, le=100)
    experience_score: float = Field(..., ge=0, le=100)
    role_alignment_score: float = Field(..., ge=0, le=100)
    location_score: float = Field(..., ge=0, le=100)
    weighted_total: float = Field(..., ge=0, le=100)

    matched_required_skills: list[str]
    missing_required_skills: list[str]
    nice_to_have_matched: list[str]


# ─── Outreach / interest output ───────────────────────────────────────────────

class OutreachResult(BaseModel):
    recruiter_message: str
    candidate_reply: str
    interest_level: int = Field(..., ge=1, le=10)           # 1-10, extracted from LLM
    response_tone: str                                        # enthusiastic | neutral | cautious | disinterested
    availability: str                                         # immediate | 1month | 2month | 3month+


class InterestBreakdown(BaseModel):
    tone_score: float = Field(..., ge=0, le=100)
    interest_level_score: float = Field(..., ge=0, le=100)
    notice_period_score: float = Field(..., ge=0, le=100)
    availability_score: float = Field(..., ge=0, le=100)
    weighted_total: float = Field(..., ge=0, le=100)


# ─── Final ranked result ──────────────────────────────────────────────────────

class RankedCandidate(BaseModel):
    rank: int
    candidate_id: str
    name: str
    current_title: str
    current_company: str
    location: str
    years_of_experience: int
    skills: list[str]
    notice_weeks: int
    expected_ctc_lpa: float
    open_to_remote: bool

    match_score: float = Field(..., ge=0, le=100)
    interest_score: float = Field(..., ge=0, le=100)
    combined_rank_score: float = Field(..., ge=0, le=100)

    match_breakdown: MatchBreakdown
    interest_breakdown: InterestBreakdown
    outreach: OutreachResult

    # One-line human-readable explainability summary for recruiters
    recruiter_summary: str


# ─── API request / response shapes ───────────────────────────────────────────

class ScoutRequest(BaseModel):
    job_description: str = Field(..., min_length=50, description="Raw JD text, 50 chars minimum")
    top_n_for_outreach: int = Field(default=5, ge=1, le=12,
                                    description="How many top matched candidates to engage via outreach")
    gemini_api_key: str = Field(..., description="Caller-supplied Google Generative AI API key (Gemini)")


class ScoutResponse(BaseModel):
    parsed_jd: ParsedJD
    shortlist: list[RankedCandidate]
    total_candidates_screened: int
    processing_notes: list[str] = Field(default_factory=list)


class CandidateUpsert(BaseModel):
    id: str = Field(..., min_length=1)
    name: str
    current_title: str
    current_company: str
    location: str
    years_of_experience: int = Field(..., ge=0, le=60)
    skills: list[str] = Field(..., min_length=1)
    open_to_remote: bool
    notice_weeks: int = Field(..., ge=0, le=52)
    expected_ctc_lpa: float = Field(..., ge=0)
    bio: str
    linkedin_url: Optional[str] = None


class CandidateImportRequest(BaseModel):
    candidates: list[CandidateUpsert] = Field(..., min_length=1)


# ─── SSE streaming event envelope ────────────────────────────────────────────

class StreamEvent(BaseModel):
    event: str
    payload: dict
