"""Deterministic interview queue and confirmation-only profile updates."""

from datetime import date, timedelta
from copy import deepcopy
import re
from .config import UserError, utc_now
from .matching import tags

KINDS = (
    "experience",
    "education",
    "project",
    "achievement",
    "certification",
    "language",
    "story",
    "skill",
    "missing",
    "preference",
)


def suggestions(text):
    rows = []
    kind = "experience"
    for line in text.splitlines():
        line = line.strip()
        line = line.lstrip("#*•- ").strip()
        if not line or re.search(r"@|https?://|(?:\d[ -]?){9}", line):
            continue
        for pattern, category in [
            (r"學歷|教育背景|education", "education"),
            (r"專案|projects?", "project"),
            (r"技能|skills?", "skill"),
            (r"工作經歷|experience", "experience"),
            (r"證照|certifications?", "certification"),
            (r"成就|achievements?", "achievement"),
            (r"語言|languages?", "language"),
        ]:
            if re.match(pattern, line, re.I):
                kind = category
                line = re.sub("^(" + pattern + r")\s*[:：]?\s*", "", line, flags=re.I)
                break
        if line:
            rows.append(
                dict(
                    kind=kind,
                    text=line[:2000],
                    skills=", ".join(tags(line)),
                    include=False,
                )
            )
        if len(rows) >= 100:
            break
    return rows


def add_entry(config, kind, text, skills, source, question=""):
    if kind not in KINDS or not text.strip() or len(text) > 4000:
        raise UserError("Enter a description (1–4000 characters).")
    updated = deepcopy(config)
    p = updated["profile"]
    entries = p.setdefault("entries", [])
    item = dict(
        kind=kind,
        text=text.strip(),
        skills=skills,
        source=source,
        question=question,
        updated=utc_now(),
    )
    if any(
        all(e.get(k) == item[k] for k in ("kind", "text", "skills")) for e in entries
    ):
        return updated
    entries.append(item)
    dest, other = ("missing", "skills") if kind == "missing" else ("skills", "missing")
    for skill in skills:
        p[other] = [x for x in p.get(other, []) if x.casefold() != skill.casefold()]
        if skill.casefold() not in {x.casefold() for x in p.setdefault(dest, [])}:
            p[dest].append(skill)
    return updated


def questions(profile, jobs, session, day, zh=True, topic=""):
    answered = {e.get("question") for e in profile.get("entries", [])}
    queue = {}

    def push(key, cn, en, skill=""):
        if key not in answered and session.get("skip", {}).get(key, "") <= day:
            queue[key] = (key, cn if zh else en, skill)

    if session.get("custom"):
        push("custom:" + session["custom"], session["custom"], session["custom"])
    if topic:
        push(
            "topic:" + topic,
            f"談談你在 {topic} 的角色、做法和成果。",
            f"What did you own, do and achieve in {topic}?",
        )
    for job in jobs:
        if (
            job.get("feedback") == "ignore"
            or job.get("assessment", {}).get("disposition") == "excluded"
        ):
            continue
        for skill in job.get("match", {}).get("unknown", []):
            push(
                "verify:" + skill,
                f"你用過 {skill} 嗎？請描述實際案例，或選擇尚無經驗。",
                f"Have you used {skill}? Describe a specific example or mark it missing.",
                skill,
            )
    for skill in profile["skills"]:
        if not any(
            skill in e["skills"] and e["kind"] in ("experience", "project", "story")
            for e in profile.get("entries", [])
        ):
            push(
                "example:" + skill,
                f"哪個專案用過 {skill}？你親自負責什麼？",
                f"Where did you use {skill} and what did you own?",
                skill,
            )
    for e in reversed(profile.get("entries", [])):
        if e["kind"] in ("project", "experience") and not re.search(
            r"\d+[%％]|小時|hours", e["text"]
        ):
            title = e["text"][:60]
            push(
                "result:" + e["updated"] + title,
                f"「{title}」帶來哪些可衡量的成果？",
                f"What measurable outcome followed from {title}?",
            )
    push(
        "story",
        "請描述一次困難的任務、你的行動與結果。",
        "Describe a challenge, your actions and results.",
    )
    push(
        "preference", "下一份工作你最重視什麼？", "What matters most in your next role?"
    )
    return list(queue.values())


def advance(session, day, skip=""):
    updated = deepcopy(session)
    updated["count"] = updated.get("count", 0) + 1
    if skip:
        updated.setdefault("skip", {})[skip] = (
            date.fromisoformat(day) + timedelta(days=30)
        ).isoformat()
    updated["active"] = updated["count"] < 5
    return updated


def prioritize(applications, jobs):
    by_key = {j["key"]: j for j in jobs}

    def priority(a):
        match = by_key.get(a["key"], {}).get("match", {})
        return (
            a.get("interview") or "9999",
            not a.get("important"),
            -(match.get("score") or 0),
            not a.get("action"),
            a["key"],
        )

    return sorted(
        (a for a in applications if a["status"] in ("applied", "interview", "pending")),
        key=priority,
    )
