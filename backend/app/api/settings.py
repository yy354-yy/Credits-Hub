"""Settings endpoints (CONTRACT 5.8)."""
from __future__ import annotations

import json
import re
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

from ..adapters.manifest import REAL_PLATFORM_IDS, disabled_reason
from ..core.errors import validation_error
from ..db import repositories as repo
from ..services import outbox
from .deps import AuthContext, get_db, require_admin_csrf, require_session

router = APIRouter(prefix="/settings", tags=["settings"])

_EMAIL_RE = re.compile(r"^([^@\s]{1,64})@([^@\s]{1,128})$")


class NotificationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str | None = None
    webhook_url: str | None = None
    email: str | None = None


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    timezone: str | None = None
    paused: bool | None = None
    retention_days: int | None = None
    notification: NotificationBody | None = None


def _mask_email(value: str | None) -> str | None:
    if not value:
        return None
    match = _EMAIL_RE.match(value)
    if not match:
        raise validation_error("email 格式不合法")
    local, domain = match.group(1), match.group(2)
    return local[0] + "***@" + domain


def _view(conn, settings) -> dict:
    timezone_name = str(repo.get_setting(conn, "app.timezone", "Asia/Shanghai"))
    paused = bool(repo.get_setting(conn, "app.paused", False))
    retention_days = int(repo.get_setting(conn, "app.retention_days", 180))
    platforms = repo.list_platforms(conn)
    policy = [
        {
            "platform_id": row["id"],
            "live_allowed": bool(row["live_enabled"]) and row["id"] in REAL_PLATFORM_IDS,
            "manual_only": bool(row["manual_only"]),
            "reason": _policy_reason(row),
        }
        for row in platforms
    ]
    return {
        "timezone": timezone_name,
        "paused": paused,
        "live_enabled_global": bool(settings.live_enabled),
        "retention_days": retention_days,
        "notification": outbox.settings_view(conn, settings),
        "platform_policy": policy,
        "version": "internal-v1",
    }


def _policy_reason(row) -> str:
    if row["manual_only"]:
        return "仅人工：未取得官方集成许可"
    return disabled_reason(row["id"])


@router.get("")
def get_settings(request: Request, _auth: AuthContext = Depends(require_session)):
    db = get_db(request)
    with db.read() as conn:
        return _view(conn, request.app.state.settings)


@router.put("")
def put_settings(
    request: Request,
    body: SettingsBody,
    auth: AuthContext = Depends(require_admin_csrf),
):
    settings = request.app.state.settings
    db = get_db(request)
    if body.timezone is not None:
        try:
            ZoneInfo(body.timezone)
        except Exception:  # noqa: BLE001
            raise validation_error("timezone 不是可解析的 IANA 时区")
    if body.retention_days is not None and not (30 <= body.retention_days <= 3650):
        raise validation_error("retention_days 必须在 30–3650 之间")

    notification = None
    if body.notification is not None:
        mode = body.notification.mode or "none"
        if mode not in {"none", "webhook", "email", "feishu", "wechat"}:
            raise validation_error(
                "notification.mode 必须为 none|webhook|email|feishu|wechat"
            )
        notification = {"mode": mode}
        if body.notification.webhook_url:
            parsed = urlparse(body.notification.webhook_url)
            allowlist = set(settings.webhook_allowlist)
            if parsed.scheme != "https" or not parsed.hostname:
                raise validation_error("webhook 必须为 https 地址")
            if parsed.hostname not in allowlist:
                raise validation_error("webhook 域名不在白名单内")
            notification["webhook_url"] = body.notification.webhook_url
        if body.notification.email:
            notification["email"] = _mask_email(body.notification.email)
        if mode == "webhook" and not notification.get("webhook_url"):
            raise validation_error("webhook 模式必须提供白名单内的 https 地址")

    with db.write() as conn:
        if body.timezone is not None:
            repo.set_setting(conn, "app.timezone", body.timezone)
        if body.paused is not None:
            repo.set_setting(conn, "app.paused", bool(body.paused))
        if body.retention_days is not None:
            repo.set_setting(conn, "app.retention_days", int(body.retention_days))
        if notification is not None:
            repo.set_setting(conn, "notification", notification)
        repo.audit(
            conn,
            "settings.update",
            None,
            "settings fields="
            + ",".join(
                name
                for name in ("timezone", "paused", "retention_days", "notification")
                if getattr(body, name) is not None
            ),
            actor=auth.username,
        )
        return _view(conn, settings)
