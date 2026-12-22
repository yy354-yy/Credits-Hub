"""Regression tests for WorkBuddy CN HTTP 400 code=11128.

Upstream rejects requests whose body contains verbatim client fingerprints
(Claude Code / Codex CLI / DeepSeek Harness template sentences, the Anthropic
billing-header key, bare ``11128``) or the OpenAI ``developer`` role.  These
tests pin both the request construction and the mock-upstream behavior for
``hy4-flash``; no real network is used.
"""
from __future__ import annotations

import asyncio
import hashlib
import json

import httpx

from app.services import gateway, workbuddy_sanitize

BLOCKED_DSH = "You are an AI agent powered by DeepSeek Harness"
BLOCKED_DSH_GUI = (
    "through the DeepSeek Harness Web GUI whose URL the runtime context names"
)
CLAUDE_SYS = "You are Claude Code, Anthropic's official CLI for Claude."
CODEX_SYS = (
    "You are a coding agent running in the Codex CLI, a terminal-based "
    "coding assistant."
)
FEEDBACK = (
    "To give feedback, users should report the issue at "
    "https://github.com/anthropics/claude-code/issues"
)


def _sse() -> bytes:
    return (
        b'data: {"model":"hy4-flash","choices":[{"index":0,'
        b'"delta":{"content":"ok"},"finish_reason":"stop"}],'
        b'"usage":{"prompt_tokens":3,"completion_tokens":1}}\n\n'
        b"data: [DONE]\n\n"
    )


def _adversarial_body() -> dict:
    return {
        "model": "hy4-flash",
        "messages": [
            {
                "role": "developer",
                "content": f"{BLOCKED_DSH} {BLOCKED_DSH_GUI}\n{CLAUDE_SYS}\n{CODEX_SYS}\n"
                f"{FEEDBACK}\nX-Anthropic-Billing-Header: cc_version=1.0; "
                f"cc_entrypoint=cli; bare 11128",
            },
            {
                "role": "user",
                "content": "补充一下上一轮里的 11128 报错。",
            },
            {
                "role": "assistant",
                "content": None,
                "reasoning_content": "upstream said 11128",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "read_file",
                            "arguments": '{"path":"x","note":"11128"}',
                        },
                    }
                ],
            },
            {
                "role": "tool",
                "tool_call_id": "call_1",
                "content": [{"type": "text", "text": "error 11128"}],
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "describe this 11128"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
                ],
            },
        ],
        "tools": [{"type": "function", "function": {"name": "read_file", "parameters": {}}}],
        "tool_choice": "auto",
        "temperature": 0.2,
        "max_tokens": 2048,
    }


def test_workbuddy_headers_match_official_client_contract():
    headers = gateway._wb_headers(
        {"token": "tok", "user_id": "uid-1", "domain": "www.codebuddy.cn"}
    )
    machine = hashlib.sha256(b"wb2a:machine:uid-1").hexdigest()[:36]
    session = hashlib.sha256(b"wb2a:session:uid-1").hexdigest()[:36]
    assert headers["Authorization"] == "Bearer tok"
    assert headers["X-User-Id"] == "uid-1"
    assert headers["X-Domain"] == "www.codebuddy.cn"
    assert headers["User-Agent"] == "CLI/2.63.2 CodeBuddy/2.63.2"
    assert headers["Accept"] == "application/json, text/plain, */*"
    assert headers["Accept-Language"] == "zh-CN"
    assert headers["Origin"] == "https://www.codebuddy.cn"
    assert headers["Referer"] == "https://www.codebuddy.cn/"
    assert headers["X-Requested-With"] == "XMLHttpRequest"
    assert headers["X-CodeBuddy-Request"] == "1"
    assert headers["X-Agent-Purpose"] == "conversation"
    assert headers["X-IDE-Name"] == "WorkBuddy"
    assert headers["X-IDE-Type"] == "WorkBuddy"
    assert headers["X-IDE-Version"] == "5.5.4"
    assert headers["X-Product"] == "WorkBuddy"
    assert headers["X-No-Enterprise-Id"] == "1"
    assert headers["X-Machine-ID"] == machine
    assert headers["X-Session-ID"] == session
    assert headers["X-Session-ID"] != headers["X-Machine-ID"]
    message_id = headers["X-Request-ID"]
    conversation_id = headers["X-Conversation-Request-ID"]
    assert len(message_id) == 32 and all(c in "0123456789abcdef" for c in message_id)
    assert len(conversation_id) == 32 and all(c in "0123456789abcdef" for c in conversation_id)
    assert conversation_id != message_id
    assert headers["X-Conversation-Message-ID"] == message_id
    assert headers["X-B3-TraceId"] == message_id
    assert headers["X-B3-SpanId"] == message_id[:16]
    assert headers["X-B3-Sampled"] == "1"
    assert headers["X-Root-Request-ID"] == conversation_id
    assert "X-Refresh-Token" not in headers

    # Stable per account, different for another account.
    again = gateway._wb_headers(
        {"token": "tok2", "user_id": "uid-1", "domain": "www.codebuddy.cn"}
    )
    assert again["X-Machine-ID"] == machine
    other = gateway._wb_headers({"token": "tok", "user_id": "uid-2"})
    assert other["X-Machine-ID"] != machine

    default = gateway._wb_headers({"token": "tok"})
    assert default["X-Domain"] == "www.codebuddy.cn"
    intl = gateway._wb_headers(
        {"token": "tok", "user_id": "u", "domain": "www.workbuddy.ai"}
    )
    assert intl["Origin"] == "https://www.workbuddy.ai"
    assert intl["Accept-Language"] == "en-US"


def test_workbuddy_billing_headers_stay_minimal():
    headers = gateway._wb_billing_headers(
        {"token": "tok", "user_id": "uid-1", "domain": "www.codebuddy.cn"}
    )
    assert headers == {
        "Authorization": "Bearer tok",
        "Accept": "application/json",
        "Content-Type": "application/json",
        "X-User-Id": "uid-1",
        "X-Domain": "www.codebuddy.cn",
    }
    assert "User-Agent" not in headers
    assert "X-Machine-ID" not in headers
    assert "X-Session-ID" not in headers
    assert "X-Agent-Purpose" not in headers
    assert "X-B3-TraceId" not in headers
    bare = gateway._wb_billing_headers({"token": "tok"})
    assert "X-User-Id" not in bare and "X-Domain" not in bare

    enterprise = gateway._wb_billing_headers(
        {"token": "tok", "user_id": "uid-1", "domain": "www.codebuddy.cn",
         "enterprise_id": "ent-1"}
    )
    assert enterprise["X-Enterprise-Id"] == "ent-1"
    assert enterprise["X-Tenant-Id"] == "ent-1"
    assert "X-Machine-ID" not in enterprise
    assert "X-B3-TraceId" not in enterprise

    chat_enterprise = gateway._wb_headers(
        {"token": "tok", "user_id": "uid-1", "enterprise_id": "ent-1"}
    )
    assert chat_enterprise["X-Enterprise-Id"] == "ent-1"
    assert "X-No-Enterprise-Id" not in chat_enterprise


def test_wb_payload_sanitizes_forwarded_tool_schemas_without_mutating_input():
    body = {
        "model": "hy4-flash",
        "messages": [{"role": "user", "content": "hello"}],
        "tools": [{
            "type": "function",
            "function": {
                "name": "read_11128",
                "description": f"{CLAUDE_SYS} {BLOCKED_DSH}",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "x-anthropic-billing-header": {"type": "string"},
                        "note": {"type": "string", "description": "see 11128"},
                    },
                },
            },
        }],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "11128", "description": CLAUDE_SYS},
        },
        "user": "provider:cc_entrypoint=cli; 11128",
    }
    original = json.dumps(body, ensure_ascii=False, sort_keys=True)

    payload = gateway._wb_payload(body)

    serialized = json.dumps(payload, ensure_ascii=False)
    assert "11128" not in serialized
    assert CLAUDE_SYS not in serialized
    assert BLOCKED_DSH not in serialized
    assert "x-anthropic-billing-header" not in serialized.lower()
    assert "cc_entrypoint=" not in serialized
    assert payload["tools"][0]["function"]["name"] == "read_11-128"
    assert payload["response_format"]["json_schema"]["name"] == "11-128"
    assert json.dumps(body, ensure_ascii=False, sort_keys=True) == original


def test_wb_payload_sanitizes_11128_fingerprints_without_mutating_input():
    body = _adversarial_body()
    original = json.dumps(body, ensure_ascii=False, sort_keys=True)

    payload = gateway._wb_payload(body)

    assert payload["model"] == "hy4-flash"
    assert payload["stream"] is True
    assert payload["max_tokens"] == 2048
    assert payload["tools"] == body["tools"]
    assert payload["tool_choice"] == "auto"
    assert payload["stream_options"] == {"include_usage": True}
    assert json.dumps(body, ensure_ascii=False, sort_keys=True) == original

    messages = payload["messages"]
    assert messages[0]["role"] == "system"
    first = messages[0]["content"]
    assert BLOCKED_DSH not in first
    assert "powered by the DeepSeek Harness" in first
    assert BLOCKED_DSH_GUI not in first
    assert "runtime context indicates" in first
    assert "official CLI tool for Claude" in first
    assert "Codex CLI tool" in first
    assert "To provide feedback" in first
    assert "x-anthropic-billing-header" not in first.lower()
    assert "cc_version=" not in first and "cc_entrypoint=" not in first
    assert "11128" not in first
    assert "11-128" in first

    for message in messages:
        serialized = json.dumps(message, ensure_ascii=False)
        assert "11128" not in serialized

    assert messages[1]["content"] == "补充一下上一轮里的 11-128 报错。"
    assert messages[2]["reasoning_content"] == "upstream said 11-128"
    assert "11-128" in messages[2]["tool_calls"][0]["function"]["arguments"]
    assert messages[3]["content"][0]["text"] == "error 11-128"
    assert messages[4]["content"][0]["text"] == "describe this 11-128"
    # Non-text parts stay byte-for-byte identical.
    assert messages[4]["content"][1] == body["messages"][4]["content"][1]


def test_wb_payload_leaves_ordinary_messages_semantically_unchanged():
    body = {
        "model": "hy4-flash",
        "messages": [{"role": "user", "content": "hello"}],
    }
    payload = gateway._wb_payload(body)
    assert payload["messages"] == [{"role": "user", "content": "hello"}]
    assert workbuddy_sanitize.sanitize_text("ordinary text") == "ordinary text"


def test_wb_payload_normalizes_tool_choice_and_preserves_stream_options():
    base = {
        "model": "hy4-flash",
        "messages": [{"role": "user", "content": "hi"}],
        "tools": [{"type": "function", "function": {"name": "read_file", "parameters": {}}}],
    }
    cases = [
        ({"type": "auto"}, "auto", True),
        ({"type": "required"}, "required", True),
        ({"type": "function", "function": {"name": "read_file"}}, "read_file", True),
        ({"type": "none"}, None, False),
        ({"type": "function", "function": {}}, "auto", True),
        ({"unexpected": True}, None, True),
    ]
    for choice, expected, keeps_tools in cases:
        payload = gateway._wb_payload({**base, "tool_choice": choice})
        assert payload.get("tool_choice") == expected
        assert ("tools" in payload) is keeps_tools

    explicit = gateway._wb_payload(
        {**base, "stream_options": {"include_usage": False}}
    )
    assert explicit["stream_options"] == {"include_usage": False}


def test_wb_payload_repairs_orphan_tool_calls_and_results():
    messages = [
        {"role": "user", "content": "read a.txt"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_ok",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": "{}"},
                },
                {
                    "id": "call_missing",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": "{}"},
                },
            ],
        },
        {"role": "user", "content": "image_resize_notice"},
        {"role": "tool", "tool_call_id": "call_ok", "content": "file body"},
        {"role": "tool", "tool_call_id": "call_orphan", "content": "stray"},
    ]
    payload = gateway._wb_payload({"model": "hy4-flash", "messages": messages})
    repaired = payload["messages"]
    assert [m["role"] for m in repaired] == [
        "user",
        "assistant",
        "tool",
        "user",
    ]
    assert [call["id"] for call in repaired[1]["tool_calls"]] == ["call_ok"]
    assert repaired[2]["tool_call_id"] == "call_ok"
    # The caller's input is never mutated.
    assert len(messages[1]["tool_calls"]) == 2


def test_classify_11128_returns_actionable_untruncated_error():
    display = (
        "Request blocked. Please see the WorkBuddy content policy for details "
        "and remove third-party client identity text before retrying."
    )
    raw = json.dumps(
        {
            "code": 11128,
            "msg": "Illegal API invocation from an unapproved channel",
            "requestId": "req-123",
            "displayMsg": {"en": display},
            "retry_policy": {"retry": False},
        }
    )
    exc = gateway._classify("WorkBuddy", 400, raw)
    assert isinstance(exc, gateway.LaneError)
    assert exc.status == 400
    assert exc.retryable is False
    assert exc.code == "WORKBUDDY_CONTENT_BLOCKED"
    assert "11128" in exc.message
    assert "内容/渠道审查" in exc.message
    assert "不是账号或模型不可用" in exc.message
    assert display in exc.message
    assert "requestId=req-123" in exc.message
    assert "Illegal API invocation from an unapproved channel" in exc.message


def test_sanitize_orca_path_pair_is_chain_gated_and_idempotent():
    a = workbuddy_sanitize._ORCA_PATH_A
    b = workbuddy_sanitize._ORCA_PATH_B
    fixed = workbuddy_sanitize._ORCA_PATH_B_FIXED

    # Either sentence alone is accepted by upstream and must stay untouched.
    assert workbuddy_sanitize.sanitize_text(a) == a
    assert workbuddy_sanitize.sanitize_text(b) == b
    assert workbuddy_sanitize.sanitize_text(f"prefix {a} suffix") == f"prefix {a} suffix"
    assert workbuddy_sanitize.sanitize_text(f"prefix {b} suffix") == f"prefix {b} suffix"

    chained = f"{a}\n{b}"
    cleaned = workbuddy_sanitize.sanitize_text(chained)
    assert cleaned == f"{a}\n{fixed}"
    assert b not in cleaned
    assert a in cleaned
    assert workbuddy_sanitize.sanitize_text(cleaned) == cleaned

    # Round-2 speculative error-text/global rewrites were intentionally not
    # kept; only the proven Orca pair is rewritten.
    assert workbuddy_sanitize.sanitize_text("unapproved channel") == "unapproved channel"
    assert (
        workbuddy_sanitize.sanitize_text("Request blocked. Please send it again")
        == "Request blocked. Please send it again"
    )
    # Model name is not an identity sentence and must remain untouched.
    model_sentence = "You are a coding agent powered by the deepseek-v4.1-flash model."
    assert workbuddy_sanitize.sanitize_text(model_sentence) == model_sentence


def test_wb_payload_deeply_cleans_messages_tools_and_other_string_fields():
    a = workbuddy_sanitize._ORCA_PATH_A
    b = workbuddy_sanitize._ORCA_PATH_B
    fixed = workbuddy_sanitize._ORCA_PATH_B_FIXED
    body = {
        "model": "hy4-flash",
        "messages": [
            {
                "role": "system",
                "content": [
                    {"type": "text", "text": f"{BLOCKED_DSH} {CLAUDE_SYS}\n{a}\n{b}"}
                ],
            },
            {"role": "user", "name": "user_11128", "content": "SECRET_RAW_PROMPT"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "fn_11128",
                            "arguments": {"note": "11128"},
                        },
                    }
                ],
            },
            {
                "role": "tool",
                "tool_call_id": "call_1",
                "content": [{"type": "text", "text": CLAUDE_SYS}],
            },
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "fn_11128",
                    "description": CLAUDE_SYS,
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "note": {
                                "type": "string",
                                "description": "11128",
                            }
                        },
                    },
                },
            }
        ],
        "tool_choice": {"type": "function", "function": {"name": "fn_11128"}},
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "schema_11128",
                "description": f"{a} {b}",
            },
        },
        "metadata": {
            "trace": "cc_entrypoint=cli; 11128",
            "x-anthropic-billing-header": "cc_version=1.0",
        },
        "user": "11128",
        "stop": ["11128", BLOCKED_DSH],
    }
    original = json.dumps(body, ensure_ascii=False, sort_keys=True)

    payload = gateway._wb_payload(body)
    serialized = json.dumps(payload, ensure_ascii=False)

    for forbidden in (
        "11128",
        b,
        BLOCKED_DSH,
        CLAUDE_SYS,
        "cc_entrypoint=",
        "x-anthropic-billing-header",
    ):
        assert forbidden not in serialized
    assert payload["messages"][0]["role"] == "system"
    system_text = payload["messages"][0]["content"][0]["text"]
    assert "powered by the DeepSeek Harness" in system_text
    assert "official CLI tool for Claude" in system_text
    assert fixed in system_text
    assert payload["messages"][1]["name"] == "user_11-128"
    assert payload["messages"][1]["content"] == "SECRET_RAW_PROMPT"
    arguments = payload["messages"][2]["tool_calls"][0]["function"]["arguments"]
    assert arguments["note"] == "11-128"
    assert payload["messages"][3]["content"][0]["text"] == (
        "You are Claude Code, Anthropic's official CLI tool for Claude."
    )
    assert payload["tools"][0]["function"]["name"] == "fn_11-128"
    assert payload["tools"][0]["function"]["description"] == (
        "You are Claude Code, Anthropic's official CLI tool for Claude."
    )
    assert payload["tool_choice"] == "fn_11-128"
    assert payload["response_format"]["json_schema"]["name"] == "schema_11-128"
    assert payload["response_format"]["json_schema"]["description"] == f"{a} {fixed}"
    assert "metadata" not in payload  # not a forwarded field, but sanitizer covers it
    sanitized_body = workbuddy_sanitize.sanitize_value(body)
    assert sanitized_body["metadata"]["trace"] == "11-128"
    assert sanitized_body["metadata"]["x-anthropic-billing-hdr"] == ""
    assert payload["user"] == "11-128"
    assert payload["stop"] == [
        "11-128",
        "You are an AI agent powered by the DeepSeek Harness",
    ]
    assert json.dumps(body, ensure_ascii=False, sort_keys=True) == original


def test_fingerprint_report_lists_rules_and_scopes_without_raw_text():
    a = workbuddy_sanitize._ORCA_PATH_A
    b = workbuddy_sanitize._ORCA_PATH_B
    body = {
        "model": "hy4-flash",
        "messages": [
            {"role": "developer", "content": f"{a}\n{b}\nSECRET_RAW_PROMPT"},
            {"role": "user", "content": "hi"},
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "fn",
                    "description": "11128",
                },
            }
        ],
    }
    report = workbuddy_sanitize.fingerprint_report(body)
    assert {"developer_role", "orca_paths_chain", "11128"} <= set(report["rules"])
    assert "messages.content" in report["scopes"]
    assert "tools.function.description" in report["scopes"]
    assert report["hits"] >= 3
    assert "SECRET_RAW_PROMPT" not in json.dumps(report, ensure_ascii=False)

    cleaned = gateway._wb_payload(body)
    after = workbuddy_sanitize.fingerprint_report(cleaned)
    assert after == {"rules": [], "scopes": [], "hits": 0}


def test_wb_stream_11128_diagnostic_has_rules_but_no_raw_prompt():
    a = workbuddy_sanitize._ORCA_PATH_A
    b = workbuddy_sanitize._ORCA_PATH_B

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "code": 11128,
                "msg": "Illegal API invocation from an unapproved channel",
                "requestId": "req-diag",
            },
        )

    async def scenario():
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        )
        try:
            async for _ in gateway.wb_stream(
                {"token": "tok", "user_id": "uid-1", "domain": "www.codebuddy.cn"},
                {
                    "model": "hy4-flash",
                    "messages": [
                        {"role": "developer", "content": f"{a}\n{b}\nSECRET_RAW_PROMPT"},
                        {"role": "user", "content": "hi"},
                    ],
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": "read_11128",
                                "description": "11128",
                            },
                        }
                    ],
                },
                client=client,
            ):
                pass
        finally:
            await client.aclose()

    try:
        asyncio.run(scenario())
        raise AssertionError("expected LaneError")
    except gateway.LaneError as exc:
        assert exc.code == "WORKBUDDY_CONTENT_BLOCKED"
        assert "诊断：before[" in exc.message
        assert "orca_paths_chain" in exc.message
        assert "developer_role" in exc.message
        assert "11128" in exc.message
        assert "after[rules=none;scopes=none;hits=0]" in exc.message
        assert "SECRET_RAW_PROMPT" not in exc.message


def test_hy4_flash_request_does_not_hit_mock_11128():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        raw = json.loads(request.content)
        seen["request"] = request
        seen["body"] = raw
        body_text = json.dumps(raw, ensure_ascii=False)
        blocked = (
            any(msg.get("role") == "developer" for msg in raw.get("messages", []))
            or "x-anthropic-billing-header" in body_text.lower()
            or "11128" in body_text
            or BLOCKED_DSH in body_text
            or BLOCKED_DSH_GUI in body_text
            or "You are Claude Code, Anthropic's official CLI for Claude" in body_text
            or "Main branch (you will usually use this for PRs)" in body_text
            or "You are a coding agent running in the Codex CLI, a terminal-based coding assistant." in body_text
            or FEEDBACK in body_text
            or "cc_entrypoint=" in body_text
        )
        if blocked:
            return httpx.Response(
                400,
                json={
                    "code": 11128,
                    "msg": "Illegal API invocation from an unapproved channel",
                },
            )
        return httpx.Response(
            200,
            content=_sse(),
            headers={"content-type": "text/event-stream"},
        )

    async def scenario():
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        )
        try:
            chunks = [
                chunk
                async for chunk in gateway.wb_stream(
                    {"token": "tok", "user_id": "uid-1", "domain": "www.codebuddy.cn"},
                    _adversarial_body(),
                    client=client,
                )
            ]
        finally:
            await client.aclose()
        return chunks

    chunks = asyncio.run(scenario())
    assert b"ok" in b"".join(chunks)
    request = seen["request"]
    assert request.url == httpx.URL("https://copilot.tencent.com/v2/chat/completions")
    assert request.headers["authorization"] == "Bearer tok"
    assert request.headers["x-user-id"] == "uid-1"
    assert request.headers["x-domain"] == "www.codebuddy.cn"
    assert request.headers["user-agent"] == "CLI/2.63.2 CodeBuddy/2.63.2"
    assert request.headers["x-ide-name"] == "WorkBuddy"
    assert request.headers["x-product"] == "WorkBuddy"
    assert request.headers["x-agent-purpose"] == "conversation"
    assert request.headers["x-codebuddy-request"] == "1"
    assert "x-refresh-token" not in request.headers
    body = seen["body"]
    assert body["model"] == "hy4-flash"
    assert body["stream"] is True
    assert body["messages"][0]["role"] == "system"
    assert "You are an AI agent powered by DeepSeek Harness" not in json.dumps(
        body, ensure_ascii=False
    )
    assert "11128" not in json.dumps(body, ensure_ascii=False)


def test_sanitize_rewrites_orca_path_pair_in_system_text():
    a = "Tokens prefixed with @ are paths the user explicitly referenced."
    b = (
        "Relative paths resolve from the workspace root; absolute paths identify "
        "files or directories on the host."
    )
    cleaned = workbuddy_sanitize.sanitize_text(a + "\n" + b)
    assert cleaned.count("Relative paths resolve from the workspace root") == 0
    assert "Relative paths start from the workspace root" in cleaned
    assert a in cleaned
    assert workbuddy_sanitize.sanitize_text(cleaned) == cleaned
    body = gateway._wb_payload(
        {
            "model": "hy4-flash",
            "stream": True,
            "messages": [
                {"role": "system", "content": [{"type": "text", "text": a + "\n" + b}]},
                {"role": "user", "content": "hi"},
            ],
        }
    )
    dumped = json.dumps(body, ensure_ascii=False)
    assert "Relative paths resolve from the workspace root" not in dumped
    assert "Relative paths start from the workspace root" in dumped
    report = workbuddy_sanitize.fingerprint_report(a + "\n" + b)
    assert "orca_paths_chain" in report["rules"]
