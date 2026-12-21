"""Daily summary endpoint (CONTRACT 5.7)."""
from __future__ import annotations

import json
from datetime import date as calendar_date, timedelta

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, Request

from ..core.clock import parse_date, today_in
from ..core.errors import validation_error
from ..db import repositories as repo
from ..services import summary as summary_service
from .serialize import job_out
from .deps import AuthContext, get_db, require_csrf, require_session

router = APIRouter(tags=["summary"])


@router.get("/summary")
def get_summary(
    request: Request,
    date: str | None = None,
    _auth: AuthContext = Depends(require_session),
):
    db = get_db(request)
    with db.read() as conn:
        timezone_name = str(repo.get_setting(conn, "app.timezone", "Asia/Shanghai"))
        if date is not None:
            try:
                parse_date(date)
            except ValueError:
                raise validation_error("date 必须为 YYYY-MM-DD")
            business_date = date
        else:
            business_date = today_in(timezone_name)
        return summary_service.build_summary(
            conn, business_date=business_date, timezone_name=timezone_name,
            owner_user_id=_auth.account_owner_id,
        )


def _handled(conn, auth, date):
    value = repo.get_setting(conn, f"overview.handled.{auth.user_id}", {})
    return value.get("items", []) if value.get("date") == date else []


class HandleReminder(BaseModel):
    date: str
    key: str | None = Field(..., min_length=1, max_length=256)


@router.post("/summary/handled")
def handle_reminder(request: Request, body: HandleReminder, auth: AuthContext = Depends(require_csrf)):
    with get_db(request).write() as conn:
        date = today_in(str(repo.get_setting(conn, "app.timezone", "Asia/Shanghai")))
        if body.date != date:
            raise validation_error("业务日期已变更，请刷新总览")
        items = _handled(conn, auth, date)
        if body.key is None:
            items = []
        elif body.key not in items:
            if len(items) >= 3000:
                raise validation_error("今日已处理提醒过多")
            items.append(body.key)
        repo.set_setting(conn, f"overview.handled.{auth.user_id}", {"date": date, "items": items})
        return {"handled": items}


@router.get("/summary/credits")
def credit_activity(request: Request, account_id: str | None = None,
                    auth: AuthContext = Depends(require_session)):
    """Last 30 business dates of live check-ins plus eight recent tasks in scope."""
    with get_db(request).read() as conn:
        zone = str(repo.get_setting(conn, "app.timezone", "Asia/Shanghai"))
        end = today_in(zone)
        start = (calendar_date.fromisoformat(end) - timedelta(days=29)).isoformat()
        scope = "FROM jobs j JOIN accounts a ON a.id=j.account_id WHERE a.archived_at IS NULL "
        args = []
        if not auth.is_admin:
            scope += "AND a.owner_user_id=? "
            args.append(auth.account_owner_id)
        if account_id:
            scope += "AND a.id=? "
            args.append(account_id)
        recent = conn.execute(
            "SELECT j.*, a.label AS account_label,a.platform_id " + scope +
            "ORDER BY j.created_at DESC,j.id DESC LIMIT 8", args
        ).fetchall()
        rows = conn.execute(
            "SELECT j.account_id,j.business_date,j.state,j.result_json " + scope +
            "AND j.operation='CHECKIN' AND j.mode='LIVE' AND j.state IN ('SUCCESS','ALREADY') "
            "AND j.business_date BETWEEN ? AND ? ORDER BY j.business_date DESC,j.created_at DESC",
            (*args, start, end),
        )
        checkins = {}
        for row in rows:
            key = (row["business_date"], row["account_id"])
            item = checkins.setdefault(key, {"date": key[0], "reward": None})
            # ALREADY often reports a zero reward, even after a confirmed payment.
            if row["state"] != "SUCCESS" or item["reward"] is not None:
                continue
            try:
                reward = json.loads(row["result_json"] or "{}")["reward"]
                item["reward"] = {"amount": str(reward["amount"]), "unit": reward["unit"]}
            except (TypeError, KeyError, ValueError):
                continue
        return {"handled": _handled(conn, auth, end), "recent": [job_out(dict(row)) for row in recent], "checkins": list(checkins.values())}
