"""ZM（芝麻）调用统计：口径照搬旧芝麻网关「网关监控」页。

覆盖：
* 8 个总览数字（累计账户 / 今日活跃 / 今日·本周·本月·总计的请求数与 Tokens）；
* 按手机号聚合的明细（次数、Tokens、成功率、最后调用）；
* 手机号筛选：完整号会被打成 `133****0630` 再匹配，打码号也能直接筛；
* 只统计 `channel='zhima'`，别的通道不串味。
"""
from __future__ import annotations

import datetime as dt

from tests.helpers import auth_headers

TZ = 8 * 3600


def _today0() -> int:
    local = dt.datetime.now() + dt.timedelta(seconds=TZ)
    start = dt.datetime(local.year, local.month, local.day)
    return int(start.timestamp()) - TZ


def _seed_usage(authed) -> dict:
    """造两条芝麻账号 + 若干调用流水，返回 account_id ↔ phone。"""
    from app.core.clock import now_ts
    from app.db import repositories as repo
    from app.services import users as users_service

    db = authed.app.state.db
    now = now_ts()
    with db.write() as conn:
        for acc_id, label in (
            ("acct-zm-a", "133****0630"),
            ("acct-zm-b", "188****1234"),
        ):
            conn.execute(
                "INSERT OR REPLACE INTO accounts(id, platform_id, label, auth_status, enabled, "
                "created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                (acc_id, "zhima_cn", label, "VALID", 1, now, now),
            )

    rows = [
        ("acct-zm-a", 200, 10, 20, now - 60),
        ("acct-zm-a", 500, 0, 0, now - 120),
        ("acct-zm-b", 200, 5, 5, now - 3600),
        # 昨天的一条：进总计、不进「今日」
        ("acct-zm-b", 200, 1, 1, now - 5 * 86400),
        # 别的通道：完全不进 ZM 统计
        ("workbuddy", 200, 99, 99, now - 10),
    ]
    for account_id, status, tin, tout, created in rows:
        users_service.log_usage(
            db,
            key=None,
            channel="workbuddy" if account_id == "workbuddy" else "zhima",
            account_id=account_id,
            model="auto",
            endpoint="openai",
            status=status,
            tokens_in=tin,
            tokens_out=tout,
            ms=100,
            created_at=created,
        )
    assert repo is not None
    return {"a": "acct-zm-a", "b": "acct-zm-b"}


def test_zm_stats_aggregates_by_phone(authed):
    _seed_usage(authed)
    headers = auth_headers(authed)
    body = authed.get("/api/v1/gateway/zm-stats", headers=headers).json()

    # 8 个总览数字
    assert body["accounts"] == 2
    assert body["today_requests"] == 3  # 今日 3 条芝麻调用（不含昨天那条、不含 workbuddy）
    assert body["today_tokens"] == 10 + 20 + 5 + 5
    assert body["total_requests"] == 4
    assert body["total_tokens"] == 30 + 10 + 2
    assert body["active_today"] == 2
    assert body["week_requests"] >= 3
    assert body["month_requests"] >= 3
    assert body["generated_at"]

    detail = body["detail"]
    assert [d["phone"] for d in detail] == ["133****0630", "188****1234"]
    first = detail[0]
    assert first["cnt"] == 2
    assert first["today_cnt"] == 2
    assert first["tokens"] == 30
    assert first["succ"] == 50.0  # 一条 200、一条 500
    assert first["last"] != "-"
    assert detail[1]["succ"] == 100.0


def test_zm_stats_filters_by_full_or_masked_phone(authed):
    _seed_usage(authed)
    headers = auth_headers(authed)

    full = authed.get("/api/v1/gateway/zm-stats?phone=13343140630", headers=headers).json()
    assert full["phone"] == "133****0630"
    assert [d["phone"] for d in full["detail"]] == ["133****0630"]
    assert full["total_requests"] == 2

    masked = authed.get("/api/v1/gateway/zm-stats?phone=188****1234", headers=headers).json()
    assert [d["phone"] for d in masked["detail"]] == ["188****1234"]

    nothing = authed.get("/api/v1/gateway/zm-stats?phone=19900000000", headers=headers).json()
    assert nothing["detail"] == []
    assert nothing["total_requests"] == 0


def test_zm_stats_uses_business_timezone_not_server_local(authed):
    """`generated_at`/`last` 必须是业务时区（+8）的墙上时间，与服务器本地时区无关。"""
    from app.services.zm_stats import zm_stats

    db = authed.app.state.db
    # 2026-12-18 01:52:19 +08 == 2026-12-17 17:52:19 UTC
    fixed_now = int(dt.datetime(2026, 12, 17, 17, 52, 19, tzinfo=dt.timezone.utc).timestamp())
    body = zm_stats(db, now=fixed_now)
    assert body["generated_at"] == "2026-12-18 01:52:19"


def test_zm_stats_is_admin_only(authed):
    """ZM 调用统计收进管理员：普通用户拿不到数据。"""
    from app.services import users as users_service

    db = authed.app.state.db
    users_service.create_user(db, "zm-plain", "plain-pass-1", "user")

    authed.post("/api/v1/auth/logout")
    login = authed.post(
        "/api/v1/auth/login", json={"username": "zm-plain", "password": "plain-pass-1"}
    )
    assert login.status_code == 200, login.text
    csrf = authed.get("/api/v1/auth/session").json()["csrf_token"]

    response = authed.get("/api/v1/gateway/zm-stats", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


def test_zm_stats_service_masks_phone_like_old_gateway():
    from app.services.zm_stats import mask_phone

    assert mask_phone("13343140630") == "133****0630"
    assert mask_phone("") == "local"
    assert mask_phone("1234") == "1234"
