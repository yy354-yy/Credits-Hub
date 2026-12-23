"""Gateway Key consumption pool (account_ids): migration, API, permissions, routing."""
from __future__ import annotations

from urllib.parse import unquote

from app.core.clock import now_ts
from app.core.ids import new_account_id
from app.db import repositories as repo
from app.services import users as users_service
from tests.helpers import account_map, auth_headers, login, make_client


def _create_key(client, body: dict):
    response = client.post("/api/v1/gateway/keys", headers=auth_headers(client), json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _keys_by_prefix(client, prefix: str) -> dict:
    rows = client.get("/api/v1/gateway/keys").json()["keys"]
    return next(item for item in rows if item["prefix"] == prefix)


def _new_account(db, platform_id: str, label: str, *, owner: int | None = None,
                 auth_status: str = "VALID", enabled: bool = True, archived: bool = False) -> str:
    account_id = new_account_id()
    with db.write() as conn:
        repo.create_account(
            conn,
            account_id=account_id,
            platform_id=platform_id,
            label=label,
            auth_status=auth_status,
            enabled=enabled,
            owner_user_id=owner,
        )
        if archived:
            conn.execute(
                "UPDATE accounts SET archived_at=? WHERE id=?", (now_ts(), account_id)
            )
    return account_id


def test_migration_011_adds_account_ids_on_fresh_and_upgrade(tmp_path):
    from app.db.connection import Database
    from app.db.migrate import LATEST_VERSION, migrate, schema_version

    assert LATEST_VERSION == 12
    db = Database(tmp_path / "fresh.sqlite")
    assert migrate(db) == 12
    with db.write() as conn:
        assert "account_ids" in {
            row[1] for row in conn.execute("PRAGMA table_info(gateway_keys)").fetchall()
        }
        conn.execute(
            "INSERT INTO users(username, password_hash, role, enabled, created_at, updated_at) "
            "VALUES('legacy-admin', 'x', 'admin', 1, 1, 1)"
        )
        conn.execute(
            "INSERT INTO gateway_keys(user_id, name, prefix, key_hash, channels, created_at) "
            "VALUES(1, 'legacy', 'p', 'h', 'workbuddy', 1)"
        )
        # Simulate a database that stopped at schema version 10.
        conn.execute("ALTER TABLE gateway_keys DROP COLUMN account_ids")
        conn.execute("DROP INDEX IF EXISTS ix_auth_sessions_owner")
        conn.execute("ALTER TABLE auth_sessions DROP COLUMN owner_user_id")
        conn.execute("DELETE FROM schema_version WHERE version>=11")
    assert schema_version(db=db) == 10
    assert migrate(db) == 12
    with db.read() as conn:
        row = conn.execute(
            "SELECT account_ids, channels FROM gateway_keys WHERE name='legacy'"
        ).fetchone()
        assert row["account_ids"] == ""
        assert row["channels"] == "workbuddy"
        assert "owner_user_id" in {
            r[1] for r in conn.execute("PRAGMA table_info(auth_sessions)").fetchall()
        }


def test_create_key_with_account_ids_dedupes_and_list_exposes_list(authed):
    db = authed.app.state.db
    accounts = account_map(authed)
    first = accounts["测试-WorkBuddy-1"]["id"]
    second = accounts["测试-WorkBuddy-2"]["id"]

    created = _create_key(
        authed,
        {
            "name": "subset",
            "channels": ["workbuddy"],
            "account_ids": [first, first, second],
        },
    )
    assert created["account_ids"] == [first, second]
    row = _keys_by_prefix(authed, created["prefix"])
    assert row["account_ids"] == [first, second]

    default = _create_key(authed, {"name": "all", "channels": ["workbuddy"]})
    assert default["account_ids"] == []
    assert _keys_by_prefix(authed, default["prefix"])["account_ids"] == []


def test_create_key_rejects_invalid_account_ids(authed):
    db = authed.app.state.db
    accounts = account_map(authed)
    workbuddy = accounts["测试-WorkBuddy-1"]["id"]
    minimax = accounts["测试-MiniMax-1"]["id"]
    lobster = accounts["测试-Lobster-1"]["id"]
    archived = _new_account(db, "workbuddy_cn", "archived", archived=True)

    headers = auth_headers(authed)

    def post(account_ids, channels=("workbuddy",)):
        return authed.post(
            "/api/v1/gateway/keys",
            headers=headers,
            json={"name": "bad", "channels": list(channels), "account_ids": account_ids},
        )

    missing = post(["no-such-account"])
    assert missing.status_code in (400, 422)
    assert "不存在" in missing.text

    wrong_channel = post([minimax], channels=("workbuddy",))
    assert wrong_channel.status_code in (400, 422)
    assert "通道" in wrong_channel.text

    unsupported = post([lobster], channels=())
    assert unsupported.status_code in (400, 422)
    assert "网关" in unsupported.text

    archived_resp = post([archived], channels=("workbuddy",))
    assert archived_resp.status_code in (400, 422)
    assert "归档" in archived_resp.text

    # Empty channels means every gateway channel is allowed for that Key.
    ok = authed.post(
        "/api/v1/gateway/keys",
        headers=headers,
        json={"name": "any-channel", "channels": [], "account_ids": [workbuddy, minimax]},
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["account_ids"] == [workbuddy, minimax]


def test_normal_user_can_only_select_own_or_shared_accounts(authed):
    db = authed.app.state.db
    password = "test-password-123"
    alice = users_service.create_user(db, "alice", password)
    bob = users_service.create_user(db, "bob", password)
    shared = _new_account(db, "workbuddy_cn", "shared-wb")
    own = _new_account(db, "workbuddy_cn", "alice-wb", owner=alice)
    other = _new_account(db, "workbuddy_cn", "bob-wb", owner=bob)

    login(authed, "alice", password)
    headers = {"X-CSRF-Token": authed.get("/api/v1/auth/session").json()["csrf_token"]}
    authed.headers.update(headers)

    ok = authed.post(
        "/api/v1/gateway/keys",
        headers=headers,
        json={"name": "alice-key", "channels": ["workbuddy"],
              "account_ids": [own, shared]},
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["account_ids"] == [own, shared]

    denied = authed.post(
        "/api/v1/gateway/keys",
        headers=headers,
        json={"name": "alice-bad", "channels": ["workbuddy"], "account_ids": [other]},
    )
    assert denied.status_code in (400, 422)
    assert "不属于当前用户" in denied.text

    # Admin may select any owner's account.
    login(authed, "admin", "password123")
    admin_headers = auth_headers(authed)
    admin_ok = authed.post(
        "/api/v1/gateway/keys",
        headers=admin_headers,
        json={"name": "admin-key", "channels": ["workbuddy"], "account_ids": [other]},
    )
    assert admin_ok.status_code == 201, admin_ok.text
    assert admin_ok.json()["account_ids"] == [other]


def test_update_key_account_ids_patch_and_put(authed):
    db = authed.app.state.db
    accounts = account_map(authed)
    first = accounts["测试-WorkBuddy-1"]["id"]
    second = accounts["测试-WorkBuddy-2"]["id"]
    minimax = accounts["测试-MiniMax-1"]["id"]
    headers = auth_headers(authed)

    created = _create_key(
        authed,
        {"name": "edit", "channels": ["workbuddy"], "account_ids": [first, second]},
    )
    key_id = _keys_by_prefix(authed, created["prefix"])["id"]

    patched = authed.patch(
        f"/api/v1/gateway/keys/{key_id}",
        headers=headers,
        json={"account_ids": [first]},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["account_ids"] == [first]
    assert _keys_by_prefix(authed, created["prefix"])["account_ids"] == [first]

    # Legacy query-only PATCH keeps account_ids untouched.
    toggled = authed.patch(
        f"/api/v1/gateway/keys/{key_id}?enabled=false", headers=headers
    )
    assert toggled.status_code == 200, toggled.text
    row = _keys_by_prefix(authed, created["prefix"])
    assert row["enabled"] == 0
    assert row["account_ids"] == [first]

    cleared = authed.patch(
        f"/api/v1/gateway/keys/{key_id}",
        headers=headers,
        json={"account_ids": []},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["account_ids"] == []
    assert _keys_by_prefix(authed, created["prefix"])["account_ids"] == []

    # Explicit account_ids conflicting with new channels is rejected.
    conflict = authed.patch(
        f"/api/v1/gateway/keys/{key_id}",
        headers=headers,
        json={"channels": ["minimax"], "account_ids": [first]},
    )
    assert conflict.status_code in (400, 422)

    # Changing channels without sending account_ids filters the old selection.
    reselected = authed.patch(
        f"/api/v1/gateway/keys/{key_id}",
        headers=headers,
        json={"account_ids": [first, second]},
    )
    assert reselected.status_code == 200
    filtered = authed.patch(
        f"/api/v1/gateway/keys/{key_id}",
        headers=headers,
        json={"channels": ["minimax"]},
    )
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["account_ids"] == []

    # PUT with account_ids updates channels + selection atomically.
    put_ok = authed.put(
        f"/api/v1/gateway/keys/{key_id}",
        headers=headers,
        json={"name": "put-name", "channels": ["minimax"], "account_ids": [minimax]},
    )
    assert put_ok.status_code == 200, put_ok.text
    assert put_ok.json()["account_ids"] == [minimax]
    row = _keys_by_prefix(authed, created["prefix"])
    assert row["name"] == "put-name"
    assert row["channels"] == "minimax"
    assert row["account_ids"] == [minimax]

    # PUT omitting account_ids resets to all accounts.
    reset = authed.put(
        f"/api/v1/gateway/keys/{key_id}",
        headers=headers,
        json={"channels": ["minimax"]},
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["account_ids"] == []
    assert _keys_by_prefix(authed, created["prefix"])["account_ids"] == []


def test_normal_user_cannot_update_another_users_key(authed):
    db = authed.app.state.db
    password = "test-password-123"
    alice = users_service.create_user(db, "alice2", password)
    shared = _new_account(db, "workbuddy_cn", "shared-wb2")
    created = _create_key(
        authed,
        {"name": "admin-owned", "channels": ["workbuddy"], "account_ids": [shared]},
    )
    key_id = _keys_by_prefix(authed, created["prefix"])["id"]
    login(authed, "alice2", password)
    headers = {"X-CSRF-Token": authed.get("/api/v1/auth/session").json()["csrf_token"]}
    authed.headers.update(headers)
    response = authed.patch(
        f"/api/v1/gateway/keys/{key_id}",
        headers=headers,
        json={"account_ids": [shared]},
    )
    assert response.status_code == 404
    assert alice


def test_key_accounts_endpoint_scopes_and_filters(authed):
    db = authed.app.state.db
    password = "test-password-123"
    alice = users_service.create_user(db, "alice3", password)
    bob = users_service.create_user(db, "bob3", password)
    shared = _new_account(db, "workbuddy_cn", "shared-wb3")
    own = _new_account(db, "workbuddy_cn", "alice-wb3", owner=alice)
    other = _new_account(db, "workbuddy_cn", "bob-wb3", owner=bob)
    intl = _new_account(db, "workbuddy_intl", "intl-wb3", owner=alice)
    archived = _new_account(db, "workbuddy_cn", "archived-wb3", archived=True)
    trae = _new_account(db, "trae_cn", "trae-wb3", owner=alice)

    # Login required.
    saved_cookies = dict(authed.cookies)
    authed.cookies.clear()
    assert authed.get("/api/v1/gateway/key-accounts").status_code == 401
    authed.cookies.update(saved_cookies)

    # Admin sees all unarchived accounts (including non-gateway platforms).
    admin_rows = authed.get("/api/v1/gateway/key-accounts").json()["accounts"]
    admin_ids = {row["id"] for row in admin_rows}
    assert {shared, own, other, intl, trae} <= admin_ids
    assert archived not in admin_ids
    assert "测试-Lobster-1" in {row["label"] for row in admin_rows}
    assert set(admin_rows[0]) == {
        "id", "label", "platform_id", "channel", "owner_user_id",
        "shared", "enabled", "auth_status",
    }
    assert not any(
        any("secret" in key or "token" in key or "credential" in key for key in row)
        for row in admin_rows
    )

    # Channel filter maps aliases to platforms and skips unknown channels.
    filtered = authed.get(
        "/api/v1/gateway/key-accounts",
        params={"channels": "workbuddy_intl,minimax,does_not_exist"},
    ).json()["accounts"]
    assert {row["id"] for row in filtered} == {intl, *{
        row["id"] for row in admin_rows if row["platform_id"] == "minimax_cn"
    }}
    assert all(row["platform_id"] in {"workbuddy_intl", "minimax_cn"} for row in filtered)

    trae_rows = authed.get(
        "/api/v1/gateway/key-accounts", params={"channels": "traework"}
    ).json()["accounts"]
    assert trae in {row["id"] for row in trae_rows}
    assert next(row for row in trae_rows if row["id"] == trae)["channel"] == "traework"

    unknown = authed.get(
        "/api/v1/gateway/key-accounts", params={"channels": "nope"}
    ).json()["accounts"]
    assert unknown == []

    # Normal user sees own + shared only, never another user's private account.
    login(authed, "alice3", password)
    alice_rows = authed.get("/api/v1/gateway/key-accounts").json()["accounts"]
    alice_ids = {row["id"] for row in alice_rows}
    assert {own, shared, intl, trae} <= alice_ids
    assert other not in alice_ids
    assert archived not in alice_ids
    by_id = {row["id"]: row for row in alice_rows}
    assert by_id[own]["shared"] is False and by_id[own]["owner_user_id"] == alice
    assert by_id[shared]["shared"] is True and by_id[shared]["owner_user_id"] is None
    bob  # created for ownership contrast


def test_pool_accounts_intersects_selected_ids_for_all_lanes(authed):
    from app.services import gateway as lanes

    db = authed.app.state.db
    password = "test-password-123"
    owner = users_service.create_user(db, "pool-owner", password)
    ids: dict[str, list[str]] = {}
    for platform_id, channel in (
        ("workbuddy_cn", "workbuddy"),
        ("workbuddy_intl", "workbuddy_intl"),
        ("minimax_cn", "minimax"),
        ("zhima_cn", "zhima"),
        ("trae_cn", "traecode"),
    ):
        ids[channel] = [
            _new_account(db, platform_id, f"{channel}-sel", owner=None),
            _new_account(db, platform_id, f"{channel}-other", owner=None),
        ]
    selected = [ids[channel][0] for channel in ids]

    plain = users_service.issue_key(
        db, owner, "selected-all-lanes", channels="", account_ids=",".join(selected)
    )
    key = users_service.resolve_key(db, plain)
    assert key is not None
    assert key["role"] == "user"

    for channel, (chosen, other) in ids.items():
        pool = lanes.pool_accounts(db, owner, channel, key=key)
        assert [row["id"] for row in pool] == [chosen], channel
        assert other not in [row["id"] for row in pool]
        # lane_available honours the key's restricted pool as well.
        available = lanes.lane_available(db, owner, key=key)
        assert available[channel]["accounts"] == 1
        assert available[channel]["available"] is True
        assert [row["id"] for row in available[channel]["pool"]] == [chosen]
        # pick_account follows the same intersection.
        picked = lanes.pick_account(db, owner, channel, key=key)
        assert picked is not None and picked["id"] == chosen

    # Empty account_ids keeps the original behaviour (all available accounts).
    default_plain = users_service.issue_key(db, owner, "default-all", channels="")
    default_key = users_service.resolve_key(db, default_plain)
    for channel, (chosen, other) in ids.items():
        pool_ids = {
            row["id"] for row in lanes.pool_accounts(db, owner, channel, key=default_key)
        }
        assert {chosen, other} <= pool_ids


def test_pool_accounts_selected_account_unavailable_is_excluded(authed):
    from app.services import gateway as lanes

    db = authed.app.state.db
    password = "test-password-123"
    owner = users_service.create_user(db, "pool-owner2", password)
    valid = _new_account(db, "workbuddy_cn", "valid-sel", owner=None)
    expired = _new_account(db, "workbuddy_cn", "expired-sel", owner=None,
                           auth_status="EXPIRED")
    disabled = _new_account(db, "workbuddy_cn", "disabled-sel", owner=None,
                            enabled=False)
    archived = _new_account(db, "workbuddy_cn", "archived-sel", owner=None,
                            archived=True)

    plain = users_service.issue_key(
        db, owner, "only-expired",
        channels="workbuddy", account_ids=f"{expired},{disabled},{archived}",
    )
    key = users_service.resolve_key(db, plain)
    assert lanes.pool_accounts(db, owner, "workbuddy", key=key) == []

    plain2 = users_service.issue_key(
        db, owner, "valid-and-expired",
        channels="workbuddy", account_ids=f"{valid},{expired}",
    )
    key2 = users_service.resolve_key(db, plain2)
    assert [row["id"] for row in lanes.pool_accounts(db, owner, "workbuddy", key=key2)] == [valid]


def test_gateway_http_only_uses_selected_account_and_logs_it(settings, monkeypatch):
    from app.services import gateway as lanes
    from tests.helpers import prepare

    prepare(settings, seed=True)
    from app.db.connection import Database

    db = Database(settings.db_path)
    password = "test-password-123"
    owner = users_service.create_user(db, "route-owner", password)
    with db.write() as conn:
        conn.execute(
            "UPDATE accounts SET auth_status='VALID', enabled=1, owner_user_id=NULL "
            "WHERE platform_id='workbuddy_cn'"
        )
        row = conn.execute(
            "SELECT id FROM accounts WHERE label='测试-WorkBuddy-2'"
        ).fetchone()
    selected = row["id"]
    plain = users_service.issue_key(
        db, owner, "route-key", channels="workbuddy", account_ids=selected
    )
    client = make_client(settings)
    client.headers["Authorization"] = "Bearer " + plain
    tried: list[str] = []

    monkeypatch.setattr(
        lanes, "account_secret", lambda db_, cipher, account: {"token": account["id"]}
    )

    async def fake_chat(channel, sec, body, *, client=None):
        tried.append(sec["token"])
        return (
            {"id": "x", "object": "chat.completion", "model": "auto",
             "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                          "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6}},
            {"prompt_tokens": 4, "completion_tokens": 2},
        )

    monkeypatch.setattr(lanes, "chat", fake_chat)
    with client:
        response = client.post(
            "/v1/chat/completions",
            json={"model": "wb/auto", "messages": [{"role": "user", "content": "hi"}]},
        )
    assert response.status_code == 200, response.text
    assert tried == [selected]
    assert unquote(response.headers["X-Hub-Account"]) == "测试-WorkBuddy-2"
    with db.read() as conn:
        usage = conn.execute(
            "SELECT account_id, status FROM gateway_usage WHERE key_id IS NOT NULL "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert usage["account_id"] == selected
    assert usage["status"] == 200


def test_gateway_http_returns_no_account_when_selected_accounts_unavailable(settings, monkeypatch):
    from app.services import gateway as lanes
    from tests.helpers import prepare

    prepare(settings, seed=True)
    from app.db.connection import Database

    db = Database(settings.db_path)
    password = "test-password-123"
    owner = users_service.create_user(db, "route-owner2", password)
    with db.write() as conn:
        conn.execute(
            "UPDATE accounts SET auth_status='VALID', enabled=1, owner_user_id=NULL "
            "WHERE platform_id='workbuddy_cn'"
        )
        conn.execute(
            "UPDATE accounts SET auth_status='EXPIRED' "
            "WHERE label='测试-WorkBuddy-1'"
        )
        row = conn.execute(
            "SELECT id FROM accounts WHERE label='测试-WorkBuddy-1'"
        ).fetchone()
    plain = users_service.issue_key(
        db, owner, "unavailable-key", channels="workbuddy",
        account_ids=row["id"],
    )
    client = make_client(settings)
    client.headers["Authorization"] = "Bearer " + plain
    called = {"n": 0}

    async def fake_chat(*args, **kwargs):
        called["n"] += 1
        raise AssertionError("should not call upstream without a usable account")

    monkeypatch.setattr(lanes, "chat", fake_chat)
    with client:
        response = client.post(
            "/v1/chat/completions",
            json={"model": "wb/auto", "messages": [{"role": "user", "content": "hi"}]},
        )
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["type"] == "NO_ACCOUNT"
    assert "还没有可用账号" in error["message"]
    assert called["n"] == 0
    # Failing request is still recorded for the key, attributed to channel none.
    with db.read() as conn:
        usage = conn.execute(
            "SELECT channel, status FROM gateway_usage ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert usage["channel"] == "none" and usage["status"] == 503


def test_gateway_http_streaming_uses_selected_account(settings, monkeypatch):
    from app.db.connection import Database
    from app.services import gateway as lanes
    from tests.helpers import prepare

    prepare(settings, seed=True)
    db = Database(settings.db_path)
    password = "test-password-123"
    owner = users_service.create_user(db, "stream-owner", password)
    with db.write() as conn:
        conn.execute(
            "UPDATE accounts SET auth_status='VALID', enabled=1, owner_user_id=NULL "
            "WHERE platform_id='workbuddy_cn'"
        )
        row = conn.execute(
            "SELECT id FROM accounts WHERE label='测试-WorkBuddy-2'"
        ).fetchone()
    selected = row["id"]
    plain = users_service.issue_key(
        db, owner, "stream-key", channels="workbuddy", account_ids=selected
    )
    client = make_client(settings)
    client.headers["Authorization"] = "Bearer " + plain
    tried: list[str] = []

    monkeypatch.setattr(
        lanes, "account_secret", lambda db_, cipher, account: {"token": account["id"]}
    )

    async def fake_stream(channel, sec, body, *, client=None):
        tried.append(sec["token"])
        yield (
            b'data: {"id":"x","choices":[{"index":0,"delta":{"content":"hi"},'
            b'"finish_reason":"stop"}],"usage":{"prompt_tokens":3,'
            b'"completion_tokens":1}}\n\n'
        )

    monkeypatch.setattr(lanes, "stream", fake_stream)
    with client:
        response = client.post(
            "/v1/chat/completions",
            json={"model": "wb/auto", "stream": True,
                  "messages": [{"role": "user", "content": "hi"}]},
        )
    assert response.status_code == 200, response.text
    assert "hi" in response.text
    assert tried == [selected]
    with db.read() as conn:
        usage = conn.execute(
            "SELECT account_id, status, tokens_in, tokens_out FROM gateway_usage "
            "WHERE key_id IS NOT NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert usage["account_id"] == selected
    assert usage["status"] == 200
    assert usage["tokens_in"] == 3 and usage["tokens_out"] == 1
