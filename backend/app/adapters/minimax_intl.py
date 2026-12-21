"""MiniMax Code 国际版（``minimax_intl``）适配器。

与国内版共用同一套业务协议，但**主机与凭据域完全隔离**：

============  ==============================  ============================
项目           国内版 (minimax_cn)             国际版 (minimax_intl)
============  ==============================  ============================
授权主机       account.minimax.cn              account.minimax.io
业务主机       agent.minimax.cn                agent.minimax.io
签到时区参数   ``timezone_offset=28800``        ``timezone_id``（IANA）
============  ==============================  ============================

授权与积分查询使用国际站 .io 域名。资料接口作为兼容回退，可能返回重定向。
签到查询未返回当天记录时，活动资格未知。

能力边界（按方案文件 §4「未验证能力默认关闭」）：

* ``DEVICE_CODE`` —— 网页授权（打开 ``account.minimax.io/oauth-authorize``
  输入 code），与国内版同一套 RFC 8628 + S256 PKCE；2026-12-18 实测设备码接口
  用同一个 public client 就能签发，所以国际版也是「点一下跳网页登录」；
* ``IMPORT`` —— 备选：粘贴登录态导出；
* ``VALIDATE`` + ``CHECKIN_STATUS`` —— 真的打 ``GET /minimax-cloud/api/v1/signin/status``；
* **不声明** ``CHECKIN_CLAIM``：领取未实测，先不假装能领；
* **不声明** ``BALANCE_READ``：国际版的积分字段未核实（方案文件只给了
  ``/minimax-cloud/api/v1/credit/details`` 的路径，没给可用字段），读不到就不摆出来。
"""
from __future__ import annotations

import httpx

from ..core.clock import now_ts
from ..core.errors import UnsupportedOperation
from . import minimax_real
from .livebase import (
    AuthRejected,
    as_text,
    BalanceRead,
    Claim,
    Probe,
    client,
    json_of,
)

PLATFORM_ID = "minimax_intl"
UNIT = "minimax_points"

ACCOUNT_BASE = "https://account.minimax.io"
AGENT_BASE = "https://agent.minimax.io"
# 国际版的业务 API 只有 `/minimax-cloud/api/v1/*` 一族（实测：signin/status 与
# credit/details 存在并做 token 校验，`/matrix/api/v1/*` 在 .io 上只有一条把请求
# 307 甩到 `.com` 的遗留代理，而 `.com` 不认 `.io` 的 token → 401）。
# 所以 profile 走 `minimax-cloud` 这套，别再碰 matrix 路由。
CREDIT_DETAILS_PATH = "/minimax-cloud/api/v1/credit/details"
_UID_KEYS = ("user_id", "userId", "uid", "account_id", "accountId", "user_unique_id")

# 国际版按 IANA 时区名判定「今天」；默认北京，账号时区可在 auth 里覆盖。
DEFAULT_TIMEZONE = "Asia/Shanghai"

SIGNIN_STATUS_PATH = "/minimax-cloud/api/v1/signin/status"
SIGNIN_CLAIM_PATH = "/minimax-cloud/api/v1/signin/claim"

UPSTREAM_UNAVAILABLE = "MiniMax 国际版接口暂时不可用，请稍后重试"


class UpstreamError(Exception):
    """Non-auth upstream failure with a user-safe message."""


def signin_query(auth: dict) -> str:
    timezone_name = auth.get("timezone_name")
    name = timezone_name.strip() if isinstance(timezone_name, str) else ""
    return f"timezone_id={name or DEFAULT_TIMEZONE}&is_desktop=1&client=desktop"


def _call(
    http: httpx.Client,
    token: str,
    method: str,
    path: str,
) -> dict:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    try:
        response = http.request(method, f"{AGENT_BASE}{path}", headers=headers)
    except httpx.HTTPError as exc:
        raise UpstreamError(UPSTREAM_UNAVAILABLE) from exc
    if response.status_code in (401, 403):
        raise AuthRejected("MiniMax intl token rejected")
    if response.status_code != 200:
        raise UpstreamError(UPSTREAM_UNAVAILABLE)
    payload = json_of(response)
    if not isinstance(payload, dict):
        raise UpstreamError("MiniMax 国际版返回的不是有效 JSON")
    base = payload.get("base_resp")
    code = base.get("status_code") if isinstance(base, dict) else None
    if code not in (None, 0):
        raise UpstreamError("MiniMax 国际版接口返回异常状态")
    return payload


def fetch_checkin_status(
    token: str,
    transport: httpx.BaseTransport | None = None,
    *,
    query: str = f"timezone_id={DEFAULT_TIMEZONE}&is_desktop=1&client=desktop",
) -> dict | None:
    """`None` 表示上游没有「今天」这一条（无法确认活动或签到情况）。"""
    with client(transport) as http:
        data = _call(http, token, "GET", f"{SIGNIN_STATUS_PATH}?{query}")
    payload = data.get("data")
    days = payload.get("days") if isinstance(payload, dict) else None
    for day in days if isinstance(days, list) else []:
        if isinstance(day, dict) and day.get("is_today") is True:
            return {
                "checked": day.get("status") == 3,
                "streak_days": minimax_real._int(day.get("day_no")),
                "points": minimax_real._int(day.get("points")),
            }
    return None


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
    if platform_id != PLATFORM_ID:
        raise UnsupportedOperation("该平台暂无 MiniMax 国际版探测实现")
    token = auth.get("access_token")
    if not token or not auth.get("uid"):
        return Probe("AUTH_REQUIRED", safe_reason="MiniMax 国际版登录态缺少 token 或账号标识")
    try:
        status = fetch_checkin_status(token, transport, query=signin_query(auth))
    except AuthRejected:
        return Probe("AUTH_REQUIRED", 401, "MiniMax 国际版登录态已失效，请重新登录")
    except UpstreamError:
        return Probe("NEEDS_HUMAN", safe_reason="MiniMax 国际版签到状态查询失败，请稍后重试")
    if status is None:
        return Probe("SUCCESS", 200, eligibility="UNKNOWN", claimed_today=None,
                     safe_reason="国际版未返回今日活动，无法确认签到资格")
    if status["checked"]:
        return Probe(
            "SUCCESS",
            200,
            eligibility="ELIGIBLE",
            active=True,
            claimed_today=True,
            safe_reason="今天已签到",
        )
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
    """国际版领取未实测：不假装成功，直接让用户去客户端领。"""
    raise UnsupportedOperation("MiniMax 国际版的自动领取还没实测，请在官方客户端签到")


def supports_balance() -> bool:
    # 字段未核实，先不声明；`balance()` 保留实现以便核实后打开。
    return False


def balance(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
) -> BalanceRead:
    raise UnsupportedOperation("MiniMax 国际版暂未接入余额查询")


def refresh(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
) -> dict | None:
    """国际版的刷新参数（client_id/scope）未核实，交给用户重新导入登录态。"""
    return None


def parse_import(raw: str) -> dict:
    """复用国内版的登录态解析，只把 region 标成 INTL（凭据不跨域）。"""
    record = minimax_real.parse_import(raw)
    record["region"] = "GLOBAL"
    record["kind"] = "IMPORT"
    return record


# --------------------------------------------------------------------------- #
# device-code login（网页授权）：与国内版同一套 RFC 8628 + S256 PKCE
# --------------------------------------------------------------------------- #
# 实测（2026-12-18）：POST https://account.minimax.io/oauth2/device/code
# 用同一个 public client（mcode-public）就返回 device_code / user_code /
# verification_uri=https://account.minimax.io/oauth-authorize，
# 所以国际版走的是「打开网页输入 code」，不需要用户导 JSON。
Pending = minimax_real.Pending
Tokens = minimax_real.Tokens
Expired = minimax_real.Expired
Denied = minimax_real.Denied
UpstreamError = minimax_real.UpstreamError


def start_device_login(
    transport: httpx.BaseTransport | None = None,
    *,
    account_base: str = ACCOUNT_BASE,
) -> dict:
    return minimax_real.start_device_login(transport, account_base=account_base)


def poll_device_login(
    record: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    account_base: str = ACCOUNT_BASE,
):
    return minimax_real.poll_device_login(
        record, transport, account_base=account_base
    )


def _identity(data: dict) -> dict:
    # Only inspect identity fields, never infer the owner from credit transactions.
    for envelope in (data, data.get("data")):
        if not isinstance(envelope, dict):
            continue
        for item in (envelope, envelope.get("user"), envelope.get("profile"),
                     envelope.get("user_info"), envelope.get("userInfo"), envelope.get("account")):
            if not isinstance(item, dict):
                continue
            for key in _UID_KEYS:
                value = item.get(key)
                if type(value) in (str, int) and str(value).strip():
                    return {
                        "uid": str(value).strip(),
                        "nickname": as_text(item, "user_name", "nickname", "name", "display_name"),
                        "email": as_text(item, "email", "email_address"),
                    }
    raise UpstreamError("国际版未返回可核实的账号标识")


def fetch_identity(token: str, transport: httpx.BaseTransport | None = None) -> dict:
    with client(transport) as http:
        return _identity(_call(http, token, "GET", CREDIT_DETAILS_PATH))


def fetch_profile(token: str, transport: httpx.BaseTransport | None = None, *,
                  agent_base: str = AGENT_BASE) -> dict:
    try:
        return fetch_identity(token, transport)
    except (AuthRejected, UpstreamError) as first:
        try:
            with client(transport) as http:
                data = minimax_real._agent_call(
                    http, token, "GET", minimax_real.PROFILE_PATH, agent_base=agent_base
                )
            return _identity(data)
        except (AuthRejected, UpstreamError):
            raise first


def supports_device_login() -> bool:
    return True


def mask(record: dict) -> dict:
    """给界面用的脱敏视图（永不返回 token）。"""
    uid = str(record.get("uid") or "")
    return {
        "uid": (uid[:2] + "…" + uid[-2:]) if len(uid) > 8 else uid,
        "nickname": record.get("nickname"),
        "email": record.get("email"),
        "access_expires_at": record.get("expires_at"),
        "now": now_ts(),
    }


__all__ = [
    "ACCOUNT_BASE",
    "AGENT_BASE",
    "PLATFORM_ID",
    "UNIT",
    "claim",
    "fetch_checkin_status",
    "mask",
    "parse_import",
    "probe",
    "refresh",
    "signin_query",
    "supports_balance",
    "supports_device_login",
]
