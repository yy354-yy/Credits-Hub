"""芝麻上游登录（手机号 + 短信验证码），结果写进 Hub 的 ``zhima_cn`` 账号。

设计：

* 登录入口放在「API 网关」页，和用户的其它供应商账号并列；不经过 auth_sessions
  （那套是 QR/PAT/IMPORT，芝麻只有短信）。
* 凭据存成 ``CLI_AUTH``（access_token / refresh_token / uid=手机号 / kind=SMS），
  网关的 account_secret() 一条路径读取，和 WorkBuddy/MiniMax 完全一致。
* 新账号归发起登录的人（普通用户私有，管理员登录的为共享账号）。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, SecretStr
from ..services import provider_login, zhima_password

from ..core.errors import ApiError
from ..core.ids import new_account_id
from ..db import repositories as repo
from ..services import credentials, zhima_lane
from .deps import AuthContext, LoginRateLimiter, get_cipher, get_db, require_csrf, require_session

_password_limits = LoginRateLimiter(limit=20)
_sms_limits = LoginRateLimiter(limit=1)

router = APIRouter(prefix="/zhima", tags=["zhima"])

PLATFORM_ID = "zhima_cn"


class SmsBody(BaseModel):
    phone: str = Field(min_length=11, max_length=11)


class LoginBody(BaseModel):
    phone: str = Field(min_length=11, max_length=11)
    code: str = Field(min_length=3, max_length=12)
    captcha_id: str | None = Field(default=None, max_length=120)


class TokenBody(BaseModel):
    token: str = Field(min_length=20, max_length=4096)
    refresh_token: str | None = Field(default=None, max_length=4096)


def _unique_label(conn, label: str) -> str:
    base = (label or "zhima")[:40]
    candidate = base
    suffix = 2
    while repo.get_account_by_label(conn, PLATFORM_ID, candidate) is not None:
        candidate = f"{base} ({suffix})"[:40]
        suffix += 1
    return candidate


def _mask(phone: str) -> str:
    return f"{phone[:3]}****{phone[-4:]}" if len(phone) == 11 else phone


def _clean_token(value: str | None) -> str:
    """去掉首尾空白和可选的 ``Bearer `` 前缀；粘贴时常见。"""
    text = (value or "").strip()
    if text.lower().startswith("bearer "):
        text = text[7:].strip()
    return text


def _upsert_zhima_account(db, cipher, auth: AuthContext, record: dict[str, Any],
                          label: str) -> str:
    """建/更新 zhima_cn 账号并加密落凭据；SMS 与浏览器 Token 登录共用。"""
    owner_user_id = None if auth.is_admin else int(auth.user_id or 0) or None
    with db.write() as conn:
        # 只复用自己（管理员：共享池）的同 label 账号；不要因为尾号相同就
        # 把别人的私有账号改绑成自己的（或覆盖别人的凭据）。
        if auth.is_admin:
            row = conn.execute(
                "SELECT * FROM accounts WHERE platform_id=? AND label=? "
                "AND owner_user_id IS NULL",
                (PLATFORM_ID, label),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM accounts WHERE platform_id=? AND label=? "
                "AND owner_user_id=?",
                (PLATFORM_ID, label, owner_user_id),
            ).fetchone()
        account = dict(row) if row is not None else None
        if account is None:
            account_id = new_account_id()
            repo.create_account(
                conn,
                account_id=account_id,
                platform_id=PLATFORM_ID,
                label=_unique_label(conn, label),
                auth_status="VALID",
                enabled=False,
                eligibility="UNKNOWN",
                owner_user_id=owner_user_id,
            )
            repo.update_account(conn, account_id, live_enabled=0)
            account = repo.get_account(conn, account_id)
        else:
            account_id = account["id"]
        if account is None:
            raise ApiError("CONFLICT", "无法创建芝麻账号", 409)
        credentials.store_cli_auth(conn, cipher, account=account, record=record)
        repo.update_account(conn, account_id, auth_status="VALID")
        return account_id


class PasswordBody(BaseModel):
    name: str = Field(min_length=1, max_length=128, pattern=r'\S')
    password: SecretStr = Field(min_length=1, max_length=128)
    code: str = Field(min_length=1, max_length=16, pattern=r'\S')
    code_id: str = Field(min_length=1, max_length=120)
    account_id: str | None = Field(default=None, max_length=80)


class ResetPhone(BaseModel):
    phone: str = Field(pattern=r'^1[0-9]{10}$')


class ResetBody(ResetPhone):
    sms_id: str = Field(min_length=1, max_length=120)
    sms_code: str = Field(pattern=r'^[0-9]{4,12}$')
    password: SecretStr = Field(min_length=6, max_length=24)


def _secure_session(request: Request, auth: AuthContext = Depends(require_csrf)):
    # 运营方确认：本部署走 HTTP 公网（62.234.154.114:8898），不再做 HTTPS 强制；
    # 这里只保留每用户的频率限制。
    limiter = _sms_limits if request.url.path.endswith('/reset/sms') else _password_limits
    allowed, retry = limiter.hit(auth.username)
    if not allowed:
        raise ApiError('RATE_LIMITED', f'请在 {retry} 秒后重试', 429, headers={'Retry-After': str(retry)})
    return auth


def _password_request(fn, *args):
    try:
        return fn(*args)
    except zhima_lane.ZhimaError as exc:
        error = 'ZHIMA_RESET_REQUIRED' if exc.kind == 'reset' else 'ZHIMA_PASSWORD'
        raise ApiError(error, exc.message, 409 if exc.status == 401 else exc.status) from None


@router.post('/password/captcha')
def password_captcha(auth: AuthContext = Depends(_secure_session)):
    return _password_request(zhima_password.captcha)


@router.post('/password/reset/sms')
def reset_sms(body: ResetPhone, auth: AuthContext = Depends(_secure_session)):
    return _password_request(zhima_password.send_reset, body.phone)


@router.post('/password/reset')
def reset_password(body: ResetBody, auth: AuthContext = Depends(_secure_session)):
    return _password_request(zhima_password.reset, body.phone, body.sms_id,
                             body.sms_code, body.password.get_secret_value())


@router.post('/password/login')
def password_login(request: Request, body: PasswordBody, auth: AuthContext = Depends(_secure_session)):
    db = get_db(request)
    owner = None if auth.is_admin else auth.user_id
    if body.account_id is not None:
        with db.read() as conn:
            target = repo.get_account(conn, body.account_id)
        if (not target or target['platform_id'] != PLATFORM_ID or target.get('archived_at')
                or target.get('owner_user_id') != owner):
            raise ApiError('NOT_FOUND', '芝麻账号不存在', 404)
    record, reminder = _password_request(zhima_password.login, body.name.strip(),
        body.password.get_secret_value(), body.code.strip(), body.code_id)
    uid = record['uid']
    label = _mask(uid) if uid.isdigit() and len(uid) == 11 else '芝麻账号'
    try:
        account = provider_login._bind_account(
            db, get_cipher(request), platform_id=PLATFORM_ID, uid=uid, nickname=label,
            record=record, bound_account_id=body.account_id, owner_user_id=owner,
            local_time='08:00', fallback_time='09:00', window_start='07:00',
        )
    except provider_login._BindError as exc:
        raise ApiError('ZHIMA_PASSWORD', exc.reason, 409) from None
    with db.write() as conn:
        # 密码登录在上游已实际验证（登录+资料获取成功），直接置 VALID，
        # 不留 REVIEW 等校验探针——避免账号卡在「校验中」。
        repo.update_account(conn, account['id'], auth_status='VALID')
        credentials.clear_probe(conn, account['id'])
        repo.audit(conn, 'zhima.password.login', account['id'], '芝麻密码登录成功', actor=auth.username)
    return {'account_id': account['id'], 'label': account['label'], 'auth_status': 'VALID',
            'reminder': reminder}


@router.post("/sms")
def send_code(request: Request, body: SmsBody, auth: AuthContext = Depends(require_csrf)):
    """给手机号发登录验证码。返回 captchaId（上游给的话）供后续提交。"""
    try:
        captcha_id = zhima_lane.send_sms(body.phone.strip())
    except zhima_lane.ZhimaError as exc:
        raise ApiError("UPSTREAM", exc.message, exc.status if exc.status >= 400 else 502) from exc
    return {"sent": True, "phone": _mask(body.phone.strip()), "captcha_id": captcha_id}


@router.post("/login")
def login(request: Request, body: LoginBody, auth: AuthContext = Depends(require_csrf)):
    """验证码登录：成功则建/更新 ``zhima_cn`` 账号并返回账号 id。"""
    db = get_db(request)
    cipher = get_cipher(request)
    phone = body.phone.strip()
    try:
        record = zhima_lane.login(phone, body.code.strip(), body.captcha_id)
    except zhima_lane.ZhimaError as exc:
        raise ApiError("UPSTREAM", exc.message, exc.status if exc.status >= 400 else 502) from exc

    mask = _mask(phone)
    account_id = _upsert_zhima_account(db, cipher, auth, record, mask)
    with db.write() as conn:
        repo.audit(conn, "zhima.login", account_id,
                   f"手机号 {mask} 短信登录成功；不记录 token", actor=auth.username)

    return {"account_id": account_id, "label": mask, "auth_status": "VALID"}


@router.post("/token")
def login_with_token(request: Request, body: TokenBody,
                     auth: AuthContext = Depends(require_csrf)):
    """浏览器 Token 登录：短信被风控收不到时的替代入口。

    用户在自己浏览器里登录芝麻网页版，从开发者工具复制 ``Authorization``
    请求头里的 access token 粘贴过来；后端真实请求一次上游校验有效性，
    有效则像短信登录一样建 ``zhima_cn`` 账号并加密落凭据。
    """
    db = get_db(request)
    cipher = get_cipher(request)
    token = _clean_token(body.token)
    refresh = _clean_token(body.refresh_token) or None
    try:
        names = zhima_lane.verify_token(token)
    except zhima_lane.ZhimaError as exc:
        raise ApiError("UPSTREAM", exc.message, exc.status if exc.status >= 400 else 502) from exc
    meta = zhima_lane.token_meta(token)
    uid = str(meta.get("uid") or "browser")
    nickname = meta.get("nickname") or uid
    label = _mask(uid) if len(uid) == 11 and uid.isdigit() else str(nickname or "浏览器Token")[:40]
    record = {
        "access_token": token,
        "refresh_token": refresh,
        "uid": uid,
        "nickname": nickname,
        "domain": zhima_lane.HOST,
        "kind": "TOKEN",
        "expires_at": meta.get("expires_at"),
    }
    account_id = _upsert_zhima_account(db, cipher, auth, record, label)
    with db.write() as conn:
        repo.audit(conn, "zhima.token.login", account_id,
                   f"浏览器 Token 登录成功（{label}），校验到 {len(names)} 个模型；不记录 token",
                   actor=auth.username)

    return {
        "account_id": account_id,
        "label": label,
        "auth_status": "VALID",
        "expires_at": meta.get("expires_at"),
        "models": len(names),
        "has_refresh_token": bool(refresh),
    }


@router.post("/accounts/{account_id}/refresh")
def refresh_account(request: Request, account_id: str,
                    auth: AuthContext = Depends(require_csrf)):
    """手动续期芝麻会话；自动续期由 keepalive 定时执行，网关遇到 401/403 也会续期一次并重试。"""
    db = get_db(request)
    cipher = get_cipher(request)
    with db.read() as conn:
        account = repo.get_account(conn, account_id)
        if account is None or account["platform_id"] != PLATFORM_ID:
            raise ApiError("NOT_FOUND", "芝麻账号不存在", 404)
        if account.get("owner_user_id") not in (None, auth.user_id) and not auth.is_admin:
            raise ApiError("FORBIDDEN", "这不是你的账号", 403)
        record = credentials.load_cli_auth(conn, cipher, account)
    if not record:
        raise ApiError("NO_ACCOUNT", "该账号没有可用凭据，请重新用手机号登录", 409)
    try:
        fresh = zhima_lane.refresh(record)
    except zhima_lane.ZhimaError as exc:
        if exc.kind == "transient":
            raise ApiError("UPSTREAM", exc.message, exc.status if exc.status >= 500 else 503) from exc
        fresh = None
    if not fresh:
        raise ApiError("AUTH_REQUIRED", "续期失败，请重新用手机号登录", 401)
    with db.write() as conn:
        credentials.save_cli_tokens(
            conn,
            cipher,
            account=account,
            access_token=fresh["access_token"],
            refresh_token=fresh.get("refresh_token"),
            expires_at=fresh.get("expires_at"),
            refresh_expires_at=None,
            actor=auth.username,
        )
    return {"ok": True, "expires_at": fresh.get("expires_at")}


@router.get("/models")
def list_models(request: Request, account_id: str | None = None,
                auth: AuthContext = Depends(require_session)):
    """真实拉一次上游模型清单（不是写死的常量）。"""
    db = get_db(request)
    cipher = get_cipher(request)
    with db.read() as conn:
        if account_id:
            account = repo.get_account(conn, account_id)
            if account is not None and not auth.is_admin and account.get(
                "owner_user_id"
            ) not in (None, auth.account_owner_id):
                raise ApiError("FORBIDDEN", "这不是你的账号", 403)
        else:
            if auth.is_admin:
                rows = conn.execute(
                    "SELECT * FROM accounts WHERE platform_id=? AND archived_at IS NULL "
                    "AND auth_status='VALID' ORDER BY updated_at DESC LIMIT 1",
                    (PLATFORM_ID,),
                ).fetchone()
            else:
                rows = conn.execute(
                    "SELECT * FROM accounts WHERE platform_id=? AND archived_at IS NULL "
                    "AND auth_status='VALID' AND (owner_user_id=? OR owner_user_id IS NULL) "
                    "ORDER BY CASE WHEN owner_user_id=? THEN 0 ELSE 1 END, "
                    "updated_at DESC LIMIT 1",
                    (PLATFORM_ID, auth.account_owner_id, auth.account_owner_id),
                ).fetchone()
            account = dict(rows) if rows is not None else None
        if account is None or account["platform_id"] != PLATFORM_ID:
            raise ApiError("NO_ACCOUNT", "还没有芝麻账号，请先用手机号登录", 404)
        record = credentials.load_cli_auth(conn, cipher, account)
    if not record:
        raise ApiError("NO_ACCOUNT", "该账号没有可用凭据，请重新用手机号登录", 409)
    try:
        names = zhima_lane.models(record["access_token"])
    except zhima_lane.ZhimaError as exc:
        raise ApiError("UPSTREAM", exc.message, exc.status) from exc
    return {"models": names}


__all__ = ["router"]
_ = (Any,)
