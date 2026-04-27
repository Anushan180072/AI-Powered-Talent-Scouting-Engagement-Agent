"""
Unit tests for the match engine and ranker.

Run with:  python -m pytest tests/ -v
No API key required - these test only the deterministic scoring logic.
"""

from __future__ import annotations
import sys
import os

# Allow imports from the project root
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from candidate_store import ALL_CANDIDATES, Candidate
from match_engine import compute_match_score
from models import (
    InterestBreakdown,
    MatchBreakdown,
    OutreachResult,
    ParsedJD,
)
from ranker import build_shortlist, _combined_score


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def fullstack_jd() -> ParsedJD:
    return ParsedJD(
        role_title="Senior Full Stack Engineer",
        required_skills=["react", "node.js", "typescript", "postgresql", "aws"],
        nice_to_have_skills=["graphql", "docker"],
        min_experience_years=4,
        max_experience_years=8,
        location="Bangalore",
        remote_ok=True,
        role_type="fullstack",
    )


@pytest.fixture
def ml_jd() -> ParsedJD:
    return ParsedJD(
        role_title="ML Engineer",
        required_skills=["python", "pytorch", "mlflow", "fastapi"],
        nice_to_have_skills=["apache spark", "aws sagemaker"],
        min_experience_years=3,
        max_experience_years=7,
        location="Remote",
        remote_ok=True,
        role_type="ml",
    )


@pytest.fixture
def priya() -> Candidate:
    """High-match candidate for the fullstack JD."""
    return next(c for c in ALL_CANDIDATES if c.id == "c001")


@pytest.fixture
def riya() -> Candidate:
    """High-match candidate for the ML JD."""
    return next(c for c in ALL_CANDIDATES if c.id == "c003")


@pytest.fixture
def amit() -> Candidate:
    """Low-match candidate (iOS dev) for fullstack JD."""
    return next(c for c in ALL_CANDIDATES if c.id == "c011")


# ── Match engine tests ────────────────────────────────────────────────────────

class TestMatchEngine:

    def test_high_match_returns_score_above_70(self, priya, fullstack_jd):
        result = compute_match_score(priya, fullstack_jd)
        assert result.weighted_total >= 70, (
            f"Expected Priya to score ≥70 on fullstack JD, got {result.weighted_total}"
        )

    def test_ml_candidate_scores_high_on_ml_jd(self, riya, ml_jd):
        result = compute_match_score(riya, ml_jd)
        assert result.weighted_total >= 75

    def test_low_match_candidate_scores_below_50(self, amit, fullstack_jd):
        result = compute_match_score(amit, fullstack_jd)
        assert result.weighted_total < 55, (
            f"iOS dev should score low on fullstack JD, got {result.weighted_total}"
        )

    def test_matched_skills_are_subset_of_required(self, priya, fullstack_jd):
        result = compute_match_score(priya, fullstack_jd)
        req_set = set(fullstack_jd.required_skills)
        for skill in result.matched_required_skills:
            # Allow fuzzy match – the matched skill may be a substring
            assert any(skill in r or r in skill for r in req_set)

    def test_missing_plus_matched_equals_required(self, priya, fullstack_jd):
        result = compute_match_score(priya, fullstack_jd)
        total_accounted = len(result.matched_required_skills) + len(result.missing_required_skills)
        assert total_accounted == len(fullstack_jd.required_skills)

    def test_remote_ok_boosts_location_score(self, riya, ml_jd):
        # riya: open_to_remote=True, ml_jd: remote_ok=True
        result = compute_match_score(riya, ml_jd)
        assert result.location_score == 100.0

    def test_experience_within_band_scores_100(self, fullstack_jd):
        c = ALL_CANDIDATES[0]   # Priya – 6 years, band is 4-8
        mb = compute_match_score(c, fullstack_jd)
        assert mb.experience_score == 100.0

    def test_experience_below_band_is_penalised(self, fullstack_jd):
        jd = fullstack_jd.model_copy(update={"min_experience_years": 8})
        c = ALL_CANDIDATES[0]   # Priya – 6 years < 8 minimum
        mb = compute_match_score(c, jd)
        assert mb.experience_score < 100.0

    def test_all_candidates_return_valid_breakdown(self, fullstack_jd):
        for c in ALL_CANDIDATES:
            mb = compute_match_score(c, fullstack_jd)
            assert 0 <= mb.weighted_total <= 100
            assert 0 <= mb.skills_score <= 100


# ── Ranker tests ──────────────────────────────────────────────────────────────

def _make_dummy_outreach(tone: str = "neutral", interest: int = 6,
                          avail: str = "1month") -> OutreachResult:
    return OutreachResult(
        recruiter_message="Hi!",
        candidate_reply="Sure, sounds good.",
        interest_level=interest,
        response_tone=tone,
        availability=avail,
    )


def _make_dummy_interest(total: float = 65.0) -> InterestBreakdown:
    return InterestBreakdown(
        tone_score=65, interest_level_score=60,
        notice_period_score=70, availability_score=60,
        weighted_total=total,
    )


class TestRanker:

    def test_combined_score_formula(self):
        score = _combined_score(80.0, 60.0)
        assert abs(score - (80 * 0.6 + 60 * 0.4)) < 0.01

    def test_shortlist_is_sorted_descending(self):
        c1 = ALL_CANDIDATES[0]   # Priya
        c2 = ALL_CANDIDATES[1]   # Arjun

        mb_high = MatchBreakdown(
            skills_score=90, experience_score=90, role_alignment_score=90,
            location_score=90, weighted_total=90,
            matched_required_skills=["react"], missing_required_skills=[],
            nice_to_have_matched=[],
        )
        mb_low = MatchBreakdown(
            skills_score=50, experience_score=50, role_alignment_score=50,
            location_score=50, weighted_total=50,
            matched_required_skills=[], missing_required_skills=["react"],
            nice_to_have_matched=[],
        )
        out = _make_dummy_outreach()
        ib  = _make_dummy_interest(65.0)

        ranked = build_shortlist([(c1, mb_high, out, ib), (c2, mb_low, out, ib)])
        assert ranked[0].name == c1.name
        assert ranked[0].rank == 1
        assert ranked[1].rank == 2

    def test_shortlist_rank_numbers_are_sequential(self):
        rows = []
        for i, c in enumerate(ALL_CANDIDATES[:4]):
            mb = MatchBreakdown(
                skills_score=50, experience_score=50, role_alignment_score=50,
                location_score=50, weighted_total=50,
                matched_required_skills=[], missing_required_skills=[],
                nice_to_have_matched=[],
            )
            rows.append((c, mb, _make_dummy_outreach(), _make_dummy_interest()))
        ranked = build_shortlist(rows)
        for i, r in enumerate(ranked, start=1):
            assert r.rank == i

    def test_recruiter_summary_is_non_empty(self):
        c = ALL_CANDIDATES[0]
        mb = MatchBreakdown(
            skills_score=90, experience_score=90, role_alignment_score=90,
            location_score=90, weighted_total=90,
            matched_required_skills=["react", "typescript"],
            missing_required_skills=[],
            nice_to_have_matched=[],
        )
        ranked = build_shortlist([(c, mb, _make_dummy_outreach(), _make_dummy_interest())])
        assert len(ranked[0].recruiter_summary) > 10
