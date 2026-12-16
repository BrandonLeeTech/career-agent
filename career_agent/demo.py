"""Wholly synthetic, offline, reproducible demo. Never loads a real profile."""

from __future__ import annotations

import tempfile
from datetime import date, timedelta
from pathlib import Path

from .config import default_config, save_json
from .evidence import FACTS, REMOTE_WEIGHTS, WEIGHTS, review_template
from .pipeline import analyze, build_snapshot
from .reporting import write_report
from .state import Store


def fixture_job(number: int, company: str, title: str, day: str, *, remote: bool = True) -> dict:
    return {"key": f"demo:synthetic:{number}", "provider": "demo", "board": "synthetic", "external_id": str(number),
            "company": company, "title": title, "url": f"https://careers.example.test/synthetic/{number}",
            "location": "Taiwan (synthetic)", "workplace": "remote" if remote else "onsite", "employment_type": "Full-time",
            "description": "SYNTHETIC DEMO. Build Python pytest API checks, Docker CI pipelines and Playwright tests. SQL and distributed systems are desired.",
            "source_updated_at": f"{day}T00:00:00+00:00", "verified_at": f"{day}T00:00:00+00:00",
            "status": "open", "is_fixture": True}


def fixture_review(job: dict, day: str, *, score: float = 85, headcount: int = 600, salary: float | None = 1440000) -> dict:
    review = review_template(job)
    for name in FACTS:
        value = name != "closed"
        if name == "headcount":
            value = headcount
        if name == "headcount_scope":
            value = "actual_employer_global" if job["workplace"] == "remote" else "taiwan_operating_entity"
        if name == "remote_taiwan":
            value = job["workplace"] == "remote"
        review["facts"][name] = {"value": value, "source_url": job["url"], "checked_on": day, "note": "Fictional evidence for offline demonstration only."}
    for name in WEIGHTS:
        review["scores"][name] = {"value": score, "source_url": job["url"], "checked_on": day, "note": f"Synthetic {name} assessment, not employer evidence."}
    for name in REMOTE_WEIGHTS:
        review["remote_scores"][name] = {"value": score, "source_url": job["url"], "checked_on": day, "note": "Synthetic independent remote assessment."}
    review["salary"].update(currency="TWD", annual_guaranteed_min=salary, source_url=job["url"], checked_on=day,
                             note="Fictional guaranteed-cash figure for tests; no real employer promise.")
    for name, value in (("career_ceiling", score + 3), ("hiring_difficulty", score - 8)):
        review[name] = {"value": value, "source_url": job["url"], "checked_on": day,
                        "note": "Synthetic platform ownership estimate; no interview/advancement guarantee."}
    review.update(company_attraction="Demo: product engineering focus", personal_fit="Demo: matching Python/CI experience",
                  hiring_feasibility="Demo: review SQL and system fundamentals; no probability estimated")
    review["metadata"].update(product="Synthetic developer tooling", employing_entity="Fictional employer",
                               degree_requirement="Synthetic: bachelor's or equivalent experience", school_preference="Not specified",
                               next_action="Inspect the sample evidence and tests; do not apply to fictional jobs",
                               likely_blocker="Synthetic SQL/API concurrency exercise")
    return review


def run_demo(day: str) -> tuple[Path, dict]:
    date.fromisoformat(day)
    previous = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    root = Path(tempfile.mkdtemp(prefix="career-agent-demo-"))
    directory = root / "demo"
    config = default_config(["SDET", "Test Platform", "QA Automation"], 1200000, ["Python", "Docker", "Playwright"], 4)
    config["sources"] = []  # No network source can run in demo mode.
    with Store(directory) as store:
        initial = [fixture_job(101, "Example Atlas Cloud", "SDET", previous),
                   fixture_job(501, "Example Atlas Cloud", "Legacy SDET", previous)]
        store.record_collection({"source_key": "demo:synthetic", "complete": True, "jobs": initial, "errors": []}, f"{previous}T00:00:00+00:00")
        store.save_reviews([fixture_review(job, previous) for job in store.jobs()])
        build_snapshot(store, config, previous, is_demo=True)
        store.add_application("demo:synthetic:501", "applied", previous, "Synthetic receipt; retained after listing disappears.",
                              metadata={"company": "Example Atlas Cloud", "title": "Legacy SDET", "url": initial[1]["url"]})
        current = [fixture_job(101, "Example Atlas Cloud", "SDET", day),
                   fixture_job(202, "Example Boreal Tools", "Test Platform Engineer", day, remote=False),
                   fixture_job(303, "Example Cobalt Data", "QA Automation Engineer", day),
                   fixture_job(404, "Example Drift Robotics", "SDET", day),
                   fixture_job(606, "Example Fern Services", "QA Automation Engineer", day)]
        store.record_collection({"source_key": "demo:synthetic", "complete": True, "jobs": current, "errors": []}, f"{day}T00:00:00+00:00")
        reviews = []
        for job in store.jobs():
            if job["key"].endswith(":501"):
                continue
            review = fixture_review(job, day, score=86 if job["key"].endswith(":101") else 82,
                                    headcount=90 if job["key"].endswith(":404") else 600,
                                    salary=None if job["key"].endswith(":303") else 1440000)
            if job["key"].endswith(":606"):
                review["facts"]["engineering_role"]["value"] = False
            reviews.append(review)
        store.save_reviews(reviews)
        analyze(store, config)
        snapshot = build_snapshot(store, config, day, is_demo=True)
        report = write_report(directory, snapshot)
        save_json(directory / "config.json", config)
    return report, snapshot
