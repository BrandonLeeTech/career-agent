"""Minimal Slack delivery, separate from research and application state.

Calling ``send_slack`` performs a real external side effect. The CLI reserves a
delivery key before calling it and never automatically retries an unknown result.
"""

from __future__ import annotations

import os
import ipaddress
import re
from typing import Callable
from urllib.parse import urlsplit, urlunsplit

from .http import RemoteError, request_json

_APPLICATION_LABELS = {
    "applied": "已投遞", "interview": "已投遞／面試", "rejected": "已投遞／拒絕",
    "offer": "已投遞／收到 offer", "withdrawn": "已投遞／已撤回",
    "pending": "待確認", "unknown": "待確認", "not_applied": "未投遞",
}
_DETERMINISTIC_ERRORS = {
    "not_authed", "invalid_auth", "account_inactive", "token_revoked",
    "missing_scope", "no_permission", "channel_not_found", "not_in_channel",
    "is_archived", "restricted_action", "restricted_action_read_only_channel",
    "restricted_action_thread_only_channel", "msg_too_long", "no_text",
    "invalid_arguments", "invalid_arg_name", "invalid_blocks", "invalid_payload",
    "ratelimited", "rate_limited", "ekm_access_denied", "org_login_required",
}
_SENSITIVE_HOSTS = {
    "mail.google.com", "gmail.com", "accounts.google.com", "outlook.office.com",
    "outlook.office365.com", "outlook.live.com", "login.microsoftonline.com",
    "slack.com", "api.openai.com", "chatgpt.com",
}


def _line(value: object, limit: int = 120) -> str:
    if not isinstance(value, (str, int, float)):
        return ""
    return " ".join("".join(c for c in str(value) if c >= " ").split())[:limit]


def _safe_public_url(value: object, *, report: bool = False) -> str:
    if not isinstance(value, str) or len(value) > 1000:
        return ""
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").casefold()
        if parts.scheme != "https" or not host or parts.username or parts.password:
            return ""
        if parts.port not in (None, 443):
            return ""
        if host == "localhost" or host.endswith((".local", ".internal", ".localhost", ".slack.com")):
            return ""
        if not report and host in _SENSITIVE_HOSTS:
            return ""
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            return ""  # IP literals are not supported public recruitment hosts.
        if report and (host != "chatgpt.com" or not parts.path.startswith("/space/")):
            return ""
        if any(c.isspace() or ord(c) < 32 for c in value):
            return ""
        # Query strings may contain application tracking tokens; only public
        # canonical paths are included in Slack. ATS collectors use path IDs.
        return urlunsplit(("https", parts.netloc, parts.path, "", ""))
    except ValueError:
        return ""


def render_slack_summary(snapshot: dict) -> str:
    """Allowlist public job fields. Never serialize the full snapshot/profile."""
    date = _line(snapshot.get("date", "日期未確認"), 20)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        date = "日期未確認"
    selected = snapshot.get("selected", [])
    pending = snapshot.get("pending", [])
    selected = selected if isinstance(selected, list) else []
    pending = pending if isinstance(pending, list) else []
    prefix = "[DEMO／虛構資料] " if snapshot.get("is_demo") else ""
    lines = [f"{prefix}每日職缺｜{date} [sdet-daily-{date}]", f"正選 {len(selected)} 筆；待核實 {len(pending)} 筆。"]
    if not selected:
        lines.append("今日無合格正選；不以待核實職缺補數。")
    for row in selected[:5]:
        if not isinstance(row, dict):
            continue
        job = row.get("job", row)
        if not isinstance(job, dict):
            continue
        if job.get("provider") == "manual":
            continue
        company, title = _line(job.get("company")), _line(job.get("title"), 180)
        location, workplace = _line(job.get("location")), _line(job.get("workplace"), 30)
        status = _APPLICATION_LABELS.get(row.get("application_status", "unknown"), "待確認")
        line = f"• {company}｜{title}\n  {location}／{workplace}｜【{status}】"
        url = _safe_public_url(job.get("url"))
        if url:
            line += "\n  " + url
        # Preserve whole rows rather than slicing links halfway.
        if len("\n".join(lines)) + len(line) + 180 > 2500:
            break
        lines.append(line)
    verified_report = _safe_public_url(snapshot.get("verified_report_url"), report=True)
    if verified_report and len("\n".join(lines)) + len(verified_report) + 20 <= 2500:
        lines.append("完整報告：" + verified_report)
    else:
        lines.append("完整報告已產生於本機；無已核實的雲端報告連結。")
    return "\n".join(lines)[:2500]


def send_slack(
    text: str,
    *,
    channel: str | None = None,
    token: str | None = None,
    request: Callable = request_json,
) -> dict:
    """One attempt only; caller owns reservation, deduplication and reconciliation."""
    channel = channel if channel is not None else os.environ.get("CAREER_AGENT_SLACK_CHANNEL", "")
    token = token if token is not None else os.environ.get("SLACK_BOT_TOKEN", "")
    if not isinstance(channel, str) or not re.fullmatch(r"[CDG][A-Z0-9]{5,32}", channel):
        return {"outcome": "failed", "reason": "explicit_channel_id_required"}
    if not isinstance(token, str) or not token or any(c.isspace() for c in token):
        return {"outcome": "failed", "reason": "missing_or_invalid_slack_token"}
    if not isinstance(text, str) or not text.strip() or len(text) > 2500:
        return {"outcome": "failed", "reason": "invalid_message_length"}
    payload = {
        "channel": channel, "text": text, "mrkdwn": False, "parse": "none",
        "link_names": False, "unfurl_links": False, "unfurl_media": False,
        "blocks": [{"type": "section", "text": {"type": "plain_text", "text": text, "emoji": False}}],
    }
    try:
        result = request(
            "https://slack.com/api/chat.postMessage", method="POST",
            headers={"Authorization": f"Bearer {token}"}, payload=payload,
            timeout=20, allowed_hosts={"slack.com"},
        )
    except RemoteError as exc:
        status = getattr(exc, "status", None)
        if status == 429:
            return {"outcome": "failed", "reason": "rate_limited"}
        if isinstance(status, int) and 400 <= status < 500:
            return {"outcome": "failed", "reason": "request_rejected"}
        return {"outcome": "unknown", "reason": "delivery_not_confirmed"}
    except Exception:
        # A timeout may happen AFTER Slack accepts a message. Never stringify
        # the exception or automatically resend it.
        return {"outcome": "unknown", "reason": "delivery_not_confirmed"}
    if not isinstance(result, dict):
        return {"outcome": "unknown", "reason": "invalid_delivery_response"}
    if result.get("ok") is True:
        ts = result.get("ts")
        response_channel = result.get("channel", channel)
        if isinstance(ts, str) and re.fullmatch(r"\d{1,16}\.\d{1,10}", ts) and response_channel == channel:
            return {"outcome": "sent", "ts": ts}
        return {"outcome": "unknown", "reason": "incomplete_delivery_receipt"}
    error = result.get("error")
    if result.get("ok") is False and isinstance(error, str) and error in _DETERMINISTIC_ERRORS:
        return {"outcome": "failed", "reason": error}
    return {"outcome": "unknown", "reason": "delivery_not_confirmed"}
