"""M15: refreshToken storage, automatic rotation and 12153 handling."""
from __future__ import annotations

from dataclasses import replace

import httpx
import pytest

from app.core.clock import now_ts
from app.core.security import CredentialCipher
from app.db import repositories as repo
from app.db.connection import Database
from app.services import credentials, keepalive
from tests.helpers import prepare

REFRESH_PATH = "/v2/plugin/auth/token/refresh"


def _record(*, access="old-access-token", refresh="old-refresh-token", expires_in=3600,
            refresh_expires_in=30 * 86400):
    moment = now_ts()
    return {
        "access_token": access,
        "uid": "user-123456789",
        "nickname": "测试昵称",
        "domain": "www.codebuddy.cn",
        "expires_at": moment + expires_in,
        "refresh_token": refresh,
        "refresh_expires_at": moment + refresh_expires_in,
        "token_expires_in": expires_in,
        "refresh_token_expires_in": refresh_expires_in,
    }


def _setup(settings, record: dict | None = None):
    prepare(settings, seed=True)
    db = Database(settings.db_path)
    cipher = CredentialCipher.from_key_file(settings.key_file)
    with db.write() as conn:
        account = repo.get_account_by_label(conn, "workbuddy_cn", "测试-WorkBuddy-1")
        credentials.store_cli_auth(
            conn, cipher, account=account, record=record or _record()
        )
        repo.update_account(conn, account["id"], auth_status="VALID")
        account = repo.get_account(conn, account["id"])
    return db, cipher, account


class Capture:
    def __init__(self):
        self.requests: list[httpx.Request] = []


def _transport(payload, *, status=200, capture=None, error=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if capture is not None:
            capture.requests.append(request)
        if error is not None:
            raise error
        return httpx.Response(status, json=payload)

    return httpx.MockTransport(handler)


def _success_body(*, access="new-access-token", refresh="new-refresh-token"):
    moment = now_ts()
    return {
        "code": 0,
        "data": {
            "accessToken": access,
            "refreshToken": refresh,
            "expiresAt": moment + 7200,
            "refreshExpiresAt": moment + 60 * 86400,
        },
    }


def test_refresh_rotates_tokens_and_bumps_version(settings, caplog):
    db, cipher, account = _setup(settings, _record(expires_in=60))
    capture = Capture()
    refreshed = keepalive.maybe_run(
        db,
        settings,
        cipher,
        force=True,
        transport=_transport(_success_body(), capture=capture),
    )
    assert refreshed == 1
    assert capture.requests[0].url.path == REFRESH_PATH
    assert capture.requests[0].content == b"{}"
    assert capture.requests[0].headers["x-refresh-token"] == "old-refresh-token"
    assert capture.requests[0].headers["x-auth-refresh-source"] == "workbuddy"
    assert "authorization" not in capture.requests[0].headers

    with db.read() as conn:
        loaded = credentials.load_cli_auth(conn, cipher, account)
        row = repo.get_credential(conn, account["id"])
        account_after = repo.get_account(conn, account["id"])
        audits = repo.list_audit(conn, limit=20)
        blob = bytes(row["ciphertext"])
    assert loaded["access_token"] == "new-access-token"
    assert loaded["refresh_token"] == "new-refresh-token"
    assert int(row["version"]) == 2
    assert account_after["auth_status"] == "VALID"
    assert any(item["action"] == "auth.refresh" for item in audits)
    assert b"new-access-token" not in blob
    assert b"old-refresh-token" not in blob
    assert "new-access-token" not in caplog.text
    assert "old-refresh-token" not in caplog.text
    assert "new-access-token" not in caplog.text


def test_refresh_skips_outside_24h_window(settings):
    db, cipher, account = _setup(settings, _record(expires_in=10 * 86400))

    def forbidden(request):  # pragma: no cover - must never run
        raise AssertionError("refresh must not be called outside the window")

    assert keepalive.maybe_run(
        db, settings, cipher, force=True, transport=httpx.MockTransport(forbidden)
    ) == 0
    with db.read() as conn:
        row = repo.get_credential(conn, account["id"])
    assert int(row["version"]) == 1


def test_network_failure_defers_without_expiring(settings):
    db, cipher, account = _setup(settings, _record(expires_in=60))
    error = httpx.ConnectError("boom")
    assert keepalive.maybe_run(
        db, settings, cipher, force=True, transport=_transport(None, error=error)
    ) == 0
    with db.read() as conn:
        after = repo.get_account(conn, account["id"])
        row = repo.get_credential(conn, account["id"])
        loaded = credentials.load_cli_auth(conn, cipher, account)
    assert after["auth_status"] == "VALID"
    assert int(row["version"]) == 1
    assert loaded["access_token"] == _record()["access_token"]


def test_401_expires_account_keeps_credential_and_enqueues_reminder(settings):
    db, cipher, account = _setup(settings, _record(expires_in=60))
    with db.write() as conn:
        repo.set_setting(
            conn,
            "notification",
            {"mode": "webhook", "webhook_url": "https://hooks.example/notify"},
        )
    settings = replace(settings, webhook_allowlist=("hooks.example",))
    assert keepalive.maybe_run(
        db,
        settings,
        cipher,
        force=True,
        transport=_transport({"code": 401}, status=401),
    ) == 0
    with db.read() as conn:
        after = repo.get_account(conn, account["id"])
        row = repo.get_credential(conn, account["id"])
        outbox = conn.execute(
            "SELECT kind, state FROM notification_outbox ORDER BY created_at DESC"
        ).fetchall()
    assert after["auth_status"] == "EXPIRED"
    assert row is not None
    assert outbox and outbox[0]["kind"] == "auth_expired"


def test_12153_marks_expired_and_never_retries(settings, caplog):
    db, cipher, account = _setup(settings, _record(expires_in=60))
    assert keepalive.maybe_run(
        db,
        settings,
        cipher,
        force=True,
        transport=_transport({"code": 12153, "msg": "session expired"}),
    ) == 0
    with db.read() as conn:
        after = repo.get_account(conn, account["id"])
        loaded = credentials.load_cli_auth(conn, cipher, account)
    assert after["auth_status"] == "EXPIRED"
    assert loaded is not None
    assert "old-access-token" not in caplog.text


def test_offline_session_message_marks_expired(settings):
    db, cipher, account = _setup(settings, _record(expires_in=60))
    assert keepalive.maybe_run(
        db,
        settings,
        cipher,
        force=True,
        transport=_transport(
            {"code": 0, "msg": "Offline user session not found"}
        ),
    ) == 0
    with db.read() as conn:
        after = repo.get_account(conn, account["id"])
    assert after["auth_status"] == "EXPIRED"


def test_missing_refresh_token_keeps_valid_and_reminds(settings):
    db, cipher, account = _setup(
        settings, _record(expires_in=60, refresh=None)  # type: ignore[arg-type]
    )
    with db.write() as conn:
        repo.set_setting(
            conn,
            "notification",
            {"mode": "webhook", "webhook_url": "https://hooks.example/notify"},
        )
    settings = replace(settings, webhook_allowlist=("hooks.example",))
    assert keepalive.maybe_run(db, settings, cipher, force=True) == 0
    with db.read() as conn:
        after = repo.get_account(conn, account["id"])
        outbox = conn.execute(
            "SELECT kind FROM notification_outbox ORDER BY created_at DESC"
        ).fetchall()
    assert after["auth_status"] == "VALID"
    assert outbox and outbox[0]["kind"] == "auth_expired"


def test_expired_access_without_refresh_token_marks_expired(settings):
    db, cipher, account = _setup(
        settings, _record(expires_in=-60, refresh=None)  # type: ignore[arg-type]
    )
    assert keepalive.maybe_run(db, settings, cipher, force=True) == 0
    with db.read() as conn:
        after = repo.get_account(conn, account["id"])
    assert after["auth_status"] == "EXPIRED"


def test_keepalive_interval_limits_checks(settings):
    db, cipher, account = _setup(settings, _record(expires_in=60))
    moment = now_ts()
    assert keepalive.maybe_run(db, settings, cipher, now=moment, transport=_transport(_success_body())) == 1
    assert keepalive.maybe_run(db, settings, cipher, now=moment + 60) == 0


def test_network_failure_uses_exponential_backoff(settings):
    db, cipher, account = _setup(settings, _record(expires_in=60))
    moment = now_ts()
    assert keepalive.maybe_run(
        db, settings, cipher, now=moment, transport=_transport({}, status=500)
    ) == 0
    key = "auth_refresh_backoff:" + account["id"]
    with db.read() as conn:
        state = repo.get_setting(conn, key)
    assert state["attempts"] == 1
    assert state["next_at"] == moment + 1800

    assert keepalive.maybe_run(
        db,
        settings,
        cipher,
        now=moment + 60,
        force=True,
        transport=_transport(_success_body()),
    ) == 0
    assert keepalive.maybe_run(
        db,
        settings,
        cipher,
        now=moment + 1801,
        force=True,
        transport=_transport(_success_body()),
    ) == 1
    with db.read() as conn:
        assert repo.get_setting(conn, key) is None


def test_refresh_uses_global_endpoint_for_global_domain():
    from app.adapters import workbuddy_real

    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        assert request.headers["x-refresh-token"] == "old-refresh-token"
        assert request.headers["x-enterprise-id"] == "ent-9"
        assert request.headers["user-agent"] == "CLI/2.63.2 CodeBuddy/2.63.2"
        assert request.content == b"{}"
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "accessToken": "new-access",
                    "refreshToken": "new-refresh",
                    "expiresIn": 3600,
                },
            },
        )

    auth = _record(expires_in=60)
    auth["domain"] = "www.workbuddy.ai"
    auth["enterprise_id"] = "ent-9"
    result = workbuddy_real.refresh(
        "workbuddy_cn", auth, transport=httpx.MockTransport(handler)
    )
    assert result.outcome == "SUCCESS"
    assert seen and seen[0].startswith(
        "https://www.workbuddy.ai/v2/plugin/auth/token/refresh"
    )


def test_manual_refresh_endpoint_returns_no_token(settings, monkeypatch):
    from app.adapters import workbuddy_real
    from tests.helpers import auth_headers, login, make_client

    db, cipher, account = _setup(settings, _record(expires_in=60))
    monkeypatch.setattr(
        workbuddy_real,
        "refresh",
        lambda *args, **kwargs: workbuddy_real.RefreshResult(
            "SUCCESS",
            200,
            None,
            0,
            access_token="new-access-token",
            refresh_token="new-refresh-token",
            expires_at=now_ts() + 3600,
        ),
    )
    client = make_client(settings)
    login(client)
    response = client.post(
        f"/api/v1/accounts/{account['id']}/token/refresh",
        headers=auth_headers(client),
    )
    assert response.status_code == 200, response.text
    assert response.json()["refreshed"] is True
    assert "new-access-token" not in response.text
    with db.read() as conn:
        row = repo.get_credential(conn, account["id"])
        loaded = credentials.load_cli_auth(conn, cipher, account)
    assert int(row["version"]) == 2
    assert loaded["access_token"] == "new-access-token"


def test_manual_refresh_without_refresh_token_is_409(settings):
    db, cipher, account = _setup(settings, _record(expires_in=60, refresh=None))
    from tests.helpers import auth_headers, login, make_client

    client = make_client(settings)
    login(client)
    response = client.post(
        f"/api/v1/accounts/{account['id']}/token/refresh",
        headers=auth_headers(client),
    )
    assert response.status_code == 409
    assert response.json()["code"] == "AUTH_REQUIRED"
