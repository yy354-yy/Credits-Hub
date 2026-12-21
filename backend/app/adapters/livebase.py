"""Shared primitives for the real platform adapters added in M21.

Every adapter returns the same dataclasses so the executor can dispatch on
``platform_id`` instead of knowing any provider internals. Nothing here touches
the database, retries a write or logs token material.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

DEFAULT_TIMEOUT = 15.0
RETRY_AFTER_CAP = 300


@dataclass(frozen=True)
class Probe:
    outcome: str
    http_status: int | None = None
    safe_reason: str | None = None
    retry_after: int = 0
    eligibility: str | None = None
    claimed_today: bool | None = None
    active: bool | None = None
    total_credits: str | None = None
    daily_credit: str | None = None
    activity_id: str | None = None


@dataclass(frozen=True)
class Claim:
    outcome: str
    http_status: int | None = None
    safe_reason: str | None = None
    retry_after: int = 0
    credit: str | None = None
    processing: bool = False
    receipt_id: str | None = None


@dataclass(frozen=True)
class BalanceRead:
    outcome: str
    unit: str
    http_status: int | None = None
    safe_reason: str | None = None
    retry_after: int = 0
    remaining: Decimal | None = None
    total: Decimal | None = None
    completeness: str = "PARTIAL"
    observed_at: int | None = None


class AuthRejected(Exception):
    """The upstream answered 401/403 for the stored credential."""


def client(transport: httpx.BaseTransport | None = None, timeout: float = DEFAULT_TIMEOUT) -> httpx.Client:
    return httpx.Client(
        transport=transport,
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
    )


def json_of(response: httpx.Response) -> dict | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def retry_after_of(response: httpx.Response) -> int:
    raw = response.headers.get("Retry-After")
    try:
        value = int(raw) if raw is not None else 0
    except (TypeError, ValueError):
        value = 0
    return max(0, min(value, RETRY_AFTER_CAP))


def classify(status: int, *, label: str) -> tuple[str, str]:
    """Map an unexpected HTTP status to (outcome, user-safe reason)."""
    if status == 429:
        return "RETRY_WAIT", f"{label}请求过于频繁，稍后重试"
    if status >= 500:
        return "RETRY_WAIT", f"{label}服务暂时不可用，稍后重试"
    return "FAILED", f"{label}返回 HTTP {status}"


def mask_uid(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    if not text:
        return None
    if len(text) <= 8:
        return text[:2] + "…" + text[-2:]
    return text[:6] + "…" + text[-2:]


def as_text(source: dict | None, *keys: str) -> str | None:
    if not isinstance(source, dict):
        return None
    for key in keys:
        value = source.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
    return None


def as_int(source: dict | None, *keys: str) -> int | None:
    if not isinstance(source, dict):
        return None
    for key in keys:
        value = source.get(key)
        if isinstance(value, bool) or value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def as_bool(source: dict | None, *keys: str) -> bool | None:
    if not isinstance(source, dict):
        return None
    for key in keys:
        value = source.get(key)
        if isinstance(value, bool):
            return value
        if value in (0, 1) and not isinstance(value, bool):
            return bool(value)
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
    return None


def money(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def credit_text(value: Any) -> str | None:
    amount = money(value)
    return None if amount is None else str(amount)
