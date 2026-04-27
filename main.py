"""
FastAPI application for the AI Talent Scouting and Engagement Agent.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from candidate_store import Candidate, count_candidates, delete_candidate, get_all_candidates, get_candidate, init_candidate_store, upsert_candidates
from candidate_parser import parse_candidate_resume
from jd_sources import extract_text_from_pdf_bytes, extract_text_from_upload
from models import CandidateImportRequest, CandidateUpsert, ScoutRequest, ScoutResponse, StreamEvent
from pipeline import _run_pipeline_for_jd_text, _stream_pipeline_for_jd_text, run_pipeline, stream_pipeline

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(name)s - %(message)s",
)
log = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent
UI_DIR = BASE_DIR / "ui"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_candidate_store()
    log.info("Talent Scout Agent starting - candidate pool size: %d", count_candidates())
    yield
    log.info("Talent Scout Agent shutting down")


app = FastAPI(
    title="AI Talent Scouting & Engagement Agent",
    description=(
        "Takes a Job Description, discovers matching candidates, simulates "
        "conversational outreach, and returns a ranked shortlist scored on "
        "Match Score and Interest Score."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

if UI_DIR.exists():
    app.mount("/ui", StaticFiles(directory=UI_DIR), name="ui")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_timing_header(request: Request, call_next):
    t0 = time.perf_counter()
    response = await call_next(request)
    elapsed = round((time.perf_counter() - t0) * 1000)
    response.headers["X-Process-Time-Ms"] = str(elapsed)
    return response


@app.get("/", include_in_schema=False)
async def root():
    if UI_DIR.exists():
        return FileResponse(UI_DIR / "index.html")
    raise HTTPException(status_code=404, detail="UI not found.")


@app.get("/health", tags=["utility"])
async def health():
    return {"status": "ok", "candidate_pool_size": count_candidates()}


@app.get("/candidates", tags=["utility"])
async def list_candidates():
    return [_candidate_to_response(candidate) for candidate in get_all_candidates()]


@app.post("/candidates", tags=["utility"], summary="Create or update one candidate")
async def create_or_update_candidate(candidate: CandidateUpsert):
    upsert_candidates([_to_candidate(candidate)])
    return {"status": "ok", "updated": 1, "candidate_id": candidate.id}


@app.post("/candidates/import", tags=["utility"], summary="Bulk import candidates")
async def import_candidates(req: CandidateImportRequest):
    count = upsert_candidates([_to_candidate(candidate) for candidate in req.candidates])
    return {"status": "ok", "updated": count}


@app.post("/candidates/upload", tags=["utility"], summary="Upload candidate resumes as PDF or TXT")
async def upload_candidate_resumes(
    gemini_api_key: str = Form(...),
    resume_files: list[UploadFile] = File(...),
):
    if not gemini_api_key:
        raise HTTPException(status_code=400, detail="gemini_api_key is required.")
    if not resume_files:
        raise HTTPException(status_code=400, detail="Please upload at least one resume file.")

    before_count = count_candidates()
    parsed_candidates: list[Candidate] = []
    upload_results: list[dict] = []
    failures: list[dict] = []

    for resume_file in resume_files:
        try:
            file_bytes = await resume_file.read()
            source_text = extract_text_from_upload(resume_file.filename, file_bytes)
            candidate = await parse_candidate_resume(source_text, resume_file.filename, gemini_api_key)
            existing_candidate = get_candidate(candidate.id)
            parsed_candidates.append(candidate)
            upload_results.append(
                {
                    "file_name": resume_file.filename,
                    "candidate_id": candidate.id,
                    "candidate_name": candidate.name,
                    "action": "updated" if existing_candidate else "created",
                }
            )
        except Exception as exc:
            failures.append({"file_name": resume_file.filename, "error": str(exc)})

    if parsed_candidates:
        upsert_candidates(parsed_candidates)

    after_count = count_candidates()

    return {
        "status": "ok" if parsed_candidates else "error",
        "uploaded": len(resume_files),
        "imported": len(parsed_candidates),
        "candidate_pool_before": before_count,
        "candidate_pool_after": after_count,
        "failed": failures,
        "results": upload_results,
        "candidates": [_candidate_to_response(candidate) for candidate in parsed_candidates],
    }


@app.delete("/candidates/{candidate_id}", tags=["utility"], summary="Delete one candidate")
async def remove_candidate(candidate_id: str):
    deleted = delete_candidate(candidate_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Candidate not found.")
    return {"status": "ok", "deleted": True, "candidate_id": candidate_id}


@app.post(
    "/scout",
    response_model=ScoutResponse,
    tags=["scout"],
    summary="Run the full talent scouting pipeline",
    responses={
        200: {"description": "Ranked shortlist ready"},
        400: {"description": "Bad request - invalid JD or missing API key"},
        502: {"description": "Gemini API error"},
    },
)
async def scout(req: ScoutRequest) -> ScoutResponse:
    if not req.gemini_api_key:
        raise HTTPException(status_code=400, detail="gemini_api_key is required.")

    try:
        return await run_pipeline(req)
    except ValueError as exc:
        error_msg = str(exc)
        log.error("JD parsing error: %s", error_msg)
        raise HTTPException(status_code=400, detail=error_msg) from exc
    except RuntimeError as exc:
        error_msg = str(exc)
        log.error("Pipeline error: %s", error_msg)
        raise HTTPException(status_code=502, detail=error_msg) from exc
    except Exception as exc:
        error_msg = str(exc)
        log.exception("Unexpected error in pipeline")
        raise HTTPException(status_code=500, detail=error_msg) from exc


@app.post(
    "/scout/stream",
    tags=["scout"],
    summary="Stream pipeline progress via Server-Sent Events",
    response_class=StreamingResponse,
)
async def scout_stream(req: ScoutRequest):
    if not req.gemini_api_key:
        raise HTTPException(status_code=400, detail="gemini_api_key is required.")

    async def event_generator():
        try:
            async for event in stream_pipeline(req):
                payload = json.dumps({"event": event.event, "payload": event.payload}, ensure_ascii=False)
                yield f"data: {payload}\n\n"
                await asyncio.sleep(0)
        except Exception as exc:
            log.exception("Stream pipeline crashed")
            err_payload = json.dumps({"event": "error", "payload": {"message": str(exc)}})
            yield f"data: {err_payload}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.post(
    "/scout/pdf",
    response_model=ScoutResponse,
    tags=["scout"],
    summary="Run the full pipeline from an uploaded JD PDF",
)
async def scout_pdf(
    gemini_api_key: str = Form(...),
    top_n_for_outreach: int = Form(5),
    jd_file: UploadFile = File(...),
) -> ScoutResponse:
    if not gemini_api_key:
        raise HTTPException(status_code=400, detail="gemini_api_key is required.")
    if not jd_file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Please upload a PDF file.")

    try:
        pdf_bytes = await jd_file.read()
        job_description = extract_text_from_pdf_bytes(pdf_bytes)
        return await _run_pipeline_for_jd_text(job_description, top_n_for_outreach, gemini_api_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        log.exception("Unexpected error in PDF scout pipeline")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post(
    "/scout/pdf/stream",
    tags=["scout"],
    summary="Stream pipeline progress from an uploaded JD PDF",
    response_class=StreamingResponse,
)
async def scout_pdf_stream(
    gemini_api_key: str = Form(...),
    top_n_for_outreach: int = Form(5),
    jd_file: UploadFile = File(...),
):
    if not gemini_api_key:
        raise HTTPException(status_code=400, detail="gemini_api_key is required.")
    if not jd_file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Please upload a PDF file.")

    pdf_bytes = await jd_file.read()
    try:
        job_description = extract_text_from_pdf_bytes(pdf_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    async def event_generator():
        try:
            async for event in _stream_pipeline_for_jd_text(
                job_description,
                top_n_for_outreach,
                gemini_api_key,
            ):
                payload = json.dumps({"event": event.event, "payload": event.payload}, ensure_ascii=False)
                yield f"data: {payload}\n\n"
                await asyncio.sleep(0)
        except Exception as exc:
            log.exception("PDF stream pipeline crashed")
            err_payload = json.dumps({"event": "error", "payload": {"message": str(exc)}})
            yield f"data: {err_payload}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.exception_handler(Exception)
async def global_exception_handler(_request: Request, exc: Exception):
    log.exception("Unhandled exception")
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error. Check server logs."},
    )


def _to_candidate(payload: CandidateUpsert) -> Candidate:
    return Candidate(
        id=payload.id,
        name=payload.name,
        current_title=payload.current_title,
        current_company=payload.current_company,
        location=payload.location,
        years_of_experience=payload.years_of_experience,
        skills=tuple(payload.skills),
        open_to_remote=payload.open_to_remote,
        notice_weeks=payload.notice_weeks,
        expected_ctc_lpa=payload.expected_ctc_lpa,
        bio=payload.bio,
        linkedin_url=payload.linkedin_url,
    )


def _candidate_to_response(candidate: Candidate) -> dict:
    return {
        "id": candidate.id,
        "name": candidate.name,
        "title": candidate.current_title,
        "company": candidate.current_company,
        "location": candidate.location,
        "experience_years": candidate.years_of_experience,
        "skills": list(candidate.skills),
        "open_to_remote": candidate.open_to_remote,
        "notice_weeks": candidate.notice_weeks,
        "expected_ctc_lpa": candidate.expected_ctc_lpa,
        "bio": candidate.bio,
        "linkedin_url": candidate.linkedin_url,
    }
