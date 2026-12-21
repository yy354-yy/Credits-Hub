"""M16: CONTRACT §12.1 login sessions (server-side token exchange)."""
from __future__ import annotations

import base64
import json

import httpx
import pytest

from app.core.security import CredentialCipher
from app.db import repositories as repo
from app.db.connection import Database
from app.services import credentials, login_sessions
from tests.helpers import auth_headers, login, make_client, prepare

AUTH_URL = "https://copilot.tencent.com/auth?state=up-1"
ACCESS = "tok-secret-value"
REFRESH = "rt-secret-value"


def _transport(*, token_ready=True, uid="user-9999", nickname="扫码号"):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v2/plugin/auth/state":
            return httpx.Response(
                200,
                json={"code": 0, "data": {"state": "up-1", "authUrl": AUTH_URL}},
            )
        if path == "/v2/plugin/auth/token":
            if not token_ready:
                return httpx.Response(200, json={"code": 10001, "msg": "pending"})
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "accessToken": ACCESS,
                        "refreshToken": REFRESH,
                        "expiresAt": 1900000000,
                    },
                },
            )
        if path == "/v2/plugin/login/account":
            return httpx.Response(
                200,
                json={"code": 0, "data": {"uid": uid, "nickname": nickname}},
            )
        raise AssertionError(f"unexpected path {path}")

    return httpx.MockTransport(handler)


def _client(settings):
    prepare(settings, seed=True)
    client = make_client(settings)
    login(client)
    return client, auth_headers(client)


def test_create_session_is_pending_and_new_session_cancels_old(settings, monkeypatch):
    monkeypatch.setattr(login_sessions, "_TRANSPORT", _transport(token_ready=False))
    client, headers = _client(settings)
    first = client.post(
        "/api/v1/auth/sessions",
        json={"platform_id": "workbuddy_cn", "region": "CN"},
        headers=headers,
    )
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["state"] == "PENDING"
    assert body["auth_url"] == AUTH_URL
    assert body["poll_after_ms"] == 1500
    assert body["account"] is None
    assert ACCESS not in first.text and REFRESH not in first.text

    second = client.post(
        "/api/v1/auth/sessions",
        json={"platform_id": "workbuddy_cn", "region": "CN"},
        headers=headers,
    )
    assert second.status_code == 201, second.text
    old = client.get(f"/api/v1/auth/sessions/{body['id']}", headers=headers)
    assert old.status_code == 200
    assert old.json()["state"] == "CANCELED"


def test_authorized_session_creates_account_and_hides_tokens(settings, monkeypatch):
    monkeypatch.setattr(login_sessions, "_TRANSPORT", _transport())
    client, headers = _client(settings)
    created = client.post(
        "/api/v1/auth/sessions",
        json={"platform_id": "workbuddy_cn", "region": "CN"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]

    polled = client.get(f"/api/v1/auth/sessions/{session_id}", headers=headers)
    assert polled.status_code == 200, polled.text
    payload = polled.json()
    assert payload["state"] == "AUTHORIZED"
    assert payload["account"]["label"] == "扫码号"
    assert payload["account"]["masked_uid"] == "***9999"
    assert ACCESS not in polled.text and REFRESH not in polled.text

    db = Database(settings.db_path)
    cipher = CredentialCipher.from_key_file(settings.key_file)
    with db.read() as conn:
        account = repo.get_account(conn, payload["account"]["id"])
        assert account is not None and account["auth_status"] == "VALID"
        row = repo.get_credential(conn, account["id"])
        loaded = credentials.load_cli_auth(conn, cipher, account)
        blob = bytes(row["ciphertext"])
    assert loaded["uid"] == "user-9999"
    assert loaded["access_token"] == ACCESS
    assert b"tok-secret-value" not in blob
    assert b"rt-secret-value" not in blob

    listing = client.get("/api/v1/accounts", headers=headers)
    assert listing.status_code == 200
    assert account["label"] in listing.text


def test_snake_case_token_fields_are_accepted(settings, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/plugin/auth/state":
            return httpx.Response(
                200, json={"code": 0, "data": {"state": "up-1", "auth_url": AUTH_URL}}
            )
        if request.url.path == "/v2/plugin/auth/token":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "access_token": ACCESS,
                        "refresh_token": REFRESH,
                        "expires_in": 3600,
                    },
                },
            )
        if request.url.path == "/v2/plugin/login/account":
            return httpx.Response(
                200, json={"code": 0, "data": {"uid": "user-9999", "nickname": "扫码号"}}
            )
        raise AssertionError(request.url.path)

    monkeypatch.setattr(login_sessions, "_TRANSPORT", httpx.MockTransport(handler))
    client, headers = _client(settings)
    created = client.post(
        "/api/v1/auth/sessions",
        json={"platform_id": "workbuddy_cn", "region": "CN"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    payload = client.get(
        f"/api/v1/auth/sessions/{created.json()['id']}", headers=headers
    ).json()
    assert payload["state"] == "AUTHORIZED"
    db = Database(settings.db_path)
    cipher = CredentialCipher.from_key_file(settings.key_file)
    with db.read() as conn:
        account = repo.get_account(conn, payload["account"]["id"])
        loaded = credentials.load_cli_auth(conn, cipher, account)
    assert loaded["access_token"] == ACCESS
    assert loaded["refresh_token"] == REFRESH
    assert loaded["expires_at"] is not None


def test_bound_login_uid_mismatch_fails_without_overwrite(settings, monkeypatch):
    prepare(settings, seed=True)
    db = Database(settings.db_path)
    cipher = CredentialCipher.from_key_file(settings.key_file)
    with db.write() as conn:
        account = repo.get_account_by_label(conn, "workbuddy_cn", "测试-WorkBuddy-1")
        credentials.store_cli_auth(
            conn,
            cipher,
            account=account,
            record={
                "access_token": "old-token",
                "uid": "user-A",
                "nickname": "旧号",
                "domain": "www.codebuddy.cn",
                "expires_at": 1900000000,
                "refresh_token": "old-refresh",
            },
        )
        repo.update_account(conn, account["id"], auth_status="VALID")
    monkeypatch.setattr(login_sessions, "_TRANSPORT", _transport(uid="user-B"))
    client = make_client(settings)
    login(client)
    headers = auth_headers(client)
    created = client.post(f"/api/v1/accounts/{account['id']}/login", headers=headers)
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]
    polled = client.get(f"/api/v1/auth/sessions/{session_id}", headers=headers).json()
    assert polled["state"] == "FAILED"
    assert "账号不匹配" in (polled["safe_reason"] or "")

    with db.read() as conn:
        loaded = credentials.load_cli_auth(conn, cipher, account)
    assert loaded["uid"] == "user-A"
    assert loaded["access_token"] == "old-token"


def test_cancel_pending_session_creates_no_account(settings, monkeypatch):
    monkeypatch.setattr(login_sessions, "_TRANSPORT", _transport(token_ready=False))
    client, headers = _client(settings)
    created = client.post(
        "/api/v1/auth/sessions",
        json={"platform_id": "workbuddy_cn", "region": "CN"},
        headers=headers,
    )
    session_id = created.json()["id"]
    assert client.delete(f"/api/v1/auth/sessions/{session_id}", headers=headers).status_code == 204
    db = Database(settings.db_path)
    with db.read() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM accounts WHERE label='扫码号'"
        ).fetchone()[0]
    assert count == 0
    assert client.get(f"/api/v1/auth/sessions/{session_id}", headers=headers).json()["state"] == "CANCELED"


@pytest.mark.parametrize("platform_id", ["workbuddy_cn", "workbuddy_intl"])
def test_global_region_uses_global_base(settings, monkeypatch, platform_id):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host or "")
        if request.url.path == "/v2/plugin/auth/state":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "state": "up-1",
                        "authUrl": "https://www.workbuddy.ai/auth?state=up-1",
                    },
                },
            )
        if request.url.path == "/v2/plugin/auth/token":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"accessToken": ACCESS, "refreshToken": REFRESH},
                },
            )
        if request.url.path == "/v2/plugin/login/account":
            return httpx.Response(
                200, json={"code": 0, "data": {"uid": "user-9999", "nickname": "扫码号"}}
            )
        raise AssertionError(request.url.path)

    monkeypatch.setattr(login_sessions, "_TRANSPORT", httpx.MockTransport(handler))
    client, headers = _client(settings)
    created = client.post(
        "/api/v1/auth/sessions",
        json={"platform_id": platform_id, "region": "GLOBAL" if platform_id == "workbuddy_cn" else "CN"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    assert created.json()["auth_url"].startswith("https://www.workbuddy.ai/")
    payload = client.get(
        f"/api/v1/auth/sessions/{created.json()['id']}", headers=headers
    ).json()
    assert payload["state"] == "AUTHORIZED"
    assert set(seen) == {"www.workbuddy.ai"}

    db = Database(settings.db_path)
    cipher = CredentialCipher.from_key_file(settings.key_file)
    with db.read() as conn:
        account = repo.get_account(conn, payload["account"]["id"])
        loaded = credentials.load_cli_auth(conn, cipher, account)
    assert account["platform_id"] == "workbuddy_intl"
    assert loaded["domain"] == "www.workbuddy.ai"


def test_upstream_network_failure_is_503(settings, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    monkeypatch.setattr(login_sessions, "_TRANSPORT", httpx.MockTransport(handler))
    client, headers = _client(settings)
    response = client.post(
        "/api/v1/auth/sessions",
        json={"platform_id": "workbuddy_cn", "region": "CN"},
        headers=headers,
    )
    assert response.status_code == 503
    assert response.json()["code"] == "CONTRACT_NOT_VERIFIED"


def _jwt(payload: dict) -> str:
    def part(value: dict) -> str:
        raw = json.dumps(value, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    return f"{part({'alg': 'none'})}.{part(payload)}.sig"


def test_auth_state_and_account_field_fallbacks(settings, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v2/plugin/auth/state":
            return httpx.Response(200, json={"code": 0, "data": {"State": "up-1"}})
        if path == "/v2/plugin/auth/token":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "accessToken": ACCESS,
                        "refreshToken": REFRESH,
                        "expiresIn": 3600,
                    },
                },
            )
        if path == "/v2/plugin/login/account":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"UID": "uid-caps", "Nickname": "大写号", "EnterpriseID": "ent-1"},
                },
            )
        raise AssertionError(path)

    monkeypatch.setattr(login_sessions, "_TRANSPORT", httpx.MockTransport(handler))
    client, headers = _client(settings)
    created = client.post(
        "/api/v1/auth/sessions",
        json={"platform_id": "workbuddy_cn", "region": "CN"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    assert (
        created.json()["auth_url"]
        == "https://copilot.tencent.com/login?state=up-1&platform=CLI"
    )
    payload = client.get(
        f"/api/v1/auth/sessions/{created.json()['id']}", headers=headers
    ).json()
    assert payload["state"] == "AUTHORIZED"
    assert payload["account"]["label"] == "大写号"

    db = Database(settings.db_path)
    cipher = CredentialCipher.from_key_file(settings.key_file)
    with db.read() as conn:
        account = repo.get_account(conn, payload["account"]["id"])
        loaded = credentials.load_cli_auth(conn, cipher, account)
    assert loaded["uid"] == "uid-caps"
    assert loaded["enterprise_id"] == "ent-1"
    assert account["live_enabled"] == 1


def test_account_endpoint_failure_falls_back_to_jwt_uid(settings, monkeypatch):
    access = _jwt({"uid": "jwt-user", "exp": 1900000000})

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v2/plugin/auth/state":
            return httpx.Response(
                200, json={"code": 0, "data": {"state": "up-1", "authUrl": AUTH_URL}}
            )
        if path == "/v2/plugin/auth/token":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "access_token": access,
                        "refresh_token": REFRESH,
                        "expires_in": 3600,
                    },
                },
            )
        if path == "/v2/plugin/login/account":
            return httpx.Response(500, json={"code": 500, "msg": "busy"})
        raise AssertionError(path)

    monkeypatch.setattr(login_sessions, "_TRANSPORT", httpx.MockTransport(handler))
    client, headers = _client(settings)
    created = client.post(
        "/api/v1/auth/sessions",
        json={"platform_id": "workbuddy_cn", "region": "CN"},
        headers=headers,
    )
    payload = client.get(
        f"/api/v1/auth/sessions/{created.json()['id']}", headers=headers
    ).json()
    assert payload["state"] == "AUTHORIZED"
    assert payload["account"]["label"] == "User-jwt-user"


def test_global_status_stays_on_international_host():
    from app.adapters import live_dispatch
    calls = []
    def respond(request):
        calls.append(request.url.host)
        return httpx.Response(401)
    result = live_dispatch.probe("workbuddy_intl", {"domain": "www.workbuddy.ai", "access_token": "test"},
                                 httpx.MockTransport(respond))
    assert calls == ["www.workbuddy.ai"]
    assert result.outcome == "AUTH_REQUIRED"
    assert live_dispatch.supports_balance("workbuddy_intl")
