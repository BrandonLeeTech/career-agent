"""Dependency-free configuration and private filesystem boundaries."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


class UserError(Exception):
    """Safe, user-readable error; never include credentials or remote bodies."""


def source_root() -> Path:
    return Path(__file__).resolve().parent.parent


def outside_repository(path: Path) -> Path:
    path = path.expanduser().resolve()
    root = source_root()
    if path == root or root in path.parents:
        raise UserError("Private data/output must be outside the source repository.")
    # Also reject other Git worktrees, not just this source tree.
    if any((parent / ".git").exists() for parent in (path, *path.parents)):
        raise UserError("Private data/output cannot be placed inside a Git worktree.")
    return path


def default_home() -> Path:
    override = os.environ.get("CAREER_AGENT_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "career-agent"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "career-agent"


def profile_directory(profile: str = "default", home: str | Path | None = None) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", profile):
        raise UserError("Profile must contain only letters, digits, underscores or dashes (1–48 characters).")
    base = outside_repository(Path(home) if home is not None else default_home())
    if (base / profile).is_symlink():
        raise UserError("Profile links are not supported.")
    target = outside_repository(base / profile)
    if target.parent != base:
        raise UserError("Profile directory may not redirect outside the private data root.")
    return target


def private_directory(path: Path) -> Path:
    path = outside_repository(path)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.chmod(0o700)
    return path


def atomic_write(path: Path, text: str, *, overwrite: bool = True) -> None:
    path = outside_repository(path)
    if not path.parent.exists():
        private_directory(path.parent)
    if path.exists() and not overwrite:
        raise UserError("Output already exists; choose a different path.")
    fd, name = tempfile.mkstemp(prefix=".write-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            if hasattr(os, "fchmod"):
                os.fchmod(stream.fileno(), 0o600)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            os.replace(name, path)
        else:
            # Atomic no-clobber publication, including concurrent creators.
            os.link(name, path)
            os.unlink(name)
    except FileExistsError as exc:
        raise UserError("Output already exists; nothing was overwritten.") from exc
    finally:
        if os.path.exists(name):
            os.unlink(name)


def save_json(path: Path, value: object, *, overwrite: bool = True) -> None:
    atomic_write(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n", overwrite=overwrite)


def read_json(path: Path) -> dict | list:
    try:
        if path.stat().st_size > 20 * 1024 * 1024:
            raise UserError("JSON input exceeds the 20 MiB limit.")
        with path.open(encoding="utf-8") as stream:
            return json.load(stream, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Non-finite JSON number")))
    except (ValueError, OSError) as exc:
        raise UserError("Cannot read JSON input; check that the file exists and contains valid UTF-8 JSON.") from exc


def default_config(roles: list[str], min_annual_cash: float, skills: list[str], years: float) -> dict:
    return {
        "schema_version": 1,
        "profile": {"roles": roles, "skills": skills, "years_experience": years,
                    "regions": ["Taipei", "New Taipei", "Taiwan remote"]},
        "policy": {"timezone": "Asia/Taipei", "currency": "TWD", "min_annual_cash": min_annual_cash,
                   "min_score": 70, "max_companies": 20, "min_headcount": 300,
                   "allow_mid_size_exception": True, "allow_small_remote_exception": True,
                   "review_max_age_days": 30, "watch_days": 7,
                   "salary_policy": "verified_only"},
        "sources": [],
        "ai": {"provider": "mock", "model": None},
        "notifications": {"enabled": False},
    }


def validate_config(config: dict) -> dict:
    if not isinstance(config, dict) or config.get("schema_version") != 1:
        raise UserError("Unsupported config schema_version; expected 1.")
    profile, policy = config.get("profile"), config.get("policy")
    if not isinstance(profile, dict) or not isinstance(policy, dict):
        raise UserError("Config requires profile and policy objects.")
    if policy.get("mode","taiwan") not in ("taiwan","general"):
        raise UserError("Unknown policy mode.")
    if "weights" in policy:
        from .matching import WEIGHTS
        weights = policy["weights"]
        if (not isinstance(weights, dict) or weights.keys() != WEIGHTS.keys()
                or any(type(v) is not int or v < 0 for v in weights.values()) or sum(weights.values()) != 100):
            raise UserError("Weights must total 100.")
    for field in ("roles", "skills", "regions"):
        if not isinstance(profile.get(field), list) or not all(isinstance(x, str) for x in profile[field]):
            raise UserError(f"profile.{field} must be a list of strings.")
    if not profile["roles"] or len(profile["roles"]) > 30 or len(profile["skills"]) > 100:
        raise UserError("Provide 1–30 roles and at most 100 skills.")
    years = profile.get("years_experience")
    if isinstance(years, bool) or not isinstance(years, (int, float)) or not 0 <= years <= 70:
        raise UserError("years_experience must be a number between 0 and 70.")
    for field, low, high in (("min_annual_cash", 0 if policy.get("mode") == "general" else 1, 1e10), ("min_score", 0, 100),
                             ("max_companies", 1, 20), ("min_headcount", 1, 1e7),
                             ("review_max_age_days", 0, 365), ("watch_days", 1, 7)):
        value = policy.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise UserError(f"policy.{field} is outside the allowed range.")
        if field in ("max_companies", "min_headcount", "review_max_age_days", "watch_days") and int(value) != value:
            raise UserError(f"policy.{field} must be an integer.")
    if not re.fullmatch(r"[A-Z]{3}", str(policy.get("currency", ""))):
        raise UserError("policy.currency must be a three-letter ISO currency code.")
    if policy.get("salary_policy") != "verified_only":
        raise UserError("MVP supports verified_only salary gates; estimates remain pending.")
    try:
        ZoneInfo(policy["timezone"])
    except (KeyError, ValueError, OSError) as exc:
        raise UserError("Unknown timezone; install system timezone data or configure an IANA timezone.") from exc
    if not isinstance(config.get("sources"), list):
        raise UserError("sources must be an array.")
    if len(config["sources"]) > 50:
        raise UserError("At most 50 source boards are supported per profile.")
    for source in config["sources"]:
        if not isinstance(source, dict) or source.get("provider") not in ("greenhouse", "lever", "ashby"):
            raise UserError("Only greenhouse, lever and ashby sources are supported.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", str(source.get("board", ""))):
            raise UserError("Invalid ATS board slug.")
        if not isinstance(source.get("company"), str) or not source["company"].strip():
            raise UserError("Source company label is required.")
    return config


def load_config(directory: Path) -> dict:
    if (directory / "config.json").is_symlink():
        raise UserError("Config cannot be a link.")
    if not (directory / "config.json").exists():
        raise UserError("Profile not initialized. Run init first, or run demo without a profile.")
    return validate_config(read_json(directory / "config.json"))


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def local_day(zone: str, timestamp: str | None = None) -> str:
    moment = datetime.fromisoformat(timestamp.replace("Z", "+00:00")) if timestamp else datetime.now(timezone.utc)
    if moment.tzinfo is None:
        raise UserError("Verification timestamps must include a timezone offset.")
    return moment.astimezone(ZoneInfo(zone)).date().isoformat()


@contextmanager
def profile_lock(directory: Path):
    """Fail fast across CLI processes; OS releases locks after crashes."""

    private_directory(directory)
    path = directory / "run.lock"
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                os.fchmod(fd, 0o600)
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise UserError("Another process is using this profile. Try again after it finishes.") from exc
        yield
    finally:
        os.close(fd)
