"""Real TRAE CN adapter: imported desktop/web login state, check-in, token refresh.

Protocol facts only (endpoints, header names, field names, error codes); the
code here is an independent implementation:

* GPL-3.0 ``AutoCredit`` -- consulted for protocol facts only: the encrypted
  ``storage.json`` value (``iCubeAuthInfo://icube.cloudide``) and its AES
  parameters, the IDE header set, ``checkin_credits/{status,claim}`` with
  ``{"req_source":1}``, code ``9074`` and the legacy refresh
  ``POST /cloudide/api/v3/trae/oauth/ExchangeToken``. No GPL code was copied.
* MIT ``dsh-get-it-for-free`` ``src/trae-desktop.js`` -- the same storage
  cipher, ``SOLO_PC`` client ids and the newer SOLO header set (documented,
  not used).
* TRAE web login state: ``www.trae.cn`` keeps the login in a Cookie; the web
  app exchanges it at ``POST https://api.trae.cn/cloudide/api/v3/common/GetUserToken``
  (CN web API host; ``www.trae.cn`` answers HTML, not JSON) for a JWT used with
  the same ``Cloud-IDE-JWT`` / ``X-Cloudide-Token`` headers as the IDE API.
  ``Origin``/``Referer`` stay on ``https://www.trae.cn`` (the CORS allow-list).
  A bare web JWT (or a ``Cloud-IDE-JWT`` header) also works.

No DeviceProof/RSA signing is implemented: it needs the desktop private key,
which a pasted login state does not contain. The legacy ExchangeToken refresh
is kept as the best-effort rotation for desktop logins; web logins renew their
token through ``GetUserToken`` using the stored cookie.

A TRAE device-code login endpoint is **not present in any reference**; the
importable login state is the desktop ``storage.json`` value (or an already
decrypted JSON record) or the web Cookie/JWT, so this module only implements
IMPORT.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import uuid
from decimal import Decimal

import httpx

from ..core.clock import now_ts
from ..core.errors import UnsupportedOperation
from .livebase import (
    Claim,
    Probe,
    as_bool,
    as_int,
    as_text,
    classify,
    client,
    credit_text,
    json_of,
)

PLATFORM_ID = "trae_cn"
HOST = "api.trae.cn"
BASE = f"https://{HOST}"
STATUS_PATH = "/trae/api/v2/ug/checkin_credits/status"
CLAIM_PATH = "/trae/api/v2/ug/checkin_credits/claim"
EXCHANGE_PATH = "/cloudide/api/v3/trae/oauth/ExchangeToken"
WEB_HOST = "www.trae.cn"
WEB_BASE = f"https://{WEB_HOST}"
WEB_API_HOST = "api.trae.cn"
WEB_API_BASE = f"https://{WEB_API_HOST}"
USER_TOKEN_PATH = "/cloudide/api/v3/common/GetUserToken"
WEB_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
)
WEB_EXPIRED_REASON = "网页登录态已失效，请重新复制 Cookie"
APP_ID = "6eefa01c-1036-4c7e-9ca5-d891f63bfcd8"
IDE_VERSION = "0.1.52"
IDE_VERSION_CODE = "20260811"
DEVICE_TYPE = "windows"
OS_VERSION = "Windows 11"
CLIENT_UA = f"Trae/{IDE_VERSION}"
EXCHANGE_UA = "Trae/3.4.37"
IDE_CLIENT_ID = "ono9krqynydwx5"
SOLO_CLIENT_ID = "en1oxy7wnw8j9n"
CHECKIN_BODY = {"req_source": 1}
BALANCE_UNIT = "trae_credits"

_SALT_A = bytes(
    [
        82, 9, 106, 213, 48, 54, 165, 56, 191, 64, 163, 158, 129, 243, 215, 251,
        124, 227, 57, 130, 155, 47, 255, 135, 52, 142, 67, 68, 196, 222, 233, 203,
        84, 123, 148, 50, 166, 194, 35, 61, 238, 76, 149, 11, 66, 250, 195, 78,
        8, 46, 161, 102, 40, 217, 36, 178, 118, 91, 162, 73, 109, 139, 209, 37,
    ]
)
_SALT_B = bytes(
    [
        31, 221, 168, 51, 136, 7, 199, 49, 177, 18, 16, 89, 39, 128, 236, 95,
        96, 81, 127, 169, 25, 181, 74, 13, 45, 229, 122, 159, 147, 201, 156, 239,
        160, 224, 59, 77, 174, 42, 245, 176, 200, 235, 187, 60, 131, 83, 153, 97,
        23, 43, 4, 126, 186, 119, 214, 38, 225, 105, 20, 99, 85, 33, 12, 125,
    ]
)
_HEADER_AES = bytes([116, 99, 5, 16, 0, 0])
_HEADER_PRIVATE = bytes([18, 57, 32, 32, 2, 3])
_STORAGE_KEY = "iCubeAuthInfo://icube.cloudide"

_TOKEN_LINE_PATTERNS = (
    re.compile(r"(?i)^\s*(?:authorization\s*:\s*)?cloud-ide-jwt\s+(\S+)\s*$"),
    re.compile(r"(?i)^\s*(?:authorization\s*:\s*)?bearer\s+(\S+)\s*$"),
    re.compile(r"(?i)^\s*x-cloudide-token\s*:\s*(\S+)\s*$"),
)
_COOKIE_HEADER_RE = re.compile(r"(?im)^\s*cookie\s*:\s*(.+?)\s*$")
_COOKIE_LINE_RE = re.compile(r"^[A-Za-z0-9_\-%.]+=")


class UpstreamError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# --------------------------------------------------------------------------- #
# storage.json decryption (trae-desktop.js::decryptTraeStorageValue)
# --------------------------------------------------------------------------- #
def _xor(a: bytes, b: bytes) -> bytes:
    return bytes(left ^ (b[index] if index < len(b) else 0) for index, left in enumerate(a))


def _decrypt_payload(value: str) -> dict:
    try:
        buffer = base64.b64decode(value.strip() + "=" * (-len(value.strip()) % 4))
    except (ValueError, TypeError) as exc:
        raise ValueError("TRAE 登录态加密格式无法识别，请重新导出 storage.json") from exc
    if len(buffer) <= 102:
        raise ValueError("TRAE 登录态长度不足，请重新导出 storage.json")
    header = buffer[:6]
    if header == _HEADER_AES:
        salt = _xor(_SALT_A, _SALT_B)
    elif header == _HEADER_PRIVATE:
        raise ValueError("该 TRAE 私有版本登录态暂不支持导入")
    else:
        raise ValueError("TRAE 登录态加密格式无法识别，请重新导出 storage.json")
    random_part = buffer[6:38]
    cipher_text = buffer[38:]
    first = hashlib.sha512(random_part).digest()
    derived = hashlib.sha512(first + salt).digest()
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError as exc:  # pragma: no cover - cryptography ships with Fernet
        raise ValueError("运行环境缺少解密依赖") from exc
    decryptor = Cipher(
        algorithms.AES(derived[:16]),
        modes.CBC(derived[16:32]),
    ).decryptor()
    plain = decryptor.update(cipher_text) + decryptor.finalize()
    if len(plain) < 64 + 1:
        raise ValueError("TRAE 登录态校验失败")
    pad = plain[-1]
    if pad < 1 or pad > 16 or plain[-pad:] != bytes([pad]) * pad:
        raise ValueError("TRAE 登录态校验失败")
    plain = plain[:-pad]
    if len(plain) < 64:
        raise ValueError("TRAE 登录态校验失败")
    expected, body = plain[:64], plain[64:]
    if expected != hashlib.sha512(body).digest():
        raise ValueError("TRAE 登录态校验失败")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise ValueError("TRAE 登录态内容不是 JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("TRAE 登录态内容不是对象")
    return payload


def _uid_from_mapping(source: dict, keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = source.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
    return None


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
    nested = payload.get("data")
    if isinstance(nested, dict):
        uid = _uid_from_mapping(nested, ("id", "uid", "user_id", "sub"))
        if uid:
            return uid
    return _uid_from_mapping(payload, ("uid", "user_id", "sub"))


def _seed_hex(uid: str, label: str, length: int) -> str:
    return hashlib.sha256(f"trae:{label}:{uid}".encode("utf-8")).hexdigest()[:length]


def _seed_device_id(uid: str) -> str:
    """Stable 15-digit TRAE CN device id, never starting with 0.

    Magpie 0.2.71 (plugins#2354): TRAE CN clients register a 15-digit
    ``device_id`` plus a 64-hex ``machine_id``; the old 16-digit/32-hex shapes
    were rejected with 4011 on the same account. A stored auth cannot be
    rebound in place, so this is only used for newly imported web logins.
    """
    digest = hashlib.sha256(f"trae:device:{uid}".encode("utf-8")).hexdigest()
    low = 10 ** 14
    return str(low + int(digest, 16) % (9 * low))


def _seed_machine_id(uid: str) -> str:
    """Stable 64-hex TRAE CN machine id matching the client's shape."""
    return hashlib.sha512(f"trae:machine:{uid}".encode("utf-8")).hexdigest()[:64]


def _timestamp(value: object) -> int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        epoch = int(value)
        return epoch // 1000 if epoch > 10_000_000_000 else epoch
    if isinstance(value, str) and value.isdigit():
        epoch = int(value)
        return epoch // 1000 if epoch > 10_000_000_000 else epoch
    if isinstance(value, str) and value.strip():
        from datetime import datetime, timezone

        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp())
    return None


# --------------------------------------------------------------------------- #
# web login state (Cookie / JWT / GetUserToken response)
# --------------------------------------------------------------------------- #
def _web_token_from_text(text: str) -> str | None:
    stripped = text.strip()
    if (
        stripped.startswith("eyJ")
        and "\n" not in stripped
        and " " not in stripped
        and ";" not in stripped
    ):
        return stripped
    for line in stripped.splitlines():
        for pattern in _TOKEN_LINE_PATTERNS:
            match = pattern.match(line)
            if match:
                return match.group(1).strip()
    return None


def _cookie_from_text(text: str) -> str | None:
    match = _COOKIE_HEADER_RE.search(text)
    if match:
        cookie = match.group(1).strip()
        return cookie or None
    stripped = text.strip()
    if "\n" in stripped:
        return None
    if "=" not in stripped or "://" in stripped:
        return None
    if _COOKIE_LINE_RE.match(stripped):
        return stripped
    return None


def _fetch_web_token(
    cookie: str, transport: httpx.BaseTransport | None
) -> tuple[str, int | None, str | None]:
    """Exchange a www.trae.cn Cookie for the web JWT (GetUserToken)."""
    try:
        with client(transport, timeout=20.0) as http:
            response = http.post(
                f"{WEB_API_BASE}{USER_TOKEN_PATH}",
                headers={
                    "Cookie": cookie,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": WEB_UA,
                    "Origin": WEB_BASE,
                    "Referer": f"{WEB_BASE}/agent",
                },
                content=b"{}",
            )
    except httpx.HTTPError:
        raise ValueError("无法连接 TRAE 网页服务，请检查网络后重试")
    status = response.status_code
    if status in (401, 403):
        raise ValueError(WEB_EXPIRED_REASON)
    if status != 200:
        raise ValueError(
            f"获取 TRAE 网页令牌失败（HTTP {status}），请稍后重试或重新复制 Cookie"
        )
    body = json_of(response)
    if body is None:
        raise ValueError(
            "TRAE 网页令牌接口返回异常（不是 JSON，可能是网页验证页），请从 api.trae.cn 的请求重新复制 Cookie"
        )
    box = body.get("Result") if isinstance(body.get("Result"), dict) else body
    token = as_text(box, "Token", "token", "access_token", "accessToken")
    if not token:
        raise ValueError("TRAE 网页令牌接口未返回令牌，请重新复制 Cookie")
    expires_at = _timestamp(
        box.get("ExpiredAt") or box.get("expiredAt") or body.get("ExpiredAt")
    )
    user_id = as_text(box, "UserID", "userId") or as_text(body, "UserID", "userId")
    return token, expires_at, user_id


def _web_record(
    token: str,
    cookie: str | None,
    expires_at: int | None,
    fallback_uid: str | None = None,
) -> dict:
    uid = _jwt_uid(token) or (fallback_uid.strip() if fallback_uid else None)
    if not uid:
        raise ValueError("无法从 TRAE 令牌中解析用户 ID，请确认粘贴的是完整 JWT")
    return {
        "access_token": token,
        "refresh_token": None,
        "cookie": cookie,
        "uid": uid,
        "nickname": None,
        "expires_at": expires_at,
        "refresh_expires_at": None,
        "api_host": BASE,
        "device_id": _seed_device_id(uid),
        "machine_id": _seed_machine_id(uid),
        "ide_version": IDE_VERSION,
        "client_id": IDE_CLIENT_ID,
        "region": "CN",
    }


def _desktop_record(record: dict) -> dict:
    token = (
        as_text(record, "token", "access_token", "accessToken", "accessTokenJwt")
    )
    if not token:
        raise ValueError("登录态里没有找到 access token，请重新导出")
    uid = (
        as_text(record, "user_id", "userId", "uid")
        or _jwt_uid(token)
    )
    if not uid:
        raise ValueError("登录态缺少 user_id，请重新导出")
    host = as_text(record, "host", "api_host", "apiHost") or BASE
    if "trae.ai" in host.lower():
        raise ValueError("检测到 TRAE 国际版（trae.ai），国际版没有每日签到")
    if not host.startswith("https://api.trae.cn"):
        host = BASE
    refresh_token = as_text(record, "refresh_token", "refreshToken")
    return {
        "access_token": token,
        "refresh_token": refresh_token,
        "cookie": None,
        "uid": uid,
        "nickname": as_text(record, "nickname", "user_name", "userName", "name"),
        "expires_at": _timestamp(record.get("expired_at") or record.get("expiredAt")),
        "refresh_expires_at": _timestamp(
            record.get("refresh_expired_at") or record.get("refreshExpiredAt")
        ),
        "api_host": host,
        "device_id": as_text(record, "device_id", "deviceId")
        or _seed_device_id(uid),
        "machine_id": as_text(record, "machine_id", "machineId")
        or _seed_machine_id(uid),
        "ide_version": as_text(record, "ide_version", "ideVersion") or IDE_VERSION,
        "client_id": SOLO_CLIENT_ID
        if (as_text(record, "client_id", "clientId") or "").lower().startswith("en1")
        else IDE_CLIENT_ID,
        "region": "CN",
    }


def _parse_json_import(text: str) -> dict:
    try:
        document = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ValueError("这不是有效的 TRAE 登录态 JSON，请重新导出") from exc
    if not isinstance(document, dict):
        raise ValueError("这不是有效的 TRAE 登录态 JSON，请重新导出")
    if _STORAGE_KEY in document:
        value = document.get(_STORAGE_KEY)
        if not isinstance(value, str) or not value.strip():
            raise ValueError("storage.json 里的 TRAE 登录态为空")
        return _desktop_record(_decrypt_payload(value))
    source = document.get("Result") if isinstance(document.get("Result"), dict) else None
    if source is not None or "Token" in document:
        box = source if source is not None else document
        token = as_text(box, "Token", "token", "access_token", "accessToken")
        if token:
            expires_at = _timestamp(
                box.get("ExpiredAt")
                or box.get("expiredAt")
                or box.get("expires_at")
                or document.get("ExpiredAt")
                or document.get("expiredAt")
            )
            fallback_uid = as_text(box, "UserID", "userId", "uid") or (
                as_text(document, "UserID", "userId", "uid") if source is not None else None
            )
            return _web_record(token, None, expires_at, fallback_uid)
        if source is not None:
            raise ValueError("TRAE 网页令牌接口未返回令牌，请重新复制 Cookie")
    return _desktop_record(document)


def parse_import(raw: str, transport: httpx.BaseTransport | None = None) -> dict:
    """Parse a pasted TRAE login state (desktop storage.json or web session)."""
    text = raw.strip() if isinstance(raw, str) else ""
    if not text:
        raise ValueError("请粘贴 TRAE 网页 Cookie / Cloud-IDE-JWT 或导出 storage.json")
    if text.startswith("{"):
        return _parse_json_import(text)
    token = _web_token_from_text(text)
    if token is not None:
        return _web_record(token, None, None)
    cookie = _cookie_from_text(text)
    if cookie is None:
        raise ValueError(
            "无法识别 TRAE 登录态，请粘贴网页 Cookie / Cloud-IDE-JWT 或导出 storage.json"
        )
    token, expires_at, fallback_uid = _fetch_web_token(cookie, transport)
    return _web_record(token, cookie, expires_at, fallback_uid)


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
def _headers(auth: dict) -> dict[str, str]:
    uid = str(auth.get("uid") or "")
    device_id = str(auth.get("device_id") or _seed_device_id(uid))
    machine_id = str(auth.get("machine_id") or _seed_machine_id(uid))
    ide_version = str(auth.get("ide_version") or IDE_VERSION)
    return {
        "Authorization": f"Cloud-IDE-JWT {auth.get('access_token', '')}",
        "X-Cloudide-Token": str(auth.get("access_token") or ""),
        "X-Uid": uid,
        "X-App-Id": APP_ID,
        "X-Device-Id": device_id,
        "X-Machine-Id": machine_id,
        "X-Request-Id": str(uuid.uuid4()),
        "X-Ide-Version": ide_version,
        "X-Ide-Version-Code": IDE_VERSION_CODE,
        "X-Device-Type": DEVICE_TYPE,
        "X-Os-Version": OS_VERSION,
        "User-Agent": CLIENT_UA,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _request(
    path: str,
    auth: dict,
    transport: httpx.BaseTransport | None,
) -> tuple[int, dict | None]:
    host = str(auth.get("api_host") or BASE).rstrip("/")
    if not host.startswith("https://api.trae.cn"):
        raise UpstreamError(0, "TRAE 登录态的目标主机不在白名单")
    try:
        with client(transport, timeout=20.0) as http:
            response = http.post(
                f"{host}{path}",
                headers=_headers(auth),
                content=json.dumps(CHECKIN_BODY).encode("utf-8"),
            )
    except httpx.HTTPError:
        raise UpstreamError(0, "TRAE 服务网络不可用")
    return response.status_code, json_of(response)


def _code(body: dict | None) -> int | None:
    return as_int(body, "code")


def _auth_expired_reason(auth: dict) -> str:
    return WEB_EXPIRED_REASON if auth.get("cookie") else "TRAE 登录态已失效，请重新导出"


def probe(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    now: int | None = None,
) -> Probe:
    if platform_id != PLATFORM_ID:
        raise UnsupportedOperation("该平台暂无 TRAE 探测实现")
    if not auth.get("access_token") or not auth.get("uid"):
        return Probe("AUTH_REQUIRED", safe_reason="TRAE 登录态缺少 token 或 uid")
    try:
        status, body = _request(STATUS_PATH, auth, transport)
    except UpstreamError as exc:
        if exc.status == 0 and "白名单" in exc.message:
            return Probe("FAILED", 0, exc.message)
        return Probe("RETRY_WAIT", 0, exc.message, retry_after=30)
    if status in (401, 403):
        return Probe("AUTH_REQUIRED", status, _auth_expired_reason(auth))
    if status == 429:
        return Probe("RETRY_WAIT", status, "TRAE 请求过于频繁，稍后重试", retry_after=30)
    if status >= 500:
        return Probe("RETRY_WAIT", status, "TRAE 服务暂时不可用，稍后重试", retry_after=30)
    if status != 200:
        return Probe("FAILED", status, f"TRAE 返回 HTTP {status}")
    code = _code(body)
    if code not in (0, None):
        return Probe("FAILED", status, as_text(body, "message", "msg") or f"TRAE 返回 code={code}")
    checked_in = as_bool(body, "checked_in", "checkedIn")
    active = as_bool(body, "enable", "active")
    daily = as_int(body, "credits")
    total = as_int(body, "total_credits", "totalCredits")
    return Probe(
        "SUCCESS",
        status,
        eligibility="ELIGIBLE",
        claimed_today=checked_in,
        active=True if active is None else active,
        daily_credit=credit_text(daily),
        total_credits=credit_text(total),
    )


def claim(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
    *,
    now: int | None = None,
) -> Claim:
    if platform_id != PLATFORM_ID:
        raise UnsupportedOperation("该平台暂无 TRAE 签到实现")
    if not auth.get("access_token") or not auth.get("uid"):
        return Claim("AUTH_REQUIRED", safe_reason="TRAE 登录态缺少 token 或 uid")
    try:
        status, body = _request(CLAIM_PATH, auth, transport)
    except UpstreamError as exc:
        if exc.status == 0 and "白名单" in exc.message:
            return Claim("FAILED", 0, exc.message)
        return Claim("RETRY_WAIT", 0, exc.message, retry_after=30, processing=True)
    if status in (401, 403):
        return Claim("AUTH_REQUIRED", status, _auth_expired_reason(auth))
    if status == 429:
        return Claim("RETRY_WAIT", status, "TRAE 签到请求过于频繁", retry_after=30, processing=True)
    if status >= 500:
        return Claim("RETRY_WAIT", status, "TRAE 签到服务暂时不可用", retry_after=30, processing=True)
    if status != 200:
        return Claim("FAILED", status, f"TRAE 签到失败（HTTP {status}）")
    code = _code(body)
    msg = as_text(body, "message", "msg") or ""
    if code == 9074:
        return Claim("NEEDS_HUMAN", status, "TRAE 设备校验未通过，请在客户端重新登录后导入")
    if code not in (0, None):
        if "已签到" in msg or "已经" in msg:
            return Claim("ALREADY", status, "今天已签到", credit="0")
        return Claim("FAILED", status, msg or f"TRAE 签到失败（code={code}）")
    gained = as_int(body, "gained_credits", "credits_gained", "extra_credits", "credits")
    return Claim("SUCCESS", status, credit=credit_text(gained if gained is not None else 0))


def balance(
    platform_id: str,
    auth: dict,
    transport: httpx.BaseTransport | None = None,
) -> object:
    raise UnsupportedOperation("TRAE CN 未读取到可信的积分余额接口")


def supports_balance() -> bool:
    return False


def refresh(platform_id: str, auth: dict, transport: httpx.BaseTransport | None = None) -> dict | None:
    """Renew the access token.

    Web logins re-exchange the stored cookie through ``GetUserToken``; desktop
    logins fall back to the legacy OAuth exchange (AutoCredit ``exchange_token``).
    """
    if platform_id != PLATFORM_ID:
        return None
    cookie = auth.get("cookie")
    if isinstance(cookie, str) and cookie.strip():
        try:
            token, expires_at, _ = _fetch_web_token(cookie.strip(), transport)
        except ValueError:
            return None
        if not token:
            return None
        return {
            "access_token": token,
            "cookie": cookie,
            "expires_at": expires_at,
        }
    refresh_token = auth.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        return None
    host = str(auth.get("api_host") or BASE).rstrip("/")
    if not host.startswith("https://api.trae.cn"):
        return None
    body = {
        "ClientID": str(auth.get("client_id") or IDE_CLIENT_ID),
        "RefreshToken": refresh_token,
        "ClientSecret": "-",
        "UserID": str(auth.get("uid") or ""),
    }
    try:
        with client(transport, timeout=30.0) as http:
            response = http.post(
                f"{host}{EXCHANGE_PATH}",
                headers={"Content-Type": "application/json", "User-Agent": EXCHANGE_UA},
                json=body,
            )
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    payload = json_of(response) or {}
    result = payload.get("Result") if isinstance(payload.get("Result"), dict) else {}
    token = as_text(result, "Token", "token")
    if not token:
        return None
    return {
        "access_token": token,
        "refresh_token": as_text(result, "RefreshToken", "refresh_token") or refresh_token,
        "expires_at": now_ts() + (as_int(result, "TokenExpireIn", "ExpiresIn") or 0) or None,
    }
