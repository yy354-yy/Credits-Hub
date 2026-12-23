"""Login flows: Qoder PAT, MiniMax/TRAE login-state import, MiniMax device code.

The QR flow lives in :mod:`app.services.login_sessions`; every non-QR method is
handled here and returns the same session payload shape, so the API and the
frontend keep one entry point (``POST /api/v1/auth/sessions``).

Rules kept from CONTRACT M21:

* Qoder invalid PAT is ``201 {state:"FAILED", safe_reason:"令牌无效或已过期，
  请在 Qoder 重新生成"}`` -- never a 5xx and never a token echo.
* A malformed import is the documented MiniMax wording.
* Only ``method=...`` may appear in the audit log; payloads are never logged,
  returned or stored outside the encrypted credential row.

M21g adds MiniMax ``DEVICE_CODE`` (RFC 8628 + S256 PKCE). ``create`` stores a
``PENDING`` session and never an access token; the existing
``GET /auth/sessions/{id}`` polls once per call and only then encrypts the
tokens, after which the session is ``AUTHORIZED``.
"""
from __future__ import annotations

import json
import re
import threading
import uuid

import httpx

from ..adapters import (
    live_dispatch,
    manifest,
    minimax_intl,
    minimax_real,
    qoder_real,
    sensenova_real,
    trae_real,
    api_credits,
    xfyun_real,
)
from ..adapters.livebase import AuthRejected, as_text
from ..core.clock import now_ts, to_iso
from ..core.ids import new_account_id
from ..db import repositories as repo
from . import credentials, executor, zhima_lane

POLL_AFTER_MS = 2000
SESSION_TTL_SECONDS = 15 * 60
_LOCK = threading.Lock()

# Test-only seam: MockTransport injected here never reaches the network.
_TRANSPORT: httpx.BaseTransport | None = None

# 芝麻只做文本转发，没有 adapter 模块，平台 id 直接沿用目录里的 zhima_cn。
ZHIMA_PLATFORM_ID = "zhima_cn"

# 走「网页授权 + 轮询」的设备码登录：国内版与国际版同一套 RFC 8628 流程，
# 只有授权主机不同（account.minimax.cn / account.minimax.io）。
DEVICE_MODULES = {
    minimax_real.PLATFORM_ID: minimax_real,
    minimax_intl.PLATFORM_ID: minimax_intl,
}

# 设备码是一次性的：前端的 GET 轮询与后台 session_scan 会同时到达同一个会话，
# 两次 POST /oauth2/token 只有一次能成功，另一次必得 400 invalid_grant。
# 用每会话一把锁串行化，输家看到状态已变就直接返回，不再打上游。
_POLL_LOCKS: dict[str, threading.Lock] = {}
_POLL_LOCKS_GUARD = threading.Lock()


def _poll_lock(session_id: str) -> threading.Lock:
    with _POLL_LOCKS_GUARD:
        lock = _POLL_LOCKS.get(session_id)
        if lock is None:
            lock = threading.Lock()
            _POLL_LOCKS[session_id] = lock
    return lock

# Qoder accepts the same PAT value through both entry points.
PROVIDER_METHODS = {
    qoder_real.PLATFORM_ID: ("PAT", "IMPORT"),
    # 国际版同样用 PAT；IMPORT 只是另一种「粘贴同一个 PAT」的入口。
    qoder_real.INTL_PLATFORM_ID: ("PAT", "IMPORT"),
    trae_real.PLATFORM_ID: ("IMPORT",),
    minimax_real.PLATFORM_ID: ("DEVICE_CODE", "IMPORT"),
    # 国际版同样是网页授权（account.minimax.io/oauth-authorize），2026-12-18 已实测
    # 设备码接口能签发；IMPORT 保留作备选。
    minimax_intl.PLATFORM_ID: ("DEVICE_CODE", "IMPORT"),
    # 讯飞 / 商汤没有浏览器登录，只有控制台 API 凭据，所以只开 IMPORT。
    **dict.fromkeys(api_credits.PLATFORMS, ("IMPORT",)),
    xfyun_real.PLATFORM_ID: ("IMPORT",),
    sensenova_real.PLATFORM_ID: ("IMPORT",),
    ZHIMA_PLATFORM_ID: ("SMS",),
}


class SessionError(Exception):
    def __init__(self, code: str, message: str, status: int):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def create(
    db,
    cipher,
    *,
    platform_id: str,
    region: str,
    method: str | None,
    payload: dict | None,
    bound_account_id: str | None = None,
    transport: httpx.BaseTransport | None = None,
    owner_user_id: int | None = None,
) -> dict:
    if platform_id not in PROVIDER_METHODS:
        raise SessionError("CONTRACT_NOT_VERIFIED", "该平台尚未接入这种登录方式", 409)
    if transport is None:
        transport = _TRANSPORT
    methods = manifest.login_methods(platform_id)
    chosen = method or (methods[0] if methods else None)
    allowed = PROVIDER_METHODS[platform_id]
    if chosen not in allowed:
        raise SessionError(
            "LOGIN_METHOD_UNSUPPORTED",
            f"该平台仅支持 {'/'.join(allowed)} 登录方式",
            409,
        )
    body = payload if isinstance(payload, dict) else {}
    if bound_account_id is not None:
        with db.read() as conn:
            account = repo.get_account(conn, bound_account_id)
        if account is None or account["archived_at"] is not None:
            raise SessionError("NOT_FOUND", "账号不存在", 404)
        if owner_user_id is not None and account.get("owner_user_id") != int(owner_user_id):
            raise SessionError("NOT_FOUND", "账号不存在", 404)
        if account["platform_id"] != platform_id:
            raise SessionError("CONTRACT_NOT_VERIFIED", "账号不属于该平台", 409)

    if platform_id in qoder_real.PLATFORM_IDS:
        pat_payload = body
        if chosen == "IMPORT":
            pat_payload = {"pat": _pat_from_import(body.get("auth_json"))}
        return _create_pat(
            db,
            cipher,
            platform_id=platform_id,
            region=region,
            method=chosen or "PAT",
            payload=pat_payload,
            bound_account_id=bound_account_id,
            transport=transport,
            owner_user_id=owner_user_id,
        )
    if platform_id == ZHIMA_PLATFORM_ID:
        return _create_sms(
            db,
            cipher,
            region=region,
            method=chosen or "SMS",
            payload=body,
            bound_account_id=bound_account_id,
            owner_user_id=owner_user_id,
        )
    if platform_id in DEVICE_MODULES and chosen == "DEVICE_CODE":
        return _create_device(
            db,
            platform_id=platform_id,
            region=region,
            bound_account_id=bound_account_id,
            transport=transport,
            owner_user_id=owner_user_id,
        )
    return _create_import(
        db,
        cipher,
        platform_id=platform_id,
        region=region,
        payload=body,
        bound_account_id=bound_account_id,
        transport=transport,
        owner_user_id=owner_user_id,
    )


# --------------------------------------------------------------------------- #
# 芝麻 SMS（手机号 + 短信验证码）
# --------------------------------------------------------------------------- #
_PHONE_RE = re.compile(r"^1\d{10}$")


def _sms_mask(phone: str) -> str:
    return f"{phone[:3]}****{phone[-4:]}" if len(phone) == 11 else phone


def _create_sms(
    db,
    cipher,
    *,
    region: str,
    method: str,
    payload: dict,
    bound_account_id: str | None,
    owner_user_id: int | None = None,
) -> dict:
    """手机号 + 短信验证码登录，同步完成：成功即 AUTHORIZED，不需要轮询。

    验证码由 ``POST /auth/sms/code`` 发出去，这里只做一次上游校验；凭据加密写入
    ``CLI_AUTH``（uid=手机号，kind=SMS），和 WorkBuddy/MiniMax 走同一条读取路径。
    任何失败都落 FAILED 会话并给出可读原因，不抛 5xx、不回显 token。
    """
    platform_id = ZHIMA_PLATFORM_ID
    phone = str(payload.get("phone") or "").strip()
    code = str(payload.get("code") or "").strip()
    captcha_id = payload.get("captcha_id")
    if not _PHONE_RE.match(phone):
        return _terminal(
            db,
            platform_id,
            method=method,
            region=region,
            state="FAILED",
            safe_reason="请填写 11 位中国大陆手机号",
        )
    if not code:
        return _terminal(
            db,
            platform_id,
            method=method,
            region=region,
            state="FAILED",
            safe_reason="请填写手机收到的短信验证码",
        )
    try:
        record = zhima_lane.login(
            phone, code, captcha_id if isinstance(captcha_id, str) else None
        )
    except zhima_lane.ZhimaError as exc:
        reason = exc.message or "芝麻登录失败，请重试"
        return _terminal(
            db,
            platform_id,
            method=method,
            region=region,
            state="FAILED",
            safe_reason=reason[:200],
        )
    mask = _sms_mask(phone)
    record = {**record, "uid": phone, "kind": "SMS", "region": region}
    try:
        account = _bind_account(
            db,
            cipher,
            platform_id=platform_id,
            uid=phone,
            nickname=mask,
            record=record,
            bound_account_id=bound_account_id,
            local_time="08:00",
            fallback_time="09:00",
            window_start="07:00",
            owner_user_id=owner_user_id,
        )
    except _BindError as exc:
        return _terminal(
            db,
            platform_id,
            method=method,
            region=region,
            state="FAILED",
            safe_reason=exc.reason,
        )
    _auto_validate(db, cipher, account, None)
    return _terminal(
        db,
        platform_id,
        method=method,
        region=region,
        state="AUTHORIZED",
        account_id=account["id"],
        note="芝麻短信登录成功；不记录 token",
    )


# --------------------------------------------------------------------------- #
# Qoder PAT
# --------------------------------------------------------------------------- #
def _create_pat(
    db,
    cipher,
    *,
    platform_id: str,
    region: str,
    method: str,
    payload: dict,
    bound_account_id: str | None,
    transport: httpx.BaseTransport | None,
    owner_user_id: int | None = None,
) -> dict:
    base = qoder_real.base_for(platform_id)
    label = qoder_real.label_for(platform_id)
    pat = payload.get("pat")
    if not isinstance(pat, str) or not pat.strip():
        return _terminal(
            db,
            platform_id,
            method=method,
            region=region,
            state="FAILED",
            safe_reason=f"请粘贴 {label} 访问令牌",
        )
    pat = pat.strip()
    try:
        if platform_id == qoder_real.INTL_PLATFORM_ID:
            info = qoder_real.fetch_account(pat, transport, base=base)
        else:
            info = qoder_real.fetch_account(pat, transport)
    except qoder_real.AuthRejected:
        return _terminal(
            db,
            platform_id,
            method=method,
            region=region,
            state="FAILED",
            safe_reason=f"令牌无效或已过期，请在{label}重新生成",
        )
    except qoder_real.UpstreamError:
        return _terminal(
            db,
            platform_id,
            method=method,
            region=region,
            state="FAILED",
            safe_reason=f"{label} 登录服务暂时不可用，请稍后重试",
        )
    uid = info["uid"]
    probe_result = qoder_real.probe(
        platform_id,
        {"access_token": pat, "uid": uid},
        transport,
    )
    if probe_result.outcome == "AUTH_REQUIRED":
        return _terminal(
            db,
            platform_id,
            method=method,
            region=region,
            state="FAILED",
            safe_reason=f"令牌无效或已过期，请在{label}重新生成",
        )
    record = {
        "access_token": pat,
        "uid": uid,
        "nickname": info.get("nickname"),
        "email": info.get("email"),
        "region": "GLOBAL" if platform_id == qoder_real.INTL_PLATFORM_ID else "CN",
        "kind": "PAT",
        "expires_at": None,
        "refresh_token": None,
    }
    try:
        account = _bind_account(
            db,
            cipher,
            platform_id=platform_id,
            uid=uid,
            nickname=info.get("nickname"),
            record=record,
            bound_account_id=bound_account_id,
            local_time="10:05",
            fallback_time="10:15",
            window_start="09:50",
            owner_user_id=owner_user_id,
        )
    except _BindError as exc:
        return _terminal(
            db, platform_id, method=method, region=region, state="FAILED", safe_reason=exc.reason
        )
    _apply_probe(db, account, probe_result, live_enabled=True)
    _auto_validate(db, cipher, account, transport)
    return _terminal(
        db,
        platform_id,
        method=method,
        region=region,
        state="AUTHORIZED",
        account_id=account["id"],
        note="PAT 校验成功；不记录令牌",
    )


# --------------------------------------------------------------------------- #
# MiniMax device code (RFC 8628 + S256 PKCE)
# --------------------------------------------------------------------------- #
def _create_device(
    db,
    *,
    platform_id: str = minimax_real.PLATFORM_ID,
    region: str,
    bound_account_id: str | None,
    transport: httpx.BaseTransport | None,
    owner_user_id: int | None = None,
) -> dict:
    module = DEVICE_MODULES[platform_id]
    try:
        started = module.start_device_login(transport)
    except module.UpstreamError as exc:
        return _terminal(
            db,
            platform_id,
            method="DEVICE_CODE",
            region=region,
            state="FAILED",
            safe_reason=str(exc) or "MiniMax 授权服务暂时不可用，请稍后重试",
        )
    moment = now_ts()
    session_id = f"authsess_{uuid.uuid4().hex}"
    # Only the device code + PKCE verifier are needed to poll. No token (and no
    # access token) is stored here; the verifier dies with the session.
    upstream = json.dumps(
        {"device_code": started["device_code"], "verifier": started["verifier"]},
        separators=(",", ":"),
    )
    with db.write() as conn:
        conn.execute(
            "UPDATE auth_sessions SET state='CANCELED', upstream_state=NULL, auth_url=NULL, "
            "updated_at=? WHERE state='PENDING'",
            (moment,),
        )
        conn.execute(
            "INSERT INTO auth_sessions(id, platform_id, region, method, state, "
            "upstream_state, auth_url, user_code, verify_url, expires_at, "
            "poll_after_ms, account_id, bound_account_id, safe_reason, "
            "created_at, updated_at, owner_user_id) "
            "VALUES (?, ?, ?, 'DEVICE_CODE', 'PENDING', ?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?, ?, ?)",
            (
                session_id,
                platform_id,
                region,
                upstream,
                started["auth_url"],
                started.get("user_code"),
                started["auth_url"],
                int(started["expires_at"]),
                int(started["interval_ms"]),
                bound_account_id,
                moment,
                moment,
                owner_user_id,
            ),
        )
        repo.audit(
            conn,
            "auth.session.create",
            session_id,
            f"platform={platform_id} method=DEVICE_CODE state=PENDING",
            actor="login-session",
        )
        row = _row(conn, session_id)
    return _payload(row, None, None)


def poll(
    db,
    cipher,
    row: dict,
    transport: httpx.BaseTransport | None = None,
) -> None:
    """Advance one PENDING device-code session (MiniMax CN / International)."""
    if transport is None:
        transport = _TRANSPORT
    module = DEVICE_MODULES.get(str(row.get("platform_id") or ""))
    if row.get("method") != "DEVICE_CODE" or module is None:
        return
    with _poll_lock(str(row["id"])):
        # 拿锁后重新确认还停在 PENDING：另一个轮询者可能刚把会话推成终态，
        # 此时再打上游只会白烧一次一次性设备码。
        with db.read() as conn:
            current = conn.execute(
                "SELECT state FROM auth_sessions WHERE id=?", (row["id"],)
            ).fetchone()
        if current is None or current["state"] != "PENDING":
            return
        _poll_device_code(db, cipher, row, transport, module)


def _poll_device_code(db, cipher, row: dict, transport, module) -> None:
    """真正打上游的那一步（调用方已持有会话锁）。"""
    try:
        pending = json.loads(row.get("upstream_state") or "{}")
    except (TypeError, ValueError):
        pending = {}
    if not isinstance(pending, dict):
        pending = {}
    device_code = pending.get("device_code")
    verifier = pending.get("verifier")
    if not isinstance(device_code, str) or not isinstance(verifier, str):
        _finish(db, row["id"], "FAILED", reason="登录会话数据缺失，请重新发起登录")
        return
    try:
        result = module.poll_device_login(
            {"device_code": device_code, "verifier": verifier}, transport
        )
    except module.UpstreamError:
        # Transient upstream trouble: keep PENDING, the next GET retries.
        return
    if isinstance(result, module.Pending):
        # 记一次「刚刚问过」，供 session_scan 按 poll_after_ms 节流：
        # 官方 interval=3，每个会话每 2 秒问一次会被上游限流。
        with db.write() as conn:
            conn.execute(
                "UPDATE auth_sessions SET updated_at=? WHERE id=? AND state='PENDING'",
                (now_ts(), row["id"]),
            )
        return
    if isinstance(result, module.Expired):
        _finish(db, row["id"], "FAILED", reason="登录授权已过期，请重新发起登录")
        return
    if isinstance(result, module.Denied):
        _finish(db, row["id"], "FAILED", reason="已在授权页拒绝登录")
        return
    try:
        profile = module.fetch_profile(result.access_token, transport)
    except (module.UpstreamError, AuthRejected) as exc:
        reason = "无法读取 MiniMax 账号资料，请重新登录"
        if module is minimax_intl:
            detail = "国际版资料接口拒绝了本次授权" if isinstance(exc, AuthRejected) else str(exc)
            reason = f"官网授权已完成，但{detail}。本站未绑定账号。"
        _finish(db, row["id"], "FAILED", reason=reason)
        return
    record = {
        "access_token": result.access_token,
        "refresh_token": result.refresh_token,
        "expires_at": result.expires_at,
        "uid": profile["uid"],
        "nickname": profile.get("nickname"),
        "email": profile.get("email"),
        "kind": "DEVICE",
        "region": row.get("region") or "CN",
    }
    try:
        account = _bind_account(
            db,
            cipher,
            platform_id=row["platform_id"],
            uid=profile["uid"],
            nickname=profile.get("nickname"),
            record=record,
            bound_account_id=row.get("bound_account_id"),
            local_time="09:00",
            fallback_time="09:30",
            window_start="08:00",
            owner_user_id=(
                int(row["owner_user_id"]) if row.get("owner_user_id") is not None else None
            ),
        )
    except _BindError as exc:
        _finish(db, row["id"], "FAILED", reason=exc.reason)
        return
    # Same as the import/PAT paths: a real login turns the account's live switch
    # on, then one VALIDATE probe settles REVIEW -> VALID/EXPIRED before the
    # session is reported AUTHORIZED.
    with db.write() as conn:
        repo.update_account(conn, account["id"], live_enabled=1)
    _auto_validate(db, cipher, account, transport)
    _finish(db, row["id"], "AUTHORIZED", account_id=account["id"])


def _finish(
    db,
    session_id: str,
    state: str,
    *,
    reason: str | None = None,
    account_id: str | None = None,
) -> None:
    """落最终态，带状态守卫。

    前端 GET 与后台 session_scan 会同时轮询同一个会话：设备码是一次性的，
    输掉竞争的那一次会拿到 400（invalid_grant），以前它会把这个会话直接写成
    FAILED，把赢家刚拿到的授权抹掉（业主实测「登录了回来没反应/立刻失败」）。
    因此：成功（AUTHORIZED）永远覆盖，失败/过期/拒绝只允许从 PENDING 迁移。
    """
    if state == "AUTHORIZED":
        guard = "state IN ('PENDING','FAILED','EXPIRED')"
    else:
        guard = "state = 'PENDING'"
    with db.write() as conn:
        conn.execute(
            f"UPDATE auth_sessions SET state=?, safe_reason=?, "
            f"account_id=COALESCE(?, account_id), updated_at=? "
            f"WHERE id=? AND {guard}",
            (state, reason, account_id, now_ts(), session_id),
        )
        if state == "AUTHORIZED" and account_id:
            repo.audit(
                conn,
                "auth.session.authorized",
                account_id,
                "MiniMax 设备码登录成功；token 已加密入库；不记录 token",
                actor="login-session",
            )


#: IMPORT 时「凭据确实被上游认可」的探测结果；其余（RETRY_WAIT / FAILED / 5xx）
#: 只说明没问到，不能写成校验通过。
_IMPORT_PROOF_OUTCOMES = frozenset({"SUCCESS", "ALREADY", "NEEDS_HUMAN"})


def _import_parser(platform_id: str):
    """按平台选登录态解析器（每个平台上都有实测过的格式说明）。"""
    if platform_id == minimax_real.PLATFORM_ID:
        return minimax_real.parse_import
    if platform_id == minimax_intl.PLATFORM_ID:
        return minimax_intl.parse_import
    if platform_id == xfyun_real.PLATFORM_ID:
        return xfyun_real.parse_import
    if platform_id == sensenova_real.PLATFORM_ID:
        return sensenova_real.parse_import
    return trae_real.parse_import


def _pat_from_import(raw: object) -> str:
    """Qoder 的 IMPORT 只是另一种粘贴方式：内容仍然是那个 PAT。"""
    if isinstance(raw, dict):
        return (as_text(raw, "pat", "personal_token", "personalToken", "token") or "").strip()
    if not isinstance(raw, str):
        return ""
    text = raw.strip()
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            return text
        if isinstance(parsed, dict):
            return (
                as_text(parsed, "pat", "personal_token", "personalToken", "token") or ""
            ).strip()
    return text


# --------------------------------------------------------------------------- #
# MiniMax / TRAE import
# --------------------------------------------------------------------------- #
def _create_import(
    db,
    cipher,
    *,
    platform_id: str,
    region: str,
    payload: dict,
    bound_account_id: str | None,
    transport: httpx.BaseTransport | None,
    owner_user_id: int | None = None,
) -> dict:
    raw = payload.get("auth_json")
    if isinstance(raw, dict):
        raw = json.dumps(raw, ensure_ascii=False)
    if not isinstance(raw, str) or not raw.strip():
        return _terminal(
            db,
            platform_id,
            method="IMPORT",
            region=region,
            state="FAILED",
            safe_reason=_import_reason(platform_id),
        )
    verified = None
    try:
        if platform_id in api_credits.PLATFORMS:
            record = api_credits.parse_login(platform_id, raw, transport)
            verified = api_credits.probe(platform_id, record, transport)
            if verified.outcome != "SUCCESS":
                raise ValueError(verified.safe_reason or "供应商校验失败")
        else:
            parser = _import_parser(platform_id)
            record = (
                parser(raw, transport)
                if platform_id == trae_real.PLATFORM_ID
                else parser(raw)
            )
    except ValueError as exc:
        return _terminal(
            db,
            platform_id,
            method="IMPORT",
            region=region,
            state="FAILED",
            safe_reason=str(exc) or _import_reason(platform_id),
        )
    uid = record["uid"]
    try:
        account = _bind_account(
            db,
            cipher,
            platform_id=platform_id,
            uid=uid,
            nickname=record.get("nickname"),
            record=record,
            bound_account_id=bound_account_id,
            local_time="09:00",
            fallback_time="09:30",
            window_start="08:00",
            owner_user_id=owner_user_id,
        )
    except _BindError as exc:
        return _terminal(
            db,
            platform_id,
            method="IMPORT",
            region=region,
            state="FAILED",
            safe_reason=exc.reason,
        )
    # When the platform has no online status probe yet, an imported credential
    # is accepted offline (structure + uid only); otherwise it is verified
    # against the real read-only endpoint.
    # 有真实探测模块的平台：导入后立刻跑一次只读探测（xfyun/sensenova 也在这里，
    # 它们的 VALIDATE 就是「用口令/凭据打一次只读接口」）。没有模块的平台退回离线
    # 校验（结构 + uid），前端提示手动签到——绝不假装探测过。
    if platform_id not in set(live_dispatch.REAL_PLATFORM_IDS):
        _apply_probe(db, account, None, live_enabled=True)
        return _terminal(
            db,
            platform_id,
            method="IMPORT",
            region=region,
            state="AUTHORIZED",
            account_id=account["id"],
            note="登录态导入成功（离线校验，前端提示手动签到）；不记录令牌",
        )
    probe_result = verified or live_dispatch.probe(platform_id, record, transport)
    if probe_result.outcome == "AUTH_REQUIRED":
        with db.write() as conn:
            repo.update_account(conn, account["id"], auth_status="EXPIRED", live_enabled=0)
            repo.audit(
                conn,
                "auth.session.failed",
                account["id"],
                f"platform={platform_id} method=IMPORT 登录态校验未通过",
                actor="login-session",
            )
        return _terminal(
            db,
            platform_id,
            method="IMPORT",
            region=region,
            state="FAILED",
            safe_reason=_expired_reason(platform_id, record),
        )
    if probe_result.outcome not in _IMPORT_PROOF_OUTCOMES:
        # 网络抖动、上游 5xx、被限流：这些都没证明「凭据可用」。
        # 凭据照旧加密存下来，但不能顺手记成校验通过（auth_status 落 REVIEW），
        # 也别把账号的线上开关打开——本机实测过 sensenova 导入时抖一下就变成
        # AUTHORIZED 的假成功。
        with db.write() as conn:
            repo.update_account(conn, account["id"], auth_status="REVIEW", live_enabled=0)
            repo.audit(
                conn,
                "auth.session.unverified",
                account["id"],
                f"platform={platform_id} method=IMPORT 凭据已保存但本次未校验成功",
                actor="login-session",
            )
        return _terminal(
            db,
            platform_id,
            method="IMPORT",
            region=region,
            state="FAILED",
            safe_reason=(
                "凭据已经保存，但这次没从上游拿到确定结果"
                f"（{probe_result.safe_reason or '接口暂时不可用'}）；稍后点一次「校验」再确认"
            ),
            account_id=account["id"],
        )
    _apply_probe(db, account, probe_result, live_enabled=True)
    _auto_validate(db, cipher, account, transport)
    return _terminal(
        db,
        platform_id,
        method="IMPORT",
        region=region,
        state="AUTHORIZED",
        account_id=account["id"],
        note="登录态导入成功；不记录令牌",
    )


def _expired_reason(platform_id: str, record: dict | None = None) -> str:
    if platform_id == minimax_real.PLATFORM_ID:
        return "MiniMax 登录态已失效，请重新导出后导入"
    if platform_id == minimax_intl.PLATFORM_ID:
        return "MiniMax 国际版登录态已失效，请重新导出后导入"
    if platform_id == xfyun_real.PLATFORM_ID:
        return "讯飞 API 口令无效或已失效，请重新粘贴"
    if platform_id == sensenova_real.PLATFORM_ID:
        return "商汤 AK/SK 或 API Key 无效，请重新粘贴"
    if record and record.get("cookie"):
        return trae_real.WEB_EXPIRED_REASON
    return "TRAE 登录态已失效，请重新登录客户端后导出"


def _import_reason(platform_id: str) -> str:
    if platform_id == "openrouter":
        return "请先完成 OpenRouter 官网授权"
    if platform_id == "deepseek":
        return "请输入 DeepSeek API Key"
    if platform_id == minimax_intl.PLATFORM_ID:
        return "这不是有效的 MiniMax 国际版登录态文件，请重新导出"
    if platform_id == minimax_real.PLATFORM_ID:
        return "这不是有效的 MiniMax 登录态文件，请重新导出"
    if platform_id == xfyun_real.PLATFORM_ID:
        return "请粘贴讯飞星火控制台的 API 口令"
    if platform_id == sensenova_real.PLATFORM_ID:
        return "请粘贴商汤日日新的 AK/SK 或 API Key"
    return "无法识别 TRAE 登录态，请粘贴网页 Cookie / Cloud-IDE-JWT 或导出 storage.json"


# --------------------------------------------------------------------------- #
# account binding / probe application
# --------------------------------------------------------------------------- #
class _BindError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _find_by_uid(
    db, cipher, platform_id: str, uid: str, owner_user_id: int | None = None
) -> dict | None:
    """Find an existing account within the requester's own ownership boundary.

    Never reuse another user's private account (or claim a shared account by
    logging in with the same upstream uid). Admins only dedupe inside the
    shared pool (owner_user_id IS NULL).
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
    prefix = {
        qoder_real.PLATFORM_ID: "Qoder",
        trae_real.PLATFORM_ID: "TRAE",
        minimax_real.PLATFORM_ID: "MiniMax",
    }.get(platform_id, "Account")
    base = (nickname or "").strip()[:40] or f"{prefix}-{uid[-4:]}"
    label = base
    suffix = 2
    while repo.get_account_by_label(conn, platform_id, label) is not None:
        label = f"{base} ({suffix})"[:40]
        suffix += 1
    return label


def _bind_account(
    db,
    cipher,
    *,
    platform_id: str,
    uid: str,
    nickname: str | None,
    record: dict,
    bound_account_id: str | None,
    local_time: str,
    fallback_time: str,
    window_start: str,
    owner_user_id: int | None = None,
) -> dict:
    with _LOCK:
        account = (
            _find_by_uid(
                db, cipher, platform_id, uid, owner_user_id=owner_user_id
            )
            if bound_account_id is None
            else None
        )
        with db.write() as conn:
            if bound_account_id is not None:
                account = repo.get_account(conn, bound_account_id)
                if account is None:
                    raise _BindError("账号不存在")
                if owner_user_id is not None and account.get("owner_user_id") != int(
                    owner_user_id
                ):
                    raise _BindError("账号不存在")
                existing = credentials.load_cli_auth(conn, cipher, account)
                # Key-only providers expose no stable user ID. Rotate the key in this slot.
                if existing and platform_id in api_credits.PLATFORMS:
                    record["uid"] = uid = existing["uid"]
                if existing is not None and existing.get("uid") != uid:
                    raise _BindError("登录的账号与原账号不一致，请使用原账号登录")
            if account is None:
                account_id = new_account_id()
                label = _unique_label(conn, platform_id, nickname, uid)
                repo.create_account(
                    conn,
                    account_id=account_id,
                    platform_id=platform_id,
                    label=label,
                    auth_status="VALID",
                    enabled=False,
                    eligibility="UNKNOWN",
                    owner_user_id=owner_user_id,
                )
                repo.upsert_schedule(
                    conn,
                    account_id=account_id,
                    timezone_name="Asia/Shanghai",
                    local_time=local_time,
                    fallback_time=fallback_time,
                    window_start=window_start,
                    window_end="23:59",
                    enabled=False,
                )
                account = repo.get_account(conn, account_id)
            if account is None:
                raise _BindError("无法绑定账号")
            existing_row = repo.get_credential(conn, account["id"])
            if existing_row is None:
                credentials.store_cli_auth(conn, cipher, account=account, record=record)
            else:
                credentials.save_cli_tokens(
                    conn,
                    cipher,
                    account=account,
                    access_token=record["access_token"],
                    refresh_token=record.get("refresh_token"),
                    expires_at=record.get("expires_at"),
                    refresh_expires_at=record.get("refresh_expires_at"),
                    actor="login-session",
                    profile=record,
                )
            return repo.get_account(conn, account["id"])


def _apply_probe(db, account: dict, probe_result, *, live_enabled: bool) -> None:
    eligibility = (
        probe_result.eligibility if probe_result is not None else None
    ) or "UNKNOWN"
    with db.write() as conn:
        repo.update_account(
            conn,
            account["id"],
            auth_status="VALID",
            eligibility=eligibility,
            live_enabled=1 if live_enabled else 0,
        )
        repo.audit(
            conn,
            "auth.session.authorized",
            account["id"],
            f"platform={account['platform_id']} 登录成功；token 已加密入库；不记录 token",
            actor="login-session",
        )


def _auto_validate(db, cipher, account: dict, transport) -> None:
    """Run one VALIDATE probe right after binding; never fail the login.

    Uses the same probe and persistence as ``POST /accounts/{id}/validate`` so
    ``auth_status`` and ``last_probe_result`` match a manual validation. The
    executor helper bounds the wait and swallows every error.
    """
    try:
        executor.validate_account_after_bind(
            db, cipher, account["id"], transport=transport
        )
    except Exception:  # noqa: BLE001 - the account is already bound and stored
        pass


def _terminal(
    db,
    platform_id: str,
    *,
    method: str,
    region: str,
    state: str,
    safe_reason: str | None = None,
    account_id: str | None = None,
    note: str | None = None,
) -> dict:
    moment = now_ts()
    session_id = f"authsess_{uuid.uuid4().hex}"
    with db.write() as conn:
        conn.execute(
            "INSERT INTO auth_sessions(id, platform_id, region, method, state, "
            "upstream_state, auth_url, expires_at, poll_after_ms, account_id, "
            "bound_account_id, safe_reason, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?, NULL, ?, ?, ?)",
            (
                session_id,
                platform_id,
                region,
                method,
                state,
                moment + SESSION_TTL_SECONDS,
                POLL_AFTER_MS,
                account_id,
                safe_reason if state == "FAILED" else None,
                moment,
                moment,
            ),
        )
        repo.audit(
            conn,
            "auth.session.create",
            account_id or session_id,
            f"platform={platform_id} method={method} state={state}"
            + (f" note={note}" if note else ""),
            actor="login-session",
        )
        row = _row(conn, session_id)
        account = repo.get_account(conn, account_id) if account_id else None
        masked_uid = None
        if account_id:
            external = credentials.external_account(conn, account_id) or {}
            masked_uid = external.get("masked_uid")
    return _payload(row, account, masked_uid)


def _row(conn, session_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM auth_sessions WHERE id=?", (session_id,)
    ).fetchone()
    if row is None:
        return None
    return {key: row[key] for key in row.keys()}


def _payload(row: dict | None, account: dict | None, masked_uid: str | None) -> dict:
    if row is None:
        return {}
    account_payload = None
    if row["state"] == "AUTHORIZED" and row["account_id"]:
        account_payload = {
            "id": row["account_id"],
            "label": account["label"] if account else None,
            "masked_uid": masked_uid,
        }
    pending = row["state"] == "PENDING"
    return {
        "id": row["id"],
        "platform_id": row["platform_id"],
        "method": row["method"],
        "state": row["state"],
        "account": account_payload,
        "auth_url": row["auth_url"] if pending else None,
        "user_code": row["user_code"] if pending else None,
        "verify_url": row["verify_url"] if pending else None,
        "expires_at": to_iso(int(row["expires_at"])),
        "poll_after_ms": int(row["poll_after_ms"]),
        "safe_reason": row["safe_reason"],
    }
