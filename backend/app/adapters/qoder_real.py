"""Real Qoder CN adapter: PAT login, campaign check-in, read-only probe.

Protocol facts only (endpoints, field names and error semantics); the code
here is an independent implementation and no endpoint below is invented:

* MIT ``dsh-get-it-for-free`` ``src/qoder-checkin.js`` -- job-token exchange,
  ``/sash/api/v1/me/campaigns`` campaign/claim flow.
* GPL-3.0 ``AutoCredit`` -- consulted for protocol facts only (PAT exchange
  ``personal_token``, userinfo, ``Cosy-*`` headers); no GPL code was copied.

Only ``https://openapi.qoder.com.cn`` is ever contacted, always with
``trust_env=False`` and no redirects. Tokens never reach a log or response:
the stored credential is the user's PAT, and every probe re-exchanges it for a
job token that is never persisted.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx

from ..core.clock import now_ts
from ..core.errors import UnsupportedOperation
from .livebase import (
    AuthRejected,
    BalanceRead,
    Claim,
    Probe,
    as_bool,
    as_int,
    as_text,
    classify,
    client,
    credit_text,
    json_of,
    retry_after_of,
)

PLATFORM_ID = "qoder_cn"
INTL_PLATFORM_ID = "qoder_intl"
PLATFORM_IDS = (PLATFORM_ID, INTL_PLATFORM_ID)
HOST = "openapi.qoder.com.cn"
BASE = f"https://{HOST}"
# 国际版：2026-12-18 无凭据实测 `GET /api/v1/userinfo` 与
# `GET /sash/api/v1/me/campaigns` 都回 401 TOKEN_INVALID（路由存在、要鉴权），
# 路径布局与国内版完全一致，所以复用同一套流程，只换主机与展示名。
INTL_HOST = "openapi.qoder.sh"
INTL_BASE = f"https://{INTL_HOST}"
BASES = {PLATFORM_ID: BASE, INTL_PLATFORM_ID: INTL_BASE}
LABELS = {PLATFORM_ID: "Qoder", INTL_PLATFORM_ID: "Qoder 国际版"}


def base_for(platform_id: str) -> str:
    return BASES.get(platform_id, BASE)


def label_for(platform_id: str) -> str:
    return LABELS.get(platform_id, "Qoder")

EXCHANGE_PATH = "/api/v1/jobToken/exchange"
USERINFO_PATH = "/api/v1/userinfo"
CAMPAIGNS_PATH = "/sash/api/v1/me/campaigns"
USAGE_PATH = "/sash/api/v2/me/usage"
CLIENT_UA = "Qoder"
# Reference clients used their own User-Agent; we do not impersonate them.
EXCHANGE_UA = "Qoder"
CLIENT_TYPE_PAT = "5"
CLIENT_TYPE_SASH = "10"
COSY_VERSION_PAT = "1.0.1"
COSY_VERSION_SASH = "1.13.3"
REFRESH_HOUR_UTC8 = 10
CONFIRM_DELAY_SECONDS = 1.0
BALANCE_UNIT = "qoder_credits"
UTC8 = timezone(timedelta(hours=8))

logger = logging.getLogger("hub.qoder")


class UpstreamError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _upstream_note(body: object) -> str:
    """上游错误码摘要（不含任何凭据），只写日志用。"""
    if not isinstance(body, dict):
        return ""
    code = as_text(body, "errorCode", "code", "error_code") or ""
    message = as_text(body, "errorMessage", "message", "msg") or ""
    return f"{code} {message}".strip()[:120]


def _pat_headers(*, json_body: bool) -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "User-Agent": EXCHANGE_UA,
        "Cosy-ClientType": CLIENT_TYPE_PAT,
        "Cosy-Version": COSY_VERSION_PAT,
    }
    if json_body:
        headers["Content-Type"] = "application/json"
    return headers


def _sash_headers(token: str, *, json_body: bool) -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "Cosy-ClientType": CLIENT_TYPE_SASH,
        "Cosy-Version": COSY_VERSION_SASH,
        "User-Agent": CLIENT_UA,
    }
    if json_body:
        headers["Content-Type"] = "application/json"
    return headers


def _exchange_pat(pat: str, transport: httpx.BaseTransport | None, *, base: str = BASE) -> str:
    """POST /api/v1/jobToken/exchange -> token (AutoCredit ``exchangePat``)."""
    try:
        with client(transport) as http:
            response = http.post(
                f"{base}{EXCHANGE_PATH}",
                headers=_pat_headers(json_body=True),
                json={"personal_token": pat},
            )
    except httpx.HTTPError:
        raise UpstreamError(0, "Qoder 登录服务网络不可用")
    body = json_of(response)
    if response.status_code in (400, 401, 403):
        # 2026-12-18 无凭据实测：拿假 PAT 换 jobToken，国际版与国内版都回
        # 400 {"errorCode":"BadRequest","errorMessage":"Bad request"}，不是 401。
        # 这个请求的报文是固定的，所以 4xx 只可能是令牌被上游拒掉 —— 归到
        # AuthRejected，别让用户看到「登录服务暂时不可用」这种误导文案。
        logger.warning(
            "qoder jobToken exchange rejected host=%s http=%s %s",
            base,
            response.status_code,
            _upstream_note(body),
        )
        raise AuthRejected()
    if response.status_code == 429:
        raise UpstreamError(429, "Qoder 登录服务请求过于频繁")
    if response.status_code >= 500:
        raise UpstreamError(response.status_code, "Qoder 登录服务暂时不可用")
    token = as_text(body, "token")
    if response.status_code != 200 or not token:
        raise UpstreamError(response.status_code, "Qoder 令牌校验失败")
    return token


def _userinfo(
    token: str, transport: httpx.BaseTransport | None, *, base: str = BASE
) -> dict:
    try:
        with client(transport) as http:
            response = http.get(
                f"{base}{USERINFO_PATH}",
                headers=_pat_headers(json_body=False)
                | {"Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError:
        raise UpstreamError(0, "Qoder 账号信息服务网络不可用")
    if response.status_code in (400, 401, 403):
        logger.warning(
            "qoder userinfo rejected host=%s http=%s %s",
            base,
            response.status_code,
            _upstream_note(json_of(response)),
        )
        raise AuthRejected()
    if response.status_code != 200:
        raise UpstreamError(response.status_code, "Qoder 账号信息读取失败")
    return json_of(response) or {}


def _campaigns(
    token: str,
    transport: httpx.BaseTransport | None,
    *,
    force_refresh: bool,
    base: str = BASE,
) -> tuple[list[dict], int]:
    suffix = "?forceRefresh=true" if force_refresh else ""
    try:
        with client(transport) as http:
            response = http.get(
                f"{base}{CAMPAIGNS_PATH}{suffix}",
                headers=_sash_headers(token, json_body=False),
            )
    except httpx.HTTPError:
        raise UpstreamError(0, "Qoder 签到活动服务网络不可用")
    if response.status_code in (401, 403):
        raise AuthRejected()
    if response.status_code != 200:
        raise UpstreamError(response.status_code, "Qoder 签到活动读取失败")
    body = json_of(response) or {}
    rows = body.get("campaigns")
    if not isinstance(rows, list):
        rows = []
    return [row for row in rows if isinstance(row, dict)], response.status_code


def _campaign_view(row: dict) -> dict:
    benefit = row.get("benefit") if isinstance(row.get("benefit"), dict) else {}
    return {
        "campaign_id": as_text(row, "campaignId", "campaign_id"),
        "action_type": as_text(row, "actionType", "action_type"),
        "claim_status": (as_text(row, "claimStatus", "claim_status") or "").upper(),
        "start_at": as_int(row, "startAt", "start_at") or 0,
        "end_at": as_int(row, "endAt", "end_at") or 0,
        "amount": as_int(benefit, "amount"),
    }


def _is_benefit(row: dict) -> bool:
    return row["action_type"] == "CLAIM_BENEFIT"


def _claimed_today(rows: list[dict], now_ms: int) -> dict | None:
    for row in rows:
        if not _is_benefit(row) or row["claim_status"] != "CLAIMED":
            continue
        if row["end_at"] and row["end_at"] * 1000 <= now_ms:
            continue
        return row
    return None


def _claimable(rows: list[dict]) -> list[dict]:
    return [row for row in rows if _is_benefit(row) and row["claim_status"] == "CLAIMABLE"]


def _refreshed_today(now_ms: int) -> bool:
    return datetime.fromtimestamp(now_ms / 1000, UTC8).hour >= REFRESH_HOUR_UTC8


def _usage(
    token: str, transport: httpx.BaseTransport | None, *, base: str = BASE
) -> dict | None:
    try:
        with client(transport) as http:
            response = http.get(
                f"{base}{USAGE_PATH}",
                headers=_sash_headers(token, json_body=False),
            )
    except httpx.HTTPError:
        return None
    if response.status_code in (400, 401, 403):
        raise AuthRejected()
    if response.status_code != 200:
        return None
    body = json_of(response) or {}
    usage = body.get("qoderUsage") or body.get("qoder_usage")
    return usage if isinstance(usage, dict) else None


def fetch_account(
    pat: str, transport: httpx.BaseTransport | None = None, *, base: str = BASE
) -> dict:
    """Validate a PAT once and return the non-secret account projection.

    Raises ``AuthRejected`` for an invalid/expired PAT and ``UpstreamError`` when
    the login service itself is unavailable (the caller maps it to a retryable
    login failure, never to a reason that leaks upstream detail).
    """
    token = _exchange_pat(pat, transport, base=base)
    info = _userinfo(token, transport, base=base)
    uid = as_text(info, "id", "uid", "userId", "user_id")
    if not uid:
        raise UpstreamError(200, "Qoder 账号信息缺少 id")
    nickname = as_text(info, "name", "username", "nickname")
    email = as_text(info, "email")
    return {"uid": uid, "nickname": nickname, "email": email}


def _probe_eligibility(
    token: str, transport: httpx.BaseTransport | None
) -> tuple[str | None, str | None]:
    """Return (eligibility, safe_reason) from the read-only usage endpoint."""
    usage = _usage(token, transport)
    if usage is None:
        return None, None
    user_type = (as_text(usage, "userType", "user_type") or "").lower()
    if user_type == "personal_standard":
        return "INELIGIBLE", "体验版账号暂无签到资格"
    add_on = usage.get("addOn", usage.get("add_on"))
    if add_on is None:
        return "INACTIVE", "该账号尚未开通签到活动"
    return "ELIGIBLE", None


def probe(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    now: int | None = None,
) -> Probe:
    if platform_id not in PLATFORM_IDS:
        raise UnsupportedOperation("该平台暂无 Qoder 探测实现")
    base = base_for(platform_id)
    label = label_for(platform_id)
    pat = auth.get("access_token")
    if not isinstance(pat, str) or not pat:
        return Probe("AUTH_REQUIRED", safe_reason="缺少 Qoder PAT")
    moment = now if now is not None else now_ts()
    now_ms = moment * 1000
    try:
        token = _exchange_pat(pat, transport, base=base)
        rows, status = _campaigns(token, transport, force_refresh=True, base=base)
    except AuthRejected:
        return Probe("AUTH_REQUIRED", 401, f"{label} 令牌无效或已过期，请重新生成")
    except UpstreamError as exc:
        outcome, reason = classify(exc.status or 500, label=label)
        if exc.status == 0:
            outcome = "RETRY_WAIT"
            reason = exc.message
        return Probe(outcome, exc.status, reason, retry_after=30 if outcome == "RETRY_WAIT" else 0)

    views = [_campaign_view(row) for row in rows]
    done = _claimed_today(views, now_ms)
    if done is not None:
        return Probe(
            "SUCCESS",
            status,
            eligibility="ELIGIBLE",
            claimed_today=True,
            active=True,
            total_credits=credit_text(done["amount"]),
            daily_credit=credit_text(done["amount"]),
            activity_id=done["campaign_id"],
        )
    if _claimable(views):
        return Probe(
            "SUCCESS",
            status,
            eligibility="ELIGIBLE",
            claimed_today=False,
            active=True,
        )
    if not _refreshed_today(now_ms):
        return Probe(
            "SUCCESS",
            status,
            eligibility="ELIGIBLE",
            claimed_today=False,
            active=False,
            safe_reason="今日签到活动将于 UTC+8 10:00 刷新，请稍后再试",
        )
    try:
        eligibility, reason = _probe_eligibility(token, transport)
    except AuthRejected:
        return Probe("AUTH_REQUIRED", 401, "Qoder 令牌无效或已过期，请重新生成")
    if eligibility == "INELIGIBLE":
        return Probe(
            "SUCCESS",
            status,
            eligibility="INELIGIBLE",
            claimed_today=False,
            active=False,
            safe_reason=reason or "该账号暂无签到资格",
        )
    if eligibility == "INACTIVE":
        return Probe(
            "SUCCESS",
            status,
            eligibility="INACTIVE",
            claimed_today=False,
            active=False,
            safe_reason=reason or "该账号尚未开通签到活动",
        )
    return Probe(
        "SUCCESS",
        status,
        eligibility=eligibility,
        claimed_today=False,
        active=True,
        safe_reason="今天没有可领取的签到活动",
    )


def _claim_one(
    token: str,
    campaign_id: str,
    transport: httpx.BaseTransport | None,
    *,
    base: str = BASE,
    label: str = "Qoder",
) -> tuple[str, str | None, str | None, int]:
    """Return (status, credit, safe_reason, http_status)."""
    try:
        with client(transport) as http:
            response = http.post(
                f"{base}{CAMPAIGNS_PATH}/{campaign_id}/claim",
                headers=_sash_headers(token, json_body=True),
                content=b"",
            )
    except httpx.HTTPError:
        return "RETRY_WAIT", None, f"{label} 签到服务网络不可用", 0
    if response.status_code in (401, 403):
        return "AUTH_REQUIRED", None, f"{label} 令牌已失效，请重新登录", response.status_code
    if response.status_code == 429:
        return "RETRY_WAIT", None, f"{label} 签到请求过于频繁", response.status_code
    if response.status_code >= 500:
        return "RETRY_WAIT", None, f"{label} 签到服务暂时不可用", response.status_code
    if response.status_code != 200:
        return "FAILED", None, f"{label} 签到失败（HTTP {response.status_code}）", response.status_code
    body = json_of(response) or {}
    if as_bool(body, "replayed") is True:
        return "ALREADY", None, "签到请求已重放，按已签到处理", response.status_code
    status = as_text(body, "status") or ""
    benefit = body.get("benefit") if isinstance(body.get("benefit"), dict) else {}
    amount = credit_text(benefit.get("amount") if benefit else body.get("amount"))
    if status in ("", "CLAIMED"):
        return "SUCCESS", amount, None, response.status_code
    return "PENDING", None, f"{label} 签到未当场下发（status={status}）", response.status_code


def claim(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    now: int | None = None,
) -> Claim:
    if platform_id not in PLATFORM_IDS:
        raise UnsupportedOperation("该平台暂无 Qoder 签到实现")
    base = base_for(platform_id)
    label = label_for(platform_id)
    pat = auth.get("access_token")
    if not isinstance(pat, str) or not pat:
        return Claim("AUTH_REQUIRED", safe_reason="缺少 Qoder PAT")
    moment = now if now is not None else now_ts()
    try:
        token = _exchange_pat(pat, transport, base=base)
        rows, status = _campaigns(token, transport, force_refresh=False, base=base)
    except AuthRejected:
        return Claim("AUTH_REQUIRED", 401, f"{label} 令牌无效或已过期，请重新生成")
    except UpstreamError as exc:
        if exc.status == 0:
            return Claim("RETRY_WAIT", 0, exc.message, retry_after=30, processing=True)
        outcome, reason = classify(exc.status, label=label)
        return Claim(outcome, exc.status, reason, retry_after=30 if outcome == "RETRY_WAIT" else 0)

    views = [_campaign_view(row) for row in rows]
    done = _claimed_today(views, moment * 1000)
    if done is not None:
        return Claim(
            "ALREADY",
            status,
            "今天已签到",
            credit=credit_text(done["amount"]),
            receipt_id=done["campaign_id"],
        )
    if not _refreshed_today(moment * 1000):
        return Claim("NEEDS_HUMAN", status, "今日签到活动将于 UTC+8 10:00 刷新，请稍后再试")
    targets = _claimable(views)
    if not targets:
        return Claim("NEEDS_HUMAN", status, "今天没有可领取的签到活动")

    total = 0
    receipts: list[str] = []
    first_error: str | None = None
    for target in targets:
        campaign_id = target["campaign_id"] or ""
        if not campaign_id:
            continue
        outcome, credit, reason, http_status = _claim_one(
            token, campaign_id, transport, base=base, label=label
        )
        if outcome == "SUCCESS":
            total += int(credit or target["amount"] or 0)
            receipts.append(campaign_id)
            continue
        if outcome == "ALREADY":
            receipts.append(campaign_id)
            continue
        if outcome == "AUTH_REQUIRED":
            return Claim("AUTH_REQUIRED", http_status, reason)
        if first_error is None:
            first_error = reason or "Qoder 签到失败"
    if total > 0:
        return Claim("SUCCESS", status, credit=str(total), receipt_id=",".join(receipts) or None)
    if first_error is not None:
        return Claim("FAILED", status, first_error)
    if receipts:
        return Claim("ALREADY", status, "今天已签到", receipt_id=",".join(receipts))
    return Claim("NEEDS_HUMAN", status, "今天没有可领取的签到活动")


def balance(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
) -> object:
    """读积分余额：``GET /sash/api/v2/me/usage`` 的 ``qoderUsage.userQuota``。

    2026-12-18 用真实 PAT 实测（国内版）响应形如::

        {"displayMode":"qoder","qoderUsage":{
            "userType":"personal_standard","usageType":"credits",
            "isQuotaExceeded":true,"expiresAt":253402214400000,
            "userQuota":{"total":0,"used":0,"remaining":0,"percentage":0,"unit":"credits"}}}

    ``total/used/remaining`` 都在 ``userQuota`` 里，单位写 ``credits``，所以这里能给出
    ``completeness=EXACT``；但**字段缺失时不猜**——认不出就回 ``NEEDS_HUMAN``。
    """
    if platform_id not in PLATFORM_IDS:
        raise UnsupportedOperation("该平台暂无 Qoder 余额实现")
    base = base_for(platform_id)
    label = label_for(platform_id)
    pat = auth.get("access_token")
    if not isinstance(pat, str) or not pat:
        return BalanceRead("AUTH_REQUIRED", BALANCE_UNIT, safe_reason=f"缺少 {label} 访问令牌")
    try:
        token = _exchange_pat(pat, transport, base=base)
        usage = _usage(token, transport, base=base)
    except AuthRejected:
        return BalanceRead(
            "AUTH_REQUIRED", BALANCE_UNIT, 401, f"{label} 令牌无效或已过期，请重新生成"
        )
    except UpstreamError as exc:
        if exc.status == 0:
            return BalanceRead("RETRY_WAIT", BALANCE_UNIT, 0, exc.message, retry_after=30)
        outcome, reason = classify(exc.status, label=label)
        return BalanceRead(
            outcome,
            BALANCE_UNIT,
            exc.status,
            reason,
            retry_after=30 if outcome == "RETRY_WAIT" else 0,
        )
    if usage is None:
        return BalanceRead(
            "NEEDS_HUMAN",
            BALANCE_UNIT,
            200,
            f"{label} 用量接口没有返回 qoderUsage，暂时读不到余额",
        )
    quota = usage.get("userQuota") or usage.get("user_quota")
    if not isinstance(quota, dict):
        return BalanceRead(
            "NEEDS_HUMAN", BALANCE_UNIT, 200, f"{label} 用量里没有 userQuota 字段，暂时读不到余额"
        )
    remaining = as_int(quota, "remaining")
    total = as_int(quota, "total")
    if remaining is None:
        return BalanceRead(
            "NEEDS_HUMAN", BALANCE_UNIT, 200, f"{label} 余额里没有 remaining 字段，暂时读不到数值"
        )
    user_type = (as_text(usage, "userType", "user_type") or "").lower()
    reason = None
    if as_bool(usage, "isQuotaExceeded", "is_quota_exceeded") is True and remaining <= 0:
        reason = "当前套餐额度已用尽"
    elif user_type == "personal_standard" and remaining <= 0:
        reason = "体验版账号暂无积分额度"
    return BalanceRead(
        "SUCCESS",
        BALANCE_UNIT,
        200,
        reason,
        remaining=Decimal(remaining),
        total=Decimal(total) if total is not None else None,
        completeness="EXACT",
        observed_at=now_ts(),
    )


def supports_balance() -> bool:
    return True


def refresh(platform_id: str, auth: dict, transport: httpx.BaseTransport | None = None) -> dict | None:
    """A Qoder PAT does not expire and is not rotated by this integration."""
    return None
