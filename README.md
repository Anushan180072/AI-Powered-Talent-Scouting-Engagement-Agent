# AI Talent Scouting & Engagement Agent

A production-grade FastAPI service that takes a raw Job Description, discovers matching candidates from a live SQLite-backed pool, simulates conversational recruiter outreach using Google Gemini, and returns a ranked shortlist scored on two independent dimensions: **Match Score** and **Interest Score**.

Comes with a full browser UI ("Control Room") that streams every pipeline stage live over Server-Sent Events.

---

## What it does

```
Job Description (text or PDF)
        │
        ▼
┌───────────────┐   Gemini API   ┌──────────────────┐
│   JD Parser   │ ────────────►  │   ParsedJD object │
│ (jd_parser)   │   1 LLM call   │  skills, exp, loc │
└───────────────┘                └────────┬─────────┘
                                          │
                                          ▼
                                 ┌─────────────────┐
                                 │  Match Engine   │  ← pure Python, free
                                 │ (match_engine)  │    no LLM call
                                 └────────┬────────┘
                                          │  sorted by match score
                                 top-N selected for outreach
                                          │
                          ┌───────────────┴──────────────┐
                          │   asyncio.gather (concurrent) │
                          │   Outreach Agent              │  N × Gemini calls
                          │   (outreach_agent)            │
                          └───────────────┬──────────────┘
                                          │
                                 ┌────────┴────────┐
                                 │     Ranker      │
                                 │   (ranker)      │  combined = match×0.6 + interest×0.4
                                 └────────┬────────┘
                                          │
                                 Ranked Shortlist
                              (JSON response or SSE stream)
```

---

## Scoring explained

### Match Score (0–100) — no LLM, pure Python

| Dimension | Weight | How it works |
|---|---|---|
| Skills overlap | **40%** | Required skills matched ÷ total required × 80 + nice-to-have bonus × 20. Bidirectional substring match so `node` matches `node.js`. |
| Experience fit | **30%** | Full marks when inside the JD band. Under-qualified: −20 pts/year below minimum. Over-qualified: −8 pts/year above max (softer penalty). |
| Role alignment | **20%** | Candidate title / skills matched against role-type keyword clusters (frontend, backend, fullstack, ml, devops, data). |
| Location / remote | **10%** | 100 when role is remote-ok and candidate accepts remote. Falls back to city substring match for on-site roles. |

### Interest Score (0–100) — extracted from Gemini's simulated reply

Gemini adopts the candidate's full persona (title, company, bio, notice period) and writes a realistic LinkedIn-style reply. A hidden JSON line at the end of every reply carries structured signals:

```json
{"interest_level": 8, "availability": "1month", "response_tone": "enthusiastic"}
```

| Dimension | Weight | Signal source |
|---|---|---|
| Response tone | **35%** | enthusiastic=100 / neutral=60 / cautious=35 / disinterested=10 |
| Interest level | **30%** | 1–10 self-reported by the model, scaled to 0–100 |
| Notice period | **20%** | ≤2w=100, ≤4w=80, ≤6w=60, >6w=40 |
| Availability | **15%** | immediate=100, 1month=80, 2month=60, 3month+=30 |

### Combined Rank Score

```
rank_score = match_score × 0.60 + interest_score × 0.40
```

Match is weighted higher because profile fit is objective and verifiable. Interest from a cold outreach is inherently noisy.

---

## Project structure

```
talent_scout/
├── main.py                # FastAPI app — all HTTP endpoints, middleware, lifespan
├── models.py              # All Pydantic models (ParsedJD, MatchBreakdown, RankedCandidate …)
├── candidate_store.py     # SQLite-backed candidate repository with seed data
├── candidate_parser.py    # Gemini-powered resume → Candidate parser
├── jd_parser.py           # Gemini-powered JD text → ParsedJD parser
├── jd_sources.py          # PDF + TXT file extraction helpers (uses pypdf)
├── match_engine.py        # Deterministic weighted match scorer (no LLM)
├── outreach_agent.py      # Gemini persona outreach + interest scorer
├── pipeline.py            # Orchestrator: blocking run_pipeline + SSE stream_pipeline
├── ranker.py              # Final sort, combined score, recruiter summary generator
├── requirements.txt       # Pinned Python dependencies
├── candidates.db          # SQLite database (auto-created on first run)
├── ui/
│   ├── index.html         # "Control Room" browser UI
│   ├── app.js             # All frontend logic — SSE consumer, form handling, rendering
│   └── style.css          # Full visual design system
├── tests/
│   └── test_scoring.py    # 13 unit tests — match engine + ranker, no API key needed
├── sample_request.json    # Example POST body for /scout
└── sample_output.json     # Full example ranked shortlist response
```

---

## Local setup

### Prerequisites

- Python >=3.11
- A Google Gemini API key — get one free at [https://aistudio.google.com/apikey](https://aistudio.google.com/apikey)

---

### Step 1 — Clone or copy the project

```bash
# If you have git
git clone https://github.com/Anushan180072/AI-Powered-Talent-Scouting-Engagement-Agent.git
cd talent_scout

# Or just copy all files into a folder called talent_scout
```

---

### Step 2 — Create a virtual environment

```bash
python3 -m venv .venv
```

Activate it:

```bash
# macOS / Linux
source .venv/bin/activate

# Windows (Command Prompt)
.venv\Scripts\activate.bat

# Windows (PowerShell)
.venv\Scripts\Activate.ps1
```

---

### Step 3 — Install dependencies

```bash
pip install -r requirements.txt
```

`requirements.txt` installs:

| Package | Purpose |
|---|---|
| `fastapi` | Web framework + automatic OpenAPI docs |
| `uvicorn[standard]` | ASGI server with WebSocket support for SSE |
| `google-genai` | Gemini SDK — used for JD parsing, resume parsing, and outreach |
| `pydantic` | Data validation for all request/response models |
| `httpx` | Async HTTP client (used internally by google-genai) |
| `pypdf` | PDF text extraction for JD and resume uploads |
| `python-multipart` | Multipart form data support for file uploads |
| `pytest` | Test runner |
| `anyio` | Async primitives required by FastAPI |

---

### Step 4 — Place the UI files

The UI must live in a folder called `ui/` inside the project root:

```
talent_scout/
└── ui/
    ├── index.html
    ├── app.js
    └── style.css
```

The server mounts this folder at `/ui` and serves `index.html` at the root `/` URL automatically.

---

### Step 5 — Start the server

```bash
uvicorn main:app --reload --port 8000
```

You should see:

```
INFO     Talent Scout Agent starting - candidate pool size: 12
INFO     Application startup complete.
INFO     Uvicorn running on http://127.0.0.1:8000
```

The SQLite database `candidates.db` is created automatically and seeded with 12 example candidates on the very first run. You do not need to do anything to set it up.

---

### Step 6 — Open the UI

Navigate to [http://localhost:8000](http://localhost:8000) in your browser.

You will see the **Talent Scout Control Room** — a full-page interface with four panels:

- **Launch a talent search** — paste or upload a JD, import candidate resumes, configure the run
- **Pipeline activity** — live stage progress, event log, and counters
- **Role intelligence** — parsed JD breakdown after stage 1 completes
- **Ranked candidate slate** — final shortlist with scores, skill gaps, and outreach summaries

---

### Step 7 — Run your first search

1. Paste your Gemini API key into the **Gemini API Key** field.
2. Click **Load sample JD** to prefill a test job description, or paste your own.
3. Optionally upload candidate resume PDFs or TXT files to expand the pool.
4. Click **Run talent scout**.

Watch the pipeline stream live — JD parse → candidate matching → outreach simulation → ranked shortlist.

---

## API endpoints

The server also exposes a full REST API usable independently of the UI.

### `POST /scout` — Full pipeline, blocking

Runs the complete pipeline and returns once all outreach is finished.

```bash
curl -X POST http://localhost:8000/scout \
  -H "Content-Type: application/json" \
  -d @sample_request.json
```

**Request body:**

```json
{
  "job_description": "We are looking for a Senior Full Stack Engineer...",
  "top_n_for_outreach": 5,
  "gemini_api_key": "YOUR_GEMINI_API_KEY_HERE"
}
```

**Response:** Full `ScoutResponse` with `parsed_jd`, `shortlist`, `total_candidates_screened`, and `processing_notes`. See `sample_output.json` for a complete real example.

---

### `POST /scout/stream` — Live progress via Server-Sent Events

Same as `/scout` but streams events in real time as each stage completes. This is what the browser UI uses.

```bash
curl -N -X POST http://localhost:8000/scout/stream \
  -H "Content-Type: application/json" \
  -d @sample_request.json
```

Each event arrives as `data: <json>\n\n`. Event types:

| Event | When | Key fields in payload |
|---|---|---|
| `jd_parsed` | After JD extraction | Full `ParsedJD` fields |
| `candidate_matched` | Once per candidate | `name`, `match_score`, `matched_skills`, `missing_skills` |
| `outreach_complete` | As each outreach finishes | `name`, `tone`, `interest_level`, `interest_score`, `candidate_reply` |
| `shortlist_ready` | Final event | Full `shortlist` array, `total_screened` |
| `error` | On failure | `message` |

---

### `POST /scout/pdf` — Run from a PDF job description

Upload a PDF file instead of pasting JD text.

```bash
curl -X POST http://localhost:8000/scout/pdf \
  -F "gemini_api_key=YOUR_KEY" \
  -F "top_n_for_outreach=5" \
  -F "jd_file=@job_description.pdf"
```

---

### `POST /scout/pdf/stream` — Stream from a PDF JD

Same as `/scout/pdf` but streams SSE events.

---

### `GET /candidates` — List the candidate pool

```bash
curl http://localhost:8000/candidates
```

---

### `POST /candidates` — Add or update a single candidate

```bash
curl -X POST http://localhost:8000/candidates \
  -H "Content-Type: application/json" \
  -d '{
    "id": "c013",
    "name": "Kavya Reddy",
    "current_title": "Backend Engineer",
    "current_company": "Ola",
    "location": "Bangalore",
    "years_of_experience": 4,
    "skills": ["python", "fastapi", "postgresql", "aws"],
    "open_to_remote": true,
    "notice_weeks": 4,
    "expected_ctc_lpa": 21.0,
    "bio": "Python backend engineer at Ola, focused on ride-matching services."
  }'
```

---

### `POST /candidates/import` — Bulk import candidates

```bash
curl -X POST http://localhost:8000/candidates/import \
  -H "Content-Type: application/json" \
  -d '{"candidates": [{ ... }, { ... }]}'
```

---

### `POST /candidates/upload` — Upload and parse resume PDFs or TXT files

Resumes are parsed by Gemini and saved directly to the candidate pool.

```bash
curl -X POST http://localhost:8000/candidates/upload \
  -F "gemini_api_key=YOUR_KEY" \
  -F "resume_files=@priya_resume.pdf" \
  -F "resume_files=@arjun_resume.txt"
```

---

### `DELETE /candidates/{candidate_id}` — Remove a candidate

```bash
curl -X DELETE http://localhost:8000/candidates/c013
```

---

### `GET /health` — Liveness check

```bash
curl http://localhost:8000/health
# {"status": "ok", "candidate_pool_size": 12}
```

### `GET /docs` — Interactive API docs

FastAPI auto-generates Swagger UI at [http://localhost:8000/docs](http://localhost:8000/docs). Every endpoint, request model, and response schema is documented there.

---

## Running the tests

```bash
# From the project root, with the virtualenv active
pytest tests/test_scoring.py -v
```

Expected output: **13 passed** in approximately 0.3 seconds. No Gemini API key is required — all tests cover only the deterministic Python scoring logic in `match_engine.py` and `ranker.py`.

Test coverage includes:
- High-match candidate scores ≥ 70 on a matching JD
- Low-match candidate (iOS dev) scores < 55 on a fullstack JD
- Matched + missing skills always sum to total required skills
- Remote-ok roles give full location score to remote-open candidates
- Experience within band scores exactly 100; below band is penalised
- All 12 candidates return valid scores in 0–100 range
- Ranker sort order is descending, rank numbers are always sequential
- Combined score formula is mathematically exact

---

## How the candidate pool works

The candidate pool is stored in a SQLite database (`candidates.db`) that is created and seeded on first run. The seed data contains 12 example candidates covering a range of engineering profiles — full stack, backend, ML, DevOps, frontend, data engineering, mobile, and security.

Because it is a real database, candidate records **persist between server restarts**. You can:

- Add candidates manually via `POST /candidates` or `POST /candidates/import`
- Upload and auto-parse resumes via `POST /candidates/upload` (uses Gemini)
- Delete individual candidates via `DELETE /candidates/{id}`
- Reset to the 12 seed candidates by deleting `candidates.db` and restarting the server

---

## API cost estimate

For a pool of 12 candidates with `top_n_for_outreach=5`:

| Call | Approx tokens | Notes |
|---|---|---|
| JD parse | ~800 in + ~400 out | One call per scout run |
| Each outreach | ~500 in + ~300 out | × top_n, runs concurrently |
| **Total (n=5)** | **~5,300 tokens** | Well within Gemini free tier |

Resume parsing costs an additional ~600 tokens per file uploaded.

---

## Sample output (abridged)

```json
{
  "parsed_jd": {
    "role_title": "Senior Full Stack Engineer",
    "required_skills": ["react", "node.js", "typescript", "postgresql", "aws"],
    "min_experience_years": 4,
    "max_experience_years": 8,
    "location": "Bangalore",
    "remote_ok": true
  },
  "total_candidates_screened": 12,
  "shortlist": [
    {
      "rank": 1,
      "name": "Priya Sharma",
      "match_score": 100.0,
      "interest_score": 90.0,
      "combined_rank_score": 96.0,
      "recruiter_summary": "Matches 5/5 required skills (react, node.js, typescript); enthusiastic response, available in ~1 month.",
      "outreach": {
        "candidate_reply": "Hey! This sounds really exciting — the stack is right up my alley...",
        "response_tone": "enthusiastic",
        "availability": "1month"
      }
    },
    {
      "rank": 2,
      "name": "Rohan Joshi",
      "match_score": 88.3,
      "interest_score": 63.0,
      "combined_rank_score": 78.2,
      "recruiter_summary": "Matches 4/5 required skills (react, node.js, typescript); neutral response, available in ~2 months. Gaps: postgresql."
    }
  ]
}
```

---

## Common issues

**`ModuleNotFoundError: No module named 'google.genai'`**
Run `pip install -r requirements.txt` with your virtualenv active. The package name is `google-genai`, not `google-generativeai`.

**`candidates.db` not found / empty pool**
The database is created in the same directory as `main.py` on first request. Make sure you are running uvicorn from the project root folder, not from a subdirectory.

**UI shows "UI not found" at `http://localhost:8000`**
The `ui/` folder must exist in the same directory as `main.py`. Create it and place `index.html`, `app.js`, and `style.css` inside.

**Gemini API error: 400 INVALID_ARGUMENT**
Check that your API key is valid and that `gemini-3-flash-preview` is available in your region. You can test the key at [https://aistudio.google.com](https://aistudio.google.com).

**PDF extraction returns "not enough readable text"**
`pypdf` can only extract text from text-based PDFs. Scanned image PDFs require OCR and are not supported. Export the JD as a text-based PDF from Word or Google Docs, or paste the text directly.

---

## Extending for production

| What to change | Where | Notes |
|---|---|---|
| Real candidate database | `candidate_store.py` | Replace SQLite with PostgreSQL using `asyncpg` or SQLAlchemy async. The `get_all_candidates()` interface stays the same. |
| Rate limit concurrent outreach | `pipeline.py` | Wrap `run_outreach` calls with `asyncio.Semaphore(N)` to stay within Gemini per-minute token limits. |
| Move API key out of request body | `models.py` + `main.py` | Accept the key from an `Authorization: Bearer` header or environment variable instead of the JSON body. |
| Real recruiter outreach | `outreach_agent.py` | Replace the simulated Gemini reply with an actual LinkedIn or email or call or message send + webhook listener for real replies. |
| Persistent run history | `main.py` | Write each `ScoutResponse` to a `runs` table in the database after the pipeline completes. |
| Semantic skill matching | `match_engine.py` | Add `sentence-transformers` cosine similarity on top of the current substring match for better coverage of synonyms (e.g. `JS` → `javascript`). |
