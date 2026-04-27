"""
Ranker & Explainability

Combines Match Score and Interest Score into a single rank score and
generates a one-line human-readable recruiter summary per candidate.

Combined Rank Score = Match * 0.60 + Interest * 0.40

Rationale: profile fit (skills + experience) is weighted slightly higher
than stated interest because interest signals from a cold outreach message
are inherently noisy.  Adjust the weights via MATCH_WEIGHT / INTEREST_WEIGHT
to tune for your hiring funnel.
"""

from __future__ import annotations
import logging

from candidate_store import Candidate
from models import (
    InterestBreakdown,
    MatchBreakdown,
    OutreachResult,
    RankedCandidate,
)

log = logging.getLogger(__name__)

MATCH_WEIGHT    = 0.60
INTEREST_WEIGHT = 0.40


def _combined_score(match_total: float, interest_total: float) -> float:
    return round(match_total * MATCH_WEIGHT + interest_total * INTEREST_WEIGHT, 1)


def _build_recruiter_summary(
    candidate: Candidate,
    match: MatchBreakdown,
    interest: InterestBreakdown,
    outreach: OutreachResult,
) -> str:
    """
    One sentence that a recruiter can read at a glance.

    Examples:
      "Strong match on React + TypeScript; enthusiastic about the role,
       available in 1 month."

      "Covers 3 of 5 required skills; neutral tone, 6-week notice period."
    """
    n_required   = len(match.matched_required_skills) + len(match.missing_required_skills)
    n_matched    = len(match.matched_required_skills)
    top_matches  = ", ".join(match.matched_required_skills[:3]) or "no required skills"

    tone_label   = outreach.response_tone.capitalize()
    avail_label  = {
        "immediate": "immediately available",
        "1month":    "available in ~1 month",
        "2month":    "available in ~2 months",
        "3month+":   "3+ months notice",
    }.get(outreach.availability, outreach.availability)

    gap_note = ""
    if match.missing_required_skills:
        gaps = ", ".join(match.missing_required_skills[:2])
        gap_note = f" Gaps: {gaps}."

    return (
        f"Matches {n_matched}/{n_required} required skills ({top_matches});"
        f" {tone_label.lower()} response, {avail_label}.{gap_note}"
    )


def build_shortlist(
    candidates_with_scores: list[tuple[Candidate, MatchBreakdown, OutreachResult, InterestBreakdown]],
) -> list[RankedCandidate]:
    """
    Sort candidates by combined rank score and return a `RankedCandidate`
    list with rank numbers assigned after sorting.

    Args:
        candidates_with_scores: list of (Candidate, MatchBreakdown,
                                         OutreachResult, InterestBreakdown)
    Returns:
        Sorted list of RankedCandidate, rank starting at 1.
    """
    scored = [
        (
            _combined_score(mb.weighted_total, ib.weighted_total),
            c, mb, out, ib,
        )
        for c, mb, out, ib in candidates_with_scores
    ]
    scored.sort(key=lambda t: t[0], reverse=True)

    results: list[RankedCandidate] = []
    for position, (combined, c, mb, out, ib) in enumerate(scored, start=1):
        summary = _build_recruiter_summary(c, mb, ib, out)
        results.append(
            RankedCandidate(
                rank=position,
                candidate_id=c.id,
                name=c.name,
                current_title=c.current_title,
                current_company=c.current_company,
                location=c.location,
                years_of_experience=c.years_of_experience,
                skills=list(c.skills),
                notice_weeks=c.notice_weeks,
                expected_ctc_lpa=c.expected_ctc_lpa,
                open_to_remote=c.open_to_remote,
                match_score=mb.weighted_total,
                interest_score=ib.weighted_total,
                combined_rank_score=combined,
                match_breakdown=mb,
                interest_breakdown=ib,
                outreach=out,
                recruiter_summary=summary,
            )
        )

    log.info("shortlist built: %d candidates ranked", len(results))
    return results
