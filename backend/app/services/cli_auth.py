"""Read the official CodeBuddy CLI login state (M10-B).

The CLI writes a JSON file containing a plain JWT under ``auth.accessToken``.
Everything except the fields the Hub needs is dropped immediately, and the
token is never printed, logged or returned by an API response.

Paths (CONTRACT §11.1):
* Windows: %LOCALAPPDATA%\\CodeBuddyExtension\\Data\\Public\\auth\\Tencent-Cloud.coding-copilot.info
* Linux:   $XDG_DATA_HOME/CodeBuddyExtension/Data/Public/auth/Tencent-Cloud.coding-copilot.info
* ``HUB_CLI_AUTH_PATH`` overrides both.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

FILE_NAME = "Tencent-Cloud.coding-copilot.info"


class CliAuthError(RuntimeError):
    """Base class for CLI auth file problems (message is user-safe)."""


class CliAuthMissing(CliAuthError):
    pass


class CliAuthInvalid(CliAuthError):
    pass


def default_path() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        root = Path(base)
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        root = Path(base)
    return root / "CodeBuddyExtension" / "Data" / "Public" / "auth" / FILE_NAME


def resolve_path(settings) -> Path:
    configured = getattr(settings, "cli_auth_path", None)
    return Path(configured) if configured else default_path()


def mask_uid(uid: str | None) -> str | None:
    """Only the last four characters of the external uid may be shown."""
    if not uid:
        return None
    text = str(uid)
    return "***" + text[-4:] if len(text) > 4 else "***"


def _jwt_payload(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        raise CliAuthInvalid("CLI 登录态中的 accessToken 不是合法 JWT")
    payload = parts[1]
    padding = "=" * (-len(payload) % 4)
    try:
        decoded = base64.urlsafe_b64decode((payload + padding).encode("ascii"))
        data = json.loads(decoded.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CliAuthInvalid("CLI 登录态中的 JWT 载荷无法解析") from exc
    if not isinstance(data, dict):
        raise CliAuthInvalid("CLI 登录态中的 JWT 载荷不是对象")
    return data


def _normalize_epoch(value: int) -> int | None:
    """Accept seconds or milliseconds and keep only a plausible Unix time."""
    if value > 10_000_000_000:  # milliseconds
        value = value // 1000
    if value < 946_684_800 or value > 4_102_444_800:  # 2000-01-01 .. 2100-01-01
        return None
    return value


def _coerce_expires(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return _normalize_epoch(int(value))
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return _normalize_epoch(int(text))
    from ..core.clock import from_iso

    try:
        return _normalize_epoch(from_iso(text))
    except ValueError:
        return None


def _coerce_seconds(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if 0 <= parsed <= 366 * 86400 else None


def read(settings) -> dict[str, Any]:
    """Read and normalize the CLI auth file; raises user-safe CLI errors."""
    path = resolve_path(settings)
    if not path.is_file():
        raise CliAuthMissing(f"未找到 CodeBuddy CLI 登录态文件：{path}")
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CliAuthInvalid("CLI 登录态文件无法读取") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CliAuthInvalid("CLI 登录态文件不是合法 JSON") from exc
    if not isinstance(data, dict):
        raise CliAuthInvalid("CLI 登录态文件结构不合法")

    auth = data.get("auth")
    account = data.get("account")
    if not isinstance(auth, dict) or not isinstance(account, dict):
        raise CliAuthInvalid("CLI 登录态缺少 auth/account 段")
    token = auth.get("accessToken") or auth.get("access_token")
    uid = account.get("uid") or account.get("userId")
    if not isinstance(token, str) or not token.strip():
        raise CliAuthInvalid("CLI 登录态缺少 auth.accessToken")
    if not isinstance(uid, str) or not uid.strip():
        raise CliAuthInvalid("CLI 登录态缺少 account.uid")
    payload = _jwt_payload(token.strip())
    expires_at = _coerce_expires(auth.get("expiresAt")) or _coerce_expires(payload.get("exp"))
    refresh_token = auth.get("refreshToken") or auth.get("refresh_token")
    refresh_expires_at = _coerce_expires(
        auth.get("refreshExpiresAt") or auth.get("refresh_expires_at")
    )
    nickname = account.get("nickname") or account.get("name")
    domain = auth.get("domain")
    return {
        "access_token": token.strip(),
        "uid": uid.strip(),
        "nickname": nickname if isinstance(nickname, str) else None,
        "domain": domain if isinstance(domain, str) else None,
        "expires_at": expires_at,
        "refresh_token": (
            refresh_token.strip()
            if isinstance(refresh_token, str) and refresh_token.strip()
            else None
        ),
        "refresh_expires_at": refresh_expires_at,
        "token_expires_in": _coerce_seconds(auth.get("expiresIn")),
        "refresh_token_expires_in": _coerce_seconds(auth.get("refreshExpiresIn")),
    }


def public_view(record: dict[str, Any]) -> dict[str, Any]:
    """Non-secret summary for tooling output."""
    return {
        "uid": mask_uid(record.get("uid")),
        "nickname": record.get("nickname"),
        "domain": record.get("domain"),
        "token_length": len(record.get("access_token") or ""),
        "expires_at": record.get("expires_at"),
        "has_refresh_token": bool(record.get("refresh_token")),
        "refresh_expires_at": record.get("refresh_expires_at"),
    }
