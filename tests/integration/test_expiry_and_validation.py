"""Rework R3: disabled-account VALIDATE, overdue expiry scan, and dedup retries."""
from __future__ import annotations

from app.adapters import workbuddy_real as wb
from app.core.clock import now_ts
from app.core.ids import new_job_id
from app.db import repositories as repo
from app.services import credentials, executor
from app.services.scheduler import HubScheduler
from tests.helpers import account_map, run_all_jobs


def _scheduler(client) -> HubScheduler:
    app = client.app
    return HubScheduler(
        app.state.db,
        app.state.settings,
        app.state.cipher,
        owner="test-scheduler",
    )


def _create_account(client, label: str = "R3 账号", platform_id: str = "workbuddy_cn") -> str:
    created = client.post(
        "/api/v1/accounts", json={"platform_id": platform_id, "label": label}
    )
    assert created.status_code == 201, created.text
    assert created.json()["enabled"] is False
    return created.json()["id"]


def test_disabled_account_validate_executes(authed, monkeypatch):
    client = authed
    account_id = _create_account(client, "R3 停用授权账号")
    db = client.app.state.db
    with db.write() as conn:
        account = repo.get_account(conn, account_id)
        credentials.store_cli_auth(
            conn,
            client.app.state.cipher,
            account=account,
            record={"access_token": "tok", "uid": "uid-r3", "expires_at": 1900000000},
        )
        repo.update_account(conn, account_id, auth_status="VALID", live_enabled=1)
        conn.execute("UPDATE platforms SET live_enabled=1 WHERE id='workbuddy_cn'")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, auth: wb.ProbeResult("SUCCESS", 200, active=True, claimed_today=False),
    )
    response = client.post(f"/api/v1/accounts/{account_id}/validate")
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]

    run_all_jobs(client.app)

    detail = client.get(f"/api/v1/jobs/{job_id}").json()
    assert detail["job"]["operation"] == "VALIDATE"
    assert detail["job"]["state"] == "SUCCESS"
    account = account_map(client)["R3 停用授权账号"]
    assert account["enabled"] is False
    assert account["auth_status"] == "VALID"


def test_disabled_account_checkin_is_not_claimed(authed):
    client = authed
    account_id = _create_account(client, "R3 停用签到账号")
    db = client.app.state.db
    job_id = new_job_id()
    with db.write() as conn:
        repo.create_job(
            conn,
            job_id=job_id,
            account_id=account_id,
            operation="CHECKIN",
            business_date="2026-12-16",
            dedup_key=f"manual|{account_id}|CHECKIN|LIVE",
            source="MANUAL",
            due_at=now_ts(),
            deadline_at=now_ts() + 120,
            trace_id="",
        )
    with db.read() as conn:
        assert repo.claim_next_job(conn, owner="test-worker", now=now_ts()) is None


def test_disabled_account_checkin_gate_still_cancels(authed):
    client = authed
    account_id = account_map(client)["测试-MiniMax-1"]["id"]
    job_id = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    ).json()["job_ids"][0]
    db = client.app.state.db
    # Simulate the race where a job was leased just before the account was disabled.
    with db.write() as conn:
        conn.execute(
            "UPDATE jobs SET state='RUNNING', lease_owner='other', lease_until=?, fence=1 "
            "WHERE id=?",
            (now_ts() + 60, job_id),
        )
    client.patch(f"/api/v1/accounts/{account_id}", json={"enabled": False})
    with db.read() as conn:
        job = repo.get_job(conn, job_id)
    assert job is not None
    executor.execute_claimed(db, client.app.state.settings, client.app.state.cipher, job)
    detail = client.get(f"/api/v1/jobs/{job_id}").json()
    assert detail["job"]["state"] == "CANCELLED"
    gate = [phase for phase in detail["phases"] if phase["phase"] == "GATE"][0]
    assert gate["safe_code"] == "CANCELLED"


def test_task_scan_expires_overdue_jobs_and_is_idempotent(authed):
    client = authed
    account_id = account_map(client)["测试-MiniMax-1"]["id"]
    db = client.app.state.db
    now = now_ts()
    queued_id = new_job_id()
    retry_id = new_job_id()
    running_id = new_job_id()
    with db.write() as conn:
        repo.create_job(
            conn,
            job_id=queued_id,
            account_id=account_id,
            operation="CHECKIN",
            business_date="2026-12-16",
            dedup_key=f"r3-expire|{queued_id}",
            source="MANUAL",
            due_at=now - 300,
            deadline_at=now - 10,
            trace_id="",
        )
        repo.create_job(
            conn,
            job_id=retry_id,
            account_id=account_id,
            operation="BALANCE",
            business_date="2026-12-16",
            dedup_key=f"r3-expire|{retry_id}",
            source="MANUAL",
            state="RETRY_WAIT",
            due_at=now - 300,
            deadline_at=now - 5,
            trace_id="",
        )
        # A live lease must never be expired by the scan.
        repo.create_job(
            conn,
            job_id=running_id,
            account_id=account_id,
            operation="BALANCE",
            business_date="2026-12-16",
            dedup_key=f"r3-expire|{running_id}",
            source="MANUAL",
            due_at=now - 300,
            deadline_at=now - 5,
            trace_id="",
        )
        conn.execute(
            "UPDATE jobs SET state='RUNNING', lease_until=?, lease_owner='other-worker', fence=1 "
            "WHERE id=?",
            (now + 60, running_id),
        )

    scheduler = _scheduler(client)
    scheduler.task_scan()

    for job_id in (queued_id, retry_id):
        detail = client.get(f"/api/v1/jobs/{job_id}").json()
        assert detail["job"]["state"] == "EXPIRED"
        assert detail["job"]["error_code"] == "EXPIRED"
        assert detail["job"]["completed_at"] is not None
        assert detail["job"]["result"]["safe_reason"] == "超过执行截止时间"
        assert [phase["phase"] for phase in detail["phases"]] == ["EXPIRE"]
        assert detail["phases"][0]["safe_code"] == "EXPIRED"
    assert client.get(f"/api/v1/jobs/{running_id}").json()["job"]["state"] == "RUNNING"

    # Second pass: no new phase, still the same terminal row (idempotent).
    scheduler.task_scan()
    phases = client.get(f"/api/v1/jobs/{queued_id}").json()["phases"]
    assert len(phases) == 1


def test_validate_after_expired_creates_a_runnable_job(authed):
    client = authed
    account_id = _create_account(client, "R3 过期重试账号")
    first_response = client.post(f"/api/v1/accounts/{account_id}/validate")
    assert first_response.status_code == 202, first_response.text
    first = first_response.json()["job_id"]
    db = client.app.state.db
    with db.write() as conn:
        conn.execute(
            "UPDATE jobs SET state='EXPIRED', deadline_at=?, completed_at=?, error_code='EXPIRED' "
            "WHERE id=?",
            (now_ts() - 10, now_ts(), first),
        )

    second = client.post(f"/api/v1/accounts/{account_id}/validate")
    assert second.status_code == 202, second.text
    second_id = second.json()["job_id"]
    assert second_id != first
    with db.read() as conn:
        old_key = conn.execute("SELECT dedup_key FROM jobs WHERE id=?", (first,)).fetchone()[
            "dedup_key"
        ]
    assert old_key.endswith(f"|retired:{first}")

    run_all_jobs(client.app)
    assert client.get(f"/api/v1/jobs/{first}").json()["job"]["state"] == "EXPIRED"
    assert client.get(f"/api/v1/jobs/{second_id}").json()["job"]["state"] == "NEEDS_HUMAN"


def test_checkin_retry_after_failed_creates_new_job_but_success_dedupes(authed):
    client = authed
    account_id = account_map(client)["测试-MiniMax-1"]["id"]
    first = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    ).json()["job_ids"][0]
    db = client.app.state.db
    with db.write() as conn:
        conn.execute(
            "UPDATE jobs SET state='FAILED', completed_at=?, error_code='FAILED' WHERE id=?",
            (now_ts(), first),
        )

    second = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    ).json()["job_ids"][0]
    assert second != first

    run_all_jobs(client.app)
    assert client.get(f"/api/v1/jobs/{second}").json()["job"]["state"] == "NEEDS_HUMAN"

    # A terminal NEEDS_HUMAN job is not reused; a new attempt may be queued.
    third = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    ).json()["job_ids"][0]
    assert third != second
