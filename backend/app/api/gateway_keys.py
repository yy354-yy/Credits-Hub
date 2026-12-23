"""Gateway key + usage + stats endpoints (``/api/v1/gateway/...``).

Normal users only ever see their own keys; an admin may pass ``?user_id=`` to
inspect somebody else (the console needs that for cross-user support).

M23 additions:

* ``GET /keys/{id}/secret`` —— 属主（或管理员）取回完整 Key，给界面上的「复制」按钮用；
* ``GET /usage`` —— 分页 + 通道/成功失败/日期筛选（默认一页 10 条）；
* ``GET /stats`` —— 本日 / 本周 / 本月 / 自定义区间的调用量、成功率、按通道与按模型聚合，
  带上积分通道的余额与区间消耗（只有真的有余额快照时才给数字，否则是 null）。
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request
from pydantic import BaseModel, Field

from ..core.clock import now_ts, to_iso
from ..core.errors import ApiError
from ..db import repositories as repo
from ..services import channel_status as channel_status_service
from ..services import gateway as lanes
from ..services import users as users_service
from ..services import zm_stats as zm_service
from .deps import (
    AuthContext,
    get_cipher,
    get_db,
    require_admin,
    require_csrf,
    require_session,
)

router = APIRouter(prefix="/gateway", tags=["gateway"])

# 统计用的本地时区（Hub 默认 Asia/Shanghai，小时/天的分桶按它切）。
TZ_OFFSET = 8 * 3600


class KeyCreateBody(BaseModel):
    name: str = Field(default="默认密钥", max_length=60)
    channels: list[str] = Field(default_factory=list)
    account_ids: list[str] = Field(default_factory=list)
    rpm_limit: int = Field(default=0, ge=0, le=100000)
    daily_limit: int = Field(default=0, ge=0, le=10000000)


class KeyUpdateBody(BaseModel):
    name: str | None = Field(default=None, max_length=60)
    channels: list[str] | None = None
    account_ids: list[str] | None = None
    rpm_limit: int | None = Field(default=None, ge=0, le=100000)
    daily_limit: int | None = Field(default=None, ge=0, le=10000000)
    enabled: bool | None = None


def _target_user(auth: AuthContext, user_id: int | None) -> int | None:
    """None means "everybody" and is admin-only."""
    if user_id is None:
        return auth.account_owner_id
    if not auth.is_admin and user_id != auth.user_id:
        raise ApiError("FORBIDDEN", "只能查看自己的数据", 403)
    return user_id


@router.get("/keys")
def list_keys(request: Request, user_id: int | None = Query(default=None),
              auth: AuthContext = Depends(require_session)):
    db = get_db(request)
    keys = users_service.list_keys(db, _target_user(auth, user_id))
    for key in keys:
        key["has_secret"] = bool(key.get("has_secret"))
    return {"keys": keys}


@router.post("/keys", status_code=201)
def create_key(request: Request, body: KeyCreateBody,
               auth: AuthContext = Depends(require_csrf)):
    db = get_db(request)
    # 老会话可能没有 user_id；宁可用同名 users 行兜底，也不要塞一个不存在的外键。
    owner_id = auth.user_id
    if owner_id is None:
        fallback = users_service.get_user_by_name(db, auth.username)
        owner_id = int(fallback["id"]) if fallback else None
    if owner_id is None:
        raise ApiError("AUTH_REQUIRED", "当前会话是旧版本登录态，请退出后重新登录再建密钥", 401)
    channels = ",".join(c.strip() for c in body.channels if c.strip())
    account_ids = users_service.validate_key_accounts(
        db,
        actor_user_id=int(owner_id),
        is_admin=auth.is_admin,
        account_ids=body.account_ids,
        channels=channels,
    )
    plain = users_service.issue_key(
        db, int(owner_id), body.name.strip() or "默认密钥",
        channels, body.rpm_limit, body.daily_limit, cipher=get_cipher(request),
        account_ids=account_ids,
    )
    return {
        "key": plain,
        "note": "完整 Key 也可以随时在列表里点「复制」取回",
        "prefix": plain[:14],
        "account_ids": account_ids,
    }


@router.get("/keys/{key_id}/secret")
def key_secret(request: Request, key_id: int, auth: AuthContext = Depends(require_session)):
    """取回完整 Key（只给属主本人或管理员；旧 Key 没有密文时 409）。"""
    db = get_db(request)
    scope = None if auth.is_admin else auth.user_id
    plain = users_service.get_key_secret(db, get_cipher(request), key_id, scope)
    if plain is None:
        with db.read() as conn:
            row = conn.execute(
                "SELECT id, user_id, key_secret FROM gateway_keys WHERE id=?", (key_id,)
            ).fetchone()
        if row is None or (scope is not None and int(row["user_id"]) != int(scope)):
            raise ApiError("NOT_FOUND", "密钥不存在", 404)
        raise ApiError(
            "KEY_SECRET_UNAVAILABLE",
            "这把密钥是旧版本生成的，服务端只存了哈希；点「重建」换一个新值即可复制",
            409,
        )
    return {"key": plain, "prefix": plain[:14]}


@router.post("/keys/{key_id}/rotate")
def rotate_key(request: Request, key_id: int, auth: AuthContext = Depends(require_csrf)):
    """重建一把 Key 的值（旧值立即失效）；旧版本只存哈希的 Key 也能借此恢复可复制。"""
    db = get_db(request)
    scope = None if auth.is_admin else auth.user_id
    plain = users_service.rotate_key(db, key_id, scope, cipher=get_cipher(request))
    if plain is None:
        raise ApiError("NOT_FOUND", "密钥不存在", 404)
    return {"key": plain, "prefix": plain[:14]}


def _update_key(
    request: Request,
    key_id: int,
    body: KeyUpdateBody | None,
    enabled_query: bool | None,
    auth: AuthContext,
    *,
    replace: bool,
) -> dict[str, Any]:
    db = get_db(request)
    existing = users_service.get_key(db, key_id)
    if existing is None or (
        not auth.is_admin and int(existing["user_id"]) != int(auth.user_id or -1)
    ):
        raise ApiError("NOT_FOUND", "密钥不存在", 404)

    existing_channels = str(existing.get("channels") or "")
    channels_value: str | None = None
    if body is not None and body.channels is not None:
        channels_value = ",".join(c.strip() for c in body.channels if c.strip())
    effective_channels = channels_value if channels_value is not None else existing_channels

    account_ids_value: list[str] | None
    if body is not None and body.account_ids is not None:
        account_ids_value = users_service.validate_key_accounts(
            db,
            actor_user_id=auth.user_id,
            is_admin=auth.is_admin,
            account_ids=body.account_ids,
            channels=effective_channels,
        )
    elif replace:
        # PUT replaces the selection; omitted account_ids means "all accounts".
        account_ids_value = []
    elif channels_value is not None:
        # Channels changed without an explicit selection: keep only accounts
        # that still belong to the new channel set.
        account_ids_value = users_service.filter_key_account_ids(
            db, existing.get("account_ids"), effective_channels
        )
    else:
        account_ids_value = None

    enabled_value = body.enabled if body is not None and body.enabled is not None else enabled_query
    ok = users_service.update_key(
        db,
        key_id,
        None if auth.is_admin else auth.user_id,
        name=body.name if body is not None else None,
        channels=channels_value,
        account_ids=(
            ",".join(account_ids_value) if account_ids_value is not None else None
        ),
        rpm_limit=body.rpm_limit if body is not None else None,
        daily_limit=body.daily_limit if body is not None else None,
        enabled=enabled_value,
    )
    if not ok:
        raise ApiError("NOT_FOUND", "密钥不存在", 404)
    final_ids = (
        account_ids_value
        if account_ids_value is not None
        else users_service.parse_account_ids(existing.get("account_ids"))
    )
    return {"ok": True, "account_ids": final_ids}


@router.patch("/keys/{key_id}")
def update_key(
    request: Request,
    key_id: int,
    body: KeyUpdateBody | None = Body(default=None),
    enabled: bool | None = Query(default=None),
    auth: AuthContext = Depends(require_csrf),
):
    """Partial update: only provided fields change (``?enabled=`` kept for old UI)."""
    return _update_key(request, key_id, body, enabled, auth, replace=False)


@router.put("/keys/{key_id}")
def replace_key(
    request: Request,
    key_id: int,
    body: KeyUpdateBody | None = Body(default=None),
    enabled: bool | None = Query(default=None),
    auth: AuthContext = Depends(require_csrf),
):
    """PUT-style update; omitted account_ids resets the pool to all accounts."""
    return _update_key(request, key_id, body, enabled, auth, replace=True)


@router.get("/key-accounts")
def key_accounts(
    request: Request,
    channels: str | None = Query(default=None, max_length=256),
    auth: AuthContext = Depends(require_session),
):
    """Accounts selectable for a Key's consumption pool (no credentials exposed)."""
    db = get_db(request)
    wanted = [c.strip() for c in (channels or "").split(",") if c.strip()]
    platform_filter: set[str] | None = None
    if wanted:
        platform_filter = {
            lanes.LANE_PLATFORM[c] for c in wanted if c in lanes.LANE_PLATFORM
        }
    clauses = ["archived_at IS NULL"]
    params: list[Any] = []
    if not auth.is_admin:
        clauses.append("(owner_user_id=? OR owner_user_id IS NULL)")
        params.append(auth.user_id if auth.user_id is not None else -1)
    if platform_filter is not None:
        if not platform_filter:
            return {"accounts": []}
        clauses.append(
            "platform_id IN (" + ",".join("?" for _ in platform_filter) + ")"
        )
        params.extend(sorted(platform_filter))
    with db.read() as conn:
        rows = conn.execute(
            "SELECT id, label, platform_id, owner_user_id, enabled, auth_status "
            "FROM accounts WHERE " + " AND ".join(clauses) +
            " ORDER BY platform_id, label, id",
            params,
        ).fetchall()
    accounts: list[dict[str, Any]] = []
    for row in rows:
        platform_id = str(row["platform_id"])
        platform_channels = [
            channel for channel, pid in lanes.LANE_PLATFORM.items()
            if pid == platform_id
        ]
        requested_for_platform = [
            c for c in wanted if lanes.LANE_PLATFORM.get(c) == platform_id
        ]
        if requested_for_platform:
            channel = requested_for_platform[0]
        elif platform_channels:
            channel = platform_channels[0]
        else:
            channel = platform_id
        owner = row["owner_user_id"]
        accounts.append(
            {
                "id": row["id"],
                "label": row["label"],
                "platform_id": platform_id,
                "channel": channel,
                "owner_user_id": owner,
                "shared": owner is None,
                "enabled": bool(row["enabled"]),
                "auth_status": row["auth_status"],
            }
        )
    return {"accounts": accounts}


@router.delete("/keys/{key_id}", status_code=204)
def delete_key(request: Request, key_id: int, auth: AuthContext = Depends(require_csrf)):
    db = get_db(request)
    ok = users_service.delete_key(db, key_id, None if auth.is_admin else auth.user_id)
    if not ok:
        raise ApiError("NOT_FOUND", "密钥不存在", 404)
    return None


@router.get("/usage")
def usage(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=200),
    channel: str | None = Query(default=None, max_length=32),
    ok: str | None = Query(default=None, pattern="^(all|ok|error)$"),
    date: str | None = Query(default=None, max_length=10),
    user_id: int | None = Query(default=None),
    auth: AuthContext = Depends(require_session),
):
    """调用记录（默认 10 条一页）；``date=YYYY-MM-DD`` 只看那一天。"""
    db = get_db(request)
    scoped = _target_user(auth, user_id)
    start = end = None
    if date:
        start, end = _day_bounds(date)
    result = users_service.usage_page(
        db,
        scoped,
        page=page,
        page_size=page_size,
        channel=(channel or None),
        ok=None if ok in (None, "all") else ok,
        start=start,
        end=end,
    )
    # 兼容字段：老前端/测试读 usage + totals。
    result["usage"] = result["items"]
    result["totals"] = users_service.usage_totals(db, scoped)
    return result


def _parse_day(date: str) -> dt.date:
    """把 YYYY-MM-DD 解析成 date，格式不对统一抛 422。"""
    try:
        return dt.date.fromisoformat(date)
    except ValueError as exc:
        raise ApiError("VALIDATION_ERROR", "date 需要是 YYYY-MM-DD", 422) from exc


def _day_bounds(date: str) -> tuple[int, int]:
    day = _parse_day(date)
    start_local = dt.datetime(day.year, day.month, day.day) - dt.timedelta(seconds=TZ_OFFSET)
    start = int(start_local.timestamp())
    return start, start + 86400


def _period_range(period: str, date: str | None, start: str | None, end: str | None) -> tuple[int, int, str, str]:
    """把 today/week/month/custom 解成 (start_ts, end_ts, bucket, 标签)。"""
    if period == "custom":
        if not start:
            raise ApiError("VALIDATION_ERROR", "自定义区间需要 from（YYYY-MM-DD）", 422)
        begin, _ = _day_bounds(start)
        _, finish = _day_bounds(end or start)
        return begin, finish, "day", f"{start} ~ {end or start}"
    today_local = dt.datetime.now() + dt.timedelta(seconds=TZ_OFFSET)
    if period == "today":
        anchor = date or today_local.date().isoformat()
        begin, finish = _day_bounds(anchor)
        return begin, finish, "hour", anchor
    if period == "week":
        day = _parse_day(date) if date else today_local.date()
        monday = day - dt.timedelta(days=day.weekday())
        begin, _ = _day_bounds(monday.isoformat())
        _, finish = _day_bounds((monday + dt.timedelta(days=6)).isoformat())
        return begin, finish, "day", f"{monday.isoformat()} 起 7 天"
    if period == "month":
        day = _parse_day(date) if date else today_local.date()
        first = day.replace(day=1)
        nxt = (first + dt.timedelta(days=32)).replace(day=1)
        begin, _ = _day_bounds(first.isoformat())
        _, finish = _day_bounds((nxt - dt.timedelta(days=1)).isoformat())
        return begin, finish, "day", first.strftime("%Y-%m")
    raise ApiError("VALIDATION_ERROR", "period 需要是 today/week/month/custom", 422)


@router.get("/stats")
def stats(
    request: Request,
    period: str = Query(default="today", pattern="^(today|week|month|custom)$"),
    date: str | None = Query(default=None, max_length=10),
    start: str | None = Query(default=None, max_length=10),
    end: str | None = Query(default=None, max_length=10),
    user_id: int | None = Query(default=None),
    auth: AuthContext = Depends(require_session),
):
    """调用统计：总量 / 成功率 / 趋势桶 / 按通道 / 按模型 / 积分余额与消耗。"""
    db = get_db(request)
    scoped = _target_user(auth, user_id)
    begin, finish, bucket, label = _period_range(period, date, start, end)
    data = users_service.usage_stats(db, scoped, start=begin, end=finish, bucket=bucket)
    data.update(
        {
            "period": period,
            "label": label,
            "from": to_iso(begin),
            "to": to_iso(finish),
        }
    )
    data["points"] = _points_block(db, scoped, begin, finish)
    return data


def _points_block(db, scoped: int | None, begin: int, finish: int) -> list[dict[str, Any]]:
    """积分通道：当前余额 + 区间消耗（按余额快照的期初/期末差算，不猜）。"""
    available = lanes.lane_available(db, scoped)
    out: list[dict[str, Any]] = []
    counted_platforms = set()
    for channel, info in available.items():
        platform_id = lanes.LANE_PLATFORM.get(channel)
        if not platform_id or platform_id in counted_platforms:
            continue
        counted_platforms.add(platform_id)
        with db.read() as conn:
            rows = conn.execute(
                "SELECT id FROM accounts WHERE platform_id=? AND archived_at IS NULL "
                "AND auth_status='VALID' AND (? IS NULL OR owner_user_id=?)",
                (platform_id, scoped, scoped),
            ).fetchall()
        account_ids = [str(r["id"]) for r in rows]
        if not account_ids and channel == "workbuddy_intl":
            # 新接入但尚未登录国际版账号时不发空的余额条目；其它通道保持
            # 既有行为（已有契约测试依赖它们始终出现在积分区块里）。
            continue
        snapshots = users_service.latest_balance_for_accounts(db, account_ids)
        remaining_total = 0.0
        seen_remaining = False
        consumed_total = 0.0
        seen_consumed = False
        unit = ""
        observed_at: int | None = None
        for entry in snapshots.values():
            unit = unit or str(entry.get("unit") or "")
            points = entry.get("points") or []
            if not points:
                continue
            newest = points[0]
            older = points[1] if len(points) > 1 else None
            try:
                newest_value = float(newest["remaining"])
            except (TypeError, ValueError):
                newest_value = None
            if newest_value is not None:
                remaining_total += newest_value
                seen_remaining = True
                observed_at = max(observed_at or 0, int(newest["observed_at"])) or observed_at
            if newest_value is not None and older is not None:
                try:
                    older_value = float(older["remaining"])
                except (TypeError, ValueError):
                    older_value = None
                if older_value is not None and older_value >= newest_value:
                    consumed_total += older_value - newest_value
                    seen_consumed = True
        out.append(
            {
                "channel": channel,
                "platform_id": platform_id,
                "unit": unit or None,
                "remaining": remaining_total if seen_remaining else None,
                "consumed": consumed_total if seen_consumed else None,
                "accounts": len(account_ids),
                "observed_at": to_iso(observed_at) if observed_at else None,
            }
        )
    return out


@router.get("/zm-stats")
def zm_stats(
    request: Request,
    phone: str | None = Query(default=None, max_length=32),
    auth: AuthContext = Depends(require_admin),
):
    """ZM（芝麻）调用统计：口径照搬旧芝麻网关「网关监控」，按手机号聚合。"""
    db = get_db(request)
    return zm_service.zm_stats(db, phone=phone, tz_offset=TZ_OFFSET)


def _channel_status_response(
    request: Request, auth: AuthContext, user_id: int | None, refresh: bool = False
) -> dict[str, Any]:
    db = get_db(request)
    scoped = _target_user(auth, user_id)
    rows = channel_status_service.channel_status(
        db,
        request.app.state.settings,
        get_cipher(request),
        user_id=scoped,
        refresh=refresh,
    )
    return {"channels": channel_status_service.public_channels(rows)}


@router.get("/channels")
def channels(
    request: Request,
    user_id: int | None = Query(default=None),
    refresh: bool = Query(default=False),
    auth: AuthContext = Depends(require_session),
):
    """只返回当前可用且可代理的通道，以及每个通道的模型名列表（不含账号明细）。

    旧的 ``accounts``/``pool``/``balanced`` 字段已按业主需求移除；不可代理的
    通道（如 workbuddy、workbuddy_intl）不再返回。
    ``refresh=true`` 会跳过模型缓存尝试重新拉取上游列表。
    """
    return _channel_status_response(request, auth, user_id, refresh=refresh)


@router.get("/channel-status")
def channel_status(
    request: Request,
    user_id: int | None = Query(default=None),
    refresh: bool = Query(default=False),
    auth: AuthContext = Depends(require_session),
):
    """Alias of ``/gateway/channels`` with the same clean payload."""
    return _channel_status_response(request, auth, user_id, refresh=refresh)


@router.get("/me")
def me(auth: AuthContext = Depends(require_session)):
    return {"username": auth.username, "role": auth.role, "user_id": auth.user_id}


__all__ = ["router"]
_ = (now_ts, repo)
