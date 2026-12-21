"""M21d contract additions for the home overview summary.

Pins the cross-layer decisions the overview frontend now consumes:

* job counts partition exactly: total == executed + pending + cancelled, and
  total == sum(by_state); CANCELLED is visible but never counted as executed;
* accounts expose disabled = total - enabled (total already excludes archived);
* the account-level "signed today" is ``checkin.checked`` and
  ``counts.checkin_success_accounts``, never the job-row count;
* ``checkin_today`` is the same numbers under the overview's names.
"""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from app.core.clock import now_ts, today_in
from app.core.ids import new_job_id
from app.db import repositories as repo
from tests.helpers import account_map

DATE = "2026-12-17"
GLOBAL_TZ = "Asia/Shanghai"


def _summary(client, date: str | None = DATE) -> dict:
    url = "/api/v1/summary" + (f"?date={date}" if date else "")
    response = client.get(url)
    assert response.status_code == 200, response.text
    return response.json()


def _create_job(client, account_id: str, *, state: str, business_date: str = DATE) -> str:
    job_id = new_job_id()
    with client.app.state.db.write() as conn:
        repo.create_job(
            conn,
            job_id=job_id,
            account_id=account_id,
            operation="CHECKIN",
            business_date=business_date,
            dedup_key=f"{account_id}|{business_date}|CHECKIN|LIVE|test:{job_id}",
            source="MANUAL",
            state=state,
            due_at=now_ts(),
            deadline_at=now_ts() + 120,
            trace_id="trace-m21d-summary",
            completed_at=now_ts() if state not in repo.ACTIVE_JOB_STATES else None,
        )
    return job_id


def test_counts_partition_is_self_consistent(authed):
    client = authed
    account = next(iter(account_map(client).values()))
    states = (
        "SUCCESS",
        "ALREADY",
        "FAILED",
        "NEEDS_HUMAN",
        "AUTH_REQUIRED",
        "EXPIRED",
        "DRIFT",
        "INELIGIBLE",
        "INACTIVE",
        "QUEUED",
        "CANCELLED",
    )
    for state in states:
        _create_job(client, account["id"], state=state)

    counts = _summary(client)["counts"]
    assert counts["total"] == len(states)
    assert counts["total"] == sum(counts["by_state"].values())
    assert counts["total"] == (
        counts["executed"] + counts["pending"] + counts["cancelled"]
    )
    # A cancelled job is visible in by_state but was never executed.
    assert counts["cancelled"] == 1
    assert counts["by_state"]["CANCELLED"] == 1
    assert counts["pending"] == 1
    assert counts["executed"] == len(states) - 2
    # EXPIRED is a terminal state, so it belongs to executed; failed is the
    # subset that needs a retry/attention.
    assert counts["executed"] == (
        counts["success"]
        + counts["already"]
        + counts["failed"]
        + counts["expired"]
        + counts["ineligible"]
        + counts["inactive"]
    )
    assert counts["expired"] == 1
    assert counts["failed"] == 4
    assert counts["success"] == 1


def test_account_dimension_and_account_level_checkin(authed):
    client = authed
    body = _summary(client, DATE)
    accounts = body["accounts"]
    assert accounts["disabled"] == accounts["total"] - accounts["enabled"]
    assert accounts["disabled"] == 0

    checkin = body["checkin"]
    assert checkin["checked"] == checkin["signed"]
    assert checkin["checked"] <= checkin["expected"]
    assert body["counts"]["checkin_success_accounts"] == checkin["checked"]

    today = body["checkin_today"]
    assert today["eligible_accounts"] == checkin["expected"]
    assert today["checked_accounts"] == checkin["checked"]
    assert today["need_login_accounts"] == checkin["need_login"]
    assert today["unchecked_accounts"] == checkin["expected"] - checkin["checked"]


def test_rates_use_expected_as_denominator(authed):
    client = authed
    body = _summary(client, DATE)
    checkin = body["checkin"]
    # C: success_rate = checked / expected; failure = 1 - success.
    assert checkin["expected"] > 0
    assert checkin["success_rate"] == checkin["checked"] / checkin["expected"]
    assert checkin["failure_rate"] == 1 - checkin["success_rate"]

    # One account succeeds out of the whole expected set: it is a share of the
    # denominator, not 100% because only settled accounts are counted.
    account = next(
        item
        for item in account_map(client).values()
        if item["platform_id"] == "workbuddy_cn"
    )
    _create_job(client, account["id"], state="SUCCESS")
    checkin = _summary(client, DATE)["checkin"]
    assert checkin["expected"] > 1
    assert checkin["checked"] == 1
    assert checkin["success_rate"] == pytest.approx(1 / checkin["expected"])
    assert checkin["failure_rate"] == pytest.approx(1 - 1 / checkin["expected"])


def test_rates_are_null_only_when_expected_is_empty(empty_client):
    from tests.helpers import auth_headers, login

    login(empty_client)
    empty_client.headers.update(auth_headers(empty_client))
    body = _summary(empty_client, DATE)
    assert body["checkin"]["expected"] == 0
    assert body["checkin"]["checked"] == 0
    assert body["checkin"]["success_rate"] is None
    assert body["checkin"]["failure_rate"] is None


def test_scheduler_uses_global_business_date(authed):
    """E also covers scheduled jobs, not just manual CHECKIN/BALANCE.

    Time is pinned to a moment where the account's own schedule timezone is
    still on the previous local day while the global business day has already
    rolled over: 2026-12-17T20:00Z is 12-17 12:00 in Los Angeles but 12-18
    04:00 in Asia/Shanghai. The job must belong to 12-18 (global), which is
    exactly what the account timezone would get wrong.
    """
    client = authed
    account = account_map(client)["测试-WorkBuddy-1"]
    with client.app.state.db.write() as conn:
        repo.upsert_schedule(
            conn,
            account_id=account["id"],
            timezone_name="America/Los_Angeles",
            local_time="00:00",
            fallback_time="00:00",
            window_start="00:00",
            window_end="23:59",
            enabled=True,
        )
    from app.services import scheduler

    pinned = int(datetime(2026, 12, 17, 20, 0, tzinfo=timezone.utc).timestamp())
    assert datetime.fromtimestamp(pinned, ZoneInfo(GLOBAL_TZ)).date().isoformat() == "2026-12-18"
    assert datetime.fromtimestamp(pinned, ZoneInfo("America/Los_Angeles")).date().isoformat() == "2026-12-17"
    scheduler.scan_schedules(client.app.state.db, now=pinned)
    with client.app.state.db.read() as conn:
        row = conn.execute(
            "SELECT business_date FROM jobs WHERE account_id=? ORDER BY rowid DESC LIMIT 1",
            (account["id"],),
        ).fetchone()
    assert row is not None
    assert row["business_date"] == "2026-12-18"


def test_expected_includes_login_expired_accounts(authed):
    """A: an expired login stays in the denominator and shows as need_login."""
    client = authed
    target = next(
        item
        for item in account_map(client).values()
        if item["platform_id"] == "workbuddy_cn"
    )
    before = _summary(client, DATE)
    with client.app.state.db.write() as conn:
        # Seed accounts are uncredentialed; start from a valid login so the
        # transition below is exactly "VALID -> EXPIRED".
        conn.execute(
            "UPDATE accounts SET auth_status='VALID' WHERE id=?",
            (target["id"],),
        )
    valid = _summary(client, DATE)
    with client.app.state.db.write() as conn:
        conn.execute(
            "UPDATE accounts SET auth_status='EXPIRED' WHERE id=?",
            (target["id"],),
        )
    after = _summary(client, DATE)

    assert after["checkin"]["expected"] == before["checkin"]["expected"]
    assert valid["checkin"]["need_login"] == before["checkin"]["need_login"] - 1
    assert after["checkin"]["need_login"] == before["checkin"]["need_login"]
    assert after["checkin_today"]["need_login_accounts"] == after["checkin"]["need_login"]
    # Still not signed: the account is blocked on auth, not silently dropped.
    assert after["checkin"]["checked"] == before["checkin"]["checked"]


def test_disabled_schedule_leaves_denominator_but_keeps_balance(authed):
    """B: no enabled schedule means no expected sign-in, but the balance stays."""
    client = authed
    target = next(
        item
        for item in account_map(client).values()
        if item["platform_id"] == "workbuddy_cn"
    )
    with client.app.state.db.write() as conn:
        conn.execute(
            "INSERT INTO balance_snapshots"
            "(id, account_id, unit, remaining, total, observed_at, completeness, source, job_id)"
            " VALUES ('snap-b-test', ?, 'workbuddy_credits', '10', '10', ?, 'EXACT', 'LIVE', NULL)",
            (target["id"], now_ts()),
        )
    before = _summary(client, DATE)
    with client.app.state.db.write() as conn:
        conn.execute("UPDATE schedules SET enabled=0 WHERE account_id=?", (target["id"],))
    after = _summary(client, DATE)

    assert after["checkin"]["expected"] == before["checkin"]["expected"] - 1
    assert after["accounts"]["live"] == before["accounts"]["live"]
    assert after["platform_totals"] == before["platform_totals"]


def test_default_business_date_is_global_settings_timezone(authed):
    body = _summary(authed, None)
    assert body["business_date"] == today_in(GLOBAL_TZ)


def test_created_checkin_business_date_uses_global_timezone(authed):
    """E's write-side direction: the stored date, not summary, must be global."""
    client = authed
    account = account_map(client)["测试-WorkBuddy-1"]
    with client.app.state.db.write() as conn:
        repo.upsert_schedule(
            conn,
            account_id=account["id"],
            timezone_name="America/Los_Angeles",
            local_time="10:30",
            fallback_time="11:30",
            window_start="10:00",
            window_end="12:00",
            enabled=True,
        )
    response = client.post(
        "/api/v1/jobs/checkin",
        json={"account_ids": [account["id"]], "mode": "LIVE"},
    )
    assert response.status_code == 202, response.text
    job = client.get(f"/api/v1/jobs/{response.json()['job_ids'][0]}").json()["job"]
    assert job["business_date"] == today_in(GLOBAL_TZ)
