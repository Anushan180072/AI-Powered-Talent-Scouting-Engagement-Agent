"""
Outreach Agent

Generates a more realistic recruiter -> candidate exchange using Gemini while
still returning structured interest signals for downstream ranking.

The visible candidate reply should read like a plausible LinkedIn response:
brief, situational, and grounded in the candidate's background. A trailing JSON
line is still used so the pipeline can score interest without a second model
call.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from candidate_store import Candidate
from models import InterestBreakdown, OutreachResult, ParsedJD

log = logging.getLogger(__name__)

_TONE_WEIGHT = 0.35
_INTEREST_WEIGHT = 0.30
_NOTICE_WEIGHT = 0.20
_AVAILABILITY_WEIGHT = 0.15

_TONE_SCORES: dict[str, float] = {
    "enthusiastic": 100.0,
    "neutral": 60.0,
    "cautious": 35.0,
    "disinterested": 10.0,
}

_AVAIL_SCORES: dict[str, float] = {
    "immediate": 100.0,
    "1month": 80.0,
    "2month": 60.0,
    "3month+": 30.0,
}

_VALID_TONES = set(_TONE_SCORES.keys())
_VALID_AVAILABILITY = set(_AVAIL_SCORES.keys())


def _fit_summary(candidate: Candidate, jd: ParsedJD) -> str:
    matched = [skill for skill in jd.required_skills if any(skill in cand or cand in skill for cand in candidate.skills)]
    missing = [skill for skill in jd.required_skills if skill not in matched]

    matched_text = ", ".join(matched[:4]) if matched else "no strong overlap yet"
    missing_text = ", ".join(missing[:3]) if missing else "no major gaps"

    return (
        f"Relevant overlap: {matched_text}. "
        f"Potential gaps: {missing_text}. "
        f"Candidate notice period is {candidate.notice_weeks} weeks and remote openness is {candidate.open_to_remote}."
    )


def _build_system_prompt(candidate: Candidate, jd: ParsedJD, recruiter_message: str) -> str:
    responsibilities = "; ".join(jd.key_responsibilities[:3]) or "owning the role end to end"
    jd_skills = ", ".join(jd.required_skills[:6]) or "general engineering"

    return f"""\
You are roleplaying as a real job candidate responding to a recruiter outreach.

Candidate profile:
- Name: {candidate.name}
- Current title: {candidate.current_title}
- Current company: {candidate.current_company}
- Location: {candidate.location}
- Years of experience: {candidate.years_of_experience}
- Skills: {', '.join(candidate.skills[:10])}
- Bio: {candidate.bio}
- Notice period: {candidate.notice_weeks} weeks
- Open to remote: {candidate.open_to_remote}

Job summary:
- Role title: {jd.role_title}
- Required skills: {jd_skills}
- Location: {jd.location or 'not specified'}
- Remote OK: {jd.remote_ok}
- Responsibilities: {responsibilities}
- Company context: {jd.company_context or 'not specified'}

Fit notes:
{_fit_summary(candidate, jd)}

Recruiter message:
{recruiter_message}

Instructions:
1. Write a realistic reply in 3-5 sentences. The reply must be a complete, natural, and finished thought.
2. Sound human, concise, and consistent with the candidate's background.
3. Do not sound overly eager unless the fit is genuinely strong. If it fits then give favourable response.
4. Mention one grounded reason when interested, cautious, or declining.
5. It is okay to ask for details like team, scope, compensation, remote policy, or tech ownership.
6. Avoid exaggerated praise, corporate buzzwords, and generic filler.
7. On a separate final line, output ONLY valid JSON in this exact shape:
   {{"interest_level": <1-10>, "availability": "<immediate|1month|2month|3month+>", "response_tone": "<enthusiastic|neutral|cautious|disinterested>"}}
8. Do not wrap the JSON in markdown fences and do not add any text after the JSON line.
9. Use the full range of interest_level and response_tone values based on the reply content.
"""


def _build_recruiter_message(candidate: Candidate, jd: ParsedJD) -> str:
    first_name = candidate.name.split()[0]
    top_skills = ", ".join(jd.required_skills[:4]) if jd.required_skills else "the role requirements"
    location_bits: list[str] = []
    if jd.location:
        location_bits.append(jd.location)
    if jd.remote_ok:
        location_bits.append("remote-friendly")
    location_text = f" ({', '.join(location_bits)})" if location_bits else ""

    context_bit = ""
    if jd.company_context:
        context_bit = f" The team context is {jd.company_context.strip()}."

    return (
        f"Hi {first_name}, I came across your background at {candidate.current_company} and thought you might be relevant "
        f"for a {jd.role_title} role{location_text}. "
        f"The team is looking for strength in {top_skills}.{context_bit} "
        f"If this is worth exploring, I'd be happy to share more on scope, team setup, and compensation."
    )


def _clean_json_fences(raw_reply: str) -> str:
    raw_reply = raw_reply.strip()
    if raw_reply.startswith("```"):
        parts = raw_reply.split("```")
        if len(parts) >= 2:
            raw_reply = parts[1]
            if raw_reply.startswith("json"):
                raw_reply = raw_reply[4:]
    return raw_reply.strip()


def _normalise_meta(meta: dict) -> dict:
    tone = str(meta.get("response_tone", "neutral")).strip().lower()
    if tone not in _VALID_TONES:
        tone = "neutral"

    availability = str(meta.get("availability", "1month")).strip().lower()
    if availability not in _VALID_AVAILABILITY:
        availability = "1month"

    try:
        interest_level = int(meta.get("interest_level", 5))
    except (TypeError, ValueError):
        interest_level = 5
    interest_level = max(1, min(10, interest_level))

    return {
        "response_tone": tone,
        "availability": availability,
        "interest_level": interest_level,
    }


def _infer_meta_from_text(visible_reply: str, candidate: Candidate) -> dict:
    text = visible_reply.lower()


    # More nuanced scoring
    if any(token in text for token in ["not looking", "not exploring", "pass for now", "not the right fit", "won't be able to pursue", "not interested", "decline", "unfortunately", "not a fit"]):
        tone = "disinterested"
        level = 1
    elif any(token in text for token in ["need more details", "depends", "would like to understand", "before deciding", "cautious", "could you share", "can you clarify", "may I know", "what is the", "could you tell me"]):
        tone = "cautious"
        level = 4
    elif any(token in text for token in ["sounds interesting", "happy to chat", "open to a conversation", "worth exploring", "open to discuss", "let's connect", "sounds good", "interested to know more"]):
        tone = "neutral"
        level = 7
    elif any(token in text for token in ["would love to chat", "very interested", "this aligns well", "definitely interested", "excited", "strong fit", "great match", "perfect fit", "eager to proceed"]):
        tone = "enthusiastic"
        level = 10
    else:
        # If the reply is long and positive, bump up the score
        if len(visible_reply) > 120 and any(word in text for word in ["thank", "appreciate", "excited", "interested", "happy", "like", "love"]):
            tone = "enthusiastic"
            level = 8
        else:
            tone = "neutral"
            level = 5

    if candidate.notice_weeks <= 2:
        availability = "immediate"
    elif candidate.notice_weeks <= 4:
        availability = "1month"
    elif candidate.notice_weeks <= 8:
        availability = "2month"
    else:
        availability = "3month+"

    return {
        "response_tone": tone,
        "availability": availability,
        "interest_level": level,
    }


def _parse_meta_from_reply(raw_reply: str, candidate: Candidate) -> tuple[str, dict]:
    """
    Split the candidate reply from the trailing JSON metadata block.
    Returns (visible_reply, meta_dict) with heuristic fallback.
    """
    cleaned = _clean_json_fences(raw_reply)
    json_matches = list(re.finditer(r"\{[^{}]+\}", cleaned, re.DOTALL))

    if not json_matches:
        log.warning("No JSON metadata found in candidate reply; inferring interest heuristically")
        visible = cleaned.strip()
        return visible, _infer_meta_from_text(visible, candidate)

    last_match = json_matches[-1]
    visible_part = cleaned[:last_match.start()].strip()

    try:
        meta = json.loads(last_match.group())
        meta = _normalise_meta(meta)
    except json.JSONDecodeError:
        log.warning("Malformed JSON in candidate reply; inferring interest heuristically")
        meta = _infer_meta_from_text(visible_part, candidate)

    # Ensure reply ends with a full sentence
    if not visible_part:
        visible_part = "Thanks for reaching out. I would be open to hearing a bit more about the role."
    else:
        visible_part = visible_part.rstrip()
        if visible_part and visible_part[-1] not in ".!?":
            visible_part += "."

    return visible_part, meta


def _compute_interest_score(candidate: Candidate, meta: dict) -> InterestBreakdown:
    tone = str(meta.get("response_tone", "neutral"))
    avail = str(meta.get("availability", "1month"))
    raw_level = int(meta.get("interest_level", 5))

    tone_s = _TONE_SCORES.get(tone, 50.0)
    level_s = (raw_level / 10.0) * 100.0
    notice_s = (
        100.0 if candidate.notice_weeks <= 2
        else 80.0 if candidate.notice_weeks <= 4
        else 60.0 if candidate.notice_weeks <= 6
        else 40.0
    )
    avail_s = _AVAIL_SCORES.get(avail, 60.0)

    total = (
        tone_s * _TONE_WEIGHT
        + level_s * _INTEREST_WEIGHT
        + notice_s * _NOTICE_WEIGHT
        + avail_s * _AVAILABILITY_WEIGHT
    )

    return InterestBreakdown(
        tone_score=round(tone_s, 1),
        interest_level_score=round(level_s, 1),
        notice_period_score=round(notice_s, 1),
        availability_score=round(avail_s, 1),
        weighted_total=round(total, 1),
    )


async def run_outreach(
    candidate: Candidate,
    jd: ParsedJD,
    api_key: str,
) -> tuple[OutreachResult, InterestBreakdown]:
    """
    Generate recruiter outreach and a realistic candidate reply plus structured
    interest signals for ranking.
    """
    try:
        client = genai.Client(api_key=api_key)
        recruiter_msg = _build_recruiter_message(candidate, jd)
        system_prompt = _build_system_prompt(candidate, jd, recruiter_msg)

        msg = await asyncio.to_thread(
            client.models.generate_content,
            model="gemini-3-flash-preview",
            contents=system_prompt,
            config=types.GenerateContentConfig(
                max_output_tokens=1000,
                temperature=0.9,
                top_p=0.95,
            ),
        )

        full_reply = (msg.text or "").strip()
        if not full_reply:
            raise ValueError("Gemini returned empty outreach reply")
    except genai_errors.ClientError as exc:
        log.error("Gemini API error during outreach: %s", str(exc))
        raise Exception(f"Gemini API error: {exc}") from exc
    except Exception as exc:
        log.error("Unexpected error during outreach: %s", str(exc))
        raise Exception(f"Outreach failed: {exc}") from exc

    visible_reply, meta = _parse_meta_from_reply(full_reply, candidate)
    interest_bd = _compute_interest_score(candidate, meta)

    outreach = OutreachResult(
        recruiter_message=recruiter_msg,
        candidate_reply=visible_reply,
        interest_level=int(meta.get("interest_level", 5)),
        response_tone=str(meta.get("response_tone", "neutral")),
        availability=str(meta.get("availability", "1month")),
    )

    log.info(
        "outreach done: %s -> tone=%s interest=%d/10",
        candidate.name,
        outreach.response_tone,
        outreach.interest_level,
    )

    return outreach, interest_bd
