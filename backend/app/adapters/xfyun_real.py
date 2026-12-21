"""讯飞星火（``xfyun``）适配器：API 口令登录态 + 只读探测 + 余额读取。

证据（2026-12-18 用无凭据请求实测，均为 401 而非 404，说明路由存在）：

* ``GET  https://spark-api-open.xf-yun.com/v1/models``
  → ``401 {"message":"HMAC signature cannot be verified: apikey not found"}``
* ``POST https://spark-api-open.xf-yun.com/v1/chat/completions`` → 同上
* ``GET  https://spark-api-open.xf-yun.com/v1/user/balance`` → 同上

因此这里只做三件能真做的事：

* ``IMPORT`` —— 粘贴星火「API 口令」（控制台里的 ``APIPassword``，OpenAI 兼容协议
  直接 ``Authorization: Bearer <APIPassword>``）；也可以粘 JSON ``{"api_password": …}``；
* ``VALIDATE`` —— ``GET /v1/models``，200 视为口令有效、401/403 视为失效；
* ``BALANCE_READ`` —— ``GET /v1/user/balance``。**字段名没有真实账号验证过**，所以解析
  走保守策略：认识几个常见键名，认不出来就回 ``NEEDS_HUMAN`` + 可读原因，
  ``completeness`` 固定 ``PARTIAL``，绝不编一个数字出来。

星火没有签到/领取接口，所以 ``claim`` 直接抛可读的 ``UnsupportedOperation``。
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal

import httpx

from ..core.clock import now_ts
from ..core.errors import UnsupportedOperation
from .livebase import (
    AuthRejected,
    BalanceRead,
    Probe,
    as_int,
    as_text,
    classify,
    client,
    credit_text,
    json_of,
    retry_after_of,
)

PLATFORM_ID = "xfyun"
BALANCE_UNIT = "xfyun_points"
BASE = "https://spark-api-open.xf-yun.com"
MODELS_PATH = "/v1/models"
CHAT_PATH = "/v1/chat/completions"
BALANCE_PATH = "/v1/user/balance"
LABEL = "讯飞"

# 余额字段的候选键（真实响应未验证，先保守覆盖常见命名）。
_REMAIN_KEYS = (
    "remaining",
    "remaining_amount",
    "surplus",
    "left",
    "balance",
    "remain",
    "available",
    "free_amount",
    "rest",
)


class UpstreamError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _headers(token: str, *, json_body: bool = False) -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "AICreditsHub",
    }
    if json_body:
        headers["Content-Type"] = "application/json"
    return headers


def _fingerprint(secret: str) -> str:
    """口令本身绝不入库标识；用它的哈希作为稳定 uid（同一口令登录不会重复建档）。"""
    return "xfyun-" + hashlib.sha256(secret.encode("utf-8")).hexdigest()[:20]


def _apipassword(source: dict) -> str:
    """从 JSON 里取 APIPassword。

    官方 HTTP 文档（``/doc/spark/HTTP调用文档.html`` §3.2）写的是「控制台 → 对应版本
    页面 → HTTP 服务接口认证信息里的 APIPassword，直接 ``Authorization: Bearer``」。
    控制台很多页面只露 APIKey / APISecret（那是 WebSocket 的 HMAC 那一套），所以这里
    两种都给：直接给整串口令，或者给成对的 APIKey + APISecret，由我们按官方格式用
    **英文冒号**拼成 ``APIKey:APISecret``。
    """
    direct = as_text(
        source,
        "api_password",
        "apipassword",
        "apiPassword",
        "APIPassword",
        "password",
        "token",
    )
    if direct and direct.strip():
        return direct.strip()
    key = as_text(source, "api_key", "apiKey", "APIKey", "key")
    secret = as_text(source, "api_secret", "apiSecret", "APISecret", "secret")
    if key and secret:
        return f"{key.strip()}:{secret.strip()}"
    if key and key.strip():
        return key.strip()
    return ""


def parse_import(raw: str) -> dict:
    """接受纯口令文本，或 ``{"api_password": …}`` / ``{"api_key","api_secret"}`` JSON。"""
    text = (raw or "").strip()
    if not text:
        raise ValueError("请粘贴讯飞星火控制台的 API 口令（APIPassword）")
    record: dict = {}
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError) as exc:
            raise ValueError("这不是有效的讯飞登录态 JSON，请重新粘贴") from exc
        if not isinstance(parsed, dict):
            raise ValueError("这不是有效的讯飞登录态 JSON，请重新粘贴")
        record = parsed
        text = _apipassword(record)
        if not text:
            raise ValueError(
                "JSON 里没有找到 api_password，或成对的 api_key 与 api_secret，请重新粘贴"
            )
    uid = as_text(record, "uid", "user_id", "userId") or _fingerprint(text)
    return {
        "access_token": text,
        "uid": uid,
        "nickname": as_text(record, "nickname", "name", "user_name"),
        "app_id": as_text(record, "app_id", "appId", "APPID") or "",
        "kind": "API_KEY",
        "region": "CN",
        "expires_at": None,
    }


def _models(token: str, transport: httpx.BaseTransport | None) -> dict:
    try:
        with client(transport) as http:
            response = http.get(f"{BASE}{MODELS_PATH}", headers=_headers(token))
    except httpx.HTTPError as exc:
        raise UpstreamError(0, "讯飞接口网络不可用") from exc
    if response.status_code in (401, 403):
        raise AuthRejected()
    if response.status_code == 429:
        raise UpstreamError(429, "讯飞接口请求过于频繁")
    if response.status_code >= 500:
        raise UpstreamError(response.status_code, "讯飞接口暂时不可用")
    if response.status_code != 200:
        raise UpstreamError(response.status_code, "讯飞接口返回异常")
    return json_of(response) or {}


def probe(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    now: int | None = None,
) -> Probe:
    if platform_id != PLATFORM_ID:
        raise UnsupportedOperation("该平台暂无讯飞探测实现")
    token = auth.get("access_token")
    if not isinstance(token, str) or not token:
        return Probe("AUTH_REQUIRED", safe_reason="缺少讯飞 API 口令")
    try:
        body = _models(token, transport)
    except AuthRejected:
        return Probe("AUTH_REQUIRED", 401, "讯飞 API 口令无效或已失效，请重新粘贴")
    except UpstreamError as exc:
        if exc.status == 0:
            return Probe("RETRY_WAIT", 0, exc.message, retry_after=30)
        outcome, reason = classify(exc.status, label=LABEL)
        return Probe(outcome, exc.status, reason, retry_after=30 if outcome == "RETRY_WAIT" else 0)
    models = body.get("data") if isinstance(body.get("data"), list) else []
    first = ""
    if models and isinstance(models[0], dict):
        first = as_text(models[0], "id", "name") or ""
    return Probe(
        "SUCCESS",
        200,
        active=True,
        claimed_today=None,
        safe_reason=f"口令有效；可用模型 {len(models)} 个" if models else None,
        total_credits=first or None,
    )


def _walk_remaining(node: object, depth: int = 0) -> Decimal | None:
    if depth > 4:
        return None
    if isinstance(node, dict):
        for key in _REMAIN_KEYS:
            value = node.get(key)
            text = credit_text(value)
            if text is not None:
                try:
                    return Decimal(text)
                except Exception:  # noqa: BLE001 - 不是数字就继续找
                    continue
        for value in node.values():
            found = _walk_remaining(value, depth + 1)
            if found is not None:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _walk_remaining(item, depth + 1)
            if found is not None:
                return found
    return None


def balance(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
) -> BalanceRead:
    if platform_id != PLATFORM_ID:
        raise UnsupportedOperation("该平台暂无讯飞余额实现")
    token = auth.get("access_token")
    if not isinstance(token, str) or not token:
        return BalanceRead("AUTH_REQUIRED", BALANCE_UNIT, safe_reason="缺少讯飞 API 口令")
    try:
        with client(transport) as http:
            response = http.get(f"{BASE}{BALANCE_PATH}", headers=_headers(token))
    except httpx.HTTPError:
        return BalanceRead(
            "RETRY_WAIT", BALANCE_UNIT, safe_reason="讯飞接口网络不可用", retry_after=30
        )
    if response.status_code in (401, 403):
        return BalanceRead(
            "AUTH_REQUIRED", BALANCE_UNIT, response.status_code, "讯飞 API 口令无效或已失效"
        )
    if response.status_code == 429:
        return BalanceRead(
            "RETRY_WAIT",
            BALANCE_UNIT,
            response.status_code,
            "讯飞余额接口请求过于频繁",
            retry_after=retry_after_of(response) or 30,
        )
    if response.status_code >= 500:
        return BalanceRead(
            "RETRY_WAIT",
            BALANCE_UNIT,
            response.status_code,
            "讯飞余额接口暂时不可用",
            retry_after=30,
        )
    if response.status_code != 200:
        outcome, reason = classify(response.status_code, label=LABEL)
        return BalanceRead(outcome, BALANCE_UNIT, response.status_code, reason)
    body = json_of(response) or {}
    remaining = _walk_remaining(body)
    if remaining is None:
        return BalanceRead(
            "NEEDS_HUMAN",
            BALANCE_UNIT,
            200,
            "讯飞余额接口返回了未知字段，暂不展示数字（避免误报）",
            completeness="PARTIAL",
            observed_at=now_ts(),
        )
    total = None
    raw_total = body.get("total") if isinstance(body, dict) else None
    text_total = credit_text(raw_total)
    if text_total is not None:
        try:
            total = Decimal(text_total)
        except Exception:  # noqa: BLE001
            total = None
    return BalanceRead(
        "SUCCESS",
        BALANCE_UNIT,
        200,
        remaining=remaining,
        total=total,
        completeness="PARTIAL",
        observed_at=now_ts(),
    )


def supports_balance() -> bool:
    # 余额端点实测存在（401 = 路由在、需要口令），但字段没经过真实账号验证，
    # 所以对外只给 PARTIAL；解析不出来时回 NEEDS_HUMAN，不给假数字。
    return True


def claim(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    now: int | None = None,
):
    raise UnsupportedOperation("讯飞星火没有签到/领取接口")


def refresh(platform_id: str, auth: dict, transport: httpx.BaseTransport | None = None):
    """API 口令不轮换；失效只能人工重新粘贴。"""
    return None
