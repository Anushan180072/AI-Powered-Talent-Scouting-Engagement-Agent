"""
Parse resume text into a structured candidate profile using Gemini.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from candidate_store import Candidate

log = logging.getLogger(__name__)

_SYSTEM = """\
You are a precise resume parser. Extract a structured candidate profile from the
resume text. Return ONLY valid JSON, no markdown fences, no prose.

Rules:
- All skills must be lowercase.
- current_company should be the latest or most recent employer. If unknown, use "Unknown".
- location should be a short city or city-country string. If unknown, use "Unknown".
- years_of_experience should be an integer from the resume. If unclear, estimate conservatively.
- open_to_remote should be true only if the resume explicitly suggests openness to remote or distributed work; otherwise false.
- notice_weeks should be an integer. If not present, use 4.
- expected_ctc_lpa should be a number. If not present, use 0.
- bio should be a concise 1-2 sentence summary.
- linkedin_url should be null if not available.
"""

_CANDIDATE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "name": {"type": "STRING"},
        "current_title": {"type": "STRING"},
        "current_company": {"type": "STRING"},
        "location": {"type": "STRING"},
        "years_of_experience": {"type": "INTEGER"},
        "skills": {"type": "ARRAY", "items": {"type": "STRING"}},
        "open_to_remote": {"type": "BOOLEAN"},
        "notice_weeks": {"type": "INTEGER"},
        "expected_ctc_lpa": {"type": "NUMBER"},
        "bio": {"type": "STRING"},
        "linkedin_url": {"type": "STRING", "nullable": True},
    },
    "required": [
        "name",
        "current_title",
        "current_company",
        "location",
        "years_of_experience",
        "skills",
        "open_to_remote",
        "notice_weeks",
        "expected_ctc_lpa",
        "bio",
        "linkedin_url",
    ],
}


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return cleaned or "candidate"


def _candidate_id(file_name: str, name: str, source_text: str) -> str:
    fingerprint = hashlib.sha1(source_text.encode("utf-8", errors="ignore")).hexdigest()[:8]
    stem = file_name.rsplit(".", 1)[0] if "." in file_name else file_name
    return f"{_slugify(name or stem)}-{fingerprint}"


async def parse_candidate_resume(source_text: str, file_name: str, api_key: str) -> Candidate:
    try:
        client = genai.Client(api_key=api_key)
        prompt = f"{_SYSTEM}\n\nResume file name: {file_name}\n\nResume text:\n{source_text}"
        msg = await asyncio.to_thread(
            client.models.generate_content,
            model="gemini-3-flash-preview",
            contents=prompt,
            config=types.GenerateContentConfig(
                max_output_tokens=1800,
                response_mime_type="application/json",
                response_schema=_CANDIDATE_SCHEMA,
            ),
        )
    except genai_errors.ClientError as exc:
        log.error("Gemini API error during resume parsing: %s", str(exc))
        raise ValueError(f"Gemini API error: {exc}") from exc
    except Exception as exc:
        log.error("Unexpected error during resume parsing: %s", str(exc))
        raise ValueError(f"Resume parsing failed: {exc}") from exc

    if not msg or not getattr(msg, "text", None):
        raise ValueError("Gemini API returned empty resume parse response")

    parsed = getattr(msg, "parsed", None)
    if not parsed:
        raise ValueError("Gemini did not return structured resume data")

    skills = tuple(sorted({skill.strip().lower() for skill in parsed["skills"] if skill.strip()}))
    if not skills:
        raise ValueError(f"Resume parse for {file_name} did not contain any usable skills")

    name = parsed["name"].strip() or file_name
    return Candidate(
        id=_candidate_id(file_name, name, source_text),
        name=name,
        current_title=parsed["current_title"].strip() or "Unknown",
        current_company=parsed["current_company"].strip() or "Unknown",
        location=parsed["location"].strip() or "Unknown",
        years_of_experience=max(0, int(parsed["years_of_experience"])),
        skills=skills,
        open_to_remote=bool(parsed["open_to_remote"]),
        notice_weeks=max(0, int(parsed["notice_weeks"])),
        expected_ctc_lpa=max(0.0, float(parsed["expected_ctc_lpa"])),
        bio=parsed["bio"].strip() or "Resume imported from file.",
        linkedin_url=parsed.get("linkedin_url"),
    )
