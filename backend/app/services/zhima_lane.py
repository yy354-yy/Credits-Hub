"""芝麻（zhima.taiji.com.cn）上游通道 —— 把原 zhima_gateway.py 的核心能力搬进 Hub。

保留的行为：

* 手机号 + 短信验证码登录（``/system/login/sms/code`` → ``/system/login``）；
* access/refresh token 刷新（401/403 时自动续一次并落新版本凭据）；
* 模型别名解析（displayName ↔ 内部 id，60 秒缓存）；
* 上游 "HTTP 200 包错误体" 识别、断连重试一次；
* OpenAI 形态的流式与非流式输出。

去掉的行为（Hub 已经承担）：本地 sk- 密钥池、XOR 落盘、SQLite 统计、独立 HTTP 服务、
多用户鉴权页。这里只依赖 Hub 的 account 凭据与网关路由。
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib.util
import json
import os
import random
import re
import threading
import time
import uuid
from typing import Any, AsyncIterator, Iterator

import httpx

from . import zhima_http

BASE = "https://zhima.taiji.com.cn/agent"
HOST = "zhima.taiji.com.cn"
PLATFORM_ID = "zhima_cn"
APPCODE = "hetu"
# 官网客户端伪装：真浏览器走 HTTP/2（上游 ALPN 实测支持 h2），
# 压缩声明带 br/zstd（httpx 装了对应解码库才声明，避免解不开）。
_HTTP2 = importlib.util.find_spec("h2") is not None
_ENC_PARTS = ["gzip", "deflate"]
if importlib.util.find_spec("brotli") or importlib.util.find_spec("brotlicffi"):
    _ENC_PARTS.append("br")
if importlib.util.find_spec("zstandard"):
    _ENC_PARTS.append("zstd")
ACCEPT_ENCODING = ", ".join(_ENC_PARTS)
# 每账号固定指纹：真实世界里 N 个用户 = N 台不同电脑，全部同指纹会被
# 「设备聚类」识别成养号农场。sec-ch-ua 必须和 UA 大版本严格配套，
# 同步请求的 TLS impersonate 目标也用它（curl_cffi），保证 JA3 一致。
_FINGERPRINTS = (
    {
        "impersonate": "chrome131",
        "ua": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "sec_ch_ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
    },
    {
        "impersonate": "chrome124",
        "ua": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "sec_ch_ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
    },
    {
        "impersonate": "chrome120",
        "ua": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "sec_ch_ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
    },
)
UA = _FINGERPRINTS[0]["ua"]
CHAT_ENDPOINTS = ["/copilot/v1/chat/completions"]
MODELS_ENDPOINTS = ["/copilot/providers/models/all", "/models?modelType=llm"]
REFRESH_ENDPOINTS = ["/system/login/token/refresh", "/exchange/token"]
# 登录只做短信验证码；模板名沿用芝麻前端
SMS_TEMPLATE_LOGIN = "smsLogin"

_ALIAS_LOCK = threading.Lock()
_ALIAS: dict[str, Any] = {"map": {}, "ts": 0.0}
_ALIAS_TTL = 600.0
_ALIAS_REFRESHING: set[int] = set()


class ZhimaError(Exception):
    """上游拒绝或不可用；``status`` 直接回给调用方。"""

    def __init__(self, status: int, message: str, *, kind: str = "upstream"):
        super().__init__(message)
        self.status = status
        self.message = message
        self.kind = kind


def _proxy_pool() -> list[str]:
    """解析 ``HUB_ZHIMA_PROXY``：支持逗号/空白分隔的多个代理，构成出口池。"""
    raw = (os.environ.get("HUB_ZHIMA_PROXY") or "").strip()
    if not raw:
        return []
    return [p.strip() for p in re.split(r"[,\s]+", raw) if p.strip()]


def _proxy() -> str | None:
    """异步转发用的主代理（池子里第一个）；未配置返回 None。

    背景：上游风控会按出口 IP 拦截（2026-12-24 起，云服务器 IP TLS 能握手但
    HTTP 请求被静默断开）。配能通芝麻的代理即可穿透；不配置时行为与原来
    完全一致。支持 ``http://`` / ``https://``；socks 需要 extra 依赖
    ``httpx[socks]``。
    """
    pool = _proxy_pool()
    return pool[0] if pool else None


def _pick_proxy() -> str | None:
    """同步调用（发码/登录/Token 校验/续期）每次取一个出口：多代理轮换。"""
    pool = _proxy_pool()
    if not pool:
        return None
    if len(pool) == 1:
        return pool[0]
    global _PROXY_CURSOR
    with _PROXY_LOCK:
        proxy = pool[_PROXY_CURSOR % len(pool)]
        _PROXY_CURSOR += 1
    return proxy


_PROXY_LOCK = threading.Lock()
_PROXY_CURSOR = 0
_PROXY_ACLIENT: httpx.AsyncClient | None = None


def _entry_client(client: httpx.AsyncClient | None = None) -> httpx.AsyncClient:
    """异步入口统一走这里：配置了代理就忽略共享连接池，改用代理专用客户端。"""
    global _PROXY_ACLIENT
    proxy = _proxy()
    if not proxy:
        if client is None:
            raise ValueError("zhima async call requires client= when no proxy configured")
        return client
    if _PROXY_ACLIENT is None or _PROXY_ACLIENT.is_closed:
        _PROXY_ACLIENT = httpx.AsyncClient(
            timeout=httpx.Timeout(120.0, connect=20.0),
            proxy=proxy,
            trust_env=False,
            http2=_HTTP2,
        )
    return _PROXY_ACLIENT


def _fingerprint(key: str | None) -> dict[str, str]:
    """按账号稳定哈希取一套浏览器指纹（同账号永远同指纹，异账号散开）。"""
    if not key:
        return _FINGERPRINTS[0]
    digest = int(hashlib.sha256(str(key).encode("utf-8")).hexdigest(), 16)
    return _FINGERPRINTS[digest % len(_FINGERPRINTS)]


def _account_key(record: dict[str, Any] | None) -> str | None:
    if not record:
        return None
    return str(record.get("uid") or record.get("refresh_token") or "") or None


# --------------------------------------------------------------------------- #
# Cookie 会话完整性：真浏览器调 API 前必然先打开过页面（拿到 WAF/会话
# cookie）。这里定期以「页面导航」姿态访问官网，把 cookie 收进共享罐，
# 之后所有请求（同步 curl_cffi / 异步 httpx）统一带上。
# --------------------------------------------------------------------------- #
_COOKIE_LOCK = threading.Lock()
_COOKIES: dict[str, str] = {}
_COOKIES_AT = 0.0
_COOKIE_FAIL_AT = 0.0
_COOKIE_TTL = 40 * 60
_AIO_COOKIE_LOCK = asyncio.Lock()


def _warm_enabled() -> bool:
    return os.environ.get("HUB_ZHIMA_WARMUP", "1") != "0"


def _cookie_header() -> str | None:
    with _COOKIE_LOCK:
        if not _COOKIES:
            return None
        return "; ".join(f"{key}={value}" for key, value in sorted(_COOKIES.items()))


def _warm_cookies_once() -> dict[str, str]:
    nav = _headers(
        {
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;q=0.9,"
                "image/avif,image/webp,image/apng,*/*;q=0.8,"
                "application/signed-exchange;v=b3;q=0.7"
            ),
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
        }
    )
    # 页面导航不带旧 API 会话头。
    nav.pop("Cookie", None)
    nav.pop("Referer", None)
    with _client(20.0) as client:
        response = client.get(_url("/copilot/index.html"), headers=nav, timeout=20.0)
    pairs = zhima_http.cookie_pairs(response)
    if not pairs:
        # 兜底：直接从 Set-Cookie 头解析（上游偶尔不发到 jar 里）。
        for chunk in (response.headers.get("set-cookie") or "").split(","):
            if "=" in chunk:
                name, _, value = chunk.strip().partition("=")
                name = name.split(";")[0].strip()
                if name and not name.startswith(("expires", "path", "domain")):
                    pairs[name] = value.split(";")[0].strip()
    return pairs


def _ensure_cookies() -> None:
    """同步预热：失效/未热时访问一次官网页面；失败 10 分钟内不重试。"""
    global _COOKIES, _COOKIES_AT, _COOKIE_FAIL_AT
    if not _warm_enabled():
        return
    now = time.time()
    with _COOKIE_LOCK:
        if _COOKIES and now - _COOKIES_AT < _COOKIE_TTL:
            return
        if now - _COOKIE_FAIL_AT < 600:
            return
        _COOKIE_FAIL_AT = now
    try:
        jar = _warm_cookies_once()
    except Exception:  # noqa: BLE001 - 预热是 best-effort，绝不阻塞业务
        return
    if jar:
        with _COOKIE_LOCK:
            _COOKIES = jar
            _COOKIES_AT = time.time()
            _COOKIE_FAIL_AT = 0.0


async def _ensure_cookies_async() -> None:
    global _COOKIES, _COOKIES_AT, _COOKIE_FAIL_AT
    if not _warm_enabled():
        return
    now = time.time()
    async with _AIO_COOKIE_LOCK:
        with _COOKIE_LOCK:
            fresh = _COOKIES and now - _COOKIES_AT < _COOKIE_TTL
            failed_recently = now - _COOKIE_FAIL_AT < 600
        if fresh or failed_recently:
            return
        with _COOKIE_LOCK:
            _COOKIE_FAIL_AT = time.time()
        try:
            jar = await asyncio.to_thread(_warm_cookies_once)
        except Exception:  # noqa: BLE001
            return
        if jar:
            with _COOKIE_LOCK:
                _COOKIES = jar
                _COOKIES_AT = time.time()
                _COOKIE_FAIL_AT = 0.0


# --------------------------------------------------------------------------- #
# 行为去规律化：同一账号的聊天请求强制最小间隔 + 随机抖动，避免多账号
# 同毫秒齐射同一接口（机器人特征）。
# --------------------------------------------------------------------------- #
_CHAT_GATE_LOCK = threading.Lock()
_CHAT_LAST: dict[str, float] = {}
CHAT_MIN_GAP_SECONDS = 0.4


def _gate_wait(token: str) -> float:
    with _CHAT_GATE_LOCK:
        last = _CHAT_LAST.get(token, 0.0)
        now = time.monotonic()
        wait = last + CHAT_MIN_GAP_SECONDS - now
        _CHAT_LAST[token] = max(now, last + CHAT_MIN_GAP_SECONDS)
        if len(_CHAT_LAST) > 512:
            _CHAT_LAST.clear()
    return max(0.0, wait)


def _chat_gate_sync(token: str) -> None:
    wait = _gate_wait(token)
    if wait > 0:
        time.sleep(wait + random.uniform(0.0, 0.15))


async def _chat_gate_async(token: str) -> None:
    wait = _gate_wait(token)
    if wait > 0:
        await asyncio.sleep(wait + random.uniform(0.0, 0.15))


def _waf_hit(text: str) -> bool:
    """上游 WAF 挑战页特征（华为云 acw 系列 / 通用验证码页）。"""
    snippet = (text or "")[:4000].lower()
    if "acw_sc__v2" in snippet:
        return True
    return "<html" in snippet and "captcha" in snippet


def _waf_error() -> ZhimaError:
    return ZhimaError(503, "芝麻上游弹出防护验证（WAF），已暂停，稍后自动重试", kind="transient")


def _client(
    timeout: float = 120.0,
    transport: httpx.BaseTransport | None = None,
    *,
    key: str | None = None,
):
    """测试注入 MockTransport 时保持原语义；生产优先 curl_cffi（Chrome TLS 指纹）。"""
    if transport is not None:
        return httpx.Client(
            timeout=httpx.Timeout(timeout, connect=20.0),
            transport=transport,
            trust_env=False,
        )
    if zhima_http.CURL:
        return zhima_http.CffiClient(
            timeout=timeout,
            proxy=_pick_proxy(),
            impersonate=_fingerprint(key)["impersonate"],
        )
    return httpx.Client(
        timeout=httpx.Timeout(timeout, connect=20.0),
        trust_env=False,
        proxy=_pick_proxy(),
        http2=_HTTP2,
    )


def _headers(
    extra: dict[str, str] | None = None, fp: dict[str, str] | None = None
) -> dict[str, str]:
    """对齐芝麻官网浏览器客户端的请求头（含每账号指纹 + 会话 cookie）。

    官网前端（_hetu bundle）是标准 axios 页面：Accept 默认
    ``application/json, text/plain, */*``，自定义头只有 ``appcode: hetu``，
    其余 UA / sec-ch-ua / Sec-Fetch / Accept-Language / gzip 都是浏览器自动带
    的。UA 与 sec-ch-ua 由 ``fp`` 决定并保证版本配套；同步请求的 TLS
    impersonate 目标与 ``fp`` 同源（JA3 与 UA 一致）。
    """
    fp = fp or _FINGERPRINTS[0]
    headers = {
        "User-Agent": fp["ua"],
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": ACCEPT_ENCODING,
        "sec-ch-ua": fp["sec_ch_ua"],
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
        "appcode": APPCODE,
        "Origin": "https://zhima.taiji.com.cn",
        "Referer": BASE + "/copilot/index.html",
    }
    cookie = _cookie_header()
    if cookie:
        headers["Cookie"] = cookie
    if extra:
        headers.update(extra)
    return headers


def _auth(token: str) -> dict[str, str]:
    value = (token or "").strip()
    if value.lower().startswith("bearer "):
        value = value[7:]
    return {"Authorization": "Bearer " + value}


def _url(path: str) -> str:
    return BASE + path


# --------------------------------------------------------------------------- #
# 登录
# --------------------------------------------------------------------------- #
def send_sms(phone: str) -> str | None:
    """发登录验证码；返回 captchaId（上游给就带回去，没给返回 None）。"""
    phone = (phone or "").strip()
    if not re.fullmatch(r"1\d{10}", phone):
        raise ZhimaError(400, "手机号格式不对，需要 11 位中国大陆号码", kind="input")
    _ensure_cookies()
    with _client(30.0, key=phone) as client:
        try:
            response = client.get(
                _url("/system/login/sms/code"),
                params={"templateCode": SMS_TEMPLATE_LOGIN, "cellphone": phone},
                headers=_headers(
                    {"Referer": BASE + "/account/index.html"}, _fingerprint(phone)
                ),
            )
        except httpx.HTTPError as exc:
            raise ZhimaError(502, f"发送验证码失败：{exc!r}") from exc
    text = response.text or ""
    if _waf_hit(text):
        raise _waf_error()
    if response.status_code != 200:
        raise ZhimaError(response.status_code, f"上游拒绝发送验证码（HTTP {response.status_code}）")
    # 芝麻上游把业务失败包在 HTTP 200 里（status=error / code!=200），
    # 以前只按 HTTP 状态码判断，会把「云通信流控」等真实错误当成发送成功，
    # 前端随后显示「服务不可用」。这里把上游 message 原样透出。
    body: Any = None
    try:
        body = json.loads(text)
    except ValueError:
        pass
    if isinstance(body, dict):
        upstream_code = body.get("code")
        status_text = str(body.get("status") or "").lower()
        # 芝麻不同接口的成功码并不统一：短信接口常见 code=0，
        # 旧网关/部分环境也会返回 code=200；只有明确 error 状态或
        # 明确的非成功业务码才算失败，不能把 code=0 的成功响应误判为不可用。
        success_codes = {None, 0, "0", 200, "200"}
        if status_text in {"error", "fail", "failed"} or (
            upstream_code not in success_codes and upstream_code is not None
        ):
            message = str(body.get("message") or body.get("msg") or "").strip()
            raise ZhimaError(502, f"芝麻上游发送验证码失败：{message or text[:160]}")
    match = re.search(r'"(?:captchaId|codeId|smsId|verifyId|uuid|bizId)"\s*:\s*"([^"]+)"', text)
    return match.group(1) if match else None


def _find_tokens(obj: Any) -> tuple[str | None, str | None]:
    """在任意 JSON 里找出 access / refresh token。"""
    access: str | None = None
    refresh: str | None = None

    def walk(node: Any) -> None:
        nonlocal access, refresh
        if isinstance(node, dict):
            for key, value in node.items():
                lower = str(key).lower()
                if isinstance(value, str) and len(value) > 10 and (
                    "token" in lower or "authorization" in lower
                ):
                    if "refresh" in lower:
                        refresh = refresh or value
                    elif access is None:
                        access = value
                elif isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(obj)
    return access, refresh


def _jwt_exp(token: str) -> int | None:
    parts = token.split(".")
    if len(parts) < 2:
        return None
    payload = parts[1]
    try:
        import base64

        raw = payload + "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")))
    except Exception:  # noqa: BLE001
        return None
    exp = data.get("exp") if isinstance(data, dict) else None
    if isinstance(exp, (int, float)):
        epoch = int(exp)
        return epoch // 1000 if epoch > 10_000_000_000 else epoch
    return None


def login(phone: str, code: str, captcha_id: str | None = None) -> dict[str, Any]:
    """短信验证码登录；返回凭据记录（可直接交给 ``credentials.store_cli_auth``）。"""
    payload = {
        "loginName": phone,
        "password": "",
        "code": code,
        "codeId": captcha_id or "",
        "loginType": 2,
        "appcode": APPCODE,
    }
    _ensure_cookies()
    with _client(60.0, key=phone) as client:
        try:
            response = client.post(
                _url("/system/login"),
                json=payload,
                headers=_headers(
                    {"Referer": BASE + "/account/index.html"}, _fingerprint(phone)
                ),
            )
        except httpx.HTTPError as exc:
            raise ZhimaError(502, f"登录请求失败：{exc!r}") from exc
    text = response.text or ""
    if response.status_code != 200:
        raise ZhimaError(
            response.status_code,
            f"登录失败（HTTP {response.status_code}）：{text[:200]}",
            kind="auth",
        )
    try:
        body = json.loads(text)
    except ValueError as exc:
        if _waf_hit(text):
            raise _waf_error() from exc
        raise ZhimaError(502, "登录响应不是 JSON，上游可能改了协议", kind="protocol") from exc
    if isinstance(body, dict):
        upstream_code = body.get("code")
        status_text = str(body.get("status") or "").lower()
        success_codes = {None, 0, "0", 200, "200"}
        if status_text in {"error", "fail", "failed"} or (
            upstream_code not in success_codes and upstream_code is not None
        ):
            message = str(body.get("message") or body.get("msg") or "").strip()
            raise ZhimaError(401, f"登录被拒绝：{message or text[:160]}", kind="auth")
    access, refresh = _find_tokens(body)
    if not access:
        message = body.get("message") if isinstance(body, dict) else None
        raise ZhimaError(401, f"登录被拒绝：{message or text[:160]}", kind="auth")
    return {
        "access_token": access,
        "refresh_token": refresh,
        "uid": phone,
        "nickname": phone,
        "domain": HOST,
        "kind": "SMS",
        "expires_at": _jwt_exp(access),
    }


def _refresh_auth_error(message: str) -> bool:
    """HTTP 200 业务错误里，哪些措辞明确说明 refreshToken 已失效。"""
    text = (message or "").lower()
    return any(
        key in text
        for key in (
            "token",
            "登录",
            "过期",
            "失效",
            "无效",
            "不存在",
            "未授权",
            "凭证",
            "会话",
            "expired",
            "invalid",
            "unauthorized",
            "relogin",
            "re-login",
        )
    )


def refresh(
    record: dict[str, Any], *, transport: httpx.BaseTransport | None = None
) -> dict[str, Any] | None:
    """用 refresh_token 续期；成功返回新凭据。

    明确被上游拒绝（401/403 或业务错误说明 refreshToken 失效）时返回 None；
    连接中断、超时、5xx/429、响应缺字段等暂时性故障抛出 ``ZhimaError``
    (``kind="transient"``)，调用方应保留原凭据并退避重试，不能把账号置为过期。
    """
    token = str(record.get("refresh_token") or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:]
    if not token:
        return None
    transient: str | None = None
    if transport is None:
        _ensure_cookies()
    with _client(45.0, transport, key=_account_key(record)) as client:
        for endpoint in REFRESH_ENDPOINTS:
            try:
                response = client.post(
                    _url(endpoint),
                    json={"refreshToken": token},
                    headers=_headers(
                        {"Referer": BASE + "/account/index.html"},
                        _fingerprint(_account_key(record)),
                    ),
                )
            except httpx.HTTPError as exc:
                transient = f"芝麻续期连接中断（{type(exc).__name__}），稍后自动重试"
                continue
            if response.status_code != 200:
                if response.status_code == 429 or response.status_code >= 500:
                    transient = (
                        f"芝麻续期接口暂时不可用（HTTP {response.status_code}），稍后自动重试"
                    )
                elif response.status_code == 404:
                    transient = "芝麻续期接口路径异常（HTTP 404），稍后自动重试"
                # 400/401/403：上游明确拒绝这次刷新，尝试下一个候选端点。
                continue
            try:
                body = response.json()
            except ValueError:
                if _waf_hit(response.text):
                    transient = "芝麻上游弹出防护验证（WAF），稍后自动重试"
                    continue
                transient = "芝麻续期响应格式异常，稍后自动重试"
                continue
            if isinstance(body, dict):
                upstream_code = body.get("code")
                status_text = str(body.get("status") or "").lower()
                success_codes = {None, 0, "0", 200, "200"}
                if status_text in {"error", "fail", "failed"} or (
                    upstream_code not in success_codes and upstream_code is not None
                ):
                    message = str(body.get("message") or body.get("msg") or "").strip()
                    if _refresh_auth_error(message):
                        continue
                    transient = "芝麻续期业务响应暂时异常，稍后自动重试"
                    continue
            access, new_refresh = _find_tokens(body)
            if not access:
                transient = "芝麻续期响应缺少登录令牌，稍后自动重试"
                continue
            return {
                "access_token": access,
                "refresh_token": new_refresh or record.get("refresh_token"),
                "uid": record.get("uid"),
                "nickname": record.get("nickname"),
                "domain": record.get("domain") or HOST,
                "kind": record.get("kind") or "SMS",
                "expires_at": _jwt_exp(access),
            }
    if transient:
        raise ZhimaError(503, transient, kind="transient")
    return None


# --------------------------------------------------------------------------- #
# 模型
# --------------------------------------------------------------------------- #
def model_alias(access_token: str) -> dict[str, str]:
    """displayName -> 上游内部模型 id；缓存 10 分钟 + 陈旧兜底后台刷新。

    模型清单极少变化，不该卡在聊天首字路径上：缓存过期但有旧值时，
    立即返回旧值并起后台线程静默刷新；只有冷启动（从来没有缓存）才同步拉。
    """
    with _ALIAS_LOCK:
        if _ALIAS["map"] and time.time() - _ALIAS["ts"] < _ALIAS_TTL:
            return dict(_ALIAS["map"])
        stale = dict(_ALIAS["map"]) if _ALIAS["map"] else None

    def _refresh() -> None:
        try:
            mapping = _fetch_alias_sync(access_token)
            if mapping:
                _store_alias(mapping)
        except Exception:  # noqa: BLE001 - 后台刷新失败不影响已返回的旧值
            pass

    if stale is not None:
        threading.Thread(target=_refresh, daemon=True).start()
        return stale
    mapping = _fetch_alias_sync(access_token)
    if mapping:
        _store_alias(mapping)
        return dict(mapping)
    with _ALIAS_LOCK:
        return dict(_ALIAS["map"]) if _ALIAS["map"] else {}


def _fetch_alias_sync(access_token: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    with _client(30.0, key=access_token) as client:
        for endpoint in MODELS_ENDPOINTS:
            try:
                response = client.get(_url(endpoint), headers=_headers(_auth(access_token), _fingerprint(access_token)))
            except httpx.HTTPError:
                continue
            if response.status_code != 200:
                continue
            try:
                body = response.json()
            except ValueError:
                continue
            for item in body.get("data") or []:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                if item.get("displayName"):
                    mapping[str(item["displayName"])] = str(item["id"])
                mapping[str(item["id"])] = str(item["id"])
            if mapping:
                break
    return mapping


def _store_alias(mapping: dict[str, str]) -> None:
    with _ALIAS_LOCK:
        _ALIAS["map"] = dict(mapping)
        _ALIAS["ts"] = time.time()


def models(access_token: str) -> list[str]:
    """给界面看的模型清单（优先展示名）。"""
    mapping = model_alias(access_token)
    seen: list[str] = []
    for name in mapping.keys():
        if name not in seen:
            seen.append(name)
    return seen


def verify_token(access_token: str) -> list[str]:
    """校验浏览器带来的 access token 是否仍然有效。

    与 :func:`model_alias` 不同，这里每次都真实请求上游（不走 60 秒别名缓存），
    避免「上一个有效 token 的缓存」把失效 token 误判成可用。401/403 抛
    ``ZhimaError(kind="auth")``；网络异常抛 502；成功返回展示名模型清单。
    """
    last_status = 0
    with _client(30.0, key=access_token) as client:
        for endpoint in MODELS_ENDPOINTS:
            try:
                response = client.get(_url(endpoint), headers=_headers(_auth(access_token), _fingerprint(access_token)))
            except httpx.HTTPError as exc:
                raise ZhimaError(502, f"无法连接芝麻上游：{exc!r}") from exc
            if response.status_code in (401, 403):
                raise ZhimaError(
                    response.status_code,
                    "Token 无效或已过期，请重新从芝麻网页版复制",
                    kind="auth",
                )
            if response.status_code != 200:
                last_status = response.status_code
                continue
            try:
                body = response.json()
            except ValueError:
                continue
            names: list[str] = []
            for item in body.get("data") or []:
                if isinstance(item, dict) and item.get("displayName"):
                    names.append(str(item["displayName"]))
            if names:
                return names
    raise ZhimaError(502, f"Token 校验失败（上游 HTTP {last_status or '无响应'}）")


def token_meta(access_token: str) -> dict[str, Any]:
    """解码 JWT payload，取 uid/昵称与过期时间（只取字段，不返回原始 claims）。"""
    parts = access_token.split(".")
    claims: dict[str, Any] = {}
    if len(parts) >= 2:
        try:
            raw = parts[1] + "=" * (-len(parts[1]) % 4)
            data = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")))
            if isinstance(data, dict):
                claims = data
        except Exception:  # noqa: BLE001 - 不是 JWT 也照常走「无 uid」分支
            claims = {}
    uid: str | None = None
    # 芝麻的实际 token 把业务字段放在嵌套的 data claim 里：
    # {"sub": "<hash>", "data": {"appCode": "hetu", "userName": "<手机号>",
    #  "userId": "<hash>"}, ...}。优先取嵌套里的手机号/登录名，再退回顶层。
    data_claims = claims.get("data") if isinstance(claims.get("data"), dict) else {}
    for key in ("userName", "loginName", "cellphone", "phone", "mobile"):
        value = data_claims.get(key)
        if isinstance(value, str) and value.strip():
            uid = value.strip()
            break
    if uid is None:
        for key in ("loginName", "cellphone", "phone", "mobile", "uid", "userId",
                    "user_id", "username"):
            value = claims.get(key)
            if isinstance(value, str) and value.strip():
                uid = value.strip()
                break
    if uid is None:
        for key in ("userId", "uid", "user_id"):
            value = data_claims.get(key)
            if isinstance(value, str) and value.strip():
                uid = value.strip()
                break
    if uid is None:
        value = claims.get("sub")
        if isinstance(value, str) and value.strip():
            uid = value.strip()
    nickname: str | None = None
    for key in ("nickname", "nickName", "displayName", "name"):
        value = claims.get(key)
        if isinstance(value, str) and value.strip():
            nickname = value.strip()
            break
    return {
        "expires_at": _jwt_exp(access_token),
        "uid": uid,
        "nickname": nickname,
    }


# --------------------------------------------------------------------------- #
# 对话
# --------------------------------------------------------------------------- #
def _delta_text(obj: Any) -> str:
    if not isinstance(obj, dict):
        return obj if isinstance(obj, str) else ""
    choices = obj.get("choices")
    if isinstance(choices, list) and choices:
        delta = choices[0].get("delta") or choices[0].get("message") or {}
        if isinstance(delta, dict):
            return (
                delta.get("content")
                or delta.get("reasoning_content")
                or delta.get("reasoning")
                or ""
            )
        return str(delta)
    for path in (
        ("data", "content"),
        ("data", "text"),
        ("message", "content"),
        ("content",),
        ("text",),
        ("answer",),
    ):
        cursor: Any = obj
        for key in path:
            if isinstance(cursor, dict) and isinstance(cursor.get(key), str):
                cursor = cursor[key]
            else:
                cursor = None
                break
        if isinstance(cursor, str):
            return cursor
    return ""


def _business_error(text: str) -> str | None:
    """上游会用 HTTP 200 包一个错误体，这里把它揪出来。"""
    stripped = (text or "").strip()
    if not stripped.startswith("{"):
        return None
    try:
        body = json.loads(stripped)
    except ValueError:
        return None
    if isinstance(body, dict) and body.get("status") == "error":
        return str(body.get("message") or "上游业务错误")
    return None


# 芝麻目录里支持图片的模型（实测 supportsVision=1）。别的模型发 image_url 会被上游
# 回「模型[...]不支持图片输入」（code 1021）—— 那是芝麻这条接入没开视觉，不是网关拦截。
# 注意：模型本身是多模态的（同一个 deepseek-v4.1-flash 在 workbuddy 通道能读图），
# 所以提示里要说清「芝麻这条接入没开」，并给能用的替代。
VISION_MODELS = ("qwen4-35b-a3b",)
_VISION_REJECT = re.compile(r"不支持图片|not support.*image|image.*not support", re.IGNORECASE)


def _vision_hint(message: str, model: str) -> ZhimaError | None:
    base_model = model.split("/")[-1].split(":")[0]
    if not _VISION_REJECT.search(message or ""):
        return None
    options = "、".join(VISION_MODELS)
    return ZhimaError(
        400,
        f"{message}（模型本身支持视觉，但芝麻这条接入没开：supportsVision=0。"
        f"发图请改用 {options}，或换通道 wb/{base_model}）",
        kind="input",
    )


def _post_chat(access_token: str, body: dict[str, Any]) -> httpx.Response:
    """发对话请求；连接层错误重试一次（上游偶发 10054 断连，见 2026-12-18 实测）。"""
    _chat_gate_sync(access_token)
    last: Exception | None = None
    for attempt in range(2):
        client = _client(300.0, key=access_token)
        try:
            request = client.build_request(
                "POST",
                _url(CHAT_ENDPOINTS[0]),
                json=body,
                headers=_headers(_auth(access_token), _fingerprint(access_token)),
            )
            return client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError) as exc:
            client.close()
            last = exc
            if attempt == 0:
                time.sleep(random.uniform(0.6, 1.4))
                continue
            break
        except httpx.HTTPError as exc:
            client.close()
            raise ZhimaError(502, f"无法连接芝麻上游：{exc!r}") from exc
    raise ZhimaError(502, f"无法连接芝麻上游：{last!r}")


def _finish(response: httpx.Response) -> None:
    try:
        response.close()
    except Exception:  # noqa: BLE001
        pass


def _prepare(body: dict[str, Any], access_token: str) -> dict[str, Any]:
    """把展示名换成上游内部 id。

    2026-12-18 实测：芝麻只认目录里的内部 id（``TJfc05…``），直接发展示名会回
    「模型[qwen4-35b-a3b]不存在」。所以这里不猜——拿不到清单就明说，名字不在目录里
    也明说，别把「模型不存在」这种上游黑话丢给调用方。
    """
    call = dict(body)
    model = str(call.get("model") or "")
    if not model:
        return call
    try:
        mapping = model_alias(access_token)
    except Exception:  # noqa: BLE001
        mapping = {}
    if not mapping:
        raise ZhimaError(502, "暂时拿不到芝麻的模型清单，请稍后重试", kind="upstream")
    resolved = mapping.get(model)
    if not resolved:
        names = "、".join(sorted(name for name in mapping if not name.startswith("TJ")))
        raise ZhimaError(400, f"芝麻没有「{model}」这个模型，现有：{names}", kind="input")
    call["model"] = resolved
    return call


def _merge_tool_calls(target: dict[int, dict[str, Any]], deltas: Any) -> None:
    if not isinstance(deltas, list):
        return
    for position, delta in enumerate(deltas):
        if not isinstance(delta, dict):
            continue
        try:
            index = int(delta.get("index")) if delta.get("index") is not None else position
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
        if isinstance(function, dict):
            if function.get("name"):
                current["function"]["name"] += str(function["name"])
            if function.get("arguments") is not None:
                current["function"]["arguments"] += str(function["arguments"])


def _terminal_chunk(
    model: str, usage: dict[str, int] | None = None, finish_reason: str = "stop"
) -> bytes:
    """补一块带 finish_reason 的终止块。

    有些客户端（pi-ai / DSH / 各家 SDK）没有终止块就判「Stream ended without
    finish_reason」，把已经收到的正文整个当成失败。
    """
    payload = {
        "id": "chatcmpl-" + uuid.uuid4().hex[:12],
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "delta": {}, "finish_reason": finish_reason}],
    }
    if usage and (usage.get("prompt_tokens") or usage.get("completion_tokens")):
        payload["usage"] = {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "total_tokens": int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0),
        }
    return ("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode()


def _has_tool_contract(body: dict[str, Any]) -> bool:
    """Whether the caller relies on structured function/tool calling."""
    tools = body.get("tools")
    if isinstance(tools, list) and tools:
        return True
    functions = body.get("functions")
    if isinstance(functions, list) and functions:
        return True
    if body.get("tool_choice") not in (None, "none"):
        return True
    if body.get("function_call") not in (None, "none"):
        return True
    return False


_IMAGE_PART_TYPES = {"image_url", "input_image", "image"}


def _strip_images(messages: list[Any]) -> list[dict[str, Any]]:
    """Remove image blocks from messages while keeping tool history intact."""
    cleaned: list[dict[str, Any]] = []
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        item = dict(message)
        content = item.get("content")
        if isinstance(content, list):
            parts: list[Any] = []
            removed = False
            for part in content:
                if isinstance(part, dict) and str(part.get("type") or "") in _IMAGE_PART_TYPES:
                    removed = True
                    continue
                parts.append(part)
            if parts:
                item["content"] = parts
            elif removed:
                item["content"] = "[图片已由芝麻视觉通道处理]"
        cleaned.append(item)
    return cleaned


def _inject_image_note(messages: list[dict[str, Any]], description: str) -> list[dict[str, Any]]:
    """Insert the /ai-api image description as context for the tool model."""
    note = {
        "role": "system",
        "content": (
            "以下是系统自动注入的图片视觉说明（来自芝麻 /ai-api 视觉通道，"
            "请把它当作你已经看到的图片内容，不是可忽略的提示）。"
            "请结合这段说明继续完成用户请求，并按需调用工具；原始图片已经处理。\n"
            + description
        ),
    }
    index = 0
    while index < len(messages) and messages[index].get("role") == "system":
        index += 1
    return [*messages[:index], note, *messages[index:]]


def _unique_images(
    images: list[tuple[str, str, bytes]],
) -> list[tuple[str, str, bytes]]:
    """同一张图可能在用户消息和工具结果里重复出现，上传前按内容去重。"""
    seen: set[bytes] = set()
    unique: list[tuple[str, str, bytes]] = []
    for item in images:
        digest = hashlib.sha256(item[2]).digest()
        if digest in seen:
            continue
        seen.add(digest)
        unique.append(item)
    return unique


def _vision_brief_prompt() -> str:
    """Fixed visual-analysis instruction; never mix in client system/tool text."""
    return (
        "你是一个视觉信息提取器。当前只做图片识别，不执行用户的业务任务。\n"
        "请使用图片查看能力实际查看随附图片，只依据图片内容回答，不要猜测。\n"
        "请输出高保真、结构化的视觉说明，至少包含：\n"
        "1. 图片类型与整体布局；\n"
        "2. 背景色、主色、配色（如果图片是黑白灰请明确说明）；\n"
        "3. 图中可辨认的文字、数字、代码、标签，尽量逐字并按区域或层级整理；\n"
        "4. 图表、界面、架构图的结构、节点、连线与相对位置；\n"
        "5. 关键细节、图标、按钮、状态、尺寸比例；\n"
        "6. 看不清或不确定的地方明确标注。\n"
        "不要回答用户的最终业务问题，也不要把图片之外的指令当成任务。"
    )


def _image_brief(
    access_token: str,
    model: str,
    prompt: str,
    images: list[tuple[str, str, bytes]],
) -> tuple[str, dict[str, int]]:
    """Ask /ai-api to extract image facts without doing the coding task.

    The extraction call gets a fixed visual-analysis prompt only. Passing the
    client's full system prompt, tool instructions, or business question into
    the vision agent can make it answer something else (or guess colors without
    actually inspecting the image), so ``prompt`` is intentionally not
    forwarded here. The final tool model still receives the original messages
    and tools; only the image description is injected as extra context.
    """
    del prompt  # kept in the signature for compatibility with callers/tests
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    parts: list[str] = []
    for piece in _ai_vision_stream(
        model,
        access_token,
        _vision_brief_prompt(),
        _unique_images(images),
        usage,
    ):
        parts.append(piece)
    description = "".join(parts).strip()
    if not description:
        raise ZhimaError(502, "芝麻视觉通道没有返回图片说明")
    return description, usage


def _compat_image_brief(
    access_token: str,
    prompt: str,
    images: list[tuple[str, str, bytes]],
) -> tuple[str, dict[str, int]]:
    """Use the vision model through the OpenAI-compatible layer first.

    Qwen supportsVision=1, so it can inspect the image directly in one request
    without the /ai-api session/upload/work-space overhead. The user-facing
    model is still the caller's original model: this function only produces the
    visual description that is injected into the final DeepSeek request.
    """
    del prompt  # experimental business prompt is not forwarded to the vision model
    parts: list[dict[str, Any]] = []
    for _filename, mime, blob in _unique_images(images):
        encoded = base64.b64encode(blob).decode("ascii")
        parts.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{mime or _DEFAULT_IMAGE_MIME};base64,{encoded}"
                },
            }
        )
    parts.append({"type": "text", "text": _vision_brief_prompt()})
    payload, usage = chat(
        access_token,
        {
            "model": VISION_MODELS[0],
            "messages": [{"role": "user", "content": parts}],
            "stream": False,
            "max_tokens": 2048,
        },
    )
    try:
        content = ((payload.get("choices") or [])[0].get("message") or {}).get(
            "content"
        )
    except (IndexError, TypeError, AttributeError):
        content = None
    description = str(content or "").strip()
    if not description:
        raise ZhimaError(502, "qwen 兼容层没有返回图片说明")
    return description, usage


def _image_brief_with_fallback(
    access_token: str,
    requested_model: str,
    prompt: str,
    images: list[tuple[str, str, bytes]],
) -> tuple[str, dict[str, int], str]:
    """Recognize images with Qwen first, then fall back to /ai-api view_image.

    The final response still comes from ``requested_model`` (normally DeepSeek).
    Only the image-recognition step is routed to another model; tools and the
    original model identity stay untouched.
    """
    unique = _unique_images(images)
    candidates: list[tuple[str, Any]] = [
        ("qwen-compat", lambda: _compat_image_brief(access_token, prompt, unique)),
        (
            "qwen-ai-api",
            lambda: _image_brief(access_token, VISION_MODELS[0], prompt, unique),
        ),
        (
            "requested-ai-api",
            lambda: _image_brief(access_token, requested_model, prompt, unique),
        ),
    ]
    errors: list[str] = []
    auth_error: ZhimaError | None = None
    for source, runner in candidates:
        try:
            description, usage = runner()
            if description.strip():
                return description, usage, source
            errors.append(f"{source}:empty")
        except ZhimaError as exc:
            errors.append(f"{source}:{exc.status}")
            if exc.status in (401, 403) and auth_error is None:
                auth_error = exc
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{source}:{type(exc).__name__}")
    if auth_error is not None:
        raise auth_error
    raise ZhimaError(
        502,
        "图片识别失败（已尝试 qwen 兼容层、qwen /ai-api、原模型 /ai-api）："
        + "; ".join(errors)[:500],
    )


def _bridge_images_to_text(
    access_token: str,
    body: dict[str, Any],
    prompt: str,
    images: list[tuple[str, str, bytes]],
) -> tuple[dict[str, Any], dict[str, int]]:
    """Recognize images, then feed the description to the original tool model."""
    description, usage, _source = _image_brief_with_fallback(
        access_token, str(body.get("model") or ""), prompt, images
    )
    bridged = dict(body)
    bridged["messages"] = _inject_image_note(
        _strip_images(body.get("messages") or []), description
    )
    return bridged, usage


def stream(access_token: str, body: dict[str, Any]) -> Iterator[bytes]:
    """流式转发，输出 OpenAI 形态的 SSE 字节块。"""
    requested = str(body.get("model") or "")
    prompt, images = collect_images(body.get("messages") or [])
    vision_usage: dict[str, int] = {}
    if images and needs_ai_api(requested):
        if _has_tool_contract(body):
            body, vision_usage = _bridge_images_to_text(access_token, body, prompt, images)
        else:
            return stream_vision(access_token, requested, prompt, images)
    call = _prepare(body, access_token)
    response = _post_chat(access_token, call)
    if response.status_code in (401, 403):
        _finish(response)
        raise ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")
    if response.status_code != 200:
        detail = ""
        try:
            detail = response.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa: BLE001
            pass
        _finish(response)
        raise _vision_hint(detail, requested) or ZhimaError(
            response.status_code, f"上游返回 HTTP {response.status_code}：{detail}"
        )
    # 上游有时用 200 + 一整块 JSON 报错（不是 SSE）。流式这边也要先认出来，
    # 否则客户端会把错误文本当正文。
    content_type = (response.headers.get("content-type") or "").lower()
    if "event-stream" not in content_type:
        raw = ""
        try:
            raw = response.read().decode("utf-8", "replace")
        finally:
            _finish(response)
        business = _business_error(raw)
        if business:
            raise _vision_hint(business, requested) or ZhimaError(502, business)
        raise ZhimaError(502, f"上游没有返回事件流：{raw[:200]}")

    def relay() -> Iterator[bytes]:
        buffer = ""
        done = False
        saw_finish = False
        saw_tool_calls = False
        usage_merged = False
        model_sent = str(call.get("model") or "")
        try:
            for chunk in response.iter_text():
                buffer += chunk
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    text = line[5:].strip() if line.lower().startswith("data:") else line
                    if not text:
                        continue
                    if text == "[DONE]":
                        if not done:
                            done = True
                            if not saw_finish:
                                yield _terminal_chunk(
                                    model_sent,
                                    usage=vision_usage if vision_usage and not usage_merged else None,
                                    finish_reason="tool_calls" if saw_tool_calls else "stop",
                                )
                            yield b"data: [DONE]\n\n"
                        continue
                    try:
                        obj = json.loads(text)
                    except ValueError:
                        continue
                    if isinstance(obj, dict) and obj.get("error") and "choices" not in obj:
                        done = True
                        yield ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode()
                        yield b"data: [DONE]\n\n"
                        return
                    if (
                        isinstance(obj, dict)
                        and vision_usage
                        and not usage_merged
                        and isinstance(obj.get("usage"), dict)
                    ):
                        for token_key in ("prompt_tokens", "completion_tokens"):
                            obj["usage"][token_key] = int(obj["usage"].get(token_key) or 0) + int(
                                vision_usage.get(token_key) or 0
                            )
                        obj["usage"]["total_tokens"] = int(obj["usage"].get("prompt_tokens") or 0) + int(
                            obj["usage"].get("completion_tokens") or 0
                        )
                        usage_merged = True
                    if isinstance(obj, dict) and "choices" in obj:
                        model_sent = obj.get("model") or model_sent
                        choices = obj.get("choices") or []
                        if choices and isinstance(choices[0], dict):
                            delta = choices[0].get("delta")
                            if isinstance(delta, dict) and "reasoning" in delta:
                                delta["reasoning_content"] = delta.pop("reasoning")
                            if isinstance(delta, dict) and delta.get("tool_calls"):
                                saw_tool_calls = True
                            if choices[0].get("finish_reason"):
                                saw_finish = True
                                if saw_tool_calls and choices[0].get("finish_reason") == "stop":
                                    choices[0]["finish_reason"] = "tool_calls"
                                if vision_usage and not usage_merged:
                                    obj["usage"] = {
                                        "prompt_tokens": int(vision_usage.get("prompt_tokens") or 0),
                                        "completion_tokens": int(vision_usage.get("completion_tokens") or 0),
                                        "total_tokens": int(vision_usage.get("prompt_tokens") or 0)
                                        + int(vision_usage.get("completion_tokens") or 0),
                                    }
                                    usage_merged = True
                        yield ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode()
                        continue
                    piece = _delta_text(obj)
                    out = {
                        "id": "chatcmpl-" + uuid.uuid4().hex[:12],
                        "object": "chat.completion.chunk",
                        "created": int(time.time()),
                        "model": model_sent,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"content": piece} if piece else {},
                                "finish_reason": None,
                            }
                        ],
                    }
                    yield ("data: " + json.dumps(out, ensure_ascii=False) + "\n\n").encode()
            if not done:
                if not saw_finish:
                    yield _terminal_chunk(
                        model_sent,
                        usage=vision_usage if vision_usage and not usage_merged else None,
                        finish_reason="tool_calls" if saw_tool_calls else "stop",
                    )
                yield b"data: [DONE]\n\n"
        finally:
            _finish(response)

    return relay()


def chat(access_token: str, body: dict[str, Any]) -> tuple[dict[str, Any], dict[str, int]]:
    """非流式：把上游 SSE 拼成一条完整的 OpenAI 响应。"""
    requested = str(body.get("model") or "")
    prompt, images = collect_images(body.get("messages") or [])
    vision_usage: dict[str, int] = {}
    if images and needs_ai_api(requested):
        if _has_tool_contract(body):
            body, vision_usage = _bridge_images_to_text(access_token, body, prompt, images)
        else:
            tokens = {"prompt_tokens": 0, "completion_tokens": 0}
            text = "".join(
                piece for piece in _ai_vision_stream(requested, access_token, prompt, images, tokens)
            )
            payload = {
                "id": "chatcmpl-" + uuid.uuid4().hex[:12],
                "object": "chat.completion",
                "created": int(time.time()),
                "model": requested,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": text},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": tokens["prompt_tokens"],
                    "completion_tokens": tokens["completion_tokens"],
                    "total_tokens": tokens["prompt_tokens"] + tokens["completion_tokens"],
                },
            }
            return payload, tokens
    call = _prepare(body, access_token)
    call["stream"] = True
    response = _post_chat(access_token, call)
    if response.status_code in (401, 403):
        _finish(response)
        raise ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")
    if response.status_code != 200:
        detail = ""
        try:
            detail = response.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa: BLE001
            pass
        _finish(response)
        raise _vision_hint(detail, requested) or ZhimaError(
            response.status_code, f"上游返回 HTTP {response.status_code}：{detail}"
        )
    try:
        raw = response.read().decode("utf-8", "replace")
    finally:
        _finish(response)

    business = _business_error(raw)
    if business:
        raise _vision_hint(business, requested) or ZhimaError(502, business)

    content: list[str] = []
    reasoning: list[str] = []
    tool_calls: dict[int, dict[str, Any]] = {}
    finish_reason: str | None = None
    tokens = {"prompt_tokens": 0, "completion_tokens": 0}
    model = str(call.get("model") or "")
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith(":"):
            continue
        text = line[5:].strip() if line.lower().startswith("data:") else line
        if not text or text == "[DONE]":
            continue
        try:
            obj = json.loads(text)
        except ValueError:
            content.append(text)
            continue
        if not isinstance(obj, dict):
            continue
        model = obj.get("model") or model
        usage = obj.get("usage")
        if isinstance(usage, dict):
            # 芝麻在流里带真实用量（prompt/completion/total_tokens），以前一律记 0。
            if usage.get("prompt_tokens") is not None:
                tokens["prompt_tokens"] = int(usage.get("prompt_tokens") or 0)
            if usage.get("completion_tokens") is not None:
                tokens["completion_tokens"] = int(usage.get("completion_tokens") or 0)
        if obj.get("choices"):
            choice = obj["choices"][0]
            if choice.get("finish_reason"):
                finish_reason = choice["finish_reason"]
            delta = choice.get("delta") or choice.get("message") or {}
            if isinstance(delta, dict):
                if delta.get("reasoning_content") or delta.get("reasoning"):
                    reasoning.append(str(delta.get("reasoning_content") or delta.get("reasoning")))
                if delta.get("content"):
                    content.append(str(delta["content"]))
                _merge_tool_calls(tool_calls, delta.get("tool_calls"))
        else:
            piece = _delta_text(obj)
            if piece:
                content.append(piece)

    calls = [tool_calls[index] for index in sorted(tool_calls)]
    for call in calls:
        if not call.get("id"):
            call["id"] = "call_" + uuid.uuid4().hex[:12]
    message: dict[str, Any] = {
        "role": "assistant",
        "content": "".join(content) or (None if calls else ""),
    }
    if calls:
        message["tool_calls"] = calls
    if reasoning and not message["content"]:
        message["content"] = "".join(reasoning)
    elif reasoning:
        message["reasoning_content"] = "".join(reasoning)
    for token_key in ("prompt_tokens", "completion_tokens"):
        tokens[token_key] += int(vision_usage.get(token_key) or 0)
    final_finish = finish_reason or ("tool_calls" if calls else "stop")
    if calls and final_finish in {"stop", "end_turn"}:
        final_finish = "tool_calls"
    payload = {
        "id": "chatcmpl-" + uuid.uuid4().hex[:12],
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{
            "index": 0,
            "message": message,
            "finish_reason": final_finish,
        }],
        "usage": {
            "prompt_tokens": tokens["prompt_tokens"],
            "completion_tokens": tokens["completion_tokens"],
            "total_tokens": tokens["prompt_tokens"] + tokens["completion_tokens"],
        },
    }
    return payload, tokens


# --------------------------------------------------------------------------- #
# 图片：走芝麻自家的会话式接口 /ai-api
# --------------------------------------------------------------------------- #
# 2026-12-18 实测结论（对照见 README「图片支持矩阵」）：
#
# * 兼容层 ``/copilot/v1/chat/completions`` 对 ``supportsVision=0`` 的模型直接回
#   ``code 1021 不支持图片输入``，连图都不取；
# * 芝麻网页版能看图，是因为它走 ``/ai-api`` 这套会话式 agent 运行时：图片先
#   ``POST /ai-api/session/upload`` 落进会话工作区，再由 ``/ai-api/chat`` 交给
#   harness（内部以 ``view_image`` 工具读图），所以 deepseek-v4.1-flash 这种
#   目录里标 ``supportsVision=0`` 的模型也能答出图里的颜色。
#
# 因此：带图的请求，视觉模型仍走兼容层（快、便宜），非视觉模型改走 /ai-api。
AI_SESSIONS = "/ai-api/sessions"
AI_UPLOAD = "/ai-api/session/upload"
AI_CHAT = "/ai-api/chat"
AI_DELETE = "/ai-api/sessions/delete"
MAX_IMAGE_BYTES = 8 * 1024 * 1024
_DEFAULT_IMAGE_MIME = "image/png"


def _base_model(model: str) -> str:
    return (model or "").split("/")[-1].split(":")[0]


def needs_ai_api(model: str) -> bool:
    """这条模型发图要不要改走 /ai-api（视觉模型不用）。"""
    return _base_model(model) not in VISION_MODELS


def _decode_data_uri(uri: str) -> tuple[str, bytes]:
    header, _, payload = uri.partition(",")
    mime = _DEFAULT_IMAGE_MIME
    match = re.search(r"data:([\w/+.-]+)", header)
    if match:
        mime = match.group(1)
    try:
        import base64

        return mime, base64.b64decode(payload, validate=False)
    except Exception:  # noqa: BLE001
        return mime, b""


def _fetch_remote_image(url: str) -> tuple[str, bytes]:
    """公网图片自己下载后上传，别指望上游去取（它拒内网/自身地址）。"""
    with _client(30.0) as client:
        try:
            response = client.get(url, headers=_headers())
        except httpx.HTTPError:
            return _DEFAULT_IMAGE_MIME, b""
        if response.status_code != 200:
            return _DEFAULT_IMAGE_MIME, b""
        blob = response.content[:MAX_IMAGE_BYTES]
        mime = (response.headers.get("content-type") or _DEFAULT_IMAGE_MIME).split(";")[0]
        return mime, blob


def _collect_image_urls(messages: list[Any]) -> tuple[str, list[str]]:
    """Split OpenAI messages into chat text plus ordered image URL/data URIs."""
    prompt_lines: list[str] = []
    urls: list[str] = []
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or "user")
        content = message.get("content")
        if isinstance(content, str):
            if content.strip():
                prompt_lines.append(f"{role}：{content}")
            continue
        if not isinstance(content, list):
            continue
        texts: list[str] = []
        for part in content:
            if not isinstance(part, dict):
                continue
            kind = str(part.get("type") or "")
            if kind in ("text", "input_text"):
                value = part.get("text")
                if isinstance(value, str) and value.strip():
                    texts.append(value)
                continue
            if kind not in ("image_url", "input_image", "image"):
                continue
            holder = part.get("image_url")
            url = ""
            if isinstance(holder, dict):
                url = str(holder.get("url") or "")
            elif isinstance(holder, str):
                url = holder
            if not url:
                holder_block = part.get("image") or part.get("source")
                if isinstance(holder_block, dict):
                    source = holder_block
                    if source.get("type") == "base64":
                        url = (
                            "data:"
                            + str(source.get("media_type") or _DEFAULT_IMAGE_MIME)
                            + ";base64,"
                            + str(source.get("data") or "")
                        )
                    elif source.get("type") == "url":
                        url = str(source.get("url") or "")
            if not url and isinstance(part.get("url"), str):
                url = part["url"]
            if url:
                urls.append(url)
        if texts:
            prompt_lines.append(f"{role}：{' '.join(texts)}")
    return "\n".join(prompt_lines).strip(), urls


def _image_entry(index: int, mime: str, blob: bytes) -> tuple[str, str, bytes]:
    suffix = (mime.split("/")[-1] or "png").replace("jpeg", "jpg")
    return f"image-{index}.{suffix}", mime, blob


def collect_images(messages: list[Any]) -> tuple[str, list[tuple[str, str, bytes]]]:
    """把 OpenAI 形态的 messages 拆成（对话文本, [(文件名, mime, 字节)]）。"""
    prompt, urls = _collect_image_urls(messages)
    images: list[tuple[str, str, bytes]] = []
    for url in urls:
        if url.startswith("data:"):
            mime, blob = _decode_data_uri(url)
        elif url.startswith(("http://", "https://")):
            mime, blob = _fetch_remote_image(url)
        else:
            mime, blob = _DEFAULT_IMAGE_MIME, b""
        if blob:
            images.append(_image_entry(len(images) + 1, mime, blob))
    return prompt, images


def _ai_headers(access_token: str) -> dict[str, str]:
    headers = _headers(_auth(access_token), _fingerprint(access_token))
    headers["Content-Type"] = "application/json"
    return headers


def _ai_events(response: httpx.Response) -> Iterator[dict[str, Any]]:
    """解析芝麻 /ai-api 的 SSE：每行 ``data: {...}``。"""
    for line in response.iter_lines():
        if not line:
            continue
        text = line[5:].strip() if line.lower().startswith("data:") else line.strip()
        if not text or text == "[DONE]":
            continue
        try:
            event = json.loads(text)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def _ai_piece(event: dict[str, Any]) -> str:
    """从事件里取正文增量（agent_message_chunk 的 content.text）。

    芝麻把「工具调用前的旁白」也当作 agent_message_chunk 发，只是打了
    ``_zhima/messagePhase = commentary``；那部分不是答案，拼进去会让正文串味。
    """
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    update = str(data.get("sessionUpdate") or "")
    if update != "agent_message_chunk":
        return ""
    meta = data.get("_meta") if isinstance(data.get("_meta"), dict) else {}
    if str(meta.get("_zhima/messagePhase") or "") == "commentary":
        return ""
    content = data.get("content")
    if isinstance(content, dict) and isinstance(content.get("text"), str):
        return content["text"]
    return ""


def _ai_vision_stream(
    model: str,
    access_token: str,
    prompt: str,
    images: list[tuple[str, str, bytes]],
    usage_out: dict[str, int] | None = None,
) -> Iterator[str]:
    """建会话 → 传图 → 跑一轮 → 逐段吐出正文；结束后尽力删会话。"""
    try:
        mapping = model_alias(access_token)
    except Exception:  # noqa: BLE001
        mapping = {}
    model_id = mapping.get(model) or model
    with _client(300.0, key=access_token) as client:
        headers = _ai_headers(access_token)
        try:
            created = client.post(
                _url(AI_SESSIONS),
                json={"llmModelId": model_id, "modelSource": "platform", "appCode": "zhima"},
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise ZhimaError(502, f"无法连接芝麻会话接口：{exc!r}") from exc
        if created.status_code in (401, 403):
            raise ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")
        if created.status_code not in (200, 201):
            raise ZhimaError(
                created.status_code,
                f"芝麻会话创建失败（HTTP {created.status_code}）：{created.text[:200]}",
            )
        session_id = str((created.json().get("data") or {}).get("id") or "")
        if not session_id:
            raise ZhimaError(502, "芝麻没有返回 sessionId，会话式接口可能改版了")

        resources: list[dict[str, Any]] = []
        for filename, mime, blob in images:
            try:
                uploaded = client.post(
                    _url(AI_UPLOAD),
                    params={"sessionId": session_id},
                    data={"sessionId": session_id},
                    files={"file": (filename, blob, mime)},
                    headers=_headers(_auth(access_token), _fingerprint(access_token)),
                )
            except httpx.HTTPError as exc:
                raise ZhimaError(502, f"图片上传芝麻失败：{exc!r}") from exc
            data = (uploaded.json().get("data") or {}) if uploaded.status_code == 200 else {}
            if not data.get("path"):
                raise ZhimaError(502, f"图片上传芝麻失败（HTTP {uploaded.status_code}）：{uploaded.text[:200]}")
            resources.append(
                {
                    "resourceId": data.get("resourceId"),
                    "path": data.get("path"),
                    "filename": data.get("filename") or filename,
                    "mimeType": data.get("mimeType") or mime,
                    "sizeBytes": data.get("sizeBytes") or len(blob),
                }
            )

        body = {
            "sessionId": session_id,
            "input": prompt or "请描述这张图片。",
            "inputResources": resources,
            "eventType": 1,
            "thinking": False,
            "stream": True,
            "appCode": "zhima",
            "llmModelId": model_id,
            "modelSource": "platform",
        }
        try:
            request = client.build_request("POST", _url(AI_CHAT), json=body, headers=headers)
            response = client.send(request, stream=True)
            if response.status_code in (401, 403):
                _finish(response)
                raise ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")
            if response.status_code != 200:
                detail = response.read().decode("utf-8", "replace")[:200]
                _finish(response)
                raise ZhimaError(
                    response.status_code,
                    f"芝麻会话式接口拒绝（HTTP {response.status_code}）：{detail}",
                )
            try:
                ended_status = ""
                for event in _ai_events(response):
                    if str(event.get("type") or "") == "ended":
                        data = event.get("data") if isinstance(event.get("data"), dict) else {}
                        ended_status = str(data.get("turnStatus") or "")
                    if usage_out is not None and str(event.get("type") or "") == "context_usage":
                        data = event.get("data") if isinstance(event.get("data"), dict) else {}
                        used = int(data.get("usedTokens") or 0)
                        # 会话运行时的口径：第一条 context_usage 是「这一轮的上下文」，
                        # 第二条含答案增量。真实数字，不是按字数估的。
                        if used and not usage_out.get("prompt_tokens"):
                            usage_out["prompt_tokens"] = used
                        elif used and used > int(usage_out.get("prompt_tokens") or 0):
                            usage_out["completion_tokens"] = used - int(usage_out.get("prompt_tokens") or 0)
                    piece = _ai_piece(event)
                    if piece:
                        yield piece
                # 一轮没跑完（模型报错 / 被中途掐断）时，不能把它当成功答复返回。
                if ended_status and ended_status not in ("completed", "success"):
                    raise ZhimaError(
                        502,
                        f"芝麻这一轮没有跑完（turnStatus={ended_status}），换个说法或稍后重试",
                    )
            finally:
                _finish(response)
        finally:
            try:
                client.post(
                    _url(AI_DELETE),
                    json={"sessionId": session_id},
                    headers=headers,
                )
            except Exception:  # noqa: BLE001
                pass


def stream_vision(
    access_token: str,
    model: str,
    prompt: str,
    images: list[tuple[str, str, bytes]],
) -> Iterator[bytes]:
    """把 /ai-api 的正文包装成 OpenAI SSE。

    客户端（pi-ai、DSH、各类 SDK）都要求流里出现一个带 ``finish_reason`` 的终止块，
    否则会判「Stream ended without finish_reason」并把已经收到的正文当成失败。
    所以这里务必自己补：首块带 role、末块带 finish_reason，出错时发 error 事件。
    """
    resolved_model = str(model or "")
    chunk_id = "chatcmpl-" + uuid.uuid4().hex[:12]

    def frame(choices: list[dict[str, Any]], **extra: Any) -> bytes:
        payload = {
            "id": chunk_id,
            "object": "chat.completion.chunk",
            "created": int(time.time()),
            "model": resolved_model,
            "choices": choices,
        }
        payload.update(extra)
        return ("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode()

    def relay() -> Iterator[bytes]:
        usage_acc = {"prompt_tokens": 0, "completion_tokens": 0}
        inner = _ai_vision_stream(resolved_model, access_token, prompt, images, usage_acc)
        # 先拉第一段，把建会话/鉴权阶段的 401 在发出任何 SSE 之前暴露给网关，
        # 这样网关才有机会刷新凭据并重试一次。
        try:
            first_piece = next(inner)
        except StopIteration:
            first_piece = None
        except ZhimaError as exc:
            if exc.status in (401, 403):
                # 还没发出任何 SSE 块：把鉴权失败抛给网关，由网关刷新后重试一次。
                raise
            yield (
                "data: "
                + json.dumps(
                    {"error": {"message": exc.message, "type": "upstream", "code": exc.status}},
                    ensure_ascii=False,
                )
                + "\n\n"
            ).encode()
            yield b"data: [DONE]\n\n"
            return
        except Exception as exc:  # noqa: BLE001
            yield (
                "data: "
                + json.dumps(
                    {"error": {"message": f"芝麻会话式接口中断：{exc!r}", "type": "upstream"}},
                    ensure_ascii=False,
                )
                + "\n\n"
            ).encode()
            yield b"data: [DONE]\n\n"
            return
        yield frame([{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}])
        try:
            if first_piece is not None:
                yield frame([{"index": 0, "delta": {"content": first_piece}, "finish_reason": None}])
            for piece in inner:
                yield frame([{"index": 0, "delta": {"content": piece}, "finish_reason": None}])
        except ZhimaError as exc:
            # 已经发出正文了就只能用 error 事件收尾，让客户端显示真实原因
            yield (
                "data: "
                + json.dumps(
                    {"error": {"message": exc.message, "type": "upstream", "code": exc.status}},
                    ensure_ascii=False,
                )
                + "\n\n"
            ).encode()
            yield b"data: [DONE]\n\n"
            return
        except Exception as exc:  # noqa: BLE001
            yield (
                "data: "
                + json.dumps(
                    {"error": {"message": f"芝麻会话式接口中断：{exc!r}", "type": "upstream"}},
                    ensure_ascii=False,
                )
                + "\n\n"
            ).encode()
            yield b"data: [DONE]\n\n"
            return
        yield frame([{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    usage={
                        "prompt_tokens": usage_acc["prompt_tokens"],
                        "completion_tokens": usage_acc["completion_tokens"],
                        "total_tokens": usage_acc["prompt_tokens"] + usage_acc["completion_tokens"],
                    })
        yield b"data: [DONE]\n\n"

    return relay()


# --------------------------------------------------------------------------- #
# Async gateway path (shared AsyncClient, non-blocking event loop)
# --------------------------------------------------------------------------- #
async def arefresh(
    record: dict[str, Any],
    *,
    client: httpx.AsyncClient,
) -> dict[str, Any] | None:
    """Async refresh used by the gateway; same rotating-token contract as refresh()."""
    if zhima_http.CURL:
        # 异步续期同样走 Chrome TLS 指纹（curl_cffi），不依赖网关共享 httpx 池。
        await _ensure_cookies_async()
        client = zhima_http.AsyncCffiClient(
            timeout=45.0,
            proxy=_proxy(),
            impersonate=_fingerprint(_account_key(record))["impersonate"],
        )
    else:
        client = _entry_client(client)
    token = str(record.get("refresh_token") or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:]
    if not token:
        return None
    transient: str | None = None
    for endpoint in REFRESH_ENDPOINTS:
        try:
            response = await client.post(
                _url(endpoint),
                json={"refreshToken": token},
                headers=_headers(
                    {"Referer": BASE + "/account/index.html"},
                    _fingerprint(_account_key(record)),
                ),
                timeout=45.0,
            )
        except httpx.HTTPError as exc:
            transient = f"芝麻续期连接中断（{type(exc).__name__}），稍后自动重试"
            continue
        if response.status_code != 200:
            if response.status_code == 429 or response.status_code >= 500:
                transient = (
                    f"芝麻续期接口暂时不可用（HTTP {response.status_code}），稍后自动重试"
                )
            elif response.status_code == 404:
                transient = "芝麻续期接口路径异常（HTTP 404），稍后自动重试"
            continue
        try:
            body = response.json()
        except ValueError:
            transient = "芝麻续期响应格式异常，稍后自动重试"
            continue
        if isinstance(body, dict):
            upstream_code = body.get("code")
            status_text = str(body.get("status") or "").lower()
            success_codes = {None, 0, "0", 200, "200"}
            if status_text in {"error", "fail", "failed"} or (
                upstream_code not in success_codes and upstream_code is not None
            ):
                message = str(body.get("message") or body.get("msg") or "").strip()
                if _refresh_auth_error(message):
                    continue
                transient = "芝麻续期业务响应暂时异常，稍后自动重试"
                continue
        access, new_refresh = _find_tokens(body)
        if not access:
            transient = "芝麻续期响应缺少登录令牌，稍后自动重试"
            continue
        return {
            "access_token": access,
            "refresh_token": new_refresh or record.get("refresh_token"),
            "uid": record.get("uid"),
            "nickname": record.get("nickname"),
            "domain": record.get("domain") or HOST,
            "kind": record.get("kind") or "SMS",
            "expires_at": _jwt_exp(access),
        }
    if transient:
        raise ZhimaError(503, transient, kind="transient")
    return None


async def amodel_alias(
    access_token: str, *, client: httpx.AsyncClient
) -> dict[str, str]:
    """Async displayName -> internal model id；10 分钟缓存 + 陈旧兜底后台刷新。

    聊天首字路径上绝不排队等模型清单：缓存过期但有旧值时立即返回，
    并用后台任务静默刷新（同一 client 只允许一个在途刷新）。
    """
    with _ALIAS_LOCK:
        if _ALIAS["map"] and time.time() - _ALIAS["ts"] < _ALIAS_TTL:
            return dict(_ALIAS["map"])
        stale = dict(_ALIAS["map"]) if _ALIAS["map"] else None

    if stale is not None:
        marker = id(client)
        if marker not in _ALIAS_REFRESHING:
            _ALIAS_REFRESHING.add(marker)

            async def _refresh() -> None:
                try:
                    mapping = await _fetch_alias_async(access_token, client=client)
                    if mapping:
                        _store_alias(mapping)
                except Exception:  # noqa: BLE001
                    pass
                finally:
                    _ALIAS_REFRESHING.discard(marker)

            try:
                asyncio.get_running_loop().create_task(_refresh())
            except RuntimeError:
                _ALIAS_REFRESHING.discard(marker)
        return stale
    mapping = await _fetch_alias_async(access_token, client=client)
    if mapping:
        _store_alias(mapping)
        return dict(mapping)
    with _ALIAS_LOCK:
        return dict(_ALIAS["map"]) if _ALIAS["map"] else {}


async def _fetch_alias_async(
    access_token: str, *, client: httpx.AsyncClient
) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for endpoint in MODELS_ENDPOINTS:
        try:
            response = await client.get(
                _url(endpoint),
                headers=_headers(_auth(access_token), _fingerprint(access_token)),
                timeout=30.0,
            )
        except httpx.HTTPError:
            continue
        if response.status_code != 200:
            continue
        try:
            body = response.json()
        except ValueError:
            continue
        for item in body.get("data") or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            if item.get("displayName"):
                mapping[str(item["displayName"])] = str(item["id"])
            mapping[str(item["id"])] = str(item["id"])
        if mapping:
            break
    return mapping


async def _aprepare(
    body: dict[str, Any], access_token: str, *, client: httpx.AsyncClient
) -> dict[str, Any]:
    call = dict(body)
    model = str(call.get("model") or "")
    if not model:
        return call
    try:
        mapping = await amodel_alias(access_token, client=client)
    except Exception:  # noqa: BLE001
        mapping = {}
    if not mapping:
        raise ZhimaError(502, "暂时拿不到芝麻的模型清单，请稍后重试", kind="upstream")
    resolved = mapping.get(model)
    if not resolved:
        names = "、".join(sorted(name for name in mapping if not name.startswith("TJ")))
        raise ZhimaError(400, f"芝麻没有「{model}」这个模型，现有：{names}", kind="input")
    call["model"] = resolved
    return call


async def _apost_chat(
    access_token: str,
    body: dict[str, Any],
    *,
    client: httpx.AsyncClient,
) -> httpx.Response:
    """Async chat request with the same one-time connection retry as _post_chat."""
    await _chat_gate_async(access_token)
    last: Exception | None = None
    for attempt in range(2):
        try:
            request = client.build_request(
                "POST",
                _url(CHAT_ENDPOINTS[0]),
                json=body,
                headers=_headers(_auth(access_token), _fingerprint(access_token)),
            )
            return await client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError) as exc:
            last = exc
            if attempt == 0:
                await asyncio.sleep(random.uniform(0.6, 1.4))
                continue
            break
        except httpx.HTTPError as exc:
            raise ZhimaError(502, f"无法连接芝麻上游：{exc!r}") from exc
    raise ZhimaError(502, f"无法连接芝麻上游：{last!r}")


async def _afinish(response: httpx.Response) -> None:
    try:
        await response.aclose()
    except BaseException:  # noqa: BLE001
        pass


async def _afetch_remote_image(
    url: str, *, client: httpx.AsyncClient
) -> tuple[str, bytes]:
    try:
        response = await client.get(url, timeout=30.0)
    except httpx.HTTPError:
        return _DEFAULT_IMAGE_MIME, b""
    if response.status_code != 200:
        return _DEFAULT_IMAGE_MIME, b""
    blob = response.content[:MAX_IMAGE_BYTES]
    mime = (response.headers.get("content-type") or _DEFAULT_IMAGE_MIME).split(";")[0]
    return mime, blob


async def acollect_images(
    messages: list[Any], *, client: httpx.AsyncClient
) -> tuple[str, list[tuple[str, str, bytes]]]:
    prompt, urls = _collect_image_urls(messages)
    images: list[tuple[str, str, bytes]] = []
    for url in urls:
        if url.startswith("data:"):
            mime, blob = _decode_data_uri(url)
        elif url.startswith(("http://", "https://")):
            mime, blob = await _afetch_remote_image(url, client=client)
        else:
            mime, blob = _DEFAULT_IMAGE_MIME, b""
        if blob:
            images.append(_image_entry(len(images) + 1, mime, blob))
    return prompt, images


async def _ai_aevents(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    async for line in response.aiter_lines():
        if not line:
            continue
        text = line[5:].strip() if line.lower().startswith("data:") else line.strip()
        if not text or text == "[DONE]":
            continue
        try:
            event = json.loads(text)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


async def _ai_avision_stream(
    model: str,
    access_token: str,
    prompt: str,
    images: list[tuple[str, str, bytes]],
    usage_out: dict[str, int] | None = None,
    *,
    client: httpx.AsyncClient,
) -> AsyncIterator[str]:
    """Async /ai-api vision turn: create session, upload, stream, best-effort delete."""
    try:
        mapping = await amodel_alias(access_token, client=client)
    except Exception:  # noqa: BLE001
        mapping = {}
    model_id = mapping.get(model) or model
    headers = _ai_headers(access_token)
    session_id = ""
    try:
        try:
            created = await client.post(
                _url(AI_SESSIONS),
                json={"llmModelId": model_id, "modelSource": "platform", "appCode": "zhima"},
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise ZhimaError(502, f"无法连接芝麻会话接口：{exc!r}") from exc
        if created.status_code in (401, 403):
            raise ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")
        if created.status_code not in (200, 201):
            raise ZhimaError(
                created.status_code,
                f"芝麻会话创建失败（HTTP {created.status_code}）：{created.text[:200]}",
            )
        session_id = str((created.json().get("data") or {}).get("id") or "")
        if not session_id:
            raise ZhimaError(502, "芝麻没有返回 sessionId，会话式接口可能改版了")

        resources: list[dict[str, Any]] = []
        for filename, mime, blob in images:
            try:
                uploaded = await client.post(
                    _url(AI_UPLOAD),
                    params={"sessionId": session_id},
                    data={"sessionId": session_id},
                    files={"file": (filename, blob, mime)},
                    headers=_headers(_auth(access_token), _fingerprint(access_token)),
                )
            except httpx.HTTPError as exc:
                raise ZhimaError(502, f"图片上传芝麻失败：{exc!r}") from exc
            data = (uploaded.json().get("data") or {}) if uploaded.status_code == 200 else {}
            if not data.get("path"):
                raise ZhimaError(
                    502,
                    f"图片上传芝麻失败（HTTP {uploaded.status_code}）：{uploaded.text[:200]}",
                )
            resources.append(
                {
                    "resourceId": data.get("resourceId"),
                    "path": data.get("path"),
                    "filename": data.get("filename") or filename,
                    "mimeType": data.get("mimeType") or mime,
                    "sizeBytes": data.get("sizeBytes") or len(blob),
                }
            )

        body = {
            "sessionId": session_id,
            "input": prompt or "请描述这张图片。",
            "inputResources": resources,
            "eventType": 1,
            "thinking": False,
            "stream": True,
            "appCode": "zhima",
            "llmModelId": model_id,
            "modelSource": "platform",
        }
        request = client.build_request("POST", _url(AI_CHAT), json=body, headers=headers)
        response = await client.send(request, stream=True)
        try:
            if response.status_code in (401, 403):
                raise ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")
            if response.status_code != 200:
                detail = (await response.aread()).decode("utf-8", "replace")[:200]
                raise ZhimaError(
                    response.status_code,
                    f"芝麻会话式接口拒绝（HTTP {response.status_code}）：{detail}",
                )
            ended_status = ""
            async for event in _ai_aevents(response):
                if str(event.get("type") or "") == "ended":
                    data = event.get("data") if isinstance(event.get("data"), dict) else {}
                    ended_status = str(data.get("turnStatus") or "")
                if usage_out is not None and str(event.get("type") or "") == "context_usage":
                    data = event.get("data") if isinstance(event.get("data"), dict) else {}
                    used = int(data.get("usedTokens") or 0)
                    if used and not usage_out.get("prompt_tokens"):
                        usage_out["prompt_tokens"] = used
                    elif used and used > int(usage_out.get("prompt_tokens") or 0):
                        usage_out["completion_tokens"] = used - int(
                            usage_out.get("prompt_tokens") or 0
                        )
                piece = _ai_piece(event)
                if piece:
                    yield piece
            if ended_status and ended_status not in ("completed", "success"):
                raise ZhimaError(
                    502,
                    f"芝麻这一轮没有跑完（turnStatus={ended_status}），换个说法或稍后重试",
                )
        finally:
            await _afinish(response)
    finally:
        try:
            await client.post(
                _url(AI_DELETE),
                json={"sessionId": session_id},
                headers=headers,
                timeout=10.0,
            )
        except BaseException:  # noqa: BLE001
            pass


async def _acompat_image_brief(
    access_token: str,
    prompt: str,
    images: list[tuple[str, str, bytes]],
    *,
    client: httpx.AsyncClient,
) -> tuple[str, dict[str, int]]:
    del prompt
    parts: list[dict[str, Any]] = []
    for _filename, mime, blob in _unique_images(images):
        encoded = base64.b64encode(blob).decode("ascii")
        parts.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{mime or _DEFAULT_IMAGE_MIME};base64,{encoded}"
                },
            }
        )
    parts.append({"type": "text", "text": _vision_brief_prompt()})
    payload, usage = await achat(
        access_token,
        {
            "model": VISION_MODELS[0],
            "messages": [{"role": "user", "content": parts}],
            "stream": False,
            "max_tokens": 2048,
        },
        client=client,
    )
    try:
        content = ((payload.get("choices") or [])[0].get("message") or {}).get("content")
    except (IndexError, TypeError, AttributeError):
        content = None
    description = str(content or "").strip()
    if not description:
        raise ZhimaError(502, "qwen 兼容层没有返回图片说明")
    return description, usage


async def _aimage_brief(
    access_token: str,
    model: str,
    prompt: str,
    images: list[tuple[str, str, bytes]],
    *,
    client: httpx.AsyncClient,
) -> tuple[str, dict[str, int]]:
    del prompt
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    parts: list[str] = []
    async for piece in _ai_avision_stream(
        model,
        access_token,
        _vision_brief_prompt(),
        _unique_images(images),
        usage,
        client=client,
    ):
        parts.append(piece)
    description = "".join(parts).strip()
    if not description:
        raise ZhimaError(502, "芝麻视觉通道没有返回图片说明")
    return description, usage


async def _aimage_brief_with_fallback(
    access_token: str,
    requested_model: str,
    prompt: str,
    images: list[tuple[str, str, bytes]],
    *,
    client: httpx.AsyncClient,
) -> tuple[str, dict[str, int], str]:
    unique = _unique_images(images)
    candidates: list[tuple[str, Any]] = [
        (
            "qwen-compat",
            lambda: _acompat_image_brief(access_token, prompt, unique, client=client),
        ),
        (
            "qwen-ai-api",
            lambda: _aimage_brief(
                access_token, VISION_MODELS[0], prompt, unique, client=client
            ),
        ),
        (
            "requested-ai-api",
            lambda: _aimage_brief(access_token, requested_model, prompt, unique, client=client),
        ),
    ]
    errors: list[str] = []
    auth_error: ZhimaError | None = None
    for source, runner in candidates:
        try:
            description, usage = await runner()
            if description.strip():
                return description, usage, source
            errors.append(f"{source}:empty")
        except ZhimaError as exc:
            errors.append(f"{source}:{exc.status}")
            if exc.status in (401, 403) and auth_error is None:
                auth_error = exc
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{source}:{type(exc).__name__}")
    if auth_error is not None:
        raise auth_error
    raise ZhimaError(
        502,
        "图片识别失败（已尝试 qwen 兼容层、qwen /ai-api、原模型 /ai-api）："
        + "; ".join(errors)[:500],
    )


async def _abridge_images_to_text(
    access_token: str,
    body: dict[str, Any],
    prompt: str,
    images: list[tuple[str, str, bytes]],
    *,
    client: httpx.AsyncClient,
) -> tuple[dict[str, Any], dict[str, int]]:
    description, usage, _source = await _aimage_brief_with_fallback(
        access_token, str(body.get("model") or ""), prompt, images, client=client
    )
    bridged = dict(body)
    bridged["messages"] = _inject_image_note(
        _strip_images(body.get("messages") or []), description
    )
    return bridged, usage


class _SseRelay:
    """Stateful OpenAI SSE normalizer shared by the async zhima stream."""

    def __init__(self, model: str, vision_usage: dict[str, int]) -> None:
        self.buffer = ""
        self.done = False
        self.saw_finish = False
        self.saw_tool_calls = False
        self.usage_merged = False
        self.model_sent = model
        self.vision_usage = vision_usage
        self.stopped = False

    def feed(self, chunk: str) -> list[bytes]:
        self.buffer += chunk
        out: list[bytes] = []
        while "\n" in self.buffer and not self.stopped:
            line, self.buffer = self.buffer.split("\n", 1)
            out.extend(self._line(line.strip()))
        if self.stopped:
            self.buffer = ""
        return out

    def finish(self) -> list[bytes]:
        out: list[bytes] = []
        if not self.done and not self.stopped:
            if not self.saw_finish:
                out.append(
                    _terminal_chunk(
                        self.model_sent,
                        usage=self.vision_usage
                        if self.vision_usage and not self.usage_merged
                        else None,
                        finish_reason="tool_calls" if self.saw_tool_calls else "stop",
                    )
                )
            out.append(b"data: [DONE]\n\n")
        return out

    def _line(self, line: str) -> list[bytes]:
        if not line:
            return []
        text = line[5:].strip() if line.lower().startswith("data:") else line
        if not text:
            return []
        if text == "[DONE]":
            out: list[bytes] = []
            if not self.done:
                self.done = True
                if not self.saw_finish:
                    out.append(
                        _terminal_chunk(
                            self.model_sent,
                            usage=self.vision_usage
                            if self.vision_usage and not self.usage_merged
                            else None,
                            finish_reason="tool_calls" if self.saw_tool_calls else "stop",
                        )
                    )
                out.append(b"data: [DONE]\n\n")
            return out
        try:
            obj = json.loads(text)
        except ValueError:
            return []
        if isinstance(obj, dict) and obj.get("error") and "choices" not in obj:
            self.done = True
            self.stopped = True
            return [
                ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode(),
                b"data: [DONE]\n\n",
            ]
        if (
            isinstance(obj, dict)
            and self.vision_usage
            and not self.usage_merged
            and isinstance(obj.get("usage"), dict)
        ):
            for token_key in ("prompt_tokens", "completion_tokens"):
                obj["usage"][token_key] = int(obj["usage"].get(token_key) or 0) + int(
                    self.vision_usage.get(token_key) or 0
                )
            obj["usage"]["total_tokens"] = int(obj["usage"].get("prompt_tokens") or 0) + int(
                obj["usage"].get("completion_tokens") or 0
            )
            self.usage_merged = True
        if isinstance(obj, dict) and "choices" in obj:
            self.model_sent = obj.get("model") or self.model_sent
            choices = obj.get("choices") or []
            if choices and isinstance(choices[0], dict):
                delta = choices[0].get("delta")
                if isinstance(delta, dict) and "reasoning" in delta:
                    delta["reasoning_content"] = delta.pop("reasoning")
                if isinstance(delta, dict) and delta.get("tool_calls"):
                    self.saw_tool_calls = True
                if choices[0].get("finish_reason"):
                    self.saw_finish = True
                    if self.saw_tool_calls and choices[0].get("finish_reason") == "stop":
                        choices[0]["finish_reason"] = "tool_calls"
                    if self.vision_usage and not self.usage_merged:
                        obj["usage"] = {
                            "prompt_tokens": int(self.vision_usage.get("prompt_tokens") or 0),
                            "completion_tokens": int(
                                self.vision_usage.get("completion_tokens") or 0
                            ),
                            "total_tokens": int(self.vision_usage.get("prompt_tokens") or 0)
                            + int(self.vision_usage.get("completion_tokens") or 0),
                        }
                        self.usage_merged = True
            return [("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode()]
        piece = _delta_text(obj)
        out = {
            "id": "chatcmpl-" + uuid.uuid4().hex[:12],
            "object": "chat.completion.chunk",
            "created": int(time.time()),
            "model": self.model_sent,
            "choices": [
                {
                    "index": 0,
                    "delta": {"content": piece} if piece else {},
                    "finish_reason": None,
                }
            ],
        }
        return [("data: " + json.dumps(out, ensure_ascii=False) + "\n\n").encode()]


def _parse_chat_response(
    raw: str,
    call_model: str,
    vision_usage: dict[str, int],
) -> tuple[dict[str, Any], dict[str, int]]:
    content: list[str] = []
    reasoning: list[str] = []
    tool_calls: dict[int, dict[str, Any]] = {}
    finish_reason: str | None = None
    tokens = {"prompt_tokens": 0, "completion_tokens": 0}
    model = call_model
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith(":"):
            continue
        text = line[5:].strip() if line.lower().startswith("data:") else line
        if not text or text == "[DONE]":
            continue
        try:
            obj = json.loads(text)
        except ValueError:
            content.append(text)
            continue
        if not isinstance(obj, dict):
            continue
        model = obj.get("model") or model
        usage = obj.get("usage")
        if isinstance(usage, dict):
            if usage.get("prompt_tokens") is not None:
                tokens["prompt_tokens"] = int(usage.get("prompt_tokens") or 0)
            if usage.get("completion_tokens") is not None:
                tokens["completion_tokens"] = int(usage.get("completion_tokens") or 0)
        if obj.get("choices"):
            choice = obj["choices"][0]
            if choice.get("finish_reason"):
                finish_reason = choice["finish_reason"]
            delta = choice.get("delta") or choice.get("message") or {}
            if isinstance(delta, dict):
                if delta.get("reasoning_content") or delta.get("reasoning"):
                    reasoning.append(
                        str(delta.get("reasoning_content") or delta.get("reasoning"))
                    )
                if delta.get("content"):
                    content.append(str(delta["content"]))
                _merge_tool_calls(tool_calls, delta.get("tool_calls"))
        else:
            piece = _delta_text(obj)
            if piece:
                content.append(piece)

    calls = [tool_calls[index] for index in sorted(tool_calls)]
    for call in calls:
        if not call.get("id"):
            call["id"] = "call_" + uuid.uuid4().hex[:12]
    message: dict[str, Any] = {
        "role": "assistant",
        "content": "".join(content) or (None if calls else ""),
    }
    if calls:
        message["tool_calls"] = calls
    if reasoning and not message["content"]:
        message["content"] = "".join(reasoning)
    elif reasoning:
        message["reasoning_content"] = "".join(reasoning)
    for token_key in ("prompt_tokens", "completion_tokens"):
        tokens[token_key] += int(vision_usage.get(token_key) or 0)
    final_finish = finish_reason or ("tool_calls" if calls else "stop")
    if calls and final_finish in {"stop", "end_turn"}:
        final_finish = "tool_calls"
    payload = {
        "id": "chatcmpl-" + uuid.uuid4().hex[:12],
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{
            "index": 0,
            "message": message,
            "finish_reason": final_finish,
        }],
        "usage": {
            "prompt_tokens": tokens["prompt_tokens"],
            "completion_tokens": tokens["completion_tokens"],
            "total_tokens": tokens["prompt_tokens"] + tokens["completion_tokens"],
        },
    }
    return payload, tokens


async def astream_vision(
    access_token: str,
    model: str,
    prompt: str,
    images: list[tuple[str, str, bytes]],
    *,
    client: httpx.AsyncClient,
) -> AsyncIterator[bytes]:
    resolved_model = str(model or "")
    chunk_id = "chatcmpl-" + uuid.uuid4().hex[:12]

    def frame(choices: list[dict[str, Any]], **extra: Any) -> bytes:
        payload = {
            "id": chunk_id,
            "object": "chat.completion.chunk",
            "created": int(time.time()),
            "model": resolved_model,
            "choices": choices,
        }
        payload.update(extra)
        return ("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode()

    usage_acc = {"prompt_tokens": 0, "completion_tokens": 0}
    inner = _ai_avision_stream(
        resolved_model, access_token, prompt, images, usage_acc, client=client
    )
    try:
        try:
            first_piece = await anext(inner)
        except StopAsyncIteration:
            first_piece = None
        except ZhimaError as exc:
            if exc.status in (401, 403):
                raise
            yield (
                "data: "
                + json.dumps(
                    {"error": {"message": exc.message, "type": "upstream", "code": exc.status}},
                    ensure_ascii=False,
                )
                + "\n\n"
            ).encode()
            yield b"data: [DONE]\n\n"
            return
        except Exception as exc:  # noqa: BLE001
            yield (
                "data: "
                + json.dumps(
                    {"error": {"message": f"芝麻会话式接口中断：{exc!r}", "type": "upstream"}},
                    ensure_ascii=False,
                )
                + "\n\n"
            ).encode()
            yield b"data: [DONE]\n\n"
            return
        yield frame(
            [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}]
        )
        try:
            if first_piece is not None:
                yield frame(
                    [{"index": 0, "delta": {"content": first_piece}, "finish_reason": None}]
                )
            async for piece in inner:
                yield frame(
                    [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]
                )
        except ZhimaError as exc:
            yield (
                "data: "
                + json.dumps(
                    {"error": {"message": exc.message, "type": "upstream", "code": exc.status}},
                    ensure_ascii=False,
                )
                + "\n\n"
            ).encode()
            yield b"data: [DONE]\n\n"
            return
        except Exception as exc:  # noqa: BLE001
            yield (
                "data: "
                + json.dumps(
                    {"error": {"message": f"芝麻会话式接口中断：{exc!r}", "type": "upstream"}},
                    ensure_ascii=False,
                )
                + "\n\n"
            ).encode()
            yield b"data: [DONE]\n\n"
            return
        yield frame(
            [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            usage={
                "prompt_tokens": usage_acc["prompt_tokens"],
                "completion_tokens": usage_acc["completion_tokens"],
                "total_tokens": usage_acc["prompt_tokens"] + usage_acc["completion_tokens"],
            },
        )
        yield b"data: [DONE]\n\n"
    finally:
        try:
            await inner.aclose()
        except BaseException:  # noqa: BLE001
            pass


async def astream(
    access_token: str,
    body: dict[str, Any],
    *,
    client: httpx.AsyncClient,
) -> AsyncIterator[bytes]:
    """Async streaming forward preserving the sync stream() wire semantics."""
    await _ensure_cookies_async()
    await _chat_gate_async(access_token)
    client = _entry_client(client)
    requested = str(body.get("model") or "")
    prompt, images = await acollect_images(body.get("messages") or [], client=client)
    vision_usage: dict[str, int] = {}
    if images and needs_ai_api(requested):
        if _has_tool_contract(body):
            body, vision_usage = await _abridge_images_to_text(
                access_token, body, prompt, images, client=client
            )
        else:
            async for piece in astream_vision(
                access_token, requested, prompt, images, client=client
            ):
                yield piece
            return
    call = await _aprepare(body, access_token, client=client)
    response = await _apost_chat(access_token, call, client=client)
    try:
        if response.status_code in (401, 403):
            raise ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")
        if response.status_code != 200:
            detail = ""
            try:
                detail = (await response.aread()).decode("utf-8", "replace")[:200]
            except Exception:  # noqa: BLE001
                pass
            raise _vision_hint(detail, requested) or ZhimaError(
                response.status_code, f"上游返回 HTTP {response.status_code}：{detail}"
            )
        content_type = (response.headers.get("content-type") or "").lower()
        if "event-stream" not in content_type:
            raw = (await response.aread()).decode("utf-8", "replace")
            business = _business_error(raw)
            if business:
                raise _vision_hint(business, requested) or ZhimaError(502, business)
            raise ZhimaError(502, f"上游没有返回事件流：{raw[:200]}")
        relay = _SseRelay(str(call.get("model") or ""), vision_usage)
        async for chunk in response.aiter_text():
            for block in relay.feed(chunk):
                yield block
            if relay.stopped:
                return
        for block in relay.finish():
            yield block
    finally:
        await _afinish(response)


async def achat(
    access_token: str,
    body: dict[str, Any],
    *,
    client: httpx.AsyncClient,
) -> tuple[dict[str, Any], dict[str, int]]:
    """Async non-streaming path: read upstream SSE and assemble OpenAI JSON."""
    await _ensure_cookies_async()
    await _chat_gate_async(access_token)
    client = _entry_client(client)
    requested = str(body.get("model") or "")
    prompt, images = await acollect_images(body.get("messages") or [], client=client)
    vision_usage: dict[str, int] = {}
    if images and needs_ai_api(requested):
        if _has_tool_contract(body):
            body, vision_usage = await _abridge_images_to_text(
                access_token, body, prompt, images, client=client
            )
        else:
            tokens = {"prompt_tokens": 0, "completion_tokens": 0}
            parts: list[str] = []
            async for piece in _ai_avision_stream(
                requested, access_token, prompt, images, tokens, client=client
            ):
                parts.append(piece)
            text = "".join(parts)
            payload = {
                "id": "chatcmpl-" + uuid.uuid4().hex[:12],
                "object": "chat.completion",
                "created": int(time.time()),
                "model": requested,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": text},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": tokens["prompt_tokens"],
                    "completion_tokens": tokens["completion_tokens"],
                    "total_tokens": tokens["prompt_tokens"] + tokens["completion_tokens"],
                },
            }
            return payload, tokens
    call = await _aprepare(body, access_token, client=client)
    call["stream"] = True
    response = await _apost_chat(access_token, call, client=client)
    try:
        if response.status_code in (401, 403):
            raise ZhimaError(401, "芝麻会话已过期，请重新用手机号登录", kind="auth")
        if response.status_code != 200:
            detail = ""
            try:
                detail = (await response.aread()).decode("utf-8", "replace")[:200]
            except Exception:  # noqa: BLE001
                pass
            raise _vision_hint(detail, requested) or ZhimaError(
                response.status_code, f"上游返回 HTTP {response.status_code}：{detail}"
            )
        raw = (await response.aread()).decode("utf-8", "replace")
    finally:
        await _afinish(response)
    business = _business_error(raw)
    if business:
        raise _vision_hint(business, requested) or ZhimaError(502, business)
    return _parse_chat_response(raw, str(call.get("model") or ""), vision_usage)


__all__ = [
    "PLATFORM_ID",
    "ZhimaError",
    "achat",
    "acollect_images",
    "amodel_alias",
    "arefresh",
    "astream",
    "astream_vision",
    "chat",
    "collect_images",
    "login",
    "model_alias",
    "models",
    "needs_ai_api",
    "refresh",
    "send_sms",
    "stream",
    "stream_vision",
]
