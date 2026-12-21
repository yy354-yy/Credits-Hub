"""MiniMax Code CN real adapter: device-code login, check-in status, credits.

Protocol facts (hosts, form fields, grant types, endpoints, response fields) were
read from the MIT reference ``margrop/wrong-notebook``
(``src/lib/minimax-code/{api,auth,checkin,constants,status,store}.ts``). Only
protocol facts were used; no reference code was copied. The reference calls the
business API with just ``Authorization: Bearer`` + ``Accept: application/json``:
no ``yy`` / ``x-signature`` signing is needed, so the old "offline only" branch
is gone.

Flow (RFC 8628 device authorization + S256 PKCE):

* ``POST {account}/oauth2/device/code`` -> device_code / user_code / URL
* ``POST {account}/oauth2/token`` (device grant) -> pending / tokens / errors
* ``POST {account}/oauth2/token`` (refresh grant) -> new tokens; the refresh
  token rotates once, so the caller must persist the new value immediately.

M21h (owner, 2026-12-17 18:3x): ``CHECKIN_CLAIM`` is advertised as well, so the
hub can really claim the daily reward instead of sending the owner to the
client. :func:`fetch_credits` stays implemented-but-unadvertised: the platform
publishes no verified ``BALANCE_READ`` contract yet.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import httpx

from ..core.clock import now_ts
from ..core.errors import UnsupportedOperation
from .livebase import (
    AuthRejected,
    BalanceRead,
    Claim,
    Probe,
    as_text,
    client,
    json_of,
)

PLATFORM_ID = "minimax_cn"
BALANCE_UNIT = "minimax_points"

logger = logging.getLogger("hub.minimax")

ACCOUNT_BASE = "https://account.minimax.cn"
AGENT_BASE = "https://agent.minimax.cn"
DEVICE_CODE_URL = f"{ACCOUNT_BASE}/oauth2/device/code"
TOKEN_URL = f"{ACCOUNT_BASE}/oauth2/token"

CLIENT_ID = "mcode-public"
SCOPE = "agent.default"
AUDIENCE = "agent-backend"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"

# The official client settles sign-in in Beijing time.
SIGNIN_QUERY = "timezone_offset=28800&is_desktop=1&client=desktop"

PROFILE_PATH = "/matrix/api/v1/user/profile"
CREDITS_PATH = "/matrix/api/v1/commerce/get_membership_info"
SIGNIN_STATUS_PATH = f"/minimax-cloud/api/v1/signin/status?{SIGNIN_QUERY}"
SIGNIN_CLAIM_PATH = f"/minimax-cloud/api/v1/signin/claim?{SIGNIN_QUERY}"

DEFAULT_TOKEN_EXPIRES_IN = 3600
MIN_DEVICE_TTL_SECONDS = 60
MIN_POLL_INTERVAL_MS = 2000

UPSTREAM_UNAVAILABLE = "MiniMax 接口暂时不可用，请稍后重试"


class UpstreamError(Exception):
    """A non-auth upstream failure; the message is user-safe and never secret."""


@dataclass(frozen=True)
class Pending:
    """The user has not authorized yet; keep polling."""


@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str | None
    expires_at: int


@dataclass(frozen=True)
class Expired:
    """The device code itself expired."""


@dataclass(frozen=True)
class Denied:
    """The user refused on the authorization page."""


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _expires_at(expires_in: object) -> int:
    try:
        seconds = int(expires_in)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        seconds = 0
    if seconds <= 0:
        seconds = DEFAULT_TOKEN_EXPIRES_IN
    return now_ts() + seconds


def _form_headers() -> dict[str, str]:
    return {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }


def _redirect_allowed(url: str, agent_base: str) -> bool:
    """只跟随同一套 MiniMax 官方域名下的 https 重定向。

    国际版实测：``GET https://agent.minimax.io/matrix/api/v1/user/profile`` 带
    合法 Bearer 时回 **307**（网关把请求导到真正的业务主机），而 ``client()``
    按契约不自动跟随重定向，于是被当成失败——业主看到的就是「无法读取 MiniMax
    账号资料」。这里显式跟一次，但域名必须仍在 MiniMax 官方域内。
    """
    try:
        parsed = httpx.URL(url)
    except Exception:  # noqa: BLE001 - 解析不了就不跟
        return False
    if parsed.scheme != "https":
        return False
    host = (parsed.host or "").lower()
    base_host = (httpx.URL(agent_base).host or "").lower()
    allowed = (".minimax.io", ".minimax.cn", ".minimaxi.com")
    return host == base_host or host.endswith(allowed)


def _agent_call(
    http: httpx.Client,
    token: str,
    method: str,
    path: str,
    *,
    body: dict | None = None,
    agent_base: str = AGENT_BASE,
) -> dict:
    """Call one business endpoint and enforce ``base_resp.status_code == 0``."""
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    kwargs: dict = {"headers": headers, "follow_redirects": False}
    if body is not None:
        headers["Content-Type"] = "application/json"
        kwargs["json"] = body
    url = f"{agent_base}{path}"
    try:
        response = http.request(method, url, **kwargs)
        hop = 0
        while response.status_code in (301, 302, 303, 307, 308) and hop < 3:
            location = response.headers.get("location") or ""
            target = str(httpx.URL(url).join(location))
            if not _redirect_allowed(target, agent_base):
                raise UpstreamError("MiniMax 接口返回了意外的跳转地址")
            logger.info(
                "minimax redirect %s %s -> %s", method, url, target
            )  # host+path only, never the token
            url = target
            # 307/308 保留方法与 body；其余按 GET 重放，避免把 POST 体送到未知端点。
            next_method = method if response.status_code in (307, 308) else "GET"
            response = http.request(next_method, url, **kwargs)
            hop += 1
    except httpx.HTTPError as exc:
        raise UpstreamError("MiniMax 网络不可达，请稍后重试") from exc
    if response.status_code in (401, 403):
        raise AuthRejected("MiniMax token rejected")
    if response.status_code != 200:
        raise UpstreamError(UPSTREAM_UNAVAILABLE)
    payload = json_of(response)
    if not isinstance(payload, dict):
        raise UpstreamError("MiniMax 返回的不是有效 JSON")
    base = payload.get("base_resp")
    code = base.get("status_code") if isinstance(base, dict) else None
    if code != 0:
        # Never surface the raw upstream message (may carry request internals).
        raise UpstreamError("MiniMax 接口返回异常状态")
    return payload


# --------------------------------------------------------------------------- #
# device-code login (RFC 8628 + S256 PKCE)
# --------------------------------------------------------------------------- #
def start_device_login(
    transport: httpx.BaseTransport | None = None,
    *,
    account_base: str = ACCOUNT_BASE,
) -> dict:
    """Start a device-code login; returns polling/display data (never a token).

    ``account_base`` 让国际版复用同一套 RFC 8628 流程（``account.minimax.io``）：
    协议、参数、返回字段都一样，只有主机不同。
    """
    verifier = _b64url(secrets.token_bytes(32))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    form = {
        "client_id": CLIENT_ID,
        "scope": SCOPE,
        "audience": AUDIENCE,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    device_code_url = f"{account_base.rstrip('/')}/oauth2/device/code"
    try:
        with client(transport, timeout=30.0) as http:
            response = http.post(device_code_url, data=form, headers=_form_headers())
    except httpx.HTTPError as exc:
        raise UpstreamError("MiniMax 授权服务暂时不可用，请稍后重试") from exc
    body = json_of(response)
    if response.status_code != 200 or not isinstance(body, dict):
        raise UpstreamError("MiniMax 授权服务暂时不可用，请稍后重试")
    device_code = as_text(body, "device_code")
    user_code = as_text(body, "user_code")
    auth_url = as_text(body, "verification_uri_complete")
    if not device_code or not auth_url:
        raise UpstreamError("MiniMax 授权服务返回的数据不完整")
    if not auth_url.startswith("https://"):
        raise UpstreamError("MiniMax 返回的授权地址不是 https，已拒绝")
    try:
        expires_seconds = max(MIN_DEVICE_TTL_SECONDS, int(body.get("expires_in") or 300))
    except (TypeError, ValueError):
        expires_seconds = 300
    try:
        interval_ms = max(MIN_POLL_INTERVAL_MS, int(body.get("interval") or 3) * 1000)
    except (TypeError, ValueError):
        interval_ms = 3000
    return {
        "device_code": device_code,
        "user_code": user_code,
        "auth_url": auth_url,
        "verifier": verifier,
        "expires_at": now_ts() + expires_seconds,
        "interval_ms": interval_ms,
        "state": "PENDING",
    }


def poll_device_login(
    record: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    account_base: str = ACCOUNT_BASE,
) -> Pending | Tokens | Expired | Denied:
    """Poll the token endpoint once for a pending device login."""
    form = {
        "grant_type": DEVICE_GRANT,
        "device_code": str(record.get("device_code") or ""),
        "client_id": CLIENT_ID,
        "code_verifier": str(record.get("verifier") or ""),
    }
    token_url = f"{account_base.rstrip('/')}/oauth2/token"
    try:
        with client(transport, timeout=30.0) as http:
            response = http.post(token_url, data=form, headers=_form_headers())
    except httpx.HTTPError as exc:
        raise UpstreamError("MiniMax 授权服务暂时不可用，请稍后重试") from exc
    body = json_of(response)
    data = body if isinstance(body, dict) else {}
    error = data.get("error")
    if error in ("authorization_pending", "slow_down"):
        return Pending()
    if error == "expired_token":
        return Expired()
    if error == "access_denied":
        return Denied()
    if response.status_code != 200:
        raise UpstreamError("MiniMax 授权服务返回异常")
    access = as_text(data, "access_token")
    if not access:
        raise UpstreamError("MiniMax 授权服务返回的数据不完整")
    # 只记字段名（绝不记值）：国际版是否能从 token 响应里直接拿到稳定账号 id，
    # 决定了 profile 读不到时能不能照样建档。
    logger.info("minimax token response fields: %s", ",".join(sorted(data.keys())))
    return Tokens(
        access_token=access,
        refresh_token=as_text(data, "refresh_token"),
        expires_at=_expires_at(data.get("expires_in")),
    )


# --------------------------------------------------------------------------- #
# refresh (one-shot rotation; caller persists the new value at once)
# --------------------------------------------------------------------------- #
def refresh(
    record: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    account_base: str = ACCOUNT_BASE,
) -> dict | None:
    refresh_token = record.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        return None
    form = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": CLIENT_ID,
        "scope": SCOPE,
        "audience": AUDIENCE,
    }
    token_url = f"{account_base.rstrip('/')}/oauth2/token"
    try:
        with client(transport, timeout=30.0) as http:
            response = http.post(token_url, data=form, headers=_form_headers())
    except httpx.HTTPError:
        return None
    if response.status_code in (400, 401):
        raise AuthRejected("MiniMax refresh rejected")
    if response.status_code != 200:
        return None
    body = json_of(response)
    access = as_text(body, "access_token")
    if not access:
        return None
    return {
        "access_token": access,
        "refresh_token": as_text(body, "refresh_token") or refresh_token,
        "expires_at": _expires_at(
            body.get("expires_in") if isinstance(body, dict) else None
        ),
    }


# --------------------------------------------------------------------------- #
# business reads
# --------------------------------------------------------------------------- #
def fetch_profile(
    token: str,
    transport: httpx.BaseTransport | None = None,
    *,
    agent_base: str = AGENT_BASE,
) -> dict:
    with client(transport) as http:
        # agent_base 是主机参数：国际版（minimax_intl）必须打 agent.minimax.io，
        # 漏传就会拿国际版 token 去问国内版 agent.minimax.cn（401），
        # 之前国际版「授权成功后立刻失败」就是这个原因。
        data = _agent_call(http, token, "GET", PROFILE_PATH, agent_base=agent_base)
    uid = as_text(data, "user_id", "userId")
    if not uid:
        raise UpstreamError("MiniMax 资料接口缺少账号标识")
    return {
        "uid": uid,
        "nickname": as_text(data, "user_name", "nickname", "name"),
        "email": as_text(data, "email"),
    }


def fetch_checkin_status(
    token: str,
    transport: httpx.BaseTransport | None = None,
    *,
    agent_base: str = AGENT_BASE,
    signin_query: str = SIGNIN_QUERY,
) -> dict | None:
    """Today's sign-in record, or ``None`` when the API has no today entry."""
    path = f"/minimax-cloud/api/v1/signin/status?{signin_query}"
    with client(transport) as http:
        data = _agent_call(http, token, "GET", path, agent_base=agent_base)
    payload = data.get("data")
    days = payload.get("days") if isinstance(payload, dict) else None
    today = None
    for day in days or []:
        if isinstance(day, dict) and day.get("is_today") is True:
            today = day
            break
    if today is None:
        return None
    return {
        # status 3 == already claimed today
        "checked": today.get("status") == 3,
        "streak_days": _int(today.get("day_no")),
        "points": _int(today.get("points")),
        "bonus_points": _int(today.get("bonus_points")),
    }


def claim_checkin(
    token: str,
    transport: httpx.BaseTransport | None = None,
    *,
    agent_base: str = AGENT_BASE,
    signin_query: str = SIGNIN_QUERY,
) -> dict:
    path = f"/minimax-cloud/api/v1/signin/claim?{signin_query}"
    with client(transport) as http:
        data = _agent_call(http, token, "POST", path, agent_base=agent_base)
    payload = data.get("data")
    result = payload if isinstance(payload, dict) else {}
    return {
        # claim_result 2 == already claimed today
        "status": "already" if result.get("claim_result") == 2 else "claimed",
        "points": _int(result.get("points")),
        "streak_days": _int(result.get("day_no")),
    }


def _int(value: object) -> int:
    try:
        if isinstance(value, bool) or value is None:
            return 0
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def _amount(value: object) -> Decimal:
    if value is None or isinstance(value, bool):
        base = Decimal(0)
    else:
        try:
            base = Decimal(str(value))
        except (InvalidOperation, ValueError):
            base = Decimal(0)
    return base.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fetch_credits(
    token: str,
    transport: httpx.BaseTransport | None = None,
    *,
    agent_base: str = AGENT_BASE,
    credits_path: str = CREDITS_PATH,
) -> dict:
    """Membership credits; two decimals, with the reference field fallbacks."""
    with client(transport) as http:
        data = _agent_call(http, token, "POST", credits_path, body={}, agent_base=agent_base)
    summary = data.get("op_credit_summary")
    summary = summary if isinstance(summary, dict) else {}
    total_raw = summary.get("total_remaining_amount")
    if total_raw is None:
        total_raw = data.get("total_remains_credit")
    plan = data.get("plan_name")
    if not isinstance(plan, str) or not plan:
        plan = "Pro" if data.get("is_pro_builder") else None
    return {
        "total": _amount(total_raw),
        "free": _amount(summary.get("free_remaining_amount")),
        "purchased": _amount(summary.get("purchased_remaining_amount")),
        "plan": plan,
    }


# --------------------------------------------------------------------------- #
# executor-facing operations
# --------------------------------------------------------------------------- #
def probe(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    now: int | None = None,
) -> Probe:
    """Read today's sign-in status; never fakes a result on failure."""
    if platform_id != PLATFORM_ID:
        raise UnsupportedOperation("该平台暂无 MiniMax 探测实现")
    token = auth.get("access_token")
    if not token or not auth.get("uid"):
        return Probe("AUTH_REQUIRED", safe_reason="MiniMax 登录态缺少 token 或账号标识")
    try:
        status = fetch_checkin_status(token, transport)
    except AuthRejected:
        return Probe("AUTH_REQUIRED", 401, "MiniMax 登录态已失效，请重新登录")
    except UpstreamError:
        return Probe("NEEDS_HUMAN", safe_reason="MiniMax 签到状态查询失败，请稍后重试")
    if status is not None and status["checked"]:
        return Probe(
            "SUCCESS",
            200,
            eligibility="ELIGIBLE",
            active=True,
            claimed_today=True,
            safe_reason="今天已签到",
        )
    # No today entry (the reference returns null) means "not signed in yet".
    return Probe(
        "SUCCESS",
        200,
        eligibility="ELIGIBLE",
        active=True,
        claimed_today=False,
        safe_reason="今日未签到",
    )


def claim(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    now: int | None = None,
) -> Claim:
    """Claim today's reward (``POST /minimax-cloud/api/v1/signin/claim``).

    ``claim_result == 2`` means the platform already credited today, which is an
    ``ALREADY`` outcome and never a second reward.
    """
    if platform_id != PLATFORM_ID:
        raise UnsupportedOperation("该平台暂无 MiniMax 签到实现")
    token = auth.get("access_token")
    if not token or not auth.get("uid"):
        return Claim("AUTH_REQUIRED", safe_reason="MiniMax 登录态缺少 token 或账号标识")
    try:
        result = claim_checkin(token, transport)
    except AuthRejected:
        return Claim("AUTH_REQUIRED", 401, "MiniMax 登录态已失效，请重新登录")
    except UpstreamError:
        return Claim("NEEDS_HUMAN", safe_reason="MiniMax 签到领取失败，请稍后重试")
    if result["status"] == "already":
        return Claim("ALREADY", 200, safe_reason="今天已签到")
    return Claim("SUCCESS", 200, credit=str(result["points"]))


def supports_balance() -> bool:
    # M23: 余额读取是真的接上的（``fetch_credits`` 打
    # ``POST /matrix/api/v1/commerce/get_membership_info``，同一套 Bearer 鉴权），
    # 所以 ``BALANCE_READ`` 已声明；读到的只是「剩余」，不编造总量。
    return True


def balance(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
) -> BalanceRead:
    """Read MiniMax credits (read-only).

    ``op_credit_summary.total_remaining_amount`` 是「当前还能用的积分」，
    旧接口用 ``total_remains_credit``；两者都没有就返回失败，不假造 0。
    """
    if platform_id != PLATFORM_ID:
        raise UnsupportedOperation("该平台暂无 MiniMax 余额实现")
    token = auth.get("access_token")
    if not token or not auth.get("uid"):
        return BalanceRead(
            "AUTH_REQUIRED",
            BALANCE_UNIT,
            safe_reason="MiniMax 登录态缺少 token 或账号标识",
        )
    if auth.get("access_expires_at") and int(auth["access_expires_at"]) <= now_ts():
        return BalanceRead(
            "AUTH_REQUIRED", BALANCE_UNIT, 401, "MiniMax 登录态已过期，请重新登录"
        )
    try:
        credits = fetch_credits(token, transport)
    except AuthRejected:
        return BalanceRead(
            "AUTH_REQUIRED", BALANCE_UNIT, 401, "MiniMax 登录态已失效，请重新登录"
        )
    except UpstreamError:
        return BalanceRead(
            "RETRY_WAIT", BALANCE_UNIT, safe_reason=UPSTREAM_UNAVAILABLE, retry_after=60
        )
    return BalanceRead(
        "SUCCESS",
        BALANCE_UNIT,
        http_status=200,
        remaining=credits["total"],
        total=None,
        completeness="EXACT",
        observed_at=now_ts(),
    )


# --------------------------------------------------------------------------- #
# IMPORT parsing (kept working; a pasted auth-store export)
# --------------------------------------------------------------------------- #
def _jwt_uid(token: str) -> str | None:
    parts = token.split(".")
    if len(parts) < 2:
        return None
    try:
        raw = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")))
    except (ValueError, UnicodeError):
        return None
    if not isinstance(payload, dict):
        return None
    for key in ("uid", "user_id", "sub", "realUserID"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, int):
            return str(value)
    return None


def _record_from(document: dict) -> dict | None:
    records = document.get("records")
    if isinstance(records, dict):
        best: tuple[int, dict] | None = None
        for _key, value in records.items():
            if not isinstance(value, dict):
                continue
            token = value.get("accessToken") or value.get("access_token")
            if not isinstance(token, str) or not token:
                continue
            expires = value.get("expiresAtMs") or 0
            try:
                expires = int(expires)
            except (TypeError, ValueError):
                expires = 0
            if best is None or expires >= best[0]:
                best = (expires, value)
        return best[1] if best else None
    return document


def parse_import(raw: str) -> dict:
    """Parse a pasted MiniMax login-state JSON into a storable credential.

    Raises ``ValueError`` with a user-safe message; never echoes token material.
    """
    try:
        document = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("这不是有效的 MiniMax 登录态文件，请重新导出") from exc
    if not isinstance(document, dict):
        raise ValueError("这不是有效的 MiniMax 登录态文件，请重新导出")
    record = _record_from(document)
    if not isinstance(record, dict):
        raise ValueError("这不是有效的 MiniMax 登录态文件，请重新导出")
    token = record.get("accessToken") or record.get("access_token") or record.get("token")
    if not isinstance(token, str) or not token.strip():
        raise ValueError("这不是有效的 MiniMax 登录态文件，请重新导出")
    token = token.strip()
    user = document.get("user") if isinstance(document.get("user"), dict) else None
    uid = (
        as_text(record, "uid", "user_id", "userId", "realUserID", "userID")
        or as_text(document, "uid", "user_id", "userId", "realUserID", "userID")
        or as_text(user, "realUserID", "userID", "user_id", "userId")
        or _jwt_uid(token)
    )
    if not uid:
        raise ValueError("这不是有效的 MiniMax 登录态文件，请重新导出")
    expires_at_ms = 0
    for key in ("expiresAtMs", "expires_at_ms"):
        try:
            expires_at_ms = int(record.get(key) or 0)
        except (TypeError, ValueError):
            expires_at_ms = 0
        if expires_at_ms:
            break
    refresh = record.get("refreshToken") or record.get("refresh_token")
    return {
        "access_token": token,
        "refresh_token": refresh if isinstance(refresh, str) and refresh else None,
        "uid": uid,
        "nickname": as_text(record, "nickname", "name")
        or as_text(document, "nickname", "name"),
        "email": as_text(record, "email") or as_text(document, "email"),
        "expires_at": (expires_at_ms // 1000) if expires_at_ms else None,
        "token_kind": "MMOAT" if token.startswith("mmoat_") else "JWT",
        "kind": "IMPORT",
        "region": "CN",
    }
