"""Server-side WorkBuddy QR/login sessions (CONTRACT §12.1).

The browser only sees ``auth_url`` and a state; tokens are exchanged server-side
and stored encrypted. GET may poll the upstream once so a session advances even
without a background worker; the scheduler also calls ``scan`` periodically.
"""
from __future__ import annotations

import base64
import json
import threading
import uuid
from urllib.parse import quote

import httpx

from ..adapters import manifest, minimax_real, workbuddy_real
from ..core.clock import now_ts, to_iso
from ..core.ids import new_account_id
from ..db import repositories as repo
from ..db.connection import Database
from . import credentials, provider_login

BASE = "https://copilot.tencent.com"
BASE_GLOBAL = "https://www.workbuddy.ai"
UA = "CLI/2.63.2 CodeBuddy/2.63.2"
SESSION_TTL_SECONDS = 15 * 60
POLL_AFTER_MS = 1500
AUTH_HOSTS = frozenset({"copilot.tencent.com", "www.codebuddy.cn", "www.workbuddy.ai"})
_TRANSPORT: httpx.BaseTransport | None = None  # tests only
_STORE_LOCK = threading.Lock()


def _base(region: str) -> str:
    return BASE_GLOBAL if region == "GLOBAL" else BASE


class SessionError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        transport=transport if transport is not None else _TRANSPORT,
        timeout=15.0,
        follow_redirects=False,
        trust_env=False,
    )


def _headers() -> dict[str, str]:
    return {"User-Agent": UA, "Accept": "application/json"}


def _json(response: httpx.Response) -> dict | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _data(payload: dict | None) -> dict | None:
    if not isinstance(payload, dict):
        return None
    value = payload.get("data")
    return value if isinstance(value, dict) else payload


def _start_upstream(
    region: str, transport: httpx.BaseTransport | None = None
) -> tuple[str, str] | None:
    """Ported from login.sh::step1_get_auth_state / login_quick.py auth-state block.

    Keeps the reference field fallbacks (authUrl/auth_url/AuthURL,
    state/State) and the reference fallback ``/login?state=...&platform=CLI``
    when the upstream omits authUrl.
    """
    try:
        with _client(transport) as client:
            response = client.post(
                f"{_base(region)}/v2/plugin/auth/state?platform=CLI",
                headers={**_headers(), "Content-Type": "application/json"},
                json={},
            )
    except httpx.HTTPError:
        return None
    payload = _json(response)
    data = _data(payload)
    if not isinstance(data, dict):
        return None
    auth_url = (
        data.get("authUrl") or data.get("auth_url") or data.get("AuthURL")
    )
    state = data.get("state") or data.get("State")
    if not isinstance(state, str) or not state:
        return None
    if not isinstance(auth_url, str) or not auth_url:
        auth_url = (
            f"{_base(region)}/login?state={quote(state, safe='')}&platform=CLI"
        )
    if not auth_url.startswith("https://"):
        return None
    try:
        host = httpx.URL(auth_url).host
    except (TypeError, ValueError):
        return None
    if host not in AUTH_HOSTS or (region == "GLOBAL" and host != "www.workbuddy.ai"):
        return None
    return auth_url, state


def _token_upstream(
    region: str, state: str, transport: httpx.BaseTransport | None = None
) -> dict | None:
    """Ported from login.sh::step3_poll_token / login_quick.py token polling.

    The caller decides the 2s cadence and 15-minute deadline; this function
    performs exactly one poll and normalizes snake_case/camelCase fields.
    """
    try:
        with _client(transport) as client:
            response = client.get(
                f"{_base(region)}/v2/plugin/auth/token",
                params={"state": state},
                headers=_headers(),
            )
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    payload = _json(response)
    code = payload.get("code") if payload else None
    if code not in (0, "0", 200, "200"):
        return None
    data = _data(payload)
    if not isinstance(data, dict):
        return None
    access = data.get("accessToken") or data.get("access_token")
    if not isinstance(access, str) or not access.strip():
        return None
    return data


def _account_upstream(
    region: str,
    state: str,
    access_token: str,
    transport: httpx.BaseTransport | None = None,
) -> dict | None:
    """Ported from login.sh::step4_get_account.

    Sends the same GET /v2/plugin/login/account?state=... with Bearer auth;
    callers fall back to JWT uid when the upstream omits or rejects it.
    """
    try:
        with _client(transport) as client:
            response = client.get(
                f"{_base(region)}/v2/plugin/login/account",
                params={"state": state},
                headers={**_headers(), "Authorization": f"Bearer {access_token}"},
            )
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    payload = _json(response)
    code = payload.get("code") if payload else None
    if code not in (0, "0", 200, "200"):
        return None
    data = _data(payload)
    return data if isinstance(data, dict) else None


def _jwt_exp(token: str) -> int | None:
    parts = token.split(".")
    if len(parts) < 2:
        return None
    try:
        raw = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")))
    except (ValueError, UnicodeError):
        return None
    value = payload.get("exp") if isinstance(payload, dict) else None
    return int(value) if isinstance(value, (int, float)) else None


def _jwt_uid(token: str) -> str | None:
    """Ported from login.sh::decode_jwt_uid / login_quick.py JWT account block."""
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
    value = payload.get("uid") or payload.get("sub") or payload.get("user_id")
    return value.strip() if isinstance(value, str) and value.strip() else None


def _expires(data: dict, access: str) -> int | None:
    value = data.get("expiresAt") or data.get("expires_at")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        epoch = int(value)
        if epoch > 10_000_000_000:
            epoch //= 1000
        return epoch
    if isinstance(value, str) and value.isdigit():
        epoch = int(value)
        return epoch // 1000 if epoch > 10_000_000_000 else epoch
    seconds = _seconds(data, "expiresIn", "expires_in", "tokenExpiresIn")
    if seconds is not None:
        return now_ts() + seconds
    return _jwt_exp(access)


def _seconds(data: dict, *keys: str) -> int | None:
    for key in keys:
        value = data.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            parsed = int(value)
            if 0 <= parsed <= 366 * 86400:
                return parsed
    return None


def _row(conn, session_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM auth_sessions WHERE id=?", (session_id,)
    ).fetchone()
    if row is None:
        return None
    return {key: row[key] for key in row.keys()}


def _is_device_code(row: dict) -> bool:
    """DEVICE_CODE 会话一律交给 provider_login 按 platform_id 选主机轮询。

    以前这里只认 minimax_real（国内版），国际版 minimax_intl 的设备码会话就
    掉进了 WorkBuddy 的扫码轮询分支——往 www.workbuddy.ai 拿着 MiniMax 的
    device_code 反复问，永远不会 AUTHORIZED（业主实测「登录了回来没反应」）。
    """
    if row.get("method") != "DEVICE_CODE":
        return False
    return str(row.get("platform_id") or "") in provider_login.DEVICE_MODULES


def session_owner(db: Database, session_id: str) -> int | None:
    """Return the user id that started ``session_id`` (None for legacy rows)."""
    with db.read() as conn:
        row = _row(conn, session_id)
    if row is None:
        return None
    value = row.get("owner_user_id")
    return int(value) if value is not None else None


def create(
    db: Database,
    *,
    platform_id: str,
    region: str = "CN",
    bound_account_id: str | None = None,
    transport: httpx.BaseTransport | None = None,
    cipher=None,
    method: str | None = None,
    payload: dict | None = None,
    owner_user_id: int | None = None,
) -> dict:
    methods = manifest.login_methods(platform_id)
    chosen = method or (methods[0] if methods else None)
    if platform_id == workbuddy_real.INTL_PLATFORM_ID:
        region = "GLOBAL"
    elif platform_id == workbuddy_real.PLATFORM_ID and region == "GLOBAL" and not bound_account_id:
        # Older clients used the CN platform with a region switch.
        platform_id = workbuddy_real.INTL_PLATFORM_ID
    elif platform_id != workbuddy_real.PLATFORM_ID:
        if cipher is None:
            raise SessionError("CONTRACT_NOT_VERIFIED", "登录会话目前仅支持 WorkBuddy", 409)
        try:
            return provider_login.create(
                db,
                cipher,
                platform_id=platform_id,
                region=region if region in ("CN", "GLOBAL") else "CN",
                method=chosen,
                payload=payload,
                bound_account_id=bound_account_id,
                transport=transport,
                owner_user_id=owner_user_id,
            )
        except provider_login.SessionError as exc:
            raise SessionError(exc.code, exc.message, exc.status) from exc
    if chosen != "QR":
        raise SessionError(
            "LOGIN_METHOD_UNSUPPORTED", "WorkBuddy 仅支持扫码登录", 409
        )
    if region not in ("CN", "GLOBAL"):
        raise SessionError("CONTRACT_NOT_VERIFIED", "未知区域", 409)
    if bound_account_id is not None:
        with db.read() as conn:
            account = repo.get_account(conn, bound_account_id)
        if account is None or account["archived_at"] is not None:
            raise SessionError("NOT_FOUND", "账号不存在", 404)
        if owner_user_id is not None and account.get("owner_user_id") != int(owner_user_id):
            raise SessionError("NOT_FOUND", "账号不存在", 404)
        if account["platform_id"] != platform_id:
            raise SessionError("CONTRACT_NOT_VERIFIED", "账号所属站点不匹配", 409)
    started = _start_upstream(region, transport)
    if started is None:
        raise SessionError("CONTRACT_NOT_VERIFIED", "登录服务暂时不可用", 503)
    auth_url, upstream_state = started
    moment = now_ts()
    session_id = f"authsess_{uuid.uuid4().hex}"
    with db.write() as conn:
        conn.execute(
            "UPDATE auth_sessions SET state='CANCELED', upstream_state=NULL, auth_url=NULL, "
            "updated_at=? WHERE state='PENDING'",
            (moment,),
        )
        conn.execute(
            "INSERT INTO auth_sessions(id, platform_id, region, method, state, upstream_state, "
            "auth_url, expires_at, poll_after_ms, account_id, bound_account_id, "
            "safe_reason, created_at, updated_at, owner_user_id) "
            "VALUES (?, ?, ?, 'QR', 'PENDING', ?, ?, ?, ?, NULL, ?, NULL, ?, ?, ?)",
            (
                session_id,
                platform_id,
                region,
                upstream_state,
                auth_url,
                moment + SESSION_TTL_SECONDS,
                POLL_AFTER_MS,
                bound_account_id,
                moment,
                moment,
                owner_user_id,
            ),
        )
        row = _row(conn, session_id)
    return _payload(row)


def get(
    db: Database,
    cipher,
    session_id: str,
    *,
    transport: httpx.BaseTransport | None = None,
    poll: bool = True,
) -> dict | None:
    with db.read() as conn:
        row = _row(conn, session_id)
    if row is None:
        return None
    if row["state"] == "PENDING":
        if now_ts() >= int(row["expires_at"]):
            _finish(db, session_id, "EXPIRED", reason="登录会话已过期")
        elif poll:
            if _is_device_code(row):
                provider_login.poll(db, cipher, row, transport)
            else:
                _poll(db, cipher, row, transport)
    with db.read() as conn:
        row = _row(conn, session_id)
        account = None
        masked_uid = None
        if row is not None and row["state"] == "AUTHORIZED" and row["account_id"]:
            account = repo.get_account(conn, row["account_id"])
            if account is not None:
                external = credentials.external_account(conn, account["id"]) or {}
                masked_uid = external.get("masked_uid")
    return _payload(row, account, masked_uid)


def cancel(db: Database, session_id: str) -> bool:
    with db.write() as conn:
        row = _row(conn, session_id)
        if row is None:
            return False
        # Synchronous PAT/IMPORT validation cannot be canceled (owner ruling),
        # and an already authorized session keeps its credential.
        if row["state"] == "AUTHORIZED":
            raise SessionError(
                "SESSION_NOT_CANCELABLE", "已授权的登录会话不能取消", 409
            )
        if row["method"] in ("PAT", "IMPORT") and row["state"] != "PENDING":
            raise SessionError(
                "SESSION_NOT_CANCELABLE", "同步校验的登录会话不能取消", 409
            )
        if row["state"] == "PENDING":
            conn.execute(
                "UPDATE auth_sessions SET state='CANCELED', upstream_state=NULL, auth_url=NULL, "
                "updated_at=? WHERE id=?",
                (now_ts(), session_id),
            )
    return True


def _finish(db: Database, session_id: str, state: str, *, reason: str | None = None,
            account_id: str | None = None) -> None:
    with db.write() as conn:
        conn.execute(
            "UPDATE auth_sessions SET state=?, safe_reason=?, "
            "account_id=COALESCE(?, account_id), updated_at=? WHERE id=?",
            (state, reason, account_id, now_ts(), session_id),
        )


def _find_by_uid(
    db: Database,
    cipher,
    platform_id: str,
    uid: str,
    owner_user_id: int | None = None,
) -> dict | None:
    """Find an existing account for *this* owner only.

    Normal users must never bind to (and overwrite) another user's private
    account or an admin's shared account just because the upstream uid matches;
    admins only reuse the shared pool (owner_user_id IS NULL). Otherwise a new
    account owned by the requester is created.
    """
    with db.read() as conn:
        if owner_user_id is None:
            rows = conn.execute(
                "SELECT * FROM accounts WHERE platform_id=? AND archived_at IS NULL "
                "AND owner_user_id IS NULL",
                (platform_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM accounts WHERE platform_id=? AND archived_at IS NULL "
                "AND owner_user_id=?",
                (platform_id, int(owner_user_id)),
            ).fetchall()
    for account in (dict(row) for row in rows):
        with db.read() as conn:
            auth = credentials.load_cli_auth(conn, cipher, account)
        if auth is not None and auth.get("uid") == uid:
            return account
    return None


def _unique_label(conn, platform_id: str, nickname: str | None, uid: str) -> str:
    base = (nickname or "").strip()[:40] or f"WorkBuddy-{uid[-4:]}"
    label = base
    suffix = 2
    while repo.get_account_by_label(conn, platform_id, label) is not None:
        label = f"{base} ({suffix})"[:40]
        suffix += 1
    return label


def _domain(row: dict, data: dict) -> str:
    if row["platform_id"] == workbuddy_real.INTL_PLATFORM_ID:
        return "www.workbuddy.ai"
    raw = data.get("domain")
    if isinstance(raw, str) and raw.strip():
        text = raw.strip().lower()
        if text in ("www.codebuddy.cn", "www.workbuddy.ai", "workbuddy.ai"):
            return text
    return "www.workbuddy.ai" if row["region"] == "GLOBAL" else "www.codebuddy.cn"


def _store_account(db: Database, cipher, row: dict, uid: str, data: dict) -> dict | None:
    with _STORE_LOCK:
        return _store_account_locked(db, cipher, row, uid, data)


def _store_account_locked(
    db: Database, cipher, row: dict, uid: str, data: dict
) -> dict | None:
    access = data["accessToken"] if "accessToken" in data else data["access_token"]
    refresh = data.get("refreshToken") or data.get("refresh_token")
    expires_at = _expires(data, access)
    refresh_expires_at = None
    raw_refresh_exp = data.get("refreshExpiresAt") or data.get("refresh_expires_at")
    if isinstance(raw_refresh_exp, (int, float)):
        refresh_expires_at = int(raw_refresh_exp)
    token_expires_in = _seconds(data, "expiresIn", "tokenExpiresIn")
    refresh_token_expires_in = _seconds(data, "refreshExpiresIn")
    nickname = data.get("nickname") or data.get("name")
    with db.write() as conn:
        if row["bound_account_id"]:
            account = repo.get_account(conn, row["bound_account_id"])
            if account is None:
                return None
            row_owner = row.get("owner_user_id")
            if row_owner is not None and account.get("owner_user_id") != int(row_owner):
                return None
            existing = credentials.load_cli_auth(conn, cipher, account)
            if existing is not None and existing.get("uid") != uid:
                return None
        else:
            owner_user_id = row.get("owner_user_id")
            if owner_user_id is not None:
                owner_user_id = int(owner_user_id)
            account = _find_by_uid(
                db, cipher, row["platform_id"], uid, owner_user_id=owner_user_id
            )
            existing = None
            if account is not None:
                existing = credentials.load_cli_auth(conn, cipher, account)
            if account is None:
                account_id = new_account_id()
                label = _unique_label(conn, row["platform_id"], nickname, uid)
                repo.create_account(
                    conn,
                    account_id=account_id,
                    platform_id=row["platform_id"],
                    label=label,
                    auth_status="VALID",
                    enabled=False,
                    eligibility="UNKNOWN",
                    owner_user_id=owner_user_id,
                )
                # M17: a scan-created account holds an official real login
                # state, so it defaults to live execution. Re-login of an
                # existing account never changes its switch.
                repo.update_account(conn, account_id, live_enabled=1)
                repo.upsert_schedule(
                    conn,
                    account_id=account_id,
                    timezone_name="Asia/Shanghai",
                    local_time="08:00",
                    fallback_time="09:00",
                    window_start="07:00",
                    window_end="23:59",
                    enabled=False,
                )
                account = repo.get_account(conn, account_id)
        if account is None:
            return None
        existing_row = repo.get_credential(conn, account["id"])
        if existing_row is not None and existing_row["format"] != credentials.CLI_FORMAT:
            return None
        record = {
            "access_token": access,
            "uid": uid,
            "nickname": nickname if isinstance(nickname, str) else None,
            "domain": _domain(row, data),
            "region": row["region"],
            "enterprise_id": data.get("enterprise_id")
            or data.get("enterpriseId")
            or "",
            "expires_at": expires_at,
            "refresh_token": refresh if isinstance(refresh, str) else None,
            "refresh_expires_at": refresh_expires_at,
            "token_expires_in": token_expires_in,
            "refresh_token_expires_in": refresh_token_expires_in,
        }
        if existing_row is None:
            credentials.store_cli_auth(conn, cipher, account=account, record=record)
        else:
            credentials.save_cli_tokens(
                conn,
                cipher,
                account=account,
                access_token=access,
                refresh_token=record["refresh_token"],
                expires_at=expires_at,
                refresh_expires_at=refresh_expires_at,
                token_expires_in=token_expires_in,
                refresh_token_expires_in=refresh_token_expires_in,
                actor="login-session",
                profile=record,
            )
        repo.update_account(conn, account["id"], auth_status="VALID")
        repo.audit(
            conn,
            "auth.session.authorized",
            account["id"],
            "扫码登录成功，token 已加密入库；不记录 token",
            actor="login-session",
        )
        return repo.get_account(conn, account["id"])


def _poll(db: Database, cipher, row: dict, transport) -> None:
    data = _token_upstream(row["region"], row["upstream_state"], transport)
    if data is None:
        return
    access = data.get("accessToken") or data.get("access_token")
    info = _account_upstream(row["region"], row["upstream_state"], access, transport)
    # login.sh::step4_get_account falls back to JWT claims and "unknown"
    # rather than failing the whole login when the account endpoint is down.
    info = info if isinstance(info, dict) else {}
    uid = (
        info.get("uid")
        or info.get("UID")
        or info.get("userId")
        or _jwt_uid(access)
    )
    if type(uid) is int and uid > 0:
        uid = str(uid)
    if not isinstance(uid, str) or not uid.strip():
        _finish(db, row["id"], "FAILED", reason="登录账号缺少 uid")
        return
    uid = uid.strip()
    nickname = info.get("nickname") or info.get("Nickname") or f"User-{uid}"
    enterprise_id = (
        info.get("enterprise_id")
        or info.get("enterpriseId")
        or info.get("EnterpriseID")
        or ""
    )
    if row["bound_account_id"]:
        with db.read() as conn:
            account = repo.get_account(conn, row["bound_account_id"])
            existing = (
                credentials.load_cli_auth(conn, cipher, account) if account else None
            )
        if existing is not None and existing.get("uid") != uid:
            _finish(db, row["id"], "FAILED", reason="账号不匹配")
            return
    data = {
        **data,
        **{k: v for k, v in info.items() if k not in data},
        "nickname": nickname,
        "enterprise_id": enterprise_id,
    }
    account = _store_account(db, cipher, row, uid, data)
    if account is None:
        _finish(db, row["id"], "FAILED", reason="无法绑定账号")
        return
    _finish(db, row["id"], "AUTHORIZED", account_id=account["id"])


def scan(db: Database, cipher) -> int:
    """Poll all pending sessions; used by the scheduler and tests."""
    with db.read() as conn:
        rows = conn.execute(
            "SELECT * FROM auth_sessions WHERE state='PENDING' ORDER BY created_at"
        ).fetchall()
    count = 0
    for raw in rows:
        row = {key: raw[key] for key in raw.keys()}
        if now_ts() >= int(row["expires_at"]):
            _finish(db, row["id"], "EXPIRED", reason="登录会话已过期")
            continue
        if _is_device_code(row):
            # 按会话自己的 poll_after_ms 节流（设备码官方 interval=3 秒）。
            # 前端 GET 也会轮询，后台再 2 秒一次就是双份请求，容易被限流。
            interval_ms = int(row.get("poll_after_ms") or 2000)
            last_ms = int(row.get("updated_at") or 0) * 1000
            if last_ms + interval_ms > now_ts() * 1000:
                continue
            provider_login.poll(db, cipher, row, None)
        else:
            _poll(db, cipher, row, None)
        count += 1
    return count


def _payload(row: dict | None, account: dict | None = None,
             masked_uid: str | None = None) -> dict:
    if row is None:
        return {}
    account_payload = None
    if row["state"] == "AUTHORIZED" and row["account_id"]:
        account_payload = {
            "id": row["account_id"],
            "label": account["label"] if account else None,
            "masked_uid": masked_uid,
        }
    reason = row["safe_reason"]
    auth_url = row["auth_url"] if row["state"] == "PENDING" else None
    verify_url = row["verify_url"] if row["state"] == "PENDING" else None
    # Only https links may be shown; an http upstream link is dropped with a
    # human-readable reason instead of being clickable.
    for raw in (auth_url, verify_url):
        if raw and not str(raw).startswith("https://"):
            auth_url = verify_url = None
            reason = reason or "上游返回的登录地址不是 https，已拒绝展示"
            break
    return {
        "id": row["id"],
        "platform_id": row["platform_id"],
        "method": row["method"],
        "state": row["state"],
        "account": account_payload,
        "auth_url": auth_url,
        "user_code": row["user_code"] if row["state"] == "PENDING" else None,
        "verify_url": verify_url,
        "expires_at": to_iso(int(row["expires_at"])),
        "poll_after_ms": int(row["poll_after_ms"]),
        "safe_reason": reason,
    }
