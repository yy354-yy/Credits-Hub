"""M18: real credentials always take the real path."""
from __future__ import annotations

from app.adapters import workbuddy_real as wb
from app.db import repositories as repo
from app.services import credentials
from tests.helpers import run_all_jobs

CLI_RECORD = {
    "access_token": "tok-secret-value",
    "uid": "user-123456789",
    "nickname": "测试昵称",
    "domain": "www.codebuddy.cn",
    "expires_at": 1900000000,
    "refresh_token": "rt-secret-value",
}


def _real_account(
    authed,
    label: str,
    *,
    kind: str = "CLI_AUTH",
    live: bool = True,
) -> str:
    created = authed.post(
        "/api/v1/accounts", json={"platform_id": "workbuddy_cn", "label": label}
    )
    assert created.status_code == 201, created.text
    account_id = created.json()["id"]
    db = authed.app.state.db
    cipher = authed.app.state.cipher
    with db.write() as conn:
        account = repo.get_account(conn, account_id)
        if kind == "CLI_AUTH":
            credentials.store_cli_auth(conn, cipher, account=account, record=CLI_RECORD)
        else:
            credentials.store_session(
                conn,
                cipher,
                account=account,
                session={"cookies": [{"name": "skey", "value": "cookie-secret"}],
                         "local_storage": {}},
            )
        repo.update_account(
            conn,
            account_id,
            enabled=1,
            live_enabled=1 if live else 0,
            auth_status="VALID",
        )
        conn.execute("UPDATE platforms SET live_enabled=1 WHERE id='workbuddy_cn'")
    return account_id


def _queue_checkin(authed, account_id: str):
    response = authed.post(
        "/api/v1/jobs/checkin",
        json={"account_ids": [account_id], "mode": "LIVE"},
    )
    assert response.status_code == 202, response.text
    return response.json()["job_ids"][0]


def _job(authed, job_id: str) -> dict:
    response = authed.get(f"/api/v1/jobs/{job_id}")
    assert response.status_code == 200, response.text
    return response.json()["job"]


def test_real_credential_with_switches_off_needs_human(authed):
    account_id = _real_account(authed, "M18-真实双开关关", live=False)

    job_id = _queue_checkin(authed, account_id)
    run_all_jobs(authed.app)

    job = _job(authed, job_id)
    reason = job["result"]["safe_reason"]
    assert job["state"] == "NEEDS_HUMAN"
    assert job["error_code"] == "LIVE_NOT_APPROVED"
    assert job["result"]["evidence"] == "LIVE"
    assert reason == "真实执行未开启：请在账号页打开该账号的真实执行开关"
    assert "模拟" not in reason
    assert "夹具" not in reason


def test_real_credential_checkin_runs_live_when_switches_on(authed, monkeypatch):
    account_id = _real_account(authed, "M18-真实双开关开")
    calls: list[str] = []

    def fake_probe(*args, **kwargs):
        calls.append("probe")
        return wb.ProbeResult(
            "SUCCESS",
            200,
            active=True,
            claimed_today=False,
            total_credits=2000,
        )

    def fake_claim(*args, **kwargs):
        calls.append("claim")
        return wb.ClaimResult("SUCCESS", 200, credit="100")

    monkeypatch.setattr(wb, "probe", fake_probe)
    monkeypatch.setattr(wb, "claim", fake_claim)

    job_id = _queue_checkin(authed, account_id)
    run_all_jobs(authed.app)

    job = _job(authed, job_id)
    assert job["state"] == "SUCCESS"
    assert job["result"]["evidence"] == "LIVE"
    assert calls == ["probe", "claim"]


def test_session_credential_with_switches_off_needs_human(authed):
    account_id = _real_account(authed, "M18-SESSION-双开关关", kind="SESSION_JSON", live=False)

    job_id = _queue_checkin(authed, account_id)
    run_all_jobs(authed.app)

    job = _job(authed, job_id)
    assert job["state"] == "NEEDS_HUMAN"
    assert job["error_code"] == "LIVE_NOT_APPROVED"
    assert job["result"]["evidence"] == "LIVE"
