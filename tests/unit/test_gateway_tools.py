"""Tool calling must survive the gateway wire conversions.

Coding agents (Claude Code / Codex / Cursor) need ``tools`` and the matching
``tool_use`` / ``tool_result`` history.  If the gateway drops those fields the
model cannot inspect the caller's workspace and answers that it cannot find it.
"""
from __future__ import annotations

import asyncio
import json

import httpx

from app.api.gateway import _anthropic_to_openai, _openai_to_anthropic
from app.db.connection import Database
from app.services import gateway, users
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
        ("data: " + json.dumps(event) + "\n\n").encode() for event in events
    )


def test_workbuddy_payload_forwards_tool_contract():
    payload = gateway._wb_payload(
        {
            "model": "auto",
            "messages": [
                {"role": "user", "content": "read a.txt"},
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "read_file", "arguments": "{\"path\":\"a.txt\"}"},
                    }],
                },
                {"role": "tool", "tool_call_id": "call_1", "content": "hello"},
            ],
            "tools": TOOLS,
            "tool_choice": "auto",
            "parallel_tool_calls": False,
        }
    )
    assert payload["tools"] == TOOLS
    assert payload["tool_choice"] == "auto"
    assert payload["parallel_tool_calls"] is False
    assert payload["messages"][-1]["role"] == "tool"


def test_minimax_payload_maps_tools_and_tool_history():
    payload = gateway._mm_payload(
        {
            "model": "MiniMax-M3",
            "messages": [
                {"role": "system", "content": "be concise"},
                {"role": "user", "content": "read a.txt"},
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "read_file", "arguments": "{\"path\":\"a.txt\"}"},
                    }],
                },
                {"role": "tool", "tool_call_id": "call_1", "content": "hello"},
            ],
            "tools": TOOLS,
            "tool_choice": {"type": "function", "function": {"name": "read_file"}},
        }
    )
    assert payload["system"] == "be concise"
    assert payload["tools"][0]["name"] == "read_file"
    assert payload["tools"][0]["input_schema"]["required"] == ["path"]
    assert payload["tool_choice"] == {"type": "tool", "name": "read_file"}
    assistant = payload["messages"][1]
    assert assistant["role"] == "assistant"
    tool_use = next(block for block in assistant["content"] if block["type"] == "tool_use")
    assert tool_use["id"] == "call_1"
    assert tool_use["name"] == "read_file"
    assert tool_use["input"] == {"path": "a.txt"}
    tool_result = payload["messages"][2]
    assert tool_result["role"] == "user"
    assert tool_result["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "call_1",
        "content": "hello",
    }


def test_anthropic_request_keeps_tool_use_and_tool_result():
    out = _anthropic_to_openai(
        {
            "model": "wb/auto",
            "max_tokens": 100,
            "tools": [{
                "name": "read_file",
                "description": "Read a workspace file",
                "input_schema": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
            }],
            "tool_choice": {"type": "auto"},
            "messages": [
                {"role": "user", "content": "read a.txt"},
                {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "Reading now"},
                        {"type": "tool_use", "id": "toolu_1", "name": "read_file",
                         "input": {"path": "a.txt"}},
                    ],
                },
                {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "toolu_1",
                                 "content": "hello"}],
                },
            ],
        }
    )
    assert out["tools"][0]["type"] == "function"
    assert out["tools"][0]["function"]["name"] == "read_file"
    assert out["tool_choice"] == "auto"
    assistant = out["messages"][1]
    assert assistant["content"] == "Reading now"
    assert assistant["tool_calls"][0]["id"] == "toolu_1"
    assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {"path": "a.txt"}
    assert out["messages"][2] == {
        "role": "tool",
        "tool_call_id": "toolu_1",
        "content": "hello",
    }


def test_openai_response_becomes_anthropic_tool_use():
    out = _openai_to_anthropic(
        {
            "id": "chatcmpl-1",
            "model": "auto",
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "read_file", "arguments": "{\"path\":\"a.txt\"}"},
                    }],
                },
                "finish_reason": "tool_calls",
            }],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2},
        },
        "auto",
    )
    assert out["stop_reason"] == "tool_use"
    assert out["content"][0]["type"] == "tool_use"
    assert out["content"][0]["name"] == "read_file"
    assert out["content"][0]["input"] == {"path": "a.txt"}


def test_workbuddy_nonstream_chat_collects_tool_calls(monkeypatch):
    async def fake_stream(_sec, _body, *, client=None):
        yield _sse([
            {"model": "auto", "choices": [{"delta": {"tool_calls": [{
                "index": 0,
                "id": "call_1",
                "type": "function",
                "function": {"name": "read_file", "arguments": ""},
            }]}}]},
            {"model": "auto", "choices": [{"delta": {"tool_calls": [{
                "index": 0,
                "function": {"arguments": "{\"path\":\"a.txt\"}"},
            }]}}]},
            {"model": "auto", "choices": [{"delta": {}, "finish_reason": "tool_calls"}],
             "usage": {"prompt_tokens": 4, "completion_tokens": 2}},
        ])

    monkeypatch.setattr(gateway, "wb_stream", fake_stream)
    payload, usage = asyncio.run(
        gateway.wb_chat({"token": "test"}, {"model": "auto", "messages": []})
    )
    message = payload["choices"][0]["message"]
    assert payload["choices"][0]["finish_reason"] == "tool_calls"
    assert message["content"] is None
    assert message["tool_calls"][0]["id"] == "call_1"
    assert json.loads(message["tool_calls"][0]["function"]["arguments"]) == {"path": "a.txt"}
    assert usage == {"prompt_tokens": 4, "completion_tokens": 2}


def test_minimax_chat_maps_anthropic_tool_use(monkeypatch):
    calls: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        events = [
            {"type": "message_start", "message": {"usage": {"input_tokens": 7}}},
            {"type": "content_block_start", "index": 0,
             "content_block": {"type": "tool_use", "id": "toolu_1",
                                "name": "read_file", "input": {}}},
            {"type": "content_block_delta", "index": 0,
             "delta": {"type": "input_json_delta",
                       "partial_json": "{\"path\":\"a.txt\"}"}},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "tool_use"},
             "usage": {"output_tokens": 3}},
            {"type": "message_stop"},
        ]
        text = "".join("event: " + e["type"] + "\ndata: " + json.dumps(e) + "\n\n" for e in events)
        return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})

    async_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(gateway, "get_async_client", lambda: async_client)
    payload, usage = asyncio.run(
        gateway.mm_chat(
            {"token": "test"},
            {
                "model": "MiniMax-M3",
                "messages": [{"role": "user", "content": "read a.txt"}],
                "tools": TOOLS,
                "tool_choice": "auto",
            },
        )
    )
    assert calls[0]["tools"][0]["name"] == "read_file"
    assert calls[0]["tool_choice"] == {"type": "auto"}
    assert payload["choices"][0]["finish_reason"] == "tool_calls"
    message = payload["choices"][0]["message"]
    assert message["content"] is None
    assert message["tool_calls"][0]["id"] == "toolu_1"
    assert json.loads(message["tool_calls"][0]["function"]["arguments"]) == {"path": "a.txt"}
    assert usage["prompt_tokens"] == 7
    assert usage["completion_tokens"] == 3
    assert usage["total_tokens"] == 10


def test_anthropic_stream_relays_tool_use_and_sends_tools(settings, monkeypatch):
    prepare(settings, seed=True)
    db = Database(settings.db_path)
    with db.write() as conn:
        conn.execute("UPDATE accounts SET auth_status='VALID', enabled=1 WHERE platform_id='workbuddy_cn'")
    user_id = users.create_user(db, "agent-user", "password123")
    key = users.issue_key(db, user_id, "agent", channels="workbuddy")
    captured: list[dict] = []
    monkeypatch.setattr(gateway, "account_secret", lambda *args: {"token": "test", "user_id": "u"})

    async def fake_stream(_channel, _sec, body, *, client=None):
        captured.append(body)
        yield _sse([
            {"choices": [{"delta": {"tool_calls": [{
                "index": 0, "id": "call_1", "type": "function",
                "function": {"name": "read_file", "arguments": ""},
            }]}}]},
            {"choices": [{"delta": {"tool_calls": [{
                "index": 0, "function": {"arguments": "{\"path\":\"a.txt\"}"},
            }]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
            {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2}},
        ])

    monkeypatch.setattr(gateway, "stream", fake_stream)
    with make_client(settings) as client:
        response = client.post(
            "/v1/messages",
            headers={"Authorization": "Bearer " + key},
            json={
                "model": "wb/auto",
                "max_tokens": 100,
                "stream": True,
                "tools": [{
                    "name": "read_file",
                    "description": "Read a workspace file",
                    "input_schema": {"type": "object", "properties": {}},
                }],
                "messages": [{"role": "user", "content": "read a.txt"}],
            },
        )
    assert response.status_code == 200, response.text
    assert captured[0]["tools"][0]["function"]["name"] == "read_file"
    assert '"type": "tool_use"' in response.text
    assert '"name": "read_file"' in response.text
    assert '"partial_json"' in response.text
    assert '"stop_reason": "tool_use"' in response.text
