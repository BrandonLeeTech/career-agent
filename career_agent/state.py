"""Versioned SQLite state, atomic snapshots, and an at-most-once delivery ledger."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path

from .config import UserError, private_directory, utc_now


def stable_hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def content_hash(job: dict) -> str:
    if job.get("provider") == "manual":
        return stable_hash([job.get(key) for key in ("key", "company", "title", "url", "location", "description", "requirements")])
    return stable_hash({key: job.get(key) for key in ("key", "company", "title", "url", "location", "workplace",
                                                    "employment_type", "description", "salary_evidence")})


def candidate_fingerprint(job: dict, review: dict | None) -> str:
    """Retirement identity ignores routine observation timestamps.

    A new human review (including its evidence dates) is meaningful input. Job
    verified_at/first_seen/last_seen alone must never restart a retired candidate.
    """
    return stable_hash({"content_hash": job.get("content_hash") or content_hash(job),
                        "review_hash": stable_hash(review), "status": job.get("status")})


class Store:
    def __init__(self, directory: Path):
        self.directory = private_directory(directory)
        db = directory / "state.sqlite3"
        if db.is_symlink():
            raise UserError("State database cannot be a symbolic link.")
        self.conn = sqlite3.connect(db, timeout=10)
        os.chmod(db, 0o600)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA secure_delete=ON")
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1, 2):
            self.conn.close()
            raise UserError("State database schema is newer than this application. No data was modified.")
        if version == 2:
            return
        if version == 1:
            import tempfile
            fd, path = tempfile.mkstemp(dir=directory, prefix="backup-v1-", suffix=".sqlite3")
            os.close(fd)
            backup = sqlite3.connect(path)
            try:
                self.conn.backup(backup)
            finally:
                backup.close()
        self.conn.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS jobs (
                key TEXT PRIMARY KEY, source_key TEXT NOT NULL, data TEXT NOT NULL,
                content_hash TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS fetches (
                source_key TEXT PRIMARY KEY, checked_at TEXT NOT NULL, complete INTEGER NOT NULL, errors TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reviews (key TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS analyses (
                cache_key TEXT PRIMARY KEY, job_key TEXT NOT NULL, data TEXT NOT NULL, checked_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS snapshots (date TEXT PRIMARY KEY, data TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS applications (
                key TEXT PRIMARY KEY, data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS application_events (
                id INTEGER PRIMARY KEY, job_key TEXT NOT NULL, data TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS aliases (alias TEXT PRIMARY KEY, canonical TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS retired_candidates (
                key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, retired_on TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS deliveries (
                delivery_key TEXT PRIMARY KEY, state TEXT NOT NULL, destination_hash TEXT NOT NULL,
                payload_hash TEXT NOT NULL, receipt TEXT, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS profile_revisions (
                id INTEGER PRIMARY KEY, data TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS interview_sessions (key TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS profile_suggestions (key TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS job_feedback (key TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS application_tasks (key TEXT PRIMARY KEY, data TEXT NOT NULL);
            PRAGMA user_version=2;
            COMMIT;
        """)

    @classmethod
    def reader(cls, directory):
        db = directory / "state.sqlite3"
        if db.is_symlink():
            raise UserError("Invalid database link.")
        store = cls.__new__(cls)
        store.directory = directory
        store.conn = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
        store.conn.row_factory = sqlite3.Row
        store.conn.execute("BEGIN")
        if store.conn.execute("PRAGMA user_version").fetchone()[0] not in (1, 2):
            store.conn.close()
            raise UserError("Unsupported database version.")
        return store

    def records(self, table):
        if table not in {"interview_sessions", "profile_suggestions", "job_feedback", "application_tasks"}:
            raise UserError("Unknown record type.")
        if self.conn.execute("PRAGMA user_version").fetchone()[0] == 1:
            return {}
        return {r["key"]: json.loads(r["data"]) for r in self.conn.execute(f"SELECT * FROM {table}")}

    def put(self, table, key, value):
        if table not in {"interview_sessions", "profile_suggestions", "job_feedback", "application_tasks"}:
            raise UserError("Unknown record type.")
        with self.conn:
            self.conn.execute(f"INSERT OR REPLACE INTO {table} VALUES(?,?)", (key, json.dumps(value)))

    def revisions(self):
        if self.conn.execute("PRAGMA user_version").fetchone()[0] == 1:
            return []
        return [json.loads(r[0]) for r in self.conn.execute("SELECT data FROM profile_revisions ORDER BY id DESC LIMIT 2")]

    def effective(self, config):
        history = self.revisions()
        if not history:
            return config
        current = history[0]
        return config | {"profile": current["profile"], "policy": current["policy"]}

    def revise(self, config, updated, session=None):
        from .config import validate_config
        validate_config(updated)
        with self.conn:
            if not self.revisions():
                self._revision(config)
            self._revision(updated)
            self.conn.execute("DELETE FROM analyses")
            if session is not None:
                self.conn.execute("DELETE FROM profile_suggestions")
                self.conn.execute("INSERT OR REPLACE INTO interview_sessions VALUES('main',?)", (json.dumps(session),))

    def _revision(self, config):
        data = {key: config[key] for key in ("profile", "policy")}
        self.conn.execute("INSERT INTO profile_revisions(data,created_at) VALUES(?,?)", (json.dumps(data), utc_now()))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.conn.close()

    def jobs(self) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM jobs ORDER BY key").fetchall()
        result = []
        for row in rows:
            job = json.loads(row["data"])
            job.update(content_hash=row["content_hash"], first_seen=row["first_seen"], last_seen=row["last_seen"])
            result.append(job)
        return result

    def record_collection(self, result: dict, checked_at: str) -> None:
        source = result["source_key"]
        seen = set()
        with self.conn:
            # Mark source's old records uncertain first; only observed records become open.
            for row in self.conn.execute("SELECT key,data FROM jobs WHERE source_key=?", (source,)).fetchall():
                job = json.loads(row["data"])
                job["status"] = "unknown"
                job["status_reason"] = "Not verified in this collection; absence or fetch failure is not closure."
                self.conn.execute("UPDATE jobs SET data=? WHERE key=?", (json.dumps(job, ensure_ascii=False), row["key"]))
            for original in result.get("jobs", []):
                job = dict(original)
                key = job["key"]
                if key in seen:
                    continue
                seen.add(key)
                job.setdefault("status", "open")
                job.pop("status_reason", None)
                digest = content_hash(job)
                self.conn.execute("""INSERT INTO jobs VALUES(?,?,?,?,?,?)
                    ON CONFLICT(key) DO UPDATE SET source_key=excluded.source_key,data=excluded.data,
                    content_hash=excluded.content_hash,last_seen=excluded.last_seen""",
                    (key, source, json.dumps(job, ensure_ascii=False), digest, checked_at, checked_at))
            self.conn.execute("""INSERT INTO fetches VALUES(?,?,?,?) ON CONFLICT(source_key)
                DO UPDATE SET checked_at=excluded.checked_at,complete=excluded.complete,errors=excluded.errors""",
                (source, checked_at, int(bool(result.get("complete"))), json.dumps(result.get("errors", []))))

    def fetches(self) -> list[dict]:
        return [dict(row) | {"errors": json.loads(row["errors"])} for row in self.conn.execute("SELECT * FROM fetches ORDER BY source_key")]

    def reviews(self) -> dict[str, dict]:
        return {row["key"]: json.loads(row["data"]) for row in self.conn.execute("SELECT * FROM reviews")}

    def save_reviews(self, reviews: list[dict]) -> None:
        with self.conn:
            for review in reviews:
                self.conn.execute("INSERT INTO reviews VALUES(?,?) ON CONFLICT(key) DO UPDATE SET data=excluded.data",
                                  (review["key"], json.dumps(review, ensure_ascii=False)))

    def cached_analysis(self, key: str) -> dict | None:
        row = self.conn.execute("SELECT data FROM analyses WHERE cache_key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_analysis(self, cache_key: str, job_key: str, result: dict) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO analyses VALUES(?,?,?,?)",
                              (cache_key, job_key, json.dumps(result, ensure_ascii=False), utc_now()))

    def latest_analyses(self) -> dict[str, dict]:
        return {row["job_key"]: json.loads(row["data"]) for row in self.conn.execute("SELECT * FROM analyses ORDER BY checked_at, rowid")}

    def snapshot(self, day: str) -> dict | None:
        row = self.conn.execute("SELECT data FROM snapshots WHERE date=?", (day,)).fetchone()
        return json.loads(row[0]) if row else None

    def previous_snapshot(self, day: str) -> dict | None:
        row = self.conn.execute("SELECT data FROM snapshots WHERE date < ? ORDER BY date DESC LIMIT 1", (day,)).fetchone()
        return json.loads(row[0]) if row else None

    def retired_candidates(self) -> dict[str, dict]:
        return {row["key"]: dict(row) for row in self.conn.execute("SELECT * FROM retired_candidates")}

    def save_snapshot(self, snapshot: dict, *, retirements: list[dict] | None = None,
                      reactivations: list[str] | None = None) -> bool:
        """Commit a new snapshot and its retirement decisions together.

        An immutable same-day snapshot prevents both content rewrites and state
        side effects from a concurrent or repeated snapshot attempt.
        """
        with self.conn:
            cursor = self.conn.execute("INSERT OR IGNORE INTO snapshots VALUES(?,?,?)",
                                       (snapshot["date"], json.dumps(snapshot, ensure_ascii=False), utc_now()))
            created = cursor.rowcount == 1
            if created:
                self.conn.executemany("DELETE FROM retired_candidates WHERE key=?",
                                      ((key,) for key in reactivations or []))
                self.conn.executemany("""INSERT INTO retired_candidates VALUES(?,?,?)
                    ON CONFLICT(key) DO UPDATE SET fingerprint=excluded.fingerprint,retired_on=excluded.retired_on""",
                    ((item["key"], item["fingerprint"], item["retired_on"]) for item in retirements or []))
        return created

    def canonical(self, key: str) -> str:
        visited = set()
        while key not in visited:
            visited.add(key)
            row = self.conn.execute("SELECT canonical FROM aliases WHERE alias=?", (key,)).fetchone()
            if not row:
                return key
            key = row[0]
        raise UserError("Cyclic job alias detected; no records were modified.")

    def add_alias(self, alias: str, canonical: str) -> None:
        canonical = self.canonical(canonical)
        if alias == canonical:
            raise UserError("Alias and canonical key must differ.")
        if self.conn.execute("SELECT 1 FROM applications WHERE key=?", (alias,)).fetchone():
            raise UserError("Alias already has application history; merge requires manual reconciliation, so no records were changed.")
        existing = self.conn.execute("SELECT canonical FROM aliases WHERE alias=?", (alias,)).fetchone()
        if existing and existing[0] != canonical:
            raise UserError("Alias already points to a different job; not overwritten.")
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO aliases VALUES(?,?)", (alias, canonical))

    def applications(self) -> list[dict]:
        return [json.loads(row[0]) for row in self.conn.execute("SELECT data FROM applications ORDER BY key")]

    def add_application(self, key: str, status: str, day: str, note: str = "", *, metadata: dict | None = None) -> dict:
        if status not in ("applied", "pending", "not_applied", "interview", "rejected", "offer", "withdrawn"):
            raise UserError("Unsupported application status.")
        key = self.canonical(key)
        row = self.conn.execute("SELECT data FROM applications WHERE key=?", (key,)).fetchone()
        previous = json.loads(row[0]) if row else {}
        submitted = previous.get("submitted_on")
        if (submitted or previous.get("status") in ("applied", "interview", "rejected", "offer", "withdrawn")) and status in ("not_applied", "pending"):
            raise UserError("Confirmed submission cannot be downgraded to unsubmitted/unknown. Use applied for awaiting response.")
        if previous.get("updated_on", "") > day:
            raise UserError("A newer application event already exists; older events cannot overwrite current progress.")
        if status in ("applied", "interview", "offer", "rejected", "withdrawn"):
            submitted = submitted or (day if status == "applied" else None)
        supplied_metadata = {name: value for name, value in (metadata or {}).items() if value is not None}
        data = previous | supplied_metadata | {"key": key, "status": status, "submitted_on": submitted,
                                            "updated_on": day, "note": note, "evidence_type": "user_confirmation"}
        with self.conn:
            self.conn.execute("INSERT INTO applications VALUES(?,?) ON CONFLICT(key) DO UPDATE SET data=excluded.data",
                              (key, json.dumps(data, ensure_ascii=False)))
            if "action" in supplied_metadata:
                task = {k:data.get(k) for k in ("due", "action", "interview", "important")}
                self.conn.execute("INSERT OR REPLACE INTO application_tasks VALUES(?,?)",(key,json.dumps(task)))
            self.conn.execute("INSERT INTO application_events(job_key,data,created_at) VALUES(?,?,?)",
                              (key, json.dumps(data, ensure_ascii=False), utc_now()))
        return data

    def delivery(self, key: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM deliveries WHERE delivery_key=?", (key,)).fetchone()
        return dict(row) if row else None

    def reserve_delivery(self, key: str, destination: str, text: str) -> bool:
        """Persist uncertainty BEFORE I/O. A crash cannot silently permit a second send."""
        with self.conn:
            cursor = self.conn.execute("INSERT OR IGNORE INTO deliveries VALUES(?,?,?,?,?,?)",
                (key, "inflight", stable_hash(destination), stable_hash(text), None, utc_now()))
        return cursor.rowcount == 1

    def finish_delivery(self, key: str, receipt: dict) -> None:
        state = receipt.get("outcome", "unknown")
        if state not in ("sent", "failed", "unknown"):
            state = "unknown"
        safe = {field: receipt[field] for field in ("outcome", "ts", "reason") if field in receipt}
        with self.conn:
            self.conn.execute("UPDATE deliveries SET state=?,receipt=?,updated_at=? WHERE delivery_key=?",
                              (state, json.dumps(safe), utc_now(), key))

    def acknowledge_not_sent(self, key: str) -> bool:
        """Only an explicit human check permits retry after any previous attempt."""
        row = self.delivery(key)
        if not row:
            return False
        if row["state"] == "sent":
            raise UserError("A confirmed sent delivery cannot be reopened.")
        with self.conn:
            self.conn.execute("DELETE FROM deliveries WHERE delivery_key=? AND state != 'sent'", (key,))
        return True
