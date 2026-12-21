"""M10 integration: a queued SESSION_JSON probe updates job and account state.

The network call is always monkeypatched; no socket is opened.
"""
from __future__ import annotations

from app.adapters import workbuddy_real as wb
from tests.helpers import run_all_jobs

SESSION = {
    "cookies": [{"name": "skey", "value": "cookie-secret-value"}],
    "local_storage": {},
}


def _prepare(authed, label: str) -> tuple[str, str]:
    created = authed.post(
        "/api/v1/accounts", json={"platform_id": "workbuddy_cn", "label": label}
    )
    assert created.status_code == 201, created.text
    account_id = created.json()["id"]
    submitted = authed.post(
        f"/api/v1/accounts/{account_id}/authorization/session",
        json={"session": SESSION, "source": "BROWSER_HELPER"},
    )
    assert submitted.status_code == 202, submitted.text
    # M17: real execution needs the platform switch on; the owner's live
    # instance has workbuddy_cn enabled. The account switch is set by the
    # authorization/session handler when it stores a real login state.
    with authed.app.state.db.write() as conn:
        conn.execute("UPDATE platforms SET live_enabled=1 WHERE id='workbuddy_cn'")
    return account_id, submitted.json()["validate_job_id"]


def _status(authed, account_id: str) -> dict:
    response = authed.get(f"/api/v1/accounts/{account_id}/authorization/status")
    assert response.status_code == 200
    return response.json()


def test_successful_probe_marks_account_valid(authed, monkeypatch):
    account_id, job_id = _prepare(authed, "探测-成功账号")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, session: wb.ProbeResult(
            "SUCCESS", 200, None, 0, eligibility="ELIGIBLE", claimed_today=False
        ),
    )
    run_all_jobs(authed.app)

    job = authed.get(f"/api/v1/jobs/{job_id}").json()["job"]
    assert job["state"] == "SUCCESS"
    assert job["mode"] == "LIVE"
    assert job["result"]["evidence"] == "LIVE_PROBE"
    assert job["result"]["live"] is True

    payload = _status(authed, account_id)
    assert payload["auth_status"] == "VALID"
    assert payload["last_probe_at"] is not None
    assert payload["last_probe_result"] == {
        "outcome": "SUCCESS",
        "http_status": 200,
        "safe_reason": None,
    }


def test_401_probe_marks_auth_required_and_expired(authed, monkeypatch):
    account_id, job_id = _prepare(authed, "探测-401账号")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, session: wb.ProbeResult("AUTH_REQUIRED", 401, "认证被拒绝"),
    )
    run_all_jobs(authed.app)

    job = authed.get(f"/api/v1/jobs/{job_id}").json()["job"]
    assert job["state"] == "AUTH_REQUIRED"
    assert job["result"]["safe_reason"] == "认证被拒绝"
    assert _status(authed, account_id)["auth_status"] == "EXPIRED"


def test_403_probe_needs_human_but_auth_is_valid(authed, monkeypatch):
    account_id, job_id = _prepare(authed, "探测-403账号")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, session: wb.ProbeResult("NEEDS_HUMAN", 403, "权限或活动限制"),
    )
    run_all_jobs(authed.app)

    job = authed.get(f"/api/v1/jobs/{job_id}").json()["job"]
    assert job["state"] == "NEEDS_HUMAN"
    assert job["result"]["safe_reason"] == "权限或活动限制"
    payload = _status(authed, account_id)
    assert payload["auth_status"] == "VALID"
    assert payload["last_probe_result"]["outcome"] == "NEEDS_HUMAN"


def test_429_probe_schedules_retry(authed, monkeypatch):
    _account_id, job_id = _prepare(authed, "探测-429账号")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, session: wb.ProbeResult("RETRY_WAIT", 429, "上游限流", 120),
    )
    run_all_jobs(authed.app)

    job = authed.get(f"/api/v1/jobs/{job_id}").json()["job"]
    assert job["state"] == "RETRY_WAIT"
    assert job["completed_at"] is None
    assert job["result"]["safe_reason"] == "上游限流"


def test_drift_probe_never_reports_success(authed, monkeypatch):
    account_id, job_id = _prepare(authed, "探测-DRIFT账号")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, session: wb.ProbeResult("DRIFT", 200, "响应缺少 data 字段"),
    )
    run_all_jobs(authed.app)

    job = authed.get(f"/api/v1/jobs/{job_id}").json()["job"]
    assert job["state"] == "DRIFT"
    payload = _status(authed, account_id)
    assert payload["auth_status"] == "REVIEW"
    assert payload["last_probe_result"]["outcome"] == "DRIFT"
