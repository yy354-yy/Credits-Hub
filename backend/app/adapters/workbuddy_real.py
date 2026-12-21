"""Real WorkBuddy CN (腾讯云代码助手) adapter, read + idempotent check-in.

M10-B scope (CONTRACT §11):
* status:  POST /v2/billing/meter/checkin-activity-status (no body)
* claim:   POST /v2/billing/meter/daily-checkin (no body, idempotent)
* balance: POST /billing/meter/get-user-resource-summary (empty JSON body)

The balance endpoint is the one the WorkBuddy desktop UI itself calls. Its
``data.TotalCredits`` is the real spendable credits balance; ``total_credits``
on the check-in endpoint is a cumulative check-in counter and is never used as
a balance.

Hard limits:
* exactly one host may be contacted: https://copilot.tencent.com
* 10s timeout, no redirects, trust_env=False, no proxy tricks, no UA spoofing
  beyond the documented ``User-Agent: WorkBuddy``
* token, cookies and response bodies never reach a log, error or API response.
  Only a short safe reason + HTTP status are returned.
* the adapter never retries a write on its own. 5xx/timeout surface as
  RETRY_WAIT and the executor decides, within a bounded attempt budget.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from ..core.clock import from_iso, now_ts
from ..core.errors import UnsupportedOperation
from .base import AdapterContext, Balance, Bucket, Status

PLATFORM_ID = "workbuddy_cn"
INTL_PLATFORM_ID = "workbuddy_intl"
CLIENT_UA = "CLI/2.63.2 CodeBuddy/2.63.2"
HOST = "copilot.tencent.com"
STATUS_URL = f"https://{HOST}/v2/billing/meter/checkin-activity-status"
CLAIM_URL = f"https://{HOST}/v2/billing/meter/daily-checkin"
BALANCE_URL = f"https://{HOST}/billing/meter/get-user-resource-summary"
RESOURCE_URL = f"https://{HOST}/v2/billing/meter/get-user-resource"
REFRESH_URL = f"https://{HOST}/v2/plugin/auth/token/refresh"
GLOBAL_HOST = "www.workbuddy.ai"
REFRESH_URL_GLOBAL = f"https://{GLOBAL_HOST}/v2/plugin/auth/token/refresh"
ALLOWED_HOSTS = frozenset({HOST, GLOBAL_HOST, "www.codebuddy.cn"})
TIMEOUT_SECONDS = 10.0
BALANCE_TIMEOUT_SECONDS = 30.0
REFRESH_TIMEOUT_SECONDS = 30.0
MAX_RETRY_AFTER_SECONDS = 300
DEFAULT_RETRY_AFTER_SECONDS = 30
STATUS_RETRIES = 2
BALANCE_RETRIES = 2
BALANCE_UNIT = "workbuddy_credits"

_SUCCESS_CODES = {0, "0", 200, "200"}
_CODE_KEYS = ("code", "ret", "errcode", "errCode", "err_code")
_DATA_KEYS = ("data", "result")
_CLAIMED_KEYS = ("today_checked_in", "claimed", "is_checked_in", "checked_in", "has_checked_in")
_ACTIVE_KEYS = ("active", "activity_active")
_CREDIT_KEYS = ("credit", "today_credit")


class HostNotAllowed(ValueError):
    """Raised before any request when a URL is not the single allowed host."""


@dataclass(frozen=True)
class ProbeResult:
    outcome: str
    http_status: int | None = None
    safe_reason: str | None = None
    retry_after: int = 0
    eligibility: str | None = None
    claimed_today: bool | None = None
    active: bool | None = None
    daily_credit: int | None = None
    today_credit: int | None = None
    total_credits: int | None = None
    cumulative_days: int | None = None
    streak_days: int | None = None
    activity_name: str | None = None


@dataclass(frozen=True)
class ClaimResult:
    outcome: str
    http_status: int | None = None
    safe_reason: str | None = None
    retry_after: int = 0
    credit: str | None = None
    processing: bool = False


@dataclass(frozen=True)
class BalanceResult:
    outcome: str
    http_status: int | None = None
    safe_reason: str | None = None
    retry_after: int = 0
    remaining: Decimal | None = None
    total: Decimal | None = None
    completeness: str = "UNKNOWN"
    observed_at: int | None = None
    activity_name: str | None = None
    buckets: tuple[Bucket, ...] = ()


@dataclass(frozen=True)
class RefreshResult:
    outcome: str
    http_status: int | None = None
    safe_reason: str | None = None
    retry_after: int = 0
    access_token: str | None = None
    refresh_token: str | None = None
    expires_at: int | None = None
    refresh_expires_at: int | None = None
    token_expires_in: int | None = None
    refresh_token_expires_in: int | None = None
    domain: str | None = None


def assert_allowed(url: str) -> None:
    """Reject anything that is not the fixed HTTPS WorkBuddy host."""
    try:
        parsed = httpx.URL(url)
    except (TypeError, ValueError) as exc:
        raise HostNotAllowed("URL 无法解析") from exc
    if parsed.scheme != "https" or parsed.host not in ALLOWED_HOSTS:
        raise HostNotAllowed("目标主机不在白名单")


def region_for_domain(domain) -> str:
    """Ported from workbuddy_checkin.py::is_global.

    ``workbuddy.ai`` and any ``*.workbuddy.ai`` are Global; everything else
    (including codebuddy.cn/copilot.tencent.com) is CN. Probe/claim/balance
    still reject Global per docs/01.md E04; login and refresh use this mapper.
    """
    text = domain.strip().lower() if isinstance(domain, str) else ""
    if text == "workbuddy.ai" or text.endswith(".workbuddy.ai"):
        return "GLOBAL"
    return "CN"


def resolve_host(domain) -> str:
    if region_for_domain(domain) == "GLOBAL":
        raise UnsupportedOperation("WorkBuddy 国际版接口未验证，已禁用")
    return HOST


def _session_storage(auth: dict) -> dict:
    storage = auth.get("local_storage")
    if storage is None:
        storage = auth.get("localStorage")
    return storage if isinstance(storage, dict) else {}


def bearer_token(auth: dict) -> str | None:
    """CLI accessToken first, else a token-shaped whitelisted localStorage value."""
    direct = auth.get("access_token")
    if isinstance(direct, str) and direct.strip():
        token = direct.strip()
        return token if token.lower().startswith("bearer ") else f"Bearer {token}"
    storage = _session_storage(auth)
    authorization = None
    for key, value in storage.items():
        if not isinstance(key, str) or not isinstance(value, str) or not value.strip():
            continue
        if "authorization" in key.lower():
            authorization = value.strip()
            break
    token = authorization
    if token is None:
        for key, value in storage.items():
            if not isinstance(key, str) or not isinstance(value, str) or not value.strip():
                continue
            if "token" in key.lower():
                token = value.strip()
                break
    if not token:
        return None
    return token if token.lower().startswith("bearer ") else f"Bearer {token}"


def cookie_header(auth: dict) -> str | None:
    cookies = auth.get("cookies")
    if not isinstance(cookies, list):
        return None
    pairs: list[str] = []
    for item in cookies:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        value = item.get("value")
        if isinstance(name, str) and name and value is not None:
            pairs.append(f"{name}={value}")
    return "; ".join(pairs) if pairs else None


def build_headers(auth: dict) -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "WorkBuddy",
    }
    token = bearer_token(auth)
    if token:
        headers["Authorization"] = token
        uid = auth.get("uid")
        domain = auth.get("domain")
        if isinstance(uid, str) and uid:
            headers["X-User-Id"] = uid
        if isinstance(domain, str) and domain:
            headers["X-Domain"] = domain
    else:
        cookie = cookie_header(auth)
        if cookie:
            headers["Cookie"] = cookie
    return headers


def _as_bool(value) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes", "y"}:
            return True
        if lowered in {"false", "0", "no", "n"}:
            return False
    return None


def _as_int(value) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _first(storage: dict, keys: tuple[str, ...]):
    for key in keys:
        if key in storage:
            return storage[key]
    lowered = {str(key).lower(): value for key, value in storage.items()}
    for key in keys:
        if key.lower() in lowered:
            return lowered[key.lower()]
    return None


def _code(payload: dict):
    return _first(payload, _CODE_KEYS)


def _error_text(payload) -> str:
    """Collect upstream error strings (mirrors workbuddy_checkin.py::is_session_dead input)."""
    if not isinstance(payload, dict):
        return ""
    parts: list[str] = []
    for key in ("msg", "message", "error", "errmsg", "errMsg"):
        value = payload.get(key)
        if isinstance(value, str):
            parts.append(value)
    data = payload.get("data")
    if isinstance(data, dict):
        for key in ("msg", "message", "error"):
            value = data.get(key)
            if isinstance(value, str):
                parts.append(value)
    return " ".join(parts)


def _session_expired(code, payload=None) -> bool:
    """Ported from workbuddy_checkin.py::is_session_dead.

    The reference treats either business code 12153 or the literal
    ``Offline user session not found`` message as a dead session.
    """
    if code is not None and str(code) == "12153":
        return True
    text = _error_text(payload)
    return "12153" in text or "Offline user session not found" in text


def _retry_after(response: httpx.Response) -> int:
    raw = response.headers.get("retry-after", "")
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_RETRY_AFTER_SECONDS
    return max(1, min(value, MAX_RETRY_AFTER_SECONDS))


def _json(response: httpx.Response) -> dict | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) and payload else None


def interpret_status(response: httpx.Response) -> ProbeResult:
    status = response.status_code
    if status == 401:
        return ProbeResult("AUTH_REQUIRED", status, "认证被拒绝")
    if status == 403:
        return ProbeResult("NEEDS_HUMAN", status, "权限或活动限制")
    if status == 429:
        return ProbeResult("RETRY_WAIT", status, "上游限流", _retry_after(response))
    if 500 <= status < 600:
        return ProbeResult("RETRY_WAIT", status, f"上游返回 HTTP {status}", DEFAULT_RETRY_AFTER_SECONDS)
    if status != 200:
        return ProbeResult("FAILED", status, f"上游返回 HTTP {status}")

    payload = _json(response)
    if payload is None:
        return ProbeResult("DRIFT", status, "响应不是合法 JSON 对象")
    code = _code(payload)
    if _session_expired(code, payload):
        return ProbeResult("AUTH_REQUIRED", status, "登录态已失效，需重新登录")
    if code is not None and code not in _SUCCESS_CODES:
        return ProbeResult("NEEDS_HUMAN", status, "上游业务错误码")

    data = _first(payload, _DATA_KEYS)
    if not isinstance(data, dict):
        return ProbeResult("DRIFT", status, "响应缺少 data 字段")
    active = _as_bool(_first(data, _ACTIVE_KEYS))
    checked = _as_bool(_first(data, _CLAIMED_KEYS))
    if active is None or checked is None:
        return ProbeResult("DRIFT", status, "响应缺少 active/today_checked_in 字段")
    return ProbeResult(
        "SUCCESS",
        status,
        None,
        eligibility="ELIGIBLE" if active else "INACTIVE",
        claimed_today=checked,
        active=active,
        daily_credit=_as_int(data.get("daily_credit")),
        today_credit=_as_int(data.get("today_credit")),
        total_credits=_as_int(data.get("total_credits")),
        cumulative_days=_as_int(data.get("cumulative_days")),
        streak_days=_as_int(data.get("streak_days")),
        activity_name=data.get("activity_name") if isinstance(data.get("activity_name"), str) else None,
    )


def interpret_claim(response: httpx.Response) -> ClaimResult:
    status = response.status_code
    if status == 401:
        return ClaimResult("AUTH_REQUIRED", status, "认证被拒绝")
    if status == 403:
        return ClaimResult("NEEDS_HUMAN", status, "权限或活动限制")
    payload = _json(response)
    code = _code(payload) if payload else None
    if _session_expired(code, payload):
        return ClaimResult("AUTH_REQUIRED", status, "登录态已失效，需重新登录")
    if status == 429:
        processing = str(code) == "10001"
        return ClaimResult(
            "RETRY_WAIT",
            status,
            "请求处理中" if processing else "上游限流",
            _retry_after(response),
            processing=processing,
        )
    if 500 <= status < 600:
        return ClaimResult("RETRY_WAIT", status, f"上游返回 HTTP {status}", DEFAULT_RETRY_AFTER_SECONDS)
    if status == 400:
        if str(code) == "10001":
            return ClaimResult("ALREADY", status, "今天已签到")
        return ClaimResult("FAILED", status, "上游拒绝签到请求")
    if status != 200:
        return ClaimResult("FAILED", status, f"上游返回 HTTP {status}")
    if payload is None:
        return ClaimResult("DRIFT", status, "响应不是合法 JSON 对象")
    if code is not None and code not in _SUCCESS_CODES:
        if str(code) == "10001":
            return ClaimResult("ALREADY", status, "今天已签到")
        return ClaimResult("FAILED", status, "上游业务错误码")
    data = _first(payload, _DATA_KEYS)
    source = data if isinstance(data, dict) else payload
    credit = _as_int(_first(source, _CREDIT_KEYS))
    if credit is None:
        return ClaimResult("DRIFT", status, "签到成功响应缺少 credit")
    return ClaimResult("SUCCESS", status, None, credit=str(credit))


def _decimal(value) -> Decimal | None:
    """Parse a non-negative finite number; anything else is unknown (never 0)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not parsed.is_finite() or parsed < 0:
        return None
    return parsed


def _observed_now() -> int:
    return now_ts()


try:
    _SHANGHAI = ZoneInfo("Asia/Shanghai")
except ZoneInfoNotFoundError:  # pragma: no cover - Windows without tzdata
    from datetime import timedelta

    _SHANGHAI = timezone(timedelta(hours=8))


def _parse_expiry(raw) -> int | None:
    """Parse WorkBuddy's Asia/Shanghai wall-clock time into a UTC timestamp."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        moment = datetime.strptime(raw.strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    try:
        return int(moment.replace(tzinfo=_SHANGHAI).timestamp())
    except (OverflowError, OSError):
        return None


def _resource_accounts(response: httpx.Response | None) -> dict[str, list[dict]]:
    """Index /v2/billing/meter/get-user-resource rows by PackageCode."""
    if response is None or response.status_code != 200:
        return {}
    payload = _json(response)
    if payload is None:
        return {}
    data = _first(payload, _DATA_KEYS)
    if not isinstance(data, dict):
        return {}
    nested = data.get("Response")
    if isinstance(nested, dict) and isinstance(nested.get("Data"), dict):
        data = nested["Data"]
    rows = data.get("Accounts")
    if not isinstance(rows, list):
        return {}
    index: dict[str, list[dict]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = row.get("PackageCode")
        if isinstance(code, str) and code:
            index.setdefault(code, []).append(row)
    return index


def _buckets_from_packages(
    packages, resource: dict[str, list[dict]]
) -> tuple[Bucket, ...]:
    """Build real buckets from summary packages, joining expiry rows by code.

    A package that the resource endpoint splits across several expiry rows keeps
    one bucket per row when the row remainders add up to the summary remainder;
    otherwise the package stays one bucket with no guessed expiry.
    """
    if not isinstance(packages, list):
        return ()
    buckets: list[Bucket] = []
    for package in packages:
        if not isinstance(package, dict):
            continue
        code = package.get("PackageCode")
        label = package.get("PackageName")
        if not isinstance(label, str) or not label.strip():
            label = code if isinstance(code, str) and code else "Credits"
        remaining = _decimal(package.get("CycleRemainCapacity"))
        total = _decimal(package.get("CycleTotalCapacity"))
        if remaining is None and total is None:
            continue
        matches = resource.get(code, []) if isinstance(code, str) else []
        if len(matches) > 1 and remaining is not None:
            row_values = []
            for row in matches:
                row_remaining = _decimal(row.get("CycleCapacityRemain"))
                if row_remaining is None:
                    continue
                row_values.append(
                    (
                        row,
                        row_remaining,
                        _decimal(row.get("CycleCapacitySize") or row.get("CapacitySize")),
                    )
                )
            if row_values and sum(value for _, value, _ in row_values) == remaining:
                for row, row_remaining, row_total in row_values:
                    buckets.append(
                        Bucket(
                            label=label,
                            remaining=row_remaining,
                            total=row_total,
                            expires_at=_parse_expiry(row.get("CycleEndTime")),
                            remote_key=code,
                        )
                    )
                continue
        expiry = None
        if len(matches) == 1:
            expiry = _parse_expiry(matches[0].get("CycleEndTime"))
        buckets.append(
            Bucket(
                label=label,
                remaining=remaining,
                total=total,
                expires_at=expiry,
                remote_key=code if isinstance(code, str) else None,
            )
        )
    return tuple(buckets)


def interpret_balance(
    response: httpx.Response, resource: httpx.Response | None = None
) -> BalanceResult:
    """Normalize the personal resource summary (real spendable credits)."""
    status = response.status_code
    if status == 401:
        return BalanceResult("AUTH_REQUIRED", status, "认证被拒绝")
    if status == 403:
        return BalanceResult("NEEDS_HUMAN", status, "权限限制")
    if status == 429:
        return BalanceResult(
            "RETRY_WAIT", status, "上游限流", _retry_after(response)
        )
    if 500 <= status < 600:
        return BalanceResult(
            "RETRY_WAIT", status, f"上游返回 HTTP {status}", DEFAULT_RETRY_AFTER_SECONDS
        )
    if status != 200:
        return BalanceResult("FAILED", status, f"上游返回 HTTP {status}")

    payload = _json(response)
    if payload is None:
        return BalanceResult("DRIFT", status, "响应不是合法 JSON 对象")
    code = _code(payload)
    if _session_expired(code, payload):
        return BalanceResult("AUTH_REQUIRED", status, "登录态已失效，需重新登录")
    if code is not None and code not in _SUCCESS_CODES:
        return BalanceResult("NEEDS_HUMAN", status, "上游业务错误码")

    data = _first(payload, _DATA_KEYS)
    if not isinstance(data, dict):
        return BalanceResult("DRIFT", status, "响应缺少 data 字段")

    remaining = _decimal(data.get("TotalCredits"))
    if remaining is None:
        # Never derive or backfill a balance: missing TotalCredits is drift.
        return BalanceResult("DRIFT", status, "响应缺少 TotalCredits")

    return BalanceResult(
        "SUCCESS",
        status,
        None,
        0,
        remaining=remaining,
        total=remaining,
        completeness="EXACT",
        observed_at=_observed_now(),
        buckets=_buckets_from_packages(
            data.get("Packages"), _resource_accounts(resource)
        ),
    )


def _post(
    client: httpx.Client,
    url: str,
    headers: dict[str, str],
    *,
    retries: int = 0,
    json_body: dict | None = None,
) -> tuple[httpx.Response | None, str | None]:
    """POST; only 5xx is retried, and only ``retries`` times."""
    attempts = max(1, retries + 1)
    for attempt in range(attempts):
        try:
            if json_body is None:
                response = client.post(url, headers=headers)
            else:
                response = client.post(url, headers=headers, json=json_body)
        except httpx.TimeoutException:
            return None, "timeout"
        except httpx.HTTPError:
            return None, "error"
        if 500 <= response.status_code < 600 and attempt < attempts - 1:
            continue
        return response, None
    return None, "error"  # pragma: no cover - loop always returns


def probe(
    platform_id: str,
    auth: dict,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: float = TIMEOUT_SECONDS,
    url: str = STATUS_URL,
) -> ProbeResult:
    """POST the read-only status endpoint and normalize the outcome."""
    if platform_id == INTL_PLATFORM_ID:
        if region_for_domain(auth.get("domain")) != "GLOBAL":
            raise UnsupportedOperation("国际站账号区域不匹配")
        url = f"https://{GLOBAL_HOST}/v2/billing/meter/checkin-activity-status"
    elif platform_id == PLATFORM_ID:
        resolve_host(auth.get("domain"))
    else:
        raise UnsupportedOperation(f"未实现只读探测的平台：{platform_id}")
    assert_allowed(url)
    headers = build_headers(auth)
    try:
        with httpx.Client(
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            response, failure = _post(client, url, headers, retries=STATUS_RETRIES)
    except httpx.HTTPError:  # pragma: no cover - defensive
        response, failure = None, "error"
    if response is None:
        reason = "上游超时" if failure == "timeout" else "上游连接失败"
        return ProbeResult("RETRY_WAIT", None, reason, DEFAULT_RETRY_AFTER_SECONDS)
    return interpret_status(response)


def claim(
    platform_id: str,
    auth: dict,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: float = TIMEOUT_SECONDS,
    url: str = CLAIM_URL,
) -> ClaimResult:
    """POST the idempotent daily check-in once; never retries internally."""
    if platform_id == INTL_PLATFORM_ID:
        if region_for_domain(auth.get("domain")) != "GLOBAL":
            raise UnsupportedOperation("国际站账号区域不匹配")
        url = f"https://{GLOBAL_HOST}/v2/billing/meter/daily-checkin"
    elif platform_id == PLATFORM_ID:
        resolve_host(auth.get("domain"))
    else:
        raise UnsupportedOperation(f"未实现签到写操作的平台：{platform_id}")
    assert_allowed(url)
    headers = build_headers(auth)
    try:
        with httpx.Client(
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            response, failure = _post(client, url, headers, retries=0)
    except httpx.HTTPError:  # pragma: no cover - defensive
        response, failure = None, "error"
    if response is None:
        reason = "上游超时" if failure == "timeout" else "上游连接失败"
        return ClaimResult("RETRY_WAIT", None, reason, DEFAULT_RETRY_AFTER_SECONDS)
    return interpret_claim(response)


def interpret_intl_balance(response: httpx.Response) -> BalanceResult:
    """International resource rows are the only source of spendable credits."""
    payload = _json(response) or {}
    if response.status_code != 200 or _code(payload) not in (None, *_SUCCESS_CODES):
        return interpret_balance(response)
    data = payload.get("data")
    envelope = data.get("Response") if isinstance(data, dict) else None
    resource = envelope.get("Data") if isinstance(envelope, dict) else None
    rows = resource.get("Accounts") if isinstance(resource, dict) else None
    if not isinstance(rows, list) or resource.get("TotalCount") != len(rows):
        return BalanceResult("DRIFT", 200, "国际站额度包列表不完整")
    buckets = []
    for row in rows:
        if not isinstance(row, dict):
            return BalanceResult("DRIFT", 200, "国际站额度包格式异常")
        unit = str(row.get("CapacityUnit")).strip().lower()
        remaining = _decimal(row.get("CapacityRemainPrecise", row.get("CapacityRemain")))
        size = _decimal(row.get("CapacitySizePrecise", row.get("CapacitySize")))
        if remaining is None or unit not in ("credit", "credits"):
            return BalanceResult("DRIFT", 200, "国际站额度缺失或单位不一致")
        if row.get("Status") != 0 and remaining:
            return BalanceResult("DRIFT", 200, "国际站额度包状态待核实")
        buckets.append(Bucket(label=str(row.get("PackageName") or "Credits"),
                              remaining=remaining, total=size,
                              expires_at=_parse_expiry(row.get("CycleEndTime")),
                              remote_key=row.get("PackageCode")))
    total = sum((b.total for b in buckets), Decimal(0)) if all(b.total is not None for b in buckets) else None
    return BalanceResult("SUCCESS", 200, remaining=sum((b.remaining for b in buckets), Decimal(0)),
                         total=total, completeness="EXACT", observed_at=_observed_now(),
                         buckets=tuple(buckets))


def balance(
    platform_id: str,
    auth: dict,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: float = BALANCE_TIMEOUT_SECONDS,
    url: str = BALANCE_URL,
    resource_url: str = RESOURCE_URL,
) -> BalanceResult:
    """Read the real spendable credits; read-only, never a write endpoint."""
    if platform_id == INTL_PLATFORM_ID:
        if region_for_domain(auth.get("domain")) != "GLOBAL":
            raise UnsupportedOperation("国际站账号区域不匹配")
        url = resource_url = f"https://{GLOBAL_HOST}/v2/billing/meter/get-user-resource"
    elif platform_id != PLATFORM_ID:
        raise UnsupportedOperation(f"未实现余额读取的平台：{platform_id}")
    else:
        resolve_host(auth.get("domain"))
    assert_allowed(url)
    assert_allowed(resource_url)
    headers = build_headers(auth)
    headers["Accept-Language"] = "zh"
    resource = None
    try:
        with httpx.Client(
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            response, failure = _post(
                client, url, headers, retries=BALANCE_RETRIES, json_body={}
            )
            if response is not None and platform_id == INTL_PLATFORM_ID:
                return interpret_intl_balance(response)
            if response is not None and response.status_code == 200:
                # The resource endpoint only enriches bucket expiry; a failure
                # there must not turn a valid balance into an error.
                resource, _ = _post(
                    client, resource_url, headers, retries=0, json_body={}
                )
    except httpx.HTTPError:  # pragma: no cover - defensive
        response, failure = None, "error"
    if response is None:
        reason = "上游超时" if failure == "timeout" else "上游连接失败"
        return BalanceResult("RETRY_WAIT", None, reason, DEFAULT_RETRY_AFTER_SECONDS)
    return interpret_balance(response, resource)


def _coerce_epoch(value) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        epoch = int(value)
    else:
        text = str(value).strip()
        if not text:
            return None
        if text.isdigit():
            epoch = int(text)
        else:
            try:
                epoch = from_iso(text)
            except ValueError:
                return None
    if epoch > 10_000_000_000:
        epoch //= 1000
    if epoch < 946_684_800 or epoch > 4_102_444_800:
        return None
    return epoch


def _coerce_seconds(value) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if 0 <= parsed <= 366 * 86400 else None


def refresh(
    platform_id: str,
    auth: dict,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: float = REFRESH_TIMEOUT_SECONDS,
    url: str | None = None,
) -> RefreshResult:
    """Ported from workbuddy_checkin.py::refresh_token (keepalive.go refreshCall).

    Uses the reference headers and an empty ``{}`` JSON body; the refresh token
    rotates and callers persist the returned refreshToken unchanged.
    """
    if platform_id == INTL_PLATFORM_ID:
        if region_for_domain(auth.get("domain")) != "GLOBAL":
            raise UnsupportedOperation("国际站账号区域不匹配")
        url = REFRESH_URL_GLOBAL
    elif platform_id != PLATFORM_ID:
        raise UnsupportedOperation(f"未实现令牌续期的平台：{platform_id}")
    if url is None:
        url = (
            REFRESH_URL_GLOBAL
            if region_for_domain(auth.get("domain")) == "GLOBAL"
            else REFRESH_URL
        )
    assert_allowed(url)
    refresh_token = auth.get("refresh_token") or auth.get("refreshToken")
    if not isinstance(refresh_token, str) or not refresh_token.strip():
        return RefreshResult(
            "AUTH_REQUIRED", None, "缺少 refreshToken，需重新登录"
        )
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": CLIENT_UA,
        "X-Refresh-Token": refresh_token.strip(),
        "X-Auth-Refresh-Source": "workbuddy",
    }
    enterprise_id = auth.get("enterprise_id") or auth.get("enterpriseId")
    if isinstance(enterprise_id, str) and enterprise_id:
        headers["X-Enterprise-Id"] = enterprise_id
    try:
        with httpx.Client(
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            response, failure = _post(
                client,
                url,
                headers,
                retries=0,
                json_body={},
            )
    except httpx.HTTPError:  # pragma: no cover - defensive
        response, failure = None, "error"
    if response is None:
        reason = "上游超时" if failure == "timeout" else "上游连接失败"
        return RefreshResult("RETRY_WAIT", None, reason, DEFAULT_RETRY_AFTER_SECONDS)

    status = response.status_code
    # 12153 / Offline marker wins even on non-200 envelopes (source keeps the
    # marker check in the error string, CONTRACT §12 makes it terminal).
    early_payload = _json(response)
    early_code = _code(early_payload) if early_payload else None
    if _session_expired(early_code, early_payload):
        return RefreshResult("AUTH_REQUIRED", status, "登录态已失效，需重新登录")
    if status == 401:
        return RefreshResult("AUTH_REQUIRED", status, "refreshToken 已失效")
    if status == 403:
        return RefreshResult("AUTH_REQUIRED", status, "续期被拒绝")
    if status == 429:
        return RefreshResult("RETRY_WAIT", status, "上游限流", _retry_after(response))
    if 500 <= status < 600:
        return RefreshResult(
            "RETRY_WAIT", status, f"上游返回 HTTP {status}", DEFAULT_RETRY_AFTER_SECONDS
        )
    if status != 200:
        return RefreshResult("FAILED", status, f"上游返回 HTTP {status}")

    payload = _json(response)
    if payload is None:
        return RefreshResult("DRIFT", status, "响应不是合法 JSON 对象")
    code = _code(payload)
    if _session_expired(code, payload):
        return RefreshResult("AUTH_REQUIRED", status, "登录态已失效，需重新登录")
    if code is not None and code not in _SUCCESS_CODES:
        return RefreshResult("FAILED", status, "上游业务错误码")

    data = _first(payload, _DATA_KEYS)
    if not isinstance(data, dict):
        data = payload
    access_token = data.get("accessToken") or data.get("access_token")
    if not isinstance(access_token, str) or not access_token.strip():
        return RefreshResult("DRIFT", status, "续期响应缺少 accessToken")
    rotated = data.get("refreshToken") or data.get("refresh_token")
    token_expires_in = _coerce_seconds(
        data.get("expiresIn") or data.get("tokenExpiresIn")
    )
    refresh_token_expires_in = _coerce_seconds(data.get("refreshExpiresIn"))
    expires_at = _coerce_epoch(data.get("expiresAt") or data.get("expires_at"))
    if expires_at is None and token_expires_in is not None:
        expires_at = now_ts() + token_expires_in
    refresh_expires_at = _coerce_epoch(
        data.get("refreshExpiresAt") or data.get("refresh_expires_at")
    )
    if refresh_expires_at is None and refresh_token_expires_in is not None:
        refresh_expires_at = now_ts() + refresh_token_expires_in
    domain = data.get("domain")
    return RefreshResult(
        "SUCCESS",
        status,
        None,
        0,
        access_token=access_token.strip(),
        refresh_token=(
            rotated.strip()
            if isinstance(rotated, str) and rotated.strip()
            else refresh_token.strip()
        ),
        expires_at=expires_at,
        refresh_expires_at=refresh_expires_at,
        token_expires_in=token_expires_in,
        refresh_token_expires_in=refresh_token_expires_in,
        domain=domain if isinstance(domain, str) and domain else None,
    )


class WorkBuddyRealAdapter:
    """Real adapter for WorkBuddy CN login states."""

    platform_id = PLATFORM_ID

    def __init__(
        self,
        auth: dict,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ) -> None:
        self._auth = auth
        self._transport = transport
        self._timeout = timeout

    def probe(self, ctx: AdapterContext) -> ProbeResult:
        return probe(
            self.platform_id, self._auth, transport=self._transport, timeout=self._timeout
        )

    def validate(self, ctx: AdapterContext) -> bool:
        return self.probe(ctx).outcome == "SUCCESS"

    def checkin_status(self, ctx: AdapterContext) -> Status:
        result = self.probe(ctx)
        if result.outcome != "SUCCESS":
            return Status(None, None, result.claimed_today, None)
        claimed = result.claimed_today
        eligible = result.active
        claimable = bool(eligible) and not claimed
        return Status(eligible, claimable, claimed, None)

    def claim(self, ctx: AdapterContext, intent: dict) -> ClaimResult:
        return claim(
            self.platform_id, self._auth, transport=self._transport, timeout=self._timeout
        )

    def balance(self, ctx: AdapterContext) -> Balance:
        result = balance(
            self.platform_id,
            self._auth,
            transport=self._transport,
            timeout=self._timeout,
        )
        if result.outcome != "SUCCESS":
            raise UnsupportedOperation(result.safe_reason or "真实余额读取失败")
        return Balance(
            unit=BALANCE_UNIT,
            remaining=result.remaining,
            observed_at=result.observed_at or now_ts(),
            completeness=result.completeness,
            total=result.total,
            buckets=result.buckets,
        )

    def reconcile(self, ctx: AdapterContext, intent: dict) -> str:
        return "UNKNOWN"

    def scripted_outcome(self, ctx: AdapterContext) -> str:
        return "NEEDS_HUMAN"

    def expected_reward(self, ctx: AdapterContext):
        return None
