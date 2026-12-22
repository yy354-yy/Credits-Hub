from __future__ import annotations

from app.adapters.manifest import PLATFORMS
from tests.helpers import account_map, auth_headers, login, run_all_jobs


def test_platform_list_contract(authed):
    response = authed.get("/api/v1/platforms")
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == len(PLATFORMS)
    by_id = {item["platform_id"]: item for item in items}
    assert by_id["minimax_cn"] == {
        "platform_id": "minimax_cn",
        "display_name": "MiniMax Code CN",
        "region": "CN",
        "unit": "minimax_points",
        "contract_version": "internal-v1",
        "evidence": "LIVE",
        "approval_ref": None,
        "capabilities": ["BALANCE_READ", "CHECKIN_STATUS", "CHECKIN_CLAIM", "VALIDATE"],
        "login_methods": ["DEVICE_CODE", "IMPORT"],
        "live_enabled": True,
        "manual_only": False,
        "forwardable": True,
        "categories": ["forwardable"],
        "category": "forwardable",
        "account_count": 2,
        "disabled_reason": "已接入真实接口",
    }
    assert by_id["qoder_cn"]["login_methods"] == ["PAT", "IMPORT"]
    assert by_id["trae_cn"]["login_methods"] == ["IMPORT"]
    assert by_id["qwen_office"]["manual_only"] is True
    assert by_id["qwen_office"]["capabilities"] == ["MANUAL_ONLY"]
    assert by_id["workbuddy_cn"]["capabilities"] == [
        "BALANCE_READ",
        "CHECKIN_STATUS",
        "CHECKIN_CLAIM",
        "VALIDATE",
    ]
    # M21: the live switch follows the manifest capability, so every integrated
    # platform is enabled; manual-only and empty platforms stay off.
    assert by_id["workbuddy_cn"]["live_enabled"] is True
    assert all(
        by_id[platform_id]["live_enabled"] is True
        for platform_id in ("qoder_cn", "trae_cn", "minimax_cn")
    )
    assert all(
        item["live_enabled"] is False
        for item in items
        if item["platform_id"] in {"lobsterai", "qwen_office", "codearts_doer", "doubao_work"}
    )
    assert all(item["approval_ref"] is None for item in items)


def test_account_lifecycle_and_authorization(authed):
    client = authed
    created = client.post(
        "/api/v1/accounts", json={"platform_id": "minimax_cn", "label": "新账号-1"}
    )
    assert created.status_code == 201, created.text
    account = created.json()
    account_id = account["id"]
    assert account["auth_status"] == "UNCONFIGURED"
    assert account["enabled"] is False
    assert account["live_enabled"] is False
    assert account["eligibility"] == "UNKNOWN"
    assert account["mode_support"] == {"live": True}
    assert account["masked_subject"] is None
    assert account["label"] == "新账号-1"

    assert client.post("/api/v1/accounts", json={"platform_id": "nope", "label": "x"}).status_code == 422
    assert client.post("/api/v1/accounts", json={"platform_id": "minimax_cn", "label": ""}).status_code == 422
    assert (
        client.post("/api/v1/accounts", json={"platform_id": "minimax_cn", "label": "x" * 41}).status_code
        == 422
    )

    live = client.patch(f"/api/v1/accounts/{account_id}", json={"live_enabled": True})
    assert live.status_code == 200
    assert live.json()["live_enabled"] is True

    updated = client.patch(
        f"/api/v1/accounts/{account_id}", json={"label": "改名账号", "enabled": True}
    )
    assert updated.status_code == 200
    assert updated.json()["label"] == "改名账号"
    assert updated.json()["enabled"] is True

    # M18 removed the synthetic authorization endpoints entirely.
    assert (
        client.post(
            f"/api/v1/accounts/{account_id}/authorization/start", json={"mode": "OAUTH"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/accounts/{account_id}/authorization/token",
            json={"token": "synthetic-token-123456"},
        ).status_code
        == 404
    )

    callback = client.get("/api/v1/authorization/callback")
    assert callback.status_code == 409
    assert callback.json()["code"] == "AUTH_MODE_UNSUPPORTED"

    revoked = client.delete(f"/api/v1/accounts/{account_id}/authorization")
    assert revoked.status_code == 204
    assert account_map(client)["改名账号"]["auth_status"] == "UNCONFIGURED"

    deleted = client.delete(f"/api/v1/accounts/{account_id}")
    assert deleted.status_code == 204
    assert client.patch(f"/api/v1/accounts/{account_id}", json={"label": "x"}).status_code == 404
    assert client.delete(f"/api/v1/accounts/{account_id}").status_code == 404


def test_manual_only_platform_rejects_jobs(authed):
    client = authed
    created = client.post(
        "/api/v1/accounts", json={"platform_id": "qwen_office", "label": "人工账号"}
    )
    assert created.status_code == 201
    account_id = created.json()["id"]
    client.patch(f"/api/v1/accounts/{account_id}", json={"enabled": True})

    response = client.post(
        f"/api/v1/accounts/{account_id}/authorization/token", json={"token": "synthetic-token-123"}
    )
    assert response.status_code == 404

    jobs = client.post("/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"})
    assert jobs.status_code == 202
    assert jobs.json()["job_ids"] == []
    assert jobs.json()["skipped"] == [{"account_id": account_id, "code": "MANUAL_ONLY"}]


def test_schedule_contract(authed):
    client = authed
    account = account_map(client)["测试-MiniMax-1"]
    account_id = account["id"]
    schedule = client.get(f"/api/v1/accounts/{account_id}/schedule")
    assert schedule.status_code == 200
    body = schedule.json()
    assert set(body) == {
        "account_id",
        "timezone",
        "local_time",
        "fallback_time",
        "window_start",
        "window_end",
        "enabled",
        "next_run_at",
    }
    assert body["timezone"] == "Asia/Shanghai"
    assert body["next_run_at"] is not None

    updated = client.put(
        f"/api/v1/accounts/{account_id}/schedule",
        json={
            "timezone": "Asia/Shanghai",
            "local_time": "09:30",
            "fallback_time": "12:30",
            "window_start": "08:00",
            "window_end": "22:00",
            "enabled": True,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["local_time"] == "09:30"

    bad_tz = client.put(
        f"/api/v1/accounts/{account_id}/schedule",
        json={
            "timezone": "Mars/Olympus",
            "local_time": "09:30",
            "fallback_time": None,
            "window_start": "08:00",
            "window_end": "22:00",
            "enabled": True,
        },
    )
    assert bad_tz.status_code == 422
    early_fallback = client.put(
        f"/api/v1/accounts/{account_id}/schedule",
        json={
            "timezone": "Asia/Shanghai",
            "local_time": "09:30",
            "fallback_time": "08:30",
            "window_start": "08:00",
            "window_end": "22:00",
            "enabled": True,
        },
    )
    assert early_fallback.status_code == 422
    cross_day = client.put(
        f"/api/v1/accounts/{account_id}/schedule",
        json={
            "timezone": "Asia/Shanghai",
            "local_time": "09:30",
            "fallback_time": None,
            "window_start": "22:00",
            "window_end": "08:00",
            "enabled": True,
        },
    )
    assert cross_day.status_code == 422


def test_duplicate_checkin_returns_existing_job(authed):
    client = authed
    account_id = account_map(client)["测试-MiniMax-1"]["id"]
    first = client.post("/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"})
    second = client.post("/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"})
    assert first.status_code == second.status_code == 202
    assert first.json()["job_ids"] == second.json()["job_ids"]
    assert len(first.json()["job_ids"]) == 1

    # schedule changes must not alter the existing dedup key
    client.put(
        f"/api/v1/accounts/{account_id}/schedule",
        json={
            "timezone": "Asia/Shanghai",
            "local_time": "11:11",
            "fallback_time": None,
            "window_start": "08:00",
            "window_end": "23:00",
            "enabled": True,
        },
    )
    third = client.post("/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"})
    assert third.json()["job_ids"] == first.json()["job_ids"]
