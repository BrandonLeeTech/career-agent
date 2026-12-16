"""Local matches are leads. Formal eligibility needs a dated human review."""

import re
from .config import local_day, UserError
from .evidence import assess, relevant, fact_value, salary_minimum
from .intelligence import TECHNICAL_SKILLS

WEIGHTS = dict(skills=30, experience=25, goals=15, location=10, salary=10, company=10)
TAGS = TECHNICAL_SKILLS + (
    "Excel",
    "Figma",
    "SEO",
    "CRM",
    "Sales",
    "Accounting",
    "Design",
    "Marketing",
    "UX",
    "Tableau",
    "Power BI",
    "專案管理",
    "行銷",
    "銷售",
    "會計",
    "設計",
    "客服",
    "資料分析",
    "教育",
    "護理",
    "採購",
    "財務",
    "簡報",
    "英文",
)


def split(text):
    return list(
        dict.fromkeys(x.strip() for x in re.split("[,，、\n]", text) if x.strip())
    )


def mentions(tag, text):
    return bool(
        re.search(r"(?<![a-z0-9])" + re.escape(tag) + r"(?![a-z0-9])", text, re.I)
    )


def tags(text, more=()):
    terms = {x.casefold(): x for x in (*TAGS, *more) if x}
    return [tag for tag in terms.values() if mentions(tag, text)]


def match(job, config, review, day):
    profile, policy = config["profile"], config["policy"]
    text = job["title"] + " " + (job.get("description") or "")
    skills = profile["skills"]
    missing = profile.get("missing", [])
    terms = tags(
        text + " " + " ".join(job.get("requirements", [])),
        job.get("requirements", []) + missing + skills,
    )
    have = [x for x in terms if x in skills]
    gaps = [x for x in terms if x in missing and x not in have]
    unknown = [x for x in terms if x not in have + gaps]
    evidence = [
        e
        for e in profile.get("entries", [])
        if e["kind"] in ("experience", "project", "achievement", "story")
    ]
    demonstrated = [
        x
        for x in have
        if any(mentions(x, e["text"]) or x in e.get("skills", []) for e in evidence)
    ]
    values = {"goals": int(relevant(job, profile))}
    if have or gaps:
        values["skills"] = len(have) / (len(have) + len(gaps))
    if demonstrated:
        values["experience"] = len(demonstrated) / len(terms)
    years = re.search(r"(\d{1,2})\+?\s*(?:years?\b|年(?:以上)?經驗)", text, re.I)
    if years and profile["years_experience"]:
        values["experience"] = int(profile["years_experience"] >= int(years[1]))
    location = job.get("location") or ""
    if location and profile["regions"]:
        values["location"] = int(
            any(x.casefold() in location.casefold() for x in profile["regions"])
        )
    companies = profile.get("companies", [])
    if companies:
        values["company"] = int(
            any(x.casefold() in job["company"].casefold() for x in companies)
        )
    pay = salary_minimum(review or {}, policy, day)
    if pay and policy["min_annual_cash"]:
        values["salary"] = int(pay >= policy["min_annual_cash"])
    weights = policy.get("weights", WEIGHTS)
    denominator = sum(weights[k] for k in values)
    coverage = sum(
        weights[k] * (len(have + gaps) / len(terms) if k == "skills" else 1)
        for k in values
    )
    score = (
        round(100 * sum(weights[k] * v for k, v in values.items()) / denominator, 2)
        if denominator
        else None
    )
    return dict(
        score=score,
        coverage=round(coverage, 1),
        matched=have,
        unknown=unknown,
        missing=gaps,
        demonstrated=demonstrated,
        components=values,
    )


def evaluate(job, review, config, day, stale=False):
    policy = config["policy"]
    current = (
        review
        if review and not stale and review.get("content_hash") == job["content_hash"]
        else None
    )
    lead = match(job, config, current, day)
    result = assess(job, review, policy, day)
    if result.get("exit_code") == "closed":
        return result, lead
    if stale:
        result = assess(job, None, policy, day)
        result.update(
            reasons=[
                "Candidate profile changed or review has no profile binding; re-review eligibility and scores."
            ],
            exit_code="unverified",
        )
    if policy.get("mode") != "general":
        return result, lead
    result = assess(job, None, policy, day)
    result["reasons"] = []
    blocked = []
    pending = result["reasons"]
    try:
        fresh = (
            local_day(policy["timezone"], job["verified_at"]) == day
            if job.get("verified_at")
            else False
        )
    except (AttributeError, ValueError, TypeError, UserError):
        fresh = False
    if job.get("status") != "open" or not fresh:
        pending.append("Verify posting today")
    for name in (
        "location_eligible",
        "experience_eligible",
        "degree_eligible",
        "employment_confirmed",
    ):
        value = fact_value(current or {}, name, day, policy["review_max_age_days"])
        if value is False:
            blocked.append(name)
        elif value is not True:
            pending.append(name)
    pay = salary_minimum(current or {}, policy, day)
    result["guaranteed_annual_cash"] = pay
    if policy["min_annual_cash"]:
        if pay is None:
            pending.append("Verify annual pay")
        elif pay < policy["min_annual_cash"]:
            blocked.append("Below salary target")
    if lead["coverage"] < 40:
        pending.append("Insufficient evidence coverage (<40%)")
    if lead["score"] is None or lead["score"] < policy["min_score"]:
        pending.append("Below match threshold or insufficient data")
    if blocked:
        result.update(
            disposition="excluded", exit_code="ineligible", reasons=blocked + pending
        )
    elif not pending:
        result.update(disposition="selected", score=lead["score"])
    return result, lead
