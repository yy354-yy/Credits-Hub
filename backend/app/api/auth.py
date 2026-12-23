"""Authentication endpoints (multi-user: admin + normal users)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..core.clock import to_iso
from ..core.errors import ApiError
from ..db import repositories as repo
from ..services import login_sessions
from ..services import ownership
from ..services import users as users_service
from ..services import zhima_lane
from ..services.provider_login import ZHIMA_PLATFORM_ID
from .deps import (
    COOKIE_NAME,
    AuthContext,
    LoginRateLimiter,
    client_key,
    get_cipher,
    get_db,
    require_csrf,
    require_session,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=512)


def _limiter(request: Request) -> LoginRateLimiter:
    limiter = getattr(request.app.state, "login_limiter", None)
    if limiter is None:
        settings = request.app.state.settings
        limiter = LoginRateLimiter(settings.login_limit, settings.login_window_seconds)
        request.app.state.login_limiter = limiter
    return limiter


@router.post("/login")
def login(request: Request, body: LoginBody):
    db = get_db(request)
    settings = request.app.state.settings
    allowed, retry_after = _limiter(request).hit(client_key(request))
    if not allowed:
        raise ApiError(
            "RATE_LIMITED",
            "登录尝试过于频繁，请稍后再试",
            429,
            headers={"Retry-After": str(retry_after)},
        )
    try:
        user = users_service.authenticate(db, body.username, body.password)
    except ApiError:
        raise
    if user is None:
        with db.write() as conn:
            repo.audit(conn, "auth.login_failed", None, "bad_credentials", actor="anonymous")
        raise ApiError("AUTH_REQUIRED", "用户名或密码错误", 401)

    token, csrf_token, expires_at = users_service.create_session(
        db, int(user["id"]), int(settings.session_ttl_seconds)
    )
    with db.write() as conn:
        repo.audit(conn, "auth.login", None, f"login ok role={user['role']}", actor=user["username"])

    response = JSONResponse(
        status_code=200,
        content={
            "username": user["username"],
            "role": user["role"],
            "user_id": int(user["id"]),
            "csrf_token": csrf_token,
            "expires_at": to_iso(expires_at),
        },
    )
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=int(settings.session_ttl_seconds),
        httponly=True,
        samesite="strict",
        path="/",
        secure=bool(settings.cookie_secure),
    )
    return response


@router.post("/logout", status_code=204)
def logout(request: Request, auth: AuthContext = Depends(require_csrf)) -> Response:
    db = get_db(request)
    with db.write() as conn:
        repo.delete_session(conn, auth.token_hash)
        repo.audit(conn, "auth.logout", None, "session revoked", actor=auth.username)
    users_service.drop_session(db, auth.token_hash)
    response = Response(status_code=204)
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@router.get("/session")
def session(request: Request, auth: AuthContext = Depends(require_session)):
    return {
        "username": auth.username,
        "role": auth.role,
        "user_id": auth.user_id,
        "csrf_token": auth.csrf_token,
        "expires_at": to_iso(auth.expires_at),
    }


class SessionCreateBody(BaseModel):
    platform_id: str = Field(min_length=1, max_length=64)
    region: str = Field(default="CN", pattern="^(CN|GLOBAL)$")
    method: str | None = Field(default=None, max_length=32)
    payload: dict | None = None
    # Optional: bind the new credential to this existing account instead of
    # creating one (dedupe by platform + uid still applies).
    account_id: str | None = Field(default=None, max_length=64)


@router.post("/sessions", status_code=201)
def create_login_session(
    request: Request,
    body: SessionCreateBody,
    auth: AuthContext = Depends(require_csrf),
):
    db = get_db(request)
    if body.account_id and not auth.is_admin:
        with db.read() as conn:
            owned = conn.execute(
                "SELECT 1 FROM accounts WHERE id=? AND owner_user_id=? AND archived_at IS NULL",
                (body.account_id, auth.account_owner_id),
            ).fetchone()
        if not owned:
            raise ApiError("NOT_FOUND", "账号不存在", 404)
    try:
        payload = login_sessions.create(
            db,
            platform_id=body.platform_id,
            region=body.region,
            cipher=get_cipher(request),
            method=body.method,
            payload=body.payload,
            bound_account_id=body.account_id,
            # 普通用户发起的登录，建出来的账号在创建时就写上归属；管理员保持
            # 共享池（NULL）。二维码/设备码把发起人也记在 auth_sessions 上，
            # 后台轮询或调度器完成时同样能正确落 owner。
            owner_user_id=None if auth.is_admin else int(auth.user_id or 0) or None,
        )
    except login_sessions.SessionError as exc:
        raise ApiError(exc.code, exc.message, exc.status) from exc
    # 兼容升级前遗留的无主账号：老会话仍按原规则在轮询到 AUTHORIZED 时认领。
    if not auth.is_admin:
        ownership.claim_from_session(db, payload, auth.user_id)
    return payload


class SmsCodeBody(BaseModel):
    platform_id: str = Field(default="zhima_cn", min_length=1, max_length=64)
    phone: str = Field(min_length=11, max_length=11)


@router.post("/sms/code")
def send_sms_code(
    request: Request,
    body: SmsCodeBody,
    auth: AuthContext = Depends(require_csrf),
):
    """发送短信登录验证码（目前只有芝麻需要）。"""
    if body.platform_id != ZHIMA_PLATFORM_ID:
        raise ApiError("LOGIN_METHOD_UNSUPPORTED", "该平台不支持短信验证码登录", 409)
    phone = body.phone.strip()
    try:
        captcha_id = zhima_lane.send_sms(phone)
    except zhima_lane.ZhimaError as exc:
        raise ApiError("UPSTREAM", exc.message, exc.status if exc.status >= 400 else 502) from exc
    with get_db(request).write() as conn:
        repo.audit(conn, "auth.sms.send", None, "短信验证码已发送；不记录验证码",
                   actor=auth.username)
    mask = f"{phone[:3]}****{phone[-4:]}" if len(phone) == 11 else phone
    return {"sent": True, "phone": mask, "captcha_id": captcha_id}


@router.get("/sessions/{session_id}")
def get_login_session(
    session_id: str,
    request: Request,
    auth: AuthContext = Depends(require_session),
):
    db = get_db(request)
    cipher = get_cipher(request)
    owner = login_sessions.session_owner(db, session_id)
    if owner is not None and not auth.is_admin and owner != int(auth.user_id or -1):
        raise ApiError("NOT_FOUND", "登录会话不存在", 404)
    payload = login_sessions.get(db, cipher, session_id)
    if payload is None:
        raise ApiError("NOT_FOUND", "登录会话不存在", 404)
    # 兼容升级前遗留的无主账号；新会话在创建账号时已经写入 owner。
    if not auth.is_admin:
        ownership.claim_from_session(db, payload, auth.user_id)
    return payload


@router.delete("/sessions/{session_id}", status_code=204)
def cancel_login_session(
    session_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_csrf),
):
    db = get_db(request)
    owner = login_sessions.session_owner(db, session_id)
    if owner is not None and not _auth.is_admin and owner != int(_auth.user_id or -1):
        raise ApiError("NOT_FOUND", "登录会话不存在", 404)
    try:
        if not login_sessions.cancel(db, session_id):
            raise ApiError("NOT_FOUND", "登录会话不存在", 404)
    except login_sessions.SessionError as exc:
        raise ApiError(exc.code, exc.message, exc.status) from exc
    return Response(status_code=204)
