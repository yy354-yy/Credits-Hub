"""Gateway lanes: turn a Hub account credential into an OpenAI-shaped answer.

A lane is one upstream family. Each lane knows how to

* pick a usable account for a user (own account first, shared accounts second),
* read that account's credential through :mod:`services.credentials`,
* run a chat turn (streaming or not) and report quota.

Only real, live endpoints are wired here — the Hub is not a mock gateway.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
import uuid
from functools import partial
from typing import Any, AsyncIterator

import httpx
from anyio import to_thread

from ..db.connection import Database
from ..db import repositories as repo
from . import credentials
from . import workbuddy_sanitize
from . import zhima_lane
from .users import parse_account_ids

# channel -> Hub platform id
TRAE_FUNCTIONS = {"traecode": "solo_agent", "traework": "solo_work_lite"}
LANE_PLATFORM = {
    "workbuddy": "workbuddy_cn",
    "workbuddy_intl": "workbuddy_intl",
    "minimax": "minimax_cn",
    "zhima": "zhima_cn",
    **dict.fromkeys(TRAE_FUNCTIONS, "trae_cn"),
}
LANE_TITLE = {
    "traecode": "TRAE 代码版",
    "traework": "TRAE 工作版",
    # 通道名就是调用时要写的 model 前缀，不再加括号解释（界面清爽）。
    "workbuddy": "workbuddy",
    "workbuddy_intl": "WorkBuddy Intl",
    "minimax": "minimax",
    "zhima": "zhima",
}
LANE_MODELS = {
    **{channel: ["glm-5.3-flash"] for channel in TRAE_FUNCTIONS},
    # WorkBuddy 的真实模型 id = 客户端下拉里展示名的小写连字符形式；
    # 白名单里只放**实测 200** 的，改名/下架由上游自己报 11102。
    "workbuddy": [
        "auto",
        "hy4",
        "hy4-flash",
        "deepseek-v4.1-flash",
        "deepseek-v4-pro",
        "minimax-m4",
        "minimax-m4-highspeed",
        "minimax-m3.1-flash",
        "glm-5.4",
        "glm-5.3",
        "glm-5.3-flash",
        "glm-5.2",
        "kimi-k3.1-pro",
        "kimi-k3",
        "kimi-k2.8-preview",
        "space-bunny",
        "step-5",
        # 小米这个 id 不带 xiaomi- 前缀；带前缀上游会报 11102 模型不存在。
        "mimo-v2.6-pro",
    ],
    # WorkBuddy 国际版（www.workbuddy.ai）实测/目录里的模型 id。国际版没有
    # hy4-flash（会挂起超时），不能把 CN 的模型直接映射过来。免费实测 200 的
    # deepseek-v4.1-flash 放最前面作为默认/推荐；hy3 虽在 /v3/config 目录里，
    # 实测上游返回 11102 model service info not found，已移除。图/视频模型不列入。
    "workbuddy_intl": [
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
    ],
    "minimax": ["MiniMax-M3.1-Flash", "MiniMax-M3", "DeepSeek-Flash", "MiniMax-M4"],
    # 芝麻上游 2026-12-18 实测的完整清单（/copilot/providers/models/all）就这两个：
    # deepseek-v4.1-flash（supportsVision=0）、qwen4-35b-a3b（supportsVision=1）。
    # 旧的 qwen3.6-27b 已经下架，上游会回「模型不存在」，所以不要再写进白名单。
    "zhima": ["deepseek-v4.1-flash", "qwen4-35b-a3b"],
}
ALIASES = {"trae": "traecode", **{k: k for k in TRAE_FUNCTIONS},
           "wb": "workbuddy", "workbuddy": "workbuddy",
           "wbi": "workbuddy_intl", "workbuddy_intl": "workbuddy_intl",
           "mm": "minimax", "minimax": "minimax",
           "zm": "zhima", "zhima": "zhima"}

WB_BASE = "https://copilot.tencent.com"
WB_INTL_BASE = "https://www.workbuddy.ai"
WB_CHAT = "/v2/chat/completions"
WB_RESOURCE = "/v2/billing/meter/get-user-resource"
WB_DEFAULT_SYSTEM = "You are a helpful assistant."
MM_BASE = "https://agent.minimax.cn"
MM_CHAT = "/mavis/api/v1/llm/v1/messages"
MM_CREDIT = "/minimax-cloud/api/v1/credit/details"


class LaneError(Exception):
    def __init__(
        self,
        status: int,
        message: str,
        *,
        retryable: bool = False,
        code: str | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.message = message
        self.retryable = retryable
        self.code = code


def _merge_tool_calls(target: dict[int, dict[str, Any]], deltas: Any) -> None:
    """Accumulate OpenAI ``tool_calls`` deltas by their streamed index.

    Coding agents (Codex/Cursor/Cline) send tool definitions and expect the
    upstream ``tool_calls`` back.  Both the Anthropic and MiniMax wire adapters
    below must preserve them instead of silently dropping non-text output.
    """
    if not isinstance(deltas, list):
        return
    for position, delta in enumerate(deltas):
        if not isinstance(delta, dict):
            continue
        raw_index = delta.get("index")
        try:
            index = int(raw_index) if raw_index is not None else position
        except (TypeError, ValueError):
            index = position
        current = target.setdefault(
            index,
            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
        )
        if delta.get("id"):
            current["id"] = str(delta["id"])
        if delta.get("type"):
            current["type"] = str(delta["type"])
        function = delta.get("function")
        if not isinstance(function, dict):
            continue
        if function.get("name"):
            current["function"]["name"] += str(function["name"])
        if function.get("arguments") is not None:
            current["function"]["arguments"] += str(function["arguments"])


def _ordered_tool_calls(target: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    calls = [target[index] for index in sorted(target)]
    for call in calls:
        if not call.get("id"):
            call["id"] = "call_" + uuid.uuid4().hex[:12]
    return calls


def _openai_finish_reason(raw: Any, *, has_tools: bool = False) -> str:
    """Normalize Anthropic/OpenAI finish reasons to the OpenAI wire value."""
    value = str(raw or "")
    if value in {"tool_use", "tool_calls", "function_call"}:
        return "tool_calls"
    if value in {"max_tokens", "length"}:
        return "length"
    if value in {"content_filter", "refusal"}:
        return "content_filter"
    if has_tools and value in {"", "stop", "stop_sequence", "end_turn"}:
        # Some OpenAI-compatible upstreams forget to switch finish_reason to
        # tool_calls even though they emitted a tool call.  Clients rely on this
        # value to decide whether to run the tool.
        return "tool_calls"
    if value in {"stop", "stop_sequence", "end_turn"}:
        return "stop"
    if value:
        return value
    return "tool_calls" if has_tools else "stop"


def _tool_input(raw: Any) -> dict[str, Any]:
    """Anthropic ``input`` / OpenAI function arguments must become a JSON object."""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {"raw": raw}
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    return {}


# --------------------------------------------------------------------------- #
# account pool + credential resolution
# --------------------------------------------------------------------------- #
MAX_POOL_ATTEMPTS = 3


def pool_accounts(
    db: Database,
    user_id: int | None,
    channel: str,
    *,
    key: dict[str, Any] | None = None,
    account_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """可用账号池，按「用得最少、最久没用」排序：自己的账号优先，其次共享账号。

    2026-12-18：以前 ``pick_account`` 只取 ``updated_at DESC`` 的第一条，等于
    永远压在同一个账号上（多登录几个 workbuddy 账号也只用其中一个），那个账号
    过期/限流就整条通道挂掉。现在按 ``gateway_usage`` 的实际用量轮转，
    调用方还能顺着这个列表做故障切换。

    2026-12-24：Key 可配置消费账号池（``gateway_keys.account_ids``）。非空时
    只保留选中账号与上述可用规则的交集；空表示沿用全部可用账号。
    """
    platform_id = LANE_PLATFORM.get(channel)
    if not platform_id:
        return []
    selected = (
        parse_account_ids(account_ids)
        if account_ids is not None
        else parse_account_ids((key or {}).get("account_ids"))
    )
    # Admin-owned keys may consume any explicitly selected account. Normal
    # user keys always keep the original own-or-shared pool restriction.
    admin_selected = bool(selected) and str((key or {}).get("role") or "") == "admin"
    uid = user_id if user_id is not None else -1
    clauses = [
        "a.platform_id=?",
        "a.archived_at IS NULL",
        "a.enabled=1",
        "a.auth_status='VALID'",
    ]
    params: list[Any] = [platform_id]
    if not admin_selected:
        clauses.append("(a.owner_user_id=? OR a.owner_user_id IS NULL)")
        params.append(uid)
    if selected:
        clauses.append("a.id IN (" + ",".join("?" for _ in selected) + ")")
        params.extend(selected)
    params.append(uid)
    sql = (
        "SELECT a.*, "
        "(SELECT MAX(u.created_at) FROM gateway_usage u WHERE u.account_id=a.id) AS pool_last_used, "
        "(SELECT COUNT(*) FROM gateway_usage u WHERE u.account_id=a.id) AS pool_calls, "
        "(SELECT COALESCE(SUM(u.tokens_in + u.tokens_out), 0) FROM gateway_usage u "
        " WHERE u.account_id=a.id) AS pool_tokens "
        "FROM accounts a "
        "WHERE " + " AND ".join(clauses) + " "
        "ORDER BY CASE WHEN a.owner_user_id=? THEN 0 ELSE 1 END, "
        "COALESCE(pool_last_used, 0) ASC, pool_calls ASC, a.updated_at DESC, a.id ASC"
    )
    with db.read() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def pick_account(
    db: Database,
    user_id: int | None,
    channel: str,
    *,
    key: dict[str, Any] | None = None,
    account_ids: list[str] | None = None,
) -> dict[str, Any] | None:
    """池子里排在最前面的那个账号（保留旧签名，内部改成按用量轮转）。"""
    accounts = pool_accounts(db, user_id, channel, key=key, account_ids=account_ids)
    return accounts[0] if accounts else None


def account_secret(db: Database, cipher, account: dict[str, Any]) -> dict[str, Any]:
    """Return the lane credential as ``{"token","user_id","domain"}``."""
    with db.read() as conn:
        data = credentials.load_cli_auth(conn, cipher, account)
        if data is None:
            session = credentials.load_session(conn, cipher, account)
            if session:
                token = session.get("access_token") or session.get("token")
                data = {"access_token": token, "uid": session.get("uid"),
                        "domain": session.get("domain")} if token else None
    if not data or not data.get("access_token"):
        raise LaneError(401, "该账号没有可用凭证，请在 Hub 里重新登录")
    if account["platform_id"] == "trae_cn":
        return data
    default_domain = (
        "www.workbuddy.ai"
        if account.get("platform_id") == "workbuddy_intl"
        else "www.codebuddy.cn"
    )
    return {
        "token": data["access_token"],
        "user_id": data.get("uid") or "",
        "domain": data.get("domain") or default_domain,
        "refresh_token": data.get("refresh_token") or "",
        "expires_at": data.get("expires_at") or 0,
    }


def _load_zhima_record(db: Database, cipher, account: dict[str, Any]):
    with db.read() as conn:
        return credentials.load_cli_auth(conn, cipher, account)


def _save_zhima_tokens(db: Database, cipher, account: dict[str, Any],
                       fresh: dict[str, Any], actor: str) -> None:
    with db.write() as conn:
        credentials.save_cli_tokens(
            conn,
            cipher,
            account=account,
            access_token=fresh["access_token"],
            refresh_token=fresh.get("refresh_token"),
            expires_at=fresh.get("expires_at"),
            refresh_expires_at=None,
            actor=actor,
            profile={
                "uid": fresh.get("uid"),
                "nickname": fresh.get("nickname"),
                "domain": fresh.get("domain"),
            },
        )
        credentials.clear_probe(conn, account["id"])


def refresh_zhima_account(
    db: Database, cipher, account: dict[str, Any], *, actor: str = "gateway"
) -> dict[str, Any] | None:
    """Refresh one zhima_cn credential and persist the rotated tokens.

    Returns the fresh record on success, ``None`` when there is no usable
    refresh token / the upstream refuses the refresh. Tokens never leave this
    module toward responses or logs.
    """
    record = _load_zhima_record(db, cipher, account)
    if record is None:
        return None
    fresh = zhima_lane.refresh(record)
    if not fresh or not fresh.get("access_token"):
        return None
    _save_zhima_tokens(db, cipher, account, fresh, actor)
    return fresh


async def arefresh_zhima_account(
    db: Database,
    cipher,
    account: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
    actor: str = "gateway",
) -> dict[str, Any] | None:
    """Async refresh path used by gateway streams: shared AsyncClient + threadpool DB."""
    http = client or get_async_client()
    record = await to_thread.run_sync(_load_zhima_record, db, cipher, account)
    if record is None:
        return None
    fresh = await zhima_lane.arefresh(record, client=http)
    if not fresh or not fresh.get("access_token"):
        return None
    await to_thread.run_sync(
        partial(_save_zhima_tokens, db, cipher, account, fresh, actor)
    )
    return fresh


def lane_available(
    db: Database,
    user_id: int | None,
    *,
    own_details_only: bool = False,
    key: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Which lanes this user can actually call right now, plus the account pool.

    2026-12-18：``pool`` 列出该通道里能轮转的账号及各自的调用数/Token 数/最近
    使用时间 —— 「多个 workbuddy 账号是不是在轮流用」在页面上直接能看出来。
    """
    out: dict[str, Any] = {}
    for channel, platform_id in LANE_PLATFORM.items():
        pool = pool_accounts(db, user_id, channel, key=key)
        # Shared lanes remain callable without exposing the shared pool roster.
        available = bool(pool)
        if own_details_only:
            pool = [row for row in pool if user_id is not None and row["owner_user_id"] == user_id]
        out[channel] = {
            "available": available,
            "channel": channel,
            "title": LANE_TITLE.get(channel, channel),
            "platform_id": platform_id,
            "models": LANE_MODELS.get(channel, []),
            "accounts": len(pool),
            "balanced": len(pool) > 1,
            "pool": [
                {
                    "id": row["id"],
                    "label": row.get("label") or row["id"][:12],
                    "calls": int(row.get("pool_calls") or 0),
                    "tokens": int(row.get("pool_tokens") or 0),
                    "last_used": row.get("pool_last_used"),
                }
                for row in pool
            ],
        }
    return out


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #
# One shared AsyncClient for all /v1/* upstream forwarding. It is created and
# closed by the application lifespan; request handlers never construct a client.
_async_client: httpx.AsyncClient | None = None


def build_async_client(settings=None) -> httpx.AsyncClient:
    max_connections = max(1, int(getattr(settings, "gateway_max_connections", 100)))
    max_keepalive = max(
        0,
        min(
            int(getattr(settings, "gateway_max_keepalive_connections", 20)),
            max_connections,
        ),
    )
    return httpx.AsyncClient(
        timeout=httpx.Timeout(300.0, connect=20.0),
        limits=httpx.Limits(
            max_connections=max_connections,
            max_keepalive_connections=max_keepalive,
            # 首字延迟：保活连接 5 分钟内复用，聊天间隔小于 5 分钟不再付
            # TCP+TLS 握手成本（默认 30 秒会让绝大多数闲歇后的请求重握手）。
            keepalive_expiry=300.0,
        ),
        trust_env=False,
    )


async def init_async_client(settings) -> httpx.AsyncClient:
    """Create the lifespan-owned shared AsyncClient (once per app start)."""
    global _async_client
    if _async_client is not None:
        await close_async_client()
    _async_client = build_async_client(settings)
    return _async_client


async def close_async_client() -> None:
    global _async_client
    client, _async_client = _async_client, None
    if client is not None:
        await client.aclose()


def get_async_client() -> httpx.AsyncClient:
    global _async_client
    client = _async_client
    if client is None:
        # Normal startup creates the client in lifespan. This lazy fallback only
        # covers callers/tests that invoke the ASGI app without running lifespan;
        # it still creates one shared client once, never one per request.
        client = build_async_client()
        _async_client = client
    return client


def set_async_client(client: httpx.AsyncClient | None) -> None:
    """Test/helper hook: install a shared client without creating one per call."""
    global _async_client
    _async_client = client


def _client() -> httpx.Client:
    """Legacy sync client for unused quota helpers; chat/stream never call it."""
    return httpx.Client(timeout=httpx.Timeout(300.0, connect=20.0), trust_env=False)


def _wb_derived_id(uid: str, purpose: str) -> str:
    """Stable per-account id: sha256("wb2a:<purpose>:<uid>") first 18 bytes hex."""
    digest = hashlib.sha256(f"wb2a:{purpose}:{uid}".encode("utf-8")).hexdigest()
    return digest[:36]


def _wb_machine_id(uid: str) -> str:
    return _wb_derived_id(uid, "machine")


def _wb_session_id(uid: str) -> str:
    return _wb_derived_id(uid, "session")


def _wb_new_message_id() -> str:
    """32-hex id matching the official client's time-derived message id."""
    n = time.time_ns()
    raw = bytearray(16)
    for i in range(8):
        raw[i] = (n >> (i * 8)) & 0xFF
        raw[15 - i] = (n >> ((7 - i) * 8)) & 0xFF
    return raw.hex()


def _wb_headers(sec: dict[str, Any], *, channel: str = "workbuddy") -> dict[str, str]:
    uid = str(sec.get("user_id") or "")
    default_domain = (
        "www.workbuddy.ai" if channel == "workbuddy_intl" else "www.codebuddy.cn"
    )
    domain = str(sec.get("domain") or default_domain)
    if domain.strip().lower().endswith("workbuddy.ai"):
        origin = "https://www.workbuddy.ai"
        language = "en-US"
    else:
        origin = "https://www.codebuddy.cn"
        language = "zh-CN"
    message_id = _wb_new_message_id()
    conversation_id = _wb_new_message_id()
    while conversation_id == message_id:
        conversation_id = _wb_new_message_id()
    machine_id = _wb_machine_id(uid)
    session_id = _wb_session_id(uid)
    enterprise_id = str(sec.get("enterprise_id") or sec.get("enterpriseId") or "")
    headers = {
        "Authorization": f"Bearer {sec['token']}",
        "X-User-Id": uid,
        "X-Domain": domain,
        # WorkBuddy/CodeBuddy identifies the approved client channel through
        # these attribution headers; sending only the six basic headers can be
        # treated as an unapproved channel (HTTP 400 code=11128).
        "User-Agent": "CLI/2.63.2 CodeBuddy/2.63.2",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": language,
        "Content-Type": "application/json",
        "Origin": origin,
        "Referer": f"{origin}/",
        "X-Requested-With": "XMLHttpRequest",
        "X-CodeBuddy-Request": "1",
        "X-Agent-Purpose": "conversation",
        "X-IDE-Name": "WorkBuddy",
        "X-IDE-Type": "WorkBuddy",
        "X-IDE-Version": "5.5.4",
        "X-Product": "WorkBuddy",
        "X-Machine-ID": machine_id,
        "X-Session-ID": session_id,
        "X-Conversation-Request-ID": conversation_id,
        "X-Conversation-Message-ID": message_id,
        "X-Request-ID": message_id,
        "X-Root-Request-ID": conversation_id,
        "X-B3-TraceId": message_id,
        "X-B3-SpanId": message_id[:16],
        "X-B3-Sampled": "1",
    }
    if enterprise_id:
        headers["X-Enterprise-Id"] = enterprise_id
    else:
        headers["X-No-Enterprise-Id"] = "1"
    return headers


def _wb_billing_headers(sec: dict[str, Any]) -> dict[str, str]:
    """Minimal billing headers (reference BillingHeaders, no chat attribution)."""
    uid = str(sec.get("user_id") or "")
    domain = str(sec.get("domain") or "")
    enterprise_id = str(sec.get("enterprise_id") or sec.get("enterpriseId") or "")
    headers = {
        "Authorization": f"Bearer {sec['token']}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    if uid:
        headers["X-User-Id"] = uid
    if enterprise_id:
        headers["X-Enterprise-Id"] = enterprise_id
        headers["X-Tenant-Id"] = enterprise_id
    if domain:
        headers["X-Domain"] = domain
    return headers


def _mm_headers(sec: dict[str, Any]) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {sec['token']}",
        "anthropic-version": "2023-06-01",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _wb_error_detail(text: str) -> str:
    """Extract the actionable WorkBuddy error text without the 200-char cap."""
    raw = (text or "").strip()
    try:
        doc = json.loads(raw)
    except ValueError:
        return raw
    if not isinstance(doc, dict):
        return raw
    parts: list[str] = []
    msg = doc.get("msg") or doc.get("message")
    if isinstance(msg, str) and msg:
        parts.append(msg)
    display = doc.get("displayMsg")
    if isinstance(display, dict):
        for value in display.values():
            if isinstance(value, str) and value and value not in parts:
                parts.append(value)
    elif isinstance(display, str) and display and display not in parts:
        parts.append(display)
    request_id = doc.get("requestId")
    if isinstance(request_id, str) and request_id:
        parts.append(f"requestId={request_id}")
    return "；".join(parts) if parts else raw


def _wb_diag_text(report: dict[str, Any] | None) -> str:
    data = report if isinstance(report, dict) else {}
    rules = ",".join(data.get("rules") or []) or "none"
    scopes = ",".join(data.get("scopes") or []) or "none"
    hits = int(data.get("hits") or 0)
    return f"rules={rules};scopes={scopes};hits={hits}"


def _classify(
    name: str,
    status: int,
    text: str,
    *,
    diagnostics: dict[str, Any] | None = None,
) -> LaneError:
    if name == "WorkBuddy" and "11128" in (text or ""):
        detail = _wb_error_detail(text)
        message = (
            "WorkBuddy 内容/渠道审查拒绝（11128）：请求内容触发了上游内容/渠道审查，"
            "不是账号或模型不可用；请去除客户端身份指纹或错误码文本后重试。"
            f"上游原文：{detail}"
        )
        if diagnostics:
            before = _wb_diag_text(diagnostics.get("before"))
            after = _wb_diag_text(diagnostics.get("after"))
            message += f"（诊断：before[{before}]; after[{after}]）"
        return LaneError(status, message, code="WORKBUDDY_CONTENT_BLOCKED")
    snippet = (text or "")[:200]
    if status == 401:
        return LaneError(401, f"{name} 凭证失效：{snippet}")
    if status == 402:
        return LaneError(402, f"{name} 额度不足：{snippet}")
    if status == 429:
        return LaneError(429, f"{name} 限流：{snippet}")
    if status >= 500:
        return LaneError(status, f"{name} 上游异常：{snippet}", retryable=True)
    return LaneError(status, f"{name} 拒绝请求：{snippet}")


# --------------------------------------------------------------------------- #
# WorkBuddy
# --------------------------------------------------------------------------- #
def _wb_payload(body: dict[str, Any], *, require_system: bool = False) -> dict[str, Any]:
    messages = workbuddy_sanitize.normalize_messages(body.get("messages") or [])
    if require_system and isinstance(messages, list):
        first_role = (
            messages[0].get("role")
            if messages and isinstance(messages[0], dict)
            else None
        )
        if first_role != "system":
            # WorkBuddy Intl rejects any request whose first message is not a
            # system prompt (HTTP 400 code=11128 "first message is not system
            # prompt").  Reuse the sanitized copy and prepend a default system
            # turn; normalize_messages has already turned a leading developer
            # message into system, so this never duplicates one.
            messages.insert(0, {"role": "system", "content": WB_DEFAULT_SYSTEM})
    out = {
        "model": body.get("model") or "auto",
        # WorkBuddy's filter rejects exact client fingerprints (Claude Code /
        # Codex / DeepSeek Harness templates, bare 11128, billing-header keys)
        # and the OpenAI ``developer`` role with code 11128.  Clean only the
        # outbound copy; other lanes keep their payload untouched.
        "messages": messages,
        "stream": True,  # 上游只支持流式
        "max_tokens": int(body.get("max_tokens") or body.get("max_completion_tokens") or 4096),
    }
    if body.get("temperature") is not None:
        out["temperature"] = body["temperature"]
    # Coding agents cannot inspect the workspace without these fields.  The
    # WorkBuddy endpoint is OpenAI-compatible, so pass the tool contract through
    # unchanged (tools/functions + the matching messages/role="tool" history).
    for name in (
        "tools",
        "tool_choice",
        "parallel_tool_calls",
        "functions",
        "function_call",
        "response_format",
        "top_p",
        "stop",
        "seed",
        "presence_penalty",
        "frequency_penalty",
        "user",
    ):
        if name in body and body[name] is not None:
            out[name] = body[name]
    workbuddy_sanitize.normalize_tool_choice(out)
    if body.get("stream_options") is not None:
        out["stream_options"] = body["stream_options"]
    else:
        # The official CLI sends this; without it upstream may omit the final
        # usage frame when streaming (prompt/completion token counts stay 0).
        out["stream_options"] = {"include_usage": True}
    # Deep-copy and run every string/field in the outbound payload through the
    # sanitizer: tools/functions schemas, response_format, user/stop/metadata,
    # message names and structured tool arguments can all be scanned upstream.
    return workbuddy_sanitize.sanitize_value(out)


def _wb_base(channel: str) -> str:
    return WB_INTL_BASE if channel == "workbuddy_intl" else WB_BASE


def _wb_quota_unit(channel: str) -> str:
    return "workbuddy_intl_credits" if channel == "workbuddy_intl" else "workbuddy_credits"


async def wb_stream(
    sec: dict[str, Any],
    body: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
    channel: str = "workbuddy",
) -> AsyncIterator[bytes]:
    """上游只支持流式；连接/读取中断重试一次（已经吐出内容后不再重试，避免重复增量）。"""
    http = client or get_async_client()
    sent = False
    payload = _wb_payload(body, require_system=channel == "workbuddy_intl")
    for attempt in (0, 1):
        try:
            async with http.stream(
                "POST",
                _wb_base(channel) + WB_CHAT,
                headers=_wb_headers(sec, channel=channel),
                json=payload,
            ) as resp:
                if resp.status_code != 200:
                    text = (await resp.aread()).decode("utf-8", "replace")
                    diagnostics = None
                    if "11128" in text:
                        diagnostics = {
                            "before": workbuddy_sanitize.fingerprint_report(body),
                            "after": workbuddy_sanitize.fingerprint_report(payload),
                        }
                    raise _classify(
                        "WorkBuddy", resp.status_code, text, diagnostics=diagnostics
                    )
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    sent = True
                    yield (line + "\n\n").encode()
                return
        except LaneError:
            raise
        except httpx.HTTPError as exc:
            if sent or attempt == 1:
                raise LaneError(
                    502, f"WorkBuddy 连接中断（已重试 1 次）：{exc!r}", retryable=True
                ) from exc
            await asyncio.sleep(0.8)


async def wb_chat(
    sec: dict[str, Any],
    body: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
    channel: str = "workbuddy",
) -> tuple[dict[str, Any], dict[str, int]]:
    text, think, usage, model = [], [], {}, body.get("model") or "auto"
    tool_calls: dict[int, dict[str, Any]] = {}
    finish_reason = None
    stream_kwargs: dict[str, Any] = {"client": client}
    if channel != "workbuddy":
        stream_kwargs["channel"] = channel
    async for piece in wb_stream(sec, body, **stream_kwargs):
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
            model = ev.get("model") or model
            if isinstance(ev.get("usage"), dict) and ev["usage"]:
                usage = ev["usage"]
            for choice in ev.get("choices") or []:
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]
                delta = choice.get("delta") or choice.get("message") or {}
                if delta.get("content"):
                    text.append(delta["content"])
                if delta.get("reasoning_content"):
                    think.append(delta["reasoning_content"])
                _merge_tool_calls(tool_calls, delta.get("tool_calls"))
    calls = _ordered_tool_calls(tool_calls)
    message: dict[str, Any] = {"role": "assistant", "content": "".join(text) or (None if calls else "")}
    if think:
        message["reasoning_content"] = "".join(think)
    if calls:
        message["tool_calls"] = calls
    tokens = {
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
    }
    return {
        "id": "chatcmpl-" + uuid.uuid4().hex[:12],
        "object": "chat.completion",
        "model": model,
        "choices": [{
            "index": 0,
            "message": message,
            "finish_reason": _openai_finish_reason(finish_reason, has_tools=bool(calls)),
        }],
        "usage": {**tokens, "total_tokens": tokens["prompt_tokens"] + tokens["completion_tokens"]},
    }, tokens


def wb_quota(sec: dict[str, Any], *, channel: str = "workbuddy") -> dict[str, Any]:
    try:
        with _client() as client:
            resp = client.post(
                _wb_base(channel) + WB_RESOURCE,
                headers=_wb_billing_headers(sec),
                json={},
            )
        if resp.status_code != 200:
            return {}
        doc = resp.json()
    except Exception:  # noqa: BLE001
        return {}
    data = ((doc.get("data") or {}).get("Response") or {}).get("Data") or {}
    accs = data.get("Accounts") or []
    remaining = sum(float(a.get("CapacityRemain") or 0) for a in accs)
    total = sum(float(a.get("CapacitySize") or 0) for a in accs)
    return {
        "remaining": round(remaining, 2),
        "total": round(total, 2),
        "unit": _wb_quota_unit(channel),
    }


# --------------------------------------------------------------------------- #
# MiniMax (Anthropic wire -> OpenAI shape)
# --------------------------------------------------------------------------- #
def _image_url_to_anthropic(part: dict[str, Any]) -> dict[str, Any] | None:
    """OpenAI 的 image_url → Anthropic 的 image block（MiniMax 走 Anthropic 线）。"""
    raw = part.get("image_url")
    url = raw.get("url") if isinstance(raw, dict) else raw
    if not isinstance(url, str) or not url:
        return None
    if url.startswith("data:"):
        header, _, data = url.partition(",")
        media = header[len("data:"):].split(";")[0] or "image/png"
        if not data:
            return None
        return {"type": "image", "source": {"type": "base64", "media_type": media, "data": data}}
    return {"type": "image", "source": {"type": "url", "url": url}}


def _mm_content_blocks(content: Any) -> list[dict[str, Any]]:
    """OpenAI content parts -> Anthropic content blocks (keeps images + tools)."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    if content is None:
        return []
    if not isinstance(content, list):
        return [{"type": "text", "text": json.dumps(content, ensure_ascii=False)}]
    blocks: list[dict[str, Any]] = []
    for part in content:
        if isinstance(part, str):
            blocks.append({"type": "text", "text": part})
            continue
        if not isinstance(part, dict):
            continue
        kind = part.get("type")
        if kind == "text":
            blocks.append({"type": "text", "text": str(part.get("text") or "")})
        elif kind == "image_url":
            image = _image_url_to_anthropic(part)
            if image:
                blocks.append(image)
        elif kind in {"image", "tool_use", "tool_result"}:
            blocks.append(part)
    return blocks


def _mm_content(content: Any) -> Any:
    """多模态内容按 Anthropic 的 block 结构送过去；纯文本仍然发字符串。"""
    if isinstance(content, str) or content is None:
        return content or ""
    if not isinstance(content, list):
        return json.dumps(content, ensure_ascii=False)
    blocks = _mm_content_blocks(content)
    if any(block["type"] != "text" for block in blocks):
        return blocks
    return "\n".join(str(block.get("text") or "") for block in blocks)


def _mm_tools(body: dict[str, Any]) -> list[dict[str, Any]]:
    """Accept OpenAI ``tools`` (or already-Anthropic tools) for the MiniMax wire."""
    raw_tools = body.get("tools")
    if not isinstance(raw_tools, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw_tools:
        if not isinstance(item, dict):
            continue
        function = item.get("function") if item.get("type") == "function" else None
        if isinstance(function, dict) and function.get("name"):
            out.append({
                "name": str(function["name"]),
                "description": str(function.get("description") or ""),
                "input_schema": function.get("parameters") or {"type": "object", "properties": {}},
            })
        elif item.get("name") and item.get("input_schema"):
            out.append({
                "name": str(item["name"]),
                "description": str(item.get("description") or ""),
                "input_schema": item["input_schema"],
            })
    return out


def _mm_tool_choice(choice: Any) -> dict[str, Any] | None:
    if isinstance(choice, str):
        return {"auto": {"type": "auto"}, "required": {"type": "any"},
                "any": {"type": "any"}}.get(choice)
    if not isinstance(choice, dict):
        return None
    kind = choice.get("type")
    if kind in {"auto", "any"}:
        return {"type": kind}
    if kind == "tool" and choice.get("name"):
        return {"type": "tool", "name": str(choice["name"])}
    if kind == "function":
        function = choice.get("function") or {}
        if isinstance(function, dict) and function.get("name"):
            return {"type": "tool", "name": str(function["name"])}
    return None


def _mm_payload(body: dict[str, Any]) -> dict[str, Any]:
    system, messages = [], []
    raw_choice = body.get("tool_choice")
    tools_disabled = isinstance(raw_choice, str) and raw_choice == "none"
    for msg in body.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role", "user")
        if role == "system":
            content = _mm_content(msg.get("content"))
            text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            system.append(text)
            continue
        if role == "tool":
            blocks = _mm_content_blocks(msg.get("content"))
            result_content: Any = "\n".join(str(block.get("text") or "") for block in blocks)
            if any(block["type"] != "text" for block in blocks):
                result_content = blocks
            tool_result: dict[str, Any] = {
                "type": "tool_result",
                "tool_use_id": str(msg.get("tool_call_id") or ""),
                "content": result_content,
            }
            if msg.get("is_error"):
                tool_result["is_error"] = True
            messages.append({"role": "user", "content": [tool_result]})
            continue
        if role == "assistant":
            blocks = _mm_content_blocks(msg.get("content"))
            for call in msg.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                function = call.get("function") if isinstance(call.get("function"), dict) else {}
                blocks.append({
                    "type": "tool_use",
                    "id": str(call.get("id") or ("call_" + uuid.uuid4().hex[:12])),
                    "name": str(function.get("name") or ""),
                    "input": _tool_input(function.get("arguments")),
                })
            if not blocks:
                messages.append({"role": "assistant", "content": ""})
            elif all(block["type"] == "text" for block in blocks):
                messages.append({
                    "role": "assistant",
                    "content": "\n".join(str(block.get("text") or "") for block in blocks),
                })
            else:
                messages.append({"role": "assistant", "content": blocks})
            continue
        messages.append({"role": "user", "content": _mm_content(msg.get("content"))})
    out: dict[str, Any] = {
        "model": body.get("model") or "MiniMax-M3.1-Flash",
        "messages": messages,
        "max_tokens": int(body.get("max_tokens") or body.get("max_completion_tokens") or 4096),
    }
    if system:
        out["system"] = "\n\n".join(system)
    if body.get("temperature") is not None:
        out["temperature"] = body["temperature"]
    tools = [] if tools_disabled else _mm_tools(body)
    if tools:
        out["tools"] = tools
        tool_choice = _mm_tool_choice(raw_choice)
        if tool_choice:
            out["tool_choice"] = tool_choice
    return out


async def mm_stream(
    sec: dict[str, Any],
    body: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
) -> AsyncIterator[bytes]:
    payload = _mm_payload(body)
    payload["stream"] = True
    cid = "chatcmpl-" + uuid.uuid4().hex[:12]
    model = payload["model"]
    http = client or get_async_client()

    def chunk(delta: dict[str, Any], finish: str | None = None,
              usage: dict[str, int] | None = None) -> bytes:
        obj = {"id": cid, "object": "chat.completion.chunk", "model": model,
               "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
        if usage:
            obj["usage"] = usage
        return ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode()

    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    finish_reason: str | None = None
    tool_indexes: dict[int, int] = {}
    next_tool_index = 0
    saw_tool_calls = False
    async with http.stream("POST", MM_BASE + MM_CHAT, headers=_mm_headers(sec),
                           json=payload) as resp:
        if resp.status_code != 200:
            text = (await resp.aread()).decode("utf-8", "replace")
            raise _classify("MiniMax", resp.status_code, text)
        yield chunk({"role": "assistant", "content": ""})
        async for line in resp.aiter_lines():
            if not line or not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw or raw == "[DONE]":
                continue
            try:
                ev = json.loads(raw)
            except Exception:  # noqa: BLE001
                continue
            etype = ev.get("type")
            if etype == "message_start":
                u = (ev.get("message") or {}).get("usage") or {}
                usage["prompt_tokens"] = int(u.get("input_tokens") or 0)
            elif etype == "content_block_start":
                block = ev.get("content_block") or {}
                if block.get("type") == "tool_use":
                    try:
                        block_index = int(ev.get("index", 0) or 0)
                    except (TypeError, ValueError):
                        block_index = 0
                    tool_index = next_tool_index
                    next_tool_index += 1
                    tool_indexes[block_index] = tool_index
                    saw_tool_calls = True
                    yield chunk({"tool_calls": [{
                        "index": tool_index,
                        "id": str(block.get("id") or ("call_" + uuid.uuid4().hex[:12])),
                        "type": "function",
                        "function": {"name": str(block.get("name") or ""), "arguments": ""},
                    }]})
                    initial = block.get("input")
                    if isinstance(initial, dict) and initial:
                        yield chunk({"tool_calls": [{
                            "index": tool_index,
                            "function": {"arguments": json.dumps(initial, ensure_ascii=False)},
                        }]})
            elif etype == "content_block_delta":
                delta = ev.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    yield chunk({"content": delta["text"]})
                elif delta.get("type") == "thinking_delta" and delta.get("thinking"):
                    yield chunk({"reasoning_content": delta["thinking"]})
                elif delta.get("type") == "input_json_delta" and delta.get("partial_json"):
                    try:
                        block_index = int(ev.get("index", 0) or 0)
                    except (TypeError, ValueError):
                        block_index = 0
                    tool_index = tool_indexes.get(block_index)
                    if tool_index is not None:
                        yield chunk({"tool_calls": [{
                            "index": tool_index,
                            "function": {"arguments": str(delta["partial_json"])},
                        }]})
            elif etype == "message_delta":
                u = ev.get("usage") or {}
                if u.get("output_tokens") is not None:
                    usage["completion_tokens"] = int(u.get("output_tokens") or 0)
                usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
                raw_stop = (ev.get("delta") or {}).get("stop_reason")
                if raw_stop:
                    finish_reason = _openai_finish_reason(raw_stop, has_tools=saw_tool_calls)
                elif saw_tool_calls:
                    finish_reason = "tool_calls"
            elif etype == "message_stop":
                yield chunk({}, finish_reason or _openai_finish_reason(
                    None, has_tools=saw_tool_calls
                ), usage)
    yield b"data: [DONE]\n\n"


async def mm_chat(
    sec: dict[str, Any],
    body: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
) -> tuple[dict[str, Any], dict[str, int]]:
    text, think, model = [], [], body.get("model") or "MiniMax-M3.1-Flash"
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    tool_calls: dict[int, dict[str, Any]] = {}
    finish_reason = None
    async for piece in mm_stream(sec, body, client=client):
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
            if ev.get("model"):
                model = ev["model"]
            if isinstance(ev.get("usage"), dict) and ev["usage"]:
                for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    if ev["usage"].get(key) is not None:
                        usage[key] = int(ev["usage"][key] or 0)
            for choice in ev.get("choices") or []:
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]
                delta = choice.get("delta") or choice.get("message") or {}
                if delta.get("content"):
                    text.append(delta["content"])
                if delta.get("reasoning_content"):
                    think.append(delta["reasoning_content"])
                _merge_tool_calls(tool_calls, delta.get("tool_calls"))
    calls = _ordered_tool_calls(tool_calls)
    message: dict[str, Any] = {
        "role": "assistant",
        "content": "".join(text) or (None if calls else ""),
    }
    if think:
        message["reasoning_content"] = "".join(think)
    if calls:
        message["tool_calls"] = calls
    return {
        "id": "chatcmpl-" + uuid.uuid4().hex[:12],
        "object": "chat.completion",
        "model": model,
        "choices": [{
            "index": 0,
            "message": message,
            "finish_reason": _openai_finish_reason(finish_reason, has_tools=bool(calls)),
        }],
        "usage": usage,
    }, usage


def mm_quota(sec: dict[str, Any]) -> dict[str, Any]:
    try:
        with _client() as client:
            resp = client.get(MM_BASE + MM_CREDIT, headers=_mm_headers(sec))
        if resp.status_code != 200:
            return {}
        doc = resp.json()
    except Exception:  # noqa: BLE001
        return {}
    details = doc.get("details") or []
    remaining = sum(float(d.get("remaining_amount") or 0) for d in details)
    granted = sum(float(d.get("granted_amount") or 0) for d in details)
    return {"remaining": round(remaining, 2), "total": round(granted, 2), "unit": "minimax_points"}


# --------------------------------------------------------------------------- #
# 芝麻通道（短信登录的第三方上游，见 services/zhima_lane.py）
# --------------------------------------------------------------------------- #
async def zm_stream(
    sec: dict[str, Any],
    body: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
) -> AsyncIterator[bytes]:
    http = client or get_async_client()
    try:
        async for piece in zhima_lane.astream(sec["token"], body, client=http):
            yield piece
    except zhima_lane.ZhimaError as exc:
        raise LaneError(exc.status, exc.message) from exc


async def zm_chat(
    sec: dict[str, Any],
    body: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
) -> tuple[dict[str, Any], dict[str, int]]:
    http = client or get_async_client()
    try:
        return await zhima_lane.achat(sec["token"], body, client=http)
    except zhima_lane.ZhimaError as exc:
        raise LaneError(exc.status, exc.message) from exc


def zm_quota(sec: dict[str, Any]) -> dict[str, Any]:
    """芝麻没有公开的余额接口：读不到就返回空，界面显示「未知」而不是 0。"""
    try:
        names = zhima_lane.models(sec["token"])
    except Exception:  # noqa: BLE001
        return {}
    return {"models": names} if names else {}


async def _guard_iter(channel: str, gen: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """把传输层异常收敛成 502：不让 httpx 的断连冒成 500「服务内部错误」。"""
    try:
        async for piece in gen:
            yield piece
    except LaneError:
        raise
    except httpx.HTTPError as exc:
        raise LaneError(502, f"{LANE_TITLE.get(channel, channel)} 连接中断：{exc!r}",
                        retryable=True) from exc
    finally:
        aclose = getattr(gen, "aclose", None)
        if aclose is not None:
            try:
                await aclose()
            except BaseException:
                pass


# --------------------------------------------------------------------------- #
# public lane surface
# --------------------------------------------------------------------------- #
async def chat(
    channel: str,
    sec: dict[str, Any],
    body: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
) -> tuple[dict[str, Any], dict[str, int]]:
    http = client or get_async_client()
    try:
        if channel in TRAE_FUNCTIONS:
            from . import trae_lane
            return await trae_lane.chat(channel, sec, body, client=http)
        if channel in ("workbuddy", "workbuddy_intl"):
            return await wb_chat(sec, body, client=http, channel=channel)
        if channel == "minimax":
            return await mm_chat(sec, body, client=http)
        if channel == "zhima":
            return await zm_chat(sec, body, client=http)
    except LaneError:
        raise
    except httpx.HTTPError as exc:
        raise LaneError(502, f"{LANE_TITLE.get(channel, channel)} 连接中断：{exc!r}",
                        retryable=True) from exc
    raise LaneError(503, f"通道 {channel} 还没有接入转发实现")


def stream(
    channel: str,
    sec: dict[str, Any],
    body: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
) -> AsyncIterator[bytes]:
    http = client or get_async_client()
    if channel in TRAE_FUNCTIONS:
        from . import trae_lane
        return _guard_iter(channel, trae_lane.stream(channel, sec, body, client=http))
    if channel in ("workbuddy", "workbuddy_intl"):
        return _guard_iter(channel, wb_stream(sec, body, client=http, channel=channel))
    if channel == "minimax":
        return _guard_iter(channel, mm_stream(sec, body, client=http))
    if channel == "zhima":
        return zm_stream(sec, body, client=http)
    raise LaneError(503, f"通道 {channel} 还没有接入转发实现")


def quota(channel: str, sec: dict[str, Any]) -> dict[str, Any]:
    if channel in ("workbuddy", "workbuddy_intl"):
        return wb_quota(sec, channel=channel)
    if channel == "minimax":
        return mm_quota(sec)
    if channel == "zhima":
        return zm_quota(sec)
    return {}


def route(
    model: str,
    key: dict[str, Any] | None,
    *,
    candidate_channels: list[str] | None = None,
) -> tuple[str | None, str]:
    """``wb/auto`` -> ("workbuddy", "auto"); plain model -> the key's default lane.

    ``candidate_channels`` (optional) narrows/orders the lanes considered for a
    plain model name — used when the Key selects specific accounts so a bare
    model picks a lane that actually has one of those accounts.
    """
    head, _, tail = (model or "").partition("/")
    lane = ALIASES.get(head.lower())
    if lane:
        return lane, tail or (LANE_MODELS.get(lane) or [""])[0]
    allowed = [c.strip() for c in str((key or {}).get("channels") or "").split(",") if c.strip()]
    preferred: list[str] = []
    if candidate_channels is not None:
        preferred = [
            name for name in candidate_channels
            if name in LANE_PLATFORM and (not allowed or name in allowed)
        ]
    order = preferred or allowed or list(LANE_PLATFORM)
    for name in order:
        if model in LANE_MODELS.get(name, []):
            return name, model
    fallback = preferred or allowed
    if fallback:
        name = fallback[0]
        return name, model or (LANE_MODELS.get(name) or [""])[0]
    return None, model


def models_for(key: dict[str, Any] | None, available: dict[str, Any]) -> list[dict[str, Any]]:
    allowed = [c.strip() for c in str((key or {}).get("channels") or "").split(",") if c.strip()]
    out = []
    for channel, info in available.items():
        if allowed and channel not in allowed:
            continue
        if not info.get("accounts"):
            continue
        for model in info["models"]:
            out.append({"id": f"{channel}/{model}", "object": "model", "owned_by": channel})
    return out


_ = repo  # kept for future audit hooks in lane failures
