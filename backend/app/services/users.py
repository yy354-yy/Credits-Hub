"""Multi-user layer: users, user sessions, gateway API keys, gateway usage.

The Hub started life as a single-admin tool; this module adds the normal-user
plane without touching the legacy ``admins`` row (the CLI still owns it):

* ``users``          — login principal with role ``admin`` or ``user``.
* ``user_sessions``  — session rows for those users (the legacy ``sessions``
                       table stays bound to ``admins.id``).
* ``gateway_keys``   — per-user API keys for ``/v1/*`` (hash only on disk).
* ``gateway_usage``  — one row per forwarded request.

Everything here takes an explicit ``Database`` so it is usable from the API
layer, the gateway, and tests without global state.
"""
from __future__ import annotations

import secrets
from typing import Any

from ..core.clock import now_ts
from ..core.errors import ApiError
from ..core.security import (
    csrf_token_for,
    hash_password,
    new_token,
    sha256_hex,
    verify_password,
)
from ..db.connection import Database
from ..db import repositories as repo

KEY_PREFIX = "sk-hub-"
# 完整 Key 的可找回密文（不是鉴权依据，鉴权只用 key_hash）。
KEY_PLATFORM = "gateway_key"
KEY_FORMAT = "API_KEY"
KEY_SECRET_VERSION = 1
_ROLES = {"admin", "user"}


def _one(row) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


# --------------------------------------------------------------------------- #
# users
# --------------------------------------------------------------------------- #
def list_users(db: Database) -> list[dict[str, Any]]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT id, username, role, enabled, created_at, updated_at FROM users ORDER BY id"
        ).fetchall()
    return [dict(r) for r in rows]


def get_user(db: Database, user_id: int) -> dict[str, Any] | None:
    with db.read() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return _one(row)


def get_user_by_name(db: Database, username: str) -> dict[str, Any] | None:
    with db.read() as conn:
        row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    return _one(row)


def create_user(db: Database, username: str, password: str, role: str = "user") -> int:
    username = (username or "").strip()
    if not username or len(username) > 64:
        raise ApiError("VALIDATION_ERROR", "用户名不合法", 422)
    if len(password or "") < 8:
        raise ApiError("VALIDATION_ERROR", "密码至少 8 位", 422)
    if role not in _ROLES:
        raise ApiError("VALIDATION_ERROR", "角色只能是 admin 或 user", 422)
    ts = now_ts()
    with db.write() as conn:
        exists = conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone()
        if exists:
            raise ApiError("CONFLICT", "用户名已存在", 409)
        cur = conn.execute(
            "INSERT INTO users(username, password_hash, role, enabled, created_at, updated_at) "
            "VALUES(?,?,?,1,?,?)",
            (username, hash_password(password), role, ts, ts),
        )
        repo.audit(conn, "user.create", None, f"created user {username} role={role}", actor="admin")
        return int(cur.lastrowid)


def update_user(
    db: Database,
    user_id: int,
    *,
    password: str | None = None,
    role: str | None = None,
    enabled: bool | None = None,
) -> None:
    mine = get_user(db, user_id)
    if mine is None:
        raise ApiError("NOT_FOUND", "用户不存在", 404)
    sets: list[str] = []
    params: list[Any] = []
    if password is not None:
        if len(password) < 8:
            raise ApiError("VALIDATION_ERROR", "密码至少 8 位", 422)
        sets.append("password_hash=?")
        params.append(hash_password(password))
    if role is not None:
        if role not in _ROLES:
            raise ApiError("VALIDATION_ERROR", "角色只能是 admin 或 user", 422)
        sets.append("role=?")
        params.append(role)
    if enabled is not None:
        sets.append("enabled=?")
        params.append(1 if enabled else 0)
    if not sets:
        return
    sets.append("updated_at=?")
    params.append(now_ts())
    params.append(user_id)
    with db.write() as conn:
        conn.execute("UPDATE users SET " + ",".join(sets) + " WHERE id=?", params)
        if enabled is False or password is not None:
            conn.execute("DELETE FROM user_sessions WHERE user_id=?", (user_id,))
        repo.audit(conn, "user.update", None, f"updated user id={user_id}", actor="admin")


def delete_user(db: Database, user_id: int) -> None:
    with db.write() as conn:
        admins = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND enabled=1").fetchone()[0]
        row = conn.execute("SELECT role, username FROM users WHERE id=?", (user_id,)).fetchone()
        if row is None:
            raise ApiError("NOT_FOUND", "用户不存在", 404)
        if row["role"] == "admin" and int(admins) <= 1:
            raise ApiError("CONFLICT", "最后一个管理员不能删除", 409)
        conn.execute("UPDATE accounts SET owner_user_id=NULL WHERE owner_user_id=?", (user_id,))
        conn.execute("DELETE FROM users WHERE id=?", (user_id,))
        repo.audit(conn, "user.delete", None, f"deleted user {row['username']}", actor="admin")


def authenticate(db: Database, username: str, password: str) -> dict[str, Any] | None:
    """Verify against ``users``; the legacy admin row keeps working as a fallback."""
    user = get_user_by_name(db, (username or "").strip())
    if user is not None:
        if not verify_password(user["password_hash"], password or ""):
            return None
        if not int(user.get("enabled", 0)):
            raise ApiError("FORBIDDEN", "该账号已被禁用", 403)
        return user
    with db.read() as conn:
        admin = repo.get_admin(conn)
    if admin and admin["username"] == (username or "") and verify_password(
        admin["password_hash"], password or ""
    ):
        # Lazy upgrade: a database migrated before users existed.
        try:
            uid = create_user(db, admin["username"], password, role="admin")
        except ApiError:
            uid = (get_user_by_name(db, admin["username"]) or {}).get("id")
        return get_user(db, int(uid)) if uid else None
    return None


# --------------------------------------------------------------------------- #
# sessions
# --------------------------------------------------------------------------- #
def _csrf_secret(db: Database) -> str:
    with db.read() as conn:
        secret = repo.get_setting(conn, "csrf_secret", None)
    if isinstance(secret, str) and secret:
        return secret
    with db.write() as conn:
        return repo.get_or_create_secret(conn, "csrf_secret", new_token)


def create_session(db: Database, user_id: int, ttl_seconds: int) -> tuple[str, str, int]:
    token = new_token()
    token_hash = sha256_hex(token)
    csrf = csrf_token_for(_csrf_secret(db), token_hash)
    expires_at = now_ts() + int(ttl_seconds)
    with db.write() as conn:
        conn.execute("DELETE FROM user_sessions WHERE expires_at<=?", (now_ts(),))
        conn.execute(
            "INSERT INTO user_sessions(token_hash, user_id, csrf_hash, expires_at, created_at) "
            "VALUES(?,?,?,?,?)",
            (token_hash, user_id, sha256_hex(csrf), expires_at, now_ts()),
        )
    return token, csrf, expires_at


def user_for_session(db: Database, token_hash: str) -> dict[str, Any] | None:
    with db.read() as conn:
        row = conn.execute(
            "SELECT s.token_hash, s.csrf_hash, s.expires_at, u.id AS user_id, u.username, "
            "u.role, u.enabled FROM user_sessions s JOIN users u ON u.id=s.user_id "
            "WHERE s.token_hash=?",
            (token_hash,),
        ).fetchone()
    if row is None:
        return None
    data = dict(row)
    if int(data["expires_at"]) <= now_ts() or not int(data["enabled"]):
        return None
    return data


def drop_session(db: Database, token_hash: str) -> None:
    with db.write() as conn:
        conn.execute("DELETE FROM user_sessions WHERE token_hash=?", (token_hash,))
        conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))


# --------------------------------------------------------------------------- #
# gateway keys
# --------------------------------------------------------------------------- #
def parse_account_ids(value: Any) -> list[str]:
    """Normalize a stored CSV / request list into a deduped ordered id list."""
    if value is None:
        return []
    if isinstance(value, str):
        raw = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        raw = [value]
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if item is None:
            continue
        text = str(item).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def serialize_account_ids(value: Any) -> str:
    return ",".join(parse_account_ids(value))


def _gateway_channels_for_platform(platform_id: str) -> list[str]:
    from .gateway import LANE_PLATFORM

    return [channel for channel, pid in LANE_PLATFORM.items() if pid == platform_id]


def validate_key_accounts(
    db: Database,
    *,
    actor_user_id: int | None,
    is_admin: bool,
    account_ids: Any,
    channels: Any,
) -> list[str]:
    """Validate a Key's account selection and return the deduped id list.

    Rules: every id must exist, be unarchived, belong to a gateway-capable
    platform, and (when channels is non-empty) map into one of those channels.
    Normal users may only pick their own or shared accounts; admins may pick
    any account.
    """
    ids = parse_account_ids(account_ids)
    if not ids:
        return []
    if isinstance(channels, str):
        allowed = [c.strip() for c in channels.split(",") if c.strip()]
    else:
        allowed = [str(c).strip() for c in (channels or []) if str(c).strip()]
    placeholders = ",".join("?" for _ in ids)
    with db.read() as conn:
        rows = conn.execute(
            "SELECT id, platform_id, owner_user_id, archived_at FROM accounts "
            f"WHERE id IN ({placeholders})",
            ids,
        ).fetchall()
    by_id = {str(row["id"]): dict(row) for row in rows}
    for account_id in ids:
        row = by_id.get(account_id)
        if row is None:
            raise ApiError("VALIDATION_ERROR", f"账号 {account_id} 不存在", 422)
        if row.get("archived_at") is not None:
            raise ApiError(
                "VALIDATION_ERROR", f"账号 {account_id} 已归档，不能加入 Key 消费池", 422
            )
        owner = row.get("owner_user_id")
        if not is_admin and owner is not None and int(owner) != int(actor_user_id or -1):
            raise ApiError(
                "VALIDATION_ERROR",
                f"账号 {account_id} 不属于当前用户，不能加入 Key 消费池",
                422,
            )
        account_channels = _gateway_channels_for_platform(str(row["platform_id"]))
        if not account_channels:
            raise ApiError(
                "VALIDATION_ERROR",
                f"账号 {account_id} 所在平台不支持网关转发，不能加入 Key 消费池",
                422,
            )
        if allowed and not any(channel in allowed for channel in account_channels):
            raise ApiError(
                "VALIDATION_ERROR",
                f"账号 {account_id} 不属于该 Key 已选择的通道，不能加入 Key 消费池",
                422,
            )
    return ids


def filter_key_account_ids(
    db: Database, account_ids: Any, channels: Any
) -> list[str]:
    """Drop stored selections that no longer exist/are archived/conflict with channels."""
    ids = parse_account_ids(account_ids)
    if not ids:
        return []
    if isinstance(channels, str):
        allowed = [c.strip() for c in channels.split(",") if c.strip()]
    else:
        allowed = [str(c).strip() for c in (channels or []) if str(c).strip()]
    placeholders = ",".join("?" for _ in ids)
    with db.read() as conn:
        rows = conn.execute(
            "SELECT id, platform_id, archived_at FROM accounts "
            f"WHERE id IN ({placeholders})",
            ids,
        ).fetchall()
    by_id = {str(row["id"]): dict(row) for row in rows}
    out: list[str] = []
    for account_id in ids:
        row = by_id.get(account_id)
        if row is None or row.get("archived_at") is not None:
            continue
        account_channels = _gateway_channels_for_platform(str(row["platform_id"]))
        if not account_channels:
            continue
        if allowed and not any(channel in allowed for channel in account_channels):
            continue
        out.append(account_id)
    return out


def get_key(db: Database, key_id: int) -> dict[str, Any] | None:
    with db.read() as conn:
        row = conn.execute(
            "SELECT * FROM gateway_keys WHERE id=?", (int(key_id),)
        ).fetchone()
    return _one(row)


def list_keys(db: Database, user_id: int | None = None) -> list[dict[str, Any]]:
    sql = (
        "SELECT k.id, k.user_id, u.username, k.name, k.prefix, k.channels, "
        "k.account_ids, k.rpm_limit, "
        "k.daily_limit, k.enabled, k.created_at, k.last_used_at, "
        "(k.key_secret IS NOT NULL) AS has_secret "
        "FROM gateway_keys k LEFT JOIN users u ON u.id=k.user_id"
    )
    params: tuple = ()
    if user_id is not None:
        sql += " WHERE k.user_id=?"
        params = (user_id,)
    sql += " ORDER BY k.id DESC"
    with db.read() as conn:
        rows = conn.execute(sql, params).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["account_ids"] = parse_account_ids(item.get("account_ids"))
        out.append(item)
    return out


def issue_key(
    db: Database,
    user_id: int,
    name: str,
    channels: str = "",
    rpm_limit: int = 0,
    daily_limit: int = 0,
    cipher=None,
    account_ids: Any = "",
) -> str:
    plain = KEY_PREFIX + secrets.token_hex(24)
    with db.write() as conn:
        cur = conn.execute(
            "INSERT INTO gateway_keys(user_id, name, prefix, key_hash, channels, account_ids, "
            "rpm_limit, daily_limit, enabled, created_at) VALUES(?,?,?,?,?,?,?,?,1,?)",
            (user_id, (name or "默认密钥")[:60], plain[:14], sha256_hex(plain),
             (channels or "").strip(), serialize_account_ids(account_ids),
             max(0, int(rpm_limit)), max(0, int(daily_limit)), now_ts()),
        )
        key_id = int(cur.lastrowid)
        # 加密留一份完整 Key，属主随时可以复制回来；没有 cipher（老测试）就只存哈希。
        if cipher is not None:
            secret = cipher.encrypt(
                plain,
                account_id=key_binding(key_id),
                platform_id=KEY_PLATFORM,
                format=KEY_FORMAT,
                version=KEY_SECRET_VERSION,
            )
            conn.execute(
                "UPDATE gateway_keys SET key_secret=?, secret_updated_at=? WHERE id=?",
                (secret.decode("ascii"), now_ts(), key_id),
            )
        repo.audit(conn, "gateway.key.create", None, f"user={user_id} name={name}", actor="user")
    return plain


def key_binding(key_id: int) -> str:
    """Fernet 信封绑定用：把密钥密文钉在这一个 key id 上。"""
    return f"gateway-key-{int(key_id)}"


def rotate_key(db: Database, key_id: int, user_id: int | None = None, cipher=None) -> str | None:
    """给一把已存在的 Key 换一个新值（旧值立即失效）。

    旧版本只存了哈希的 Key 也能用这个「重建」，重建后就能正常复制了。
    """
    plain = KEY_PREFIX + secrets.token_hex(24)
    sql = "SELECT id, user_id FROM gateway_keys WHERE id=?"
    params: tuple = (int(key_id),)
    if user_id is not None:
        sql += " AND user_id=?"
        params = (int(key_id), int(user_id))
    with db.write() as conn:
        row = conn.execute(sql, params).fetchone()
        if row is None:
            return None
        secret = None
        if cipher is not None:
            secret = cipher.encrypt(
                plain,
                account_id=key_binding(int(row["id"])),
                platform_id=KEY_PLATFORM,
                format=KEY_FORMAT,
                version=KEY_SECRET_VERSION,
            ).decode("ascii")
        conn.execute(
            "UPDATE gateway_keys SET prefix=?, key_hash=?, key_secret=?, secret_updated_at=? WHERE id=?",
            (plain[:14], sha256_hex(plain), secret, now_ts() if secret else None, int(row["id"])),
        )
        repo.audit(conn, "gateway.key.rotate", None,
                   f"user={row['user_id']} key={row['id']}", actor="user")
    return plain


def get_key_secret(
    db: Database, cipher, key_id: int, user_id: int | None = None
) -> str | None:
    """读出完整 Key（仅属主本人或管理员）；旧 Key 没有密文时返回 None。"""
    sql = "SELECT id, user_id, key_secret FROM gateway_keys WHERE id=?"
    params: tuple = (int(key_id),)
    if user_id is not None:
        sql += " AND user_id=?"
        params = (int(key_id), int(user_id))
    with db.read() as conn:
        row = conn.execute(sql, params).fetchone()
    if row is None or not row["key_secret"]:
        return None
    try:
        return cipher.decrypt(
            row["key_secret"].encode("ascii"),
            account_id=key_binding(int(row["id"])),
            platform_id=KEY_PLATFORM,
            format=KEY_FORMAT,
            version=KEY_SECRET_VERSION,
        )
    except Exception:  # noqa: BLE001 - 密文坏了就当不可读，不抛给界面
        return None


def set_key(db: Database, key_id: int, user_id: int | None, *, enabled: bool | None = None) -> bool:
    with db.write() as conn:
        if user_id is None:
            cur = conn.execute("UPDATE gateway_keys SET enabled=? WHERE id=?",
                               (0 if enabled is False else 1, key_id))
        else:
            cur = conn.execute("UPDATE gateway_keys SET enabled=? WHERE id=? AND user_id=?",
                               (0 if enabled is False else 1, key_id, user_id))
        return cur.rowcount > 0


def update_key(
    db: Database,
    key_id: int,
    user_id: int | None,
    *,
    name: str | None = None,
    channels: str | None = None,
    account_ids: Any = None,
    rpm_limit: int | None = None,
    daily_limit: int | None = None,
    enabled: bool | None = None,
) -> bool:
    """Update provided fields of a Key; ``None`` means leave unchanged."""
    sets: list[str] = []
    params: list[Any] = []
    if name is not None:
        sets.append("name=?")
        params.append((name or "默认密钥")[:60])
    if channels is not None:
        sets.append("channels=?")
        params.append((channels or "").strip())
    if account_ids is not None:
        sets.append("account_ids=?")
        params.append(serialize_account_ids(account_ids))
    if rpm_limit is not None:
        sets.append("rpm_limit=?")
        params.append(max(0, int(rpm_limit)))
    if daily_limit is not None:
        sets.append("daily_limit=?")
        params.append(max(0, int(daily_limit)))
    if enabled is not None:
        sets.append("enabled=?")
        params.append(1 if enabled else 0)
    with db.write() as conn:
        if not sets:
            sql = "SELECT id FROM gateway_keys WHERE id=?"
            check_params: list[Any] = [int(key_id)]
            if user_id is not None:
                sql += " AND user_id=?"
                check_params.append(int(user_id))
            return conn.execute(sql, check_params).fetchone() is not None
        sql = "UPDATE gateway_keys SET " + ", ".join(sets) + " WHERE id=?"
        params.append(int(key_id))
        if user_id is not None:
            sql += " AND user_id=?"
            params.append(int(user_id))
        cur = conn.execute(sql, params)
        return cur.rowcount > 0


def delete_key(db: Database, key_id: int, user_id: int | None) -> bool:
    with db.write() as conn:
        if user_id is None:
            cur = conn.execute("DELETE FROM gateway_keys WHERE id=?", (key_id,))
        else:
            cur = conn.execute("DELETE FROM gateway_keys WHERE id=? AND user_id=?", (key_id, user_id))
        return cur.rowcount > 0


def resolve_key(db: Database, plain: str | None) -> dict[str, Any] | None:
    if not plain or not plain.startswith(KEY_PREFIX):
        return None
    with db.read() as conn:
        row = conn.execute(
            "SELECT k.*, u.username, u.role, u.enabled AS user_enabled FROM gateway_keys k "
            "JOIN users u ON u.id=k.user_id WHERE k.key_hash=?",
            (sha256_hex(plain),),
        ).fetchone()
    if row is None:
        return None
    data = dict(row)
    if not int(data["enabled"]) or not int(data["user_enabled"]):
        return None
    return data


TOUCH_KEY_INTERVAL_SECONDS = 60


def _maybe_touch_key(conn, key_id: int, ts: int) -> None:
    """Update last_used_at at most once per TOUCH_KEY_INTERVAL_SECONDS."""
    row = conn.execute(
        "SELECT last_used_at FROM gateway_keys WHERE id=?", (key_id,)
    ).fetchone()
    if row is None:
        return
    last = row["last_used_at"]
    if last is None or ts - int(last) >= TOUCH_KEY_INTERVAL_SECONDS:
        conn.execute(
            "UPDATE gateway_keys SET last_used_at=? WHERE id=?", (ts, key_id)
        )


def touch_key(db: Database, key_id: int, *, now: int | None = None) -> None:
    ts = now_ts() if now is None else int(now)
    with db.write() as conn:
        _maybe_touch_key(conn, int(key_id), ts)


def rate_limited(db: Database, key: dict[str, Any]) -> str | None:
    """Return a reason string when the key is over its rpm / daily budget."""
    now = now_ts()
    with db.read() as conn:
        if int(key.get("rpm_limit") or 0):
            n = conn.execute(
                "SELECT COUNT(*) FROM gateway_usage WHERE key_id=? AND created_at>?",
                (key["id"], now - 60),
            ).fetchone()[0]
            if int(n) >= int(key["rpm_limit"]):
                return f"该 Key 每分钟上限 {key['rpm_limit']} 次，已用 {n} 次"
        if int(key.get("daily_limit") or 0):
            day0 = now - now % 86400
            n = conn.execute(
                "SELECT COUNT(*) FROM gateway_usage WHERE key_id=? AND created_at>=?",
                (key["id"], day0),
            ).fetchone()[0]
            if int(n) >= int(key["daily_limit"]):
                return f"该 Key 每日上限 {key['daily_limit']} 次，已用 {n} 次"
    return None


# --------------------------------------------------------------------------- #
# usage
# --------------------------------------------------------------------------- #
def log_usage(
    db: Database,
    *,
    key: dict[str, Any] | None,
    channel: str,
    account_id: str | None,
    model: str,
    endpoint: str,
    status: int,
    tokens_in: int = 0,
    tokens_out: int = 0,
    ms: int = 0,
    stream: bool = False,
    created_at: int | None = None,
    touch_key_id: int | None = None,
) -> None:
    try:
        with db.write() as conn:
            conn.execute(
                "INSERT INTO gateway_usage(key_id, user_id, channel, account_id, model, endpoint, "
                "status, tokens_in, tokens_out, ms, stream, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (key["id"] if key else None, key["user_id"] if key else None, channel, account_id,
                 (model or "")[:120], endpoint, int(status), int(tokens_in), int(tokens_out),
                 int(ms), 1 if stream else 0,
                 int(created_at) if created_at is not None else now_ts()),
            )
            if touch_key_id is not None:
                _maybe_touch_key(conn, int(touch_key_id), now_ts())
    except Exception:  # noqa: BLE001 - usage must never break a request
        pass


def list_usage(db: Database, user_id: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
    sql = (
        "SELECT g.id, g.user_id, u.username, g.key_id, g.channel, g.model, g.endpoint, g.status, "
        "g.tokens_in, g.tokens_out, g.ms, g.stream, g.created_at FROM gateway_usage g "
        "LEFT JOIN users u ON u.id=g.user_id"
    )
    params: list[Any] = []
    if user_id is not None:
        sql += " WHERE g.user_id=?"
        params.append(user_id)
    sql += " ORDER BY g.id DESC LIMIT ?"
    params.append(max(1, min(int(limit), 500)))
    with db.read() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [dict(r) for r in rows]


def usage_totals(db: Database, user_id: int | None = None) -> dict[str, Any]:
    where, params = ("WHERE user_id=?", (user_id,)) if user_id is not None else ("", ())
    now = now_ts()
    day0 = now - now % 86400
    with db.read() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS calls, COALESCE(SUM(tokens_in+tokens_out),0) AS tokens, "
            "SUM(CASE WHEN status>=400 THEN 1 ELSE 0 END) AS errors FROM gateway_usage " + where,
            params,
        ).fetchone()
        today = conn.execute(
            "SELECT COUNT(*) AS calls FROM gateway_usage " + (where + " AND " if where else "WHERE ")
            + "created_at>=?",
            tuple(params) + (day0,),
        ).fetchone()
    return {"calls": int(row["calls"] or 0), "tokens": int(row["tokens"] or 0),
            "errors": int(row["errors"] or 0), "today_calls": int(today["calls"] or 0)}


def purge_usage(
    db: Database, older_than_days: int = 30, *, batch_size: int = 5000
) -> int:
    """Delete old gateway_usage rows in small committed batches.

    Batching keeps each write transaction short so concurrent gateway traffic
    is not blocked behind a large DELETE.
    """
    cutoff = now_ts() - int(older_than_days) * 86400
    batch = max(1, int(batch_size))
    removed = 0
    while True:
        with db.write() as conn:
            cur = conn.execute(
                "DELETE FROM gateway_usage WHERE id IN ("
                "SELECT id FROM gateway_usage WHERE created_at<? "
                "ORDER BY created_at, id LIMIT ?)",
                (cutoff, batch),
            )
            count = max(0, int(cur.rowcount or 0))
            removed += count
        if count < batch:
            break
    return removed


# --------------------------------------------------------------------------- #
# 调用记录（分页）与调用统计
# --------------------------------------------------------------------------- #
_USAGE_COLUMNS = (
    "g.id, g.user_id, u.username, g.key_id, k.name AS key_name, g.channel, g.account_id, "
    "g.model, g.endpoint, g.status, g.tokens_in, g.tokens_out, g.ms, g.stream, g.created_at"
)
_USAGE_FROM = (
    "FROM gateway_usage g LEFT JOIN users u ON u.id=g.user_id "
    "LEFT JOIN gateway_keys k ON k.id=g.key_id"
)


def _usage_filters(
    user_id: int | None,
    *,
    channel: str | None = None,
    ok: str | None = None,
    start: int | None = None,
    end: int | None = None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if user_id is not None:
        clauses.append("g.user_id=?")
        params.append(int(user_id))
    if channel:
        clauses.append("g.channel=?")
        params.append(channel)
    if ok == "ok":
        clauses.append("g.status<400")
    elif ok == "error":
        clauses.append("g.status>=400")
    if start is not None:
        clauses.append("g.created_at>=?")
        params.append(int(start))
    if end is not None:
        clauses.append("g.created_at<?")
        params.append(int(end))
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def usage_page(
    db: Database,
    user_id: int | None = None,
    *,
    page: int = 1,
    page_size: int = 10,
    channel: str | None = None,
    ok: str | None = None,
    start: int | None = None,
    end: int | None = None,
) -> dict[str, Any]:
    """一页调用记录 + 总数（筛选条件相同），给「调用记录」页用。"""
    page_size = max(1, min(int(page_size), 200))
    page = max(1, int(page))
    where, params = _usage_filters(user_id, channel=channel, ok=ok, start=start, end=end)
    with db.read() as conn:
        total = int(
            conn.execute("SELECT COUNT(*) FROM gateway_usage g" + where, tuple(params)).fetchone()[0] or 0
        )
        rows = conn.execute(
            f"SELECT {_USAGE_COLUMNS} {_USAGE_FROM}{where} ORDER BY g.id DESC LIMIT ? OFFSET ?",
            tuple(params) + (page_size, (page - 1) * page_size),
        ).fetchall()
    pages = max(1, (total + page_size - 1) // page_size)
    return {
        "items": [dict(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
    }


def usage_stats(
    db: Database,
    user_id: int | None = None,
    *,
    start: int,
    end: int,
    bucket: str = "hour",
    tz_offset: int = 8 * 3600,
) -> dict[str, Any]:
    """区间内聚合：总量 / 成功率 / 每桶趋势 / 按通道 / 按模型。

    ``bucket`` 是 ``hour`` 或 ``day``；桶标签按 ``tz_offset`` 换算成本地时间，
    和界面上选日期看到的一致（Hub 默认 Asia/Shanghai）。
    """
    where, params = _usage_filters(user_id, start=start, end=end)
    size = 3600 if bucket == "hour" else 86400
    with db.read() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS calls, "
            "SUM(CASE WHEN g.status<400 THEN 1 ELSE 0 END) AS ok_calls, "
            "SUM(CASE WHEN g.status>=400 THEN 1 ELSE 0 END) AS errors, "
            "COALESCE(SUM(g.tokens_in),0) AS tokens_in, "
            "COALESCE(SUM(g.tokens_out),0) AS tokens_out, "
            "COALESCE(SUM(g.ms),0) AS ms_total, "
            "SUM(CASE WHEN g.stream=1 THEN 1 ELSE 0 END) AS streams " + _USAGE_FROM + where,
            tuple(params),
        ).fetchone()
        series_rows = conn.execute(
            "SELECT ((g.created_at + ?) / ?) * ? - ? AS slot, "
            "COUNT(*) AS calls, SUM(CASE WHEN g.status>=400 THEN 1 ELSE 0 END) AS errors, "
            "COALESCE(SUM(g.tokens_in+g.tokens_out),0) AS tokens " + _USAGE_FROM + where
            + " GROUP BY slot ORDER BY slot",
            (tz_offset, size, size, tz_offset) + tuple(params),
        ).fetchall()
        by_channel = conn.execute(
            "SELECT g.channel AS channel, COUNT(*) AS calls, "
            "SUM(CASE WHEN g.status>=400 THEN 1 ELSE 0 END) AS errors, "
            "COALESCE(SUM(g.tokens_in+g.tokens_out),0) AS tokens " + _USAGE_FROM + where
            + " GROUP BY g.channel ORDER BY calls DESC",
            tuple(params),
        ).fetchall()
        by_model = conn.execute(
            "SELECT g.channel AS channel, g.model AS model, COUNT(*) AS calls, "
            "COALESCE(SUM(g.tokens_in+g.tokens_out),0) AS tokens " + _USAGE_FROM + where
            + " GROUP BY g.channel, g.model ORDER BY calls DESC LIMIT 12",
            tuple(params),
        ).fetchall()
    calls = int(row["calls"] or 0)
    ok_calls = int(row["ok_calls"] or 0)
    return {
        "calls": calls,
        "ok_calls": ok_calls,
        "errors": int(row["errors"] or 0),
        "success_rate": (ok_calls / calls) if calls else None,
        "tokens_in": int(row["tokens_in"] or 0),
        "tokens_out": int(row["tokens_out"] or 0),
        "tokens": int(row["tokens_in"] or 0) + int(row["tokens_out"] or 0),
        "avg_ms": int(row["ms_total"] / calls) if calls else 0,
        "streams": int(row["streams"] or 0),
        "bucket": bucket,
        "series": [
            {
                "slot": int(r["slot"]),
                "calls": int(r["calls"] or 0),
                "errors": int(r["errors"] or 0),
                "tokens": int(r["tokens"] or 0),
            }
            for r in series_rows
        ],
        "channels": [
            {
                "channel": r["channel"],
                "calls": int(r["calls"] or 0),
                "errors": int(r["errors"] or 0),
                "tokens": int(r["tokens"] or 0),
                "success_rate": (
                    int(r["calls"] or 0) - int(r["errors"] or 0)
                ) / int(r["calls"] or 0) if int(r["calls"] or 0) else None,
            }
            for r in by_channel
        ],
        "models": [
            {
                "channel": r["channel"],
                "model": r["model"] or "",
                "calls": int(r["calls"] or 0),
                "tokens": int(r["tokens"] or 0),
            }
            for r in by_model
        ],
    }


def latest_balance_for_accounts(db: Database, account_ids: list[str]) -> dict[str, dict[str, Any]]:
    """每个账号最近一次余额快照（含更早一次，用来算区间消耗）。"""
    if not account_ids:
        return {}
    placeholders = ",".join("?" for _ in account_ids)
    with db.read() as conn:
        rows = conn.execute(
            "SELECT account_id, unit, remaining, total, observed_at FROM balance_snapshots "
            f"WHERE account_id IN ({placeholders}) ORDER BY account_id, observed_at DESC",
            tuple(account_ids),
        ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        entry = out.setdefault(str(r["account_id"]), {"unit": r["unit"], "points": []})
        if len(entry["points"]) < 2:
            entry["points"].append(
                {"remaining": r["remaining"], "observed_at": int(r["observed_at"])}
            )
    return out


__all__ = [
    "KEY_FORMAT",
    "KEY_PLATFORM",
    "KEY_PREFIX",
    "KEY_SECRET_VERSION",
    "authenticate",
    "create_session",
    "create_user",
    "delete_key",
    "delete_user",
    "drop_session",
    "get_key_secret",
    "get_user",
    "get_user_by_name",
    "issue_key",
    "key_binding",
    "latest_balance_for_accounts",
    "list_keys",
    "list_usage",
    "list_users",
    "log_usage",
    "purge_usage",
    "rate_limited",
    "resolve_key",
    "rotate_key",
    "set_key",
    "touch_key",
    "update_user",
    "usage_page",
    "usage_stats",
    "usage_totals",
    "user_for_session",
]
