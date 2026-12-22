"""账号池：多个 workbuddy 账号要真的轮着用，一个坏掉要能换下一个。

2026-12-18 业主问「我在供应商下面创建了多个账号，现在是不是走池子」。
结论是之前**不走池子**：`pick_account` 只按 `updated_at DESC` 取第一条，
多登录的账号全闲着，那一条过期就整条通道挂掉。这里把新行为钉住：

1. 池子只收 ``enabled=1 AND auth_status='VALID'`` 的账号；
2. 排序按「最久没用 → 用得最少」，自己名下的账号优先于共享账号；
3. 首个账号 401/429/5xx 时自动换下一个，最终成功的那次才记 200；
4. 全都失败时返回最后一次的真实状态，不伪造成功。
"""
from __future__ import annotations

from urllib.parse import unquote

import pytest

from app.core.clock import now_ts
from app.db.connection import Database


def _db(settings) -> Database:
    return Database(settings.db_path)


def _accounts(db: Database, platform_id: str = "workbuddy_cn") -> list[dict]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT id, label, enabled, auth_status, owner_user_id FROM accounts "
            "WHERE platform_id=? ORDER BY label",
            (platform_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def _mark(db: Database, account_id: str, *, valid: bool = True, enabled: int = 1,
          owner: int | None = None) -> None:
    with db.write() as conn:
        conn.execute(
            "UPDATE accounts SET auth_status=?, enabled=?, owner_user_id=?, updated_at=? WHERE id=?",
            ("VALID" if valid else "EXPIRED", enabled, owner, now_ts(), account_id),
        )


def _usage(db: Database, account_id: str, *, channel: str = "workbuddy",
           at: int | None = None) -> None:
    with db.write() as conn:
        conn.execute(
            "INSERT INTO gateway_usage(key_id, user_id, channel, account_id, model, endpoint, "
            "status, tokens_in, tokens_out, ms, stream, created_at) "
            "VALUES(NULL, 1, ?, ?, 'auto', 'openai', 200, 10, 5, 100, 0, ?)",
            (channel, account_id, int(at if at is not None else now_ts())),
        )


@pytest.fixture
def seeded(settings):
    from tests.helpers import prepare

    prepare(settings, seed=True)
    return settings


class TestPoolOrdering:
    def test_only_valid_enabled_accounts_enter_the_pool(self, seeded):
        from app.services import gateway as lanes

        db = _db(seeded)
        accounts = _accounts(db)
        _mark(db, accounts[0]["id"], valid=True)
        _mark(db, accounts[1]["id"], valid=False)  # 过期的不进池
        pool = lanes.pool_accounts(db, 1, "workbuddy")
        assert [row["id"] for row in pool] == [accounts[0]["id"]]

    def test_disabled_account_is_excluded(self, seeded):
        from app.services import gateway as lanes

        db = _db(seeded)
        accounts = _accounts(db)
        _mark(db, accounts[0]["id"], valid=True)
        _mark(db, accounts[1]["id"], valid=True, enabled=0)
        pool = lanes.pool_accounts(db, 1, "workbuddy")
        assert [row["id"] for row in pool] == [accounts[0]["id"]]

    def test_never_used_account_goes_first_then_least_recently_used(self, seeded):
        from app.services import gateway as lanes

        db = _db(seeded)
        first, second = _accounts(db)[:2]
        _mark(db, first["id"], valid=True)
        _mark(db, second["id"], valid=True)
        now = now_ts()
        _usage(db, first["id"], at=now - 60)

        pool = lanes.pool_accounts(db, 1, "workbuddy")
        # second 从没被用过 → 排第一；first 用过 → 排后面
        assert [row["id"] for row in pool] == [second["id"], first["id"]]

        _usage(db, second["id"], at=now)
        pool = lanes.pool_accounts(db, 1, "workbuddy")
        # 现在轮到 first（用得更早）
        assert pool[0]["id"] == first["id"]

    def test_own_account_beats_shared(self, seeded):
        from app.services import gateway as lanes
        from app.services import users

        db = _db(seeded)
        owner_id = users.create_user(db, "pooler", "password123")
        first, second = _accounts(db)[:2]
        _mark(db, first["id"], valid=True, owner=None)       # 共享
        _mark(db, second["id"], valid=True, owner=owner_id)  # 该用户自己的
        _usage(db, second["id"], at=now_ts() - 10)           # 自己那个刚用过
        pool = lanes.pool_accounts(db, owner_id, "workbuddy")
        assert pool[0]["id"] == second["id"]

    def test_pick_account_matches_pool_head(self, seeded):
        from app.services import gateway as lanes

        db = _db(seeded)
        accounts = _accounts(db)
        _mark(db, accounts[0]["id"], valid=True)
        pool = lanes.pool_accounts(db, 1, "workbuddy")
        picked = lanes.pick_account(db, 1, "workbuddy")
        assert picked is not None and picked["id"] == pool[0]["id"]

    def test_unknown_channel_has_empty_pool(self, seeded):
        from app.services import gateway as lanes

        assert lanes.pool_accounts(_db(seeded), 1, "nope") == []


class TestFailover:
    """HTTP 层：第一个账号 401 就换下一个，成功那次才算数。"""

    def _prepare_client(self, settings):
        from app.services import users
        from tests.helpers import auth_headers, login, make_client, prepare

        prepare(settings, seed=True)
        db = _db(settings)
        accounts = _accounts(db)
        for account in accounts:
            _mark(db, account["id"], valid=True)
        user_id = users.create_user(db, "pooler", "password123")
        key = users.issue_key(db, user_id, "pool-test", channels="workbuddy")
        client = make_client(settings)
        login(client)
        client.headers.update(auth_headers(client))
        client.headers["Authorization"] = "Bearer " + key
        return client, db, accounts

    def test_second_account_serves_after_first_401(self, settings, monkeypatch):
        from app.services import gateway as lanes

        client, db, accounts = self._prepare_client(settings)
        tried: list[str] = []

        monkeypatch.setattr(lanes, "account_secret", lambda db_, cipher, account: {"token": account["id"]})

        async def fake_chat(channel, sec, body, *, client=None):
            tried.append(sec["token"])
            if len(tried) == 1:
                raise lanes.LaneError(401, "账号过期了")
            return (
                {"id": "x", "object": "chat.completion", "model": "auto",
                 "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                              "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6}},
                {"prompt_tokens": 5, "completion_tokens": 1},
            )

        monkeypatch.setattr(lanes, "chat", fake_chat)
        with client:
            response = client.post("/v1/chat/completions",
                                   json={"model": "wb/auto", "messages": [{"role": "user", "content": "hi"}]})
        assert response.status_code == 200, response.text
        assert response.json()["choices"][0]["message"]["content"] == "ok"
        assert len(tried) == 2, "应该换过账号"
        assert unquote(response.headers["X-Hub-Account"]) != ""
        with db.read() as conn:
            statuses = [r["status"] for r in conn.execute(
                "SELECT status FROM gateway_usage WHERE channel='workbuddy' ORDER BY id")]
        assert statuses[-1] == 200 and 401 in statuses, statuses

    def test_all_accounts_failing_returns_last_status(self, settings, monkeypatch):
        from app.services import gateway as lanes

        client, _db_, _accounts_ = self._prepare_client(settings)
        monkeypatch.setattr(lanes, "account_secret", lambda db_, cipher, account: {"token": account["id"]})
        calls = {"n": 0}

        async def fake_chat(channel, sec, body, *, client=None):
            calls["n"] += 1
            raise lanes.LaneError(429, "上游限流")

        monkeypatch.setattr(lanes, "chat", fake_chat)
        with client:
            response = client.post("/v1/chat/completions",
                                   json={"model": "wb/auto", "messages": [{"role": "user", "content": "hi"}]})
        assert response.status_code == 429
        assert "限流" in response.text
        assert calls["n"] >= 2

    def test_non_retryable_error_does_not_rotate(self, settings, monkeypatch):
        from app.services import gateway as lanes

        client, _db_, _accounts_ = self._prepare_client(settings)
        monkeypatch.setattr(lanes, "account_secret", lambda db_, cipher, account: {"token": account["id"]})
        calls = {"n": 0}

        async def fake_chat(channel, sec, body, *, client=None):
            calls["n"] += 1
            raise lanes.LaneError(400, "模型不存在")

        monkeypatch.setattr(lanes, "chat", fake_chat)
        with client:
            response = client.post("/v1/chat/completions",
                                   json={"model": "wb/auto", "messages": [{"role": "user", "content": "hi"}]})
        assert response.status_code == 400
        assert calls["n"] == 1

    def test_401_retires_the_account_out_of_the_pool(self, settings, monkeypatch):
        from app.services import gateway as lanes

        client, db, accounts = self._prepare_client(settings)
        retiring = lanes.pool_accounts(db, 1, "workbuddy")[0]["id"]
        monkeypatch.setattr(lanes, "account_secret", lambda db_, cipher, account: {"token": account["id"]})

        async def fake_chat(channel, sec, body, *, client=None):
            if sec["token"] == retiring:
                raise lanes.LaneError(401, "账号凭据过期")
            return (
                {"id": "x", "object": "chat.completion", "model": "auto",
                 "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                              "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
                {"prompt_tokens": 1, "completion_tokens": 1},
            )

        monkeypatch.setattr(lanes, "chat", fake_chat)
        with client:
            client.post("/v1/chat/completions",
                        json={"model": "wb/auto", "messages": [{"role": "user", "content": "hi"}]})
        with db.read() as conn:
            status = conn.execute("SELECT auth_status FROM accounts WHERE id=?",
                                  (retiring,)).fetchone()["auth_status"]
        assert status == "EXPIRED"
        # 过期账号不再进池，下一轮只打剩下的那个
        pool = lanes.pool_accounts(db, 1, "workbuddy")
        assert retiring not in [row["id"] for row in pool]
        assert len(pool) == 1
