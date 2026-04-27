"""
Candidate repository backed by SQLite.

On first run the database is
seeded once with example candidates, after that you can add or import records
through API endpoints without changing Python code.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

DB_PATH = Path(__file__).resolve().parent / "candidates.db"


@dataclass(frozen=True)
class Candidate:
    id: str
    name: str
    current_title: str
    current_company: str
    location: str
    years_of_experience: int
    skills: tuple[str, ...]
    open_to_remote: bool
    notice_weeks: int
    expected_ctc_lpa: float
    bio: str
    linkedin_url: Optional[str] = None


def _seed_candidates() -> list[Candidate]:
    return [
        Candidate(
            id="c001",
            name="Priya Sharma",
            current_title="Senior Full Stack Engineer",
            current_company="Flipkart",
            location="Bangalore",
            years_of_experience=6,
            skills=("react", "node.js", "typescript", "postgresql", "aws", "graphql", "docker", "redis"),
            open_to_remote=True,
            notice_weeks=4,
            expected_ctc_lpa=28,
            bio="Building scalable e-commerce systems at Flipkart. Love TypeScript and clean architecture.",
        ),
        Candidate(
            id="c002",
            name="Arjun Mehta",
            current_title="Backend Engineer",
            current_company="Swiggy",
            location="Hyderabad",
            years_of_experience=4,
            skills=("python", "django", "fastapi", "redis", "kubernetes", "postgresql", "celery", "rabbitmq"),
            open_to_remote=False,
            notice_weeks=6,
            expected_ctc_lpa=22,
            bio="Python developer focused on high-throughput order-management backends.",
        ),
        Candidate(
            id="c003",
            name="Riya Nair",
            current_title="ML Engineer",
            current_company="Persistent Systems",
            location="Pune",
            years_of_experience=5,
            skills=("python", "pytorch", "tensorflow", "mlflow", "fastapi", "aws sagemaker", "apache spark", "scikit-learn"),
            open_to_remote=True,
            notice_weeks=2,
            expected_ctc_lpa=26,
            bio="Passion for productionising ML models. Built recommendation systems at scale.",
        ),
        Candidate(
            id="c004",
            name="Karan Gupta",
            current_title="Platform / DevOps Engineer",
            current_company="ThoughtWorks",
            location="Mumbai",
            years_of_experience=7,
            skills=("kubernetes", "terraform", "aws", "ci/cd", "docker", "prometheus", "ansible", "golang"),
            open_to_remote=True,
            notice_weeks=8,
            expected_ctc_lpa=32,
            bio="Infrastructure nerd who loves building internal developer platforms.",
        ),
        Candidate(
            id="c005",
            name="Sneha Patil",
            current_title="Frontend Engineer",
            current_company="Razorpay",
            location="Bangalore",
            years_of_experience=3,
            skills=("react", "typescript", "next.js", "tailwindcss", "graphql", "cypress", "webpack"),
            open_to_remote=True,
            notice_weeks=4,
            expected_ctc_lpa=18,
            bio="Frontend-focused. Obsessed with performance and accessibility.",
        ),
        Candidate(
            id="c006",
            name="Vikram Iyer",
            current_title="Full Stack Engineer",
            current_company="Zoho",
            location="Chennai",
            years_of_experience=5,
            skills=("react", "node.js", "mongodb", "aws", "typescript", "rest api", "jest", "sql"),
            open_to_remote=False,
            notice_weeks=4,
            expected_ctc_lpa=24,
            bio="5 years building SaaS products. Strong Node.js microservices background.",
        ),
        Candidate(
            id="c007",
            name="Anjali Reddy",
            current_title="Data Engineer",
            current_company="HSBC Tech",
            location="Hyderabad",
            years_of_experience=4,
            skills=("python", "apache spark", "airflow", "dbt", "snowflake", "sql", "kafka", "aws"),
            open_to_remote=True,
            notice_weeks=3,
            expected_ctc_lpa=20,
            bio="Data pipelines and analytics engineering. Comfortable with modern cloud data stacks.",
        ),
        Candidate(
            id="c008",
            name="Rohan Joshi",
            current_title="Senior React Developer",
            current_company="Paytm",
            location="Delhi",
            years_of_experience=6,
            skills=("react", "redux", "typescript", "node.js", "aws", "graphql", "webpack", "jest"),
            open_to_remote=True,
            notice_weeks=6,
            expected_ctc_lpa=30,
            bio="Led UI platform for a 10M+ user fintech product. Frontend architecture at scale.",
        ),
        Candidate(
            id="c009",
            name="Deepak Kumar",
            current_title="Java Backend Engineer",
            current_company="Infosys",
            location="Bangalore",
            years_of_experience=8,
            skills=("java", "spring boot", "microservices", "kafka", "postgresql", "aws", "docker", "hibernate"),
            open_to_remote=True,
            notice_weeks=8,
            expected_ctc_lpa=34,
            bio="Enterprise Java engineer with a track record of migrating monoliths to microservices.",
        ),
        Candidate(
            id="c010",
            name="Meera Krishnan",
            current_title="Site Reliability Engineer",
            current_company="Freshworks",
            location="Chennai",
            years_of_experience=5,
            skills=("kubernetes", "prometheus", "grafana", "python", "aws", "terraform", "go", "ci/cd"),
            open_to_remote=True,
            notice_weeks=4,
            expected_ctc_lpa=27,
            bio="SRE bridging dev and ops. Reduced P1 incidents by 40% at Freshworks.",
        ),
        Candidate(
            id="c011",
            name="Amit Bansal",
            current_title="iOS Developer",
            current_company="Nykaa",
            location="Mumbai",
            years_of_experience=4,
            skills=("swift", "swiftui", "xcode", "core data", "combine", "rest api", "firebase", "unit testing"),
            open_to_remote=False,
            notice_weeks=4,
            expected_ctc_lpa=21,
            bio="iOS engineer who ships clean, performant apps. Side project hit 50k downloads.",
        ),
        Candidate(
            id="c012",
            name="Nisha Agarwal",
            current_title="Security Engineer",
            current_company="Razorpay",
            location="Bangalore",
            years_of_experience=6,
            skills=("penetration testing", "aws security", "python", "siem", "owasp", "burp suite", "devsecops", "kubernetes"),
            open_to_remote=True,
            notice_weeks=6,
            expected_ctc_lpa=35,
            bio="Application and cloud security specialist. Found and patched critical CVEs at Razorpay.",
        ),
    ]


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _normalise_skills(skills: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    return tuple(sorted({skill.strip().lower() for skill in skills if skill and skill.strip()}))


def _candidate_to_row(candidate: Candidate) -> tuple:
    return (
        candidate.id,
        candidate.name,
        candidate.current_title,
        candidate.current_company,
        candidate.location,
        candidate.years_of_experience,
        json.dumps(list(_normalise_skills(candidate.skills))),
        1 if candidate.open_to_remote else 0,
        candidate.notice_weeks,
        candidate.expected_ctc_lpa,
        candidate.bio,
        candidate.linkedin_url,
    )


def _row_to_candidate(row: sqlite3.Row) -> Candidate:
    return Candidate(
        id=row["id"],
        name=row["name"],
        current_title=row["current_title"],
        current_company=row["current_company"],
        location=row["location"],
        years_of_experience=row["years_of_experience"],
        skills=tuple(json.loads(row["skills_json"])),
        open_to_remote=bool(row["open_to_remote"]),
        notice_weeks=row["notice_weeks"],
        expected_ctc_lpa=row["expected_ctc_lpa"],
        bio=row["bio"],
        linkedin_url=row["linkedin_url"],
    )


def init_candidate_store() -> None:
    with _get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS candidates (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                current_title TEXT NOT NULL,
                current_company TEXT NOT NULL,
                location TEXT NOT NULL,
                years_of_experience INTEGER NOT NULL,
                skills_json TEXT NOT NULL,
                open_to_remote INTEGER NOT NULL,
                notice_weeks INTEGER NOT NULL,
                expected_ctc_lpa REAL NOT NULL,
                bio TEXT NOT NULL,
                linkedin_url TEXT
            )
            """
        )

        row = conn.execute("SELECT COUNT(*) AS cnt FROM candidates").fetchone()
        if row["cnt"] == 0:
            conn.executemany(
                """
                INSERT INTO candidates (
                    id, name, current_title, current_company, location,
                    years_of_experience, skills_json, open_to_remote,
                    notice_weeks, expected_ctc_lpa, bio, linkedin_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [_candidate_to_row(candidate) for candidate in _seed_candidates()],
            )


def get_all_candidates() -> list[Candidate]:
    init_candidate_store()
    with _get_conn() as conn:
        rows = conn.execute("SELECT * FROM candidates ORDER BY name COLLATE NOCASE").fetchall()
    return [_row_to_candidate(row) for row in rows]


def get_candidate(candidate_id: str) -> Optional[Candidate]:
    init_candidate_store()
    with _get_conn() as conn:
        row = conn.execute("SELECT * FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
    return _row_to_candidate(row) if row else None


def count_candidates() -> int:
    init_candidate_store()
    with _get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM candidates").fetchone()
    return int(row["cnt"])


def upsert_candidates(candidates: list[Candidate]) -> int:
    if not candidates:
        return 0

    init_candidate_store()
    with _get_conn() as conn:
        conn.executemany(
            """
            INSERT INTO candidates (
                id, name, current_title, current_company, location,
                years_of_experience, skills_json, open_to_remote,
                notice_weeks, expected_ctc_lpa, bio, linkedin_url
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                current_title=excluded.current_title,
                current_company=excluded.current_company,
                location=excluded.location,
                years_of_experience=excluded.years_of_experience,
                skills_json=excluded.skills_json,
                open_to_remote=excluded.open_to_remote,
                notice_weeks=excluded.notice_weeks,
                expected_ctc_lpa=excluded.expected_ctc_lpa,
                bio=excluded.bio,
                linkedin_url=excluded.linkedin_url
            """,
            [_candidate_to_row(candidate) for candidate in candidates],
        )
    return len(candidates)


def delete_candidate(candidate_id: str) -> bool:
    init_candidate_store()
    with _get_conn() as conn:
        result = conn.execute("DELETE FROM candidates WHERE id = ?", (candidate_id,))
    return result.rowcount > 0


# Backward-compatible export so existing imports do not crash immediately.
ALL_CANDIDATES = get_all_candidates()
