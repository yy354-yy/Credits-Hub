"""Account login flows must write ownership at creation and stay user-scoped.

Regression tests for the P0 "normal user configures an account but cannot see
or manage it" bug: accounts created by QR/device/sync logins were ownerless
(owner_user_id NULL) until a best-effort claim in the polling endpoint, so
background scheduler completion, failed imports and shared/private uid reuse
left private accounts invisible to their owner and visible only to admins.
"""
from __future__ import annotations

import json

import httpx

from app.db import repositories as repo
from app.services import credentials, login_sessions, provider_login, zhima_lane
from app.services.users import create_user
from tests.helpers import auth_headers, login

PASSWORD = "test-password-123"
ADMIN_PASSWORD = "password123"


def _switch(client, username: str, password: str) -> None:
    login(client, username, password)
    client.headers.update(auth_headers(client))


def _minimax_status_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "agent.minimax.cn"
        return httpx.Response(
            200,
            json={
                "base_resp": {"status_code": 0},
                "data": {"days": [{"is_today": False, "status": 3, "day_no": 4}]},
            },
        )

    return httpx.MockTransport(handler)


def _minimax_import_payload(uid: str, token: str) -> dict:
    return {
        "platform_id": "minimax_cn",
        "method": "IMPORT",
        "payload": {
            "auth_json": json.dumps(
                {
                    "records": {
                        "com.minimax.code": {
                            "accessToken": token,
                            "userId": uid,
                        }
                    }
                }
            )
        },
    }


def _workbuddy_transport(uid: str, nickname: str) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v2/plugin/auth/state":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "state": "up-1",
                        "authUrl": "https://copilot.tencent.com/auth?state=up-1",
                    },
                },
            )
        if path == "/v2/plugin/auth/token":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "accessToken": "wb-access-token",
                        "refreshToken": "wb-refresh-token",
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


def _minimax_device_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/oauth2/device/code":
            return httpx.Response(
                200,
                json={
                    "device_code": "dev-code-1",
                    "user_code": "ABCD-EFGH",
                    "verification_uri_complete": "https://account.minimax.cn/device?user_code=ABCD-EFGH",
                    "expires_in": 600,
                    "interval": 3,
                },
            )
        if path == "/oauth2/token":
            return httpx.Response(
                200,
                json={
                    "access_token": "mmoat_device",
                    "refresh_token": "mmort_device",
                    "expires_in": 3600,
                },
            )
        if path == "/matrix/api/v1/user/profile":
            return httpx.Response(
                200,
                json={
                    "base_resp": {"status_code": 0},
                    "user_id": "mm-uid-9",
                    "user_name": "MiniMax 用户",
                },
            )
        if path == "/minimax-cloud/api/v1/signin/status":
            return httpx.Response(
                200,
                json={
                    "base_resp": {"status_code": 0},
                    "data": {"days": [{"is_today": False, "status": 3, "day_no": 4}]},
                },
            )
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    return httpx.MockTransport(handler)


def test_normal_user_login_creates_owned_manageable_account(client, monkeypatch):
    db = client.app.state.db
    alice = create_user(db, "alice", PASSWORD)
    create_user(db, "bob", PASSWORD)
    monkeypatch.setattr(provider_login, "_TRANSPORT", _minimax_status_transport())

    _switch(client, "alice", PASSWORD)
    response = client.post(
        "/api/v1/auth/sessions",
        json=_minimax_import_payload("minimax-alice-uid", "alice-secret"),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "AUTHORIZED", body
    account_id = body["account"]["id"]

    # Ownership is written at creation time, not only by a later claim.
    with db.read() as conn:
        assert repo.get_account(conn, account_id)["owner_user_id"] == alice

    items = client.get("/api/v1/accounts").json()["items"]
    assert [item["id"] for item in items] == [account_id]
    grouped = client.get("/api/v1/accounts/grouped").json()
    assert {item["id"] for item in grouped["items"]} == {account_id}

    # Owner can edit, enable, schedule, validate and revoke/delete.
    edited = client.patch(
        f"/api/v1/accounts/{account_id}",
        json={"label": "Alice MiniMax", "enabled": True},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["label"] == "Alice MiniMax"
    schedule = {
        "timezone": "Asia/Shanghai",
        "local_time": "09:00",
        "fallback_time": "09:30",
        "window_start": "08:00",
        "window_end": "23:59",
        "enabled": True,
    }
    updated_schedule = client.put(
        f"/api/v1/accounts/{account_id}/schedule", json=schedule
    )
    assert updated_schedule.status_code == 200, updated_schedule.text
    assert client.get(f"/api/v1/accounts/{account_id}/schedule").status_code == 200
    assert client.get(
        f"/api/v1/accounts/{account_id}/authorization/status"
    ).status_code == 200
    assert client.post(f"/api/v1/accounts/{account_id}/validate").status_code == 202

    # Another normal user cannot see or manage Alice's private account.
    _switch(client, "bob", PASSWORD)
    assert client.get("/api/v1/accounts").json()["items"] == []
    assert client.get("/api/v1/accounts/grouped").json()["items"] == []
    assert client.patch(
        f"/api/v1/accounts/{account_id}", json={"enabled": False}
    ).status_code == 403
    assert client.put(
        f"/api/v1/accounts/{account_id}/schedule", json=schedule
    ).status_code == 403
    assert client.post(f"/api/v1/accounts/{account_id}/validate").status_code == 403
    assert client.delete(f"/api/v1/accounts/{account_id}").status_code == 403

    # Admin sees every account (own shared pool + Alice's private) and can manage.
    _switch(client, "admin", ADMIN_PASSWORD)
    admin_ids = {
        item["id"]
        for item in client.get("/api/v1/accounts?limit=100").json()["items"]
    }
    assert account_id in admin_ids
    assert client.patch(
        f"/api/v1/accounts/{account_id}", json={"enabled": False}
    ).status_code == 200

    # Alice can still delete her own account after admin edits it.
    _switch(client, "alice", PASSWORD)
    assert client.delete(f"/api/v1/accounts/{account_id}").status_code == 204


def test_workbuddy_qr_owner_and_session_isolation(client, monkeypatch):
    db = client.app.state.db
    alice = create_user(db, "alice", PASSWORD)
    create_user(db, "bob", PASSWORD)
    monkeypatch.setattr(
        login_sessions, "_TRANSPORT", _workbuddy_transport("wb-uid-alice", "Alice 扫码号")
    )

    _switch(client, "alice", PASSWORD)
    created = client.post(
        "/api/v1/auth/sessions",
        json={"platform_id": "workbuddy_cn", "region": "CN"},
    )
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]
    assert login_sessions.session_owner(db, session_id) == alice

    # Bob cannot poll Alice's login session.
    _switch(client, "bob", PASSWORD)
    assert client.get(f"/api/v1/auth/sessions/{session_id}").status_code == 404

    _switch(client, "alice", PASSWORD)
    done = client.get(f"/api/v1/auth/sessions/{session_id}")
    assert done.status_code == 200, done.text
    payload = done.json()
    assert payload["state"] == "AUTHORIZED", payload
    account_id = payload["account"]["id"]
    with db.read() as conn:
        assert repo.get_account(conn, account_id)["owner_user_id"] == alice

    alice_ids = {item["id"] for item in client.get("/api/v1/accounts").json()["items"]}
    assert alice_ids == {account_id}
    _switch(client, "bob", PASSWORD)
    assert client.get("/api/v1/accounts").json()["items"] == []


def test_background_scan_assigns_account_to_initiating_user(client, monkeypatch):
    db = client.app.state.db
    cipher = client.app.state.cipher
    alice = create_user(db, "alice", PASSWORD)
    create_user(db, "bob", PASSWORD)
    monkeypatch.setattr(provider_login, "_TRANSPORT", _minimax_device_transport())

    _switch(client, "alice", PASSWORD)
    created = client.post(
        "/api/v1/auth/sessions",
        json={"platform_id": "minimax_cn", "method": "DEVICE_CODE", "payload": {}},
    )
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]
    assert created.json()["state"] == "PENDING"

    # Let the background scheduler's throttled scan run without any GET poll.
    with db.write() as conn:
        conn.execute(
            "UPDATE auth_sessions SET updated_at=updated_at-10 WHERE id=?",
            (session_id,),
        )
    assert login_sessions.scan(db, cipher) >= 1

    with db.read() as conn:
        session = conn.execute(
            "SELECT * FROM auth_sessions WHERE id=?", (session_id,)
        ).fetchone()
        assert session["state"] == "AUTHORIZED"
        account = repo.get_account(conn, session["account_id"])
        assert account is not None
        assert account["owner_user_id"] == alice
        assert credentials.load_cli_auth(conn, cipher, account)["uid"] == "mm-uid-9"

    _switch(client, "alice", PASSWORD)
    alice_ids = {item["id"] for item in client.get("/api/v1/accounts").json()["items"]}
    assert alice_ids == {account["id"]}
    _switch(client, "bob", PASSWORD)
    assert client.get("/api/v1/accounts").json()["items"] == []


def test_same_upstream_uid_does_not_reuse_other_owners_account(client, monkeypatch):
    db = client.app.state.db
    cipher = client.app.state.cipher
    alice = create_user(db, "alice", PASSWORD)
    bob = create_user(db, "bob", PASSWORD)
    monkeypatch.setattr(provider_login, "_TRANSPORT", _minimax_status_transport())

    # Admin logs in first -> shared account (owner_user_id NULL).
    _switch(client, "admin", ADMIN_PASSWORD)
    shared = client.post(
        "/api/v1/auth/sessions",
        json=_minimax_import_payload("same-upstream-uid", "shared-secret"),
    )
    assert shared.status_code == 201, shared.text
    shared_id = shared.json()["account"]["id"]
    with db.read() as conn:
        assert repo.get_account(conn, shared_id)["owner_user_id"] is None

    # Alice logging into the same upstream uid must get her own account and
    # must not steal or overwrite the admin's shared account.
    _switch(client, "alice", PASSWORD)
    own = client.post(
        "/api/v1/auth/sessions",
        json=_minimax_import_payload("same-upstream-uid", "alice-secret"),
    )
    assert own.status_code == 201, own.text
    alice_id = own.json()["account"]["id"]
    assert alice_id != shared_id
    with db.read() as conn:
        assert repo.get_account(conn, alice_id)["owner_user_id"] == alice
        shared_account = repo.get_account(conn, shared_id)
        assert shared_account["owner_user_id"] is None
        assert credentials.load_cli_auth(conn, cipher, shared_account)["access_token"] == "shared-secret"
    assert {item["id"] for item in client.get("/api/v1/accounts").json()["items"]} == {alice_id}

    # Bob with the same uid still gets his own private account; Alice's stays intact.
    _switch(client, "bob", PASSWORD)
    bob_resp = client.post(
        "/api/v1/auth/sessions",
        json=_minimax_import_payload("same-upstream-uid", "bob-secret"),
    )
    assert bob_resp.status_code == 201, bob_resp.text
    bob_id = bob_resp.json()["account"]["id"]
    assert bob_id not in {alice_id, shared_id}
    with db.read() as conn:
        assert repo.get_account(conn, bob_id)["owner_user_id"] == bob
        alice_account = repo.get_account(conn, alice_id)
        assert alice_account["owner_user_id"] == alice
        assert credentials.load_cli_auth(conn, cipher, alice_account)["access_token"] == "alice-secret"
    assert {item["id"] for item in client.get("/api/v1/accounts").json()["items"]} == {bob_id}

    # Admin still sees every account and the two private owners remain separate.
    _switch(client, "admin", ADMIN_PASSWORD)
    admin_ids = {
        item["id"]
        for item in client.get("/api/v1/accounts?limit=100").json()["items"]
    }
    assert {shared_id, alice_id, bob_id} <= admin_ids


def test_zhima_login_creates_owned_account_without_cross_user_overwrite(client, monkeypatch):
    db = client.app.state.db
    cipher = client.app.state.cipher
    alice = create_user(db, "alice", PASSWORD)
    bob = create_user(db, "bob", PASSWORD)

    def fake_login(phone: str, code: str, captcha_id=None):
        return {
            "access_token": f"zhima-token-{code}",
            "refresh_token": f"zhima-refresh-{code}",
            "expires_at": 1900000000,
            "uid": phone,
        }

    monkeypatch.setattr(zhima_lane, "login", fake_login)

    _switch(client, "alice", PASSWORD)
    alice_resp = client.post(
        "/api/v1/zhima/login",
        json={"phone": "13800000001", "code": "111111"},
    )
    assert alice_resp.status_code == 200, alice_resp.text
    alice_account_id = alice_resp.json()["account_id"]
    with db.read() as conn:
        alice_account = repo.get_account(conn, alice_account_id)
        assert alice_account["owner_user_id"] == alice
        assert credentials.load_cli_auth(conn, cipher, alice_account)["access_token"] == "zhima-token-111111"

    _switch(client, "bob", PASSWORD)
    bob_resp = client.post(
        "/api/v1/zhima/login",
        json={"phone": "13800000001", "code": "222222"},
    )
    assert bob_resp.status_code == 200, bob_resp.text
    bob_account_id = bob_resp.json()["account_id"]
    assert bob_account_id != alice_account_id
    with db.read() as conn:
        bob_account = repo.get_account(conn, bob_account_id)
        assert bob_account["owner_user_id"] == bob
        # Alice's credentials were not overwritten by Bob's same-phone login.
        alice_account = repo.get_account(conn, alice_account_id)
        assert alice_account["owner_user_id"] == alice
        assert credentials.load_cli_auth(conn, cipher, alice_account)["access_token"] == "zhima-token-111111"
        assert credentials.load_cli_auth(conn, cipher, bob_account)["access_token"] == "zhima-token-222222"
    assert {item["id"] for item in client.get("/api/v1/accounts").json()["items"]} == {bob_account_id}
    assert client.patch(
        f"/api/v1/accounts/{alice_account_id}", json={"enabled": False}
    ).status_code == 403

    _switch(client, "admin", ADMIN_PASSWORD)
    admin_ids = {
        item["id"]
        for item in client.get("/api/v1/accounts?limit=100").json()["items"]
    }
    assert {alice_account_id, bob_account_id} <= admin_ids
