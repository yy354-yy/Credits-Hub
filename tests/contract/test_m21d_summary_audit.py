"""M21d: locked semantics for the home overview aggregates.

These tests pin the definitions the page depends on:

* "signed today" is one account, decided by its latest CHECKIN job of that
  account-local business date (not the number of job rows);
* the denominator ("expected") is enabled + non-manual + integrated platform +
  an enabled schedule + not INELIGIBLE/INACTIVE;
* archived and disabled accounts never enter the current numbers;
* balance totals are grouped per (platform, unit), only from integrated
  platforms, stale snapshots are included but flagged, never presented as fresh;
* job counts keep the contract's job-level meaning and expose what was dropped.
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from app.adapters.base import Balance
from app.adapters.manifest import PLATFORM_BY_ID, REAL_PLATFORM_IDS
from app.core.clock import now_ts, today_in
from app.core.ids import new_job_id
from app.db import repositories as repo
from app.services import balances
from tests.helpers import account_map, run_all_jobs

DATE = "2026-12-17"
OTHER_DATE = "2026-12-18"


def _summary(client, date: str | None = None) -> dict:
    url = "/api/v1/summary" + (f"?date={date}" if date else "")
    response = client.get(url)
    assert response.status_code == 200, response.text
    return response.json()


def _create_job(
    client,
    account_id: str,
    *,
    state: str,
    business_date: str = DATE,
    operation: str = "CHECKIN",
) -> str:
    job_id = new_job_id()
    with client.app.state.db.write() as conn:
        repo.create_job(
            conn,
            job_id=job_id,
            account_id=account_id,
            operation=operation,
            business_date=business_date,
            dedup_key=f"{account_id}|{business_date}|{operation}|LIVE|test:{job_id}",
            source="MANUAL",
            state=state,
            due_at=now_ts(),
            deadline_at=now_ts() + 120,
            trace_id="trace-m21d-test",
            completed_at=now_ts() if state not in repo.ACTIVE_JOB_STATES else None,
        )
    return job_id


def _snapshot(
    client,
    account_id: str,
    remaining: str,
    *,
    unit: str = "workbuddy_credits",
    completeness: str = "EXACT",
    observed_at: int | None = None,
) -> None:
    with client.app.state.db.write() as conn:
        account = repo.get_account(conn, account_id)
        balances.record_balance(
            conn,
            account=account,
            balance=Balance(
                unit=unit,
                remaining=Decimal(remaining),
                observed_at=observed_at or now_ts(),
                completeness=completeness,
            ),
            job_id=None,
        )


def _workbuddy_accounts(accounts: dict[str, dict]) -> list[dict]:
    return [item for item in accounts.values() if item["platform_id"] == "workbuddy_cn"]


def _expected_accounts(accounts: dict[str, dict]) -> list[dict]:
    """Seeded accounts on platforms that advertise CHECKIN_CLAIM.

    A platform can be integrated for credential validation only (MiniMax is
    VALIDATE-only after the policy change); such an account is not expected to
    sign in, so the denominator must not include it.
    """
    return [
        item
        for item in accounts.values()
        if item["platform_id"] in REAL_PLATFORM_IDS
        and "CHECKIN_CLAIM" in PLATFORM_BY_ID[item["platform_id"]]["capabilities"]
    ]


def test_account_counts_and_checkin_denominator(authed):
    client = authed
    accounts = account_map(client)
    expected = len(_expected_accounts(accounts))
    response = client.post(
        "/api/v1/jobs/checkin",
        json={"account_ids": [item["id"] for item in _expected_accounts(accounts)], "mode": "LIVE"},
    )
    assert response.status_code == 202, response.text
    run_all_jobs(client.app)
    business_date = client.get(f"/api/v1/jobs/{response.json()['job_ids'][0]}").json()[
        "job"
    ]["business_date"]

    body = _summary(client, business_date)
    # 10 seeded accounts. ``live`` counts every enabled account on a verified
    # platform (8); ``scheduled`` is the signable subset (6): MiniMax Code has
    # no CHECKIN_CLAIM, so its two accounts never inflate the denominator.
    live_count = len(
        [item for item in accounts.values() if item["platform_id"] in REAL_PLATFORM_IDS]
    )
    assert body["accounts"] == {
        "total": 10,
        "enabled": 10,
        "disabled": 0,
        "archived": 0,
        "all": 10,
        "live": live_count,
        "scheduled": expected,
    }
    assert body["checkin"]["expected"] == expected
    assert body["checkin"]["failed"] == expected
    assert body["checkin"]["signed"] == 0
    assert body["checkin"]["need_login"] == expected
    assert body["checkin"]["success_rate"] == 0.0
    assert body["checkin"]["failure_rate"] == 1.0
    assert body["counts"]["success"] == 0
    assert body["counts"]["pending"] == 0
    assert body["counts"]["executed"] == expected
    assert body["counts"]["total"] == expected
    assert body["generated_at"].endswith("Z")

    # Archiving one workbuddy account shrinks the denominator and the job counts.
    archived = _workbuddy_accounts(accounts)[0]
    assert client.delete(f"/api/v1/accounts/{archived['id']}").status_code == 204
    body = _summary(client, business_date)
    assert body["accounts"] == {
        "total": 9,
        "enabled": 9,
        "disabled": 0,
        "archived": 1,
        "all": 10,
        "live": live_count - 1,
        "scheduled": expected - 1,
    }
    assert body["checkin"]["expected"] == expected - 1
    assert body["checkin"]["failed"] == expected - 1
    assert body["counts"]["total"] == expected - 1


def test_checkin_uses_latest_job_per_account_not_job_count(authed):
    client = authed
    accounts = account_map(client)
    first, second = _workbuddy_accounts(accounts)
    # A failed attempt followed by a successful retry is ONE signed account.
    _create_job(client, first["id"], state="FAILED")
    _create_job(client, first["id"], state="SUCCESS")
    # ALREADY is a successful outcome for "signed today".
    _create_job(client, second["id"], state="ALREADY")

    body = _summary(client, DATE)
    expected = len(_expected_accounts(accounts))
    assert body["checkin"]["expected"] == expected
    assert body["checkin"]["signed"] == 2
    assert body["checkin"]["success"] == 1
    assert body["checkin"]["already"] == 1
    assert body["checkin"]["failed"] == 0
    # C: rate is over the whole expected set, not only settled accounts.
    assert body["checkin"]["success_rate"] == 2 / expected
    assert body["checkin"]["failure_rate"] == 1 - 2 / expected
    # counts keep contract job-level semantics: the failed retry is still a job.
    assert body["counts"]["success"] == 1
    assert body["counts"]["already"] == 1
    assert body["counts"]["failed"] == 1
    assert body["counts"]["total"] == 3


def test_rates_are_zero_and_one_when_nothing_ran(authed):
    body = _summary(authed, "2020-01-01")
    assert body["checkin"]["expected"] == len(
        _expected_accounts(account_map(authed))
    )
    assert body["checkin"]["signed"] == 0
    assert body["checkin"]["failed"] == 0
    # C: with a non-empty denominator and nothing checked, failure = 100%.
    assert body["checkin"]["success_rate"] == 0.0
    assert body["checkin"]["failure_rate"] == 1.0


def test_job_counts_are_self_consistent(authed):
    client = authed
    first = _workbuddy_accounts(account_map(client))[0]
    for state in ("SUCCESS", "ALREADY", "FAILED", "NEEDS_HUMAN", "EXPIRED", "CANCELLED", "QUEUED"):
        _create_job(client, first["id"], state=state)

    counts = _summary(client, DATE)["counts"]
    assert counts["by_state"] == {
        "SUCCESS": 1,
        "ALREADY": 1,
        "FAILED": 1,
        "NEEDS_HUMAN": 1,
        "EXPIRED": 1,
        "CANCELLED": 1,
        "QUEUED": 1,
    }
    assert counts["total"] == sum(counts["by_state"].values()) == 7
    # EXPIRED is a terminal state, so it is part of executed (coordinator A).
    assert counts["executed"] == 5
    assert counts["pending"] == 1
    assert counts["cancelled"] == 1
    assert counts["expired"] == 1
    # The two identities the page can rely on.
    assert counts["total"] == counts["executed"] + counts["pending"] + counts["cancelled"]
    assert counts["executed"] == (
        counts["success"]
        + counts["already"]
        + counts["failed"]
        + counts["expired"]
        + counts["ineligible"]
        + counts["inactive"]
    )


def test_platform_totals_scope_units_and_staleness(authed):
    client = authed
    accounts = account_map(client)
    first, second = _workbuddy_accounts(accounts)
    _snapshot(client, first["id"], "100")
    # A different unit on the same platform must be a separate total.
    _snapshot(client, second["id"], "7", unit="other_credits")
    # A non-integrated platform never contributes a real balance.
    _snapshot(client, accounts["测试-Lobster-1"]["id"], "999")
    # An archived account's snapshot is history, not a current balance.
    archived_balance = client.post(
        "/api/v1/accounts", json={"platform_id": "workbuddy_cn", "label": "归档余额"}
    ).json()
    _snapshot(client, archived_balance["id"], "5000")
    assert client.delete(f"/api/v1/accounts/{archived_balance['id']}").status_code == 204

    body = _summary(client, DATE)
    entries = {(item["platform_id"], item["unit"]): item for item in body["platform_totals"]}
    assert set(entries) == {
        ("workbuddy_cn", "workbuddy_credits"),
        ("workbuddy_cn", "other_credits"),
    }
    assert entries[("workbuddy_cn", "workbuddy_credits")]["remaining"] == "100"
    assert entries[("workbuddy_cn", "other_credits")]["remaining"] == "7"
    assert all(item["stale"] is False for item in entries.values())

    # Disabled account drops out; a stale latest snapshot stays visible but flagged.
    assert client.patch(f"/api/v1/accounts/{second['id']}", json={"enabled": False}).status_code == 200
    with client.app.state.db.write() as conn:
        conn.execute(
            "UPDATE balance_snapshots SET remaining='120', observed_at=? "
            "WHERE account_id=? AND source='LIVE'",
            (now_ts() - 1000, first["id"]),
        )
    body = _summary(client, DATE)
    assert len(body["platform_totals"]) == 1
    total = body["platform_totals"][0]
    assert total["platform_id"] == "workbuddy_cn"
    assert total["unit"] == "workbuddy_credits"
    assert total["remaining"] == "120"
    assert total["stale"] is True
    assert total["stale_accounts"] == 1
    assert total["accounts"] == 1


def test_incidents_ignore_resolved_and_archived_accounts(authed):
    client = authed
    accounts = account_map(client)
    first, second = _workbuddy_accounts(accounts)
    # Resolved: an AUTH_REQUIRED job followed by a successful one.
    _create_job(client, first["id"], state="AUTH_REQUIRED", operation="VALIDATE")
    _create_job(client, first["id"], state="SUCCESS", operation="VALIDATE")

    archived = client.post(
        "/api/v1/accounts", json={"platform_id": "workbuddy_cn", "label": "临时归档"}
    ).json()
    _create_job(client, archived["id"], state="NEEDS_HUMAN", operation="VALIDATE")
    with client.app.state.db.write() as conn:
        repo.add_drift_event(
            conn,
            drift_id="drift-" + uuid.uuid4().hex,
            account_id=archived["id"],
            job_id=None,
            contract_version="internal-v1",
            fingerprint=uuid.uuid4().hex,
            safe_summary="archived drift",
        )
    assert client.delete(f"/api/v1/accounts/{archived['id']}").status_code == 204

    with client.app.state.db.write() as conn:
        repo.add_drift_event(
            conn,
            drift_id="drift-" + uuid.uuid4().hex,
            account_id=second["id"],
            job_id=None,
            contract_version="internal-v1",
            fingerprint=uuid.uuid4().hex,
            safe_summary="current drift",
        )

    body = _summary(client, DATE)
    relevant = [item for item in body["incidents"] if item["kind"] != "EXPIRY"]
    assert all(item["account_id"] != first["id"] for item in relevant)
    assert all(item["account_id"] != archived["id"] for item in relevant)
    assert any(
        item["kind"] == "DRIFT" and item["account_id"] == second["id"] for item in relevant
    )


def test_summary_business_date_uses_account_local_label(authed):
    client = authed
    first, second = _workbuddy_accounts(account_map(client))
    _create_job(client, first["id"], state="SUCCESS", business_date=DATE)
    _create_job(client, second["id"], state="FAILED", business_date=OTHER_DATE)

    first_day = _summary(client, DATE)
    second_day = _summary(client, OTHER_DATE)
    assert first_day["business_date"] == DATE
    assert first_day["checkin"]["signed"] == 1
    assert first_day["checkin"]["failed"] == 0
    assert first_day["counts"]["total"] == 1
    assert second_day["business_date"] == OTHER_DATE
    assert second_day["checkin"]["signed"] == 0
    assert second_day["checkin"]["failed"] == 1
    assert second_day["counts"]["total"] == 1


def test_jobs_list_total_matches_filters_and_pages(authed):
    client = authed
    first = _workbuddy_accounts(account_map(client))[0]
    for state in ("SUCCESS", "SUCCESS", "SUCCESS", "FAILED", "FAILED"):
        _create_job(client, first["id"], state=state)

    first_page = client.get(f"/api/v1/jobs?date={DATE}&state=SUCCESS&limit=2")
    assert first_page.status_code == 200
    page = first_page.json()
    assert page["total"] == 3
    assert len(page["items"]) == 2
    assert page["next_cursor"] is not None

    seen = {item["id"] for item in page["items"]}
    second_page = client.get(
        f"/api/v1/jobs?date={DATE}&state=SUCCESS&limit=2&cursor={page['next_cursor']}"
    ).json()
    assert second_page["total"] == 3
    assert len(second_page["items"]) == 1
    assert second_page["next_cursor"] is None
    assert seen.isdisjoint({item["id"] for item in second_page["items"]})

    all_states = client.get(f"/api/v1/jobs?date={DATE}&limit=100").json()
    assert all_states["total"] == 5
    assert len(all_states["items"]) == 5

    assert client.get("/api/v1/jobs?date=2026-13-01").status_code == 422
    assert client.get("/api/v1/jobs?date=not-a-date").status_code == 422


def test_summary_default_date_is_global_timezone_today(authed):
    body = _summary(authed)
    assert body["business_date"] == today_in("Asia/Shanghai")
    assert body["timezone"] == "Asia/Shanghai"
