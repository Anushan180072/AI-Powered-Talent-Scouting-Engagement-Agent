"""
Match Engine

Pure Python, zero LLM calls.  Deterministic weighted scoring across four
dimensions so results are reproducible, auditable, and free to run at any
volume.

Scoring weights (sum to 1.0):
  skills_overlap    0.40  ← most important; hard requirement coverage
  experience_fit    0.30  ← checks candidate is in the JD's experience band
  role_alignment    0.20  ← title / role-type match
  location_remote   0.10  ← remote policy + city match

The explainability layer records exactly which required skills matched and
which are missing so recruiters can see *why* a candidate scored the way
they did.
"""

from __future__ import annotations
import logging

from candidate_store import Candidate
from models import MatchBreakdown, ParsedJD

log = logging.getLogger(__name__)

# Dimension weights – must sum to 1.0
WEIGHT_SKILLS = 0.40
WEIGHT_EXP    = 0.30
WEIGHT_ROLE   = 0.20
WEIGHT_LOC    = 0.10

# Keyword clusters that map each role_type to expected title / skill tokens
_ROLE_KEYWORDS: dict[str, list[str]] = {
    "frontend":   ["frontend", "react", "vue", "angular", "ui", "next.js", "svelte"],
    "backend":    ["backend", "node.js", "python", "django", "fastapi", "spring", "api"],
    "fullstack":  ["full stack", "fullstack", "frontend", "backend", "react", "node.js"],
    "ml":         ["ml", "machine learning", "pytorch", "tensorflow", "data science",
                   "sagemaker", "mlflow", "llm"],
    "devops":     ["devops", "platform", "kubernetes", "sre", "infra", "cloud", "terraform"],
    "data":       ["data engineer", "etl", "spark", "pipeline", "airflow", "dbt",
                   "snowflake", "kafka"],
    "engineering":["engineer", "developer", "software"],
    "other":      [],
}


def _skill_score(
    candidate_skills: tuple[str, ...],
    required: list[str],
    nice_to_have: list[str],
) -> tuple[float, list[str], list[str], list[str]]:
    """
    Returns (score_0_100, matched_required, missing_required, nice_matched).

    Matching is bidirectional substring so "node.js" matches "node" and vice
    versa; good enough for skill normalisation without a full synonym dict.
    """
    def _fuzzy_match(skill: str, pool: tuple[str, ...]) -> bool:
        return any(skill in cs or cs in skill for cs in pool)

    matched_req  = [s for s in required    if _fuzzy_match(s, candidate_skills)]
    missing_req  = [s for s in required    if not _fuzzy_match(s, candidate_skills)]
    nice_matched = [s for s in nice_to_have if _fuzzy_match(s, candidate_skills)]

    if not required:
        # No required skills listed → give a neutral score
        base = 60.0
    else:
        # Required skills worth 80 pts, nice-to-have contribute up to 20
        req_ratio  = len(matched_req) / len(required)
        nice_ratio = len(nice_matched) / len(nice_to_have) if nice_to_have else 0.0
        base = req_ratio * 80.0 + nice_ratio * 20.0

    return min(100.0, base), matched_req, missing_req, nice_matched


def _experience_score(years: int, min_exp: int, max_exp: int) -> float:
    """
    Full marks when inside the band.  Linear penalty outside:
    - Under-qualified: -20 pts per year below minimum.
    - Over-qualified:  -8 pts per year above maximum (over-qualification is
      less penalised since many seniors are happy to join early-stage teams).
    """
    if min_exp <= years <= max_exp:
        return 100.0
    if years < min_exp:
        return max(0.0, 100.0 - (min_exp - years) * 20.0)
    # years > max_exp
    return max(60.0, 100.0 - (years - max_exp) * 8.0)


def _role_score(candidate: Candidate, jd: ParsedJD) -> float:
    """
    Checks whether the candidate's title or skills align with the JD role_type.
    Returns 100 on strong title match, 75 on skill-based indirect match, 40 otherwise.
    """
    role_type   = (jd.role_type or "engineering").lower()
    keywords    = _ROLE_KEYWORDS.get(role_type, [])
    title_lower = candidate.current_title.lower()

    if any(kw in title_lower for kw in keywords):
        return 100.0

    # Indirect: candidate has skills typical of this role
    cand_skills = candidate.skills  # already lowercase
    if any(kw in cand_skills for kw in keywords):
        return 75.0

    return 40.0


def _location_score(candidate: Candidate, jd: ParsedJD) -> float:
    """
    Returns 100 when the role is remote and the candidate accepts remote.
    Falls back to city-name substring matching for on-site roles.
    """
    if jd.remote_ok and candidate.open_to_remote:
        return 100.0

    jd_city   = (jd.location or "").lower()
    cand_city = candidate.location.lower()

    # Partial city match (e.g. "bangalore" in "bengaluru, india" won't fire –
    # keep it simple and exact-ish for now)
    if jd_city and cand_city and (jd_city in cand_city or cand_city in jd_city):
        return 90.0

    if jd.remote_ok:
        # Role is remote-ok but candidate prefers on-site
        return 70.0

    return 50.0


def compute_match_score(candidate: Candidate, jd: ParsedJD) -> MatchBreakdown:
    """
    Public entry point.  Returns a fully populated `MatchBreakdown` model
    that includes per-dimension scores and the skill explainability lists.
    """
    skill_s, matched_req, missing_req, nice_matched = _skill_score(
        candidate.skills,
        jd.required_skills,
        jd.nice_to_have_skills,
    )
    exp_s  = _experience_score(candidate.years_of_experience,
                                jd.min_experience_years,
                                jd.max_experience_years)
    role_s = _role_score(candidate, jd)
    loc_s  = _location_score(candidate, jd)

    total = (
        skill_s * WEIGHT_SKILLS
        + exp_s  * WEIGHT_EXP
        + role_s * WEIGHT_ROLE
        + loc_s  * WEIGHT_LOC
    )

    log.debug(
        "match: %s → skills=%.0f exp=%.0f role=%.0f loc=%.0f total=%.1f",
        candidate.name, skill_s, exp_s, role_s, loc_s, total,
    )

    return MatchBreakdown(
        skills_score=round(skill_s, 1),
        experience_score=round(exp_s, 1),
        role_alignment_score=round(role_s, 1),
        location_score=round(loc_s, 1),
        weighted_total=round(total, 1),
        matched_required_skills=matched_req,
        missing_required_skills=missing_req,
        nice_to_have_matched=nice_matched,
    )
