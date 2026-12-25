from __future__ import annotations

from app.core.clock import now_ts
from app.db.migrate import LATEST_VERSION

EXPECTED_PATHS = {
    "/api/v1/accounts",
    "/api/v1/accounts/grouped",
    "/api/v1/authorization/callback",
    "/api/v1/accounts/{account_id}",
    "/api/v1/accounts/{account_id}/authorization",
    # M10 (CONTRACT v2 draft): browser session capture + read-only auth status
    "/api/v1/accounts/{account_id}/authorization/session",
    "/api/v1/accounts/{account_id}/authorization/status",
    # M10-B (CONTRACT §11): CodeBuddy CLI login state
    "/api/v1/accounts/{account_id}/authorization/cli",
    "/api/v1/accounts/{account_id}/schedule",
    "/api/v1/accounts/{account_id}/validate",
    # M16 (CONTRACT §12.1): server-side login sessions
    "/api/v1/accounts/{account_id}/login",
    "/api/v1/accounts/{account_id}/token/refresh",
    "/api/v1/auth/sessions",
    "/api/v1/auth/sessions/{session_id}",
    "/api/v1/auth/sms/code",
    "/api/v1/auth/login",
    "/api/v1/auth/logout",
    "/api/v1/auth/session",
    "/api/v1/balances",
    "/api/v1/balances/history",
    "/api/v1/jobs",
    "/api/v1/jobs/balance",
    "/api/v1/jobs/checkin",
    "/api/v1/jobs/{job_id}",
    "/api/v1/jobs/{job_id}/cancel",
    "/api/v1/notifications/test",
    "/api/v1/notifications/channels",
    "/api/v1/notifications/channels/{channel_id}",
    "/api/v1/notifications/channels/{channel_id}/test",
    "/api/v1/notifications/outbox",
    # 系统公告（事项 19）
    "/api/v1/announcements",
    "/api/v1/announcements/active",
    "/api/v1/announcements/online",
    "/api/v1/announcements/{announcement_id}",
    "/api/v1/announcements/{announcement_id}/publish",
    "/api/v1/announcements/{announcement_id}/offline",
    "/api/v1/platforms",
    "/api/v1/settings",
    "/api/v1/summary",
    "/api/v1/summary/credits",
    "/api/v1/summary/handled",
    # 多用户 + 内置网关（迁移 005/006）
    "/api/v1/users",
    "/api/v1/users/{user_id}",
    "/api/v1/users/me/password",
    "/api/v1/gateway/keys",
    "/api/v1/gateway/keys/{key_id}",
    "/api/v1/gateway/keys/{key_id}/secret",
    "/api/v1/gateway/keys/{key_id}/rotate",
    "/api/v1/gateway/key-accounts",
    "/api/v1/gateway/usage",
    "/api/v1/gateway/zm-stats",
    "/api/v1/gateway/stats",
    "/api/v1/checkin/config",
    "/api/v1/gateway/channels",
    "/api/v1/gateway/channel-status",
    "/api/v1/gateway/me",
    # 芝麻通道：手机号 + 短信验证码登录
    "/api/v1/zhima/token",
    "/api/v1/zhima/password/captcha",
    "/api/v1/zhima/password/login",
    "/api/v1/zhima/password/reset/sms",
    "/api/v1/zhima/password/reset",
    "/api/v1/zhima/sms",
    "/api/v1/zhima/login",
    "/api/v1/zhima/models",
    "/api/v1/zhima/accounts/{account_id}/refresh",
    # OpenAI / Anthropic 兼容转发面（应用根路径，服务网关 Key）
    "/v1/models",
    "/v1/chat/completions",
    "/v1/messages",
    "/health/live",
    "/health/ready",
}


def test_health_live_and_ready(empty_client):
    live = empty_client.get("/health/live")
    assert live.status_code == 200
    assert live.json() == {"status": "ok"}

    ready = empty_client.get("/health/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["status"] == "ready"
    assert body["schema_version"] == LATEST_VERSION
    assert body["live_enabled"] is False
    assert body["queue_heartbeat_at"].endswith("Z")


def test_health_ready_degraded_on_stale_heartbeat(empty_client):
    with empty_client.app.state.db.write() as conn:
        conn.execute(
            "INSERT INTO settings(key, value_json, updated_at) VALUES ('queue_heartbeat_at', ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
            (str(now_ts() - 600), now_ts()),
        )
    response = empty_client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded"}


def test_openapi_matches_frozen_contract(empty_client):
    schema = empty_client.app.openapi()
    paths = set(schema["paths"])
    assert paths == EXPECTED_PATHS
    assert "/api/v1/authorization/callback" in paths
    assert "/api/v1/accounts/authorization/callback" not in paths

    # a few frozen field checks
    login = schema["paths"]["/api/v1/auth/login"]["post"]
    assert "requestBody" in login
    accounts = schema["paths"]["/api/v1/accounts"]["get"]
    assert any(parameter.get("name") == "cursor" for parameter in accounts["parameters"])
    job_detail = schema["paths"]["/api/v1/jobs/{job_id}"]["get"]
    assert job_detail["responses"]
