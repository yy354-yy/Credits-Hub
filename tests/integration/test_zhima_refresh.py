"""芝麻（zhima_cn）登录态自动续期：定时扫描 + 网关 401/403 刷新重试。"""
from __future__ import annotations

import base64
import json
from dataclasses import replace

import httpx
import pytest

from app.core.clock import now_ts, to_iso
from app.core.ids import new_account_id
from app.core.security import CredentialCipher
from app.db import repositories as repo
from app.db.connection import Database
from app.services import credentials, gateway as lanes, keepalive, users, zhima_lane
from tests.helpers import auth_headers, login, make_client, prepare


def _jwt(exp: int) -> str:
    payload = base64.urlsafe_b64encode(
        json.dumps({"exp": exp}).encode("utf-8")
    ).rstrip(b"=").decode("ascii")
    return f"eyJhbGciOiJIUzI1NiJ9.{payload}.sig"


def _record(*, access="old-access-token", refresh="old-refresh-token", expires_in=3600):
    return {
        "access_token": access,
        "uid": "13800001111",
        "nickname": "13800001111",
        "domain": "zhima.taiji.com.cn",
        "kind": "SMS",
        "expires_at": now_ts() + expires_in,
        "refresh_token": refresh,
        "refresh_expires_at": None,
    }


def _setup_zhima(settings, record: dict | None = None):
    prepare(settings, seed=True)
    db = Database(settings.db_path)
    cipher = CredentialCipher.from_key_file(settings.key_file)
    with db.write() as conn:
        account_id = new_account_id()
        repo.create_account(
            conn,
            account_id=account_id,
            platform_id="zhima_cn",
            label="芝麻-测试",
            auth_status="VALID",
            enabled=True,
        )
        account = repo.get_account(conn, account_id)
        credentials.store_cli_auth(
            conn, cipher, account=account, record=record or _record()
        )
        repo.update_account(conn, account_id, auth_status="VALID", enabled=1)
        account = repo.get_account(conn, account_id)
    return db, cipher, account


def _refresh_transport(*, access=None, refresh="new-refresh-token", status=200, capture=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if capture is not None:
            capture.append(request)
        if status != 200:
            return httpx.Response(status, json={"code": status})
        token = access or _jwt(now_ts() + 7200)
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {"accessToken": token, "refreshToken": refresh},
            },
        )

    return httpx.MockTransport(handler)


def test_refresh_ignores_http200_business_error(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"code": 0, "status": "error", "message": "refresh token expired"},
        )

    monkeypatch.setattr(zhima_lane, "_client", lambda timeout=120.0, transport=None, **kwargs:
                        httpx.Client(transport=httpx.MockTransport(handler)))
    assert zhima_lane.refresh(_record()) is None


def _network_transport():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection reset", request=request)

    return httpx.MockTransport(handler)


def _gateway_client(settings, db: Database):
    user_id = users.create_user(db, "zm-gw", "password123")
    key = users.issue_key(db, user_id, "zhima-test", channels="zhima")
    client = make_client(settings)
    client.headers["Authorization"] = "Bearer " + key
    return client


class TestScheduledZhimaRefresh:
    def test_within_24h_window_refreshes_and_rotates_tokens(self, settings, caplog):
        new_access = _jwt(now_ts() + 7200)
        db, cipher, account = _setup_zhima(settings, _record(expires_in=12 * 3600))
        capture: list[httpx.Request] = []
        refreshed = keepalive.maybe_run(
            db,
            settings,
            cipher,
            force=True,
            transport=_refresh_transport(access=new_access, capture=capture),
        )
        assert refreshed == 1
        assert capture and capture[0].url.path == "/agent/system/login/token/refresh"
        assert json.loads(capture[0].content) == {"refreshToken": "old-refresh-token"}
        with db.read() as conn:
            loaded = credentials.load_cli_auth(conn, cipher, account)
            row = repo.get_credential(conn, account["id"])
            after = repo.get_account(conn, account["id"])
            audits = repo.list_audit(conn, limit=20)
            blob = bytes(row["ciphertext"])
        assert loaded["access_token"] == new_access
        assert loaded["refresh_token"] == "new-refresh-token"
        assert int(row["version"]) == 2
        assert after["auth_status"] == "VALID"
        assert any(item["action"] == "auth.refresh" for item in audits)
        assert new_access.encode() not in blob
        assert "new-refresh-token" not in caplog.text
        assert "old-refresh-token" not in caplog.text

    def test_already_expired_with_refresh_token_refreshes(self, settings):
        new_access = _jwt(now_ts() + 7200)
        db, cipher, account = _setup_zhima(settings, _record(expires_in=-3600))
        assert keepalive.maybe_run(
            db,
            settings,
            cipher,
            force=True,
            transport=_refresh_transport(access=new_access),
        ) == 1
        with db.read() as conn:
            loaded = credentials.load_cli_auth(conn, cipher, account)
            row = repo.get_credential(conn, account["id"])
            after = repo.get_account(conn, account["id"])
        assert loaded["access_token"] == new_access
        assert loaded["refresh_token"] == "new-refresh-token"
        assert int(row["version"]) == 2
        assert after["auth_status"] == "VALID"

    def test_refresh_failure_marks_expired_with_reason_and_outbox(self, settings):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=60))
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
            transport=_refresh_transport(status=401),
        ) == 0
        with db.read() as conn:
            after = repo.get_account(conn, account["id"])
            row = repo.get_credential(conn, account["id"])
            probe = credentials.probe_record(conn, account["id"])
            outbox = conn.execute(
                "SELECT kind, payload_json FROM notification_outbox ORDER BY created_at DESC"
            ).fetchall()
            audits = repo.list_audit(conn, limit=20)
        assert after["auth_status"] == "EXPIRED"
        assert row is not None
        assert probe is not None
        assert probe["outcome"] == "AUTH_REQUIRED"
        assert "手机号" in (probe["safe_reason"] or "")
        assert outbox and outbox[0]["kind"] == "auth_expired"
        assert "手机号" in outbox[0]["payload_json"]
        assert any(
            item["action"] == "auth.expire" and "手机号" in (item.get("safe_detail") or "")
            for item in audits
        )
        client = make_client(settings)
        login(client)
        payload = client.get(
            f"/api/v1/accounts/{account['id']}/authorization/status"
        ).json()
        assert payload["auto_refresh"] is False
        assert payload["auth_status"] == "EXPIRED"
        assert payload["last_probe_result"]["outcome"] == "AUTH_REQUIRED"
        assert "手机号" in (payload["last_probe_result"]["safe_reason"] or "")

    def test_transient_network_failure_keeps_valid_and_backs_off(self, settings):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=60))
        moment = now_ts()
        assert keepalive.maybe_run(
            db,
            settings,
            cipher,
            now=moment,
            force=True,
            transport=_network_transport(),
        ) == 0
        with db.read() as conn:
            after = repo.get_account(conn, account["id"])
            row = repo.get_credential(conn, account["id"])
            outbox = conn.execute(
                "SELECT kind FROM notification_outbox"
            ).fetchall()
            state = repo.get_setting(
                conn, "auth_refresh_backoff:" + account["id"]
            )
        assert after["auth_status"] == "VALID"
        assert int(row["version"]) == 1
        assert not outbox
        assert state == {"attempts": 1, "next_at": moment + 1800}

        new_access = _jwt(now_ts() + 7200)
        assert keepalive.maybe_run(
            db,
            settings,
            cipher,
            now=moment + 1801,
            force=True,
            transport=_refresh_transport(access=new_access),
        ) == 1
        with db.read() as conn:
            after = repo.get_account(conn, account["id"])
            loaded = credentials.load_cli_auth(conn, cipher, account)
            state = repo.get_setting(
                conn, "auth_refresh_backoff:" + account["id"]
            )
        assert after["auth_status"] == "VALID"
        assert loaded["access_token"] == new_access
        assert state is None

    def test_upstream_5xx_keeps_valid_and_backs_off(self, settings):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=60))
        assert keepalive.maybe_run(
            db,
            settings,
            cipher,
            force=True,
            transport=_refresh_transport(status=503),
        ) == 0
        with db.read() as conn:
            after = repo.get_account(conn, account["id"])
            row = repo.get_credential(conn, account["id"])
            probe = credentials.probe_record(conn, account["id"])
        assert after["auth_status"] == "VALID"
        assert int(row["version"]) == 1
        assert probe is None

    def test_business_busy_response_keeps_valid(self, settings):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=60))

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={"code": 500, "status": "error", "message": "系统繁忙"},
            )

        assert keepalive.maybe_run(
            db,
            settings,
            cipher,
            force=True,
            transport=httpx.MockTransport(handler),
        ) == 0
        with db.read() as conn:
            after = repo.get_account(conn, account["id"])
        assert after["auth_status"] == "VALID"

    def test_outside_24h_window_is_skipped(self, settings):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=10 * 86400))

        def forbidden(request):  # pragma: no cover
            raise AssertionError("refresh must not be called outside the window")

        assert keepalive.maybe_run(
            db,
            settings,
            cipher,
            force=True,
            transport=httpx.MockTransport(forbidden),
        ) == 0
        with db.read() as conn:
            row = repo.get_credential(conn, account["id"])
        assert int(row["version"]) == 1

    def test_expired_without_refresh_token_marks_expired(self, settings):
        db, cipher, account = _setup_zhima(
            settings, _record(expires_in=-60, refresh=None)  # type: ignore[arg-type]
        )
        assert keepalive.maybe_run(db, settings, cipher, force=True) == 0
        with db.read() as conn:
            after = repo.get_account(conn, account["id"])
            probe = credentials.probe_record(conn, account["id"])
        assert after["auth_status"] == "EXPIRED"
        assert probe is not None and "手机号" in (probe["safe_reason"] or "")
        client = make_client(settings)
        login(client)
        payload = client.get(
            f"/api/v1/accounts/{account['id']}/authorization/status"
        ).json()
        assert payload["auto_refresh"] is False
        assert payload["auth_status"] == "EXPIRED"
        assert "手机号" in (payload["last_probe_result"]["safe_reason"] or "")

    def test_short_lived_token_is_auto_refreshable_and_status_syncs_new_expiry(
        self, settings
    ):
        # 短有效期（10 分钟）但带 refreshToken：状态接口标记可自动续期；
        # 定时刷新成功后，同一接口返回新的 expires_at 且仍为健康可续期。
        new_exp = now_ts() + 7200
        db, cipher, account = _setup_zhima(
            settings, _record(expires_in=600)
        )
        with db.read() as conn:
            short_exp = int(repo.get_credential(conn, account["id"])["expires_at"])
        client = make_client(settings)
        login(client)
        before = client.get(
            f"/api/v1/accounts/{account['id']}/authorization/status"
        ).json()
        assert before["auth_status"] == "VALID"
        assert before["auto_refresh"] is True
        assert before["expires_at"] == to_iso(short_exp)

        refreshed = keepalive.maybe_run(
            db,
            settings,
            cipher,
            force=True,
            transport=_refresh_transport(access=_jwt(new_exp)),
        )
        assert refreshed == 1
        after = client.get(
            f"/api/v1/accounts/{account['id']}/authorization/status"
        ).json()
        assert after["auth_status"] == "VALID"
        assert after["auto_refresh"] is True
        assert after["expires_at"] == to_iso(new_exp)
        assert after["expires_at"] != before["expires_at"]

    def test_valid_zhima_without_refresh_token_is_not_auto_refreshable(self, settings):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=600))
        client = make_client(settings)
        login(client)
        payload = client.get(
            f"/api/v1/accounts/{account['id']}/authorization/status"
        ).json()
        assert payload["auto_refresh"] is True
        # 去掉 refreshToken 后不能再声称会自动续期。
        with db.write() as conn:
            credentials.store_cli_auth(
                conn,
                cipher,
                account=account,
                record=_record(expires_in=600, refresh=None),  # type: ignore[arg-type]
            )
            repo.update_account(conn, account["id"], auth_status="VALID")
        payload = client.get(
            f"/api/v1/accounts/{account['id']}/authorization/status"
        ).json()
        assert payload["auth_status"] == "VALID"
        assert payload["auto_refresh"] is False

    def test_other_channel_is_never_marked_auto_refresh(self, settings):
        prepare(settings, seed=True)
        db = Database(settings.db_path)
        cipher = CredentialCipher.from_key_file(settings.key_file)
        with db.write() as conn:
            account_id = new_account_id()
            repo.create_account(
                conn,
                account_id=account_id,
                platform_id="workbuddy_cn",
                label="WB-测试",
                auth_status="VALID",
                enabled=True,
            )
            account = repo.get_account(conn, account_id)
            credentials.store_cli_auth(
                conn,
                cipher,
                account=account,
                record={
                    **_record(expires_in=600),
                    "domain": "copilot.tencent.com",
                    "refresh_expires_at": now_ts() + 30 * 86400,
                },
            )
            repo.update_account(conn, account_id, auth_status="VALID")
        client = make_client(settings)
        login(client)
        payload = client.get(
            f"/api/v1/accounts/{account_id}/authorization/status"
        ).json()
        assert payload["auth_status"] == "VALID"
        assert payload["auto_refresh"] is False

    def test_manual_account_token_refresh_rotates_zhima_credentials(self, settings, monkeypatch):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=-60))
        monkeypatch.setattr(
            zhima_lane,
            "refresh",
            lambda record, transport=None: {
                "access_token": "new-access-token",
                "refresh_token": "new-refresh-token",
                "expires_at": now_ts() + 7200,
            },
        )
        client = make_client(settings)
        login(client)
        response = client.post(
            f"/api/v1/accounts/{account['id']}/token/refresh",
            headers=auth_headers(client),
        )
        assert response.status_code == 200, response.text
        assert response.json()["refreshed"] is True
        assert response.json()["expires_at"]
        assert "new-access-token" not in response.text
        assert "new-refresh-token" not in response.text
        with db.read() as conn:
            loaded = credentials.load_cli_auth(conn, cipher, account)
            row = repo.get_credential(conn, account["id"])
            after = repo.get_account(conn, account["id"])
        assert loaded["access_token"] == "new-access-token"
        assert loaded["refresh_token"] == "new-refresh-token"
        assert int(row["version"]) == 2
        assert after["auth_status"] == "VALID"

    def test_manual_account_token_refresh_failure_marks_expired(self, settings, monkeypatch):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=-60))
        monkeypatch.setattr(zhima_lane, "refresh", lambda record, transport=None: None)
        client = make_client(settings)
        login(client)
        response = client.post(
            f"/api/v1/accounts/{account['id']}/token/refresh",
            headers=auth_headers(client),
        )
        assert response.status_code == 409
        assert response.json()["code"] == "AUTH_REQUIRED"
        with db.read() as conn:
            after = repo.get_account(conn, account["id"])
            row = repo.get_credential(conn, account["id"])
            probe = credentials.probe_record(conn, account["id"])
        assert after["auth_status"] == "EXPIRED"
        assert row is not None and int(row["version"]) == 1
        assert probe is not None and "手机号" in (probe["safe_reason"] or "")


    def test_manual_refresh_transient_failure_keeps_valid(self, settings, monkeypatch):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=-60))

        def transient(record, **kwargs):
            raise zhima_lane.ZhimaError(
                503, "芝麻续期连接中断，稍后自动重试", kind="transient"
            )

        monkeypatch.setattr(zhima_lane, "refresh", transient)
        client = make_client(settings)
        login(client)
        response = client.post(
            f"/api/v1/accounts/{account['id']}/token/refresh",
            headers=auth_headers(client),
        )
        assert response.status_code == 503
        assert response.json()["code"] == "UPSTREAM"
        assert "稍后自动重试" in response.json()["message"]
        with db.read() as conn:
            after = repo.get_account(conn, account["id"])
            row = repo.get_credential(conn, account["id"])
            probe = credentials.probe_record(conn, account["id"])
        assert after["auth_status"] == "VALID"
        assert int(row["version"]) == 1
        assert probe is None


def _ok_chat(token, body):
    return (
        {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "model": "deepseek-v4.1-flash",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "ok"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        },
        {"prompt_tokens": 3, "completion_tokens": 2},
    )


class TestGatewayZhimaRefreshRetry:
    def test_401_refreshes_persists_and_retries_success(self, settings, monkeypatch):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=-60))
        seen: list[str] = []

        async def fake_chat(token, body, *, client=None):
            seen.append(token)
            if token == "old-access-token":
                raise zhima_lane.ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")
            return _ok_chat(token, body)

        async def fake_refresh(record, *, client=None):
            return {
                "access_token": "new-access-token",
                "refresh_token": "new-refresh-token",
                "uid": record.get("uid"),
                "nickname": record.get("nickname"),
                "domain": record.get("domain"),
                "kind": record.get("kind"),
                "expires_at": now_ts() + 7200,
            }

        monkeypatch.setattr(zhima_lane, "achat", fake_chat)
        monkeypatch.setattr(zhima_lane, "arefresh", fake_refresh)
        with _gateway_client(settings, db) as client:
            response = client.post(
                "/v1/chat/completions",
                json={
                    "model": "zhima/deepseek-v4.1-flash",
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
        assert response.status_code == 200, response.text
        assert response.json()["choices"][0]["message"]["content"] == "ok"
        assert seen == ["old-access-token", "new-access-token"]
        with db.read() as conn:
            loaded = credentials.load_cli_auth(conn, cipher, account)
            row = repo.get_credential(conn, account["id"])
            after = repo.get_account(conn, account["id"])
        assert loaded["access_token"] == "new-access-token"
        assert loaded["refresh_token"] == "new-refresh-token"
        assert int(row["version"]) == 2
        assert after["auth_status"] == "VALID"

    def test_retry_still_401_reports_auth_required_and_expires_account(self, settings, monkeypatch):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=-60))
        seen: list[str] = []

        async def fake_chat(token, body, *, client=None):
            seen.append(token)
            raise zhima_lane.ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")

        async def fake_refresh(record, *, client=None):
            return {
                "access_token": "new-access-token",
                "refresh_token": "new-refresh-token",
                "expires_at": now_ts() + 7200,
            }

        monkeypatch.setattr(zhima_lane, "achat", fake_chat)
        monkeypatch.setattr(zhima_lane, "arefresh", fake_refresh)
        with _gateway_client(settings, db) as client:
            response = client.post(
                "/v1/chat/completions",
                json={
                    "model": "zhima/deepseek-v4.1-flash",
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
        assert response.status_code == 401
        assert response.json()["error"]["type"] == "AUTH_REQUIRED"
        assert "手机号" in response.json()["error"]["message"]
        assert seen == ["old-access-token", "new-access-token"]
        with db.read() as conn:
            after = repo.get_account(conn, account["id"])
            row = repo.get_credential(conn, account["id"])
            probe = credentials.probe_record(conn, account["id"])
        assert after["auth_status"] == "EXPIRED"
        assert int(row["version"]) == 2
        assert probe is not None and probe["outcome"] == "AUTH_REQUIRED"
        assert "手机号" in (probe["safe_reason"] or "")

    def test_refresh_failure_on_401_reports_auth_required(self, settings, monkeypatch):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=-60))

        async def fake_chat(token, body, *, client=None):
            raise zhima_lane.ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")

        async def fake_refresh(record, *, client=None):
            return None

        monkeypatch.setattr(zhima_lane, "achat", fake_chat)
        monkeypatch.setattr(zhima_lane, "arefresh", fake_refresh)
        with _gateway_client(settings, db) as client:
            response = client.post(
                "/v1/chat/completions",
                json={
                    "model": "zhima/deepseek-v4.1-flash",
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
        assert response.status_code == 401
        assert response.json()["error"]["type"] == "AUTH_REQUIRED"
        with db.read() as conn:
            after = repo.get_account(conn, account["id"])
            row = repo.get_credential(conn, account["id"])
        assert after["auth_status"] == "EXPIRED"
        assert int(row["version"]) == 1

    def test_refresh_transient_failure_on_401_keeps_valid(self, settings, monkeypatch):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=-60))

        async def fake_chat(token, body, *, client=None):
            raise zhima_lane.ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")

        async def fake_refresh(record, *, client=None):
            raise zhima_lane.ZhimaError(
                503, "芝麻续期连接中断（ReadError），稍后自动重试", kind="transient"
            )

        monkeypatch.setattr(zhima_lane, "achat", fake_chat)
        monkeypatch.setattr(zhima_lane, "arefresh", fake_refresh)
        with _gateway_client(settings, db) as client:
            response = client.post(
                "/v1/chat/completions",
                json={
                    "model": "zhima/deepseek-v4.1-flash",
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
        assert response.status_code == 503
        assert response.json()["error"]["type"] == "UPSTREAM"
        assert "稍后自动重试" in response.json()["error"]["message"]
        with db.read() as conn:
            after = repo.get_account(conn, account["id"])
            row = repo.get_credential(conn, account["id"])
            probe = credentials.probe_record(conn, account["id"])
        assert after["auth_status"] == "VALID"
        assert int(row["version"]) == 1
        assert probe is None

    def test_stream_401_refreshes_and_retries_success(self, settings, monkeypatch):
        db, cipher, account = _setup_zhima(settings, _record(expires_in=-60))
        seen: list[str] = []

        async def fake_stream(token, body, *, client=None):
            seen.append(token)
            if token == "old-access-token":
                raise zhima_lane.ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")
            yield b'data: {"choices":[{"index":0,"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\n'
            yield b"data: [DONE]\n\n"

        async def fake_refresh(record, *, client=None):
            return {
                "access_token": "new-access-token",
                "refresh_token": "new-refresh-token",
                "expires_at": now_ts() + 7200,
            }

        monkeypatch.setattr(zhima_lane, "astream", fake_stream)
        monkeypatch.setattr(zhima_lane, "arefresh", fake_refresh)
        with _gateway_client(settings, db) as client:
            response = client.post(
                "/v1/chat/completions",
                json={
                    "model": "zhima/deepseek-v4.1-flash",
                    "stream": True,
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
        assert response.status_code == 200, response.text
        assert "ok" in response.text
        assert seen == ["old-access-token", "new-access-token"]
        with db.read() as conn:
            loaded = credentials.load_cli_auth(conn, cipher, account)
            row = repo.get_credential(conn, account["id"])
        assert loaded["access_token"] == "new-access-token"
        assert int(row["version"]) == 2
