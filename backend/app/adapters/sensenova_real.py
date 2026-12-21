"""商汤日日新（``sensenova``）适配器：AK/SK 或 API Key 登录态 + 只读探测。

证据（2026-12-18 无凭据实测，401 而非 404 = 路由存在）：

* ``POST https://api.sensenova.cn/v1/llm/chat-completions`` → ``401 {"error":{"code":16,"message":"Forbidden"}}``
* ``GET  https://api.sensenova.cn/v1/llm/models`` → 同上
* ``POST https://api.sensenova.cn/compatible-mode/v1/chat/completions`` → 同上

能真做的：

* ``IMPORT`` —— 粘 JSON ``{"ak":"…","sk":"…"}``（官方 JWT 方案：HS256，``iss=ak``，
  ``exp=now+1800``）或 ``{"api_key":"…"}``（兼容模式直接 Bearer）；
* ``VALIDATE`` —— ``GET /v1/llm/models``，200 有效、401/403 失效。

余额与签到：商汤没有公开的余额/签到 HTTP 契约，``claim``/``balance`` 一律抛可读的
``UnsupportedOperation``，`supports_balance()` 返回 ``False``——不编接口、不摆假按钮。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json

import httpx

from ..core.clock import now_ts
from ..core.errors import UnsupportedOperation
from .livebase import (
    AuthRejected,
    Probe,
    as_text,
    classify,
    client,
    json_of,
)

PLATFORM_ID = "sensenova"
BALANCE_UNIT = "sensenova_points"
BASE = "https://api.sensenova.cn"
MODELS_PATH = "/v1/llm/models"
LABEL = "商汤"
JWT_TTL_SECONDS = 1800


class UpstreamError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _jwt(ak: str, sk: str, now: int | None = None) -> str:
    """官方文档的 AK/SK 方案：HS256，iss=ak，exp=now+1800。"""
    moment = now if now is not None else now_ts()
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"iss": ak, "exp": moment + JWT_TTL_SECONDS, "nbf": moment - 5}
    signing_input = ".".join(
        _b64url(json.dumps(part, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        for part in (header, payload)
    )
    signature = hmac.new(sk.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256).digest()
    return f"{signing_input}.{_b64url(signature)}"


def _fingerprint(secret: str) -> str:
    return "sensenova-" + hashlib.sha256(secret.encode("utf-8")).hexdigest()[:20]


def parse_import(raw: str) -> dict:
    """接受 ``{"ak","sk"}``、``{"api_key"}``，或 ``AK:SK`` 这种单行写法。"""
    text = (raw or "").strip()
    if not text:
        raise ValueError("请粘贴商汤日日新的 AK/SK 或 API Key")
    record: dict = {}
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError) as exc:
            raise ValueError("这不是有效的商汤登录态 JSON，请重新粘贴") from exc
        if not isinstance(parsed, dict):
            raise ValueError("这不是有效的商汤登录态 JSON，请重新粘贴")
        record = parsed
    source = record if record else {}
    ak = as_text(source, "ak", "AK", "access_key", "accessKey")
    sk = as_text(source, "sk", "SK", "secret_key", "secretKey")
    api_key = as_text(source, "api_key", "apiKey", "token", "key")
    if not api_key and ":" in text and not record:
        left, _, right = text.partition(":")
        if left.strip() and right.strip():
            ak, sk = left.strip(), right.strip()
    if not record and ":" not in text and not text.startswith("{") and text.isascii() and len(text) >= 16 and not any(c.isspace() for c in text):
        api_key = text
    if not api_key and not (ak and sk):
        raise ValueError("需要 api_key，或成对的 ak 与 sk")
    uid = as_text(source, "uid", "user_id", "userId") or _fingerprint(api_key or f"{ak}:{sk}")
    return {
        "access_token": api_key or "",
        "ak": ak or "",
        "sk": sk or "",
        "uid": uid,
        "nickname": as_text(source, "nickname", "name", "user_name"),
        "kind": "AK_SK" if (ak and sk and not api_key) else "API_KEY",
        "region": "CN",
        "expires_at": None,
    }


def _authorization(auth: dict) -> str | None:
    token = auth.get("access_token")
    if isinstance(token, str) and token:
        return f"Bearer {token}"
    ak = auth.get("ak")
    sk = auth.get("sk")
    if isinstance(ak, str) and ak and isinstance(sk, str) and sk:
        return f"Bearer {_jwt(ak, sk)}"
    return None


def probe(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    now: int | None = None,
) -> Probe:
    if platform_id != PLATFORM_ID:
        raise UnsupportedOperation("该平台暂无商汤探测实现")
    authorization = _authorization(auth)
    if authorization is None:
        return Probe("AUTH_REQUIRED", safe_reason="缺少商汤 AK/SK 或 API Key")
    try:
        with client(transport) as http:
            response = http.get(
                f"{BASE}{MODELS_PATH}",
                headers={
                    "Accept": "application/json",
                    "Authorization": authorization,
                    "User-Agent": "AICreditsHub",
                },
            )
    except httpx.HTTPError:
        return Probe("RETRY_WAIT", 0, "商汤接口网络不可用", retry_after=30)
    if response.status_code in (401, 403):
        return Probe("AUTH_REQUIRED", response.status_code, "商汤 AK/SK 或 API Key 无效")
    if response.status_code != 200:
        outcome, reason = classify(response.status_code, label=LABEL)
        return Probe(outcome, response.status_code, reason, retry_after=30 if outcome == "RETRY_WAIT" else 0)
    body = json_of(response) or {}
    models = body.get("data") if isinstance(body.get("data"), list) else []
    return Probe("SUCCESS", 200, active=True, claimed_today=None,
                 safe_reason=f"凭据有效；可用模型 {len(models)} 个" if models else None)


def claim(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    now: int | None = None,
):
    raise UnsupportedOperation("商汤日日新没有签到/领取接口")


def balance(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
):
    raise UnsupportedOperation("商汤日日新未公开余额接口")


def supports_balance() -> bool:
    return False


def refresh(platform_id: str, auth: dict, transport: httpx.BaseTransport | None = None):
    """AK/SK 不过期；API Key 失效只能人工重换。"""
    return None
