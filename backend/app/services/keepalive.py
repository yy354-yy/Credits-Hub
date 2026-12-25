"""CLI token keepalive (M15).

Every 30 minutes the scheduler checks CLI_AUTH accounts whose access token is
inside the 24h refresh window. A successful refresh rotates accessToken and
refreshToken in the encrypted credential and bumps its version. Failures never
delete the credential: 401/403/12153 mark the account EXPIRED and enqueue one
"re-login" reminder; network/5xx errors only defer to the next pass.

``zhima_cn`` (SMS login, CLI_AUTH) uses the same 24h window and scheduler pass:
it calls ``zhima_lane.refresh`` and persists the rotated tokens through
``credentials.save_cli_tokens``. Only a definitive rejection (401/403 or a
business error saying the refreshToken is invalid) marks the account EXPIRED;
connection errors, timeouts, 429/5xx and malformed responses keep the original
credential and defer with exponential backoff.

Token material never reaches a log, audit row, notification or API response.
"""
from __future__ import annotations

import logging

from ..adapters import live_dispatch, trae_real, workbuddy_real
from ..core.clock import now_ts, today_in
from ..db import repositories as repo
from ..db.connection import Database
from . import credentials, outbox, zhima_lane
from .cli_auth import mask_uid

logger = logging.getLogger("hub.keepalive")

INTERVAL_SECONDS = 1800
REFRESH_WINDOW_SECONDS = 24 * 3600
BACKOFF_BASE_SECONDS = 30 * 60
BACKOFF_MAX_SECONDS = 6 * 3600
_CHECKED_KEY = "auth_keepalive_at"
_BACKOFF_PREFIX = "auth_refresh_backoff:"


def _backoff_key(account_id: str) -> str:
    return _BACKOFF_PREFIX + account_id


def _retry_state(conn, account_id: str) -> tuple[int, int]:
    value = repo.get_setting(conn, _backoff_key(account_id), None)
    if not isinstance(value, dict):
        return 0, 0
    attempts = value.get("attempts")
    next_at = value.get("next_at")
    return (
        int(attempts) if isinstance(attempts, int) else 0,
        int(next_at) if isinstance(next_at, int) else 0,
    )


def _remind(db: Database, settings, account: dict, reason: str) -> None:
    outbox.enqueue_incident(
        db,
        settings,
        kind="auth_expired",
        account_id=account["id"],
        platform_id=account["platform_id"],
        business_date=today_in("Asia/Shanghai"),
        summary=f"{account['label']} 需要重新授权：{reason}",
        event="auth.expired",
    )


def _expire(db: Database, settings, account: dict, reason: str) -> None:
    with db.write() as conn:
        repo.update_account(conn, account["id"], auth_status="EXPIRED")
        repo.audit(
            conn,
            "auth.expire",
            account["id"],
            f"{reason}；需要重新登录",
            actor="scheduler",
        )
    _remind(db, settings, account, reason)


def _expire_zhima(db: Database, settings, account: dict, reason: str) -> None:
    """芝麻续期失败：置 EXPIRED、记录中文 safe_reason 并走现有 outbox。"""
    with db.write() as conn:
        repo.update_account(conn, account["id"], auth_status="EXPIRED")
        credentials.record_probe(
            conn,
            account["id"],
            outcome="AUTH_REQUIRED",
            safe_reason=reason,
        )
        repo.audit(
            conn,
            "auth.expire",
            account["id"],
            f"{reason}；需要重新登录",
            actor="scheduler",
        )
    _remind(db, settings, account, reason)


def _defer_zhima_refresh(
    db: Database,
    account: dict,
    auth: dict,
    reason: str,
    moment: int,
) -> int:
    """Transient refresh failure: keep credentials/status, schedule retry."""
    with db.read() as conn:
        attempts, _ = _retry_state(conn, account["id"])
    attempts += 1
    delay = min(BACKOFF_BASE_SECONDS * (2 ** (attempts - 1)), BACKOFF_MAX_SECONDS)
    with db.write() as conn:
        repo.set_setting(
            conn,
            _backoff_key(account["id"]),
            {"attempts": attempts, "next_at": moment + delay},
        )
    logger.warning(
        "zhima token refresh deferred uid=%s reason=%s backoff=%s",
        mask_uid(auth.get("uid")),
        reason,
        delay,
    )
    return delay


def _persist_zhima_refresh(
    db: Database,
    cipher,
    account: dict,
    fresh: dict,
    *,
    actor: str,
) -> int:
    with db.write() as conn:
        version = credentials.save_cli_tokens(
            conn,
            cipher,
            account=account,
            access_token=fresh["access_token"],
            refresh_token=fresh.get("refresh_token"),
            expires_at=fresh.get("expires_at"),
            refresh_expires_at=None,
            actor=actor,
            profile={
                "uid": fresh.get("uid"),
                "nickname": fresh.get("nickname"),
                "domain": fresh.get("domain"),
            },
        )
        credentials.clear_probe(conn, account["id"])
        repo.delete_setting(conn, _backoff_key(account["id"]))
    return int(version or 0)


def _refresh_zhima(
    db: Database,
    settings,
    cipher,
    account: dict,
    auth: dict,
    *,
    moment: int,
    transport=None,
) -> bool:
    expires_at = int(auth["expires_at"])
    if not auth.get("refresh_token"):
        if moment >= expires_at:
            _expire_zhima(
                db,
                settings,
                account,
                "缺少 refreshToken 且芝麻登录态已过期，请重新用手机号登录",
            )
        else:
            _remind(
                db,
                settings,
                account,
                "缺少 refreshToken，无法自动续期，请稍后重新用手机号登录",
            )
            logger.warning(
                "zhima auth has no refreshToken uid=%s",
                mask_uid(auth.get("uid")),
            )
        return False

    try:
        fresh = zhima_lane.refresh(auth, transport=transport)
    except zhima_lane.ZhimaError as exc:
        if exc.kind == "transient":
            _defer_zhima_refresh(db, account, auth, exc.message, moment)
            return False
        fresh = None
    if not fresh or not fresh.get("access_token"):
        with db.write() as conn:
            repo.delete_setting(conn, _backoff_key(account["id"]))
        _expire_zhima(
            db,
            settings,
            account,
            "芝麻登录态续期失败，请重新用手机号登录",
        )
        return False
    version = _persist_zhima_refresh(db, cipher, account, fresh, actor="scheduler")
    logger.info(
        "refreshed zhima token uid=%s version=%s",
        mask_uid(auth.get("uid")),
        version,
    )
    return True


def refresh_account(
    db: Database,
    settings,
    cipher,
    account: dict,
    *,
    transport=None,
) -> workbuddy_real.RefreshResult:
    """Refresh one CLI account now (manual endpoint); never returns tokens."""
    with db.read() as conn:
        auth = credentials.load_cli_auth(conn, cipher, account)
    if auth is None:
        return workbuddy_real.RefreshResult(
            "AUTH_REQUIRED", None, "账号没有可续期的 CLI 凭据"
        )
    if account["platform_id"] == zhima_lane.PLATFORM_ID:
        if not auth.get("refresh_token"):
            reason = "缺少 refreshToken，请重新用手机号登录"
            _expire_zhima(db, settings, account, reason)
            return workbuddy_real.RefreshResult("AUTH_REQUIRED", None, reason)
        try:
            fresh = zhima_lane.refresh(auth, transport=transport)
        except zhima_lane.ZhimaError as exc:
            if exc.kind == "transient":
                delay = _defer_zhima_refresh(
                    db, account, auth, exc.message, now_ts()
                )
                return workbuddy_real.RefreshResult(
                    "RETRY_WAIT", exc.status, exc.message, delay
                )
            fresh = None
        if not fresh or not fresh.get("access_token"):
            reason = "芝麻登录态续期失败，请重新用手机号登录"
            _expire_zhima(db, settings, account, reason)
            return workbuddy_real.RefreshResult("AUTH_REQUIRED", None, reason)
        _persist_zhima_refresh(db, cipher, account, fresh, actor="admin")
        return workbuddy_real.RefreshResult(
            "SUCCESS",
            200,
            None,
            access_token=fresh["access_token"],
            refresh_token=fresh.get("refresh_token"),
            expires_at=fresh.get("expires_at"),
        )
    if account["platform_id"] == trae_real.PLATFORM_ID:
        if not auth.get("cookie") and not auth.get("refresh_token"):
            reason = "缺少可续期的 TRAE 登录态，请重新复制 Cookie"
            _expire(db, settings, account, reason)
            return workbuddy_real.RefreshResult("AUTH_REQUIRED", None, reason)
        tokens = live_dispatch.refresh(
            trae_real.PLATFORM_ID, auth, transport=transport
        )
        if not tokens or not tokens.get("access_token"):
            reason = (
                trae_real.WEB_EXPIRED_REASON
                if auth.get("cookie")
                else "TRAE 登录态续期失败，请重新导出"
            )
            _expire(db, settings, account, reason)
            return workbuddy_real.RefreshResult("AUTH_REQUIRED", None, reason)
        with db.write() as conn:
            credentials.save_cli_tokens(
                conn,
                cipher,
                account=account,
                access_token=tokens["access_token"],
                refresh_token=tokens.get("refresh_token") or auth.get("refresh_token"),
                expires_at=tokens.get("expires_at"),
                refresh_expires_at=auth.get("refresh_expires_at"),
                actor="admin",
                profile={
                    "uid": auth.get("uid"),
                    "nickname": auth.get("nickname"),
                    "region": auth.get("region") or "CN",
                    "cookie": tokens.get("cookie") or auth.get("cookie"),
                },
            )
            repo.delete_setting(conn, _backoff_key(account["id"]))
        return workbuddy_real.RefreshResult(
            "SUCCESS",
            200,
            None,
            access_token=tokens["access_token"],
            expires_at=tokens.get("expires_at"),
        )
    result = workbuddy_real.refresh(account["platform_id"], auth, transport=transport)
    if result.outcome == "SUCCESS":
        with db.write() as conn:
            credentials.save_cli_tokens(
                conn,
                cipher,
                account=account,
                access_token=result.access_token,
                refresh_token=result.refresh_token,
                expires_at=result.expires_at,
                refresh_expires_at=result.refresh_expires_at,
                token_expires_in=result.token_expires_in,
                refresh_token_expires_in=result.refresh_token_expires_in,
                actor="admin",
                profile={"domain": result.domain} if result.domain else None,
            )
            repo.delete_setting(conn, _backoff_key(account["id"]))
    elif result.outcome == "AUTH_REQUIRED":
        with db.write() as conn:
            repo.delete_setting(conn, _backoff_key(account["id"]))
        _expire(db, settings, account, result.safe_reason or "登录态已失效")
    return result


def maybe_run(
    db: Database,
    settings,
    cipher,
    *,
    now: int | None = None,
    transport=None,
    force: bool = False,
) -> int:
    """Refresh due CLI tokens; returns how many were rotated.

    Ported from workbuddy_checkin.py::ensure_token_valid / is_token_expired.
    CONTRACT §12 freezes the refresh window at 24h (the reference source uses
    five days); failures are mapped to the existing outbox/audit paths.
    """
    moment = now_ts() if now is None else int(now)
    with db.read() as conn:
        last = int(repo.get_setting(conn, _CHECKED_KEY, 0) or 0)
    if not force and moment - last < INTERVAL_SECONDS:
        return 0
    with db.write() as conn:
        repo.set_setting(conn, _CHECKED_KEY, moment)

    with db.read() as conn:
        accounts, _ = repo.list_accounts(conn, limit=500)
    refreshed = 0
    for account in accounts:
        if account["archived_at"] is not None:
            continue
        if account["platform_id"] not in (
            workbuddy_real.PLATFORM_ID,
            workbuddy_real.INTL_PLATFORM_ID,
            zhima_lane.PLATFORM_ID,
        ):
            continue
        with db.read() as conn:
            auth = credentials.load_cli_auth(conn, cipher, account)
            attempts, next_at = _retry_state(conn, account["id"])
        if auth is None:
            continue
        if next_at > moment:
            logger.info(
                "CLI refresh backoff uid=%s next_at=%s", mask_uid(auth.get("uid")), next_at
            )
            continue
        expires_at = auth.get("expires_at")
        if not isinstance(expires_at, int) or moment < expires_at - REFRESH_WINDOW_SECONDS:
            continue
        if account["platform_id"] == zhima_lane.PLATFORM_ID:
            if _refresh_zhima(
                db,
                settings,
                cipher,
                account,
                auth,
                moment=moment,
                transport=transport,
            ):
                refreshed += 1
            continue
        refresh_expires_at = auth.get("refresh_expires_at")
        if isinstance(refresh_expires_at, int) and moment >= refresh_expires_at:
            if moment >= expires_at:
                _expire(db, settings, account, "refreshToken 已过期")
            else:
                _remind(db, settings, account, "refreshToken 已过期")
                logger.warning(
                    "CLI refresh token expired but access token still valid uid=%s",
                    mask_uid(auth.get("uid")),
                )
            continue
        if not auth.get("refresh_token"):
            if moment >= expires_at:
                _expire(db, settings, account, "缺少 refreshToken 且 accessToken 已过期")
            else:
                _remind(db, settings, account, "缺少 refreshToken，无法自动续期")
                logger.warning(
                    "CLI auth has no refreshToken uid=%s", mask_uid(auth.get("uid"))
                )
            continue

        result = workbuddy_real.refresh(
            account["platform_id"], auth, transport=transport
        )
        if result.outcome == "SUCCESS":
            with db.write() as conn:
                version = credentials.save_cli_tokens(
                    conn,
                    cipher,
                    account=account,
                    access_token=result.access_token,
                    refresh_token=result.refresh_token,
                    expires_at=result.expires_at,
                    refresh_expires_at=result.refresh_expires_at,
                    token_expires_in=result.token_expires_in,
                    refresh_token_expires_in=result.refresh_token_expires_in,
                    profile=(
                        {"domain": result.domain} if result.domain else None
                    ),
                )
                repo.delete_setting(conn, _backoff_key(account["id"]))
            logger.info(
                "refreshed CLI token uid=%s version=%s",
                mask_uid(auth.get("uid")),
                version,
            )
            refreshed += 1
        elif result.outcome == "AUTH_REQUIRED":
            with db.write() as conn:
                repo.delete_setting(conn, _backoff_key(account["id"]))
            _expire(db, settings, account, result.safe_reason or "登录态已失效")
        else:
            attempts += 1
            delay = min(
                BACKOFF_BASE_SECONDS * (2 ** (attempts - 1)), BACKOFF_MAX_SECONDS
            )
            delay = max(delay, int(result.retry_after or 0))
            with db.write() as conn:
                repo.set_setting(
                    conn,
                    _backoff_key(account["id"]),
                    {"attempts": attempts, "next_at": moment + delay},
                )
            logger.warning(
                "CLI token refresh deferred uid=%s outcome=%s reason=%s backoff=%s",
                mask_uid(auth.get("uid")),
                result.outcome,
                result.safe_reason or "",
                delay,
            )
    return refreshed
