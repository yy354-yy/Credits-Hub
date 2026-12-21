from __future__ import annotations

from app.adapters import live_dispatch, minimax_real
from app.db import repositories as repo
from app.services import credentials
from tests.helpers import account_map, run_all_jobs


def _arm_minimax(client, *, refresh_token: str | None = None):
    accounts = account_map(client)
    account_id = accounts["测试-MiniMax-1"]["id"]
    db = client.app.state.db
    with db.write() as conn:
        account = repo.get_account(conn, account_id)
        credentials.store_cli_auth(
            conn,
            client.app.state.cipher,
            account=account,
            record={
                "access_token": "mmoat_test",
                "refresh_token": refresh_token,
                "uid": "uid-minimax",
                "expires_at": 1900000000,
            },
        )
        repo.update_account(
            conn, account_id, enabled=1, live_enabled=1, auth_status="VALID"
        )
        conn.execute("UPDATE platforms SET live_enabled=1 WHERE id='minimax_cn'")
    return account_id


def test_minimax_checkin_claims_with_the_real_claim_capability(authed, monkeypatch):
    """M21h: MiniMax advertises CHECKIN_CLAIM, so the hub really claims."""
    client = authed
    account_id = _arm_minimax(client)
    monkeypatch.setattr(
        minimax_real,
        "fetch_checkin_status",
        lambda token, transport=None: None,
    )
    calls: list[dict] = []

    def fake_claim_checkin(token, transport=None):
        calls.append({"token": token})
        return {"status": "claimed", "points": 42, "streak_days": 6}

    monkeypatch.setattr(minimax_real, "claim_checkin", fake_claim_checkin)

    response = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    )
    assert response.status_code == 202, response.text
    run_all_jobs(client.app)
    job = client.get(f"/api/v1/jobs/{response.json()['job_ids'][0]}").json()["job"]
    assert job["state"] == "SUCCESS", job
    assert job["result"]["reward"]["amount"] == "42"
    assert calls == [{"token": "mmoat_test"}]
    # No credential/token leaks into the job result.
    assert "mmoat_test" not in str(job)


def test_minimax_claim_already_today_stays_already(authed, monkeypatch):
    """``claim_result == 2`` is ALREADY, never a second reward."""
    client = authed
    account_id = _arm_minimax(client)
    monkeypatch.setattr(
        minimax_real,
        "fetch_checkin_status",
        lambda token, transport=None: None,
    )
    monkeypatch.setattr(
        minimax_real,
        "claim_checkin",
        lambda token, transport=None: {"status": "already", "points": 0, "streak_days": 0},
    )

    response = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    )
    assert response.status_code == 202, response.text
    run_all_jobs(client.app)
    job = client.get(f"/api/v1/jobs/{response.json()['job_ids'][0]}").json()["job"]
    assert job["state"] == "ALREADY"
    # The claim path reports the idempotent outcome in its own words.
    assert job["result"]["safe_reason"].startswith("今天已签到")


def test_minimax_checkin_already_done_is_already_alive(authed, monkeypatch):
    client = authed
    account_id = _arm_minimax(client, refresh_token="mmort_test")
    monkeypatch.setattr(
        minimax_real,
        "fetch_checkin_status",
        lambda token, transport=None: {
            "checked": True,
            "streak_days": 5,
            "points": 20,
            "bonus_points": 5,
        },
    )

    response = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    )
    assert response.status_code == 202, response.text
    run_all_jobs(client.app)
    job = client.get(f"/api/v1/jobs/{response.json()['job_ids'][0]}").json()["job"]
    assert job["state"] == "ALREADY"
    assert job["result"]["safe_reason"] == "今天已签到"


def test_minimax_validate_refreshes_once_and_persists_rotated_token(
    authed, monkeypatch
):
    """A 401 refreshes once, the rotated refresh token is written back at once."""
    client = authed
    account_id = _arm_minimax(client, refresh_token="mmort_old")
    calls = {"probe": 0, "refresh": 0}

    def fake_probe(platform_id, auth, transport=None, *, now=None):
        calls["probe"] += 1
        if auth.get("access_token") == "mmoat_new":
            return minimax_real.Probe(
                "SUCCESS", 200, eligibility="ELIGIBLE", active=True, claimed_today=True
            )
        return minimax_real.Probe("AUTH_REQUIRED", 401, "登录态已失效")

    def fake_refresh(platform_id, auth, transport=None):
        calls["refresh"] += 1
        return {
            "access_token": "mmoat_new",
            "refresh_token": "mmort_new",
            "expires_at": 1900003600,
        }

    monkeypatch.setattr(live_dispatch, "probe", fake_probe)
    monkeypatch.setattr(live_dispatch, "refresh", fake_refresh)

    response = client.post(f"/api/v1/accounts/{account_id}/validate")
    assert response.status_code == 202, response.text
    run_all_jobs(client.app)
    job = client.get(f"/api/v1/jobs/{response.json()['job_id']}").json()["job"]
    assert job["state"] == "SUCCESS", job
    assert calls == {"probe": 2, "refresh": 1}

    db = client.app.state.db
    with db.read() as conn:
        account = repo.get_account(conn, account_id)
        record = credentials.load_cli_auth(conn, client.app.state.cipher, account)
    assert record["access_token"] == "mmoat_new"
    assert record["refresh_token"] == "mmort_new"
    assert "mmort_new" not in str(job)
