"""Credential storage: encryption is always bound to account/platform/format.

Two secret formats exist:

* ``SESSION_JSON`` - a sanitized browser login snapshot (cookies + whitelisted
  localStorage values) captured by ``tools/auth_helper.py``. The plaintext never
  leaves this module: it is encrypted with :class:`CredentialCipher`, whose
  envelope binds ciphertext to account / platform / format / version.
* ``CLI_AUTH`` - the CodeBuddy CLI login record.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..core.clock import now_ts, to_iso
from ..core.redaction import redact_text
from ..core.security import CredentialCipher
from ..db import repositories as repo
from .cli_auth import mask_uid


KEY_ID = "hub-key-1"
SESSION_FORMAT = "SESSION_JSON"
CLI_FORMAT = "CLI_AUTH"
BROWSER_SOURCE = "BROWSER_HELPER"

# Only these localStorage keys are persisted. Everything else is dropped before
# encryption, so unrelated page state (feature flags, caches) never reaches disk.
_LOCAL_STORAGE_HINTS = ("token", "authorization", "user")
COOKIE_FIELDS = ("name", "value", "domain", "path", "expires")
MAX_COOKIES = 50
MAX_VALUE_LENGTH = 8192
_PROBE_KEY_PREFIX = "auth_probe:"
_EXTERNAL_KEY_PREFIX = "auth_external:"
# Platforms whose credentials can be renewed unattended by the scheduler and
# therefore may be reported as auto-refreshing while healthy.  Keep the list
# narrow: the status endpoint is also consumed by channels that must retain
# their existing expiry / re-login hints.
AUTO_REFRESH_PLATFORMS = frozenset({"zhima_cn"})


def _whitelisted_storage_key(key: str) -> bool:
    lowered = key.strip().lower()
    if not lowered:
        return False
    return any(hint in lowered for hint in _LOCAL_STORAGE_HINTS)


def sanitize_session(raw: Any) -> dict[str, Any]:
    """Return the only shape we persist: cookies + whitelisted localStorage.

    Raises ``ValueError`` with a user-safe message for anything malformed. The
    error never echoes cookie or token values.
    """
    if not isinstance(raw, dict):
        raise ValueError("session 必须是对象")
    cookies_raw = raw.get("cookies")
    if cookies_raw is None:
        cookies_raw = []
    if not isinstance(cookies_raw, list):
        raise ValueError("session.cookies 必须是数组")
    if len(cookies_raw) > MAX_COOKIES:
        raise ValueError("session.cookies 数量过多")
    cookies: list[dict[str, Any]] = []
    for item in cookies_raw:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        value = item.get("value")
        if not isinstance(name, str) or not name.strip() or value is None:
            continue
        value = str(value)
        if len(value) > MAX_VALUE_LENGTH:
            raise ValueError("cookie 值过长")
        cookie: dict[str, Any] = {"name": name.strip()[:256], "value": value}
        for field in ("domain", "path"):
            field_value = item.get(field)
            if isinstance(field_value, str) and field_value:
                cookie[field] = field_value[:256]
        expires = item.get("expires")
        if isinstance(expires, (int, float)) and not isinstance(expires, bool):
            cookie["expires"] = int(expires)
        cookies.append(cookie)

    storage_raw = raw.get("local_storage")
    if storage_raw is None:
        storage_raw = raw.get("localStorage")
    if storage_raw is None:
        storage_raw = {}
    if not isinstance(storage_raw, dict):
        raise ValueError("session.local_storage 必须是对象")
    storage: dict[str, str] = {}
    for key, value in storage_raw.items():
        if not isinstance(key, str) or not _whitelisted_storage_key(key):
            continue
        if value is None:
            continue
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        if len(text) > MAX_VALUE_LENGTH:
            raise ValueError("localStorage 值过长")
        storage[key[:256]] = text

    if not cookies and not storage:
        raise ValueError("会话不包含可用的 cookies 或 local_storage 白名单键")
    return {"cookies": cookies, "local_storage": storage}


def store_session(
    conn: sqlite3.Connection,
    cipher: CredentialCipher,
    *,
    account: dict,
    session: dict,
    source: str = BROWSER_SOURCE,
    expires_at: int | None = None,
) -> dict[str, Any]:
    """Encrypt and persist a sanitized browser session.

    Returns only non-secret metadata (counts) for audit/logging.
    """
    sanitized = sanitize_session(session)
    plaintext = json.dumps(
        sanitized, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    )
    ciphertext = cipher.encrypt(
        plaintext,
        account_id=account["id"],
        platform_id=account["platform_id"],
        format=SESSION_FORMAT,
        version=1,
    )
    repo.upsert_credential(
        conn,
        account_id=account["id"],
        key_id=KEY_ID,
        ciphertext=ciphertext,
        format=SESSION_FORMAT,
        version=1,
        expires_at=expires_at,
    )
    # Captured but not yet verified; the VALIDATE probe confirms it.
    repo.update_account(conn, account["id"], auth_status="REVIEW")
    clear_probe(conn, account["id"])
    return {
        "format": SESSION_FORMAT,
        "source": source,
        "cookie_count": len(sanitized["cookies"]),
        "storage_key_count": len(sanitized["local_storage"]),
    }


def load_session(
    conn: sqlite3.Connection, cipher: CredentialCipher, account: dict
) -> dict[str, Any] | None:
    """Decrypt the SESSION_JSON snapshot, or None when absent/undecryptable."""
    row = repo.get_credential(conn, account["id"])
    if row is None or row["format"] != SESSION_FORMAT:
        return None
    try:
        plaintext = cipher.decrypt(
            bytes(row["ciphertext"]),
            account_id=account["id"],
            platform_id=account["platform_id"],
            format=SESSION_FORMAT,
            version=int(row["version"]),
        )
        data = json.loads(plaintext)
    except Exception:  # noqa: BLE001 - any failure means "no usable session"
        return None
    if not isinstance(data, dict):
        return None
    return data


def _trae_context(account: dict, record: dict) -> dict:
    if account["platform_id"] != "trae_cn":
        return {}
    # Keep only the adapter's session metadata inside the encrypted payload.
    return {k: record[k] for k in ("device_id", "machine_id", "ide_version", "client_id")
            if record.get(k)}


def store_cli_auth(
    conn: sqlite3.Connection,
    cipher: CredentialCipher,
    *,
    account: dict,
    record: dict[str, Any],
) -> dict[str, Any]:
    """Encrypt the CLI JWT snapshot and persist only non-secret metadata."""
    expires_at = record.get("expires_at")
    expires_at = int(expires_at) if isinstance(expires_at, int) else None
    payload = {
        **_trae_context(account, record),
        "access_token": record["access_token"],
        "uid": record["uid"],
        "nickname": record.get("nickname"),
        "domain": record.get("domain"),
        "region": record.get("region"),
        "enterprise_id": record.get("enterprise_id")
        or record.get("enterpriseId")
        or "",
        "expires_at": expires_at,
        "refresh_token": record.get("refresh_token"),
        "cookie": record.get("cookie"),
        "refresh_expires_at": record.get("refresh_expires_at"),
        "token_expires_in": record.get("token_expires_in"),
        "refresh_token_expires_in": record.get("refresh_token_expires_in"),
        "kind": record.get("kind"),
        "email": record.get("email"),
        # 讯飞这类 AK/SK 平台会带 app_id；留着方便以后按应用查用量。
        "app_id": record.get("app_id") or record.get("appId") or "",
    }
    plaintext = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    ciphertext = cipher.encrypt(
        plaintext,
        account_id=account["id"],
        platform_id=account["platform_id"],
        format=CLI_FORMAT,
        version=1,
    )
    repo.upsert_credential(
        conn,
        account_id=account["id"],
        key_id=KEY_ID,
        ciphertext=ciphertext,
        format=CLI_FORMAT,
        version=1,
        expires_at=expires_at,
    )
    meta = {
        "mode": CLI_FORMAT,
        "masked_uid": mask_uid(record["uid"]),
        "nickname": record.get("nickname"),
        "expires_at": expires_at,
        "has_refresh_token": bool(record.get("refresh_token")),
    }
    repo.set_setting(conn, _EXTERNAL_KEY_PREFIX + account["id"], meta)
    repo.update_account(conn, account["id"], auth_status="REVIEW")
    clear_probe(conn, account["id"])
    return meta


def load_cli_auth(
    conn: sqlite3.Connection, cipher: CredentialCipher, account: dict
) -> dict[str, Any] | None:
    row = repo.get_credential(conn, account["id"])
    if row is None or row["format"] != CLI_FORMAT:
        return None
    try:
        plaintext = cipher.decrypt(
            bytes(row["ciphertext"]),
            account_id=account["id"],
            platform_id=account["platform_id"],
            format=CLI_FORMAT,
            version=int(row["version"]),
        )
        data = json.loads(plaintext)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(data, dict) or not data.get("access_token") or not data.get("uid"):
        return None
    return data


def save_cli_tokens(
    conn: sqlite3.Connection,
    cipher: CredentialCipher,
    *,
    account: dict,
    access_token: str,
    refresh_token: str | None,
    expires_at: int | None,
    refresh_expires_at: int | None,
    token_expires_in: int | None = None,
    refresh_token_expires_in: int | None = None,
    actor: str = "scheduler",
    profile: dict | None = None,
) -> int:
    """Persist rotated CLI tokens under a new credential version.

    Returns the new version. The audit line never contains token material.
    """
    row = repo.get_credential(conn, account["id"])
    if row is None or row["format"] != CLI_FORMAT:
        raise ValueError("CLI 凭据不存在")
    previous = load_cli_auth(conn, cipher, account) or {}
    payload = {
        "access_token": access_token,
        **_trae_context(account, previous),
        **_trae_context(account, profile or {}),
        "uid": previous.get("uid") or "",
        "nickname": previous.get("nickname"),
        "domain": previous.get("domain"),
        "region": previous.get("region")
        or (
            "GLOBAL"
            if str(previous.get("domain") or "").endswith("workbuddy.ai")
            else "CN"
        ),
        "enterprise_id": previous.get("enterprise_id")
        or previous.get("enterpriseId")
        or "",
        "expires_at": expires_at,
        "refresh_token": refresh_token or previous.get("refresh_token"),
        "cookie": previous.get("cookie"),
        "refresh_expires_at": refresh_expires_at or previous.get("refresh_expires_at"),
        "token_expires_in": (
            token_expires_in
            if token_expires_in is not None
            else previous.get("token_expires_in")
        ),
        "refresh_token_expires_in": (
            refresh_token_expires_in
            if refresh_token_expires_in is not None
            else previous.get("refresh_token_expires_in")
        ),
        "kind": previous.get("kind"),
        "email": previous.get("email"),
    }
    if profile:
        for key in ("uid", "nickname", "domain", "region", "enterprise_id", "cookie"):
            value = profile.get(key)
            if value:
                payload[key] = value
        if profile.get("domain") and not profile.get("region"):
            payload["region"] = (
                "GLOBAL"
                if str(profile["domain"]).lower().endswith("workbuddy.ai")
                else "CN"
            )
    version = int(row["version"]) + 1
    ciphertext = cipher.encrypt(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
        account_id=account["id"],
        platform_id=account["platform_id"],
        format=CLI_FORMAT,
        version=version,
    )
    repo.upsert_credential(
        conn,
        account_id=account["id"],
        key_id=KEY_ID,
        ciphertext=ciphertext,
        format=CLI_FORMAT,
        version=version,
        expires_at=expires_at,
    )
    repo.set_setting(
        conn,
        _EXTERNAL_KEY_PREFIX + account["id"],
        {
            "mode": CLI_FORMAT,
            "masked_uid": mask_uid(payload["uid"]),
            "nickname": payload["nickname"],
            "expires_at": expires_at,
            "has_refresh_token": bool(payload["refresh_token"]),
        },
    )
    repo.update_account(conn, account["id"], auth_status="VALID")
    repo.audit(
        conn,
        "auth.refresh",
        account["id"],
        f"CLI accessToken 已刷新，version={version}；不记录 token",
        actor=actor,
    )
    return version


def external_account(
    conn: sqlite3.Connection, account_id: str
) -> dict[str, Any] | None:
    data = repo.get_setting(conn, _EXTERNAL_KEY_PREFIX + account_id, None)
    return data if isinstance(data, dict) else None


def record_probe(
    conn: sqlite3.Connection,
    account_id: str,
    *,
    outcome: str,
    http_status: int | None = None,
    safe_reason: str | None = None,
) -> None:
    repo.set_setting(
        conn,
        _PROBE_KEY_PREFIX + account_id,
        {
            "outcome": outcome,
            "http_status": http_status,
            "safe_reason": redact_text(safe_reason, max_length=120) or None,
            "at": now_ts(),
        },
    )


def probe_record(conn: sqlite3.Connection, account_id: str) -> dict[str, Any] | None:
    data = repo.get_setting(conn, _PROBE_KEY_PREFIX + account_id, None)
    return data if isinstance(data, dict) else None


def clear_probe(conn: sqlite3.Connection, account_id: str) -> None:
    repo.delete_setting(conn, _PROBE_KEY_PREFIX + account_id)


def _safe_iso(value: int | None) -> str | None:
    if value is None:
        return None
    try:
        return to_iso(int(value))
    except (OSError, OverflowError, ValueError):
        return None


def session_status(conn: sqlite3.Connection, account: dict) -> dict[str, Any]:
    """Non-secret authorization status payload (never returns secret material)."""
    row = repo.get_credential(conn, account["id"])
    probe = probe_record(conn, account["id"])
    fmt = row["format"] if row else None
    external = external_account(conn, account["id"]) if fmt == CLI_FORMAT else None
    expires_at = int(row["expires_at"]) if row and row["expires_at"] else None
    # A healthy credential is "auto-refreshing" only when it is renewable and
    # the scheduler can see an expiry to schedule against.  Expired/REVIEW/
    # failed credentials fall back to the normal re-login hints.
    auto_refresh = bool(
        fmt == CLI_FORMAT
        and expires_at is not None
        and account["platform_id"] in AUTO_REFRESH_PLATFORMS
        and account["auth_status"] == "VALID"
        and isinstance(external, dict)
        and external.get("has_refresh_token")
    )
    return {
        "account_id": account["id"],
        "auth_status": account["auth_status"],
        "format": fmt,
        "mode": fmt,
        "auto_refresh": auto_refresh,
        "external_account": (
            {
                "masked_uid": external.get("masked_uid"),
                "nickname": external.get("nickname"),
            }
            if isinstance(external, dict)
            else None
        ),
        "captured_at": _safe_iso(int(row["updated_at"])) if row else None,
        "expires_hint": _safe_iso(expires_at),
        "expires_at": _safe_iso(expires_at),
        "last_probe_at": _safe_iso(int(probe["at"])) if probe and probe.get("at") else None,
        "last_probe_result": (
            {
                "outcome": probe.get("outcome"),
                "http_status": probe.get("http_status"),
                "safe_reason": probe.get("safe_reason"),
            }
            if probe
            else None
        ),
    }


def revoke(conn: sqlite3.Connection, account_id: str) -> None:
    repo.delete_credential(conn, account_id)
    clear_probe(conn, account_id)
    repo.delete_setting(conn, _EXTERNAL_KEY_PREFIX + account_id)
    repo.update_account(conn, account_id, auth_status="UNCONFIGURED")
    repo.cancel_queued_jobs(conn, account_id, reason="授权已撤销", actor="admin")


def load_secret(
    conn: sqlite3.Connection, cipher: CredentialCipher, account: dict
) -> str | None:
    row = repo.get_credential(conn, account["id"])
    if row is None or row["format"] in (SESSION_FORMAT, CLI_FORMAT):
        return None
    try:
        return cipher.decrypt(
            bytes(row["ciphertext"]),
            account_id=account["id"],
            platform_id=account["platform_id"],
            format=row["format"],
            version=int(row["version"]),
        )
    except Exception:
        return None


def version_of(conn: sqlite3.Connection, account_id: str) -> int | None:
    row = repo.get_credential(conn, account_id)
    return int(row["version"]) if row else None


def has_real_credential(conn: sqlite3.Connection, account_id: str) -> bool:
    """True when the account is backed by a captured real login state.

    Such an account is never answered with a legacy synthetic balance.
    """
    row = repo.get_credential(conn, account_id)
    return row is not None and row["format"] in (SESSION_FORMAT, CLI_FORMAT)
