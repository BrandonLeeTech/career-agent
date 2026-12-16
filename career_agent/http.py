"""Small bounded HTTPS JSON transport; response bodies and secrets are never logged."""

from __future__ import annotations

import ipaddress
import json
import socket
import ssl
from typing import Any, Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, HTTPSHandler


MAX_RESPONSE_BYTES = 8 * 1024 * 1024
DEFAULT_HOSTS = frozenset({
    "boards-api.greenhouse.io", "api.lever.co", "api.eu.lever.co",
    "api.ashbyhq.com", "api.openai.com", "slack.com", "hooks.slack.com",
})


class RemoteError(RuntimeError):
    """A safe-to-display failure without response text, URLs, or credentials."""

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RemoteError("Redirect rejected; verify the official endpoint.", status=code)


def _validate_url(url: str, allowed_hosts: Iterable[str]) -> str:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        port = parsed.port
    except (ValueError, TypeError):
        raise RemoteError("Invalid remote URL.") from None
    if (
        parsed.scheme != "https" or host not in set(allowed_hosts)
        or parsed.username or parsed.password or port not in (None, 443)
        or parsed.fragment or any(ord(c) < 32 for c in url)
    ):
        raise RemoteError("Remote URL is not an allowed HTTPS endpoint.")
    return host


def _check_public_dns(host: str) -> None:
    try:
        records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        addresses = {record[4][0] for record in records}
        if not addresses or any(not ipaddress.ip_address(addr).is_global for addr in addresses):
            raise RemoteError("Remote endpoint resolved to a non-public address.")
    except (socket.gaierror, ValueError):
        raise RemoteError("Unable to resolve remote endpoint.") from None


def request_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: Any = None,
    timeout: float = 20,
    allowed_hosts: Iterable[str] | None = None,
) -> Any:
    """One HTTPS attempt, with no retry (especially important for writes).

    The API host must be explicitly allowed. DNS validation is a defense in depth
    check, not a general-purpose SSRF sandbox; application adapters use fixed hosts.
    """
    host = _validate_url(url, DEFAULT_HOSTS if allowed_hosts is None else allowed_hosts)
    if method not in {"GET", "POST"} or not 0 < timeout <= 120:
        raise RemoteError("Unsupported HTTP method or timeout.")
    if method == "GET" and payload is not None:
        raise RemoteError("GET requests cannot contain a JSON payload.")
    _check_public_dns(host)
    request_headers = {"Accept": "application/json", "User-Agent": "career-agent/0.1"}
    if headers:
        request_headers.update(headers)
    data = None
    if payload is not None:
        try:
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError):
            raise RemoteError("Request payload is not valid JSON.") from None
        request_headers["Content-Type"] = "application/json; charset=utf-8"
    try:
        request = Request(url, data=data, headers=request_headers, method=method)
        opener = build_opener(_NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
        with opener.open(request, timeout=timeout) as response:
            code = getattr(response, "status", 200)
            if not 200 <= code < 300:
                raise RemoteError(f"Remote service returned HTTP {code}.", status=code)
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise RemoteError("Remote response exceeds the size limit.")
        return json.loads(raw.decode("utf-8"))
    except RemoteError:
        raise
    except HTTPError as exc:
        raise RemoteError(f"Remote service returned HTTP {exc.code}.", status=exc.code) from None
    except (TimeoutError, socket.timeout):
        raise RemoteError("Remote request timed out; its delivery state may be unknown.") from None
    except (URLError, OSError, ssl.SSLError):
        raise RemoteError("Remote request failed; check network and service availability.") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RemoteError("Remote service did not return valid JSON.") from None
    except (ValueError, TypeError):
        raise RemoteError("Unable to construct a valid remote request.") from None
