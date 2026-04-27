"""
Pipeline Orchestrator

Ties every stage together:
  1. Parse JD          (1 LLM call)
  2. Match all candidates  (pure Python, no LLM)
  3. Select top-N for outreach
  4. Run outreach concurrently  (N LLM calls via asyncio.gather)
  5. Score & rank
  6. Return shortlist

Concurrency note: outreach calls run in parallel with `asyncio.gather`.
For a pool of 12 candidates with top_n=5 this means ~5 concurrent API
requests.  In production add a semaphore if you need to respect per-minute
token limits.
"""

from __future__ import annotations
import asyncio
import logging
from typing import AsyncIterator

from candidate_store import Candidate, get_all_candidates
from jd_parser import parse_jd
from match_engine import compute_match_score
from models import (
    InterestBreakdown,
    MatchBreakdown,
    OutreachResult,
    ParsedJD,
    RankedCandidate,
    ScoutRequest,
    ScoutResponse,
    StreamEvent,
)
from outreach_agent import run_outreach
from ranker import build_shortlist

log = logging.getLogger(__name__)


async def _run_pipeline_for_jd_text(
    job_description: str,
    top_n_for_outreach: int,
    gemini_api_key: str,
) -> ScoutResponse:
    req = ScoutRequest(
        job_description=job_description,
        top_n_for_outreach=top_n_for_outreach,
        gemini_api_key=gemini_api_key,
    )
    return await run_pipeline(req)


async def _stream_pipeline_for_jd_text(
    job_description: str,
    top_n_for_outreach: int,
    gemini_api_key: str,
) -> AsyncIterator[StreamEvent]:
    req = ScoutRequest(
        job_description=job_description,
        top_n_for_outreach=top_n_for_outreach,
        gemini_api_key=gemini_api_key,
    )
    async for event in stream_pipeline(req):
        yield event


async def run_pipeline(req: ScoutRequest) -> ScoutResponse:
    """
    Full blocking pipeline.  Returns when every outreach has completed.

    Use `stream_pipeline` for real-time SSE progress events.
    """
    notes: list[str] = []
    candidates = get_all_candidates()

    # ── Stage 1: Parse JD ────────────────────────────────────────────────────
    log.info("stage=parse starting")
    try:
        parsed_jd = await parse_jd(req.job_description, req.gemini_api_key)
    except ValueError as exc:
        # Re-raise ValueError to propagate the actual error message from google-genai
        raise exc

    # ── Stage 2: Match all candidates ────────────────────────────────────────
    log.info("stage=match pool_size=%d", len(candidates))
    scored_candidates: list[tuple[Candidate, MatchBreakdown]] = [
        (c, compute_match_score(c, parsed_jd)) for c in candidates
    ]
    # Sort descending by match score to pick the best ones for outreach
    scored_candidates.sort(key=lambda t: t[1].weighted_total, reverse=True)

    top_n   = req.top_n_for_outreach
    to_engage = scored_candidates[:top_n]
    skipped   = scored_candidates[top_n:]

    if skipped:
        notes.append(
            f"{len(skipped)} candidate(s) below top-{top_n} match threshold – "
            "not contacted to save API cost."
        )

    # ── Stage 3: Concurrent outreach ─────────────────────────────────────────
    log.info("stage=outreach engaging %d candidates", len(to_engage))

    async def _outreach_one(
        c: Candidate, mb: MatchBreakdown
    ) -> tuple[Candidate, MatchBreakdown, OutreachResult, InterestBreakdown]:
        try:
            out, ib = await run_outreach(c, parsed_jd, req.gemini_api_key)
        except Exception as exc:
            # Graceful fallback so one failing call doesn't kill the whole run
            log.warning("outreach failed for %s: %s – using defaults", c.name, exc)
            out = OutreachResult(
                recruiter_message="(outreach failed)",
                candidate_reply="(could not reach candidate)",
                interest_level=5,
                response_tone="neutral",
                availability="1month",
            )
            ib = InterestBreakdown(
                tone_score=50.0,
                interest_level_score=50.0,
                notice_period_score=60.0,
                availability_score=60.0,
                weighted_total=55.0,
            )
        return c, mb, out, ib

    outreach_results = await asyncio.gather(
        *(_outreach_one(c, mb) for c, mb in to_engage)
    )

    # ── Stage 4: Rank & return ────────────────────────────────────────────────
    shortlist: list[RankedCandidate] = build_shortlist(list(outreach_results))

    return ScoutResponse(
        parsed_jd=parsed_jd,
        shortlist=shortlist,
        total_candidates_screened=len(candidates),
        processing_notes=notes,
    )


async def stream_pipeline(req: ScoutRequest) -> AsyncIterator[StreamEvent]:
    """
    Generator that yields `StreamEvent` objects as each pipeline stage
    completes.  Consumed by the SSE endpoint in main.py.

    Event types:
      jd_parsed         - after JD parse completes
      candidate_matched - one per candidate (match scores, no outreach yet)
      outreach_complete - one per candidate once their outreach is done
      shortlist_ready   - final ranked list (last event)
      error             - on unrecoverable failure
    """
    # ── Stage 1 ───────────────────────────────────────────────────────────────
    try:
        parsed_jd = await parse_jd(req.job_description, req.gemini_api_key)
    except Exception as exc:
        yield StreamEvent(event="error", payload={"message": str(exc)})
        return

    candidates = get_all_candidates()

    yield StreamEvent(event="jd_parsed", payload=parsed_jd.model_dump())

    # ── Stage 2 ───────────────────────────────────────────────────────────────
    scored_candidates: list[tuple[Candidate, MatchBreakdown]] = sorted(
        ((c, compute_match_score(c, parsed_jd)) for c in candidates),
        key=lambda t: t[1].weighted_total,
        reverse=True,
    )

    for c, mb in scored_candidates:
        yield StreamEvent(
            event="candidate_matched",
            payload={
                "candidate_id": c.id,
                "name": c.name,
                "match_score": mb.weighted_total,
                "matched_skills": mb.matched_required_skills,
                "missing_skills": mb.missing_required_skills,
            },
        )

    # ── Stage 3 ───────────────────────────────────────────────────────────────
    to_engage = scored_candidates[: req.top_n_for_outreach]
    outreach_accumulator: list[tuple[Candidate, MatchBreakdown, OutreachResult, InterestBreakdown]] = []

    # Run outreach concurrently but yield results as each one finishes
    tasks = {
        asyncio.create_task(run_outreach(c, parsed_jd, req.gemini_api_key)): (c, mb)
        for c, mb in to_engage
    }
    pending = set(tasks.keys())

    while pending:
        done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        for finished_task in done:
            c, mb = tasks[finished_task]
            try:
                out, ib = finished_task.result()
            except Exception as exc:
                log.warning("outreach failed for %s: %s", c.name, exc)
                out = OutreachResult(
                    recruiter_message="(failed)", candidate_reply="(failed)",
                    interest_level=5, response_tone="neutral", availability="1month",
                )
                ib = InterestBreakdown(
                    tone_score=50, interest_level_score=50,
                    notice_period_score=60, availability_score=60,
                    weighted_total=55,
                )
            outreach_accumulator.append((c, mb, out, ib))
            yield StreamEvent(
                event="outreach_complete",
                payload={
                    "candidate_id": c.id,
                    "name": c.name,
                    "tone": out.response_tone,
                    "interest_level": out.interest_level,
                    "interest_score": ib.weighted_total,
                    "candidate_reply": out.candidate_reply,
                },
            )

    # ── Stage 4 ───────────────────────────────────────────────────────────────
    shortlist = build_shortlist(outreach_accumulator)
    yield StreamEvent(
        event="shortlist_ready",
        payload={
            "shortlist": [c.model_dump() for c in shortlist],
            "total_screened": len(candidates),
        },
    )
