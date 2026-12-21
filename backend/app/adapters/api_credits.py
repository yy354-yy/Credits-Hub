"""Official read-only provider APIs. No check-in or spending permissions requested."""
import json
import re
import secrets
from decimal import Decimal, InvalidOperation

import httpx

from ..core.clock import now_ts
from ..core.errors import UnsupportedOperation
from .livebase import BalanceRead, Probe, client, json_of

PLATFORMS = {
    "deepseek": ("https://api.deepseek.com/user/balance", "CNY"),
    "openrouter": ("https://openrouter.ai/api/v1/key", "openrouter_limit_usd"),
}


def parse_login(platform_id, raw, transport=None):
    key = raw.strip()
    if platform_id == "openrouter":
        try:
            payload = json.loads(raw)
            verifier = payload["verifier"]
            code = payload["code"]
            if not re.fullmatch(r"[a-zA-Z0-9_-]{43,128}", verifier) or not isinstance(code, str) or not code:
                raise ValueError
            with client(transport) as http:
                response = http.post("https://openrouter.ai/api/v1/auth/keys", json={
                    "code": code, "code_verifier": verifier, "code_challenge_method": "S256",
                })
            key = (json_of(response) or {}).get("key") if response.is_success else None
        except (ValueError, KeyError, TypeError, httpx.HTTPError):
            key = None
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{8,1024}", key):
        raise ValueError("官网授权失败，请重新授权" if platform_id == "openrouter" else "请检查 API Key")
    # Neither endpoint identifies the owner. Do not merge keys across users.
    return dict(uid=secrets.token_hex(12), access_token=key, kind="API_KEY",
                region="CN" if platform_id == "deepseek" else "GLOBAL",
                nickname="DeepSeek" if platform_id == "deepseek" else "OpenRouter")


def _amount(value):
    amount = Decimal(str(value))
    if not amount.is_finite() or abs(amount.adjusted()) > 30:
        raise ValueError
    return amount


def balance(platform_id, auth, transport=None):
    url, unit = PLATFORMS[platform_id]
    token = auth.get("access_token")
    if not token:
        return BalanceRead("AUTH_REQUIRED", unit, safe_reason="请重新授权")
    try:
        with client(transport) as http:
            response = http.get(url, headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError:
        return BalanceRead("RETRY_WAIT", unit, 0, "暂时无法连接供应商", retry_after=30)
    status = response.status_code
    if status in (401, 403):
        return BalanceRead("AUTH_REQUIRED", unit, status, "凭据无效或权限不足，请重新授权")
    if status == 429 or status >= 500:
        return BalanceRead("RETRY_WAIT", unit, status, "供应商繁忙，请稍后再试", retry_after=30)
    data = json_of(response) if status == 200 else None
    total = None
    try:
        if platform_id == "deepseek":
            balances = {r["currency"]: r["total_balance"] for r in data["balance_infos"]}
            unit = "CNY" if "CNY" in balances else "USD"
            remaining = _amount(balances[unit])
        else:
            info = data["data"]
            if info["limit"] is None and info["limit_remaining"] is None:
                return BalanceRead("SUCCESS", unit, status, "密钥未设限额", observed_at=now_ts())
            total = _amount(info["limit"])
            remaining = _amount(info["limit_remaining"])
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return BalanceRead("NEEDS_HUMAN", unit, status, "未能读取额度，请核对授权")
    return BalanceRead("SUCCESS", unit, status, remaining=remaining, total=total,
                       completeness="EXACT", observed_at=now_ts())


def probe(platform_id, auth, transport=None, *, now=None):
    result = balance(platform_id, auth, transport)
    return Probe(result.outcome, result.http_status, result.safe_reason, retry_after=result.retry_after)


def claim(*args, **kwargs):
    raise UnsupportedOperation("该供应商不支持签到")
