"""Job endpoints (CONTRACT 5.5)."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..adapters.manifest import REAL_PLATFORM_IDS
from ..core.clock import business_date, now_ts, parse_date
from ..core.errors import ApiError, not_found, validation_error
from ..core.ids import new_job_id
from ..db import repositories as repo
from ..services import balances
from ..services.scheduler import wake_executor
from .deps import AuthContext, get_db, require_csrf, require_session
from .serialize import job_out, phase_out

router = APIRouter(prefix="/jobs", tags=["jobs"])

CACHE_SECONDS = 300


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_ids: list[str] = Field(min_length=1, max_length=100)
    mode: str | None = None


def _mode(body: JobRequest) -> str:
    mode = (body.mode or "").strip().upper()
    if mode != "LIVE":
        raise validation_error("模拟执行已移除，只支持真实执行")
    return mode


def _global_tz(conn) -> str:
    # One business date for the whole product (CONTRACT M21d G1).
    return str(repo.get_setting(conn, "app.timezone", "Asia/Shanghai"))


def _precheck(conn, account_id: str, owner_user_id: int | None) -> tuple[dict | None, str | None]:
    account = repo.get_account(conn, account_id)
    if account is None or (owner_user_id is not None and account["owner_user_id"] != owner_user_id):
        return None, "ACCOUNT_NOT_FOUND"
    if account["archived_at"] is not None:
        return None, "ACCOUNT_ARCHIVED"
    if not account["enabled"]:
        return None, "ACCOUNT_DISABLED"
    platform = repo.get_platform(conn, account["platform_id"])
    if platform is not None and platform["manual_only"]:
        return None, "MANUAL_ONLY"
    if account["platform_id"] not in REAL_PLATFORM_IDS:
        # M5: never queue a job that can only end as NEEDS_HUMAN. Reported in
        # ``skipped`` so the response shape {job_ids, skipped} stays stable.
        return None, "PLATFORM_NOT_INTEGRATED"
    return account, None


@router.post("/checkin", status_code=202)
def request_checkin(
    request: Request,
    body: JobRequest,
    _auth: AuthContext = Depends(require_csrf),
):
    mode = _mode(body)
    db = get_db(request)
    job_ids: list[str] = []
    skipped: list[dict] = []
    with db.write() as conn:
        for account_id in body.account_ids:
            account, code = _precheck(conn, account_id, _auth.account_owner_id)
            if code:
                skipped.append({"account_id": account_id, "code": code})
                continue
            assert account is not None
            tz = _global_tz(conn)
            date_str = business_date(now_ts(), tz)
            dedup = f"{account_id}|{date_str}|CHECKIN|{mode}"
            existing = repo.find_reusable_job(conn, dedup_key=dedup, operation="CHECKIN")
            if existing is not None:
                job_ids.append(existing["id"])
                continue
            job = repo.create_job(
                conn,
                job_id=new_job_id(),
                account_id=account_id,
                operation="CHECKIN",
                business_date=date_str,
                dedup_key=dedup,
                source="MANUAL",
                mode=mode,
                due_at=now_ts(),
                deadline_at=now_ts() + 120,
                trace_id=request.state.trace_id,
                credential_version=None,
            )
            repo.audit(conn, "job.create", job["id"], f"operation=CHECKIN account={account_id}", actor="admin")
            job_ids.append(job["id"])
    if job_ids:
        wake_executor()
    return JSONResponse(status_code=202, content={"job_ids": job_ids, "skipped": skipped})


@router.post("/balance", status_code=202)
def request_balance(
    request: Request,
    body: JobRequest,
    _auth: AuthContext = Depends(require_csrf),
):
    mode = _mode(body)
    db = get_db(request)
    job_ids: list[str] = []
    skipped: list[dict] = []
    cached: list[dict] = []
    with db.write() as conn:
        for account_id in body.account_ids:
            account, code = _precheck(conn, account_id, _auth.account_owner_id)
            if code:
                skipped.append({"account_id": account_id, "code": code})
                continue
            assert account is not None
            snapshot = repo.latest_snapshot(conn, account_id)
            latest_job = repo.latest_job_for_operation(conn, account_id, "BALANCE")
            fresh = (
                snapshot is not None
                and now_ts() - int(snapshot["observed_at"]) <= CACHE_SECONDS
                and not (
                    latest_job is not None
                    and latest_job["state"] in balances.FAILED_STATES
                    and int(latest_job["created_at"]) > int(snapshot["observed_at"])
                )
            )
            if fresh:
                cached.append(
                    {
                        "account_id": account_id,
                        "observed_at": _iso(snapshot["observed_at"]),
                    }
                )
                continue
            tz = _global_tz(conn)
            date_str = business_date(now_ts(), tz)
            dedup = f"{account_id}|{date_str}|BALANCE|{mode}"
            existing = repo.find_reusable_job(conn, dedup_key=dedup, operation="BALANCE")
            if existing is not None:
                job_ids.append(existing["id"])
                continue
            job = repo.create_job(
                conn,
                job_id=new_job_id(),
                account_id=account_id,
                operation="BALANCE",
                business_date=date_str,
                dedup_key=dedup,
                source="MANUAL",
                mode=mode,
                due_at=now_ts(),
                deadline_at=now_ts() + 120,
                trace_id=request.state.trace_id,
            )
            repo.audit(conn, "job.create", job["id"], f"operation=BALANCE account={account_id}", actor="admin")
            job_ids.append(job["id"])
    if job_ids:
        wake_executor()
    return JSONResponse(
        status_code=202,
        content={"job_ids": job_ids, "skipped": skipped, "cached": cached},
    )


def _iso(value: int) -> str:
    from ..core.clock import to_iso

    return to_iso(value) or ""


@router.get("")
def list_jobs(
    request: Request,
    date: str | None = None,
    platform_id: str | None = None,
    state: str | None = None,
    cursor: str | None = None,
    limit: int = 50,
    _auth: AuthContext = Depends(require_session),
):
    if limit < 1 or limit > 100:
        raise validation_error("limit 必须在 1–100 之间")
    if date is not None:
        try:
            parse_date(date)
        except ValueError:
            raise validation_error("date 必须为 YYYY-MM-DD")
    try:
        decoded = repo.decode_cursor(cursor)
    except ValueError:
        raise validation_error("cursor 不合法")
    db = get_db(request)
    with db.read() as conn:
        items, next_cursor = repo.list_jobs(
            conn, owner_user_id=_auth.account_owner_id, date=date, platform_id=platform_id, state=state, limit=limit, cursor=decoded
        )
        # total is the filtered row count, independent of cursor/limit, so the
        # page's "N items" and its pages always agree.
        total = repo.count_jobs(conn, owner_user_id=_auth.account_owner_id, date=date, platform_id=platform_id, state=state)
    return {
        "items": [job_out(row) for row in items],
        "next_cursor": repo.encode_cursor(*next_cursor) if next_cursor else None,
        "total": total,
    }


@router.get("/{job_id}")
def get_job(job_id: str, request: Request, _auth: AuthContext = Depends(require_session)):
    db = get_db(request)
    with db.read() as conn:
        job = repo.get_job(conn, job_id, owner_user_id=_auth.account_owner_id)
        if job is None:
            raise not_found("任务不存在")
        phases = repo.list_attempts(conn, job_id)
    return {"job": job_out(job), "phases": [phase_out(row) for row in phases]}


@router.post("/{job_id}/cancel")
def cancel_job(job_id: str, request: Request, _auth: AuthContext = Depends(require_csrf)):
    db = get_db(request)
    with db.write() as conn:
        job = repo.get_job(conn, job_id, owner_user_id=_auth.account_owner_id)
        if job is None:
            raise not_found("任务不存在")
        state, cancelled = repo.cancel_job(conn, job_id)
        if not cancelled:
            raise ApiError("JOB_ALREADY_SENT", "任务已开始或已发出写动作，不能取消", 409)
        repo.audit(conn, "job.cancel", job_id, "cancelled by admin", actor="admin")
    return {"id": job_id, "state": "CANCELLED"}
