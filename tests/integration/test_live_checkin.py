"""M10-B integration: LIVE check-in behind the double switch, no real network."""
from __future__ import annotations

from app.adapters import workbuddy_real as wb
from app.db import repositories as repo
from app.services import credentials
from tests.helpers import run_all_jobs

AUTH_RECORD = {
    "access_token": "tok-secret-value",
    "uid": "user-123456789",
    "nickname": "测试昵称",
    "domain": "tencent.com",
    "expires_at": 1900000000,
}


def _make_account(authed, label: str, *, live: bool = True, platform_live: bool = True) -> str:
    created = authed.post(
        "/api/v1/accounts", json={"platform_id": "workbuddy_cn", "label": label}
    )
    assert created.status_code == 201, created.text
    account_id = created.json()["id"]
    db = authed.app.state.db
    cipher = authed.app.state.cipher
    with db.write() as conn:
        account = repo.get_account(conn, account_id)
        credentials.store_cli_auth(conn, cipher, account=account, record=AUTH_RECORD)
        repo.update_account(
            conn,
            account_id,
            enabled=1,
            live_enabled=1 if live else 0,
            auth_status="VALID",
        )
        conn.execute(
            "UPDATE platforms SET live_enabled=? WHERE id='workbuddy_cn'",
            (1 if platform_live else 0,),
        )
    return account_id


def _queue_live(authed, account_id: str) -> str:
    response = authed.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    )
    assert response.status_code == 202, response.text
    return response.json()["job_ids"][0]


def _job(authed, job_id: str) -> dict:
    return authed.get(f"/api/v1/jobs/{job_id}").json()["job"]


def _status(authed, account_id: str) -> dict:
    return authed.get(f"/api/v1/accounts/{account_id}/authorization/status").json()


def test_live_requires_both_switches(authed):
    for label, live, platform_live, expected in (
        ("LIVE-关-账号", False, True, "账号页打开该账号的真实执行开关"),
        ("LIVE-关-平台", True, False, "该平台尚未获得真实写入许可"),
    ):
        account_id = _make_account(authed, label, live=live, platform_live=platform_live)
        job_id = _queue_live(authed, account_id)
        run_all_jobs(authed.app)
        job = _job(authed, job_id)
        assert job["state"] == "NEEDS_HUMAN"
        assert job["error_code"] == "LIVE_NOT_APPROVED"
        reason = job["result"]["safe_reason"]
        assert reason.startswith("真实执行未开启"), reason
        # The message names the switch that is really off instead of both.
        assert expected in reason, reason


def test_already_checked_in(authed, monkeypatch):
    account_id = _make_account(authed, "LIVE-已签")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, auth: wb.ProbeResult(
            "SUCCESS", 200, None, 0, eligibility="ELIGIBLE", claimed_today=True, active=True,
            total_credits=200,
        ),
    )
    job_id = _queue_live(authed, account_id)
    run_all_jobs(authed.app)
    job = _job(authed, job_id)
    assert job["state"] == "ALREADY"
    assert job["result"]["reward"] == {"amount": "0", "unit": "workbuddy_credits"}
    assert job["result"]["live"] is True
    assert authed.get(f"/api/v1/balances?account_id={account_id}").json()["items"] == []


def test_success_credit_is_reward_not_balance(authed, monkeypatch):
    account_id = _make_account(authed, "LIVE-成功")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, auth: wb.ProbeResult(
            "SUCCESS", 200, None, 0, eligibility="ELIGIBLE", claimed_today=False, active=True,
            total_credits=200,
        ),
    )
    monkeypatch.setattr(
        wb,
        "claim",
        lambda platform_id, auth: wb.ClaimResult("SUCCESS", 200, None, 0, "100"),
    )
    job_id = _queue_live(authed, account_id)
    run_all_jobs(authed.app)
    job = _job(authed, job_id)
    assert job["state"] == "SUCCESS"
    assert job["result"]["reward"] == {"amount": "100", "unit": "workbuddy_credits"}
    assert job["result"]["balance"] is None
    assert authed.get(f"/api/v1/balances?account_id={account_id}").json()["items"] == []
    with authed.app.state.db.read() as conn:
        assert repo.count_rewards(conn, account_id, job["business_date"]) == 1


def test_inactive_activity(authed, monkeypatch):
    account_id = _make_account(authed, "LIVE-未开放")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, auth: wb.ProbeResult(
            "SUCCESS", 200, None, 0, eligibility="INACTIVE", claimed_today=False, active=False
        ),
    )
    job_id = _queue_live(authed, account_id)
    run_all_jobs(authed.app)
    assert _job(authed, job_id)["state"] == "INACTIVE"


def test_claim_401_marks_auth_required(authed, monkeypatch):
    account_id = _make_account(authed, "LIVE-401")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, auth: wb.ProbeResult(
            "SUCCESS", 200, None, 0, eligibility="ELIGIBLE", claimed_today=False, active=True
        ),
    )
    monkeypatch.setattr(
        wb, "claim", lambda platform_id, auth: wb.ClaimResult("AUTH_REQUIRED", 401, "认证被拒绝")
    )
    job_id = _queue_live(authed, account_id)
    run_all_jobs(authed.app)
    assert _job(authed, job_id)["state"] == "AUTH_REQUIRED"
    assert _status(authed, account_id)["auth_status"] == "EXPIRED"


def test_claim_403_needs_human(authed, monkeypatch):
    account_id = _make_account(authed, "LIVE-403")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, auth: wb.ProbeResult(
            "SUCCESS", 200, None, 0, eligibility="ELIGIBLE", claimed_today=False, active=True
        ),
    )
    monkeypatch.setattr(
        wb, "claim", lambda platform_id, auth: wb.ClaimResult("NEEDS_HUMAN", 403, "权限或活动限制")
    )
    job_id = _queue_live(authed, account_id)
    run_all_jobs(authed.app)
    assert _job(authed, job_id)["state"] == "NEEDS_HUMAN"


def test_claim_429_requeries_and_finds_already(authed, monkeypatch):
    account_id = _make_account(authed, "LIVE-429")
    calls = {"probe": 0}

    def fake_probe(platform_id, auth):
        calls["probe"] += 1
        return wb.ProbeResult(
            "SUCCESS",
            200,
            None,
            0,
            eligibility="ELIGIBLE",
            claimed_today=calls["probe"] > 1,
            active=True,
        )

    monkeypatch.setattr(wb, "probe", fake_probe)
    monkeypatch.setattr(
        wb,
        "claim",
        lambda platform_id, auth: wb.ClaimResult("RETRY_WAIT", 429, "请求处理中", 60, processing=True),
    )
    job_id = _queue_live(authed, account_id)
    run_all_jobs(authed.app)
    job = _job(authed, job_id)
    assert job["state"] == "ALREADY"
    assert calls["probe"] == 2


def test_claim_5xx_is_bounded_retry(authed, monkeypatch):
    account_id = _make_account(authed, "LIVE-5xx")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, auth: wb.ProbeResult(
            "SUCCESS", 200, None, 0, eligibility="ELIGIBLE", claimed_today=False, active=True
        ),
    )
    monkeypatch.setattr(
        wb, "claim", lambda platform_id, auth: wb.ClaimResult("RETRY_WAIT", 500, "上游返回 HTTP 500", 30)
    )
    job_id = _queue_live(authed, account_id)
    run_all_jobs(authed.app)
    job = _job(authed, job_id)
    assert job["state"] == "RETRY_WAIT"
    assert job["result"]["safe_reason"] == "上游返回 HTTP 500"
