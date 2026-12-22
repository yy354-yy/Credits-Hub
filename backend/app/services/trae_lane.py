"""Text chat via the two TRAE CN SOLO functions, sharing a Hub account."""
from __future__ import annotations

import json
import time
import uuid
from typing import AsyncIterator

import httpx

from ..adapters import trae_real
from . import gateway

URL = "https://trae-api-cn.mchost.guru/api/agent/v3/llm_utils_chat"


def _payload(channel: str, body: dict) -> dict:
    model = body.get("model")
    if model not in gateway.LANE_MODELS[channel]:
        raise gateway.LaneError(400, "此 TRAE 通道暂仅支持 glm-5.3-flash")
    if body.get("tools") or body.get("functions"):
        raise gateway.LaneError(400, "TRAE 通道暂不支持工具调用")
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        raise gateway.LaneError(400, "请提供对话消息")
    result = []
    for msg in messages:
        if not isinstance(msg, dict) or msg.get("role") not in ("developer", "system", "user", "assistant"):
            raise gateway.LaneError(400, "TRAE 不支持该消息角色")
        content = msg.get("content")
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        if not isinstance(content, list) or not content or not all(
            isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str)
            for p in content
        ):
            raise gateway.LaneError(400, "TRAE 通道暂仅支持文本消息")
        result.append({"role": "system" if msg["role"] == "developer" else msg["role"],
                       "content": [{"type": "text", "text": p["text"]} for p in content]})
    payload = {"function": gateway.TRAE_FUNCTIONS[channel], "model": model, "config_name": model,
               "stream": True, "messages": result}
    for key in ("max_tokens", "temperature", "top_p", "stop"):
        if key in body:
            payload[key] = body[key]
    if "max_completion_tokens" in body:
        payload["max_tokens"] = body["max_completion_tokens"]
    return payload


async def _events(
    channel: str,
    auth: dict,
    body: dict,
    usage: dict,
    *,
    state: dict | None = None,
    client: httpx.AsyncClient | None = None,
) -> AsyncIterator[str]:
    http = client or gateway.get_async_client()
    payload = _payload(channel, body)
    headers = trae_real._headers(auth)
    headers.update({"X-Ide-Token": auth["access_token"], "Accept": "text/event-stream",
                    "X-App-Version-Code": trae_real.IDE_VERSION_CODE,
                    "X-App-Version": auth.get("ide_version") or trae_real.IDE_VERSION})
    seen = False
    finish = None
    async with http.stream("POST", URL, headers=headers, json=payload) as resp:
        if resp.status_code != 200:
            await resp.aread()
            status = resp.status_code if 400 <= resp.status_code < 600 else 502
            raise gateway.LaneError(status, f"TRAE 请求失败（HTTP {resp.status_code}）",
                                    code="TRAE_LIMIT" if status == 429 else None)
        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                finish = finish or "stop"
                break
            if not raw:
                continue
            try:
                event = json.loads(raw)
            except ValueError as exc:
                raise gateway.LaneError(502, "TRAE 返回了无效数据") from exc
            if not isinstance(event, dict):
                raise gateway.LaneError(502, "TRAE 消息格式异常")
            code = str(event.get("code") or 0)
            if code in ("4011", "4007", "3004", "4021"):
                raise gateway.LaneError(429, f"TRAE 通道受限（{code}），请稍后重试", code="TRAE_LIMIT")
            if code in ("1001", "1002"):
                raise gateway.LaneError(401, "TRAE 授权失效，请重新登录")
            if code != "0" or event.get("error"):
                raise gateway.LaneError(502, "TRAE 拒绝了对话请求" + (f"（{code}）" if code.isdigit() else ""))
            stats = event.get("usage") or event
            if isinstance(stats, dict):
                for key, alt in (("prompt_tokens", "input_tokens"), ("completion_tokens", "output_tokens")):
                    value = stats.get(key, stats.get(alt))
                    if isinstance(value, int) and value >= 0:
                        usage[key] = value
            text = event.get("response")
            if isinstance(text, str) and text:
                seen = True
                yield text
            if event.get("finish_reason"):
                finish = event["finish_reason"]
    if not seen or finish not in ("stop", "length", "content_filter"):
        raise gateway.LaneError(502, "TRAE 未返回正文或响应中断")
    usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
    if state is not None:
        state["finish"] = finish


def _usage():
    return {"prompt_tokens": 0, "completion_tokens": 0}


def _base(body: dict, kind: str) -> dict:
    return {"id": "chatcmpl-" + uuid.uuid4().hex, "created": int(time.time()),
            "object": kind, "model": body["model"]}


async def chat(channel: str, auth: dict, body: dict, *, client: httpx.AsyncClient | None = None):
    usage = _usage()
    state: dict = {}
    parts = []
    events = _events(channel, auth, body, usage, state=state, client=client)
    while True:
        try:
            parts.append(await anext(events))
        except StopAsyncIteration:
            finish = state.get("finish") or "stop"
            break
    message = {"role": "assistant", "content": "".join(parts)}
    return {**_base(body, "chat.completion"), "usage": usage,
            "choices": [{"index": 0, "message": message, "finish_reason": finish}]}, usage


async def stream(
    channel: str,
    auth: dict,
    body: dict,
    *,
    client: httpx.AsyncClient | None = None,
) -> AsyncIterator[bytes]:
    usage = _usage()
    base = _base(body, "chat.completion.chunk")

    def chunk(delta, finish=None):
        obj = {**base, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
        if finish:
            obj["usage"] = usage
        return ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode()

    state: dict = {}
    events = _events(channel, auth, body, usage, state=state, client=client)
    first = True
    while True:
        try:
            text = await anext(events)
        except StopAsyncIteration:
            yield chunk({}, state.get("finish") or "stop")
            break
        delta = {"content": text}
        if first:
            delta["role"] = "assistant"
            first = False
        yield chunk(delta)
    yield b"data: [DONE]\n\n"
