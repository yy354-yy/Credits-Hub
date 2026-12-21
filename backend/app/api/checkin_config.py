"""签到配置：一处勾选「哪些账号自动签到」，不再逐个账号填表。

设计：

* 只有**声明了 CHECKIN_CLAIM**的平台账号才出现在可选列表里（芝麻只做文本转发、
  没有签到接口，所以永远不会出现在这里，后端也不接受它的账号 id）；
* 保存时一次性写两件事：时间（时区/本地时间/窗口）落进每个被勾选账号的
  ``schedules`` 行，并把这些行 ``enabled`` 置 1；没勾的置 0（不删除，随时可以再勾）；
* 关掉签到就等于关掉这些账号的排程，执行器不再为它们建签到任务。
"""
from __future__ import annotations

from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from ..adapters import manifest
from ..core.clock import next_schedule_run, to_iso
from ..core.errors import ApiError
from ..db import repositories as repo
from ..services import ownership
from .deps import AuthContext, get_db, require_csrf, require_session
from .accounts import HHMM_RE, parse_hhmm, validation_error

router = APIRouter(prefix="/checkin", tags=["checkin"])

DEFAULT_TZ = "Asia/Shanghai"
DEFAULT_TIME = "08:00"
DEFAULT_FALLBACK = "09:00"
DEFAULT_WINDOW_START = "07:00"
DEFAULT_WINDOW_END = "23:59"


class CheckinConfigBody(BaseModel):
    timezone: str = Field(default=DEFAULT_TZ, max_length=64)
    local_time: str = Field(default=DEFAULT_TIME, max_length=5)
    fallback_time: str | None = Field(default=DEFAULT_FALLBACK, max_length=5)
    window_start: str = Field(default=DEFAULT_WINDOW_START, max_length=5)
    window_end: str = Field(default=DEFAULT_WINDOW_END, max_length=5)
    account_ids: list[str] = Field(default_factory=list)


def _checkin_platform_ids() -> set[str]:
    return {
        platform["platform_id"]
        for platform in manifest.PLATFORMS
        if "CHECKIN_CLAIM" in platform["capabilities"]
    }


def _rows(db, auth: AuthContext) -> list[dict]:
    capable = _checkin_platform_ids()
    placeholders = ",".join("?" for _ in capable)
    sql = (
        "SELECT a.id, a.platform_id, a.label, a.enabled, a.auth_status, a.owner_user_id, "
        "s.enabled AS schedule_enabled, s.local_time AS schedule_time, "
        "s.timezone AS schedule_timezone, s.fallback_time AS schedule_fallback, "
        "s.window_start AS schedule_window_start, s.window_end AS schedule_window_end "
        "FROM accounts a LEFT JOIN schedules s ON s.account_id=a.id "
        f"WHERE a.archived_at IS NULL AND a.platform_id IN ({placeholders})"
    )
    params: list = sorted(capable)
    if not auth.is_admin:
        # 普通用户只配置自己的账号；共享账号的排程由管理员统一管。
        sql += " AND a.owner_user_id=?"
        params.append(int(auth.user_id or 0))
    sql += " ORDER BY a.platform_id, a.label"
    with db.read() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [dict(r) for r in rows]


def _platform_names() -> dict[str, str]:
    return {p["platform_id"]: p["display_name"] for p in manifest.PLATFORMS}


@router.get("/config")
def get_config(request: Request, auth: AuthContext = Depends(require_session)):
    db = get_db(request)
    names = _platform_names()
    rows = _rows(db, auth)
    accounts = []
    tz = DEFAULT_TZ
    local_time = DEFAULT_TIME
    fallback = DEFAULT_FALLBACK
    window_start = DEFAULT_WINDOW_START
    window_end = DEFAULT_WINDOW_END
    picked = False
    for row in rows:
        selected = bool(row["schedule_enabled"])
        if selected and not picked:
            tz = row["schedule_timezone"] or DEFAULT_TZ
            local_time = row["schedule_time"] or DEFAULT_TIME
            picked = True
        reason = None
        if row["auth_status"] != "VALID":
            reason = "登录状态不是 VALID，签到会失败"
        elif not row["enabled"]:
            reason = "账号已停用，排程不会执行"
        next_run = None
        if selected and row["schedule_time"]:
            next_run = to_iso(
                next_schedule_run(
                    timezone_name=row["schedule_timezone"] or DEFAULT_TZ,
                    local_time=row["schedule_time"],
                    fallback_time=row["schedule_fallback"],
                    window_start=row["schedule_window_start"] or DEFAULT_WINDOW_START,
                    window_end=row["schedule_window_end"] or DEFAULT_WINDOW_END,
                    enabled=True,
                )
            )
        accounts.append(
            {
                "id": row["id"],
                "label": row["label"],
                "platform_id": row["platform_id"],
                "platform_name": names.get(row["platform_id"], row["platform_id"]),
                "account_enabled": bool(row["enabled"]),
                "auth_status": row["auth_status"],
                "selected": selected,
                "local_time": row["schedule_time"],
                "next_run_at": next_run,
                "note": reason,
            }
        )
    return {
        "timezone": tz,
        "local_time": local_time,
        "fallback_time": fallback,
        "window_start": window_start,
        "window_end": window_end,
        "account_ids": [a["id"] for a in accounts if a["selected"]],
        "accounts": accounts,
        "platforms": sorted(_checkin_platform_ids()),
    }


@router.put("/config")
def put_config(
    request: Request,
    body: CheckinConfigBody,
    auth: AuthContext = Depends(require_csrf),
):
    try:
        ZoneInfo(body.timezone)
    except Exception:  # noqa: BLE001
        raise validation_error("timezone 不是可解析的 IANA 时区")
    for field, value in (
        ("local_time", body.local_time),
        ("window_start", body.window_start),
        ("window_end", body.window_end),
    ):
        if not HHMM_RE.match(value):
            raise validation_error(f"{field} 必须为 HH:MM（24 小时制）")
    if body.fallback_time is not None and not HHMM_RE.match(body.fallback_time):
        raise validation_error("fallback_time 必须为 HH:MM（24 小时制）")
    if parse_hhmm(body.window_start) >= parse_hhmm(body.window_end):
        raise validation_error("window_start 必须早于 window_end，不支持跨日窗口")
    if body.fallback_time is not None and parse_hhmm(body.fallback_time) < parse_hhmm(body.local_time):
        raise validation_error("fallback_time 不得早于 local_time")

    db = get_db(request)
    wanted = {str(a).strip() for a in body.account_ids if str(a).strip()}
    rows = _rows(db, auth)
    known = {row["id"]: row for row in rows}
    unknown = sorted(wanted - set(known))
    if unknown:
        raise ApiError(
            "CHECKIN_NOT_SUPPORTED",
            "这些账号不支持自动签到（芝麻这类只做转发的通道没有签到接口）："
            + ", ".join(unknown[:5]),
            409,
        )

    with db.write() as conn:
        for account_id, row in known.items():
            repo.upsert_schedule(
                conn,
                account_id=account_id,
                timezone_name=body.timezone,
                local_time=body.local_time,
                fallback_time=body.fallback_time,
                window_start=body.window_start,
                window_end=body.window_end,
                enabled=account_id in wanted,
            )
        repo.audit(
            conn,
            "checkin.config.update",
            None,
            f"enabled={len(wanted)} time={body.local_time} tz={body.timezone}",
            actor=auth.username,
        )
    return get_config(request, auth)


__all__ = ["router"]
_ = ownership
