"""Reconciler: confirm a previously sent real claim without re-sending it."""
from __future__ import annotations

import logging

from ..core.clock import now_ts
from ..core.security import CredentialCipher
from ..db import repositories as repo
from ..db.connection import Database
from . import balances, credentials
from .executor import (
    _credit_reward,
    _finish_phase,
    _result,
    _start_phase,
    _transition,
    live_gate_reason,
)

logger = logging.getLogger("hub.reconcile")


def process_reconcile_jobs(
    db: Database,
    settings,
    cipher: CredentialCipher,
    *,
    owner: str = "reconciler",
    limit: int = 5,
    adapter_registry=None,
) -> int:
    """Lease RECONCILE jobs and confirm them. Returns number processed."""
    processed = 0
    for _ in range(limit):
        with db.read() as conn:
            job = repo.claim_next_job(conn, owner=owner, now=now_ts(), paused=True)
        if job is None:
            break
        reconcile_claimed(db, settings, cipher, job)
        processed += 1
    return processed


def reconcile_claimed(
    db: Database,
    settings,
    cipher: CredentialCipher,
    job: dict,
    *,
    adapter_registry=None,
) -> None:
    with db.read() as conn:
        account = repo.get_account(conn, job["account_id"])
        platform = repo.get_platform(conn, job["platform_id"])
        intent = repo.get_intent(conn, job["id"], "CLAIM")
        credential = repo.get_credential(conn, job["account_id"])
    if account is None or platform is None:
        _transition(
            db, job, "NEEDS_HUMAN", result=_result("NEEDS_HUMAN", safe_reason="账号或平台已不存在")
        )
        return
    real_credential = credential is not None and credential["format"] in (
        credentials.SESSION_FORMAT,
        credentials.CLI_FORMAT,
    )
    if not real_credential:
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
    if platform["manual_only"]:
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason="该平台仅人工操作",
            ),
            error_code="CONTRACT_NOT_VERIFIED",
        )
        return
    if platform["id"] not in ("workbuddy_cn", "workbuddy_intl"):
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason="该平台尚未接入真实接口",
            ),
            error_code="CONTRACT_NOT_VERIFIED",
        )
        return
    if not (account["live_enabled"] and platform["live_enabled"]):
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
    if intent is None:
        _transition(
            db,
            job,
            "NEEDS_HUMAN",
            result=_result(
                "NEEDS_HUMAN",
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                safe_reason="缺少领取意图记录，需人工核对",
            ),
            error_code="RECONCILE_UNKNOWN",
        )
        return
    if intent["state"] == "CONFIRMED":
        _credit_reward(db, job, account, platform, amount=None, receipt_id=None)
        reward = _reward_of(db, job)
        _transition(
            db,
            job,
            "SUCCESS",
            result=_result(
                "SUCCESS",
                eligibility=account["eligibility"],
                unit=platform["unit"],
                evidence="LIVE",
                live=True,
                reward={"amount": reward, "unit": platform["unit"]} if reward else None,
            ),
        )
        return

    # No automatic re-send: an unconfirmed real claim is a human decision.
    attempt = _start_phase(db, job, "RECONCILE")
    _finish_phase(
        db,
        attempt,
        safe_code="RECONCILE_UNKNOWN",
        safe_message="真实领取结果需人工核对",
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
            safe_reason="真实领取结果无法自动对账，请人工核对",
        ),
        error_code="RECONCILE_UNKNOWN",
    )


def _reward_of(db: Database, job: dict) -> str | None:
    with db.read() as conn:
        reward = repo.get_reward_for_job(conn, job["id"])
    return str(reward["amount"]) if reward else None
