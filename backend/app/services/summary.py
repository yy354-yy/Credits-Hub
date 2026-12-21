"""Home-overview summary response assembly (M21d).

Boundary: ``balances.py`` is owned by 额度后端, so this module never writes
there. It calls :func:`balances.summary` and only reshapes/augments the
response:

* ``counts`` is rebuilt so the job partition is self-consistent:
  ``total == executed + pending + cancelled == sum(by_state.values())``,
  with ``executed`` = every terminal state including EXPIRED, and
  ``cancelled`` kept out of ``executed`` (a cancelled job never ran).
* ``accounts.disabled`` is derived from the non-archived totals.
* ``checkin.checked`` is the account-level "signed today" name the overview
  consumes; ``counts.checkin_success_accounts`` points at the same number so
  no consumer mistakes job rows for accounts.
* ``checkin_today`` gives the account-dimension object requested by the
  overview dispatch (B1), without a second aggregation.

All numbers still come from one read of the database per request; this layer
does not cache.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from . import balances

# A job in one of these states has not finished yet; everything else that is
# not CANCELLED has reached a terminal state (including EXPIRED and any future
# terminal state, so an unknown state can never silently vanish from total).
ACTIVE_STATES = ("QUEUED", "RUNNING", "RECONCILE", "RETRY_WAIT", "WAIT_WINDOW")
FAILED_STATES = ("FAILED", "DRIFT", "NEEDS_HUMAN", "AUTH_REQUIRED")


def _counts(by_state: dict[str, int]) -> dict[str, Any]:
    total = sum(by_state.values())
    pending = sum(by_state.get(state, 0) for state in ACTIVE_STATES)
    cancelled = by_state.get("CANCELLED", 0)
    # Partition, by construction: no job is counted twice or dropped.
    executed = total - pending - cancelled
    return {
        "executed": executed,
        "success": by_state.get("SUCCESS", 0),
        "already": by_state.get("ALREADY", 0),
        "need_human": by_state.get("NEEDS_HUMAN", 0),
        "failed": sum(by_state.get(state, 0) for state in FAILED_STATES),
        "ineligible": by_state.get("INELIGIBLE", 0),
        "inactive": by_state.get("INACTIVE", 0),
        "cancelled": cancelled,
        "expired": by_state.get("EXPIRED", 0),
        "pending": pending,
        "total": total,
        # Full distribution, including pending and cancelled; consumers can
        # always check total == sum(by_state.values()).
        "by_state": dict(by_state),
    }


def build_summary(
    conn: sqlite3.Connection, *, business_date: str, timezone_name: str, owner_user_id: int | None = None
) -> dict[str, Any]:
    """Return the ``GET /api/v1/summary`` payload with the M21d definitions."""
    data = balances.summary(
        conn, business_date=business_date, timezone_name=timezone_name,
        owner_user_id=owner_user_id,
    )

    counts = _counts(dict(data.get("counts", {}).get("by_state") or {}))
    checkin = data.setdefault("checkin", {})
    checked = int(checkin.get("signed", 0))
    counts["checkin_success_accounts"] = checked
    data["counts"] = counts

    accounts = data.setdefault("accounts", {})
    total_accounts = int(accounts.get("total", 0))
    enabled_accounts = int(accounts.get("enabled", 0))
    # total already excludes archived rows, so this is "disabled but current".
    accounts["disabled"] = max(total_accounts - enabled_accounts, 0)

    checkin["checked"] = checked
    expected = int(checkin.get("expected", 0))
    # C: rate is account-based over the expected set. A login-expired or
    # not-yet-run account is in the denominator, so "not run" is not silently
    # excluded from the failure share.
    success_rate = (checked / expected) if expected else None
    checkin["success_rate"] = success_rate
    checkin["failure_rate"] = (1 - success_rate) if success_rate is not None else None
    data["checkin_today"] = {
        "eligible_accounts": expected,
        "checked_accounts": checked,
        "unchecked_accounts": max(expected - checked, 0),
        "need_login_accounts": int(checkin.get("need_login", 0)),
    }
    return data
