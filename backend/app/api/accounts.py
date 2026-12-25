"""Account, authorization and schedule endpoints (CONTRACT 5.3 / 5.4)."""
from __future__ import annotations

import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..core.clock import business_date, from_iso, now_ts, parse_hhmm, to_iso
from ..core.errors import ApiError, forbidden, not_found, validation_error
from ..core.ids import new_account_id, new_job_id
from ..adapters import workbuddy_real
from ..db import repositories as repo
from ..services import cli_auth, credentials, keepalive, login_sessions
from ..services.scheduler import wake_executor
from .deps import (
    AuthContext,
    get_cipher,
    get_db,
    get_settings,
    require_csrf,
    require_session,
)
from .serialize import account_out, schedule_out

router = APIRouter(prefix="/accounts", tags=["accounts"])
# OAuth callback is frozen at the top level (/api/v1/authorization/callback),
# not under /accounts. v1 deliberately does not implement it.
authorization_router = APIRouter(tags=["authorization"])

HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DEFAULT_SCHEDULE = {
    "timezone": "Asia/Shanghai",
    "local_time": "10:20",
    "fallback_time": "13:40",
    "window_start": "08:00",
    "window_end": "23:00",
    "enabled": False,
}


class AccountCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform_id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=40)


class AccountPatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str | None = Field(default=None, min_length=1, max_length=40)
    enabled: bool | None = None
    live_enabled: bool | None = None


class AuthorizationSessionBody(BaseModel):
    """Browser login snapshot (M10). Field names follow CONTRACT v2 draft."""

    model_config = ConfigDict(extra="forbid")
    session: dict
    source: str = Field(default=credentials.BROWSER_SOURCE, max_length=32)
    expires_hint: str | None = None


class ScheduleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    timezone: str
    local_time: str
    fallback_time: str | None = None
    window_start: str
    window_end: str
    enabled: bool


def _caps(platform: dict | None) -> list[str]:
    if not platform:
        return []
    from ..adapters.manifest import REAL_PLATFORM_IDS

    if platform["id"] not in REAL_PLATFORM_IDS:
        return []
    try:
        return list(json.loads(platform["capability_json"]))
    except (TypeError, ValueError):
        return []


def _account_or_404(conn, account_id: str, auth: "AuthContext | None" = None) -> dict:
    account = repo.get_account(conn, account_id)
    if account is None or account["archived_at"] is not None:
        raise not_found("账号不存在")
    if auth is not None and not auth.is_admin:
        owner = account.get("owner_user_id")
        # Shared accounts (owner NULL) belong to the admin plane.
        if owner is None or int(owner) != int(auth.user_id or -1):
            raise forbidden("无权操作该账号")
    return account


def _account_payload(conn, account: dict) -> dict:
    platform = repo.get_platform(conn, account["platform_id"])
    return account_out(
        account,
        capabilities=_caps(platform),
        last_checked_at=repo.latest_checkin_completed_at(conn, account["id"]),
    )


def _create_validate_job(
    conn, account: dict, trace_id: str, *, mode: str = "LIVE"
) -> str:
    tz = "Asia/Shanghai"
    schedule = repo.get_schedule(conn, account["id"])
    if schedule:
        tz = schedule["timezone"]
    date_str = business_date(now_ts(), tz)
    dedup = f"{account['id']}|{date_str}|VALIDATE|{mode}"
    existing = repo.find_reusable_job(conn, dedup_key=dedup, operation="VALIDATE")
    if existing is not None:
        return existing["id"]
    job = repo.create_job(
        conn,
        job_id=new_job_id(),
        account_id=account["id"],
        operation="VALIDATE",
        business_date=date_str,
        dedup_key=dedup,
        source="MANUAL",
        mode=mode,
        due_at=now_ts(),
        deadline_at=now_ts() + 120,
        trace_id=trace_id,
    )
    wake_executor()
    return job["id"]


def _scope_filter(auth: AuthContext, scope: str) -> tuple[int | None, bool]:
    # scope=mine -> 只看自己的; all -> admin 看全部(含共享池); auto -> admin=all, 普通用户=mine
    if scope == "all" and auth.is_admin:
        return None, False
    if scope == "mine" or not auth.is_admin:
        return int(auth.user_id or -1), False
    return None, False


def _group_by_platform(conn, payloads: list[dict], *, include_empty: bool = False) -> list[dict]:
    """Group serialized accounts by provider (stable manifest order).

    Canonical group fields are ``platform_id, display_name, count, items``;
    legacy ``account_count/accounts`` (and region/unit/forwardable) remain as
    compatibility fields. Accounts inside ``items`` keep the flat
    ``account_out`` shape.
    """
    by_platform: dict[str, list[dict]] = {}
    for account in payloads:
        by_platform.setdefault(account["platform_id"], []).append(account)
    groups: list[dict] = []
    known: set[str] = set()
    for row in repo.list_platforms(conn):
        platform_id = row["id"]
        known.add(platform_id)
        accounts = by_platform.get(platform_id, [])
        if not accounts and not include_empty:
            continue
        groups.append(
            {
                "platform_id": platform_id,
                "display_name": row["display_name"],
                "region": row["region"],
                "unit": row["unit"],
                "forwardable": bool(row.get("forwardable")),
                "account_count": len(accounts),
                "accounts": accounts,
                "count": len(accounts),
                "items": accounts,
            }
        )
    # Defensive: an account whose platform row disappeared still gets a group.
    for platform_id, accounts in by_platform.items():
        if platform_id in known:
            continue
        groups.append(
            {
                "platform_id": platform_id,
                "display_name": platform_id,
                "region": "",
                "unit": "",
                "forwardable": False,
                "account_count": len(accounts),
                "accounts": accounts,
                "count": len(accounts),
                "items": accounts,
            }
        )
    return groups


@router.get("")
def list_accounts(
    request: Request,
    platform: str | None = None,
    status: str | None = None,
    cursor: str | None = None,
    limit: int = 50,
    scope: str = "auto",
    group_by: str | None = None,
    _auth: AuthContext = Depends(require_session),
):
    if limit < 1 or limit > 100:
        raise validation_error("limit 必须在 1–100 之间")
    if group_by is not None and group_by != "platform":
        raise validation_error("group_by 只支持 platform")
    try:
        decoded = repo.decode_cursor(cursor)
    except ValueError:
        raise validation_error("cursor 不合法")
    db = get_db(request)
    owner_filter, include_shared = _scope_filter(_auth, scope)
    with db.read() as conn:
        items, next_cursor = repo.list_accounts(
            conn, platform_id=platform, status=status, limit=limit, cursor=decoded,
            owner_user_id=owner_filter, include_shared=include_shared,
        )
        payloads = [_account_payload(conn, item) for item in items]
        response = {
            "items": payloads,
            "next_cursor": repo.encode_cursor(*next_cursor) if next_cursor else None,
        }
        if group_by == "platform":
            # Kept alongside items/next_cursor so existing callers keep working.
            response["groups"] = _group_by_platform(conn, payloads)
    return response


@router.get("/grouped")
def grouped_accounts(
    request: Request,
    platform: str | None = None,
    status: str | None = None,
    scope: str = "auto",
    include_empty: bool = False,
    _auth: AuthContext = Depends(require_session),
):
    """账号按供应商分组（账号管理页）；不破坏原有 /accounts 扁平列表。"""
    db = get_db(request)
    owner_filter, include_shared = _scope_filter(_auth, scope)
    with db.read() as conn:
        all_items: list[dict] = []
        cursor = None
        while True:
            items, cursor = repo.list_accounts(
                conn,
                platform_id=platform,
                status=status,
                limit=200,
                cursor=cursor,
                owner_user_id=owner_filter,
                include_shared=include_shared,
            )
            all_items.extend(items)
            if cursor is None:
                break
        payloads = [_account_payload(conn, item) for item in all_items]
        groups = _group_by_platform(conn, payloads, include_empty=include_empty)
    return {
        "groups": groups,
        "items": payloads,
        "total": len(payloads),
    }


@router.post("", status_code=201)
def create_account(
    request: Request,
    body: AccountCreateBody,
    _auth: AuthContext = Depends(require_csrf),
):
    db = get_db(request)
    label = body.label.strip()
    if not label:
        raise validation_error("label 不能为空")
    with db.write() as conn:
        platform = repo.get_platform(conn, body.platform_id)
        if platform is None:
            raise validation_error("平台不存在")
        account_id = new_account_id()
        repo.create_account(
            conn,
            account_id=account_id,
            platform_id=body.platform_id,
            label=label,
            auth_status="UNCONFIGURED",
            enabled=False,
            eligibility="UNKNOWN",
            # 普通用户建的账号归自己; admin 建的进共享池(owner NULL)
            owner_user_id=None if _auth.is_admin else int(_auth.user_id or 0) or None,
        )
        repo.upsert_schedule(conn, account_id=account_id, timezone_name=DEFAULT_SCHEDULE["timezone"],
                             local_time=DEFAULT_SCHEDULE["local_time"],
                             fallback_time=DEFAULT_SCHEDULE["fallback_time"],
                             window_start=DEFAULT_SCHEDULE["window_start"],
                             window_end=DEFAULT_SCHEDULE["window_end"],
                             enabled=False)
        repo.audit(conn, "account.create", account_id, f"platform={body.platform_id}", actor="admin")
        account = _account_or_404(conn, account_id, _auth)
        payload = _account_payload(conn, account)
    return payload


@router.patch("/{account_id}")
def patch_account(
    account_id: str,
    request: Request,
    body: AccountPatchBody,
    _auth: AuthContext = Depends(require_csrf),
):
    db = get_db(request)
    with db.write() as conn:
        account = _account_or_404(conn, account_id, _auth)
        updates: dict = {}
        if body.label is not None:
            label = body.label.strip()
            if not label or len(label) > 40:
                raise validation_error("label 长度必须为 1–40")
            updates["label"] = label
        if body.live_enabled is not None:
            updates["live_enabled"] = 1 if body.live_enabled else 0
        if body.enabled is not None:
            updates["enabled"] = 1 if body.enabled else 0
        if updates:
            repo.update_account(conn, account_id, **updates)
        if body.enabled is False:
            repo.cancel_queued_jobs(conn, account_id, reason="账号已停用", actor="admin")
        repo.audit(conn, "account.update", account_id, f"fields={','.join(sorted(updates))}", actor="admin")
        account = _account_or_404(conn, account_id, _auth)
        payload = _account_payload(conn, account)
    return payload


@router.delete("/{account_id}", status_code=204)
def delete_account(
    account_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_csrf),
):
    db = get_db(request)
    with db.write() as conn:
        account = _account_or_404(conn, account_id, _auth)
        repo.archive_account(conn, account_id)
        repo.cancel_queued_jobs(conn, account_id, reason="账号已归档", actor="admin")
        repo.audit(conn, "account.archive", account_id, f"platform={account['platform_id']}", actor="admin")
    return Response(status_code=204)


class AccountLoginBody(BaseModel):
    method: str | None = Field(default=None, max_length=32)
    payload: dict | None = None


@router.post("/{account_id}/login", status_code=201)
def login_account(
    account_id: str,
    request: Request,
    body: AccountLoginBody | None = None,
    _auth: AuthContext = Depends(require_csrf),
):
    db = get_db(request)
    cipher = get_cipher(request)
    with db.read() as conn:
        account = _account_or_404(conn, account_id, _auth)
        auth = credentials.load_cli_auth(conn, cipher, account)
    region = "CN"
    if auth is not None:
        from ..adapters.workbuddy_real import region_for_domain

        region = region_for_domain(auth.get("domain"))
    try:
        return login_sessions.create(
            db,
            platform_id=account["platform_id"],
            region=region,
            bound_account_id=account_id,
            cipher=cipher,
            method=body.method if body else None,
            payload=body.payload if body else None,
            owner_user_id=(
                None if _auth.is_admin else int(_auth.user_id or 0) or None
            ),
        )
    except login_sessions.SessionError as exc:
        raise ApiError(exc.code, exc.message, exc.status) from exc


@router.post("/{account_id}/token/refresh")
def refresh_account_token(
    account_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_csrf),
):
    db = get_db(request)
    cipher = get_cipher(request)
    settings = get_settings(request)
    with db.read() as conn:
        account = _account_or_404(conn, account_id, _auth)
    result = keepalive.refresh_account(db, settings, cipher, account)
    if result.outcome == "SUCCESS":
        return {
            "refreshed": True,
            "expires_at": to_iso(result.expires_at) if result.expires_at else None,
        }
    if result.outcome == "AUTH_REQUIRED":
        raise ApiError("AUTH_REQUIRED", "refreshToken 缺失或已失效，需要重新登录", 409)
    if result.outcome == "RETRY_WAIT":
        raise ApiError(
            "UPSTREAM",
            result.safe_reason or "上游暂时不可用，请稍后重试",
            503,
        )
    raise ApiError("REFRESH_FAILED", "续期失败，请重新登录或人工处理", 502)


@router.post("/{account_id}/authorization/session", status_code=202)
def authorization_session(
    account_id: str,
    request: Request,
    body: AuthorizationSessionBody,
    _auth: AuthContext = Depends(require_csrf),
):
    """Store an encrypted browser login snapshot and queue a read-only probe.

    The request body is never echoed, logged or persisted in plaintext: only the
    encrypted value (bound to this account) and non-secret counts are kept.
    """
    db = get_db(request)
    cipher = get_cipher(request)
    try:
        sanitized = credentials.sanitize_session(body.session)
    except ValueError as exc:
        raise validation_error(str(exc))
    expires_at: int | None = None
    if body.expires_hint:
        try:
            expires_at = from_iso(body.expires_hint)
        except ValueError:
            raise validation_error("expires_hint 必须是 ISO8601 时间")
    with db.write() as conn:
        account = _account_or_404(conn, account_id, _auth)
        platform = repo.get_platform(conn, account["platform_id"])
        if platform and platform["manual_only"]:
            raise ApiError("CONTRACT_NOT_VERIFIED", "该平台仅人工操作，不支持授权接入", 409)
        meta = credentials.store_session(
            conn,
            cipher,
            account=account,
            session=sanitized,
            source=body.source,
            expires_at=expires_at,
        )
        # M17: a captured real login state is eligible for real execution by
        # default; the account/platform switches still gate every job.
        repo.update_account(conn, account_id, live_enabled=1)
        validate_job_id = _create_validate_job(
            conn, account, request.state.trace_id, mode="LIVE"
        )
        repo.audit(
            conn,
            "account.authorization.session",
            account_id,
            "browser session stored format=SESSION_JSON "
            f"source={meta['source']} cookies={meta['cookie_count']} "
            f"storage_keys={meta['storage_key_count']} validate={validate_job_id} "
            "(redacted)",
            actor="admin",
        )
    return {"validate_job_id": validate_job_id}


@router.post("/{account_id}/authorization/cli", status_code=202)
def authorization_cli(
    account_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_csrf),
):
    """Read the local CodeBuddy CLI login state, probe it once, store encrypted."""
    db = get_db(request)
    cipher = get_cipher(request)
    settings = get_settings(request)
    with db.read() as conn:
        account = _account_or_404(conn, account_id, _auth)
        platform = repo.get_platform(conn, account["platform_id"])
    if platform and platform["manual_only"]:
        raise ApiError("CONTRACT_NOT_VERIFIED", "该平台仅人工操作，不支持授权接入", 409)
    if platform is None or platform["id"] != workbuddy_real.PLATFORM_ID:
        raise ApiError("CONTRACT_NOT_VERIFIED", "CLI 登录态目前仅支持 WorkBuddy CN", 409)
    try:
        record = cli_auth.read(settings)
    except cli_auth.CliAuthMissing as exc:
        raise ApiError("CLI_AUTH_MISSING", str(exc), 409)
    except cli_auth.CliAuthInvalid as exc:
        raise ApiError("CLI_AUTH_INVALID", str(exc), 409)

    probe = workbuddy_real.probe(platform["id"], record)
    if probe.outcome == "AUTH_REQUIRED":
        with db.write() as conn:
            repo.audit(
                conn,
                "account.authorization.cli.rejected",
                account_id,
                "cli auth rejected by upstream (401)",
                actor="admin",
            )
        raise ApiError("CLI_AUTH_REJECTED", "CLI 登录态被上游拒绝（401）", 409)

    with db.write() as conn:
        account = _account_or_404(conn, account_id, _auth)
        meta = credentials.store_cli_auth(conn, cipher, account=account, record=record)
        validate_job_id = _create_validate_job(
            conn, account, request.state.trace_id, mode="LIVE"
        )
        repo.audit(
            conn,
            "account.authorization.cli",
            account_id,
            "cli auth stored mode=CLI_AUTH "
            f"uid={meta['masked_uid']} expires_at={meta['expires_at']} "
            f"probe={probe.outcome} validate={validate_job_id}",
            actor="admin",
        )
    return {"validate_job_id": validate_job_id}


@router.get("/{account_id}/authorization/status")
def authorization_status(
    account_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_session),
):
    db = get_db(request)
    with db.read() as conn:
        account = _account_or_404(conn, account_id, _auth)
        return credentials.session_status(conn, account)


@authorization_router.get("/authorization/callback")
def authorization_callback():
    # A callback can arrive before a browser session exists; the frozen
    # behaviour is a plain 409 and no fake OAuth implementation.
    raise ApiError("AUTH_MODE_UNSUPPORTED", "v1 不实现 OAuth 回调", 409)


@router.delete("/{account_id}/authorization", status_code=204)
def authorization_revoke(
    account_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_csrf),
):
    db = get_db(request)
    with db.write() as conn:
        _account_or_404(conn, account_id, _auth)
        credentials.revoke(conn, account_id)
        repo.audit(conn, "account.authorization.revoke", account_id, "credential deleted", actor="admin")
    return Response(status_code=204)


@router.post("/{account_id}/validate", status_code=202)
def validate_account(
    account_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_csrf),
):
    db = get_db(request)
    with db.write() as conn:
        account = _account_or_404(conn, account_id, _auth)
        job_id = _create_validate_job(conn, account, request.state.trace_id)
        repo.audit(conn, "account.validate", account_id, "validate queued", actor="admin")
    return {"job_id": job_id}


@router.get("/{account_id}/schedule")
def get_schedule(account_id: str, request: Request, _auth: AuthContext = Depends(require_session)):
    db = get_db(request)
    with db.read() as conn:
        _account_or_404(conn, account_id, _auth)
        row = repo.get_schedule(conn, account_id)
    if row is None:
        row = {"account_id": account_id, **DEFAULT_SCHEDULE}
    return schedule_out(row)


@router.put("/{account_id}/schedule")
def put_schedule(
    account_id: str,
    request: Request,
    body: ScheduleBody,
    _auth: AuthContext = Depends(require_csrf),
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
    with db.write() as conn:
        _account_or_404(conn, account_id, _auth)
        repo.upsert_schedule(
            conn,
            account_id=account_id,
            timezone_name=body.timezone,
            local_time=body.local_time,
            fallback_time=body.fallback_time,
            window_start=body.window_start,
            window_end=body.window_end,
            enabled=body.enabled,
        )
        repo.audit(conn, "schedule.update", account_id, "schedule updated", actor="admin")
        row = repo.get_schedule(conn, account_id)
    assert row is not None
    return schedule_out(row)
