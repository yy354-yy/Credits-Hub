"""Zhima (zm) must not lose function calling or mimic a missing workspace."""
from __future__ import annotations

import json

import pytest

from app.core.ids import new_account_id
from app.db import repositories as repo
from app.db.connection import Database
from app.services import gateway as lanes
from app.services import users
from app.services import zhima_lane as lane
from tests.helpers import make_client, prepare

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a workspace file",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    }
]


def _sse(events: list[dict]) -> bytes:
    return b"".join(
        ("data: " + json.dumps(event, ensure_ascii=False) + "\n\n").encode()
        for event in events
    )


def _fake_response(payload: str):
    class FakeResponse:
        status_code = 200
        headers = {"content-type": "text/event-stream"}

        def iter_text(self):
            yield payload

        def read(self):
            return payload.encode()

        def close(self):
            return None

    return FakeResponse()


def _tool_stream() -> str:
    return (
        'data: {"model":"TJmodel","choices":[{"index":0,"delta":{"tool_calls":'
        '[{"index":0,"id":"call_1","type":"function",'
        '"function":{"name":"read_file","arguments":""}}]}}]}\n\n'
        'data: {"model":"TJmodel","choices":[{"index":0,"delta":{"tool_calls":'
        '[{"index":0,"function":{"arguments":"{\\"path\\":\\"a.txt\\"}"}}]}}]}\n\n'
        "data: [DONE]\n\n"
    )


def test_zhima_stream_forwards_tools_and_tool_calls(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(lane, "_prepare", lambda body, token: dict(body))
    monkeypatch.setattr(
        lane, "_post_chat", lambda token, body: captured.setdefault("body", body) and _fake_response(_tool_stream())
    )

    body = {
        "model": "deepseek-v4.1-flash",
        "messages": [{"role": "user", "content": "read a.txt"}],
        "tools": TOOLS,
        "tool_choice": "auto",
    }
    raw = b"".join(lane.stream("tok", body)).decode("utf-8")

    assert captured["body"]["tools"] == TOOLS
    assert captured["body"]["tool_choice"] == "auto"
    assert '"tool_calls"' in raw
    assert '"finish_reason": "tool_calls"' in raw


def test_zhima_stream_rewrites_stop_to_tool_calls(monkeypatch):
    payload = _tool_stream().replace(
        "data: [DONE]\n\n",
        'data: {"model":"TJmodel","choices":[{"index":0,"delta":{},'
        '"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n',
    )
    monkeypatch.setattr(lane, "_prepare", lambda body, token: dict(body))
    monkeypatch.setattr(lane, "_post_chat", lambda token, body: _fake_response(payload))

    raw = b"".join(
        lane.stream("tok", {"model": "deepseek-v4.1-flash", "messages": [], "tools": TOOLS})
    ).decode("utf-8")
    assert '"finish_reason": "tool_calls"' in raw
    assert '"finish_reason": "stop"' not in raw


def test_zhima_nonstream_chat_preserves_tool_calls(monkeypatch):
    monkeypatch.setattr(lane, "_prepare", lambda body, token: dict(body))
    monkeypatch.setattr(lane, "_post_chat", lambda token, body: _fake_response(_tool_stream()))

    payload, usage = lane.chat(
        "tok",
        {"model": "deepseek-v4.1-flash", "messages": [], "tools": TOOLS},
    )
    choice = payload["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    assert choice["message"]["content"] is None
    assert choice["message"]["tool_calls"][0]["id"] == "call_1"
    assert json.loads(choice["message"]["tool_calls"][0]["function"]["arguments"]) == {"path": "a.txt"}
    assert usage == {"prompt_tokens": 0, "completion_tokens": 0}


def test_zhima_tools_keep_image_path_via_bridge(monkeypatch):
    captured: dict = {}

    def fake_vision(model, token, prompt, images, usage_out=None):
        captured["vision"] = {"model": model, "prompt": prompt, "images": images}
        if usage_out is not None:
            usage_out["prompt_tokens"] = 11
            usage_out["completion_tokens"] = 3
        yield "图片里是一个红色方块。"

    def fake_prepare(body, token):
        captured["body"] = dict(body)
        return dict(body)

    monkeypatch.setattr(lane, "_ai_vision_stream", fake_vision)
    monkeypatch.setattr(lane, "_prepare", fake_prepare)
    monkeypatch.setattr(lane, "_post_chat", lambda token, body: _fake_response(_tool_stream()))
    body = {
        "model": "deepseek-v4.1-flash",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": "看看当前工作区"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
            ],
        }],
        "tools": TOOLS,
    }
    payload, usage = lane.chat("tok", body)

    assert len(captured["vision"]["images"]) == 1
    assert "看看当前工作区" not in captured["vision"]["prompt"]
    assert "视觉信息提取器" in captured["vision"]["prompt"]
    assert captured["body"]["tools"] == TOOLS
    messages = captured["body"]["messages"]
    assert "image_url" not in json.dumps(messages, ensure_ascii=False)
    assert any("红色方块" in str(message.get("content")) for message in messages)
    assert payload["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "read_file"
    assert usage["prompt_tokens"] == 11
    assert usage["completion_tokens"] == 3


def test_zhima_image_brief_dedupes_same_image(monkeypatch):
    captured: dict = {}

    def fake_vision(model, token, prompt, images, usage_out=None):
        captured["images"] = images
        captured["prompt"] = prompt
        if usage_out is not None:
            usage_out["prompt_tokens"] = 5
        yield "黑白灰色架构图。"

    monkeypatch.setattr(lane, "_ai_vision_stream", fake_vision)
    description, usage = lane._image_brief(
        "tok",
        "deepseek-v4.1-flash",
        "用户业务请求不应进入视觉提取提示",
        [
            ("a.png", "image/png", b"same-bytes"),
            ("b.png", "image/png", b"same-bytes"),
        ],
    )
    assert len(captured["images"]) == 1
    assert "用户业务请求" not in captured["prompt"]
    assert description == "黑白灰色架构图。"
    assert usage["prompt_tokens"] == 5


def test_zhima_bridge_prefers_qwen_recognizer_but_keeps_deepseek_final(monkeypatch):
    captured: dict = {}

    def fake_compat_brief(token, prompt, images):
        captured["compat_images"] = len(images)
        return "图片是黑白灰色的架构图。", {
            "prompt_tokens": 21,
            "completion_tokens": 7,
        }

    def fake_prepare(body, token):
        captured["body"] = dict(body)
        return dict(body)

    monkeypatch.setattr(lane, "_compat_image_brief", fake_compat_brief)
    monkeypatch.setattr(
        lane,
        "_ai_vision_stream",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("不应走 /ai-api")),
    )
    monkeypatch.setattr(lane, "_prepare", fake_prepare)
    monkeypatch.setattr(lane, "_post_chat", lambda token, body: _fake_response(_tool_stream()))

    body = {
        "model": "deepseek-v4.1-flash",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": "看看当前工作区"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
            ],
        }],
        "tools": TOOLS,
    }
    payload, usage = lane.chat("tok", body)

    assert captured["compat_images"] == 1
    assert captured["body"]["model"] == "deepseek-v4.1-flash"
    assert captured["body"]["tools"] == TOOLS
    assert "image_url" not in json.dumps(captured["body"]["messages"], ensure_ascii=False)
    assert "黑白灰色的架构图" in json.dumps(captured["body"]["messages"], ensure_ascii=False)
    assert payload["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "read_file"
    assert usage["prompt_tokens"] == 21
    assert usage["completion_tokens"] == 7


def test_zhima_bridge_falls_back_to_ai_api_when_qwen_compat_fails(monkeypatch):
    captured: dict = {}

    def fake_compat_brief(token, prompt, images):
        raise lane.ZhimaError(502, "qwen compat failed")

    def fake_vision(model, token, prompt, images, usage_out=None):
        captured["vision_model"] = model
        if usage_out is not None:
            usage_out["prompt_tokens"] = 9
            usage_out["completion_tokens"] = 4
        yield "备用 /ai-api 识别出的黑白图。"

    def fake_prepare(body, token):
        captured["body"] = dict(body)
        return dict(body)

    monkeypatch.setattr(lane, "_compat_image_brief", fake_compat_brief)
    monkeypatch.setattr(lane, "_ai_vision_stream", fake_vision)
    monkeypatch.setattr(lane, "_prepare", fake_prepare)
    monkeypatch.setattr(lane, "_post_chat", lambda token, body: _fake_response(_tool_stream()))

    body = {
        "model": "deepseek-v4.1-flash",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": "看看当前工作区"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
            ],
        }],
        "tools": TOOLS,
    }
    payload, usage = lane.chat("tok", body)

    assert captured["vision_model"] == lane.VISION_MODELS[0]
    assert captured["body"]["model"] == "deepseek-v4.1-flash"
    assert "备用 /ai-api 识别出的黑白图" in json.dumps(captured["body"]["messages"], ensure_ascii=False)
    assert payload["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "read_file"
    assert usage["prompt_tokens"] == 9
    assert usage["completion_tokens"] == 4


def test_zhima_stream_keeps_image_path_via_bridge(monkeypatch):
    captured: dict = {}

    def fake_vision(model, token, prompt, images, usage_out=None):
        if usage_out is not None:
            usage_out["prompt_tokens"] = 7
            usage_out["completion_tokens"] = 2
        yield "截图里是红色错误提示。"

    def fake_prepare(body, token):
        captured["body"] = dict(body)
        return dict(body)

    monkeypatch.setattr(lane, "_ai_vision_stream", fake_vision)
    monkeypatch.setattr(lane, "_prepare", fake_prepare)
    monkeypatch.setattr(lane, "_post_chat", lambda token, body: _fake_response(_tool_stream()))
    body = {
        "model": "deepseek-v4.1-flash",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": "看截图后读文件"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
            ],
        }],
        "tools": TOOLS,
        "stream": True,
    }
    raw = b"".join(lane.stream("tok", body)).decode("utf-8")
    assert captured["body"]["tools"] == TOOLS
    assert "红色错误提示" in json.dumps(captured["body"]["messages"], ensure_ascii=False)
    assert "image_url" not in json.dumps(captured["body"]["messages"], ensure_ascii=False)
    assert '"tool_calls"' in raw
    assert '"finish_reason": "tool_calls"' in raw
    assert '"total_tokens": 9' in raw


def test_zhima_anthropic_stream_preserves_tools(settings, monkeypatch):
    prepare(settings, seed=False)
    db = Database(settings.db_path)
    with db.write() as conn:
        repo.create_account(
            conn,
            account_id=new_account_id(),
            platform_id="zhima_cn",
            label="zm-test",
            auth_status="VALID",
            enabled=True,
        )
    user_id = users.create_user(db, "zm-user", "password123")
    key = users.issue_key(db, user_id, "zm", channels="zhima")
    captured: list[tuple[str, dict]] = []
    monkeypatch.setattr(lanes, "account_secret", lambda *args, **kwargs: {"token": "tok"})

    async def fake_stream(channel, _sec, body, *, client=None):
        captured.append((channel, body))
        yield _sse([
            {"choices": [{"delta": {"tool_calls": [{
                "index": 0, "id": "call_1", "type": "function",
                "function": {"name": "read_file", "arguments": ""},
            }]}}]},
            {"choices": [{"delta": {"tool_calls": [{
                "index": 0, "function": {"arguments": "{\"path\":\"a.txt\"}"},
            }]}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        ])

    monkeypatch.setattr(lanes, "stream", fake_stream)
    with make_client(settings) as client:
        response = client.post(
            "/v1/messages",
            headers={"Authorization": "Bearer " + key},
            json={
                "model": "zm/deepseek-v4.1-flash",
                "max_tokens": 100,
                "stream": True,
                "tools": [{
                    "name": "read_file",
                    "description": "Read a workspace file",
                    "input_schema": {
                        "type": "object",
                        "properties": {"path": {"type": "string"}},
                    },
                }],
                "messages": [{"role": "user", "content": "read a.txt"}],
            },
        )
    assert response.status_code == 200, response.text
    assert captured[0][0] == "zhima"
    assert captured[0][1]["tools"][0]["function"]["name"] == "read_file"
    assert '"type": "tool_use"' in response.text
    assert '"name": "read_file"' in response.text
    assert '"stop_reason": "tool_use"' in response.text
