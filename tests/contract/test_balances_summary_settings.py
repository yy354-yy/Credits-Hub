from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.adapters.base import Balance
from app.adapters.manifest import PLATFORMS
from app.core.clock import now_ts
from app.db import repositories as repo
from app.services import balances, executor, outbox
from tests.helpers import account_map, run_all_jobs


def _live_snapshot(authed, account_id: str, *, remaining: str = "1240", observed_at=None) -> None:
    with authed.app.state.db.write() as conn:
        account = repo.get_account(conn, account_id)
        balances.record_balance(
            conn,
            account=account,
            balance=Balance(
                unit="workbuddy_credits",
                remaining=Decimal(remaining),
                observed_at=observed_at or now_ts(),
                completeness="EXACT",
            ),
            job_id=None,
        )


def test_balance_views_contract(authed):
    client = authed
    accounts = account_map(client)
    account_id = accounts["测试-WorkBuddy-1"]["id"]
    _live_snapshot(authed, account_id)

    response = client.get("/api/v1/balances")
    assert response.status_code == 200
    items = response.json()["items"]
    view = {item["account_id"]: item for item in items}
    current = view[account_id]
    assert current["unit"] == "workbuddy_credits"
    assert current["remaining"] == "1240"
    assert current["total"] is None
    assert current["completeness"] == "EXACT"
    assert current["source"] == "LIVE"
    assert current["observed_at"].endswith("Z")
    assert current["buckets"] == []

    filtered = client.get(f"/api/v1/balances?account_id={account_id}").json()["items"]
    assert [item["account_id"] for item in filtered] == [account_id]
    assert client.get("/api/v1/balances?account_id=acct-nope").status_code == 404


def test_balance_history_gaps_not_zero_filled(authed):
    client = authed
    account_id = account_map(client)["测试-WorkBuddy-1"]["id"]
    today = datetime.now(timezone.utc).date()
    _live_snapshot(authed, account_id)
    response = client.get(
        f"/api/v1/balances/history?account_id={account_id}"
        f"&from={(today - timedelta(days=2)).isoformat()}&to={today.isoformat()}"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["account_id"] == account_id
    assert body["unit"] == "workbuddy_credits"
    assert len(body["points"]) == 1
    assert body["points"][0]["remaining"] == "1240"
    assert body["gaps"] == [
        (today - timedelta(days=2)).isoformat(),
        (today - timedelta(days=1)).isoformat(),
    ]
    assert client.get(
        f"/api/v1/balances/history?account_id={account_id}&from=2026-13-01&to=2026-12-01"
    ).status_code == 422


def test_summary_after_live_only_outcomes(authed):
    from app.adapters.manifest import REAL_PLATFORM_IDS

    client = authed
    accounts = account_map(client)
    # M5: only integrated platforms can be submitted at all.
    ids = [
        item["id"]
        for item in accounts.values()
        if item["platform_id"] in REAL_PLATFORM_IDS
    ]
    response = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": ids, "mode": "LIVE"}
    )
    run_all_jobs(client.app)
    job = client.get(f"/api/v1/jobs/{response.json()['job_ids'][0]}").json()["job"]
    summary = client.get(f"/api/v1/summary?date={job['business_date']}")
    assert summary.status_code == 200
    body = summary.json()
    assert body["business_date"] == job["business_date"]
    assert body["timezone"] == "Asia/Shanghai"
    assert body["counts"]["need_human"] == len(ids)
    assert body["counts"]["success"] == 0
    assert body["next_run_at"].endswith("Z")
    assert body["platform_totals"] == []


def test_settings_contract_and_validation(authed):
    client = authed
    body = client.get("/api/v1/settings").json()
    assert body["timezone"] == "Asia/Shanghai"
    assert body["paused"] is False
    assert body["live_enabled_global"] is False
    assert body["retention_days"] == 180
    notification = body["notification"]
    assert notification["mode"] == "none"
    assert notification["configured"] is False
    assert notification["webhook_host_allowlist"] == []
    assert [item["channel"] for item in notification["channels"]] == [
        "webhook",
        "feishu",
        "email",
        "wechat",
    ]
    assert all(item["configured"] is False for item in notification["channels"])
    assert body["version"] == "internal-v1"
    assert len(body["platform_policy"]) == len(PLATFORMS)
    allowed = {
        policy["platform_id"]
        for policy in body["platform_policy"]
        if policy["live_allowed"]
    }
    # M23/M24: 有真实读写能力的平台才 live_allowed；MiniMax 国际版、Qoder 国际版
    # 与讯飞（有余额读取）都算；商汤只有 VALIDATE、芝麻只有 VALIDATE，所以不开。
    assert allowed == {
        "workbuddy_cn",
        "workbuddy_intl",
        "qoder_cn",
        "qoder_intl",
        "trae_cn",
        "minimax_cn",
        "minimax_intl",
        "deepseek",
        "openrouter",
        "xfyun",
    }

    updated = client.put(
        "/api/v1/settings",
        json={"timezone": "Asia/Tokyo", "paused": True, "retention_days": 365},
    )
    assert updated.status_code == 200
    assert updated.json()["timezone"] == "Asia/Tokyo"
    assert updated.json()["paused"] is True
    assert updated.json()["retention_days"] == 365

    assert client.put("/api/v1/settings", json={"retention_days": 10}).status_code == 422
    assert client.put("/api/v1/settings", json={"live_enabled_global": True}).status_code == 422
    assert client.put("/api/v1/settings", json={"timezone": "Not/AZone"}).status_code == 422
    assert (
        client.put("/api/v1/settings", json={"notification": {"mode": "webhook"}}).status_code
        == 422
    )
    assert client.put("/api/v1/settings", json={"unknown": 1}).status_code == 422

    notification = client.post("/api/v1/notifications/test")
    assert notification.status_code == 409
    assert notification.json()["code"] == "NOT_CONFIGURED"


def test_notification_webhook_requires_fixed_allowlist(authed):
    client = authed
    fake_settings = replace(
        client.app.state.settings, webhook_allowlist=("hooks.example.com",)
    )
    with client.app.state.db.write() as conn:
        repo.set_setting(
            conn,
            "notification",
            {"mode": "webhook", "webhook_url": "https://hooks.example.com/notify"},
        )
    with client.app.state.db.read() as conn:
        config = outbox.notification_config(conn, fake_settings)
    assert config["configured"] is True
    assert config["webhook_host_allowlist"] == ["hooks.example.com"]

    with client.app.state.db.write() as conn:
        repo.set_setting(
            conn,
            "notification",
            {"mode": "webhook", "webhook_url": "https://evil.example/notify"},
        )
    with client.app.state.db.read() as conn:
        config = outbox.notification_config(conn, fake_settings)
    assert config["configured"] is False

    with client.app.state.db.write() as conn:
        repo.set_setting(conn, "notification", {"mode": "email", "email": "a***@example.com"})
    with client.app.state.db.read() as conn:
        config = outbox.notification_config(conn, fake_settings)
    assert config["configured"] is False


def test_pause_blocks_new_job_pickup(authed):
    client = authed
    account_id = account_map(client)["测试-WorkBuddy-1"]["id"]
    client.put("/api/v1/settings", json={"paused": True})
    job_id = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    ).json()["job_ids"][0]
    assert executor.process_one(
        client.app.state.db, client.app.state.settings, client.app.state.cipher
    ) is None
    assert client.get(f"/api/v1/jobs/{job_id}").json()["job"]["state"] == "QUEUED"

    client.put("/api/v1/settings", json={"paused": False})
    run_all_jobs(client.app)
    assert client.get(f"/api/v1/jobs/{job_id}").json()["job"]["state"] == "NEEDS_HUMAN"
