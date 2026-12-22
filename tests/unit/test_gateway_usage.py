"""流式 / 非流式的 token 用量必须真的落库。

2026-12-18 业主报「ZM调用统计里没有 token 用量」。原因是两层都在丢数：
``zhima_lane.chat()`` 把 usage 写死成 0，流式接口 ``relay()`` 记流水时压根不带
tokens —— 于是 ``gateway_usage.tokens_in/tokens_out`` 全是 0，统计页自然一片空。
上游本来是有数的，这里证明它被采下来了。
"""
from __future__ import annotations

import json

from app.api.gateway import _sniff_usage


def test_sniff_openai_usage():
    acc = {"prompt_tokens": 0, "completion_tokens": 0}
    chunk = (
        b'data: {"choices":[{"index":0,"delta":{"content":"\xe4\xbd\xa0"}}]}\n\n'
        b'data: {"choices":[],"usage":{"prompt_tokens":35,"completion_tokens":26,"total_tokens":61}}\n\n'
        b"data: [DONE]\n\n"
    )
    _sniff_usage(chunk, acc)
    assert acc == {"prompt_tokens": 35, "completion_tokens": 26}


def test_sniff_anthropic_usage():
    acc = {"prompt_tokens": 0, "completion_tokens": 0}
    chunk = b'data: {"type":"message_delta","usage":{"input_tokens":12,"output_tokens":7}}\n\n'
    _sniff_usage(chunk, acc)
    assert acc == {"prompt_tokens": 12, "completion_tokens": 7}


def test_sniff_ignores_garbage_and_keeps_last_value():
    acc = {"prompt_tokens": 0, "completion_tokens": 0}
    _sniff_usage(b"data: not-json\n\ndata: [DONE]\n\n", acc)
    assert acc == {"prompt_tokens": 0, "completion_tokens": 0}
    _sniff_usage(b'data: {"usage":{"prompt_tokens":1,"completion_tokens":2}}\n\n', acc)
    _sniff_usage(b'data: {"usage":{"prompt_tokens":0,"completion_tokens":5}}\n\n', acc)
    # 0 不当成有效值覆盖，completion 更新
    assert acc == {"prompt_tokens": 1, "completion_tokens": 5}


def test_sniff_usage_fast_path_ignores_plain_text_chunks():
    acc = {"prompt_tokens": 7, "completion_tokens": 8}
    _sniff_usage("data: hello without the keyword\n\n", acc)
    _sniff_usage(b"data: plain text chunk\n\n", acc)
    assert acc == {"prompt_tokens": 7, "completion_tokens": 8}


class TestZhimaCompatUsage:
    """芝麻兼容层非流式：把上游 usage 解析出来，而不是写死 0。"""

    def _response(self, payload: str):
        class FakeResponse:
            status_code = 200
            headers = {"content-type": "text/event-stream"}

            def iter_text(self):
                yield payload

            def read(self):
                return payload.encode()

        return FakeResponse()

    def test_chat_returns_real_usage(self, monkeypatch):
        from app.services import zhima_lane as lane

        payload = (
            'data: {"model":"deepseek-v4.1-flash","choices":[{"index":0,"delta":{"content":"你好"}}],'
            '"usage":{"prompt_tokens":35,"completion_tokens":26,"total_tokens":61}}\n\n'
            "data: [DONE]\n\n"
        )
        monkeypatch.setattr(lane, "_prepare", lambda body, token: dict(body))
        monkeypatch.setattr(lane, "_post_chat", lambda token, body: self._response(payload))
        out, usage = lane.chat("token", {"model": "deepseek-v4.1-flash",
                                         "messages": [{"role": "user", "content": "hi"}]})
        assert out["choices"][0]["message"]["content"] == "你好"
        assert usage == {"prompt_tokens": 35, "completion_tokens": 26}
        assert out["usage"]["total_tokens"] == 61


class TestStreamUsageRecorded:
    """HTTP 流式：relay 结束时把嗅探到的 tokens 记进流水。"""

    def test_stream_call_logs_tokens(self, settings, monkeypatch):
        from app.db.connection import Database
        from app.services import gateway as lanes
        from app.services import users
        from tests.helpers import auth_headers, login, make_client, prepare

        prepare(settings, seed=True)
        db = Database(settings.db_path)
        with db.write() as conn:
            conn.execute("UPDATE accounts SET auth_status='VALID' WHERE platform_id='workbuddy_cn'")
        user_id = users.create_user(db, "usageuser", "password123")
        key = users.issue_key(db, user_id, "usage-test", channels="workbuddy")

        monkeypatch.setattr(lanes, "account_secret", lambda db_, cipher, account: {"token": account["id"]})

        async def fake_stream(channel, sec, body, *, client=None):
            yield b'data: {"choices":[{"index":0,"delta":{"content":"hi"}}]}\n\n'
            yield (b'data: {"choices":[],"usage":{"prompt_tokens":11,"completion_tokens":4,'
                   b'"total_tokens":15}}\n\n')
            yield b"data: [DONE]\n\n"

        monkeypatch.setattr(lanes, "stream", fake_stream)

        with make_client(settings) as client:
            login(client)
            client.headers.update(auth_headers(client))
            client.headers["Authorization"] = "Bearer " + key
            response = client.post(
                "/v1/chat/completions",
                json={"model": "wb/auto", "stream": True,
                      "messages": [{"role": "user", "content": "hi"}]},
            )
            assert response.status_code == 200, response.text
        with db.read() as conn:
            row = conn.execute(
                "SELECT tokens_in, tokens_out, stream, status FROM gateway_usage "
                "WHERE channel='workbuddy' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        assert dict(row) == {"tokens_in": 11, "tokens_out": 4, "stream": 1, "status": 200}


def test_touch_key_is_throttled_and_log_usage_updates_it_in_same_transaction(settings):
    from app.db.connection import Database
    from app.services import users
    from tests.helpers import prepare

    prepare(settings, seed=True)
    db = Database(settings.db_path)
    user_id = users.create_user(db, "perfuser", "password123")
    users.issue_key(db, user_id, "perf-key", channels="workbuddy")
    with db.read() as conn:
        key = dict(
            conn.execute(
                "SELECT * FROM gateway_keys WHERE name=?", ("perf-key",)
            ).fetchone()
        )

    def last_used():
        with db.read() as conn:
            return conn.execute(
                "SELECT last_used_at FROM gateway_keys WHERE id=?", (key["id"],)
            ).fetchone()[0]

    users.touch_key(db, key["id"], now=1000)
    assert last_used() == 1000
    users.touch_key(db, key["id"], now=1030)
    assert last_used() == 1000
    users.touch_key(db, key["id"], now=1061)
    assert last_used() == 1061

    users.log_usage(
        db, key=key, channel="workbuddy", account_id=None, model="auto",
        endpoint="openai", status=200, tokens_in=3, tokens_out=4, touch_key_id=key["id"],
    )
    first = last_used()
    assert first is not None and first > 1061
    users.log_usage(
        db, key=key, channel="workbuddy", account_id=None, model="auto",
        endpoint="openai", status=200, tokens_in=5, tokens_out=6, touch_key_id=key["id"],
    )
    assert last_used() == first
    with db.read() as conn:
        rows = conn.execute(
            "SELECT tokens_in, tokens_out FROM gateway_usage WHERE key_id=? ORDER BY id",
            (key["id"],),
        ).fetchall()
    assert [tuple(r) for r in rows] == [(3, 4), (5, 6)]

