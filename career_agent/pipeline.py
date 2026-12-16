"""Deterministic pipeline with explicit boundaries around every external effect."""

from __future__ import annotations

import os
from datetime import date, timedelta

from .config import UserError, utc_now
from .matching import evaluate
from .evidence import relevant, review_context_hash
from .intelligence import analyze_job
from .notifications import render_slack_summary, send_slack
from .sources import collect_source
from .state import Store, candidate_fingerprint, stable_hash


def collect(store: Store, config: dict, *, collector=collect_source, now: str | None = None) -> list[dict]:
    now = now or utc_now()
    results = []
    for source in config["sources"]:
        result = collector(source, now=now)
        store.record_collection(result, now)
        results.append({"source_key": result["source_key"], "complete": result["complete"],
                        "jobs": len(result.get("jobs", [])), "errors": result.get("errors", [])})
    return results


def analyze(store: Store, config: dict, *, provider: str = "mock", model: str | None = None,
            allow_remote: bool = False, analyzer=analyze_job) -> dict:
    if provider != "mock" and not allow_remote:
        raise UserError("Remote analysis requires --allow-remote-ai and a configured API key/model.")
    counts = {"analyzed": 0, "cached": 0, "unavailable": 0}
    profile = config["profile"]
    for job in store.jobs():
        if not relevant(job, profile) or job.get("status") != "open":
            continue
        if job.get("provider") == "manual" and provider != "mock":
            continue
        if job.get("is_fixture") and provider != "mock":
            raise UserError("Demo fixtures cannot be sent to an external AI provider.")
        cache_key = analysis_cache_key(job, config, provider=provider, model=model)
        if store.cached_analysis(cache_key):
            counts["cached"] += 1
            continue
        result = analyzer(job, profile, provider=provider, model=model, allow_remote=allow_remote)
        if result.get("status") == "ok":
            store.save_analysis(cache_key, job["key"], result)
            counts["analyzed"] += 1
        else:
            counts["unavailable"] += 1
    return counts


def analysis_cache_key(job: dict, config: dict, *, provider: str | None = None, model: str | None = None) -> str:
    ai = config.get("ai", {})
    provider = provider if provider is not None else ai.get("provider", "mock")
    model = model if model is not None else ai.get("model")
    return stable_hash({"version": 1, "jd": job["content_hash"], "skills": config["profile"]["skills"],
                        "years": config["profile"]["years_experience"], "provider": provider, "model": model})


def _identity(row: dict) -> dict:
    job = row["job"]
    return {key: job.get(key) for key in ("key", "company", "title", "url")}


def _diff(previous: dict | None, current: dict, all_rows: dict[str, dict], watch_days: int) -> dict:
    day = date.fromisoformat(current["date"])
    changes = {"baseline_date": previous["date"] if previous else None,
               "comparable_to_yesterday": bool(previous and previous["date"] == (day - timedelta(days=1)).isoformat()),
               "added": [], "changed": [], "exits": [], "expired": [], "watchlist": []}
    current_selected = {row["job"]["key"]: row for row in current["selected"]}
    old_selected = {row["job"]["key"]: row for row in previous.get("selected", [])} if previous else {}
    for key, row in current_selected.items():
        if key not in old_selected:
            changes["added"].append(_identity(row) | {"kind": "newly_selected" if previous else "initial_snapshot"})
        else:
            old = old_selected[key]
            if (old["job"].get("content_hash") != row["job"].get("content_hash") or
                    old["assessment"]["score"] != row["assessment"]["score"]):
                changes["changed"].append(_identity(row) | {"old_score": old["assessment"]["score"], "new_score": row["assessment"]["score"]})
    # Store only current watch state; applications are entirely independent.
    watches = {item["key"]: dict(item) for item in previous.get("changes", {}).get("watchlist", [])} if previous else {}
    for key, old in old_selected.items():
        if key in current_selected:
            continue
        row = all_rows.get(key)
        assessment = row["assessment"] if row else {"reasons": ["Original posting unavailable; not called closed."], "exit_code": "unverified", "score": None}
        item = _identity(old) | {"first_exit": current["date"], "last_observed": current["date"],
                                "days": 1, "continuous_days": 1, "old_score": old["assessment"]["score"],
                                "new_score": assessment.get("score"), "reason": "; ".join(assessment["reasons"]),
                                "exit_code": assessment.get("exit_code", "ineligible")}
        changes["exits"].append(item)
        if item["exit_code"] != "closed":
            watches[key] = item
    for key, item in watches.items():
        if key in current_selected:
            continue
        assessment = all_rows.get(key, {}).get("assessment", {})
        if assessment.get("exit_code") == "closed":
            changes["expired"].append(item | {"removal_reason": "Explicitly closed with evidence; removed immediately."})
            continue
        if item["last_observed"] != current["date"]:
            consecutive = item["last_observed"] == (day - timedelta(days=1)).isoformat()
            item["continuous_days"] = item.get("continuous_days", 0) + 1 if consecutive else 1
        item["last_observed"] = current["date"]
        item["days"] = (day - date.fromisoformat(item["first_exit"])).days + 1
        if assessment:
            item["reason"] = "; ".join(assessment.get("reasons", [])) or item["reason"]
            item["new_score"] = assessment.get("score")
        if item["days"] >= watch_days:
            reason = (f"Absent from selected set for {watch_days} consecutive observed calendar days." if item["continuous_days"] >= watch_days
                      else f"Maximum {watch_days}-calendar-day tracking window elapsed; missing observations prevent a continuous-absence claim.")
            changes["expired"].append(item | {"removal_reason": reason})
        else:
            changes["watchlist"].append(item)
    return changes


def live_ranking(store, config, day, *, is_demo=False):
    reviews = store.reviews()
    applications = store.applications()
    by_application = {item["key"]: item for item in applications}
    context_hash = review_context_hash(config)
    rows = []
    for job in store.jobs():
        if not relevant(job, config["profile"]):
            continue
        review = reviews.get(job["key"])
        stale = bool(not is_demo and review and review.get("profile_context_hash") != context_hash)
        assessment, lead = evaluate(job, review, config, day, stale)
        application = by_application.get(store.canonical(job["key"]), {})
        row = {"match": lead, "job": job, "assessment": assessment, "review": review,
               "analysis": store.cached_analysis(analysis_cache_key(job, config)), "application_status": application.get("status", "unknown"),
               "next_action": (review or {}).get("metadata", {}).get("next_action", "Verify missing evidence")}
        rows.append(row)
    rows.sort(key=lambda row: (-(row["assessment"]["score"] if row["assessment"]["score"] is not None else -1), row["job"]["key"]))
    selected, pending, excluded, exceptions = [], [], [], []
    companies = set()
    for row in rows:
        kind = row["assessment"]["disposition"]
        if kind == "selected":
            company = row["job"]["company"].strip().casefold()
            if company not in companies and len(companies) >= config["policy"]["max_companies"]:
                row["assessment"]["disposition"] = "pending"
                row["assessment"]["exit_code"] = "outside_top_companies"
                row["assessment"]["reasons"].append("Still verified eligible, outside the configured company limit.")
                pending.append(row)
            else:
                companies.add(company)
                selected.append(row)
        elif kind == "exception":
            exceptions.append(row)
        elif kind == "excluded":
            excluded.append(row)
        else:
            pending.append(row)
    # Small-company exceptions stay separate and are never used to pad main rankings.
    shown_exceptions = []
    for row in exceptions:
        company = row["job"]["company"].strip().casefold()
        if len(shown_exceptions) < 3 and (company in companies or len(companies) < config["policy"]["max_companies"]):
            companies.add(company)
            shown_exceptions.append(row)
        else:
            row["assessment"]["disposition"] = "pending"
            row["assessment"]["reasons"].append("Outside the separate small-company exception limit.")
            pending.append(row)
    rows.sort(key=lambda r: (r["assessment"]["disposition"] != "selected",
                             -(r["assessment"]["score"] if r["assessment"]["score"] is not None else r["match"]["score"] or 0),
                             -r["match"]["coverage"], r["job"]["key"]))
    return dict(rows=rows, selected=selected, pending=pending, excluded=excluded,
                exceptions=shown_exceptions, applications=applications, context_hash=context_hash)


def build_snapshot(store: Store, config: dict, day: str, *, is_demo: bool = False) -> dict:
    if store.snapshot(day):
        return store.snapshot(day)
    previous = store.previous_snapshot(day)
    live = live_ranking(store, config, day, is_demo=is_demo)
    rows, selected, pending = live["rows"], live["selected"], live["pending"]
    excluded, shown_exceptions = live["excluded"], live["exceptions"]
    applications, context_hash = live["applications"], live["context_hash"]
    snapshot = {"general": config["policy"].get("mode") == "general", "schema_version": 1, "date": day, "timezone": config["policy"]["timezone"], "is_demo": is_demo,
                "profile_context_hash": context_hash,
                "currency": config["policy"]["currency"], "min_annual_cash": config["policy"]["min_annual_cash"],
                "selected": selected, "exceptions": shown_exceptions, "pending": pending, "excluded": excluded,
                "applications": applications, "sources": store.fetches(), "verified_report_url": None,
                "rankings": {}, "created_at": utc_now()}
    for metric in ("career_ceiling", "hiring_difficulty"):
        ranked = [row for row in selected if row["assessment"].get(metric)]
        ranked.sort(key=lambda row: (-row["assessment"][metric]["value"], row["job"]["key"]))
        snapshot["rankings"][metric] = [_identity(row) | row["assessment"][metric] for row in ranked]
    remote = [row for row in selected if row["assessment"].get("remote_score") is not None]
    snapshot["rankings"]["remote"] = [_identity(row) | {"score": row["assessment"]["remote_score"]}
                                        for row in sorted(remote, key=lambda row: -row["assessment"]["remote_score"])]
    all_rows = {row["job"]["key"]: row for row in rows}
    retirements = store.retired_candidates()
    selected_keys = {row["job"]["key"] for row in selected + shown_exceptions}
    suppress, reactivate = set(), []
    for key, row in all_rows.items():
        retired = retirements.get(key)
        if not retired:
            continue
        fingerprint = candidate_fingerprint(row["job"], row["review"])
        if fingerprint != retired["fingerprint"] or key in selected_keys:
            reactivate.append(key)
        else:
            suppress.add(key)
    snapshot["changes"] = _diff(previous, snapshot, all_rows, int(config["policy"]["watch_days"]))
    newly_retired = []
    removals = snapshot["changes"]["expired"] + [
        item for item in snapshot["changes"]["exits"] if item.get("exit_code") == "closed"
    ]
    for item in removals:
        key = item["key"]
        row = all_rows.get(key)
        if row:
            newly_retired.append({"key": key, "fingerprint": candidate_fingerprint(row["job"], row["review"]),
                                  "retired_on": day})
            suppress.add(key)
    for section in ("pending", "excluded"):
        snapshot[section] = [row for row in snapshot[section] if row["job"]["key"] not in suppress]
    store.save_snapshot(snapshot, retirements=newly_retired, reactivations=reactivate)
    return store.snapshot(day)


def notify(store: Store, snapshot: dict, *, profile: str, confirm_send: bool = False, sender=send_slack) -> dict:
    text = render_slack_summary(snapshot)
    if not confirm_send:
        return {"outcome": "preview", "text": text}
    if snapshot.get("is_demo"):
        raise UserError("Demo mode never sends Slack messages.")
    channel = os.environ.get("CAREER_AGENT_SLACK_CHANNEL", "")
    token = os.environ.get("SLACK_BOT_TOKEN", "")
    if not channel or not token:
        raise UserError("Set SLACK_BOT_TOKEN and CAREER_AGENT_SLACK_CHANNEL privately before sending.")
    # Destination is pinned in a reservation; changing channel doesn't bypass today's dedup.
    key = f"career-daily:{profile}:{snapshot['date']}"
    if not store.reserve_delivery(key, channel, text):
        existing = store.delivery(key)
        return {"outcome": "blocked", "delivery_key": key, "state": existing["state"],
                "reason": "Already attempted. Check Slack before an explicit confirm-not-sent reset."}
    try:
        result = sender(text, channel=channel, token=token)
    except Exception:
        result = {"outcome": "unknown", "reason": "Delivery outcome unavailable; check destination before retry."}
    store.finish_delivery(key, result)
    return result | {"delivery_key": key}
