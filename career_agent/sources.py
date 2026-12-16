"""Read-only official ATS collectors; absence is never treated as a closed job."""

from __future__ import annotations

from datetime import datetime, timezone
from html import unescape
from html.parser import HTMLParser
import re
from typing import Callable, Any
from urllib.parse import urlsplit, urlencode

from .http import RemoteError, request_json


SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
LEVER_PAGE_SIZE = 100
MAX_PAGES = 100
MAX_JOBS = 10_000


class SourceError(ValueError):
    pass


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        if tag in {"p", "li", "br", "div", "h1", "h2", "h3"} and not self.hidden:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.hidden:
            self.hidden -= 1
        if tag in {"p", "li", "div", "h1", "h2", "h3"} and not self.hidden:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    # Greenhouse sometimes returns escaped HTML. Decode one layer before parsing.
    parser = _Text()
    parser.feed(unescape(value))
    text = "".join(parser.parts)
    text = "\n".join(" ".join(line.split()) for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _url(value: Any) -> str:
    value = _str(value)
    try:
        parts = urlsplit(value)
        if (
            parts.scheme != "https" or not parts.hostname or parts.username
            or parts.password or parts.port not in (None, 443)
            or any(ord(c) < 32 or c in '<>"' for c in value)
        ):
            raise ValueError
    except ValueError:
        raise SourceError("A listing has an invalid public job URL.") from None
    return value


def _workplace(value: Any) -> str:
    normalized = _str(value).lower().replace("-", "").replace("_", "")
    return {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite"}.get(normalized, "unspecified")


def _base(source: dict, item: dict, external_id: Any, title: Any, url: Any, now: str) -> dict:
    if isinstance(external_id, int) and not isinstance(external_id, bool):
        external_id = str(external_id)
    if not isinstance(external_id, str) or not IDENTIFIER.fullmatch(external_id):
        raise SourceError("A listing is missing a valid job ID.")
    if not _str(title):
        raise SourceError("A listing is missing a title.")
    return {
        "key": f"{source['provider']}:{source['board']}:{external_id}",
        "provider": source["provider"], "board": source["board"],
        "external_id": external_id, "company": source.get("company") or source["board"],
        "title": plain_text(title), "url": _url(url),
        "location": "", "workplace": "unspecified", "employment_type": "",
        "description": "", "source_updated_at": None,
        "verified_at": now, "status": "open", "is_fixture": False,
    }


def _greenhouse(source: dict, item: dict, now: str) -> dict:
    job = _base(source, item, item.get("id"), item.get("title"), item.get("absolute_url"), now)
    location = item.get("location") or {}
    job.update({
        "location": _str(location.get("name")) if isinstance(location, dict) else "",
        "description": plain_text(item.get("content")),
        "source_updated_at": _str(item.get("updated_at")) or None,
    })
    # Location labels containing 'Remote' do not establish workplace or residency.
    return job


def _lever(source: dict, item: dict, now: str) -> dict:
    job = _base(source, item, item.get("id"), item.get("text"), item.get("hostedUrl"), now)
    categories = item.get("categories") or {}
    if not isinstance(categories, dict):
        raise SourceError("A listing contains invalid categories.")
    locations = categories.get("allLocations") or []
    if not isinstance(locations, list):
        locations = []
    location_labels = list(dict.fromkeys(filter(None, [_str(categories.get("location"))] + [_str(v) for v in locations])))
    parts = [item.get("descriptionPlain") or item.get("description") or ""]
    for section in item.get("lists") or []:
        if isinstance(section, dict):
            parts.extend([section.get("text") or "", section.get("content") or ""])
    parts.append(item.get("additionalPlain") or item.get("additional") or "")
    salary = item.get("salaryRange")
    salary_description = item.get("salaryDescriptionPlain") or item.get("salaryDescription")
    if salary_description:
        parts.append(salary_description)
    job.update({
        "location": "; ".join(location_labels),
        "workplace": _workplace(item.get("workplaceType")),
        "employment_type": _str(categories.get("commitment")),
        "description": "\n\n".join(filter(None, (plain_text(p) for p in parts))),
        "salary_evidence": salary if isinstance(salary, dict) else None,
    })
    return job


def _ashby(source: dict, item: dict, now: str) -> dict:
    url = _url(item.get("jobUrl"))
    external_id = item.get("id") or urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
    job = _base(source, item, external_id, item.get("title"), url, now)
    locations = [_str(item.get("location"))]
    for location in item.get("secondaryLocations") or []:
        if isinstance(location, dict):
            locations.append(_str(location.get("location")))
    job.update({
        "location": "; ".join(dict.fromkeys(filter(None, locations))),
        "workplace": _workplace(item.get("workplaceType")),
        # isRemote may also mean hybrid, so it is intentionally not used above.
        "employment_type": _str(item.get("employmentType")),
        "description": plain_text(item.get("descriptionPlain") or item.get("descriptionHtml")),
        "source_published_at": _str(item.get("publishedAt")) or None,
        "salary_evidence": item.get("compensation") if isinstance(item.get("compensation"), dict) else None,
    })
    return job


def collect_source(source: dict, *, fetch_json: Callable = request_json, now: str | None = None) -> dict:
    """Fetch a configured public board; return partial success without closures.

    `complete` means the board response/pagination passed consistency checks. A
    job not seen today is unknown regardless of this flag, never automatically
    closed. Sources are configured by the owner; this is not internet-wide search.
    """
    provider = source.get("provider", "")
    board = source.get("board", "")
    result = {"source_key": f"{provider}:{board}", "complete": False, "jobs": [], "errors": []}
    now = now or datetime.now(timezone.utc).isoformat()
    if provider not in {"greenhouse", "lever", "ashby"} or not isinstance(board, str) or not SLUG.fullmatch(board):
        result["errors"].append("Invalid ATS provider or board slug.")
        return result
    if source.get("region", "global") not in {"global", "eu"}:
        result["errors"].append("Invalid ATS region.")
        return result
    company = source.get("company")
    if company is not None and (not isinstance(company, str) or not company.strip()):
        result["errors"].append("Invalid company label.")
        return result
    seen: set[str] = set()

    def add_items(items: Any, adapter: Callable) -> int:
        if not isinstance(items, list):
            raise SourceError("ATS response is not a list of jobs.")
        if len(items) > MAX_JOBS:
            raise SourceError("ATS response exceeds the job count limit.")
        for item in items:
            if not isinstance(item, dict):
                result["errors"].append("ATS response contains an invalid listing.")
                continue
            if provider == "ashby" and item.get("isListed") is False:
                continue  # Respect the board's public list flag.
            try:
                job = adapter(source, item, now)
                if job["key"] in seen:
                    raise SourceError("ATS returned a duplicate job ID; collection may be inconsistent.")
                seen.add(job["key"])
                result["jobs"].append(job)
            except (SourceError, TypeError, ValueError):
                result["errors"].append("A listing could not be normalized; verify its original page.")
        return len(items)

    try:
        if provider == "greenhouse":
            host = "boards-api.greenhouse.io"
            data = fetch_json(f"https://{host}/v1/boards/{board}/jobs?content=true", allowed_hosts={host})
            if not isinstance(data, dict):
                raise SourceError("Unexpected Greenhouse response shape.")
            count = add_items(data.get("jobs"), _greenhouse)
            meta = data.get("meta") or {}
            if not isinstance(meta, dict) or ("total" in meta and meta["total"] != count):
                raise SourceError("Greenhouse total does not match the returned listings.")
        elif provider == "ashby":
            host = "api.ashbyhq.com"
            data = fetch_json(f"https://{host}/posting-api/job-board/{board}?includeCompensation=true", allowed_hosts={host})
            if not isinstance(data, dict) or str(data.get("apiVersion", "1")) != "1":
                raise SourceError("Unsupported Ashby response shape or API version.")
            add_items(data.get("jobs"), _ashby)
        else:
            host = "api.eu.lever.co" if source.get("region") == "eu" else "api.lever.co"
            for page in range(MAX_PAGES):
                query = urlencode({"mode": "json", "skip": page * LEVER_PAGE_SIZE, "limit": LEVER_PAGE_SIZE})
                data = fetch_json(f"https://{host}/v0/postings/{board}?{query}", allowed_hosts={host})
                count = add_items(data, _lever)
                if count > LEVER_PAGE_SIZE:
                    raise SourceError("Lever returned more listings than requested.")
                if result["errors"]:
                    break
                if count < LEVER_PAGE_SIZE:
                    break
            else:
                raise SourceError("Lever pagination limit reached; collection is incomplete.")
        result["complete"] = not result["errors"]
    except RemoteError as exc:
        # Only our transport's sanitized errors are returned to reports.
        result["errors"].append(str(exc))
    except SourceError as exc:
        result["errors"].append(str(exc))
    except (ValueError, TypeError, KeyError, AttributeError):
        result["errors"].append("Unexpected ATS data; verify the original job board.")
    return result
