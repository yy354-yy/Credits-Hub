"""FastAPI dependencies: state bootstrap, session auth, CSRF, rate limiting."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import Request

from ..core.clock import now_ts
from ..core.errors import ApiError, csrf_invalid
from ..core.ids import new_trace_id
from ..core.security import csrf_token_for, sha256_hex
from ..db import repositories as repo

COOKIE_NAME = "hub_session"


def bootstrap_app(app) -> None:
    """Idempotently open the DB and key file (also usable without lifespan)."""
    lock: threading.Lock = getattr(app.state, "bootstrap_lock", None) or threading.Lock()
    app.state.bootstrap_lock = lock
    with lock:
        if getattr(app.state, "db", None) is not None:
            return
        from ..db.connection import Database
        from ..db.migrate import migrate
        from ..core.security import CredentialCipher

        settings = app.state.settings
        db = Database(settings.db_path)
        migrate(db)
        cipher = CredentialCipher.from_key_file(settings.key_file)
        app.state.db = db
        app.state.cipher = cipher


def get_db(request: Request):
    bootstrap_app(request.app)
    return request.app.state.db


def get_cipher(request: Request):
    bootstrap_app(request.app)
    return request.app.state.cipher


def get_settings(request: Request):
    return request.app.state.settings


@dataclass(frozen=True)
class AuthContext:
    token_hash: str
    username: str
    csrf_token: str
    expires_at: int
    user_id: int | None = None
    role: str = "admin"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def account_owner_id(self) -> int | None:
        """Only administrators can query all owners, including shared accounts."""
        return None if self.is_admin else int(self.user_id or -1)


def csrf_secret_for(db) -> str:
    with db.read() as conn:
        secret = repo.get_setting(conn, "csrf_secret", None)
    if isinstance(secret, str) and secret:
        return secret
    from ..core.security import new_token

    with db.write() as conn:
        return repo.get_or_create_secret(conn, "csrf_secret", new_token)


def require_session(request: Request) -> AuthContext:
    db = get_db(request)
    raw = request.cookies.get(COOKIE_NAME)
    if not raw:
        raise ApiError("AUTH_REQUIRED", "需要登录", 401)
    token_hash = sha256_hex(raw)
    secret = csrf_secret_for(db)
    # Normal users first (multi-user plane), then the legacy single-admin session.
    from ..services import users as users_service

    multi = users_service.user_for_session(db, token_hash)
    if multi is not None:
        csrf = csrf_token_for(secret, token_hash)
        return AuthContext(
            token_hash=token_hash,
            username=multi["username"],
            csrf_token=csrf,
            expires_at=int(multi["expires_at"]),
            user_id=int(multi["user_id"]),
            role=str(multi["role"]),
        )
    with db.read() as conn:
        row = repo.get_session(conn, token_hash)
    if row is None or int(row["expires_at"]) <= now_ts():
        raise ApiError("AUTH_REQUIRED", "会话已过期，请重新登录", 401)
    # 老版本的「单管理员会话」只存了 username；把它映射到 users 行，
    # 否则 user_id=None 会让所有带外键的写入（例如建网关 Key）打到 user_id=0。
    legacy_user = users_service.get_user_by_name(db, row["username"])
    return AuthContext(
        token_hash=token_hash,
        username=row["username"],
        csrf_token=csrf_token_for(secret, token_hash),
        expires_at=int(row["expires_at"]),
        user_id=int(legacy_user["id"]) if legacy_user else None,
        role=str(legacy_user["role"]) if legacy_user else "admin",
    )


def require_admin(request: Request) -> AuthContext:
    """Admin-only gate used by user management and cross-user reads."""
    auth = require_session(request)
    if not auth.is_admin:
        raise ApiError("FORBIDDEN", "只有管理员可以执行该操作", 403)
    return auth


def require_admin_csrf(request: Request) -> AuthContext:
    """Admin gate that also enforces CSRF — use it for admin writes."""
    auth = require_csrf(request)
    if not auth.is_admin:
        raise ApiError("FORBIDDEN", "只有管理员可以执行该操作", 403)
    return auth


def _origin_allowed(request: Request) -> bool:
    settings = request.app.state.settings
    allowed = set(settings.allowed_origins)
    origin = request.headers.get("origin")
    if origin:
        return origin.rstrip("/") in {item.rstrip("/") for item in allowed}
    referer = request.headers.get("referer")
    if referer:
        parts = urlsplit(referer)
        return f"{parts.scheme}://{parts.netloc}" in allowed
    return True


def require_csrf(request: Request) -> AuthContext:
    auth = require_session(request)
    if not _origin_allowed(request):
        raise csrf_invalid("Origin/Referer 不在允许列表")
    header = request.headers.get("x-csrf-token", "")
    if not header or header != auth.csrf_token:
        raise csrf_invalid("CSRF 令牌缺失或不匹配")
    return auth


class LoginRateLimiter:
    def __init__(self, limit: int = 10, window_seconds: int = 60):
        self.limit = max(1, int(limit))
        self.window_seconds = max(1, int(window_seconds))
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str) -> tuple[bool, int]:
        """Record an attempt. Returns (allowed, retry_after_seconds)."""
        now = time.monotonic()
        with self._lock:
            events = self._events[key]
            while events and now - events[0] > self.window_seconds:
                events.popleft()
            if len(events) >= self.limit:
                retry = max(1, int(self.window_seconds - (now - events[0])) + 1)
                return False, retry
            events.append(now)
            return True, 0


def client_key(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


__all__ = [
    "AuthContext",
    "COOKIE_NAME",
    "LoginRateLimiter",
    "bootstrap_app",
    "client_key",
    "csrf_secret_for",
    "get_cipher",
    "get_db",
    "get_settings",
    "new_trace_id",
    "require_admin",
    "require_admin_csrf",
    "require_csrf",
    "require_session",
]
