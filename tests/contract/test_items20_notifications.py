"""Item 20: admin-managed notification channels + legacy settings compatibility."""
from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import replace

from app.core.clock import now_ts
from app.db import repositories as repo
from app.services import outbox
from app.services.users import create_user
from tests.helpers import account_map, login, run_all_jobs

_CHANNEL_FIELDS = {
    "id",
    "channel",
    "name",
    "enabled",
    "events",
    "config",
    "created_at",
    "updated_at",
}


def _fake_settings(client, **overrides):
    fake = replace(client.app.state.settings, **overrides)
    client.app.state.settings = fake
    return fake


def _create_channel(client, **overrides):
    body = {
        "channel": "feishu",
        "name": "飞书通知",
        "config": {
            "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/token-123"
        },
        "events": ["announcement.published"],
    }
    body.update(overrides)
    return client.post("/api/v1/notifications/channels", json=body)


def test_channel_crud_masks_secrets_and_encrypts_at_rest(authed):
    empty = authed.get("/api/v1/notifications/channels")
    assert empty.status_code == 200, empty.text
    assert empty.json()["items"] == []
    assert empty.json()["events"] == [
        "announcement.published",
        "checkin.failed",
        "balance.low",
        "auth.expired",
        "test",
    ]

    token = "super-secret-feishu-token"
    created = _create_channel(authed)
    assert created.status_code == 201, created.text
    created_text = created.text
    assert token not in created_text
    channel = created.json()
    channel_id = channel["id"]
    assert set(channel) == _CHANNEL_FIELDS
    assert channel["channel"] == "feishu"
    assert channel["name"] == "飞书通知"
    assert channel["enabled"] is True
    assert channel["events"] == ["announcement.published"]
    assert set(channel["config"]) == {"webhook_url", "has_webhook_url"}
    assert channel["config"]["webhook_url"] == "***"
    assert channel["config"]["has_webhook_url"] is True

    db = authed.app.state.db
    with db.read() as conn:
        row = repo.get_notification_channel(conn, channel_id)
    assert token not in row["config_json"]
    assert row["secret_ciphertext"] is not None
    assert token.encode("utf-8") not in bytes(row["secret_ciphertext"])

    # Partial update without config keeps the encrypted secret.
    updated = authed.put(
        f"/api/v1/notifications/channels/{channel_id}",
        json={"name": "飞书通知（改）", "enabled": False},
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["name"] == "飞书通知（改）"
    assert body["enabled"] is False
    assert body["config"]["webhook_url"] == "***"
    assert body["config"]["has_webhook_url"] is True
    assert token not in updated.text

    # Sending "***" (or omitting webhook_url) preserves the old secret.
    masked = authed.put(
        f"/api/v1/notifications/channels/{channel_id}",
        json={"config": {"webhook_url": "***"}},
    )
    assert masked.status_code == 200, masked.text
    with db.read() as conn:
        assert repo.get_notification_channel(conn, channel_id)["secret_ciphertext"] is not None

    # A new plaintext URL replaces it and is still masked in the response.
    new_token = "rotated-token-456"
    rotated = authed.put(
        f"/api/v1/notifications/channels/{channel_id}",
        json={
            "config": {
                "webhook_url": f"https://open.feishu.cn/open-apis/bot/v2/hook/{new_token}"
            }
        },
    )
    assert rotated.status_code == 200, rotated.text
    assert new_token not in rotated.text
    assert rotated.json()["config"]["webhook_url"] == "***"
    with db.read() as conn:
        row = repo.get_notification_channel(conn, channel_id)
        cipher_text = bytes(row["secret_ciphertext"])
    assert new_token.encode("utf-8") not in cipher_text
    assert token.encode("utf-8") not in cipher_text

    assert authed.delete(f"/api/v1/notifications/channels/{channel_id}").status_code == 204
    assert authed.delete(f"/api/v1/notifications/channels/{channel_id}").status_code == 404
    assert authed.put(
        f"/api/v1/notifications/channels/{channel_id}", json={"name": "x"}
    ).status_code == 404
    assert authed.post(
        f"/api/v1/notifications/channels/{channel_id}/test"
    ).status_code == 404


def test_channel_validation_merge_and_email_secret_handling(authed, monkeypatch):
    assert _create_channel(authed, channel="pager").status_code == 422
    assert _create_channel(
        authed, channel="webhook", config={}, events=[]
    ).status_code == 422
    assert _create_channel(
        authed, channel="webhook", config={"webhook_url": "ftp://bad"}, events=[]
    ).status_code == 422
    assert _create_channel(
        authed, events=["unknown.event"]
    ).status_code == 422

    password = "super-secret-smtp-password"
    created = _create_channel(
        authed,
        channel="email",
        name="邮件通知",
        config={
            "smtp_host": "smtp.example.com",
            "smtp_port": 587,
            "smtp_username": "mailer",
            "smtp_password": password,
            "from_addr": "hub@example.com",
            "to_addrs": ["ops@example.com"],
            "use_tls": True,
        },
        events=["test", "auth.expired"],
    )
    assert created.status_code == 201, created.text
    assert password not in created.text
    channel_id = created.json()["id"]
    config = created.json()["config"]
    assert config["smtp_host"] == "smtp.example.com"
    assert config["to_addrs"] == ["ops@example.com"]
    assert config["smtp_password"] == "***"
    assert config["has_smtp_password"] is True

    # Change non-sensitive config only: secret must survive the merge.
    merged = authed.put(
        f"/api/v1/notifications/channels/{channel_id}",
        json={"config": {"smtp_port": 465}},
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["config"]["smtp_port"] == 465
    assert merged.json()["config"]["smtp_host"] == "smtp.example.com"
    assert merged.json()["config"]["has_smtp_password"] is True

    captured: list[tuple[dict, str, str]] = []
    monkeypatch.setattr(
        outbox,
        "_send_email",
        lambda cfg, subject, text: captured.append((dict(cfg), subject, text)),
    )
    tested = authed.post(f"/api/v1/notifications/channels/{channel_id}/test")
    assert tested.status_code == 202, tested.text
    assert outbox.process_due(
        authed.app.state.db, authed.app.state.settings, cipher=authed.app.state.cipher
    ) == 1
    assert len(captured) == 1
    assert captured[0][0]["smtp_password"] == password
    assert captured[0][0]["to_addrs"] == ["ops@example.com"]
    assert captured[0][0]["smtp_port"] == 465
    assert "测试通知" in captured[0][2]

    # Explicit password update replaces the old secret.
    new_password = "new-smtp-password"
    changed = authed.put(
        f"/api/v1/notifications/channels/{channel_id}",
        json={"config": {"smtp_password": new_password}},
    )
    assert changed.status_code == 200, changed.text
    assert new_password not in changed.text
    tested = authed.post(f"/api/v1/notifications/channels/{channel_id}/test")
    assert tested.status_code == 202, tested.text
    assert outbox.process_due(
        authed.app.state.db, authed.app.state.settings, cipher=authed.app.state.cipher
    ) == 1
    assert captured[-1][0]["smtp_password"] == new_password

    # Disabled channel is still testable explicitly but skipped by dispatch.
    assert authed.put(
        f"/api/v1/notifications/channels/{channel_id}", json={"enabled": False}
    ).status_code == 200
    db = authed.app.state.db
    with db.write() as conn:
        before = len(repo.list_notification_outbox(conn, limit=100))
    outbox.dispatch_event(
        db,
        authed.app.state.settings,
        event="auth.expired",
        payload={"text": "expired"},
        dedup_key="disabled-check",
    )
    with db.read() as conn:
        after = len(repo.list_notification_outbox(conn, limit=100))
    assert after == before


def test_channel_test_delivery_and_event_dispatch(authed, monkeypatch):
    webhook_token = "hook-secret-xyz"
    channel = _create_channel(
        authed,
        channel="webhook",
        name="Webhook",
        config={"webhook_url": f"https://hooks.example.com/{webhook_token}"},
        events=["checkin.failed", "balance.low", "auth.expired"],
    )
    assert channel.status_code == 201, channel.text
    channel_id = channel.json()["id"]

    sent_webhooks: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        outbox,
        "_send_webhook",
        lambda url, payload: sent_webhooks.append((url, payload)),
    )

    tested = authed.post(f"/api/v1/notifications/channels/{channel_id}/test")
    assert tested.status_code == 202, tested.text
    outbox_id = tested.json()["outbox_id"]
    assert outbox_id.startswith("out-")
    db = authed.app.state.db
    with db.read() as conn:
        test_row = repo.get_outbox(conn, outbox_id)
    assert webhook_token not in test_row["payload_json"]
    assert channel_id in test_row["payload_json"]

    # process_due without an explicit cipher resolves the app key file.
    assert outbox.process_due(db, authed.app.state.settings) == 1
    assert len(sent_webhooks) == 1
    url, payload = sent_webhooks[0]
    assert url == f"https://hooks.example.com/{webhook_token}"
    assert payload["event"] == "test"
    assert "测试通知" in payload["text"]

    # Event dispatch fans out to subscribed enabled channels only.
    disabled = _create_channel(
        authed,
        channel="webhook",
        name="Disabled",
        enabled=False,
        config={"webhook_url": "https://hooks.example.com/disabled"},
        events=["checkin.failed"],
    )
    assert disabled.status_code == 201, disabled.text
    for event in ("checkin.failed", "balance.low", "auth.expired"):
        outbox.dispatch_event(
            db,
            authed.app.state.settings,
            event=event,
            payload={"text": f"event {event}", "event": event},
            dedup_key=f"evt:{event}",
        )
    with db.read() as conn:
        rows = repo.list_notification_outbox(conn, limit=50)
    event_rows = [
        row
        for row in rows
        if row["kind"] in {"checkin.failed", "balance.low", "auth.expired"}
    ]
    assert {row["kind"] for row in event_rows} == {
        "checkin.failed",
        "balance.low",
        "auth.expired",
    }
    assert len(event_rows) == 3
    assert all(channel_id in row["payload_json"] for row in event_rows)
    assert all(disabled.json()["id"] not in row["payload_json"] for row in event_rows)
    assert all(webhook_token not in row["payload_json"] for row in event_rows)

    # Default /notifications/test without a body uses an enabled DB channel.
    no_body = authed.post("/api/v1/notifications/test")
    assert no_body.status_code == 202, no_body.text
    with db.read() as conn:
        default_row = repo.get_outbox(conn, no_body.json()["outbox_id"])
    assert channel_id in default_row["payload_json"]


def test_channel_endpoints_require_admin_and_csrf(authed):
    db = authed.app.state.db
    password = "test-password-123"
    create_user(db, "plain-user", password)
    # Logged-in users can read channels/outbox but cannot write or test-send.
    plain_login = login(authed, "plain-user", password)
    plain_headers = {"X-CSRF-Token": plain_login["csrf_token"]}
    assert authed.get("/api/v1/notifications/channels").status_code == 200
    assert authed.get("/api/v1/notifications/outbox").status_code == 200
    assert _create_channel(authed).status_code == 403
    assert authed.post("/api/v1/notifications/test").status_code == 403
    assert authed.get(
        "/api/v1/notifications/channels", headers=plain_headers
    ).status_code == 200
    authed.cookies.clear()
    assert authed.get("/api/v1/notifications/channels").status_code == 401

    # Admin without CSRF fails on writes; admin with CSRF succeeds.
    admin_login = login(authed)
    authed.headers.update({"X-CSRF-Token": admin_login["csrf_token"]})
    authed.headers.pop("X-CSRF-Token", None)
    assert _create_channel(authed).status_code == 403
    authed.headers.update({"X-CSRF-Token": admin_login["csrf_token"]})
    assert _create_channel(authed).status_code == 201


def test_legacy_settings_channels_status_without_secrets(authed):
    """Legacy GET/PUT /settings notification compatibility."""
    response = authed.get("/api/v1/settings")
    assert response.status_code == 200, response.text
    config = response.json()["notification"]
    items = {item["channel"]: item for item in config["channels"]}
    assert set(items) == {"webhook", "feishu", "email", "wechat"}
    for item in items.values():
        assert set(item) == {
            "channel",
            "configured",
            "target",
            "credentials_source",
            "note",
        }
        assert item["configured"] is False
        assert item["credentials_source"] == "none"

    secret_token = "super-secret-feishu-token"
    smtp_password = "super-secret-smtp-password"
    _fake_settings(
        authed,
        feishu_webhook_url=f"https://open.feishu.cn/open-apis/bot/v2/hook/{secret_token}",
        feishu_webhook_secret="super-secret-sign",
        wechat_webhook_url="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=wechat-key",
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_username="mailer",
        smtp_password=smtp_password,
        smtp_from="hub@example.com",
        smtp_to="ops@example.com",
    )
    settings_resp = authed.get("/api/v1/settings")
    assert settings_resp.status_code == 200, settings_resp.text
    assert secret_token not in settings_resp.text
    assert smtp_password not in settings_resp.text
    assert "super-secret-sign" not in settings_resp.text
    configured = {
        item["channel"]: item for item in settings_resp.json()["notification"]["channels"]
    }
    assert configured["feishu"]["configured"] is True
    assert configured["feishu"]["credentials_source"] == "env"
    assert configured["feishu"]["target"] == "open.feishu.cn"
    assert configured["wechat"]["configured"] is True
    assert configured["wechat"]["target"] == "qyapi.weixin.qq.com"
    assert configured["email"]["configured"] is True
    assert configured["email"]["target"] == "o***@example.com"
    assert configured["webhook"]["configured"] is False


def test_settings_accepts_new_modes_and_test_send_validates_channel(authed):
    for mode in ("feishu", "wechat", "email"):
        response = authed.put("/api/v1/settings", json={"notification": {"mode": mode}})
        assert response.status_code == 200, response.text
        body = response.json()["notification"]
        assert body["mode"] == mode
        assert body["configured"] is False
        assert body["channels"]
    bad = authed.put("/api/v1/settings", json={"notification": {"mode": "pager"}})
    assert bad.status_code == 422

    # Mode is configured but credentials are missing -> clear 409, no send.
    assert authed.post("/api/v1/notifications/test").status_code == 409
    assert (
        authed.post("/api/v1/notifications/test", json={"channel": "feishu"}).status_code
        == 409
    )
    invalid = authed.post("/api/v1/notifications/test", json={"channel": "pager"})
    assert invalid.status_code == 422

    _fake_settings(
        authed,
        feishu_webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/token",
    )
    ok = authed.post("/api/v1/notifications/test", json={"channel": "feishu"})
    assert ok.status_code == 202, ok.text
    assert ok.json()["outbox_id"].startswith("out-")


def test_legacy_feishu_delivery_and_signing(authed, monkeypatch):
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        outbox,
        "_send_feishu",
        lambda url, secret, text: sent.append((url, secret, text)),
    )
    _fake_settings(
        authed,
        feishu_webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/token",
        feishu_webhook_secret="sign-secret",
    )
    assert authed.put(
        "/api/v1/settings", json={"notification": {"mode": "feishu"}}
    ).status_code == 200
    response = authed.post("/api/v1/notifications/test")
    assert response.status_code == 202, response.text
    outbox_id = response.json()["outbox_id"]

    assert outbox.process_due(authed.app.state.db, authed.app.state.settings) == 1
    assert len(sent) == 1
    url, secret, text = sent[0]
    assert url.endswith("/token")
    assert secret == "sign-secret"
    assert "测试通知" in text
    with authed.app.state.db.read() as conn:
        row = repo.get_outbox(conn, outbox_id)
    assert row["state"] == "SENT"
    assert row["sent_at"] is not None

    timestamp = 1_700_000_000
    signed = outbox.feishu_payload("hello", secret="sign-secret", timestamp=timestamp)
    assert signed["msg_type"] == "text"
    assert signed["content"] == {"text": "hello"}
    assert signed["timestamp"] == str(timestamp)
    expected = base64.b64encode(
        hmac.new(
            f"{timestamp}\nsign-secret".encode("utf-8"), b"", hashlib.sha256
        ).digest()
    ).decode("ascii")
    assert signed["sign"] == expected
    plain = outbox.feishu_payload("hello")
    assert "sign" not in plain and "timestamp" not in plain


def test_legacy_wechat_and_email_delivery_dispatch(authed, monkeypatch):
    wechat_calls: list[tuple[str, str]] = []
    email_calls: list[tuple[object, str, str]] = []
    monkeypatch.setattr(
        outbox, "_send_wechat", lambda url, text: wechat_calls.append((url, text))
    )
    monkeypatch.setattr(
        outbox,
        "_send_email",
        lambda config, subject, text: email_calls.append((config, subject, text)),
    )
    _fake_settings(
        authed,
        wechat_webhook_url="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=k",
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_from="hub@example.com",
        smtp_to="ops@example.com",
    )
    assert outbox.wechat_payload("hi") == {
        "msgtype": "text",
        "text": {"content": "hi"},
    }

    assert authed.put(
        "/api/v1/settings", json={"notification": {"mode": "wechat"}}
    ).status_code == 200
    assert authed.post("/api/v1/notifications/test").status_code == 202
    assert outbox.process_due(authed.app.state.db, authed.app.state.settings) == 1
    assert len(wechat_calls) == 1
    assert wechat_calls[0][0].endswith("key=k")
    assert "测试通知" in wechat_calls[0][1]

    assert authed.put(
        "/api/v1/settings", json={"notification": {"mode": "email"}}
    ).status_code == 200
    assert authed.post("/api/v1/notifications/test").status_code == 202
    assert outbox.process_due(authed.app.state.db, authed.app.state.settings) == 1
    assert len(email_calls) == 1
    assert email_calls[0][1] == "AI Credits Hub 测试通知"
    assert "测试通知" in email_calls[0][2]


def test_legacy_outbox_retries_then_marks_failed(authed, monkeypatch):
    attempts = {"n": 0}

    def always_fail(url, secret, text):
        attempts["n"] += 1
        raise RuntimeError("boom")

    monkeypatch.setattr(outbox, "_send_feishu", always_fail)
    settings = _fake_settings(
        authed,
        feishu_webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/token",
    )
    db = authed.app.state.db
    with db.write() as conn:
        repo.set_setting(conn, "notification", {"mode": "feishu"})
        outbox_id = repo.enqueue_notification(
            conn,
            dedup_key="retry-test",
            kind="test",
            payload={"text": "x", "kind": "test"},
            due_at=now_ts(),
        )
    for expected_state in ("RETRY", "RETRY", "FAILED"):
        with db.write() as conn:
            conn.execute(
                "UPDATE notification_outbox SET due_at=? WHERE id=?",
                (now_ts() - 1, outbox_id),
            )
        assert outbox.process_due(db, settings) == 1
        with db.read() as conn:
            row = repo.get_outbox(conn, outbox_id)
        assert row["state"] == expected_state
    assert attempts["n"] == 3
    assert row["attempts"] == 3


def test_executor_failure_event_trigger_matches_event_contract(authed, monkeypatch):
    db = authed.app.state.db
    fake = _fake_settings(
        authed,
        feishu_webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/token",
    )
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        outbox, "_send_feishu", lambda url, secret, text: sent.append((url, secret, text))
    )
    assert authed.put(
        "/api/v1/settings", json={"notification": {"mode": "feishu"}}
    ).status_code == 200

    account_id = account_map(authed)["测试-MiniMax-1"]["id"]
    created = authed.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    )
    assert created.status_code == 202, created.text
    run_all_jobs(authed.app)
    with db.read() as conn:
        rows = repo.list_notification_outbox(conn, limit=20)
    job_events = [row for row in rows if row["kind"].startswith("job_")]
    assert len(job_events) == 1
    assert job_events[0]["state"] == "PENDING"
    assert '"event": "checkin.failed"' in job_events[0]["payload_json"]
    assert "token" not in job_events[0]["payload_json"]

    listed = authed.get("/api/v1/notifications/outbox")
    assert listed.status_code == 200, listed.text
    assert set(listed.json()["items"][0]) == {
        "id",
        "kind",
        "state",
        "attempts",
        "due_at",
        "created_at",
        "sent_at",
    }
    assert len(sent) == 0
    outbox.process_due(db, fake)
