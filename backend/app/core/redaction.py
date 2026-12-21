"""Redaction helpers.

Rules: no token, Cookie, Authorization header, raw upstream response, URL query
string or full account id may reach logs, notifications, job phases or the API.
Everything here is deliberately conservative.
"""
from __future__ import annotations

import re
from typing import Any

_URL_RE = re.compile(r"https?://[^\s'\"<>]+", re.IGNORECASE)
_BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{6,}")
_KV_RE = re.compile(r"(?i)\b(token|access_token|refresh_token|cookie|authorization|secret|password|api[_-]?key)\b\s*[:=]\s*['\"]?([^\s'\"&,;]{3,})")
_COOKIE_PAIR_RE = re.compile(r"(?i)\bhub_session=[^;\s]+")
_LONG_SECRET_RE = re.compile(r"\b[A-Za-z0-9_-]{40,}\b")

SAFE_LOG_FIELDS = frozenset(
    {
        "trace_id",
        "method",
        "path",
        "status",
        "duration_ms",
        "code",
        "phase",
        "job_id",
        "account_id",
        "platform_id",
        "operation",
        "state",
        "mode",
    }
)


def mask_id(value: str | None, keep: int = 6) -> str | None:
    """Mask an internal identifier before it is written to a log."""
    if not value:
        return value
    text = str(value)
    if len(text) <= keep + 2:
        return text[:keep] + "…"
    return text[:keep] + "…" + text[-2:]


def _strip_url(match: re.Match[str]) -> str:
    url = match.group(0)
    base = url.split("?", 1)[0].split("#", 1)[0]
    return base + "?<redacted>" if "?" in url else base


def redact_text(value: Any, *, max_length: int = 300) -> str:
    """Return a safe, bounded string for logs / safe_message fields."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    text = str(value)
    text = _BEARER_RE.sub(r"\1 <redacted>", text)
    text = _COOKIE_PAIR_RE.sub("hub_session=<redacted>", text)
    text = _KV_RE.sub(lambda m: f"{m.group(1)}=<redacted>", text)
    text = _URL_RE.sub(_strip_url, text)
    text = _LONG_SECRET_RE.sub("<redacted>", text)
    text = re.sub(r"[\r\n\t]+", " ", text).strip()
    if len(text) > max_length:
        text = text[:max_length] + "…"
    return text


def safe_log_fields(fields: dict[str, Any]) -> dict[str, str]:
    """Filter a mapping down to the whitelisted, redacted log fields."""
    safe: dict[str, str] = {}
    for key, value in fields.items():
        if key not in SAFE_LOG_FIELDS or value is None:
            continue
        if key in {"account_id", "job_id"}:
            safe[key] = mask_id(str(value)) or ""
        elif key == "path":
            safe[key] = redact_text(str(value).split("?", 1)[0], max_length=120)
        else:
            safe[key] = redact_text(value, max_length=120)
    return safe
