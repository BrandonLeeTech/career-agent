"""Read-only data adapters for the optional local Streamlit UI."""

from __future__ import annotations

import json
from .config import load_config, local_day
from .pipeline import live_ranking
from .state import Store

from .config import profile_directory


def demo_data() -> dict:
    """Return synthetic content without touching profile paths, disk, or network."""
    jobs = [
        {
            "key": "demo:atlas:101",
            "company": "Example Atlas Cloud",
            "title": "Senior SDET",
            "location": "Taipei · Hybrid",
            "workplace": "hybrid",
            "url": "https://careers.example.test/atlas/101",
            "status": "open",
            "last_seen": "2026-12-07",
            "score": 91,
            "source": "Greenhouse · synthetic",
            "description": "Synthetic developer tooling role.",
        },
        {
            "key": "demo:boreal:202",
            "company": "Example Boreal Tools",
            "title": "Test Platform Engineer",
            "location": "Taiwan · Remote",
            "workplace": "remote",
            "url": "https://careers.example.test/boreal/202",
            "status": "open",
            "last_seen": "2026-12-07",
            "score": 86,
            "source": "Lever · synthetic",
            "description": "Synthetic CI platform role.",
        },
        {
            "key": "demo:cobalt:303",
            "company": "Example Cobalt Data",
            "title": "QA Automation Engineer",
            "location": "New Taipei",
            "workplace": "onsite",
            "url": "https://careers.example.test/cobalt/303",
            "status": "unknown",
            "last_seen": "2026-12-06",
            "score": 74,
            "source": "Ashby · synthetic",
            "description": "Synthetic API testing role.",
        },
    ]
    applications = [
        {
            "key": "demo:atlas:old",
            "company": "Example Atlas Cloud",
            "title": "SDET",
            "status": "interview",
            "submitted_on": "2026-11-28",
            "url": "https://careers.example.test/atlas/old",
        },
        {
            "key": "demo:fern:old",
            "company": "Example Fern Services",
            "title": "QA Engineer",
            "status": "applied",
            "submitted_on": "2026-12-02",
            "url": "https://careers.example.test/fern/old",
        },
    ]
    return {
        "mode": "Demo",
        "jobs": jobs,
        "applications": applications,
        "profile": None,
        "config": {
            "profile": {
                "roles": ["SDET", "Test Platform"],
                "skills": ["Python", "pytest", "Playwright"],
                "years_experience": 3,
            },
            "sources": [{"provider": "greenhouse", "company": "Example employer"}],
        },
        "snapshots": [
            {"date": "2026-12-07", "selected": 2, "pending": 1},
            {"date": "2026-12-06", "selected": 1, "pending": 2},
        ],
        "notice": "Synthetic demonstration data. No real profile, network, AI, Slack, or application action.",
    }


def live_data(profile="default", home=None):
    directory = profile_directory(profile, home)
    if not (directory / "config.json").is_file():
        raise FileNotFoundError("Initialize a private profile first.")
    config = load_config(directory)
    data = dict(
        mode="Live",
        profile=profile,
        config=config,
        jobs=[],
        applications=[],
        snapshots=[],
        session={},
        history=[],
        feedback={},
        drafts={},
    )
    if not (directory / "state.sqlite3").is_file():
        return data
    with Store.reader(directory) as store:
        config = store.effective(config)
        day = local_day(config["policy"]["timezone"])
        ranked = live_ranking(store, config, day)
        index = {row["job"]["key"]: row for row in ranked["rows"]}
        feedback = store.records("job_feedback")
        for job in store.jobs():
            row = index.get(job["key"], {})
            assessment = row.get(
                "assessment", dict(disposition="other", score=None, reasons=[])
            )
            job.update(
                score=assessment["score"],
                assessment=assessment,
                match=row.get("match", {}),
                canonical=store.canonical(job["key"]),
                feedback=feedback.get(job["key"], ""),
            )
            data["jobs"].append(job)
        order = {key: i for i, key in enumerate(index)}
        data["jobs"].sort(key=lambda j: order.get(j["key"], len(order)))
        for row in store.conn.execute(
            "SELECT date,data FROM snapshots ORDER BY date DESC"
        ):
            snap = json.loads(row["data"])
            data["snapshots"].append(
                dict(
                    date=row["date"],
                    selected=len(snap["selected"]),
                    pending=len(snap["pending"]),
                )
            )
        data.update(
            config=config,
            applications=store.applications(),
            history=store.revisions(),
            feedback=feedback,
            session=store.records("interview_sessions").get("main", {}),
            drafts=store.records("profile_suggestions"),
        )
    return data
