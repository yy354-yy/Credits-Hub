from __future__ import annotations

from tests.helpers import account_map, run_all_jobs


def test_jobs_require_explicit_live_mode(authed):
    client = authed
    account_id = account_map(client)["测试-WorkBuddy-1"]["id"]
    for path in ("/api/v1/jobs/checkin", "/api/v1/jobs/balance"):
        omitted = client.post(path, json={"account_ids": [account_id]})
        assert omitted.status_code == 422
        assert omitted.json()["code"] == "VALIDATION_ERROR"
        assert omitted.json()["message"] == "模拟执行已移除，只支持真实执行"

        simulation = client.post(
            path, json={"account_ids": [account_id], "mode": "SIMULATION"}
        )
        assert simulation.status_code == 422
        assert simulation.json()["message"] == "模拟执行已移除，只支持真实执行"


def test_uncredentialed_account_needs_login(authed):
    client = authed
    account_id = account_map(client)["测试-WorkBuddy-1"]["id"]
    response = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["job_ids"][0]
    run_all_jobs(client.app)

    detail = client.get(f"/api/v1/jobs/{job_id}").json()
    job = detail["job"]
    assert job["mode"] == "LIVE"
    assert job["state"] == "NEEDS_HUMAN"
    assert job["error_code"] == "AUTH_REQUIRED"
    assert job["result"]["evidence"] == "LIVE"
    assert job["result"]["live"] is True
    assert job["result"]["safe_reason"] == "该账号未授权，请先登录"
    assert job["result"]["reward"] is None


def test_unintegrated_platform_is_rejected_at_submission(authed):
    client = authed
    account_id = account_map(client)["测试-Lobster-1"]["id"]
    response = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    )
    # M5: nothing is queued; the response shape {job_ids, skipped} is kept.
    assert response.status_code == 202
    body = response.json()
    assert body["job_ids"] == []
    assert body["skipped"] == [
        {"account_id": account_id, "code": "PLATFORM_NOT_INTEGRATED"}
    ]
    assert client.get("/api/v1/jobs").json()["total"] == 0


def test_business_date_uses_global_timezone(authed):
    from app.core.clock import today_in

    client = authed
    account_id = account_map(client)["测试-WorkBuddy-1"]["id"]
    updated = client.put(
        f"/api/v1/accounts/{account_id}/schedule",
        json={
            "timezone": "America/New_York",
            "local_time": "09:00",
            "window_start": "08:00",
            "window_end": "23:59",
            "enabled": True,
        },
    )
    assert updated.status_code == 200, updated.text
    response = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["job_ids"][0]
    job = client.get(f"/api/v1/jobs/{job_id}").json()["job"]
    # The account timezone no longer decides the business date.
    assert job["business_date"] == today_in("Asia/Shanghai")


def test_skip_codes(authed):
    client = authed
    accounts = account_map(client)
    disabled_id = accounts["测试-MiniMax-2"]["id"]
    client.patch(f"/api/v1/accounts/{disabled_id}", json={"enabled": False})
    archived = client.post("/api/v1/accounts", json={"platform_id": "lobsterai", "label": "临时账号"})
    archived_id = archived.json()["id"]
    client.delete(f"/api/v1/accounts/{archived_id}")

    response = client.post(
        "/api/v1/jobs/checkin",
        json={
            "account_ids": [disabled_id, archived_id, "acct-missing"],
            "mode": "LIVE",
        },
    )
    assert response.status_code == 202
    assert response.json()["job_ids"] == []
    assert response.json()["skipped"] == [
        {"account_id": disabled_id, "code": "ACCOUNT_DISABLED"},
        {"account_id": archived_id, "code": "ACCOUNT_ARCHIVED"},
        {"account_id": "acct-missing", "code": "ACCOUNT_NOT_FOUND"},
    ]


def test_jobs_list_filters_and_date(authed):
    client = authed
    account_id = account_map(client)["测试-WorkBuddy-1"]["id"]
    job_id = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    ).json()["job_ids"][0]
    run_all_jobs(client.app)
    detail = client.get(f"/api/v1/jobs/{job_id}").json()["job"]
    response = client.get(
        f"/api/v1/jobs?date={detail['business_date']}&platform_id=workbuddy_cn&state=NEEDS_HUMAN"
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert any(item["id"] == job_id for item in items)
    assert all(item["state"] == "NEEDS_HUMAN" for item in items)
    assert all(item["platform_id"] == "workbuddy_cn" for item in items)
    assert client.get("/api/v1/jobs?limit=101").status_code == 422


def test_balance_without_credential_is_not_cached(authed):
    client = authed
    account_id = account_map(client)["测试-WorkBuddy-1"]["id"]
    created = client.post(
        "/api/v1/jobs/balance", json={"account_ids": [account_id], "mode": "LIVE"}
    )
    assert created.status_code == 202
    assert len(created.json()["job_ids"]) == 1
    run_all_jobs(client.app)
    detail = client.get(f"/api/v1/jobs/{created.json()['job_ids'][0]}").json()["job"]
    assert detail["state"] == "NEEDS_HUMAN"
    assert client.get(f"/api/v1/balances?account_id={account_id}").json()["items"] == []


def test_cancel_queued_job(authed):
    client = authed
    account_id = account_map(client)["测试-WorkBuddy-1"]["id"]
    created = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    )
    job_id = created.json()["job_ids"][0]
    cancel = client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert cancel.status_code == 200
    assert cancel.json() == {"id": job_id, "state": "CANCELLED"}
    again = client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert again.status_code == 409
    assert again.json()["code"] == "JOB_ALREADY_SENT"
