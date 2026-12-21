"""ZM（芝麻）调用统计：把旧芝麻网关「网关监控」页的口径原样搬过来。

旧页面的口径（`zhima_gateway.py` 的 `/api/admin/stats` + `renderRank`/`renderDetail`）：

* 8 个总览数字：累计账户、今日活跃、今日请求、今日 Tokens、本周请求、本月请求、
  总调用量、总 Tokens；
* 「账户调用排行（今日）」：按调用次数降序，带横条，一页 10 条；
* 「账户调用明细」：手机号 / 请求次数 / Token 用量 / 成功率，一页 10 条；
* 手机号筛选：可以填完整号，也可以填打码号（`133****0630`），留空看全部。

数据源换成 Hub 自己的 `gateway_usage`（只取 `channel='zhima'`）与 `accounts`
（`label` 就是手机号，注册时已按旧规则打码），所以不需要旧库。
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from ..db.connection import Database

DEFAULT_TZ_OFFSET = 8 * 3600
ZM_CHANNEL = "zhima"
ZM_PLATFORM = "zhima_cn"


def mask_phone(phone: str) -> str:
    """与旧网关完全一致的打码规则：>=8 位留前 3 后 4，其余原样。"""
    p = (phone or "").strip()
    if len(p) >= 8:
        return p[:3] + "****" + p[-4:]
    return p or "local"


def _digits(value: str | None) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


def _phone_match_clause(phone: str | None) -> tuple[str, tuple]:
    """把用户输入（完整号 / 打码号 / 片段）变成对 `accounts.label` 的过滤条件。"""
    raw = (phone or "").strip()
    if not raw:
        return "", ()
    if "*" in raw:
        # 已经是打码号：直接按 label 精确匹配（也容忍用户打了不同数量的星号）
        pattern = "%".join(part for part in raw.split("*") if part) if raw.strip("*") else ""
        if not pattern:
            return "", ()
        return " AND a.label LIKE ?", (f"%{pattern}%",)
    digits = _digits(raw)
    if not digits:
        return "", ()
    masked = mask_phone(digits)
    # 完整号按打码后的形态匹配；再兜一层 LIKE，短号/片段也能筛到
    return " AND (a.label = ? OR a.label LIKE ?)", (masked, f"%{masked}%")


def _local_dt(ts: int, tz_offset: int) -> dt.datetime:
    """把 UTC 时间戳换算成「业务时区」的墙上时间（不依赖服务器本地时区）。"""
    return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc) + dt.timedelta(seconds=tz_offset)


def _day_start(ts: int, tz_offset: int) -> int:
    local = ts + tz_offset
    return local - (local % 86400) - tz_offset


def zm_stats(
    db: Database,
    *,
    phone: str | None = None,
    tz_offset: int = DEFAULT_TZ_OFFSET,
    now: int | None = None,
) -> dict[str, Any]:
    now = int(now if now is not None else dt.datetime.now().timestamp())
    today0 = _day_start(now, tz_offset)
    local_now = _local_dt(now, tz_offset)
    week0 = today0 - local_now.weekday() * 86400
    month0 = today0 - (local_now.day - 1) * 86400
    where, params = _phone_match_clause(phone)

    with db.read() as conn:
        accounts = conn.execute(
            "SELECT COUNT(*) FROM accounts a "
            "WHERE a.platform_id=? AND a.archived_at IS NULL" + where,
            (ZM_PLATFORM, *params),
        ).fetchone()[0]

        def totals(since: int | None) -> tuple[int, int, int]:
            sql = (
                "SELECT COUNT(*) AS calls, COALESCE(SUM(u.tokens_in+u.tokens_out),0) AS tokens, "
                "COUNT(DISTINCT u.account_id) AS accounts "
                "FROM gateway_usage u LEFT JOIN accounts a ON a.id=u.account_id "
                "WHERE u.channel=?" + where
            )
            args: list[Any] = [ZM_CHANNEL, *params]
            if since is not None:
                sql += " AND u.created_at>=?"
                args.append(since)
            row = conn.execute(sql, args).fetchone()
            return int(row["calls"] or 0), int(row["tokens"] or 0), int(row["accounts"] or 0)

        today_calls, today_tokens, active_today = totals(today0)
        week_calls, week_tokens, _ = totals(week0)
        month_calls, month_tokens, _ = totals(month0)
        all_calls, all_tokens, _ = totals(None)

        rows = conn.execute(
            "SELECT u.account_id AS account_id, a.label AS label, "
            "COUNT(*) AS calls, "
            "COALESCE(SUM(u.tokens_in+u.tokens_out),0) AS tokens, "
            "COALESCE(SUM(CASE WHEN u.status BETWEEN 200 AND 299 THEN 1 ELSE 0 END),0) AS ok, "
            "MAX(u.created_at) AS last_ts, "
            "COALESCE(SUM(CASE WHEN u.created_at>=? THEN 1 ELSE 0 END),0) AS today_calls "
            "FROM gateway_usage u LEFT JOIN accounts a ON a.id=u.account_id "
            "WHERE u.channel=?" + where +
            " GROUP BY u.account_id ORDER BY calls DESC, last_ts DESC",
            (today0, ZM_CHANNEL, *params),
        ).fetchall()

    detail: list[dict[str, Any]] = []
    for row in rows:
        calls = int(row["calls"] or 0)
        ok = int(row["ok"] or 0)
        last_ts = row["last_ts"]
        detail.append(
            {
                "account_id": row["account_id"],
                "phone": row["label"] or "(未知账号)",
                "alias": None,
                "cnt": calls,
                "today_cnt": int(row["today_calls"] or 0),
                "tokens": int(row["tokens"] or 0),
                "succ": round(100.0 * ok / calls, 1) if calls else 0.0,
                "last": (
                    _local_dt(int(last_ts), tz_offset).strftime("%m-%d %H:%M")
                    if last_ts
                    else "-"
                ),
                "last_at": int(last_ts) if last_ts else None,
            }
        )

    return {
        "phone": mask_phone(_digits(phone)) if _digits(phone or "") else (phone or None),
        "accounts": int(accounts or 0),
        "active_today": active_today,
        "today_requests": today_calls,
        "today_tokens": today_tokens,
        "week_requests": week_calls,
        "week_tokens": week_tokens,
        "month_requests": month_calls,
        "month_tokens": month_tokens,
        "total_requests": all_calls,
        "total_tokens": all_tokens,
        "detail": detail,
        "generated_at": _local_dt(now, tz_offset).strftime("%Y-%m-%d %H:%M:%S"),
    }


__all__ = ["DEFAULT_TZ_OFFSET", "ZM_CHANNEL", "ZM_PLATFORM", "mask_phone", "zm_stats"]
