from __future__ import annotations

import threading

from app.adapters import workbuddy_real as wb
from app.core.clock import now_ts
from app.core.ids import new_job_id
from app.db import repositories as repo
from app.services import credentials, executor, reconcile
from tests.helpers import account_map, run_all_jobs


def _real_workbuddy(authed, label: str) -> str:
    created = authed.post(
        "/api/v1/accounts", json={"platform_id": "workbuddy_cn", "label": label}
    )
    account_id = created.json()["id"]
    db = authed.app.state.db
    with db.write() as conn:
        account = repo.get_account(conn, account_id)
        credentials.store_cli_auth(
            conn,
            authed.app.state.cipher,
            account=account,
            record={"access_token": "tok", "uid": "uid-recovery", "expires_at": 1900000000},
        )
        repo.update_account(conn, account_id, enabled=1, live_enabled=1, auth_status="VALID")
        conn.execute("UPDATE platforms SET live_enabled=1 WHERE id='workbuddy_cn'")
    return account_id


def test_lease_fence_and_per_account_mutex(authed):
    client = authed
    accounts = account_map(client)
    account_id = accounts["测试-MiniMax-1"]["id"]
    checkin_id = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    ).json()["job_ids"][0]

    db = client.app.state.db
    with db.write() as conn:
        balance_job_id = new_job_id()
        repo.create_job(
            conn,
            job_id=balance_job_id,
            account_id=account_id,
            operation="BALANCE",
            business_date="2026-12-16",
            dedup_key=f"manual|{account_id}|BALANCE|LIVE",
            source="MANUAL",
            due_at=now_ts(),
            deadline_at=now_ts() + 120,
            trace_id="",
        )
    with db.read() as conn:
        first = repo.claim_next_job(conn, owner="test-worker", now=now_ts())
        second = repo.claim_next_job(conn, owner="test-worker", now=now_ts())
    assert first is not None
    assert second is None
    assert first["state"] == "RUNNING"
    assert first["fence"] == 1
    assert first["id"] in {checkin_id, balance_job_id}
    with db.write() as conn:
        assert repo.update_job(conn, first["id"], 0, state="FAILED") is False


def test_stopping_event_prevents_new_claims(authed):
    client = authed
    account_id = account_map(client)["测试-MiniMax-1"]["id"]
    job_id = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    ).json()["job_ids"][0]
    stopping = threading.Event()
    stopping.set()
    assert executor.process_one(
        client.app.state.db,
        client.app.state.settings,
        client.app.state.cipher,
        stopping=stopping,
    ) is None
    assert client.get(f"/api/v1/jobs/{job_id}").json()["job"]["state"] == "QUEUED"


def test_recovery_before_intent_requeues_then_needs_human(authed):
    client = authed
    account_id = account_map(client)["测试-MiniMax-1"]["id"]
    job_id = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    ).json()["job_ids"][0]
    db = client.app.state.db
    with db.write() as conn:
        conn.execute(
            "UPDATE jobs SET state='RUNNING', lease_until=?, attempts=1, fence=1 WHERE id=?",
            (now_ts() - 5, job_id),
        )
        recovered = repo.reset_stale_leases(conn, now_ts())
    assert job_id in recovered
    assert client.get(f"/api/v1/jobs/{job_id}").json()["job"]["state"] == "QUEUED"
    run_all_jobs(client.app)
    assert client.get(f"/api/v1/jobs/{job_id}").json()["job"]["state"] == "NEEDS_HUMAN"


def test_recovery_after_sent_unknown_only_reconciles(authed):
    client = authed
    account_id = _real_workbuddy(authed, "恢复-真实账号")
    job_id = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    ).json()["job_ids"][0]
    db = client.app.state.db
    with db.write() as conn:
        conn.execute(
            "UPDATE jobs SET state='RUNNING', lease_until=?, attempts=1, fence=1 WHERE id=?",
            (now_ts() - 5, job_id),
        )
        repo.create_intent(
            conn,
            job_id=job_id,
            step="CLAIM",
            idempotency_key=f"{job_id}:CLAIM",
            remote_activity_id="act-real-workbuddy",
        )
        intent_id = conn.execute(
            "SELECT id FROM claim_intents WHERE job_id=?", (job_id,)
        ).fetchone()["id"]
        repo.set_intent_state(conn, intent_id, "SENT_UNKNOWN")
        repo.reset_stale_leases(conn, now_ts())

    assert client.get(f"/api/v1/jobs/{job_id}").json()["job"]["state"] == "RECONCILE"
    processed = reconcile.process_reconcile_jobs(
        db, client.app.state.settings, client.app.state.cipher
    )
    assert processed == 1
    detail = client.get(f"/api/v1/jobs/{job_id}").json()
    assert detail["job"]["state"] == "NEEDS_HUMAN"
    phases = [phase["phase"] for phase in detail["phases"]]
    assert phases == ["RECONCILE"]
    assert "SEND" not in phases

    with db.read() as conn:
        intent = conn.execute("SELECT * FROM claim_intents WHERE job_id=?", (job_id,)).fetchone()
        assert intent["state"] == "SENT_UNKNOWN"
        assert (
            conn.execute("SELECT COUNT(*) FROM claim_intents WHERE job_id=?", (job_id,)).fetchone()[0]
            == 1
        )


def test_real_checkin_creates_one_intent(authed, monkeypatch):
    account_id = _real_workbuddy(authed, "恢复-正常账号")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, auth: wb.ProbeResult(
            "SUCCESS", 200, active=True, claimed_today=False, total_credits=200
        ),
    )
    monkeypatch.setattr(
        wb, "claim", lambda platform_id, auth: wb.ClaimResult("SUCCESS", 200, credit="100")
    )
    job_id = authed.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    ).json()["job_ids"][0]
    run_all_jobs(authed.app)
    with authed.app.state.db.read() as conn:
        intents = conn.execute(
            "SELECT * FROM claim_intents WHERE job_id=?", (job_id,)
        ).fetchall()
    assert len(intents) == 1
    assert intents[0]["state"] == "CONFIRMED"
