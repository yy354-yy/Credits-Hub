"""OpenAI / Anthropic compatible forwarding surface, served by the Hub itself.

Mounted at the application root (``/v1/...``) so existing clients only swap the
base URL. Authentication is a Hub gateway key (``sk-hub-...``), never the
session cookie: a browser session must not be able to spend credits by accident.

Routing:

* ``model`` given as ``lane/model`` (``wb/auto``, ``mm/MiniMax-M3``) picks the lane;
* a bare model name picks the key's first allowed lane that lists that model;
* the account is always the key owner's own account, falling back to a shared one.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any
from urllib.parse import quote

import anyio
from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse

from ..core.errors import ApiError
from ..services import credentials, zhima_lane
from ..services import gateway as lanes
from ..services import users as users_service
from .deps import get_cipher, get_db

router = APIRouter(tags=["gateway"])


def _header_value(label: str | None) -> str:
    """账号名可能带中文（``YY-微信号``），HTTP 头只能是 latin-1，必须百分号编码。

    2026-12-18 实测：workbuddy 那条中文标签让 ``JSONResponse`` 在写头时抛
    ``UnicodeEncodeError: 'latin-1' codec can't encode``，整个请求变成 500
    「服务内部错误」—— 纯文本也一样挂，跟模型能力无关。
    """
    return quote(str(label or "")[:40], safe="")


def _sniff_usage(block: bytes, acc: dict[str, int]) -> None:
    """从 SSE 块里捞 ``usage``：流式请求的 token 用量只能这样拿到。

    2026-12-18 实测：芝麻兼容层、MiniMax 翻译层、workbuddy 透传在流里都带
    ``usage``（芝麻形如 ``prompt_tokens/completion_tokens/total_tokens``，
    Anthropic 形如 ``input_tokens/output_tokens``）。以前流式一律记 0，
    所以「ZM调用统计」的今日/本周/总 Tokens 恒为 0。
    """
    if isinstance(block, (bytes, bytearray)):
        if b"usage" not in block:
            return
        text = block.decode("utf-8", "replace")
    else:
        text = str(block)
        if "usage" not in text:
            return
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        raw = line[5:].strip()
        if not raw or raw == "[DONE]":
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        usage = obj.get("usage")
        if not isinstance(usage, dict):
            continue
        pin = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        pout = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        if pin:
            acc["prompt_tokens"] = pin
        if pout:
            acc["completion_tokens"] = pout



# --------------------------------------------------------------------------- #
# auth
# --------------------------------------------------------------------------- #
def _plain_key(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.headers.get("x-api-key")


def _require_key(request: Request) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    db = get_db(request)
    key = users_service.resolve_key(db, _plain_key(request))
    if key is None:
        return None, JSONResponse(
            {"error": {"message": "invalid api key", "type": "auth"}}, status_code=401
        )
    reason = users_service.rate_limited(db, key)
    if reason:
        return None, JSONResponse(
            {"error": {"message": reason, "type": "rate_limit"}}, status_code=429
        )
    return key, None


# --------------------------------------------------------------------------- #
# wire conversions
# --------------------------------------------------------------------------- #
def _anthropic_image_block(block: dict[str, Any]) -> dict[str, Any] | None:
    """Anthropic 的 image block → OpenAI 的 image_url。"""
    source = block.get("source")
    if not isinstance(source, dict):
        return None
    if source.get("type") == "base64" and source.get("data"):
        media = str(source.get("media_type") or "image/png")
        url = f"data:{media};base64,{source['data']}"
    elif source.get("type") == "url" and source.get("url"):
        url = str(source["url"])
    else:
        return None
    return {"type": "image_url", "image_url": {"url": url}}


def _openai_content_from_anthropic(blocks: list[Any]) -> Any:
    """Anthropic text/image blocks -> OpenAI text/image_url content."""
    parts: list[dict[str, Any]] = []
    texts: list[str] = []
    for block in blocks:
        if isinstance(block, str):
            parts.append({"type": "text", "text": block})
            texts.append(block)
        elif isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text") or "")
            parts.append({"type": "text", "text": text})
            texts.append(text)
        elif isinstance(block, dict) and block.get("type") == "image":
            # 图片原样转成 OpenAI 的 image_url，绝不悄悄丢掉
            image = _anthropic_image_block(block)
            if image:
                parts.append(image)
    if any(part["type"] == "image_url" for part in parts):
        return parts
    return "\n".join(texts)


def _anthropic_tools(body: dict[str, Any]) -> list[dict[str, Any]]:
    tools = body.get("tools")
    if not isinstance(tools, list):
        return []
    out: list[dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        name = tool.get("name")
        if not isinstance(name, str) or not name:
            continue
        schema = tool.get("input_schema")
        function: dict[str, Any] = {
            "name": name,
            "parameters": schema if isinstance(schema, dict) else {
                "type": "object", "properties": {},
            },
        }
        if tool.get("description"):
            function["description"] = str(tool["description"])
        out.append({"type": "function", "function": function})
    return out


def _anthropic_tool_choice(choice: Any) -> Any:
    if isinstance(choice, str):
        return {"auto": "auto", "any": "required", "none": "none"}.get(choice)
    if not isinstance(choice, dict):
        return None
    kind = choice.get("type")
    if kind in {"auto", "none"}:
        return kind
    if kind == "any":
        return "required"
    if kind == "tool" and choice.get("name"):
        return {"type": "function", "function": {"name": str(choice["name"])}}
    return None


def _anthropic_to_openai(body: dict[str, Any]) -> dict[str, Any]:
    """Anthropic Messages request -> OpenAI Chat Completions request.

    Tool use is a first-class part of the wire: Claude Code / Codex send
    ``tools`` plus ``tool_use`` / ``tool_result`` blocks.  Dropping those made
    coding agents answer that they could not see the workspace, so keep the
    full round trip here.
    """
    messages: list[dict[str, Any]] = []
    system = body.get("system")
    if system:
        if isinstance(system, str):
            text = system
        elif isinstance(system, list):
            text = "\n".join(
                str(block.get("text") or "")
                for block in system
                if isinstance(block, dict) and block.get("type") == "text"
            )
        else:
            text = json.dumps(system, ensure_ascii=False)
        messages.append({"role": "system", "content": text})
    for msg in body.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "user")
        content = msg.get("content")
        if isinstance(content, list):
            if role == "assistant":
                tool_calls: list[dict[str, Any]] = []
                thinking: list[str] = []
                regular_blocks: list[Any] = []
                for block in content:
                    if not isinstance(block, dict):
                        regular_blocks.append(block)
                        continue
                    kind = block.get("type")
                    if kind == "tool_use":
                        tool_calls.append({
                            "id": str(block.get("id") or ("call_" + uuid.uuid4().hex[:12])),
                            "type": "function",
                            "function": {
                                "name": str(block.get("name") or ""),
                                "arguments": json.dumps(
                                    block.get("input") if isinstance(block.get("input"), dict) else {},
                                    ensure_ascii=False,
                                ),
                            },
                        })
                    elif kind == "thinking":
                        thinking.append(str(block.get("thinking") or ""))
                    else:
                        regular_blocks.append(block)
                assistant_content = _openai_content_from_anthropic(regular_blocks)
                if tool_calls:
                    assistant_content = assistant_content or None
                assistant: dict[str, Any] = {
                    "role": "assistant",
                    "content": assistant_content,
                }
                if tool_calls:
                    assistant["tool_calls"] = tool_calls
                if thinking:
                    assistant["reasoning_content"] = "\n".join(thinking)
                messages.append(assistant)
                continue
            normal: list[Any] = []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    if normal:
                        messages.append({
                            "role": role,
                            "content": _openai_content_from_anthropic(normal),
                        })
                        normal = []
                    result = block.get("content")
                    if isinstance(result, list):
                        value = _openai_content_from_anthropic(result)
                    elif result is None:
                        value = ""
                    elif isinstance(result, str):
                        value = result
                    else:
                        value = json.dumps(result, ensure_ascii=False)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": str(block.get("tool_use_id") or ""),
                        "content": value,
                    })
                else:
                    normal.append(block)
            if normal:
                messages.append({
                    "role": role,
                    "content": _openai_content_from_anthropic(normal),
                })
            continue
        value = content if isinstance(content, str) or content is None else str(content)
        if role == "assistant" and msg.get("tool_calls"):
            messages.append({
                "role": "assistant",
                "content": value,
                "tool_calls": msg["tool_calls"],
            })
        else:
            messages.append({"role": role, "content": value or ""})
    out: dict[str, Any] = {
        "model": body.get("model"),
        "messages": messages,
        "stream": bool(body.get("stream")),
    }
    if body.get("max_tokens"):
        out["max_tokens"] = body["max_tokens"]
    if body.get("temperature") is not None:
        out["temperature"] = body["temperature"]
    tools = _anthropic_tools(body)
    if tools:
        out["tools"] = tools
        tool_choice = _anthropic_tool_choice(body.get("tool_choice"))
        if tool_choice:
            out["tool_choice"] = tool_choice
        if isinstance(body.get("tool_choice"), dict) and body["tool_choice"].get("disable_parallel_tool_use") is True:
            out["parallel_tool_calls"] = False
    return out


def _openai_to_anthropic(payload: dict[str, Any], model: str) -> dict[str, Any]:
    choice = (payload.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    content: list[dict[str, Any]] = []
    if message.get("reasoning_content"):
        content.append({"type": "thinking", "thinking": message["reasoning_content"]})
    text = message.get("content")
    if isinstance(text, list):
        for part in text:
            if isinstance(part, dict) and part.get("type") == "text":
                content.append({"type": "text", "text": str(part.get("text") or "")})
            elif isinstance(part, dict) and part.get("type") == "image_url":
                image = part.get("image_url") or {}
                url = image.get("url") if isinstance(image, dict) else image
                if isinstance(url, str) and url:
                    content.append({"type": "text", "text": f"[image: {url[:200]}]"})
    elif text:
        content.append({"type": "text", "text": str(text)})
    tool_calls = message.get("tool_calls") or []
    for call in tool_calls:
        if not isinstance(call, dict):
            continue
        function = call.get("function") if isinstance(call.get("function"), dict) else {}
        raw_args = function.get("arguments")
        tool_input: Any = {}
        if isinstance(raw_args, dict):
            tool_input = raw_args
        elif isinstance(raw_args, str) and raw_args.strip():
            try:
                parsed = json.loads(raw_args)
                tool_input = parsed if isinstance(parsed, dict) else {"value": parsed}
            except ValueError:
                tool_input = {"raw": raw_args}
        content.append({
            "type": "tool_use",
            "id": str(call.get("id") or ("toolu_" + uuid.uuid4().hex[:12])),
            "name": str(function.get("name") or ""),
            "input": tool_input,
        })
    if not content:
        content.append({"type": "text", "text": ""})
    finish = choice.get("finish_reason")
    stop_reason = "tool_use" if tool_calls else (
        "max_tokens" if finish in {"length", "max_tokens"} else "end_turn"
    )
    usage = payload.get("usage") or {}
    return {
        "id": payload.get("id") or "msg_" + str(int(time.time())),
        "type": "message",
        "role": "assistant",
        "model": payload.get("model") or model,
        "content": content,
        "stop_reason": stop_reason,
        "usage": {
            "input_tokens": int(usage.get("prompt_tokens") or 0),
            "output_tokens": int(usage.get("completion_tokens") or 0),
        },
    }


def _resolve(request: Request, key: dict[str, Any], model: str):
    """(channel, model, [账号池]) or raise ApiError.

    2026-12-18：返回整个可用账号池（按用量轮转排序），调用方按顺序试，
    某个账号 401/403/429/5xx 就换下一个 —— 多个 workbuddy 账号才真的算「池」。
    2026-12-24：Key 指定了 account_ids 时，账号池只取选中账号与通道可用账号
    的交集；裸模型名也会优先选到有选中账号的通道。
    """
    db = get_db(request)
    selected_ids = users_service.parse_account_ids(key.get("account_ids"))
    candidate_channels: list[str] | None = None
    if selected_ids:
        placeholders = ",".join("?" for _ in selected_ids)
        with db.read() as conn:
            rows = conn.execute(
                f"SELECT DISTINCT platform_id FROM accounts WHERE id IN ({placeholders})",
                selected_ids,
            ).fetchall()
        platforms = {str(row["platform_id"]) for row in rows}
        candidate_channels = [
            channel for channel, platform_id in lanes.LANE_PLATFORM.items()
            if platform_id in platforms
        ]
    channel, plain = lanes.route(model, key, candidate_channels=candidate_channels)
    if not channel:
        raise ApiError("BAD_REQUEST", f"无法从 model「{model}」判断通道；请写成 wb/auto、mm/MiniMax-M3.1-Flash", 400)
    allowed = [c.strip() for c in str(key.get("channels") or "").split(",") if c.strip()]
    if allowed and channel not in allowed:
        raise ApiError("FORBIDDEN", f"该 Key 不能使用通道 {channel}", 403)
    accounts = lanes.pool_accounts(db, int(key["user_id"]), channel, key=key)
    if not accounts:
        raise ApiError(
            "NO_ACCOUNT",
            f"{lanes.LANE_TITLE.get(channel, channel)} 还没有可用账号：请先在「账号管理」登录该平台",
            503,
        )
    return channel, plain, accounts


def _should_failover(exc: "lanes.LaneError") -> bool:
    """这个错误该换池子里的下一个账号，还是直接返回给调用方。"""
    if exc.code == "TRAE_LIMIT":
        return False
    if getattr(exc, "retryable", False):
        return True
    return int(getattr(exc, "status", 0) or 0) in (401, 402, 403, 408, 409, 429, 500, 502, 503, 504)


def _retire_account(db, account: dict[str, Any], exc: "lanes.LaneError") -> None:
    """401 说明这个账号的凭据过期了：标成 EXPIRED，别再让它每次都浪费一轮。

    过期判定会被调度器的定期校验重新写回 VALID（重新登录后），所以不是永久封禁。
    """
    if int(getattr(exc, "status", 0) or 0) != 401:
        return
    with db.write() as conn:
        conn.execute(
            "UPDATE accounts SET auth_status='EXPIRED', updated_at=? WHERE id=? AND auth_status<>'EXPIRED'",
            (int(time.time()), account["id"]),
        )
        if account.get("platform_id") == "zhima_cn":
            credentials.record_probe(
                conn,
                account["id"],
                outcome="AUTH_REQUIRED",
                http_status=401,
                safe_reason=getattr(exc, "message", None) or "芝麻登录态已失效，请重新用手机号登录",
            )


def _attempts(db, cipher, accounts):
    """依次给出 (账号, 凭据)；凭据不可用的账号直接跳过，不算一次尝试。"""
    for account in accounts[: lanes.MAX_POOL_ATTEMPTS]:
        try:
            yield account, lanes.account_secret(db, cipher, account)
        except lanes.LaneError:
            continue


async def _attempts_async(db, cipher, accounts):
    """Async variant: credential loading/decryption runs in the worker threadpool."""
    for account in accounts[: lanes.MAX_POOL_ATTEMPTS]:
        try:
            secret = await run_in_threadpool(
                lanes.account_secret, db, cipher, account
            )
        except lanes.LaneError:
            continue
        yield account, secret


async def _close_stream(gen) -> None:
    aclose = getattr(gen, "aclose", None)
    if aclose is not None:
        try:
            await aclose()
        except BaseException:  # noqa: BLE001
            pass


class _GatewayStreamingResponse(StreamingResponse):
    """StreamingResponse that always closes the relay generator on disconnect.

    Uvicorn advertises ASGI spec 2.3, so Starlette cancels ``stream_response``
    as soon as the client disconnects. The cancellation can land while the relay
    async generator is suspended at a ``yield`` (not inside its own await), in
    which case the generator body is not resumed and its ``finally`` block would
    wait for garbage collection. Closing the body iterator here, under a shield,
    runs the relay's shielded cleanup/logging immediately and releases the
    upstream response. The same path covers ASGI 2.4 where ``send`` raises.
    """

    async def stream_response(self, send) -> None:
        try:
            await super().stream_response(send)
        finally:
            with anyio.CancelScope(shield=True):
                await _close_stream(self.body_iterator)


ZHIMA_REAUTH_MESSAGE = "芝麻登录态已失效，请重新用手机号登录"


def _zhima_auth_failure(channel: str, exc: "lanes.LaneError") -> bool:
    return channel == "zhima" and int(getattr(exc, "status", 0) or 0) in (401, 403)


def _retry_secret(secret: dict[str, Any], fresh: dict[str, Any]) -> dict[str, Any]:
    return {
        **secret,
        "token": fresh["access_token"],
        "refresh_token": fresh.get("refresh_token") or secret.get("refresh_token") or "",
        "expires_at": fresh.get("expires_at") or 0,
    }


async def _refresh_zhima_or_raise(
    db, cipher, account, exc: "lanes.LaneError", *, client
) -> dict[str, Any]:
    try:
        fresh = await lanes.arefresh_zhima_account(
            db, cipher, account, client=client
        )
    except zhima_lane.ZhimaError as refresh_exc:
        if refresh_exc.kind == "transient":
            raise lanes.LaneError(
                503,
                refresh_exc.message,
                code="UPSTREAM",
                retryable=True,
            ) from refresh_exc
        fresh = None
    if not fresh or not fresh.get("access_token"):
        raise lanes.LaneError(401, ZHIMA_REAUTH_MESSAGE, code="AUTH_REQUIRED") from exc
    return fresh


async def _chat_with_zhima_refresh(db, cipher, channel: str, account: dict[str, Any],
                                   secret: dict[str, Any], call: dict[str, Any],
                                   *, client):
    """芝麻 401/403：刷新一次凭据、落库，再重试原请求；仍失败才报重登。"""
    try:
        return await lanes.chat(channel, secret, call, client=client)
    except lanes.LaneError as exc:
        if not _zhima_auth_failure(channel, exc):
            raise
        fresh = await _refresh_zhima_or_raise(
            db, cipher, account, exc, client=client
        )
        try:
            return await lanes.chat(
                channel, _retry_secret(secret, fresh), call, client=client
            )
        except lanes.LaneError as retry_exc:
            if _zhima_auth_failure(channel, retry_exc):
                raise lanes.LaneError(
                    401, ZHIMA_REAUTH_MESSAGE, code="AUTH_REQUIRED"
                ) from retry_exc
            raise


async def _open_stream_with_zhima_refresh(db, cipher, channel: str,
                                          account: dict[str, Any],
                                          secret: dict[str, Any],
                                          call: dict[str, Any], *, client):
    """流式版：在发出第一块之前遇到芝麻 401/403 时刷新并重试一次。"""
    async def _open(sec: dict[str, Any]):
        gen = lanes.stream(channel, sec, call, client=client)
        try:
            first = await anext(gen)
        except StopAsyncIteration:
            first = b""
        return gen, first

    try:
        return await _open(secret)
    except lanes.LaneError as exc:
        if not _zhima_auth_failure(channel, exc):
            raise
        fresh = await _refresh_zhima_or_raise(
            db, cipher, account, exc, client=client
        )
        try:
            return await _open(_retry_secret(secret, fresh))
        except lanes.LaneError as retry_exc:
            if _zhima_auth_failure(channel, retry_exc):
                raise lanes.LaneError(
                    401, ZHIMA_REAUTH_MESSAGE, code="AUTH_REQUIRED"
                ) from retry_exc
            raise


def _error_type(exc) -> str:
    return str(getattr(exc, "code", None) or "upstream")


# --------------------------------------------------------------------------- #
# endpoints
# --------------------------------------------------------------------------- #
@router.get("/v1/models")
def list_models(request: Request):
    key, err = _require_key(request)
    if err:
        return err
    db = get_db(request)
    available = lanes.lane_available(db, int(key["user_id"]), key=key)
    return {"object": "list", "data": lanes.models_for(key, available)}


@router.post("/v1/chat/completions")
async def chat_completions(request: Request, body: dict[str, Any]):
    key, err = await run_in_threadpool(_require_key, request)
    if err:
        return err
    db = get_db(request)
    model = str(body.get("model") or "")
    stream = bool(body.get("stream"))
    started = time.time()
    try:
        channel, plain, accounts = await run_in_threadpool(
            _resolve, request, key, model
        )
    except ApiError as exc:
        await run_in_threadpool(
            users_service.log_usage, db, key=key, channel="none", account_id=None, model=model,
            endpoint="openai", status=exc.status,
            ms=int((time.time() - started) * 1000), stream=stream)
        return JSONResponse(exc.to_problem() if hasattr(exc, "to_problem")
                            else {"error": {"message": exc.message, "type": exc.code}},
                            status_code=exc.status)
    call = dict(body)
    call["model"] = plain
    cipher = get_cipher(request)
    client = lanes.get_async_client()
    if not stream:
        last: Any = None
        async for account, secret in _attempts_async(db, cipher, accounts):
            try:
                payload, usage = await _chat_with_zhima_refresh(
                    db, cipher, channel, account, secret, call, client=client
                )
            except lanes.LaneError as exc:
                last = exc
                await run_in_threadpool(
                    users_service.log_usage, db, key=key, channel=channel,
                    account_id=account["id"], model=plain, endpoint="openai",
                    status=exc.status, ms=int((time.time() - started) * 1000))
                await run_in_threadpool(_retire_account, db, account, exc)
                if _should_failover(exc):
                    continue
                break
            await run_in_threadpool(
                users_service.log_usage,
                db, key=key, channel=channel, account_id=account["id"], model=plain,
                endpoint="openai", status=200,
                tokens_in=int(usage.get("prompt_tokens") or 0),
                tokens_out=int(usage.get("completion_tokens") or 0),
                ms=int((time.time() - started) * 1000),
                touch_key_id=int(key["id"]))
            return JSONResponse(payload, headers={"X-Hub-Channel": channel,
                                                  "X-Hub-Account": _header_value(account["label"])})
        status = int(getattr(last, "status", 502) or 502)
        message = getattr(last, "message", "没有可用账号（凭据都不可用）")
        return JSONResponse({"error": {"message": message, "type": _error_type(last)}},
                            status_code=status)

    last = None
    async for account, secret in _attempts_async(db, cipher, accounts):
        try:
            gen, first = await _open_stream_with_zhima_refresh(
                db, cipher, channel, account, secret, call, client=client
            )
        except lanes.LaneError as exc:
            last = exc
            await run_in_threadpool(
                users_service.log_usage, db, key=key, channel=channel,
                account_id=account["id"], model=plain, endpoint="openai",
                status=exc.status, ms=int((time.time() - started) * 1000), stream=True)
            await run_in_threadpool(_retire_account, db, account, exc)
            if _should_failover(exc):
                continue
            break
        except StopAsyncIteration:
            continue

        async def relay(account=account, gen=gen, first=first):
            usage_acc = {"prompt_tokens": 0, "completion_tokens": 0}
            status = 200
            try:
                _sniff_usage(first, usage_acc)
                yield first
                try:
                    async for block in gen:
                        _sniff_usage(block, usage_acc)
                        yield block
                except lanes.LaneError as exc:
                    status = exc.status
                    detail = {"error": {"message": exc.message, "type": "upstream_error"}}
                    yield ("data: " + json.dumps(detail) + "\n\n").encode()
            finally:
                # Shield cleanup/logging so a client disconnect still closes the
                # upstream response and records the request's usage.
                with anyio.CancelScope(shield=True):
                    await _close_stream(gen)
                    await run_in_threadpool(
                        users_service.log_usage,
                        db, key=key, channel=channel, account_id=account["id"], model=plain,
                        endpoint="openai", status=status,
                        tokens_in=usage_acc["prompt_tokens"],
                        tokens_out=usage_acc["completion_tokens"],
                        ms=int((time.time() - started) * 1000), stream=True,
                        touch_key_id=int(key["id"]))

        return _GatewayStreamingResponse(
            relay(), media_type="text/event-stream",
            headers={"X-Hub-Channel": channel,
                     "X-Hub-Account": _header_value(account["label"])})
    status = int(getattr(last, "status", 502) or 502)
    message = getattr(last, "message", "没有可用账号（凭据都不可用）")
    return JSONResponse({"error": {"message": message, "type": "upstream"}},
                        status_code=status)


@router.post("/v1/messages")
async def messages(request: Request, body: dict[str, Any]):
    key, err = await run_in_threadpool(_require_key, request)
    if err:
        return err
    db = get_db(request)
    openai_body = _anthropic_to_openai(body)
    model = str(openai_body.get("model") or "")
    stream = bool(openai_body.get("stream"))
    started = time.time()
    try:
        channel, plain, accounts = await run_in_threadpool(
            _resolve, request, key, model
        )
    except ApiError as exc:
        await run_in_threadpool(
            users_service.log_usage, db, key=key, channel="none", account_id=None, model=model,
            endpoint="anthropic", status=exc.status,
            ms=int((time.time() - started) * 1000), stream=stream)
        return JSONResponse({"type": "error", "error": {"type": exc.code, "message": exc.message}},
                            status_code=exc.status)
    call = dict(openai_body)
    call["model"] = plain
    cipher = get_cipher(request)
    client = lanes.get_async_client()
    if not stream:
        last: Any = None
        async for account, secret in _attempts_async(db, cipher, accounts):
            try:
                payload, usage = await _chat_with_zhima_refresh(
                    db, cipher, channel, account, secret, call, client=client
                )
            except lanes.LaneError as exc:
                last = exc
                await run_in_threadpool(
                    users_service.log_usage, db, key=key, channel=channel,
                    account_id=account["id"], model=plain, endpoint="anthropic",
                    status=exc.status, ms=int((time.time() - started) * 1000))
                await run_in_threadpool(_retire_account, db, account, exc)
                if _should_failover(exc):
                    continue
                break
            await run_in_threadpool(
                users_service.log_usage,
                db, key=key, channel=channel, account_id=account["id"], model=plain,
                endpoint="anthropic", status=200,
                tokens_in=int(usage.get("prompt_tokens") or 0),
                tokens_out=int(usage.get("completion_tokens") or 0),
                ms=int((time.time() - started) * 1000),
                touch_key_id=int(key["id"]))
            return JSONResponse(_openai_to_anthropic(payload, plain))
        status = int(getattr(last, "status", 502) or 502)
        message = getattr(last, "message", "没有可用账号（凭据都不可用）")
        return JSONResponse({"type": "error",
                             "error": {"type": _error_type(last), "message": message}},
                            status_code=status)

    # Anthropic streaming: relay OpenAI chunks inside Anthropic events.
    async def anthropic_events(chunks, usage_acc):
        yield ('event: message_start\ndata: ' + json.dumps({
            "type": "message_start",
            "message": {"id": "msg_" + uuid.uuid4().hex[:12], "type": "message",
                        "role": "assistant", "model": plain, "content": [],
                        "stop_reason": None,
                        "usage": {"input_tokens": 0, "output_tokens": 0}}},
            ensure_ascii=False) + "\n\n")
        block_index = -1
        current_kind: str | None = None
        current_tool: int | None = None
        stop_reason: str | None = None
        saw_tool = False

        def stop_current():
            nonlocal current_kind, current_tool
            if current_kind is None:
                return
            yield 'event: content_block_stop\ndata: ' + json.dumps(
                {"type": "content_block_stop", "index": block_index}) + "\n\n"
            current_kind = None
            current_tool = None

        async for piece in chunks:
            _sniff_usage(piece, usage_acc)
            for line in piece.decode("utf-8", "replace").splitlines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if not raw or raw == "[DONE]":
                    continue
                try:
                    ev = json.loads(raw)
                except Exception:  # noqa: BLE001
                    continue
                choice = (ev.get("choices") or [{}])[0]
                delta = choice.get("delta") or {}
                if delta.get("reasoning_content"):
                    if current_kind != "thinking":
                        for event in stop_current():
                            yield event
                        block_index += 1
                        current_kind = "thinking"
                        yield 'event: content_block_start\ndata: ' + json.dumps(
                            {"type": "content_block_start", "index": block_index,
                             "content_block": {"type": "thinking", "thinking": ""}}) + "\n\n"
                    yield 'event: content_block_delta\ndata: ' + json.dumps(
                        {"type": "content_block_delta", "index": block_index,
                         "delta": {"type": "thinking_delta",
                                   "thinking": delta["reasoning_content"]}},
                        ensure_ascii=False) + "\n\n"
                if delta.get("content"):
                    if current_kind != "text":
                        for event in stop_current():
                            yield event
                        block_index += 1
                        current_kind = "text"
                        yield 'event: content_block_start\ndata: ' + json.dumps(
                            {"type": "content_block_start", "index": block_index,
                             "content_block": {"type": "text", "text": ""}}) + "\n\n"
                    yield 'event: content_block_delta\ndata: ' + json.dumps(
                        {"type": "content_block_delta", "index": block_index,
                         "delta": {"type": "text_delta", "text": delta["content"]}},
                        ensure_ascii=False) + "\n\n"
                for call in delta.get("tool_calls") or []:
                    if not isinstance(call, dict):
                        continue
                    try:
                        tool_index = int(call.get("index")) if call.get("index") is not None else 0
                    except (TypeError, ValueError):
                        tool_index = 0
                    function = call.get("function") if isinstance(call.get("function"), dict) else {}
                    if current_kind != "tool" or current_tool != tool_index:
                        for event in stop_current():
                            yield event
                        block_index += 1
                        current_kind = "tool"
                        current_tool = tool_index
                        saw_tool = True
                        yield 'event: content_block_start\ndata: ' + json.dumps(
                            {"type": "content_block_start", "index": block_index,
                             "content_block": {
                                 "type": "tool_use",
                                 "id": str(call.get("id") or ("toolu_" + uuid.uuid4().hex[:12])),
                                 "name": str(function.get("name") or ""),
                                 "input": {},
                             }}) + "\n\n"
                    arguments = function.get("arguments")
                    if arguments is not None and str(arguments) != "":
                        yield 'event: content_block_delta\ndata: ' + json.dumps(
                            {"type": "content_block_delta", "index": block_index,
                             "delta": {"type": "input_json_delta",
                                       "partial_json": str(arguments)}},
                            ensure_ascii=False) + "\n\n"
                finish = choice.get("finish_reason")
                if finish:
                    if finish in {"tool_calls", "tool_use", "function_call"}:
                        stop_reason = "tool_use"
                    elif finish in {"length", "max_tokens"}:
                        stop_reason = "max_tokens"
                    elif finish == "stop":
                        stop_reason = "tool_use" if saw_tool else "end_turn"
                    elif finish == "content_filter":
                        stop_reason = "end_turn"
        for event in stop_current():
            yield event
        # Anthropic clients (Claude Code / Codex) decide whether to execute a
        # tool by inspecting stop_reason.  A few upstreams send finish_reason
        # "stop" together with tool_calls, so the presence of a tool_use block
        # is the final authority unless the output was truncated.
        if saw_tool and stop_reason != "max_tokens":
            stop_reason = "tool_use"
        if stop_reason is None:
            stop_reason = "tool_use" if saw_tool else "end_turn"
        yield ('event: message_delta\ndata: ' + json.dumps({
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"input_tokens": usage_acc["prompt_tokens"],
                      "output_tokens": usage_acc["completion_tokens"]}}) + "\n\n")
        yield 'event: message_stop\ndata: {"type":"message_stop"}\n\n'

    last: Any = None
    async for account, secret in _attempts_async(db, cipher, accounts):
        try:
            gen, first = await _open_stream_with_zhima_refresh(
                db, cipher, channel, account, secret, call, client=client
            )
        except lanes.LaneError as exc:
            last = exc
            await run_in_threadpool(
                users_service.log_usage, db, key=key, channel=channel,
                account_id=account["id"], model=plain, endpoint="anthropic",
                status=exc.status, ms=int((time.time() - started) * 1000), stream=True)
            await run_in_threadpool(_retire_account, db, account, exc)
            if _should_failover(exc):
                continue
            break
        except StopAsyncIteration:
            continue

        async def _chain(head: bytes, rest):
            try:
                yield head
                async for piece in rest:
                    yield piece
            finally:
                await _close_stream(rest)

        async def relay(account=account, gen=gen, first=first):
            usage_acc = {"prompt_tokens": 0, "completion_tokens": 0}
            status = 200
            try:
                async for event in anthropic_events(_chain(first, gen), usage_acc):
                    yield event
            except lanes.LaneError as exc:
                status = exc.status
                detail = {"error": {"message": exc.message, "type": "upstream_error"}}
                yield "event: error\ndata: " + json.dumps({"type": "error", **detail}) + "\n\n"
            finally:
                with anyio.CancelScope(shield=True):
                    await _close_stream(gen)
                    await run_in_threadpool(
                        users_service.log_usage,
                        db, key=key, channel=channel, account_id=account["id"], model=plain,
                        endpoint="anthropic", status=status,
                        tokens_in=usage_acc["prompt_tokens"],
                        tokens_out=usage_acc["completion_tokens"],
                        ms=int((time.time() - started) * 1000), stream=True,
                        touch_key_id=int(key["id"]))

        return _GatewayStreamingResponse(
            relay(), media_type="text/event-stream",
            headers={"X-Hub-Channel": channel,
                     "X-Hub-Account": _header_value(account["label"])})
    status = int(getattr(last, "status", 502) or 502)
    message = getattr(last, "message", "没有可用账号（凭据都不可用）")
    return JSONResponse({"type": "error",
                         "error": {"type": "upstream", "message": message}},
                        status_code=status)
