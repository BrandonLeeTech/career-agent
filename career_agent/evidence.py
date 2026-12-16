"""Reviewable evidence gates. Language models cannot promote jobs into a shortlist."""

from __future__ import annotations

import math
import re
from datetime import date
from urllib.parse import urlsplit

from .config import UserError, local_day
from .state import stable_hash

WEIGHTS = {"technical": 25, "industry": 20, "culture": 15, "salary": 15, "commute": 10,
           "governance": 5, "stability": 5, "product": 5}
REMOTE_WEIGHTS = {"fit": 20, "guaranteed_cash": 30, "taiwan_employment": 25, "growth": 15, "stability": 10}
FACTS = ("engineering_role", "location_eligible", "degree_eligible", "experience_eligible", "non_gambling",
         "remote_taiwan", "employment_confirmed", "headcount", "headcount_scope", "own_product",
         "international_company", "strong_tech_growth", "reliable_business", "mid_size_exception", "closed")


def cell(value=None) -> dict:
    return {"value": value, "source_url": None, "checked_on": None, "note": ""}


def review_context_hash(config: dict) -> str:
    """Bind human fit/eligibility judgments to the candidate context reviewed.

    Employer-policy gates (for example pay target) are recalculated per run and
    are intentionally excluded; a candidate skill/experience/location change
    requires review before previously assessed fit can be reused.
    """
    profile = config.get("profile", {})
    if config.get("policy", {}).get("mode") == "general" or "entries" in profile:
        return stable_hash({"version": 2, "profile": profile, "mode": config["policy"].get("mode")})
    return stable_hash({"version": 1, "profile": {
        key: profile.get(key) for key in ("skills", "years_experience", "regions", "roles")
    }})


def review_template(job: dict) -> dict:
    return {
        "key": job["key"], "content_hash": job["content_hash"], "title": job["title"], "url": job["url"],
        "facts": {key: cell() for key in FACTS},
        "salary": {"currency": None, "annual_guaranteed_min": None, "monthly_base_min": None,
                   "guaranteed_months": None, "guaranteed_bonus": 0,
                   "fx_to_target": None, "fx_checked_on": None, "fx_source_url": None,
                   "source_url": None, "checked_on": None, "note": "",
                   "market_estimate": None, "negotiation_target": None,
                   "variable_bonus": None, "equity_crypto": None},
        "scores": {key: cell() for key in WEIGHTS},
        "remote_scores": {key: cell() for key in REMOTE_WEIGHTS},
        "career_ceiling": cell(), "hiring_difficulty": cell(),
        "company_attraction": "Not evaluated", "personal_fit": "Not evaluated", "hiring_feasibility": "Not evaluated",
        "metadata": {"product": None, "stock_ticker": None, "headcount_year": None,
                     "registered_capital": None, "paid_in_capital": None, "employing_entity": None,
                     "employment_method": None, "degree_requirement": None, "equivalent_experience": None,
                     "school_preference": None, "math_degree_impact": None, "years_requirement": None,
                     "commute": None, "work_hours_reviews": None, "competition": None,
                     "gambling_level": "unknown", "gambling_product_evidence": None,
                     "live_coding": "unconfirmed", "english": "unconfirmed", "sql_test": "unconfirmed",
                     "take_home": "unconfirmed", "system_design": "unconfirmed",
                     "likely_blocker": None, "next_action": "Complete evidence review"},
    }


def _number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def safe_url(value) -> bool:
    if not isinstance(value, str) or any(c in value for c in "\r\n\t"):
        return False
    try:
        url = urlsplit(value)
        return url.scheme == "https" and bool(url.hostname) and not url.username and not url.password
    except ValueError:
        return False


def evidence_valid(item: dict | None, day: str, max_age: int) -> bool:
    if not isinstance(item, dict) or not safe_url(item.get("source_url")) or not str(item.get("note") or "").strip():
        return False
    try:
        age = (date.fromisoformat(day) - date.fromisoformat(item["checked_on"])).days
        return 0 <= age <= max_age
    except (KeyError, TypeError, ValueError):
        return False


def fact_value(review: dict, name: str, day: str, max_age: int):
    item = review.get("facts", {}).get(name)
    return item.get("value") if evidence_valid(item, day, max_age) else None


def weighted_score(values: dict, weights: dict, day: str, max_age: int) -> float | None:
    total = 0.0
    for key, weight in weights.items():
        item = values.get(key)
        if not evidence_valid(item, day, max_age):
            return None
        value = item.get("value")
        if not _number(value) or not 0 <= value <= 100:
            return None
        total += value * weight / 100
    return round(total, 2)


def salary_minimum(review: dict, policy: dict, day: str) -> float | None:
    pay = review.get("salary", {})
    if not evidence_valid(pay, day, int(policy["review_max_age_days"])):
        return None
    currency = pay.get("currency")
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        return None
    amount = pay.get("annual_guaranteed_min")
    monthly, months, bonus = pay.get("monthly_base_min"), pay.get("guaranteed_months"), pay.get("guaranteed_bonus", 0)
    calculated = None
    if _number(monthly) and monthly > 0 and _number(months) and 12 <= months <= 36 and _number(bonus) and bonus >= 0:
        calculated = monthly * months + bonus
    if _number(amount) and amount > 0:
        # Conflicting annual and monthly evidence is unresolved, never pick the higher amount.
        if calculated is not None and abs(amount - calculated) > 1:
            return None
    elif calculated is not None:
        amount = calculated
    else:
        return None
    if not _number(amount) or amount <= 0:
        return None
    if currency != policy["currency"]:
        rate = pay.get("fx_to_target")
        fx = {"source_url": pay.get("fx_source_url"), "checked_on": pay.get("fx_checked_on"), "note": "FX"}
        if not _number(rate) or rate <= 0 or not evidence_valid(fx, day, 1):
            return None
        amount *= rate
    if not _number(amount) or amount <= 0:
        return None
    return round(amount, 2)


def relevant(job: dict, profile: dict) -> bool:
    title = job.get("title", "").casefold()
    for term in profile.get("roles", []):
        term = term.strip().casefold()
        if not term:
            continue
        if term in title:
            return True
        aliases = {"sdet": ["software development engineer in test", "software engineer in test"],
                   "qa": ["quality assurance"], "sre": ["site reliability"]}
        if any(alias in title for alias in aliases.get(term, [])):
            return True
        if len(term) > 3 and all(word in title for word in term.split()):
            return True
    return False


def assess(job: dict, review: dict | None, policy: dict, day: str) -> dict:
    result = {"disposition": "pending", "score": None, "remote_score": None, "reasons": [],
              "guaranteed_annual_cash": None, "size_exception": None,
              "evidence_type": "human_recorded_sources", "career_ceiling": None, "hiring_difficulty": None}
    reasons = result["reasons"]
    if not review:
        reasons.append("Evidence review not completed; AI suggestions cannot establish eligibility.")
        return result
    age = int(policy["review_max_age_days"])
    if fact_value(review, "closed", day, 0) is True:
        result["disposition"] = "excluded"
        reasons.append("Explicit closure recorded with dated source evidence.")
        result["exit_code"] = "closed"
        return result
    if review.get("content_hash") != job.get("content_hash"):
        reasons.append("JD content changed since evidence review; re-review required.")
        return result
    try:
        today_verified = local_day(policy["timezone"], job["verified_at"]) == day
    except (KeyError, TypeError, ValueError, UserError):
        today_verified = False
    if job.get("status") != "open" or not today_verified:
        reasons.append("Original ATS posting not verified open on the report date; not called closed.")
        result["exit_code"] = "unverified"
    score = weighted_score(review.get("scores", {}), WEIGHTS, day, age)
    result["score"] = score
    if score is None:
        reasons.append("All eight score components need dated source links and written rationales.")
    elif score < policy["min_score"]:
        result["disposition"] = "excluded"
        result["exit_code"] = "below_score"
        reasons.append(f"Score {score:g} is below {policy['min_score']:g}.")
    for name in ("engineering_role", "location_eligible", "degree_eligible", "experience_eligible", "non_gambling", "employment_confirmed"):
        value = fact_value(review, name, day, age)
        if value is False:
            result["disposition"] = "excluded"
            result["exit_code"] = "ineligible"
            reasons.append(f"Does not meet condition: {name}.")
        elif value is not True:
            reasons.append(f"Unconfirmed condition: {name}.")
    if job.get("workplace") == "remote" and fact_value(review, "remote_taiwan", day, age) is not True:
        reasons.append("Remote listing does not yet establish permission to reside and work in Taiwan.")
    minimum = salary_minimum(review, policy, day)
    result["guaranteed_annual_cash"] = minimum
    if minimum is None:
        reasons.append("Guaranteed cash floor is unconfirmed; salary estimates/variable bonus do not qualify.")
    elif minimum < policy["min_annual_cash"]:
        result["disposition"] = "excluded"
        result["exit_code"] = "ineligible"
        reasons.append(f"Guaranteed cash floor {minimum:g} {policy['currency']} is below the target.")
    headcount = fact_value(review, "headcount", day, age)
    scope = fact_value(review, "headcount_scope", day, age)
    if not _number(headcount) or headcount < 0 or scope not in ("taiwan_operating_entity", "actual_employer_global"):
        reasons.append("Headcount of the actual employer/operating team is unconfirmed; parent-group size is insufficient.")
    elif scope == "actual_employer_global" and fact_value(review, "remote_taiwan", day, age) is not True:
        reasons.append("Global employer headcount requires confirmed Taiwan resident remote eligibility; verify the local operating team otherwise.")
    elif headcount < policy["min_headcount"]:
        if headcount >= 150:
            exception_allowed = policy.get("allow_mid_size_exception") is True
            evidence_values = [fact_value(review, "mid_size_exception", day, age)]
            exception_label = "mid_size_evidenced_exception"
        else:
            exception_allowed = policy.get("allow_small_remote_exception") is True
            evidence_values = [fact_value(review, name, day, age) for name in
                               ("non_gambling", "own_product", "international_company", "remote_taiwan", "strong_tech_growth", "reliable_business")]
            exception_label = "small_international_remote_exception"
        if exception_allowed and all(value is True for value in evidence_values):
            result["size_exception"] = exception_label
        elif not exception_allowed or any(value is False for value in evidence_values):
            result["disposition"] = "excluded"
            result["exit_code"] = "ineligible"
            reasons.append("Employer size below policy and a required exception condition is explicitly unmet or disabled.")
        else:
            reasons.append("Employer size below policy; exception requirements are not all evidenced.")
    if fact_value(review, "remote_taiwan", day, age) is True and fact_value(review, "employment_confirmed", day, age) is True:
        result["remote_score"] = weighted_score(review.get("remote_scores", {}), REMOTE_WEIGHTS, day, age)
    for name in ("career_ceiling", "hiring_difficulty"):
        record = review.get(name, {})
        if evidence_valid(record, day, age) and _number(record.get("value")) and 0 <= record["value"] <= 100:
            result[name] = {"value": record["value"], "note": record["note"], "source_url": record["source_url"]}
    if not reasons:
        result["disposition"] = "exception" if result["size_exception"] == "small_international_remote_exception" else "selected"
    return result


def validate_reviews(document: dict, jobs: list[dict]) -> list[dict]:
    if not isinstance(document, dict) or document.get("schema_version") != 1 or not isinstance(document.get("jobs"), list):
        raise UserError("Review file must contain schema_version=1 and a jobs array.")

    def validate_cell(item) -> None:
        if not isinstance(item, dict):
            raise UserError("Evidence cells must be objects; nothing was imported.")
        if not isinstance(item.get("note", ""), str):
            raise UserError("Evidence notes must be text; nothing was imported.")
        url = item.get("source_url")
        if url not in (None, "") and not safe_url(url):
            raise UserError("Evidence links must be HTTPS URLs without credentials, or null.")
        checked = item.get("checked_on")
        if checked not in (None, ""):
            if not isinstance(checked, str):
                raise UserError("Evidence dates must be YYYY-MM-DD text, or null.")
            try:
                if date.fromisoformat(checked).isoformat() != checked:
                    raise ValueError
            except ValueError:
                raise UserError("Evidence dates must use YYYY-MM-DD; nothing was imported.") from None

    known = {job["key"]: job for job in jobs}
    result, seen = [], set()
    for review in document["jobs"]:
        if not isinstance(review, dict) or not isinstance(review.get("key"), str) or review["key"] not in known:
            raise UserError("Review contains an unknown job key. Collect the source first.")
        key = review["key"]
        if key in seen:
            raise UserError("Review file contains duplicate job keys; nothing was imported.")
        seen.add(key)
        if review.get("content_hash") != known[key]["content_hash"]:
            raise UserError("Review is stale for at least one JD; export a fresh template and reconcile changes.")
        if not isinstance(review.get("facts"), dict) or not isinstance(review.get("salary"), dict):
            raise UserError("Each review needs facts and salary objects.")
        if any(key not in FACTS for key in review["facts"]):
            raise UserError("Unknown fact field; use the exported review template.")
        for field, supported in (("scores", WEIGHTS), ("remote_scores", REMOTE_WEIGHTS)):
            if not isinstance(review.get(field), dict):
                raise UserError(f"Review requires a {field} object.")
            if any(key not in supported for key in review[field]):
                raise UserError("Unknown scoring field; weights cannot be changed through evidence files.")
            for item in review[field].values():
                validate_cell(item)
                if item.get("value") is not None and (not _number(item["value"]) or not 0 <= item["value"] <= 100):
                    raise UserError("Scores must be null or finite numbers from 0 to 100; no partial import.")
        for field, item in review["facts"].items():
            validate_cell(item)
            if field not in ("headcount", "headcount_scope") and item.get("value") is not None and not isinstance(item["value"], bool):
                raise UserError("Boolean fact values must be true, false or null.")
            if field == "headcount" and item.get("value") is not None:
                value = item["value"]
                if not _number(value) or value < 0 or int(value) != value:
                    raise UserError("Headcount must be a nonnegative integer, or null.")
            if field == "headcount_scope" and item.get("value") is not None and not isinstance(item["value"], str):
                raise UserError("Headcount scope must be text, or null.")
        for field in ("career_ceiling", "hiring_difficulty"):
            item = review.get(field, {})
            validate_cell(item)
            if item.get("value") is not None and (not _number(item["value"]) or not 0 <= item["value"] <= 100):
                raise UserError("Ranking estimates must be null or scores from 0 to 100.")
        pay = review["salary"]
        validate_cell(pay)
        for field in ("annual_guaranteed_min", "monthly_base_min", "guaranteed_months", "guaranteed_bonus", "fx_to_target"):
            value = pay.get(field)
            if value is not None and (not _number(value) or value < 0):
                raise UserError("Salary components and FX must be finite nonnegative numbers, or null.")
        if pay.get("currency") is not None and (not isinstance(pay["currency"], str) or not re.fullmatch(r"[A-Z]{3}", pay["currency"])):
            raise UserError("Salary currency must be a three-letter uppercase code, or null.")
        validate_cell({"source_url": pay.get("fx_source_url"), "checked_on": pay.get("fx_checked_on"), "note": "FX"})
        for field in ("market_estimate", "negotiation_target", "variable_bonus", "equity_crypto"):
            value = pay.get(field)
            if value is not None and not isinstance(value, str) and not _number(value):
                raise UserError("Salary notes must be text, a finite number, or null.")
        metadata = review.get("metadata", {})
        if not isinstance(metadata, dict):
            raise UserError("Review metadata must be an object.")
        for key, value in metadata.items():
            if not isinstance(key, str) or (value is not None and not isinstance(value, (str, bool)) and not _number(value)):
                raise UserError("Metadata values must be text, finite numbers, booleans or null; nested objects are unsupported.")
        for field in ("company_attraction", "personal_fit", "hiring_feasibility"):
            if review.get(field) is not None and not isinstance(review[field], str):
                raise UserError("Attraction, fit and feasibility explanations must be text, or null.")
        result.append(review)
    return result
