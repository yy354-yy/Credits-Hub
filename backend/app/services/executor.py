"""Job executor: DB lease, gates, durable claim intent, reconcile-only retries.

The executor never retries a write action. It persists a claim intent
(PREPARED -> SENT_UNKNOWN) before "sending", then confirms via reconcile. If the
process dies in between, recovery moves the job to RECONCILE and the reconciler
only reads state; it never re-sends.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from decimal import Decimal
from typing import Any

from ..adapters.base import Balance
from ..adapters.registry import AdapterRegistry
from ..adapters import live_dispatch, manifest, workbuddy_real
from ..adapters.livebase import AuthRejected
from ..adapters.manifest import REAL_PLATFORM_IDS
from ..core.clock import business_date, now_ts, to_iso
from ..core.errors import UnsupportedOperation
from ..core.ids import new_drift_id, new_reward_id
from ..core.redaction import redact_text, safe_log_fields
from ..core.security import CredentialCipher
from ..db import repositories as repo
from ..db.connection import Database
from ..services import balances
from ..services import credentials
from ..services import outbox

# A live job needs both switches (account + platform). The message must name the
# one that is actually off: "账号/平台设置中开启" left the owner clicking both.
LIVE_GATE_ACCOUNT_REASON = "真实执行未开启：请在账号页打开该账号的真实执行开关"
LIVE_GATE_PLATFORM_REASON = "真实执行未开启：该平台尚未获得真实写入许可"


def live_gate_reason(account: dict, platform: dict) -> str:
    if not platform["live_enabled"]:
        return LIVE_GATE_PLATFORM_REASON
    return LIVE_GATE_ACCOUNT_REASON

logger = logging.getLogger("hub.executor")

TERMINAL_STATES = {
    "SUCCESS",
    "ALREADY",
    "INELIGIBLE",
    "INACTIVE",
    "AUTH_REQUIRED",
    "NEEDS_HUMAN",
    "DRIFT",
    "FAILED",
    "EXPIRED",
    "CANCELLED",
}

# Per-platform pacing shared by all executor threads. Only consulted when
# HUB_PLATFORM_MIN_INTERVAL_MS > 0 (the default is no self-imposed limit).
_pacer_lock = threading.Lock()
_platform_next_start: dict[str, float] = {}


def _pace_platform(platform_id: str, interval_ms: int) -> None:
    if interval_ms <= 0:
        return
    spacing = interval_ms / 1000.0
    with _pacer_lock:
        start = max(time.monotonic(), _platform_next_start.get(platform_id, 0.0))
        _platform_next_start[platform_id] = start + spacing
    while True:
        delay = start - time.monotonic()
        if delay <= 0:
            return
        time.sleep(min(delay, 0.2))


def _result(
    outcome: str,
    *,
    eligibility: str = "UNKNOWN",
    unit: str | None = None,
    reward: dict | None = None,
    balance: dict | None = None,
    observed_at: int | None = None,
    evidence: str = "LIVE",
    activity_id: str | None = None,
    receipt_id: str | None = None,
    safe_reason: str | None = None,
    live: bool = True,
) -> dict[str, Any]:
    return {
        "outcome": outcome,
        "eligibility": eligibility,
        "unit": unit,
        "reward": reward,
        "balance": balance,
        "observed_at": to_iso(observed_at if observed_at is not None else now_ts()),
        "evidence": evidence,
        "remote_activity_id": activity_id,
        "remote_receipt_id": receipt_id,
        "live": live,
        "contract_version": "internal-v1",
        "safe_reason": safe_reason,
    }


def _start_phase(db: Database, job: dict, phase: str) -> int:
    with db.write() as conn:
        return repo.start_attempt(
            conn,
            job_id=job["id"],
            attempt_no=int(job["attempts"]),
            phase=phase,
        )


def _finish_phase(
    db: Database,
    attempt_id: int,
    *,
    http_status: int | None = None,
    safe_code: str = "OK",
    safe_message: str = "执行完成",
) -> None:
    with db.write() as conn:
        repo.finish_attempt(
            conn,
            attempt_id,
            http_status=http_status,
            safe_code=safe_code,
            safe_message=redact_text(safe_message, max_length=200),
        )


def _transition(
    db: Database,
    job: dict,
    state: str,
    *,
    result: dict | None = None,
    error_code: str | None = None,
) -> bool:
    terminal = state in TERMINAL_STATES
    with db.write() as conn:
        updated = repo.update_job(
            conn,
            job["id"],
            int(job["fence"]),
            state=state,
            result_json=json.dumps(result, ensure_ascii=False) if result is not None else None,
            error_code=error_code,
            completed_at=now_ts() if terminal else None,
        )
        if updated:
            repo.audit(
                conn,
                f"job.{state.lower()}",
                job["id"],
                f"operation={job['operation']} state={state}",
                actor="executor",
            )
        return updated


def _credit_reward(
    db: Database,
    job: dict,
    account: dict,
    platform: dict,
    *,
    amount: Decimal | None,
    receipt_id: str | None,
) -> None:
    with db.write() as conn:
        if repo.get_reward_for_job(conn, job["id"]) is not None:
            return
        if amount is None:
            return
        repo.create_reward_event(
            conn,
            reward_id=new_reward_id(),
            job_id=job["id"],
            platform_id=platform["id"],
            account_id=account["id"],
            amount=str(amount),
            unit=platform["unit"],
            remote_receipt_hash=None,
            business_date=job["business_date"],
            observed_at=now_ts(),
        )


def claim_one(
    db: Database,
    *,
    owner: str = "executor",
    paused: bool | None = None,
    now: int | None = None,
) -> dict | None:
    """Atomically lease one runnable job without executing it."""
    if paused is None:
        with db.read() as conn:
            paused = bool(repo.get_setting(conn, "app.paused", False))
    with db.read() as conn:
        return repo.claim_next_job(
            conn,
            owner=owner,
            now=now_ts() if now is None else now,
            paused=paused,
        )


def process_one(
    db: Database,
    settings,
    cipher: CredentialCipher,
    *,
    owner: str = "executor",
    adapter_registry: AdapterRegistry | None = None,
    stopping: threading.Event | None = None,
) -> dict | None:
    """Lease and execute at most one job. Returns the job or None."""
    if stopping is not None and stopping.is_set():
        return None
    job = claim_one(db, owner=owner)
    if job is None:
        return None
    execute_claimed(db, settings, cipher, job, adapter_registry=adapter_registry)
    return job


def execute_claimed(
    db: Database,
    settings,
    cipher: CredentialCipher,
    job: dict,
    *,
    adapter_registry: AdapterRegistry | None = None,
) -> None:
    # adapter_registry is accepted for scheduler/test compatibility only; the
    # live-only executor never routes a job to a synthetic adapter.
    with db.read() as conn:
        account = repo.get_account(conn, job["account_id"])
        platform = repo.get_platform(conn, job["platform_id"])
    if account is None or platform is None:
        _transition(db, job, "FAILED", result=_result("FAILED", safe_reason="账号或平台已不存在"), error_code="FAILED")
        return
    try:
        _pace_platform(platform["id"], int(getattr(settings, "platform_min_interval_ms", 0)))
        _execute(db, cipher, job, account, platform)
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            # Leave the job RUNNING with its lease; stale-lease recovery will
            # requeue it. Never turn lock contention into a failed job.
            logger.warning(
                "job deferred after database lock %s",
                safe_log_fields({"trace_id": job.get("id", ""), "phase": "EXECUTE"}),
            )
            return
        logger.exception(
            "job execution failed %s",
            safe_log_fields({"trace_id": job.get("id", ""), "phase": "EXECUTE"}),
        )
        _transition(
            db,
            job,
            "FAILED",
            result=_result("FAILED", safe_reason="内部错误，已记录追踪号"),
            error_code="INTERNAL_ERROR",
        )
    except UnsupportedOperation as exc:
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                safe_reason=str(exc) or "该操作没有可用的真实实现，需人工处理",
            ),
            error_code="CONTRACT_NOT_VERIFIED",
        )
    except Exception:  # noqa: BLE001 - never leak internals to the client
        logger.exception(
            "job execution failed %s",
            safe_log_fields({"trace_id": job.get("id", ""), "phase": "EXECUTE"}),
        )
        _transition(
            db,
            job,
            "FAILED",
            result=_result("FAILED", safe_reason="内部错误，已记录追踪号"),
            error_code="INTERNAL_ERROR",
        )
    _notify_terminal_failure(db, settings, job, account, platform)


def _notify_terminal_failure(
    db: Database, settings, job: dict, account: dict, platform: dict
) -> None:
    """Event trigger: terminal abnormal states notify the configured channel.

    Best effort: notification failures must never alter the job result, and an
    unconfigured channel is a silent no-op.
    """
    if not hasattr(settings, "webhook_allowlist"):
        return
    alert_states = {"FAILED", "AUTH_REQUIRED", "NEEDS_HUMAN", "EXPIRED", "DRIFT"}
    try:
        with db.read() as conn:
            final_job = repo.get_job(conn, job["id"])
        if not final_job or final_job["state"] not in alert_states:
            return
        state = final_job["state"]
        reason = ""
        if final_job.get("result_json"):
            try:
                result = json.loads(final_job["result_json"])
                reason = str(result.get("safe_reason") or "")
            except (TypeError, ValueError):
                reason = ""
        summary = f"{account['label']} {final_job['operation']} {state}"
        if reason:
            summary += f"：{reason}"
        outbox.enqueue_incident(
            db,
            settings,
            kind=f"job_{state.lower()}",
            account_id=account["id"],
            platform_id=platform["id"],
            business_date=final_job["business_date"],
            summary=summary,
            event="checkin.failed",
        )
    except Exception:  # noqa: BLE001 - never break execution for a notification
        logger.warning(
            "terminal job notification failed %s",
            safe_log_fields({"trace_id": job.get("id", ""), "phase": "OUTBOX"}),
        )


def _execute(
    db: Database,
    cipher: CredentialCipher,
    job: dict,
    account: dict,
    platform: dict,
) -> None:
    gate_attempt = _start_phase(db, job, "GATE")
    with db.read() as conn:
        credential = repo.get_credential(conn, account["id"])
    if now_ts() >= int(job["deadline_at"]):
        _finish_phase(db, gate_attempt, safe_code="EXPIRED", safe_message="超过执行截止时间")
        _transition(db, job, "EXPIRED", result=_result("EXPIRED", safe_reason="超过执行截止时间"))
        return
    if account["archived_at"] is not None:
        _finish_phase(db, gate_attempt, safe_code="CANCELLED", safe_message="账号已停用或归档")
        _transition(db, job, "CANCELLED", result=_result("CANCELLED", safe_reason="账号已停用"))
        return
    if not account["enabled"] and job["operation"] != "VALIDATE":
        # VALIDATE is read-only and must keep working for a disabled account;
        # CHECKIN/BALANCE keep the existing CANCELLED gate behaviour.
        _finish_phase(db, gate_attempt, safe_code="CANCELLED", safe_message="账号已停用或归档")
        _transition(db, job, "CANCELLED", result=_result("CANCELLED", safe_reason="账号已停用"))
        return
    if platform["manual_only"]:
        _finish_phase(db, gate_attempt, safe_code="MANUAL_ONLY", safe_message="人工平台，禁止自动执行")
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result("NEEDS_HUMAN", safe_reason="该平台仅人工操作"),
            error_code="CONTRACT_NOT_VERIFIED",
        )
        return
    if platform["id"] not in REAL_PLATFORM_IDS:
        _finish_phase(
            db,
            gate_attempt,
            safe_code="CONTRACT_NOT_VERIFIED",
            safe_message="该平台尚未接入真实接口",
        )
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                unit=platform["unit"],
                safe_reason="该平台尚未接入真实接口",
            ),
            error_code="CONTRACT_NOT_VERIFIED",
        )
        return

    if credential is None or credential["format"] not in (
        credentials.SESSION_FORMAT,
        credentials.CLI_FORMAT,
    ):
        _finish_phase(db, gate_attempt, safe_code="AUTH_REQUIRED", safe_message="账号未授权")
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                unit=platform["unit"],
                safe_reason="该账号未授权，请先登录",
            ),
            error_code="AUTH_REQUIRED",
        )
        return

    # A VALIDATE job is the read-only probe that decides whether the captured
    # login works, so it may run before auth_status becomes VALID.
    session_probe = job["operation"] == "VALIDATE"
    if not session_probe and account["auth_status"] != "VALID":
        _finish_phase(db, gate_attempt, safe_code="AUTH_REQUIRED", safe_message="授权无效")
        _transition(
            db,
            job,
            "AUTH_REQUIRED",
            result=_result(
                "AUTH_REQUIRED",
                safe_reason="需要重新授权",
                unit=platform["unit"],
            ),
            error_code="AUTH_REQUIRED",
        )
        return

    # 只读校验（VALIDATE）对「只有 VALIDATE 能力」的平台也放行平台级开关：
    # 商汤这种只有 AK/SK 校验、没有任何写能力的平台，平台 spec 永远拿不到写入许可
    # （live_enabled），但用户导入后必须还能手动再校验一次。只放宽 session_probe，
    # 且平台必须真有适配器模块；zhima_cn 这类没有模块的保持原样。
    validate_only = (
        session_probe
        and set(manifest.capabilities(platform["id"])) <= {"VALIDATE"}
        and platform["id"] in set(live_dispatch.REAL_PLATFORM_IDS)
    )
    if not (account["live_enabled"] and platform["live_enabled"]) and not (
        validate_only and account["live_enabled"]
    ):
        _finish_phase(
            db,
            gate_attempt,
            safe_code="LIVE_NOT_APPROVED",
            safe_message="真实执行未开启",
        )
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                safe_reason=live_gate_reason(account, platform),
            ),
            error_code="LIVE_NOT_APPROVED",
        )
        return

    if job["operation"] == "CHECKIN":
        if account["eligibility"] == "INELIGIBLE":
            _finish_phase(db, gate_attempt, safe_code="INELIGIBLE", safe_message="账号无资格")
            _transition(
                db,
                job,
                "INELIGIBLE",
                result=_result(
                    "INELIGIBLE",
                    eligibility="INELIGIBLE",
                    unit=platform["unit"],
                    safe_reason="当前账号无活动资格",
                ),
            )
            return
        if account["eligibility"] == "INACTIVE":
            _finish_phase(db, gate_attempt, safe_code="INACTIVE", safe_message="活动未开放")
            _transition(
                db,
                job,
                "INACTIVE",
                result=_result(
                    "INACTIVE",
                    eligibility="INACTIVE",
                    unit=platform["unit"],
                    safe_reason="活动未开放",
                ),
            )
            return
    _finish_phase(db, gate_attempt, safe_code="GATE_OK", safe_message="闸门通过")

    if job["operation"] == "BALANCE":
        _execute_real_balance(db, cipher, job, account, platform, credential)
    elif job["operation"] == "VALIDATE":
        _execute_validate(db, job, account, platform, cipher)
    else:
        _execute_live_checkin(db, cipher, job, account, platform)


def _execute_real_balance(db, cipher, job, account, platform, credential) -> None:
    """Read-only real balance; never writes a synthetic snapshot or calls a write API."""
    read_attempt = _start_phase(db, job, "BALANCE_READ")
    if not live_dispatch.supports_balance(platform["id"]):
        _finish_phase(
            db, read_attempt, safe_code="CONTRACT_NOT_VERIFIED", safe_message="该平台无可信余额接口"
        )
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason="该平台暂无可信余额接口",
            ),
            error_code="CONTRACT_NOT_VERIFIED",
        )
        return
    if not (account["live_enabled"] and platform["live_enabled"]):
        _finish_phase(
            db,
            read_attempt,
            safe_code="LIVE_NOT_APPROVED",
            safe_message="账号/平台双开关未同时开启",
        )
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason=live_gate_reason(account, platform),
            ),
            error_code="LIVE_NOT_APPROVED",
        )
        return

    with db.read() as conn:
        if credential["format"] == credentials.CLI_FORMAT:
            auth = credentials.load_cli_auth(conn, cipher, account)
        else:
            auth = credentials.load_session(conn, cipher, account)
    if auth is None:
        _finish_phase(
            db, read_attempt, safe_code="AUTH_REQUIRED", safe_message="会话凭据无法解密"
        )
        _transition(
            db,
            job,
            "AUTH_REQUIRED",
            result=_result(
                "AUTH_REQUIRED",
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason="会话凭据无法解密",
            ),
            error_code="AUTH_REQUIRED",
        )
        return

    result = live_dispatch.balance(platform["id"], auth)
    _finish_phase(
        db,
        read_attempt,
        http_status=result.http_status,
        safe_code=result.outcome,
        safe_message=result.safe_reason or result.outcome,
    )
    outcome = result.outcome
    if outcome == "SUCCESS":
        balance = Balance(
            unit=getattr(result, "unit", None) or platform["unit"],
            remaining=result.remaining,
            observed_at=result.observed_at or now_ts(),
            completeness=result.completeness,
            total=result.total,
            buckets=getattr(result, "buckets", ()),
        )
        with db.write() as conn:
            balances.record_balance(
                conn, account=account, balance=balance, job_id=job["id"], source="LIVE"
            )
        _transition(
            db,
            job,
            "SUCCESS",
            result=_result(
                "SUCCESS",
                eligibility=account["eligibility"],
                unit=balance.unit,
                balance={
                    "remaining": balances.money(balance.remaining),
                    "total": balances.money(balance.total),
                    "completeness": balance.completeness,
                },
                observed_at=balance.observed_at,
                evidence="LIVE",
                live=True,
            ),
        )
        return
    if outcome == "RETRY_WAIT":
        _retry_live(
            db,
            job,
            account,
            platform,
            safe_reason=result.safe_reason or "上游限流",
            retry_after=result.retry_after,
        )
        return
    if outcome == "DRIFT":
        with db.write() as conn:
            repo.add_drift_event(
                conn,
                drift_id=new_drift_id(),
                account_id=account["id"],
                job_id=job["id"],
                contract_version="internal-v1",
                fingerprint="workbuddy-balance-schema",
                safe_summary="WorkBuddy 余额响应缺少可用字段",
            )
        _transition(
            db,
            job,
            "DRIFT",
            result=_result(
                "DRIFT",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason=result.safe_reason or "响应结构不符合预期",
            ),
            error_code="DRIFT",
        )
        return
    if outcome == "AUTH_REQUIRED":
        _mark_account_auth(db, account["id"], "EXPIRED")
        _transition(
            db,
            job,
            "AUTH_REQUIRED",
            result=_result(
                "AUTH_REQUIRED",
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason=result.safe_reason or "认证被拒绝",
            ),
            error_code="AUTH_REQUIRED",
        )
        return
    if outcome == "NEEDS_HUMAN":
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason=result.safe_reason or "权限限制",
            ),
            error_code="NEEDS_HUMAN",
        )
        return
    _transition(
        db,
        job,
        "FAILED",
        result=_result(
            "FAILED",
            eligibility=account["eligibility"],
            unit=platform["unit"],
            evidence="LIVE",
            live=True,
            safe_reason=result.safe_reason or "余额读取失败",
        ),
        error_code="FAILED",
    )


def _apply_session_probe(
    db: Database,
    account_id: str,
    outcome: str,
    http_status: int | None,
    safe_reason: str | None,
) -> None:
    """Persist the non-secret probe record and the resulting auth status."""
    with db.write() as conn:
        credentials.record_probe(
            conn,
            account_id,
            outcome=outcome,
            http_status=http_status,
            safe_reason=safe_reason,
        )
        if outcome == "SUCCESS":
            repo.update_account(conn, account_id, auth_status="VALID")
        elif outcome == "AUTH_REQUIRED":
            repo.update_account(conn, account_id, auth_status="EXPIRED")
        elif outcome == "NEEDS_HUMAN":
            # Auth itself succeeded; the activity/permission layer refused.
            repo.update_account(conn, account_id, auth_status="VALID")


def _execute_validate(db, job, account, platform, cipher) -> None:
    with db.read() as conn:
        credential = repo.get_credential(conn, account["id"])
        fmt = credential["format"] if credential else None
        auth = None
        if fmt == credentials.SESSION_FORMAT:
            auth = credentials.load_session(conn, cipher, account)
        elif fmt == credentials.CLI_FORMAT:
            auth = credentials.load_cli_auth(conn, cipher, account)
    _execute_real_probe(db, cipher, job, account, platform, auth)


# A freshly bound account (device code, import or PAT) runs the same read-only
# probe as ``POST /accounts/{id}/validate`` once, so the first real job is not
# blocked by a stale REVIEW status. The login response must never wait forever
# or fail because of it.
AUTO_VALIDATE_TIMEOUT_SECONDS = 15.0
AUTO_VALIDATE_TIMEOUT_REASON = "建号后自动校验超时，请手动校验"
AUTO_VALIDATE_FAILED_REASON = "建号后自动校验失败，请手动校验"


def _record_probe_outcome(
    db: Database,
    account_id: str,
    outcome: str,
    http_status: int | None,
    safe_reason: str | None,
) -> None:
    with db.write() as conn:
        credentials.record_probe(
            conn,
            account_id,
            outcome=outcome,
            http_status=http_status,
            safe_reason=safe_reason,
        )


def _persist_probe_result(
    db: Database,
    account_id: str,
    outcome: str,
    http_status: int | None,
    safe_reason: str | None,
    eligibility: str | None = None,
    *,
    record_only: bool = False,
) -> None:
    if record_only:
        _record_probe_outcome(db, account_id, outcome, http_status, safe_reason)
        return
    _apply_session_probe(db, account_id, outcome, http_status, safe_reason)
    if outcome == "SUCCESS" and eligibility:
        with db.write() as conn:
            repo.update_account(conn, account_id, eligibility=eligibility)


def validate_account_after_bind(
    db: Database,
    cipher: CredentialCipher,
    account_id: str,
    *,
    transport=None,
    timeout: float | None = None,
) -> dict[str, Any] | None:
    """Probe a just-bound account once, exactly like a manual VALIDATE job.

    Read-only: it never touches the credential beyond the MiniMax refresh that
    the normal VALIDATE path also performs. The probe runs in a worker thread so
    a slow upstream cannot hold the login response for more than ``timeout``
    seconds (default 15). Any error is swallowed and recorded as a failed probe;
    the account is left for a manual validation.
    """
    if timeout is None:
        timeout = AUTO_VALIDATE_TIMEOUT_SECONDS
    with db.read() as conn:
        account = repo.get_account(conn, account_id)
        if account is None:
            return None
        platform = repo.get_platform(conn, account["platform_id"])
        auth = None
        credential = repo.get_credential(conn, account_id)
        fmt = credential["format"] if credential else None
        if fmt == credentials.SESSION_FORMAT:
            auth = credentials.load_session(conn, cipher, account)
        elif fmt == credentials.CLI_FORMAT:
            auth = credentials.load_cli_auth(conn, cipher, account)

    if platform is None or "VALIDATE" not in manifest.capabilities(platform["id"]):
        return None
    if auth is None:
        _persist_probe_result(db, account_id, "AUTH_REQUIRED", None, "会话凭据无法解密")
        return {
            "outcome": "AUTH_REQUIRED",
            "http_status": None,
            "safe_reason": "会话凭据无法解密",
            "eligibility": None,
        }

    guard = threading.Lock()
    state = {"abandoned": False, "finished": False}
    result: dict[str, Any] = {}

    def work() -> None:
        try:
            probe = _probe_with_refresh(
                db, cipher, platform, account, auth, transport
            )
        except UnsupportedOperation:
            with guard:
                if state["abandoned"]:
                    return
                _persist_probe_result(
                    db, account_id, "NEEDS_HUMAN", None, "该平台无只读探测实现"
                )
                result.update(outcome="NEEDS_HUMAN", eligibility=None)
                state["finished"] = True
            return
        except workbuddy_real.HostNotAllowed:
            with guard:
                if state["abandoned"]:
                    return
                _persist_probe_result(
                    db, account_id, "FAILED", None, "目标主机不在白名单"
                )
                result.update(outcome="FAILED", eligibility=None)
                state["finished"] = True
            return
        except Exception:  # noqa: BLE001 - a probe bug must not fail the login
            logger.exception("auto-validate probe failed account=%s", account_id)
            with guard:
                if state["abandoned"]:
                    return
                _persist_probe_result(
                    db,
                    account_id,
                    "FAILED",
                    None,
                    AUTO_VALIDATE_FAILED_REASON,
                    record_only=True,
                )
                result.update(
                    outcome="FAILED",
                    http_status=None,
                    safe_reason=AUTO_VALIDATE_FAILED_REASON,
                    eligibility=None,
                )
                state["finished"] = True
            return
        with guard:
            if state["abandoned"]:
                return
            try:
                _persist_probe_result(
                    db,
                    account_id,
                    probe.outcome,
                    probe.http_status,
                    probe.safe_reason,
                    probe.eligibility,
                )
            except Exception:  # noqa: BLE001 - never break the login response
                logger.exception(
                    "auto-validate persistence failed account=%s", account_id
                )
            result.update(
                outcome=probe.outcome,
                http_status=probe.http_status,
                safe_reason=probe.safe_reason,
                eligibility=probe.eligibility,
            )
            state["finished"] = True

    worker = threading.Thread(target=work, name="auto-validate", daemon=True)
    worker.start()
    worker.join(timeout)
    with guard:
        if state["finished"]:
            return result
        # Deadline passed while the probe was still in flight: keep REVIEW and
        # leave a Chinese reason; the worker drops its result when it returns.
        state["abandoned"] = True
        _persist_probe_result(
            db,
            account_id,
            "TIMEOUT",
            None,
            AUTO_VALIDATE_TIMEOUT_REASON,
            record_only=True,
        )
    return {
        "outcome": "TIMEOUT",
        "http_status": None,
        "safe_reason": AUTO_VALIDATE_TIMEOUT_REASON,
        "eligibility": None,
    }


def _probe_with_refresh(db, cipher, platform, account, auth, transport=None):
    """Probe once; on 401 refresh the credential (MiniMax) and retry once."""
    probe = live_dispatch.probe(platform["id"], auth, transport)
    if probe.outcome != "AUTH_REQUIRED":
        return probe
    refreshed = _refresh_credential_once(db, cipher, platform, account, auth, transport)
    if refreshed is None:
        return probe
    return live_dispatch.probe(platform["id"], refreshed, transport)


def _refresh_credential_once(db, cipher, platform, account, auth, transport=None):
    """Refresh a rotating credential and persist the new tokens at once.

    MiniMax rotates its refresh token, so the new value is written before it is
    used; any failure keeps the original AUTH_REQUIRED result.
    """
    if platform["id"] not in ("minimax_cn", "trae_cn"):
        return None
    if platform["id"] == "trae_cn":
        if not auth.get("cookie") and not auth.get("refresh_token"):
            return None
    elif not auth.get("refresh_token"):
        return None
    try:
        tokens = live_dispatch.refresh(platform["id"], auth, transport)
    except (AuthRejected, UnsupportedOperation):
        return None
    except Exception:  # noqa: BLE001 - transport/parse failure keeps AUTH_REQUIRED
        return None
    if not isinstance(tokens, dict) or not tokens.get("access_token"):
        return None
    try:
        with db.write() as conn:
            credentials.save_cli_tokens(
                conn,
                cipher,
                account=account,
                access_token=tokens["access_token"],
                refresh_token=tokens.get("refresh_token"),
                expires_at=tokens.get("expires_at"),
                refresh_expires_at=auth.get("refresh_expires_at"),
                actor="executor",
                profile={
                    "uid": auth.get("uid"),
                    "nickname": auth.get("nickname"),
                    "region": auth.get("region") or "CN",
                    "cookie": tokens.get("cookie") or auth.get("cookie"),
                },
            )
    except (ValueError, sqlite3.Error):
        return None
    return {**auth, **tokens}


def _execute_real_probe(db, cipher, job, account, platform, auth) -> None:
    """Read-only probe of a captured browser session or CLI login state."""
    probe_attempt = _start_phase(db, job, "PROBE")
    if auth is None:
        _finish_phase(
            db, probe_attempt, safe_code="AUTH_REQUIRED", safe_message="会话凭据无法解密"
        )
        _apply_session_probe(db, account["id"], "AUTH_REQUIRED", None, "会话凭据无法解密")
        _transition(
            db,
            job,
            "AUTH_REQUIRED",
            result=_result(
                "AUTH_REQUIRED",
                unit=platform["unit"],
                evidence="LIVE_PROBE",
                live=True,
                safe_reason="会话凭据无法解密",
            ),
            error_code="AUTH_REQUIRED",
        )
        return
    try:
        probe = _probe_with_refresh(db, cipher, platform, account, auth)
    except UnsupportedOperation:
        _finish_phase(
            db, probe_attempt, safe_code="NEEDS_HUMAN", safe_message="该平台无只读探测实现"
        )
        _apply_session_probe(db, account["id"], "NEEDS_HUMAN", None, "该平台无只读探测实现")
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                unit=platform["unit"],
                evidence="LIVE_PROBE",
                live=True,
                safe_reason="该平台暂无只读探测实现",
            ),
            error_code="CONTRACT_NOT_VERIFIED",
        )
        return
    except workbuddy_real.HostNotAllowed:
        _finish_phase(
            db, probe_attempt, safe_code="FAILED", safe_message="目标主机不在白名单"
        )
        _apply_session_probe(db, account["id"], "FAILED", None, "目标主机不在白名单")
        _transition(
            db,
            job,
            "FAILED",
            result=_result(
                "FAILED",
                unit=platform["unit"],
                evidence="LIVE_PROBE",
                live=True,
                safe_reason="目标主机不在白名单",
            ),
            error_code="HOST_NOT_ALLOWED",
        )
        return

    outcome = probe.outcome
    _finish_phase(
        db,
        probe_attempt,
        http_status=probe.http_status,
        safe_code=outcome,
        safe_message=probe.safe_reason or outcome,
    )
    _apply_session_probe(
        db, account["id"], outcome, probe.http_status, probe.safe_reason
    )

    if outcome == "SUCCESS":
        eligibility = probe.eligibility or account["eligibility"]
        if probe.eligibility:
            with db.write() as conn:
                repo.update_account(conn, account["id"], eligibility=probe.eligibility)
        _transition(
            db,
            job,
            "SUCCESS",
            result=_result(
                "SUCCESS",
                eligibility=eligibility,
                unit=platform["unit"],
                evidence="LIVE_PROBE",
                live=True,
                safe_reason=None,
            ),
        )
    elif outcome == "RETRY_WAIT":
        retry_after = max(1, int(probe.retry_after or 30))
        result = _result(
            "RETRY_WAIT",
            eligibility=account["eligibility"],
            unit=platform["unit"],
            evidence="LIVE_PROBE",
            live=True,
            safe_reason=probe.safe_reason or "上游限流，等待重试",
        )
        with db.write() as conn:
            repo.update_job(
                conn,
                job["id"],
                int(job["fence"]),
                state="RETRY_WAIT",
                due_at=now_ts() + retry_after,
                result_json=json.dumps(result, ensure_ascii=False),
                error_code="RETRY_WAIT",
            )
            repo.audit(
                conn,
                "job.retry_wait",
                job["id"],
                f"operation=VALIDATE retry_after={retry_after}",
                actor="executor",
            )
    elif outcome == "DRIFT":
        with db.write() as conn:
            repo.add_drift_event(
                conn,
                drift_id=new_drift_id(),
                account_id=account["id"],
                job_id=job["id"],
                contract_version="internal-v1",
                fingerprint="session-probe-schema",
                safe_summary="WorkBuddy 只读探测响应缺少预期字段",
            )
        _transition(
            db,
            job,
            "DRIFT",
            result=_result(
                "DRIFT",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                evidence="LIVE_PROBE",
                live=True,
                safe_reason=probe.safe_reason or "响应结构不符合预期",
            ),
            error_code="DRIFT",
        )
    elif outcome == "NEEDS_HUMAN":
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                evidence="LIVE_PROBE",
                live=True,
                safe_reason=probe.safe_reason or "权限或活动限制",
            ),
            error_code="NEEDS_HUMAN",
        )
    elif outcome == "AUTH_REQUIRED":
        _transition(
            db,
            job,
            "AUTH_REQUIRED",
            result=_result(
                "AUTH_REQUIRED",
                unit=platform["unit"],
                evidence="LIVE_PROBE",
                live=True,
                safe_reason=probe.safe_reason or "认证被拒绝",
            ),
            error_code="AUTH_REQUIRED",
        )
    else:
        _transition(
            db,
            job,
            "FAILED",
            result=_result(
                "FAILED",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                evidence="LIVE_PROBE",
                live=True,
                safe_reason=probe.safe_reason or "探测失败",
            ),
            error_code="FAILED",
        )


LIVE_MAX_ATTEMPTS = 3
LIVE_RETRY_CAP_SECONDS = 300


def _mark_account_auth(db: Database, account_id: str, auth_status: str) -> None:
    with db.write() as conn:
        repo.update_account(conn, account_id, auth_status=auth_status)


def _retry_live(
    db: Database,
    job: dict,
    account: dict,
    platform: dict,
    *,
    safe_reason: str,
    retry_after: int,
    evidence: str = "LIVE",
) -> None:
    """Schedule one bounded retry; never resend a write beyond the budget."""
    delay = max(1, min(int(retry_after or 30), LIVE_RETRY_CAP_SECONDS))
    if int(job["attempts"]) >= LIVE_MAX_ATTEMPTS:
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                evidence=evidence,
                live=True,
                safe_reason="真实执行重试次数用尽，需人工核对",
            ),
            error_code="RETRY_EXHAUSTED",
        )
        return
    result = _result(
        "RETRY_WAIT",
        eligibility=account["eligibility"],
        unit=platform["unit"],
        evidence=evidence,
        live=True,
        safe_reason=safe_reason,
    )
    with db.write() as conn:
        repo.update_job(
            conn,
            job["id"],
            int(job["fence"]),
            state="RETRY_WAIT",
            due_at=now_ts() + delay,
            result_json=json.dumps(result, ensure_ascii=False),
            error_code="RETRY_WAIT",
        )
        repo.audit(
            conn,
            "job.retry_wait",
            job["id"],
            f"operation={job['operation']} retry_after={delay} attempts={job['attempts']}",
            actor="executor",
        )


def _handle_live_probe_failure(db, job, account, platform, probe) -> None:
    outcome = probe.outcome
    if outcome == "AUTH_REQUIRED":
        _mark_account_auth(db, account["id"], "EXPIRED")
        _transition(
            db,
            job,
            "AUTH_REQUIRED",
            result=_result(
                "AUTH_REQUIRED",
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason=probe.safe_reason or "认证被拒绝",
            ),
            error_code="AUTH_REQUIRED",
        )
    elif outcome == "RETRY_WAIT":
        _retry_live(
            db,
            job,
            account,
            platform,
            safe_reason=probe.safe_reason or "上游限流",
            retry_after=probe.retry_after,
        )
    elif outcome == "DRIFT":
        with db.write() as conn:
            repo.add_drift_event(
                conn,
                drift_id=new_drift_id(),
                account_id=account["id"],
                job_id=job["id"],
                contract_version="internal-v1",
                fingerprint="workbuddy-live-status-schema",
                safe_summary="WorkBuddy 签到状态响应缺少预期字段",
            )
        _transition(
            db,
            job,
            "DRIFT",
            result=_result(
                "DRIFT",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason=probe.safe_reason or "响应结构不符合预期",
            ),
            error_code="DRIFT",
        )
    elif outcome == "NEEDS_HUMAN":
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason=probe.safe_reason or "权限或活动限制",
            ),
            error_code="NEEDS_HUMAN",
        )
    else:
        _transition(
            db,
            job,
            "FAILED",
            result=_result(
                "FAILED",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason=probe.safe_reason or "上游状态探测失败",
            ),
            error_code="FAILED",
        )


def _execute_live_checkin(db, cipher, job, account, platform) -> None:
    """Real check-in behind the account+platform double switch (CONTRACT §11.4)."""
    status_attempt = _start_phase(db, job, "STATUS")
    if platform["id"] not in REAL_PLATFORM_IDS:
        _finish_phase(
            db, status_attempt, safe_code="NEEDS_HUMAN", safe_message="该平台尚未接入真实签到"
        )
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason="该平台尚未接入真实签到",
            ),
            error_code="CONTRACT_NOT_VERIFIED",
        )
        return
    if not (account["live_enabled"] and platform["live_enabled"]):
        _finish_phase(
            db,
            status_attempt,
            safe_code="LIVE_NOT_APPROVED",
            safe_message="账号/平台双开关未同时开启",
        )
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason=live_gate_reason(account, platform),
            ),
            error_code="LIVE_NOT_APPROVED",
        )
        return
    with db.read() as conn:
        credential = repo.get_credential(conn, account["id"])
        if credential is not None and credential["format"] == credentials.SESSION_FORMAT:
            auth = credentials.load_session(conn, cipher, account)
        else:
            auth = credentials.load_cli_auth(conn, cipher, account)
    if auth is None:
        _finish_phase(db, status_attempt, safe_code="AUTH_REQUIRED", safe_message="缺少登录态")
        _transition(
            db,
            job,
            "AUTH_REQUIRED",
            result=_result(
                "AUTH_REQUIRED",
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason="需要重新登录",
            ),
            error_code="AUTH_REQUIRED",
        )
        return

    probe = _probe_with_refresh(db, cipher, platform, account, auth)
    _finish_phase(
        db,
        status_attempt,
        http_status=probe.http_status,
        safe_code=probe.outcome,
        safe_message=probe.safe_reason or probe.outcome,
    )
    if probe.outcome != "SUCCESS":
        _handle_live_probe_failure(db, job, account, platform, probe)
        return

    unit = platform["unit"]
    if probe.active is False:
        inactive_state = (
            "INELIGIBLE" if probe.eligibility == "INELIGIBLE" else "INACTIVE"
        )
        with db.write() as conn:
            repo.update_account(conn, account["id"], eligibility=inactive_state)
        _transition(
            db,
            job,
            inactive_state,
            result=_result(
                inactive_state,
                eligibility=inactive_state,
                unit=unit,
                evidence="LIVE",
                live=True,
                safe_reason=probe.safe_reason
                or ("当前账号无活动资格" if inactive_state == "INELIGIBLE" else "活动未开启"),
            ),
            error_code=inactive_state,
        )
        return
    if probe.claimed_today:
        with db.write() as conn:
            repo.update_account(conn, account["id"], eligibility="ELIGIBLE")
        _transition(
            db,
            job,
            "ALREADY",
            result=_result(
                "ALREADY",
                eligibility="ELIGIBLE",
                unit=unit,
                reward={"amount": "0", "unit": unit},
                evidence="LIVE",
                live=True,
                safe_reason="今天已签到",
            ),
        )
        return
    if "CHECKIN_CLAIM" not in manifest.capabilities(platform["id"]):
        # The platform only offers a status read (for example MiniMax M21g):
        # never pretend a claim happened; the user claims in the client.
        with db.write() as conn:
            repo.update_account(conn, account["id"], eligibility="ELIGIBLE")
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                eligibility="ELIGIBLE",
                unit=unit,
                evidence="LIVE",
                live=True,
                safe_reason=manifest.CLAIM_NOT_ENABLED_REASON,
            ),
            error_code="NEEDS_HUMAN",
        )
        return
    with db.write() as conn:
        repo.update_account(conn, account["id"], eligibility="ELIGIBLE")

    intent_attempt = _start_phase(db, job, "INTENT")
    with db.write() as conn:
        intent = repo.get_intent(conn, job["id"], "CLAIM")
        if intent is None:
            intent = repo.create_intent(
                conn,
                job_id=job["id"],
                step="CLAIM",
                idempotency_key=f"{job['id']}:CLAIM",
            )
        repo.set_intent_state(conn, intent["id"], "SENT_UNKNOWN")
    _finish_phase(db, intent_attempt, safe_code="INTENT_SAVED", safe_message="真实签到意图已持久化")

    send_attempt = _start_phase(db, job, "SEND")
    claim_result = live_dispatch.claim(platform["id"], auth)
    _finish_phase(
        db,
        send_attempt,
        http_status=claim_result.http_status,
        safe_code=claim_result.outcome,
        safe_message=claim_result.safe_reason or claim_result.outcome,
    )

    outcome = claim_result.outcome
    if outcome == "SUCCESS":
        amount = Decimal(claim_result.credit or "0")
        with db.write() as conn:
            repo.set_intent_state(conn, intent["id"], "CONFIRMED")
            repo.audit(
                conn,
                "job.live.checkin",
                job["id"],
                f"credit={amount} total_credits={probe.total_credits}",
                actor="executor",
            )
        _credit_reward(db, job, account, platform, amount=amount, receipt_id=None)
        _transition(
            db,
            job,
            "SUCCESS",
            result=_result(
                "SUCCESS",
                eligibility="ELIGIBLE",
                unit=unit,
                reward={"amount": str(amount), "unit": unit},
                evidence="LIVE",
                live=True,
                safe_reason=None,
            ),
        )
        return
    if outcome == "ALREADY":
        with db.write() as conn:
            repo.set_intent_state(conn, intent["id"], "CONFIRMED")
        _transition(
            db,
            job,
            "ALREADY",
            result=_result(
                "ALREADY",
                eligibility="ELIGIBLE",
                unit=unit,
                reward={"amount": "0", "unit": unit},
                evidence="LIVE",
                live=True,
                safe_reason="今天已签到（幂等）",
            ),
        )
        return
    if outcome in {"AUTH_REQUIRED", "NEEDS_HUMAN", "DRIFT", "FAILED"}:
        with db.write() as conn:
            repo.set_intent_state(conn, intent["id"], "REJECTED")
    if outcome == "AUTH_REQUIRED":
        _mark_account_auth(db, account["id"], "EXPIRED")
        _transition(
            db,
            job,
            "AUTH_REQUIRED",
            result=_result(
                "AUTH_REQUIRED",
                unit=unit,
                evidence="LIVE",
                live=True,
                safe_reason=claim_result.safe_reason or "认证被拒绝",
            ),
            error_code="AUTH_REQUIRED",
        )
    elif outcome == "NEEDS_HUMAN":
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                eligibility="ELIGIBLE",
                unit=unit,
                evidence="LIVE",
                live=True,
                safe_reason=claim_result.safe_reason or "权限或活动限制",
            ),
            error_code="NEEDS_HUMAN",
        )
    elif outcome == "DRIFT":
        with db.write() as conn:
            repo.add_drift_event(
                conn,
                drift_id=new_drift_id(),
                account_id=account["id"],
                job_id=job["id"],
                contract_version="internal-v1",
                fingerprint=f"{platform['id']}-live-claim-schema",
                safe_summary="签到响应缺少 credit 字段",
            )
        _transition(
            db,
            job,
            "DRIFT",
            result=_result(
                "DRIFT",
                eligibility="ELIGIBLE",
                unit=unit,
                evidence="LIVE",
                live=True,
                safe_reason=claim_result.safe_reason or "签到响应缺少 credit",
            ),
            error_code="DRIFT",
        )
    elif outcome == "FAILED":
        _transition(
            db,
            job,
            "FAILED",
            result=_result(
                "FAILED",
                eligibility="ELIGIBLE",
                unit=unit,
                evidence="LIVE",
                live=True,
                safe_reason=claim_result.safe_reason or "上游拒绝签到",
            ),
            error_code="FAILED",
        )
    else:  # RETRY_WAIT
        if claim_result.processing:
            follow = live_dispatch.probe(platform["id"], auth)
            if follow.outcome == "SUCCESS" and follow.claimed_today:
                with db.write() as conn:
                    repo.set_intent_state(conn, intent["id"], "CONFIRMED")
                _transition(
                    db,
                    job,
                    "ALREADY",
                    result=_result(
                        "ALREADY",
                        eligibility="ELIGIBLE",
                        unit=unit,
                        reward={"amount": "0", "unit": unit},
                        evidence="LIVE",
                        live=True,
                        safe_reason="429 回查：今天已签到",
                    ),
                )
                return
        _retry_live(
            db,
            job,
            account,
            platform,
            safe_reason=claim_result.safe_reason or "上游处理中",
            retry_after=claim_result.retry_after,
        )
