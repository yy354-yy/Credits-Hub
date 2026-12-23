"""WorkBuddy 国际版（workbuddy_intl）网关代理：离线 MockTransport 覆盖。

覆盖：别名/路由、账号池平台隔离、intl base URL 与请求头、首条 system 注入、
CN 路径回归、清洗仍生效、wb_quota intl base+unit、Key channels 白名单、
以及 channel_status / stats 对隐藏通道不报错。
"""
from __future__ import annotations

import asyncio
import hashlib
import json

import httpx
import pytest

from app.db import repositories as repo
from app.db.connection import Database
from app.services import gateway, workbuddy_sanitize

INTL_SEC = {
    "token": "tok-intl",
    "user_id": "uid-intl",
    "domain": "www.workbuddy.ai",
}
CN_SEC = {
    "token": "tok-cn",
    "user_id": "uid-cn",
    "domain": "www.codebuddy.cn",
}

REQUIRED_INTL_MODELS = {
    "deepseek-v4.1-flash",
    "hy4-preview",
    "glm-5.3-flash",
    "glm-5.3",
    "glm-5.2",
    "minimax-m3.1-flash",
    "kimi-k3.1-pro",
    "kimi-k3",
    "gpt-5.4",
    "gpt-5.5",
    "gpt-5.6-sol",
    "gpt-5.6-terra",
    "gpt-5.6-luna",
    "gpt-6-astra",
    "gpt-6-sol",
    "gpt-6-luna",
    "gpt-6.1-sol",
    "grok-4.7",
    "gemini-3.8-flash",
    "deepseek-v4.1-flash-sg",
    "fast-model",
    "balanced-model",
    "primary-model",
    "default-model",
}


def _sse(model: str = "deepseek-v4.1-flash") -> bytes:
    return (
        f'data: {{"model":"{model}","choices":[{{"index":0,'
        f'"delta":{{"content":"ok"}},"finish_reason":"stop"}}],'
        f'"usage":{{"prompt_tokens":3,"completion_tokens":1}}}}\n\n'
        "data: [DONE]\n\n"
    ).encode()


def _stream_capture(channel: str, sec: dict, body: dict) -> dict:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["request"] = request
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, content=_sse(), headers={"content-type": "text/event-stream"}
        )

    async def scenario():
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        )
        try:
            chunks = [
                chunk
                async for chunk in gateway.stream(channel, sec, body, client=client)
            ]
        finally:
            await client.aclose()
        return chunks

    seen["chunks"] = asyncio.run(scenario())
    return seen


class _FakeDb:
    def read(self):
        return self

    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


# --------------------------------------------------------------------------- #
# route / aliases / model catalog
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "model,expected",
    [
        ("wbi/auto", ("workbuddy_intl", "auto")),
        (
            "workbuddy_intl/deepseek-v4.1-flash",
            ("workbuddy_intl", "deepseek-v4.1-flash"),
        ),
        ("wbi/deepseek-v4.1-flash", ("workbuddy_intl", "deepseek-v4.1-flash")),
        ("wbi", ("workbuddy_intl", "deepseek-v4.1-flash")),
        ("workbuddy_intl", ("workbuddy_intl", "deepseek-v4.1-flash")),
        # CN routing remains untouched.
        ("wb/auto", ("workbuddy", "auto")),
        ("workbuddy/hy4", ("workbuddy", "hy4")),
    ],
)
def test_route_and_aliases(model, expected):
    assert gateway.route(model, None) == expected


def test_intl_lane_metadata_and_model_catalog():
    assert gateway.LANE_PLATFORM["workbuddy_intl"] == "workbuddy_intl"
    assert gateway.LANE_PLATFORM["workbuddy"] == "workbuddy_cn"
    assert gateway.LANE_TITLE["workbuddy_intl"] == "WorkBuddy Intl"
    assert gateway.ALIASES["wbi"] == "workbuddy_intl"
    assert gateway.ALIASES["workbuddy_intl"] == "workbuddy_intl"

    models = gateway.LANE_MODELS["workbuddy_intl"]
    assert REQUIRED_INTL_MODELS <= set(models)
    # Free / recommended models come first.
    assert models[:1] == ["deepseek-v4.1-flash"]
    assert "hy3" not in models
    assert "hy4-flash" not in models
    assert not any("image" in name or "video" in name for name in models)


# --------------------------------------------------------------------------- #
# account pool isolation + credential defaults
# --------------------------------------------------------------------------- #
def test_pool_accounts_isolate_intl_and_cn(settings):
    from tests.helpers import prepare

    prepare(settings, seed=True)
    db = Database(settings.db_path)
    with db.write() as conn:
        repo.create_account(
            conn,
            account_id="intl-1",
            platform_id="workbuddy_intl",
            label="intl-1",
            auth_status="VALID",
            enabled=True,
        )
        conn.execute(
            "UPDATE accounts SET auth_status='VALID', enabled=1 "
            "WHERE platform_id='workbuddy_cn'"
        )

    intl_pool = gateway.pool_accounts(db, 1, "workbuddy_intl")
    assert [row["id"] for row in intl_pool] == ["intl-1"]
    assert all(row["platform_id"] == "workbuddy_intl" for row in intl_pool)

    cn_pool = gateway.pool_accounts(db, 1, "workbuddy")
    assert cn_pool
    assert all(row["platform_id"] == "workbuddy_cn" for row in cn_pool)
    assert "intl-1" not in {row["id"] for row in cn_pool}


def test_account_secret_default_domain_per_platform(monkeypatch):
    monkeypatch.setattr(
        gateway.credentials,
        "load_cli_auth",
        lambda conn, cipher, account: {"access_token": "tok", "uid": "u"},
    )
    intl = gateway.account_secret(_FakeDb(), None, {"platform_id": "workbuddy_intl"})
    assert intl["domain"] == "www.workbuddy.ai"
    cn = gateway.account_secret(_FakeDb(), None, {"platform_id": "workbuddy_cn"})
    assert cn["domain"] == "www.codebuddy.cn"
    # Explicit credential domain wins.
    monkeypatch.setattr(
        gateway.credentials,
        "load_cli_auth",
        lambda conn, cipher, account: {
            "access_token": "tok",
            "uid": "u",
            "domain": "www.workbuddy.ai",
        },
    )
    explicit = gateway.account_secret(_FakeDb(), None, {"platform_id": "workbuddy_cn"})
    assert explicit["domain"] == "www.workbuddy.ai"


# --------------------------------------------------------------------------- #
# intl URL + headers; CN regression
# --------------------------------------------------------------------------- #
def test_intl_stream_uses_intl_base_and_full_headers():
    seen = _stream_capture(
        "workbuddy_intl",
        INTL_SEC,
        {"model": "deepseek-v4.1-flash", "messages": [{"role": "user", "content": "hi"}]},
    )
    request = seen["request"]
    assert request.url == httpx.URL(
        "https://www.workbuddy.ai/v2/chat/completions"
    )
    headers = request.headers
    machine = hashlib.sha256(b"wb2a:machine:uid-intl").hexdigest()[:36]
    session = hashlib.sha256(b"wb2a:session:uid-intl").hexdigest()[:36]
    assert headers["authorization"] == "Bearer tok-intl"
    assert headers["x-user-id"] == "uid-intl"
    assert headers["x-domain"] == "www.workbuddy.ai"
    assert headers["origin"] == "https://www.workbuddy.ai"
    assert headers["referer"] == "https://www.workbuddy.ai/"
    assert headers["accept-language"] == "en-US"
    assert headers["user-agent"] == "CLI/2.63.2 CodeBuddy/2.63.2"
    assert headers["x-codebuddy-request"] == "1"
    assert headers["x-agent-purpose"] == "conversation"
    assert headers["x-ide-name"] == "WorkBuddy"
    assert headers["x-ide-type"] == "WorkBuddy"
    assert headers["x-ide-version"] == "5.5.4"
    assert headers["x-product"] == "WorkBuddy"
    assert headers["x-requested-with"] == "XMLHttpRequest"
    assert headers["x-machine-id"] == machine
    assert headers["x-session-id"] == session
    assert headers["x-b3-traceid"] == headers["x-request-id"]
    assert headers["x-b3-spanid"] == headers["x-request-id"][:16]
    assert headers["x-b3-sampled"] == "1"
    assert headers["x-no-enterprise-id"] == "1"
    assert "x-refresh-token" not in headers

    # The intl path always sends a leading system message.
    assert seen["body"]["messages"][0] == {
        "role": "system",
        "content": "You are a helpful assistant.",
    }
    assert seen["body"]["messages"][1]["content"] == "hi"
    assert seen["chunks"] and b'"content":"ok"' in b"".join(seen["chunks"])


def test_intl_headers_default_domain_when_missing():
    headers = gateway._wb_headers(
        {"token": "tok", "user_id": "u"}, channel="workbuddy_intl"
    )
    assert headers["X-Domain"] == "www.workbuddy.ai"
    assert headers["Origin"] == "https://www.workbuddy.ai"
    assert headers["Referer"] == "https://www.workbuddy.ai/"
    assert headers["Accept-Language"] == "en-US"
    # CN default behavior is unchanged.
    cn = gateway._wb_headers({"token": "tok", "user_id": "u"})
    assert cn["X-Domain"] == "www.codebuddy.cn"
    assert cn["Origin"] == "https://www.codebuddy.cn"
    assert cn["Accept-Language"] == "zh-CN"


def test_cn_stream_url_headers_and_payload_unchanged():
    seen = _stream_capture(
        "workbuddy",
        CN_SEC,
        {"model": "hy4-flash", "messages": [{"role": "user", "content": "hi"}]},
    )
    request = seen["request"]
    assert request.url == httpx.URL(
        "https://copilot.tencent.com/v2/chat/completions"
    )
    assert request.headers["x-domain"] == "www.codebuddy.cn"
    assert request.headers["origin"] == "https://www.codebuddy.cn"
    assert request.headers["referer"] == "https://www.codebuddy.cn/"
    assert request.headers["accept-language"] == "zh-CN"
    assert request.headers["x-codebuddy-request"] == "1"
    assert request.headers["x-machine-id"] == hashlib.sha256(
        b"wb2a:machine:uid-cn"
    ).hexdigest()[:36]
    assert "x-refresh-token" not in request.headers
    # CN does not inject a leading system message.
    assert seen["body"]["messages"] == [{"role": "user", "content": "hi"}]


# --------------------------------------------------------------------------- #
# first-message system constraint (intl only)
# --------------------------------------------------------------------------- #
def test_intl_payload_injects_system_for_user_only():
    payload = gateway._wb_payload(
        {
            "model": "deepseek-v4.1-flash",
            "messages": [{"role": "user", "content": "hello"}],
        },
        require_system=True,
    )
    assert payload["messages"] == [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "hello"},
    ]


def test_intl_payload_developer_first_normalizes_without_extra_injection():
    payload = gateway._wb_payload(
        {
            "model": "deepseek-v4.1-flash",
            "messages": [
                {"role": "developer", "content": "dev instructions"},
                {"role": "user", "content": "hello"},
            ],
        },
        require_system=True,
    )
    assert [m["role"] for m in payload["messages"]] == ["system", "user"]
    assert payload["messages"][0]["content"] == "dev instructions"
    assert len(payload["messages"]) == 2


def test_intl_payload_existing_system_not_duplicated():
    payload = gateway._wb_payload(
        {
            "model": "deepseek-v4.1-flash",
            "messages": [
                {"role": "system", "content": "custom system"},
                {"role": "user", "content": "hello"},
            ],
        },
        require_system=True,
    )
    assert [m["role"] for m in payload["messages"]] == ["system", "user"]
    assert payload["messages"][0]["content"] == "custom system"
    assert len(payload["messages"]) == 2


def test_intl_payload_empty_messages_gets_system():
    payload = gateway._wb_payload(
        {"model": "deepseek-v4.1-flash", "messages": []}, require_system=True
    )
    assert payload["messages"] == [
        {"role": "system", "content": "You are a helpful assistant."}
    ]
    missing = gateway._wb_payload(
        {"model": "deepseek-v4.1-flash"}, require_system=True
    )
    assert missing["messages"] == [
        {"role": "system", "content": "You are a helpful assistant."}
    ]


@pytest.mark.parametrize(
    "body",
    [
        {"model": "deepseek-v4.1-flash", "messages": [{"role": "user", "content": "hi"}]},
        {
            "model": "deepseek-v4.1-flash",
            "messages": [
                {"role": "developer", "content": "dev"},
                {"role": "user", "content": "hi"},
            ],
        },
        {
            "model": "deepseek-v4.1-flash",
            "messages": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "hi"},
            ],
        },
        {"model": "deepseek-v4.1-flash", "messages": []},
    ],
)
def test_cn_payload_never_injects_system(body):
    payload = gateway._wb_payload(body)
    assert len(payload["messages"]) == len(body["messages"])
    if not body["messages"]:
        assert payload["messages"] == []
    else:
        assert not (
            payload["messages"][0].get("content") == "You are a helpful assistant."
            and not any(
                m.get("content") == "You are a helpful assistant."
                for m in body["messages"]
                if isinstance(m, dict)
            )
        )


def test_intl_stream_injects_system_from_user_only_body():
    seen = _stream_capture(
        "workbuddy_intl",
        INTL_SEC,
        {"model": "hy4-preview", "messages": [{"role": "user", "content": "hello"}]},
    )
    assert seen["body"]["messages"][0] == {
        "role": "system",
        "content": "You are a helpful assistant.",
    }
    assert seen["body"]["messages"][1] == {"role": "user", "content": "hello"}


def test_intl_nonstream_chat_dispatches_to_intl_base():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["request"] = request
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, content=_sse(), headers={"content-type": "text/event-stream"}
        )

    async def scenario():
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        )
        try:
            return await gateway.chat(
                "workbuddy_intl",
                INTL_SEC,
                {
                    "model": "deepseek-v4.1-flash",
                    "messages": [{"role": "user", "content": "hello"}],
                },
                client=client,
            )
        finally:
            await client.aclose()

    payload, usage = asyncio.run(scenario())
    assert seen["request"].url == httpx.URL(
        "https://www.workbuddy.ai/v2/chat/completions"
    )
    assert seen["body"]["messages"][0]["role"] == "system"
    assert payload["choices"][0]["message"]["content"] == "ok"
    assert usage == {"prompt_tokens": 3, "completion_tokens": 1}


# --------------------------------------------------------------------------- #
# sanitizer shared by both lanes
# --------------------------------------------------------------------------- #
def test_intl_payload_still_sanitizes_orca_two_sentence_chain():
    a = workbuddy_sanitize._ORCA_PATH_A
    b = workbuddy_sanitize._ORCA_PATH_B
    fixed = workbuddy_sanitize._ORCA_PATH_B_FIXED
    payload = gateway._wb_payload(
        {
            "model": "deepseek-v4.1-flash",
            "messages": [
                {"role": "system", "content": f"{a}\n{b}"},
                {"role": "user", "content": "hi"},
            ],
        },
        require_system=True,
    )
    system_text = payload["messages"][0]["content"]
    assert a in system_text
    assert fixed in system_text
    assert b not in system_text
    assert len(payload["messages"]) == 2

    cn_payload = gateway._wb_payload(
        {
            "model": "hy4-flash",
            "messages": [
                {"role": "system", "content": f"{a}\n{b}"},
                {"role": "user", "content": "hi"},
            ],
        }
    )
    assert fixed in cn_payload["messages"][0]["content"]
    assert b not in cn_payload["messages"][0]["content"]


# --------------------------------------------------------------------------- #
# quota base + unit
# --------------------------------------------------------------------------- #
def test_wb_quota_selects_base_and_unit_by_channel(monkeypatch):
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "Response": {
                        "Data": {
                            "Accounts": [
                                {
                                    "Status": 0,
                                    "CapacityRemain": 120,
                                    "CapacitySize": 200,
                                }
                            ]
                        }
                    }
                },
            },
        )

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        gateway,
        "_client",
        lambda: httpx.Client(transport=transport, trust_env=False),
    )

    intl = gateway.quota("workbuddy_intl", INTL_SEC)
    assert intl == {"remaining": 120.0, "total": 200.0, "unit": "workbuddy_intl_credits"}
    request = requests[-1]
    assert request.url == httpx.URL(
        "https://www.workbuddy.ai/v2/billing/meter/get-user-resource"
    )
    assert request.headers["authorization"] == "Bearer tok-intl"
    assert request.headers["x-user-id"] == "uid-intl"
    assert request.headers["x-domain"] == "www.workbuddy.ai"
    assert "x-machine-id" not in request.headers
    assert "x-b3-traceid" not in request.headers
    assert "x-codebuddy-request" not in request.headers

    cn = gateway.quota("workbuddy", CN_SEC)
    assert cn == {"remaining": 120.0, "total": 200.0, "unit": "workbuddy_credits"}
    request = requests[-1]
    assert request.url == httpx.URL(
        "https://copilot.tencent.com/v2/billing/meter/get-user-resource"
    )
    assert request.headers["x-domain"] == "www.codebuddy.cn"
    assert "x-machine-id" not in request.headers
    assert "x-b3-traceid" not in request.headers


# --------------------------------------------------------------------------- #
# key.channels whitelist
# --------------------------------------------------------------------------- #
def test_key_channels_whitelist_for_intl(settings, monkeypatch):
    from app.services import gateway as lanes
    from app.services import users
    from tests.helpers import auth_headers, login, make_client, prepare

    prepare(settings, seed=True)
    db = Database(settings.db_path)
    with db.write() as conn:
        conn.execute(
            "UPDATE accounts SET auth_status='VALID', enabled=1 "
            "WHERE platform_id='workbuddy_cn'"
        )
        repo.create_account(
            conn,
            account_id="intl-key-1",
            platform_id="workbuddy_intl",
            label="intl-key-1",
            auth_status="VALID",
            enabled=True,
        )
    user_id = users.create_user(db, "intl-key-user", "password123")
    default_key = users.issue_key(db, user_id, "default", channels="")
    intl_key = users.issue_key(db, user_id, "intl-only", channels="workbuddy_intl")
    cn_key = users.issue_key(db, user_id, "cn-only", channels="workbuddy")

    monkeypatch.setattr(
        lanes,
        "account_secret",
        lambda db_, cipher, account: {
            "token": "test",
            "user_id": "u",
            "domain": "www.workbuddy.ai",
        },
    )

    async def fake_chat(channel, sec, body, *, client=None):
        return (
            {
                "id": "x",
                "object": "chat.completion",
                "model": body.get("model") or "auto",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 5,
                    "completion_tokens": 1,
                    "total_tokens": 6,
                },
            },
            {"prompt_tokens": 5, "completion_tokens": 1},
        )

    monkeypatch.setattr(lanes, "chat", fake_chat)
    client = make_client(settings)
    login(client)
    client.headers.update(auth_headers(client))

    def call(key: str, model: str):
        response = client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer " + key},
            json={
                "model": model,
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        return response

    with client:
        # Default key (empty channels) may call both lanes.
        response = call(default_key, "wbi/deepseek-v4.1-flash")
        assert response.status_code == 200, response.text
        assert response.headers["X-Hub-Channel"] == "workbuddy_intl"

        # Key restricted to workbuddy_intl allows explicit prefix and can also
        # route a bare intl-only model name.
        response = call(intl_key, "wbi/deepseek-v4.1-flash")
        assert response.status_code == 200, response.text
        response = call(intl_key, "hy4-preview")
        assert response.status_code == 200, response.text
        assert response.headers["X-Hub-Channel"] == "workbuddy_intl"

        # A CN-only key must be rejected for an explicit intl prefix...
        response = call(cn_key, "wbi/deepseek-v4.1-flash")
        assert response.status_code == 403, response.text
        response = call(cn_key, "workbuddy_intl/deepseek-v4.1-flash")
        assert response.status_code == 403, response.text
        # ...while CN itself remains callable.
        response = call(cn_key, "wb/auto")
        assert response.status_code == 200, response.text
        assert response.headers["X-Hub-Channel"] == "workbuddy"


# --------------------------------------------------------------------------- #
# hidden lane must not break channel status / stats
# --------------------------------------------------------------------------- #
def test_channel_status_and_stats_tolerate_hidden_intl_lane(settings):
    from tests.helpers import auth_headers, login, make_client, prepare

    prepare(settings, seed=True)
    client = make_client(settings)
    login(client)
    client.headers.update(auth_headers(client))
    with client:
        channels = client.get("/api/v1/gateway/channels")
        assert channels.status_code == 200, channels.text
        rows = channels.json()["channels"]
        assert all(row["channel"] != "workbuddy_intl" for row in rows)
        stats = client.get("/api/v1/gateway/stats?period=today")
        assert stats.status_code == 200, stats.text
        points = stats.json()["points"]
        # No intl account yet: no empty workbuddy_intl balance entry.
        assert all(point["channel"] != "workbuddy_intl" for point in points)

        db = Database(settings.db_path)
        with db.write() as conn:
            repo.create_account(
                conn,
                account_id="intl-stats-1",
                platform_id="workbuddy_intl",
                label="intl-stats-1",
                auth_status="VALID",
                enabled=True,
            )
        channels = client.get("/api/v1/gateway/channels")
        assert channels.status_code == 200, channels.text
        intl_rows = [
            row for row in channels.json()["channels"]
            if row["channel"] == "workbuddy_intl"
        ]
        assert len(intl_rows) == 1
        assert intl_rows[0]["platform_id"] == "workbuddy_intl"
        assert intl_rows[0]["models"] == gateway.LANE_MODELS["workbuddy_intl"]
        assert intl_rows[0]["models_status"] == "static"
        stats = client.get("/api/v1/gateway/stats?period=today")
        assert stats.status_code == 200, stats.text
        assert isinstance(stats.json()["points"], list)


def test_lane_available_includes_intl_without_affecting_cn(settings):
    from tests.helpers import prepare

    prepare(settings, seed=False)
    db = Database(settings.db_path)
    with db.write() as conn:
        repo.create_account(
            conn,
            account_id="intl-avail-1",
            platform_id="workbuddy_intl",
            label="intl-avail-1",
            auth_status="VALID",
            enabled=True,
        )
    available = gateway.lane_available(db, 1)
    assert available["workbuddy_intl"]["available"] is True
    assert available["workbuddy_intl"]["platform_id"] == "workbuddy_intl"
    assert available["workbuddy_intl"]["title"] == "WorkBuddy Intl"
    assert available["workbuddy_intl"]["models"] == gateway.LANE_MODELS["workbuddy_intl"]
    assert available["workbuddy"]["available"] is False
    # CN catalog still contains its own models (hy4-flash stays CN-only).
    assert "hy4-flash" in gateway.LANE_MODELS["workbuddy"]
    assert "hy4-flash" not in gateway.LANE_MODELS["workbuddy_intl"]
