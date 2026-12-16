"""Small, explicit CLI; init/report/demo never send personal data externally."""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import subprocess
import sys
import importlib.util
from datetime import date
from pathlib import Path

from . import __version__
from .config import (UserError, atomic_write, default_config, load_config, local_day, outside_repository,
                     profile_directory, profile_lock, read_json, save_json, source_root, validate_config)
from .demo import run_demo
from .evidence import relevant, review_context_hash, review_template, validate_reviews
from .pipeline import analyze, build_snapshot, collect, notify
from .reporting import write_report
from .state import Store


def _csv(value: str) -> list[str]:
    return list(dict.fromkeys(item.strip() for item in value.split(",") if item.strip()))


def _ask(label: str, default: str = "") -> str:
    result = input(f"{label}" + (f" [{default}]" if default else "") + ": ").strip()
    return result or default


def _output(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="career-agent", description="Private-state career research. Start with demo or init.")
    root.add_argument("--version", action="version", version=__version__)
    root.add_argument("--profile", default="default", help="Private profile name, not a person identifier")
    root.add_argument("--home", help="Private data root outside every Git worktree")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("ranking", help="Live assessment without saving a daily report")
    demo = commands.add_parser("demo", help="Fully synthetic, offline demonstration; never reads your profile")
    demo.add_argument("--date", default=None, help="Synthetic report date (YYYY-MM-DD)")
    init = commands.add_parser("init", help="Ask about roles, skills, salary and location; create private config")
    init.add_argument("--non-interactive", action="store_true")
    init.add_argument("--general", action="store_true", help="Use general eligibility rules")
    init.add_argument("--roles", help="Comma-separated target titles/keywords")
    init.add_argument("--min-annual-cash", type=float)
    init.add_argument("--skills", help="Comma-separated technical skills; do not include identifying details")
    init.add_argument("--years", type=float)
    init.add_argument("--currency", default="TWD")
    init.add_argument("--regions")
    init.add_argument("--timezone", default="Asia/Taipei")
    sources = commands.add_parser("sources", help="Maintain explicitly configured official ATS boards")
    source_commands = sources.add_subparsers(dest="source_command", required=True)
    source_commands.add_parser("list")
    add = source_commands.add_parser("add")
    add.add_argument("--provider", required=True, choices=("greenhouse", "lever", "ashby"))
    add.add_argument("--board", required=True)
    add.add_argument("--company", required=True)
    add.add_argument("--region", choices=("global", "eu"), default="global")
    commands.add_parser("collect", help="Read configured public ATS boards; does not apply or send Slack")
    review = commands.add_parser("review", help="Export/edit/import source-backed human review records")
    review_commands = review.add_subparsers(dest="review_command", required=True)
    export = review_commands.add_parser("export")
    export.add_argument("--output", required=True, help="Private JSON destination outside Git")
    export.add_argument("--all", action="store_true", help="Include jobs that don't match role keywords")
    ingest = review_commands.add_parser("import")
    ingest.add_argument("file")
    for name in ("analyze", "run"):
        command = commands.add_parser(name, help="Analyze skills only" if name == "analyze" else "Collect, analyze, save today's immutable report")
        command.add_argument("--provider", choices=("mock", "openai"), default="mock")
        command.add_argument("--model", default=None)
        command.add_argument("--allow-remote-ai", action="store_true", help="Explicitly allow minimized skill/years + public JD transmission")
        if name == "run":
            command.add_argument("--notify", action="store_true", help="Produce Slack preview; add --confirm-send to deliver")
            command.add_argument("--confirm-send", action="store_true")
    commands.add_parser("report", help="Save/read current day snapshot; same-day reruns keep the first snapshot")
    notification = commands.add_parser("notify", help="Preview today's Slack summary (sending requires --confirm-send)")
    notification.add_argument("--confirm-send", action="store_true")
    reset = commands.add_parser("delivery-reset", help="Reopen an uncertain/failed delivery only after checking Slack")
    reset.add_argument("--date", required=True)
    reset.add_argument("--confirm-not-sent", action="store_true", required=True)
    apps = commands.add_parser("applications", help="User-confirmed application records, separate from selection")
    app_commands = apps.add_subparsers(dest="app_command", required=True)
    app_commands.add_parser("list")
    app_add = app_commands.add_parser("add")
    app_add.add_argument("--job-key", required=True)
    app_add.add_argument("--status", required=True, choices=("applied", "pending", "not_applied", "interview", "rejected", "offer", "withdrawn"))
    app_add.add_argument("--date", required=True)
    app_add.add_argument("--note", default="")
    app_add.add_argument("--company")
    app_add.add_argument("--title")
    app_add.add_argument("--url")
    alias = app_commands.add_parser("alias", help="Link a platform alias to a known canonical job; no guessing")
    alias.add_argument("--alias-key", required=True)
    alias.add_argument("--canonical-key", required=True)
    ui = commands.add_parser("ui", help="Open the optional local Streamlit dashboard")
    ui.add_argument("--demo", action="store_true", help="Use synthetic fixtures only; never load a real profile")
    ui.add_argument("--address", default="127.0.0.1", help="Local bind address (defaults to localhost)")
    ui.add_argument("--port", type=int, default=8501)
    commands.add_parser("status", help="Show profile paths and local state counts; never prints secrets")
    schedule = commands.add_parser("schedule", help="Generate a macOS launchd plist only; never installs/enables a job")
    schedule.add_argument("--hour", type=int, default=8)
    schedule.add_argument("--minute", type=int, default=0)
    schedule.add_argument("--output", required=True)
    schedule.add_argument("--notify", action="store_true", help="Explicitly include Slack delivery in generated schedule")
    return root


def _init(args, directory: Path) -> None:
    if (directory / "config.json").exists():
        raise UserError("Profile already exists; edit its private config.json or use a new --profile. Nothing overwritten.")
    if args.non_interactive:
        if args.general and args.min_annual_cash is None:
            args.min_annual_cash = 0
        if not args.roles or args.min_annual_cash is None:
            raise UserError("Non-interactive init requires --roles and --min-annual-cash.")
        roles, target = args.roles, args.min_annual_cash
        skills, years = args.skills or "", args.years if args.years is not None else 0
        regions = args.regions or "Taipei,New Taipei,Taiwan remote"
    else:
        print("No name, email, résumé, employer history or current salary is required.")
        roles = args.roles or _ask("Target roles/keywords, comma-separated", "SDET,QA Automation,Test Platform")
        target = args.min_annual_cash if args.min_annual_cash is not None else float(_ask("Minimum guaranteed annual cash, excluding variable awards"))
        skills = args.skills if args.skills is not None else _ask("Skills you can demonstrate, comma-separated", "Python,pytest,Docker")
        years = args.years if args.years is not None else float(_ask("Relevant years of experience", "0"))
        regions = args.regions or _ask("Eligible target locations, comma-separated", "Taipei,New Taipei,Taiwan remote")
    config = default_config(_csv(roles), target, _csv(skills), years)
    if args.general:
        config["policy"]["mode"] = "general"
        regions = args.regions or ("" if args.non_interactive else regions)
    config["profile"]["regions"] = _csv(regions)
    config["policy"].update(currency=args.currency.upper(), timezone=args.timezone)
    validate_config(config)
    save_json(directory / "config.json", config, overwrite=False)
    with Store(directory):
        pass
    _output({"initialized": True, "config": str(directory / "config.json"),
             "next": "Add a verified official ATS board with sources add; then collect and review export.",
             "ai": "Local mock by default", "slack": "Off unless explicitly requested", "scheduler": "Not installed"})


def _generate_schedule(args, directory: Path, config: dict) -> None:
    if not 0 <= args.hour <= 23 or not 0 <= args.minute <= 59:
        raise UserError("Schedule hour must be 0–23 and minute 0–59.")
    from .config import private_directory
    logs = private_directory(directory / "logs")
    arguments = [sys.executable, "-P", "-m", "career_agent", "--profile", args.profile,
                 "--home", str(directory.parent), "run"]
    if args.notify:
        arguments += ["--notify", "--confirm-send"]
    plist = {"Label": f"local.career-agent.{args.profile}", "ProgramArguments": arguments,
             "StartCalendarInterval": {"Hour": args.hour, "Minute": args.minute},
             "RunAtLoad": False, "EnvironmentVariables": {"PYTHONPATH": str(source_root()), "PYTHONUTF8": "1", "TZ": config["policy"]["timezone"]},
             "StandardOutPath": str(logs / "schedule.log"), "StandardErrorPath": str(logs / "schedule.err")}
    path = outside_repository(Path(args.output))
    atomic_write(path, plistlib.dumps(plist).decode(), overwrite=False)
    _output({"generated": str(path), "enabled": False, "scheduled_host_timezone": "macOS system timezone",
             "note": "Generate on the Mac that will run it. launchd calendar uses the Mac system timezone; align it with the profile timezone. A sleeping/offline Mac may delay collection.",
             "credentials": "No credentials included. launchd does not automatically inherit your interactive shell secrets.",
             "existing_chatgpt_tasks": "Unchanged; this is an independent local template"})


def dispatch(args) -> int:
    if args.command == "demo":
        day = args.date or local_day("Asia/Taipei")
        try:
            date.fromisoformat(day)
        except ValueError as exc:
            raise UserError("Demo date must be YYYY-MM-DD.") from exc
        report, snapshot = run_demo(day)
        _output({"mode": "offline synthetic demo", "report": str(report), "json": str(report.with_suffix(".json")),
                 "selected": len(snapshot["selected"]), "pending": len(snapshot["pending"]),
                 "exceptions": len(snapshot["exceptions"]), "applications": len(snapshot["applications"]),
                 "external_requests": 0, "real_profile_loaded": False})
        return 0
    if args.command == "ui":
        if importlib.util.find_spec("streamlit") is None:
            raise UserError("Streamlit is optional and is not installed. Install it with: python -m pip install -e '.[ui]'.")
        if args.address not in ("127.0.0.1", "localhost", "::1"):
            raise UserError("The dashboard binds to localhost only for privacy.")
        if not 1 <= args.port <= 65535:
            raise UserError("Port must be between 1 and 65535.")
        app = source_root() / "career_agent" / "ui_app.py"
        env = os.environ.copy()
        if args.demo:
            for name in ("CAREER_AGENT_UI_PASSWORD", "OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "SLACK_BOT_TOKEN"):
                env.pop(name, None)
        env["CAREER_AGENT_UI_DEMO"] = "1" if args.demo else "0"
        env["CAREER_AGENT_UI_PROFILE"] = args.profile
        if args.home:
            env["CAREER_AGENT_UI_HOME"] = args.home
        else:
            env.pop("CAREER_AGENT_UI_HOME", None)
        return subprocess.call([sys.executable, "-m", "streamlit", "run", str(app),
                                "--browser.gatherUsageStats=false", "--server.enableXsrfProtection=true",
                                "--server.enableCORS=true", "--server.maxUploadSize=5",
                                "--server.address", "127.0.0.1", "--server.port", str(args.port)], env=env)
    directory = profile_directory(args.profile, args.home)
    with profile_lock(directory):
        if args.command == "init":
            _init(args, directory)
            return 0
        config = load_config(directory)
        day = local_day(config["policy"]["timezone"])
        if args.command == "sources":
            if args.source_command == "list":
                _output(config["sources"])
            else:
                source = {"provider": args.provider, "board": args.board, "company": args.company, "region": args.region}
                if any(item["provider"] == source["provider"] and item["board"] == source["board"] for item in config["sources"]):
                    raise UserError("This ATS board is already configured.")
                config["sources"].append(source)
                validate_config(config)
                save_json(directory / "config.json", config)
                _output({"added": source, "verified_open": False, "next": "Run collect to verify public postings."})
            return 0
        if args.command == "schedule":
            _generate_schedule(args, directory, config)
            return 0
        with Store(directory) as store:
            config = store.effective(config)
            day = local_day(config["policy"]["timezone"])
            if args.command == "ranking":
                from .pipeline import live_ranking
                rows = live_ranking(store, config, day)["rows"]
                _output([{"key": r["job"]["key"], **r["assessment"], "match": r["match"]} for r in rows])
                return 0
            if args.command == "status":
                _output({"profile": args.profile, "private_directory": str(directory), "config": str(directory / "config.json"),
                         "configured_sources": len(config["sources"]), "known_jobs": len(store.jobs()),
                         "evidence_reviews": len(store.reviews()), "application_records": len(store.applications()),
                         "today_report_exists": store.snapshot(day) is not None, "external_calls": 0})
            elif args.command == "collect":
                if not config["sources"]:
                    raise UserError("No official source boards configured. Use sources add first.")
                _output({"sources": collect(store, config)})
            elif args.command == "review":
                if args.review_command == "export":
                    known = store.reviews()
                    context = review_context_hash(config)
                    jobs = [job for job in store.jobs() if args.all or relevant(job, config["profile"])]
                    records = []
                    for job in jobs:
                        old = known.get(job["key"])
                        item = old if old and old["content_hash"] == job["content_hash"] and old.get("profile_context_hash") == context else review_template(job)
                        item["profile_context_hash"] = context
                        records.append(item)
                    path = outside_repository(Path(args.output))
                    save_json(path, {"schema_version": 1, "profile_context_hash": context,
                        "notice": "Fill evidence from original sources; null is unknown. Fictional examples do not prove live eligibility.", "jobs": records}, overwrite=False)
                    _output({"exported": str(path), "jobs": len(records), "note": "Existing review values preserved only when JD hash matches."})
                else:
                    path = outside_repository(Path(args.file))
                    document = read_json(path)
                    context = review_context_hash(config)
                    if not isinstance(document, dict) or document.get("profile_context_hash") != context:
                        raise UserError("Review was exported for different candidate settings. Export a new template and re-review.")
                    records = validate_reviews(document, store.jobs())
                    for record in records:
                        if record.get("profile_context_hash") != context:
                            raise UserError("At least one review has a different candidate context. No records imported.")
                    store.save_reviews(records)
                    _output({"imported": len(records), "source_content_verified_by": "human reviewer, not this JSON importer"})
            elif args.command in ("analyze", "run"):
                if args.provider != "mock" and (not args.allow_remote_ai or not args.model):
                    raise UserError("OpenAI requires --allow-remote-ai and --model; public JD plus technical skills/year data will leave this computer.")
                if args.command == "run" and args.confirm_send and not args.notify:
                    raise UserError("Use --notify with --confirm-send, or omit both.")
                if args.command == "run":
                    if not config["sources"]:
                        raise UserError("No source boards configured. Start with demo, or add a source.")
                    _output({"collection": collect(store, config)})
                config["ai"] = {"provider": args.provider, "model": args.model}
                save_json(directory / "config.json", config)
                _output({"analysis": analyze(store, config, provider=args.provider, model=args.model, allow_remote=args.allow_remote_ai)})
                if args.command == "run":
                    prior = store.snapshot(day) is not None
                    snapshot = build_snapshot(store, config, day)
                    path = write_report(directory, snapshot)
                    _output({"report": str(path), "same_day_snapshot_reused": prior, "selected": len(snapshot["selected"]),
                             "pending": len(snapshot["pending"]), "notice": "Later same-day collections remain local; immutable report includes evidence from its first creation."})
                    if args.notify:
                        _output(notify(store, snapshot, profile=args.profile, confirm_send=args.confirm_send))
            elif args.command == "report":
                prior = store.snapshot(day) is not None
                snapshot = build_snapshot(store, config, day)
                _output({"report": str(write_report(directory, snapshot)), "selected": len(snapshot["selected"]), "same_day_snapshot_reused": prior})
            elif args.command == "notify":
                snapshot = store.snapshot(day)
                if not snapshot:
                    raise UserError("No report for today. Run report/run first; no message was sent.")
                _output(notify(store, snapshot, profile=args.profile, confirm_send=args.confirm_send))
            elif args.command == "delivery-reset":
                date.fromisoformat(args.date)
                key = f"career-daily:{args.profile}:{args.date}"
                _output({"reset": store.acknowledge_not_sent(key), "delivery_key": key, "sent": False})
            elif args.command == "applications":
                if args.app_command == "list":
                    _output(store.applications())
                elif args.app_command == "alias":
                    store.add_alias(args.alias_key, args.canonical_key)
                    _output({"alias_added": True, "canonical": store.canonical(args.alias_key)})
                else:
                    event_day = date.fromisoformat(args.date)
                    if event_day > date.fromisoformat(day):
                        raise UserError("Application evidence date cannot be in the future.")
                    if not args.job_key or len(args.job_key) > 240 or any(ord(c) < 32 for c in args.job_key):
                        raise UserError("Invalid job key.")
                    job = next((item for item in store.jobs() if item["key"] == store.canonical(args.job_key)), {})
                    metadata = {key: getattr(args, key) or job.get(key) for key in ("company", "title", "url")}
                    _output(store.add_application(args.job_key, args.status, args.date, args.note, metadata=metadata))
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return dispatch(parser().parse_args(argv))
    except UserError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except (ValueError, EOFError):
        print("Error: Invalid input or date. Check the command help and use YYYY-MM-DD dates.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted. No automatic retries or external actions were initiated.", file=sys.stderr)
        return 130
    except Exception:
        # Never dump a traceback that may contain credentials/private paths in scheduled logs.
        print("Error: Unexpected local failure. Existing state is preserved where transactions completed; no automatic resend. Inspect local input and run the offline tests.", file=sys.stderr)
        return 1
