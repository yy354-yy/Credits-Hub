from __future__ import annotations

import threading
import time

from app.db import repositories as repo
from app.services import scheduler as scheduler_mod
from tests.helpers import account_map


def _wait_started(db, job_id: str, timeout: float) -> tuple[str, float]:
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        with db.read() as conn:
            job = repo.get_job(conn, job_id)
        if job is not None and job["state"] != "QUEUED":
            return job["state"], time.monotonic() - started
        time.sleep(0.005)
    with db.read() as conn:
        job = repo.get_job(conn, job_id)
    return (job["state"] if job else "MISSING"), time.monotonic() - started


def test_manual_job_runs_on_wake_without_scan(authed, monkeypatch):
    client = authed
    db = client.app.state.db
    hub = scheduler_mod.HubScheduler(
        db,
        client.app.state.settings,
        client.app.state.cipher,
        owner="test-m19-wake",
    )
    monkeypatch.setattr(scheduler_mod, "_ACTIVE", hub)
    wake_thread = threading.Thread(target=hub._wake_loop, name="test-m19-wake", daemon=True)
    wake_thread.start()
    try:
        account_id = account_map(client)["测试-MiniMax-1"]["id"]
        response = client.post(
            "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
        )
        assert response.status_code == 202, response.text
        job_id = response.json()["job_ids"][0]
        state, elapsed = _wait_started(db, job_id, timeout=1.0)
        print(f"202->{state} wake_dispatch_seconds={elapsed:.4f}")
        assert state in {"RUNNING", "NEEDS_HUMAN"}, state
        assert elapsed < 1.0, f"took {elapsed:.3f}s"
    finally:
        hub.stopping.set()
        hub._wake.set()
        wake_thread.join(timeout=2.0)
        hub._pool.shutdown(wait=True)


def test_validate_job_runs_on_wake_without_scan(authed, monkeypatch):
    client = authed
    db = client.app.state.db
    hub = scheduler_mod.HubScheduler(
        db,
        client.app.state.settings,
        client.app.state.cipher,
        owner="test-m19-validate",
    )
    monkeypatch.setattr(scheduler_mod, "_ACTIVE", hub)
    wake_thread = threading.Thread(target=hub._wake_loop, name="test-m19-validate", daemon=True)
    wake_thread.start()
    try:
        account_id = account_map(client)["测试-MiniMax-1"]["id"]
        response = client.post(f"/api/v1/accounts/{account_id}/validate")
        assert response.status_code == 202, response.text
        job_id = response.json()["job_id"]
        state, elapsed = _wait_started(db, job_id, timeout=1.0)
        assert state in {"RUNNING", "NEEDS_HUMAN"}, state
        assert elapsed < 1.0, f"took {elapsed:.3f}s"
    finally:
        hub.stopping.set()
        hub._wake.set()
        wake_thread.join(timeout=2.0)
        hub._pool.shutdown(wait=True)


def test_fallback_scan_still_drains_without_wake(authed):
    client = authed
    db = client.app.state.db
    account_id = account_map(client)["测试-MiniMax-1"]["id"]
    job_id = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    ).json()["job_ids"][0]

    hub = scheduler_mod.HubScheduler(
        db,
        client.app.state.settings,
        client.app.state.cipher,
        owner="test-m19-scan",
    )
    try:
        hub.task_scan(block=True)
        with db.read() as conn:
            job = repo.get_job(conn, job_id)
        assert job is not None
        assert job["state"] == "NEEDS_HUMAN"
    finally:
        hub.shutdown(wait_seconds=5)


def test_all_manual_job_endpoints_wake_executor(authed, monkeypatch):
    import app.api.accounts as accounts_api
    import app.api.jobs as jobs_api

    calls: list[str] = []
    monkeypatch.setattr(jobs_api, "wake_executor", lambda: calls.append("jobs"))
    monkeypatch.setattr(accounts_api, "wake_executor", lambda: calls.append("accounts"))

    client = authed
    accounts = account_map(client)
    workbuddy = accounts["测试-WorkBuddy-1"]["id"]
    minimax = accounts["测试-MiniMax-1"]["id"]

    assert client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [workbuddy], "mode": "LIVE"}
    ).status_code == 202
    assert client.post(
        "/api/v1/jobs/balance", json={"account_ids": [workbuddy], "mode": "LIVE"}
    ).status_code == 202
    assert client.post(f"/api/v1/accounts/{minimax}/validate").status_code == 202

    assert calls == ["jobs", "jobs", "accounts"]
