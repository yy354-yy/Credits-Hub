"""Balance snapshots, views and daily summaries (never cross unit boundaries)."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from ..adapters.base import Balance
from ..adapters.manifest import REAL_PLATFORM_IDS, capabilities
from ..core.clock import now_ts, parse_date, to_iso
from ..core.ids import new_snapshot_id
from ..db import repositories as repo


def money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return str(value)


def record_balance(
    conn: sqlite3.Connection,
    *,
    account: dict,
    balance: Balance,
    job_id: str | None,
    source: str = "LIVE",
) -> str:
    snapshot_id = new_snapshot_id()
    repo.insert_snapshot(
        conn,
        snapshot_id=snapshot_id,
        account_id=account["id"],
        unit=balance.unit,
        remaining=money(balance.remaining),
        total=money(balance.total),
        observed_at=balance.observed_at,
        completeness=balance.completeness,
        source=source,
        job_id=job_id,
    )
    for bucket in balance.buckets:
        repo.insert_bucket(
            conn,
            snapshot_id=snapshot_id,
            label=bucket.label,
            remote_bucket_key=bucket.remote_key,
            remaining=money(bucket.remaining),
            total=money(bucket.total),
            expires_at=bucket.expires_at,
        )
    return snapshot_id


def _snapshot_view(conn: sqlite3.Connection, snapshot: dict, account: dict) -> dict[str, Any]:
    buckets = []
    for bucket in repo.list_buckets(conn, snapshot["id"]):
        buckets.append(
            {
                "label": bucket["label"],
                "remaining": bucket["remaining"],
                "total": bucket["total"],
                "expires_at": to_iso(bucket["expires_at"]),
            }
        )
    latest_job = repo.latest_job_for_operation(conn, account["id"], "BALANCE")
    failed_after = (
        latest_job is not None
        and latest_job["state"] in {"FAILED", "NEEDS_HUMAN", "AUTH_REQUIRED", "EXPIRED", "DRIFT"}
        and int(latest_job["created_at"]) >= int(snapshot["observed_at"])
    )
    stale = (now_ts() - int(snapshot["observed_at"]) > 900) or failed_after
    return {
        "account_id": account["id"],
        "platform_id": account["platform_id"],
        "unit": snapshot["unit"],
        "remaining": snapshot["remaining"],
        "total": snapshot["total"],
        "observed_at": to_iso(snapshot["observed_at"]),
        "completeness": snapshot["completeness"],
        "source": snapshot["source"],
        "stale": bool(stale),
        "buckets": buckets,
    }


def account_view(conn: sqlite3.Connection, account: dict) -> dict[str, Any] | None:
    # Only real snapshots are current; legacy synthetic rows stay in history but
    # are never shown as the account's present balance.
    snapshot = repo.latest_snapshot(conn, account["id"])
    if snapshot is None:
        return None
    return _snapshot_view(conn, snapshot, account)


def list_views(conn: sqlite3.Connection, account_id: str | None = None, *, owner_user_id: int | None = None) -> list[dict[str, Any]]:
    accounts = []
    if account_id:
        account = repo.get_account(conn, account_id)
        if account and account["archived_at"] is None and (
            owner_user_id is None or account["owner_user_id"] == owner_user_id
        ):
            accounts = [account]
    else:
        accounts, _ = repo.list_accounts(conn, limit=100, owner_user_id=owner_user_id)
    views = []
    for account in accounts:
        view = account_view(conn, account)
        if view is not None:
            views.append(view)
    return views


def history(
    conn: sqlite3.Connection,
    *,
    account: dict,
    from_date: str,
    to_date: str,
) -> dict[str, Any]:
    start = int(datetime.strptime(from_date, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
    end = int(
        (datetime.strptime(to_date, "%Y-%m-%d") + timedelta(days=1))
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )
    snapshots = repo.history_snapshots(conn, account["id"], start, end)
    points = [
        {
            "observed_at": to_iso(row["observed_at"]),
            "remaining": row["remaining"],
            "total": row["total"],
            "completeness": row["completeness"],
        }
        for row in snapshots
    ]
    # gaps: calendar days in range without any snapshot; never backfilled with zero
    seen_days = {
        datetime.fromtimestamp(int(row["observed_at"]), timezone.utc).date().isoformat()
        for row in snapshots
    }
    day = date.fromisoformat(parse_date(from_date))
    last = date.fromisoformat(parse_date(to_date))
    gaps = []
    while day <= last:
        if day.isoformat() not in seen_days:
            gaps.append(day.isoformat())
        day += timedelta(days=1)
    unit = snapshots[-1]["unit"] if snapshots else None
    if unit is None:
        # fall back to the latest known snapshot unit, then the platform unit
        latest = repo.latest_snapshot(conn, account["id"])
        if latest:
            unit = latest["unit"]
        else:
            platform = repo.get_platform(conn, account["platform_id"])
            unit = platform["unit"] if platform else None
    return {
        "account_id": account["id"],
        "unit": unit,
        "points": points,
        "gaps": gaps,
    }


FAILED_STATES = {
    "FAILED",
    "NEEDS_HUMAN",
    "AUTH_REQUIRED",
    "EXPIRED",
    "DRIFT",
    "INELIGIBLE",
    "INACTIVE",
}


CHECKIN_SUCCESS_STATES = {"SUCCESS", "ALREADY"}
CHECKIN_FAILED_STATES = {"FAILED", "NEEDS_HUMAN", "AUTH_REQUIRED", "EXPIRED", "DRIFT"}
CHECKIN_ACTIVE_STATES = {"QUEUED", "RUNNING", "RECONCILE", "RETRY_WAIT", "WAIT_WINDOW"}
CHECKIN_CLOSED_STATES = {"INELIGIBLE", "INACTIVE", "CANCELLED"}
SUMMARY_FAILED_STATES = ("FAILED", "DRIFT", "NEEDS_HUMAN", "AUTH_REQUIRED")
SUMMARY_ACTIVE_STATES = ("QUEUED", "RUNNING", "RECONCILE", "RETRY_WAIT", "WAIT_WINDOW")


def _rate(numerator: int, denominator: int) -> float | None:
    """Return a 0..1 rate, or None when the denominator is empty (never 0/0)."""
    return numerator / denominator if denominator else None


def _is_real_platform(row: dict) -> bool:
    # REAL_PLATFORM_IDS is the catalog's marker for a verified live adapter; a
    # platform without one never has a real snapshot or an automatic schedule.
    # (Do not use evidence: older databases may still say SYNTHETIC there.)
    return row.get("platform_id") in REAL_PLATFORM_IDS


def _is_signable(row: dict) -> bool:
    """Whether the system should sign this account in on its own today.

    Enabled + non-manual + verified platform + an enabled schedule + not
    ineligible + the platform actually advertises ``CHECKIN_CLAIM``. Auth may be
    expired: such an account is still "should sign" and shows up as
    not-run/failed, not as silently removed from the ratio.

    Capability, not platform membership, decides signability: MiniMax Code is a
    verified platform but deliberately has no ``CHECKIN_CLAIM`` (sign-in is
    manual there), so it must never inflate the expected denominator.
    """
    if not row["enabled"] or row["manual_only"] or not _is_real_platform(row):
        return False
    if not row["schedule_enabled"]:
        return False
    if "CHECKIN_CLAIM" not in capabilities(row["platform_id"]):
        return False
    return row["eligibility"] not in {"INELIGIBLE", "INACTIVE"}


def summary(conn: sqlite3.Connection, *, business_date: str, timezone_name: str, owner_user_id: int | None = None) -> dict[str, Any]:
    now = now_ts()
    counts_by_state = repo.job_state_counts_for_day(conn, business_date, owner_user_id=owner_user_id)
    successful = counts_by_state.get("SUCCESS", 0)
    already = counts_by_state.get("ALREADY", 0)
    need_human = counts_by_state.get("NEEDS_HUMAN", 0)
    failed = sum(counts_by_state.get(state, 0) for state in SUMMARY_FAILED_STATES)
    executed = sum(
        counts_by_state.get(state, 0)
        for state in (
            "SUCCESS",
            "ALREADY",
            "FAILED",
            "DRIFT",
            "NEEDS_HUMAN",
            "INELIGIBLE",
            "INACTIVE",
            "AUTH_REQUIRED",
        )
    )
    pending = sum(counts_by_state.get(state, 0) for state in SUMMARY_ACTIVE_STATES)
    cancelled = counts_by_state.get("CANCELLED", 0)
    expired = counts_by_state.get("EXPIRED", 0)
    total_jobs = sum(counts_by_state.values())

    # "Signed today" is per account, from each account's latest CHECKIN job of
    # that (account-local) business date, not from the job count: retries would
    # otherwise count the same account twice.
    rollup = repo.checkin_rollup_for_date(conn, business_date, owner_user_id=owner_user_id)
    checkin = {
        "expected": 0,
        "signed": 0,
        "success": 0,
        "already": 0,
        "failed": 0,
        "pending": 0,
        "ineligible": 0,
        "cancelled": 0,
        "not_run": 0,
        # Diagnostic: expected accounts that still need a login. They stay in
        # the denominator on purpose (the user still has work to do), but the
        # page can show how many of the remainder are blocked on auth.
        "need_login": 0,
        "by_state": {},
    }
    live_accounts = 0
    for row in rollup:
        if row["enabled"] and not row["manual_only"] and _is_real_platform(row):
            live_accounts += 1
        if not _is_signable(row):
            continue
        checkin["expected"] += 1
        state = row["latest_state"]
        if state:
            checkin["by_state"][state] = checkin["by_state"].get(state, 0) + 1
        if state in CHECKIN_SUCCESS_STATES:
            checkin["signed"] += 1
            checkin["success" if state == "SUCCESS" else "already"] += 1
            continue
        if row["auth_status"] != "VALID":
            checkin["need_login"] += 1
        if state in CHECKIN_FAILED_STATES:
            checkin["failed"] += 1
        elif state in CHECKIN_ACTIVE_STATES:
            checkin["pending"] += 1
        elif state in CHECKIN_CLOSED_STATES:
            checkin["cancelled" if state == "CANCELLED" else "ineligible"] += 1
        else:
            checkin["not_run"] += 1

    settled = checkin["signed"] + checkin["failed"]
    checkin["success_rate"] = _rate(checkin["signed"], settled)
    checkin["failure_rate"] = _rate(checkin["failed"], settled)

    account_counts = repo.account_counts_for_summary(conn, owner_user_id=owner_user_id)
    account_counts["live"] = live_accounts
    account_counts["scheduled"] = checkin["expected"]

    latest = repo.latest_snapshots_for_summary(conn, owner_user_id=owner_user_id)
    platform_totals: dict[tuple[str, str], dict[str, Any]] = {}
    for snapshot in latest:
        if not _is_real_platform(snapshot):
            # A legacy row from an unintegrated platform is history, not a
            # current balance the page may add up.
            continue
        # Group by (platform, unit): a platform whose adapters ever reported two
        # units must never be summed across units.
        key = (snapshot["platform_id"], snapshot["unit"])
        entry = platform_totals.setdefault(
            key,
            {
                "platform_id": snapshot["platform_id"],
                "unit": snapshot["unit"],
                "sum": Decimal("0"),
                "summed": 0,
                "observed_at": 0,
                "completeness": "EXACT",
                "accounts": 0,
                "stale_accounts": 0,
            },
        )
        observed_at = int(snapshot["observed_at"])
        entry["accounts"] += 1
        entry["observed_at"] = max(entry["observed_at"], observed_at)
        if now - observed_at > 900:
            entry["stale_accounts"] += 1
        if snapshot["remaining"] is not None and snapshot["completeness"] == "EXACT":
            entry["sum"] += Decimal(str(snapshot["remaining"]))
            entry["summed"] += 1
        else:
            entry["completeness"] = "PARTIAL"

    platform_list = []
    for entry in platform_totals.values():
        platform_list.append(
            {
                "platform_id": entry["platform_id"],
                "unit": entry["unit"],
                "remaining": money(entry["sum"]) if entry["summed"] else None,
                "observed_at": to_iso(entry["observed_at"]) if entry["observed_at"] else None,
                "completeness": entry["completeness"],
                # A total that mixes a stale snapshot is stale as a whole.
                "stale": entry["stale_accounts"] > 0,
                "accounts": entry["accounts"],
                "stale_accounts": entry["stale_accounts"],
            }
        )

    incidents: list[dict[str, Any]] = []
    for drift in repo.drift_events_for_summary(conn, limit=20, owner_user_id=owner_user_id):
        incidents.append(
            {
                "id": drift["id"],
                "kind": "DRIFT",
                "platform_id": drift["platform_id"],
                "account_id": drift["account_id"],
                "account_label": drift["account_label"],
                "summary": drift["safe_summary"],
                "created_at": to_iso(drift["created_at"]),
            }
        )
    for row in repo.open_incident_jobs_for_summary(conn, now - 7 * 86400, limit=20, owner_user_id=owner_user_id):
        kind = "AUTH_REQUIRED" if row["state"] == "AUTH_REQUIRED" else "NEEDS_HUMAN"
        incidents.append(
            {
                "id": row["id"],
                "kind": kind,
                "platform_id": row["platform_id"],
                "account_id": row["account_id"],
                "account_label": row["account_label"],
                "summary": "授权失效，需要重新授权"
                if kind == "AUTH_REQUIRED"
                else "执行结果需要人工确认",
                "created_at": to_iso(row["updated_at"]),
            }
        )
    for bucket in repo.expiring_buckets_for_summary(conn, now, now + 3 * 86400, limit=20, owner_user_id=owner_user_id):
        incidents.append(
            {
                "id": f"expiry-{bucket['id']}",
                "kind": "EXPIRY",
                "platform_id": bucket["platform_id"],
                "account_id": bucket["account_id"],
                "account_label": bucket["account_label"],
                "summary": f"额度包即将到期：{bucket['label']}",
                "created_at": to_iso(bucket["expires_at"]),
            }
        )

    return {
        "business_date": business_date,
        "timezone": timezone_name,
        # Server time of this calculation. Snapshot observed_at is when the
        # remote balance was read and must not be rendered as "now".
        "generated_at": to_iso(now),
        "accounts": account_counts,
        "counts": {
            "executed": executed,
            "success": successful,
            "already": already,
            "need_human": need_human,
            "failed": failed,
            "ineligible": counts_by_state.get("INELIGIBLE", 0),
            "inactive": counts_by_state.get("INACTIVE", 0),
            "cancelled": cancelled,
            "expired": expired,
            "pending": pending,
            # Jobs outside the contract's executed/pending sets (CANCELLED,
            # EXPIRED) are still visible, never silently dropped:
            #   total = executed + pending + cancelled + expired
            #   executed = success + already + failed + ineligible + inactive
            "total": total_jobs,
            "by_state": counts_by_state,
        },
        "checkin": checkin,
        "next_run_at": next_run_at(conn, owner_user_id=owner_user_id),
        "platform_totals": platform_list,
        "incidents": incidents,
    }


def next_run_at(conn: sqlite3.Connection, *, owner_user_id: int | None = None) -> str | None:
    from ..core.clock import next_schedule_run

    candidates: list[int] = []
    for schedule in repo.list_enabled_schedules(conn, owner_user_id=owner_user_id):
        value = next_schedule_run(
            timezone_name=schedule["timezone"],
            local_time=schedule["local_time"],
            fallback_time=schedule["fallback_time"],
            window_start=schedule["window_start"],
            window_end=schedule["window_end"],
            enabled=bool(schedule["enabled"]),
        )
        if value is not None:
            candidates.append(value)
    return to_iso(min(candidates)) if candidates else None
