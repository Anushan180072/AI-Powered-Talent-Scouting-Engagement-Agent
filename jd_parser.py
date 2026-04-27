"""
JD Parser

Sends raw job-description text to LLM and gets back a structured
`ParsedJD` object. A tight system prompt + schema-bound JSON response keeps
the output deterministic and cheap.
"""

from __future__ import annotations

import asyncio
import json
import logging

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from models import ParsedJD

log = logging.getLogger(__name__)

# System prompt is kept short to save tokens; schema is explicit so the model
# never has to guess field names.
_SYSTEM = """\
You are a precise job-description parser. Extract structured data from any JD.
Return ONLY valid JSON matching this exact schema no markdown fences, no prose:

{
  "role_title": "<string>",
  "required_skills": ["<string>", ...],
  "nice_to_have_skills": ["<string>", ...],
  "min_experience_years": <int>,
  "max_experience_years": <int>,
  "location": "<string>",
  "remote_ok": <bool>,
  "role_type": "<engineering|ml|data|devops|frontend|backend|fullstack|other>",
  "salary_min_lpa": <float|null>,
  "salary_max_lpa": <float|null>,
  "key_responsibilities": ["<string>", ...],
  "company_context": "<string>"
}

Rules:
- All skill strings must be lowercase.
- If a salary range cannot be determined, use null for both salary fields.
- If experience is ambiguous, default min=2, max=8.
- role_type must be one of the enum values above.
"""

_GEMINI_JD_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "role_title": {"type": "STRING"},
        "required_skills": {"type": "ARRAY", "items": {"type": "STRING"}},
        "nice_to_have_skills": {"type": "ARRAY", "items": {"type": "STRING"}},
        "min_experience_years": {"type": "INTEGER"},
        "max_experience_years": {"type": "INTEGER"},
        "location": {"type": "STRING"},
        "remote_ok": {"type": "BOOLEAN"},
        "role_type": {
            "type": "STRING",
            "enum": ["engineering", "ml", "data", "devops", "frontend", "backend", "fullstack", "other"],
        },
        "salary_min_lpa": {"type": "NUMBER", "nullable": True},
        "salary_max_lpa": {"type": "NUMBER", "nullable": True},
        "key_responsibilities": {"type": "ARRAY", "items": {"type": "STRING"}},
        "company_context": {"type": "STRING"},
    },
    "required": [
        "role_title",
        "required_skills",
        "nice_to_have_skills",
        "min_experience_years",
        "max_experience_years",
        "location",
        "remote_ok",
        "role_type",
        "salary_min_lpa",
        "salary_max_lpa",
        "key_responsibilities",
        "company_context",
    ],
}


def _normalise_skills(data: dict) -> dict:
    data["required_skills"] = [s.lower() for s in data.get("required_skills", [])]
    data["nice_to_have_skills"] = [s.lower() for s in data.get("nice_to_have_skills", [])]
    return data


async def parse_jd(raw_jd: str, api_key: str) -> ParsedJD:
    """
    Parse a raw JD string into a `ParsedJD` model.

    Raises:
        ValueError - if LLM returns unparseable JSON.
        genai_errors.ClientError - on API authentication or request errors.
    """
    try:
        client = genai.Client(api_key=api_key)

        full_prompt = f"""{_SYSTEM}

Parse this job description:

{raw_jd}"""

        msg = await asyncio.to_thread(
            client.models.generate_content,
            model="gemini-3-flash-preview",
            contents=full_prompt,
            config=types.GenerateContentConfig(
                max_output_tokens=2000,
                response_mime_type="application/json",
                response_schema=_GEMINI_JD_SCHEMA,
            ),
        )
    except genai_errors.ClientError as exc:
        log.error("Gemini API error: %s", str(exc))
        raise ValueError(f"Gemini API error: {exc}") from exc
    except Exception as exc:
        log.error("Unexpected error during JD parsing: %s", str(exc))
        raise ValueError(f"JD parsing failed: {exc}") from exc

    if not msg or not hasattr(msg, "text") or not msg.text:
        log.error("Gemini returned empty response")
        raise ValueError("Gemini API returned empty response")

    finish_reason = None
    if getattr(msg, "candidates", None):
        finish_reason = getattr(msg.candidates[0], "finish_reason", None)

    if getattr(msg, "parsed", None):
        parsed = msg.parsed
        if isinstance(parsed, ParsedJD):
            data = parsed.model_dump()
        else:
            data = ParsedJD.model_validate(parsed).model_dump()

        data = _normalise_skills(data)
        log.info(
            "JD parsed -> role=%s req_skills=%d finish_reason=%s",
            data.get("role_title", "?"),
            len(data.get("required_skills", [])),
            finish_reason,
        )
        return ParsedJD(**data)

    raw_text: str = msg.text.strip()

    if raw_text.startswith("```"):
        raw_text = raw_text.split("```")[1]
        if raw_text.startswith("json"):
            raw_text = raw_text[4:]

    raw_text = raw_text.strip()

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        log.error("JD parser received non-JSON response (first 500 chars): %s", raw_text[:500])
        log.error("Full response length: %d characters", len(raw_text))
        log.error("Gemini finish_reason: %s", finish_reason)
        raise ValueError(
            f"Gemini returned incomplete or non-JSON JD parse result "
            f"(finish_reason={finish_reason}): {exc}"
        ) from exc

    data = _normalise_skills(data)

    log.info(
        "JD parsed -> role=%s req_skills=%d finish_reason=%s",
        data.get("role_title", "?"),
        len(data.get("required_skills", [])),
        finish_reason,
    )

    return ParsedJD(**data)
