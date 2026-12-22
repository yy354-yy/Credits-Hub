"""Database access helpers.

Plain functions over an explicit connection keep transactions visible to the
caller (leases, intents and job result writes must be short and explicit).
"""
from __future__ import annotations

import base64
import binascii
import json
import sqlite3
from typing import Any

from ..core.clock import now_ts
from ..core.ids import new_announcement_id, new_channel_id, new_intent_id, new_outbox_id


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


# --------------------------------------------------------------------------- #
# settings / admin / sessions
# --------------------------------------------------------------------------- #
def get_setting(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row["value_json"])
    except (TypeError, ValueError):
        return default


def set_setting(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO settings(key, value_json, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
        (key, json.dumps(value, ensure_ascii=False), now_ts()),
    )


def delete_setting(conn: sqlite3.Connection, key: str) -> None:
    conn.execute("DELETE FROM settings WHERE key=?", (key,))


def get_or_create_secret(conn: sqlite3.Connection, key: str, factory) -> str:
    existing = get_setting(conn, key)
    if isinstance(existing, str) and existing:
        return existing
    value = factory()
    set_setting(conn, key, value)
    return value


def get_admin(conn: sqlite3.Connection) -> dict[str, Any] | None:
    return row_to_dict(conn.execute("SELECT * FROM admins WHERE id=1").fetchone())


def admin_exists(conn: sqlite3.Connection) -> bool:
    return get_admin(conn) is not None


def create_admin(conn: sqlite3.Connection, username: str, password_hash: str) -> None:
    conn.execute(
        "INSERT INTO admins(id, username, password_hash, created_at) VALUES (1, ?, ?, ?)",
        (username, password_hash, now_ts()),
    )


def update_admin(conn: sqlite3.Connection, username: str, password_hash: str) -> None:
    conn.execute(
        "UPDATE admins SET username=?, password_hash=? WHERE id=1",
        (username, password_hash),
    )


def create_session(
    conn: sqlite3.Connection,
    token_hash: str,
    admin_id: int,
    csrf_hash: str,
    expires_at: int,
) -> None:
    conn.execute(
        "INSERT INTO sessions(token_hash, admin_id, csrf_hash, expires_at, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (token_hash, admin_id, csrf_hash, expires_at, now_ts()),
    )


def get_session(conn: sqlite3.Connection, token_hash: str) -> dict[str, Any] | None:
    return row_to_dict(
        conn.execute(
            "SELECT s.token_hash, s.csrf_hash, s.expires_at, s.created_at, a.username "
            "FROM sessions s JOIN admins a ON a.id=s.admin_id WHERE s.token_hash=?",
            (token_hash,),
        ).fetchone()
    )


def delete_session(conn: sqlite3.Connection, token_hash: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))


def revoke_all_sessions(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM sessions")


def purge_expired_sessions(conn: sqlite3.Connection, at: int | None = None) -> None:
    conn.execute("DELETE FROM sessions WHERE expires_at<=?", (at if at is not None else now_ts(),))


# --------------------------------------------------------------------------- #
# platforms
# --------------------------------------------------------------------------- #
def list_platforms(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM platforms ORDER BY rowid").fetchall()
    return [dict(row) for row in rows]


def get_platform(conn: sqlite3.Connection, platform_id: str) -> dict[str, Any] | None:
    return row_to_dict(conn.execute("SELECT * FROM platforms WHERE id=?", (platform_id,)).fetchone())


def upsert_platform(conn: sqlite3.Connection, platform: dict[str, Any]) -> None:
    values = {
        "login_methods_json": "[]",
        "forwardable": 0,
        **platform,
    }
    conn.execute(
        "INSERT INTO platforms(id, display_name, region, unit, contract_version, evidence, "
        "approval_ref, capability_json, login_methods_json, live_enabled, manual_only, "
        "forwardable, updated_at) "
        "VALUES (:id, :display_name, :region, :unit, :contract_version, :evidence, "
        ":approval_ref, :capability_json, :login_methods_json, :live_enabled, :manual_only, "
        ":forwardable, :updated_at) "
        "ON CONFLICT(id) DO UPDATE SET display_name=excluded.display_name, region=excluded.region, "
        "unit=excluded.unit, contract_version=excluded.contract_version, evidence=excluded.evidence, "
        "approval_ref=excluded.approval_ref, capability_json=excluded.capability_json, "
        "login_methods_json=excluded.login_methods_json, "
        "live_enabled=excluded.live_enabled, manual_only=excluded.manual_only, "
        "forwardable=excluded.forwardable, updated_at=excluded.updated_at",
        values,
    )


def platform_account_counts(conn: sqlite3.Connection, *, owner_user_id: int | None = None) -> dict[str, int]:
    rows = conn.execute(
        "SELECT platform_id, COUNT(*) AS n FROM accounts WHERE archived_at IS NULL "
        "AND (? IS NULL OR owner_user_id=?) GROUP BY platform_id",
        (owner_user_id, owner_user_id),
    ).fetchall()
    return {row["platform_id"]: int(row["n"]) for row in rows}


# --------------------------------------------------------------------------- #
# accounts / credentials / schedules
# --------------------------------------------------------------------------- #
def create_account(
    conn: sqlite3.Connection,
    *,
    account_id: str,
    platform_id: str,
    label: str,
    auth_status: str = "UNCONFIGURED",
    enabled: bool = False,
    eligibility: str = "UNKNOWN",
    remote_subject_hash: str | None = None,
    owner_user_id: int | None = None,
) -> None:
    ts = now_ts()
    conn.execute(
        "INSERT INTO accounts(id, platform_id, label, remote_subject_hash, auth_status, enabled, "
        "live_enabled, eligibility, created_at, updated_at, archived_at, owner_user_id) "
        "VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, NULL, ?)",
        (account_id, platform_id, label, remote_subject_hash, auth_status, int(enabled),
         eligibility, ts, ts, owner_user_id),
    )


def get_account(conn: sqlite3.Connection, account_id: str) -> dict[str, Any] | None:
    return row_to_dict(conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone())


def get_account_by_label(conn: sqlite3.Connection, platform_id: str, label: str) -> dict[str, Any] | None:
    return row_to_dict(
        conn.execute(
            "SELECT * FROM accounts WHERE platform_id=? AND label=?", (platform_id, label)
        ).fetchone()
    )


def list_accounts(
    conn: sqlite3.Connection,
    *,
    platform_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
    cursor: tuple[int, str] | None = None,
    owner_user_id: int | None = None,
    include_shared: bool = False,
) -> tuple[list[dict[str, Any]], tuple[int, str] | None]:
    clauses = ["archived_at IS NULL"]
    params: list[Any] = []
    if owner_user_id is not None:
        # A normal user sees their own accounts plus the shared pool (owner NULL).
        if include_shared:
            clauses.append("(owner_user_id=? OR owner_user_id IS NULL)")
        else:
            clauses.append("owner_user_id=?")
        params.append(owner_user_id)
    if platform_id:
        clauses.append("platform_id=?")
        params.append(platform_id)
    if status:
        if status in {"UNCONFIGURED", "VALID", "EXPIRED", "REVOKED", "REVIEW"}:
            clauses.append("auth_status=?")
            params.append(status)
        elif status in {"UNKNOWN", "ELIGIBLE", "INELIGIBLE", "INACTIVE"}:
            clauses.append("eligibility=?")
            params.append(status)
        elif status in {"enabled", "disabled"}:
            clauses.append("enabled=?")
            params.append(1 if status == "enabled" else 0)
    if cursor:
        clauses.append("(created_at < ? OR (created_at = ? AND id < ?))")
        params.extend([cursor[0], cursor[0], cursor[1]])
    params.append(limit + 1)
    rows = conn.execute(
        "SELECT * FROM accounts WHERE " + " AND ".join(clauses) + " ORDER BY created_at DESC, id DESC LIMIT ?",
        params,
    ).fetchall()
    items = [dict(row) for row in rows[:limit]]
    next_cursor = None
    if len(rows) > limit and items:
        last = items[-1]
        next_cursor = (int(last["created_at"]), str(last["id"]))
    return items, next_cursor


def update_account(conn: sqlite3.Connection, account_id: str, **fields: Any) -> None:
    allowed = {
        "label",
        "enabled",
        "live_enabled",
        "auth_status",
        "eligibility",
        "remote_subject_hash",
        "archived_at",
        "updated_at",
    }
    sets = []
    params: list[Any] = []
    for key, value in fields.items():
        if key not in allowed:
            continue
        sets.append(f"{key}=?")
        params.append(int(value) if isinstance(value, bool) else value)
    if not sets:
        return
    if "updated_at" not in fields:
        sets.append("updated_at=?")
        params.append(now_ts())
    params.append(account_id)
    conn.execute(f"UPDATE accounts SET {', '.join(sets)} WHERE id=?", params)


def archive_account(conn: sqlite3.Connection, account_id: str) -> None:
    ts = now_ts()
    conn.execute(
        "UPDATE accounts SET archived_at=?, enabled=0, updated_at=? WHERE id=?",
        (ts, ts, account_id),
    )
    conn.execute("DELETE FROM credentials WHERE account_id=?", (account_id,))


def cancel_queued_jobs(
    conn: sqlite3.Connection, account_id: str, *, reason: str = "账号停用", actor: str = "system"
) -> int:
    rows = conn.execute(
        "SELECT id FROM jobs WHERE account_id=? AND state IN ('QUEUED','RETRY_WAIT')", (account_id,)
    ).fetchall()
    ts = now_ts()
    for row in rows:
        conn.execute(
            "UPDATE jobs SET state='CANCELLED', updated_at=?, completed_at=?, "
            "result_json=?, error_code='CANCELLED' WHERE id=? AND state IN ('QUEUED','RETRY_WAIT')",
            (
                ts,
                ts,
                json.dumps(
                    {
                        "outcome": "CANCELLED",
                        "eligibility": "UNKNOWN",
                        "unit": None,
                        "reward": None,
                        "balance": None,
                        "observed_at": None,
                        "evidence": "LOCAL",
                        "remote_activity_id": None,
                        "remote_receipt_id": None,
                        "live": False,
                        "contract_version": "internal-v1",
                        "safe_reason": reason,
                    },
                    ensure_ascii=False,
                ),
                row["id"],
            ),
        )
        audit(conn, "job.cancel", row["id"], f"reason={reason}", actor)
    return len(rows)


def upsert_credential(
    conn: sqlite3.Connection,
    *,
    account_id: str,
    key_id: str,
    ciphertext: bytes,
    format: str,
    version: int = 1,
    expires_at: int | None = None,
) -> None:
    conn.execute(
        "INSERT INTO credentials(account_id, key_id, ciphertext, format, expires_at, version, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(account_id) DO UPDATE SET key_id=excluded.key_id, ciphertext=excluded.ciphertext, "
        "format=excluded.format, expires_at=excluded.expires_at, version=excluded.version, "
        "updated_at=excluded.updated_at",
        (account_id, key_id, sqlite3.Binary(ciphertext), format, expires_at, version, now_ts()),
    )


def get_credential(conn: sqlite3.Connection, account_id: str) -> dict[str, Any] | None:
    return row_to_dict(
        conn.execute("SELECT * FROM credentials WHERE account_id=?", (account_id,)).fetchone()
    )


def delete_credential(conn: sqlite3.Connection, account_id: str) -> None:
    conn.execute("DELETE FROM credentials WHERE account_id=?", (account_id,))


def get_schedule(conn: sqlite3.Connection, account_id: str) -> dict[str, Any] | None:
    return row_to_dict(
        conn.execute("SELECT * FROM schedules WHERE account_id=?", (account_id,)).fetchone()
    )


def upsert_schedule(
    conn: sqlite3.Connection,
    *,
    account_id: str,
    timezone_name: str,
    local_time: str,
    fallback_time: str | None,
    window_start: str,
    window_end: str,
    enabled: bool,
) -> None:
    conn.execute(
        "INSERT INTO schedules(account_id, timezone, local_time, fallback_time, window_start, "
        "window_end, enabled, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(account_id) DO UPDATE SET timezone=excluded.timezone, "
        "local_time=excluded.local_time, fallback_time=excluded.fallback_time, "
        "window_start=excluded.window_start, window_end=excluded.window_end, "
        "enabled=excluded.enabled, updated_at=excluded.updated_at",
        (
            account_id,
            timezone_name,
            local_time,
            fallback_time,
            window_start,
            window_end,
            int(enabled),
            now_ts(),
        ),
    )


def list_enabled_schedules(conn: sqlite3.Connection, *, owner_user_id: int | None = None) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT s.*, a.platform_id, a.label, a.enabled AS account_enabled, a.archived_at "
        "FROM schedules s JOIN accounts a ON a.id=s.account_id "
        "WHERE s.enabled=1 AND a.enabled=1 AND a.archived_at IS NULL AND (? IS NULL OR a.owner_user_id=?)",
        (owner_user_id, owner_user_id),
    ).fetchall()
    return [dict(row) for row in rows]


# --------------------------------------------------------------------------- #
# jobs
# --------------------------------------------------------------------------- #
def find_job_by_dedup(conn: sqlite3.Connection, dedup_key: str) -> dict[str, Any] | None:
    return row_to_dict(conn.execute("SELECT * FROM jobs WHERE dedup_key=?", (dedup_key,)).fetchone())


# Dedup policy (rework R3): a repeated POST may reuse a job that is still alive.
# Terminal jobs are reused only for CHECKIN, whose "one success/in-progress job
# per account per business day" contract is kept; retryable terminal states free
# the dedup slot so a new job can be created for a real retry.
ACTIVE_JOB_STATES = frozenset(
    {"QUEUED", "RUNNING", "RECONCILE", "RETRY_WAIT", "WAIT_WINDOW"}
)
CHECKIN_SETTLED_STATES = frozenset({"SUCCESS", "ALREADY", "INELIGIBLE", "INACTIVE"})
EXPIRY_SAFE_REASON = "超过执行截止时间"


def dedup_reuses_job(operation: str, job: dict[str, Any]) -> bool:
    state = str(job["state"])
    if state in ACTIVE_JOB_STATES:
        return True
    return operation == "CHECKIN" and state in CHECKIN_SETTLED_STATES


def retire_dedup_key(conn: sqlite3.Connection, job: dict[str, Any]) -> None:
    """Free a terminal job's dedup_key without deleting its history.

    dedup_key is UNIQUE and frozen to `account|date|operation|mode`; appending a
    retirement suffix keeps the old row auditable and lets a retry insert the
    canonical key again.
    """
    conn.execute(
        "UPDATE jobs SET dedup_key=?, updated_at=? WHERE id=? AND dedup_key=?",
        (
            f"{job['dedup_key']}|retired:{job['id']}",
            now_ts(),
            job["id"],
            job["dedup_key"],
        ),
    )


def find_reusable_job(
    conn: sqlite3.Connection, *, dedup_key: str, operation: str
) -> dict[str, Any] | None:
    """Return an active/settled job for the key, retiring a retryable terminal one."""
    existing = find_job_by_dedup(conn, dedup_key)
    if existing is None:
        return None
    if dedup_reuses_job(operation, existing):
        return existing
    retire_dedup_key(conn, existing)
    return None


def create_job(
    conn: sqlite3.Connection,
    *,
    job_id: str,
    account_id: str,
    operation: str,
    business_date: str,
    dedup_key: str,
    source: str,
    mode: str = "LIVE",
    state: str = "QUEUED",
    due_at: int,
    deadline_at: int,
    trace_id: str,
    contract_version: str = "internal-v1",
    credential_version: int | None = None,
    error_code: str | None = None,
    completed_at: int | None = None,
    result_json: str | None = None,
) -> dict[str, Any]:
    ts = now_ts()
    conn.execute(
        "INSERT INTO jobs(id, account_id, operation, business_date, dedup_key, source, mode, state, "
        "due_at, deadline_at, lease_until, lease_owner, fence, attempts, contract_version, "
        "credential_version, created_at, updated_at, completed_at, error_code, result_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, 0, 0, ?, ?, ?, ?, ?, ?, ?)",
        (
            job_id,
            account_id,
            operation,
            business_date,
            dedup_key,
            source,
            mode,
            state,
            due_at,
            deadline_at,
            contract_version,
            credential_version,
            ts,
            ts,
            completed_at,
            error_code,
            result_json,
        ),
    )
    job = get_job(conn, job_id)
    assert job is not None
    return job


def get_job(conn: sqlite3.Connection, job_id: str, *, owner_user_id: int | None = None) -> dict[str, Any] | None:
    return row_to_dict(
        conn.execute(
            "SELECT j.*, a.label AS account_label, a.platform_id, a.archived_at AS account_archived_at, "
            "a.enabled AS account_enabled "
            "FROM jobs j JOIN accounts a ON a.id=j.account_id WHERE j.id=? "
            "AND (? IS NULL OR a.owner_user_id=?)",
            (job_id, owner_user_id, owner_user_id),
        ).fetchone()
    )


def list_jobs(
    conn: sqlite3.Connection,
    *,
    owner_user_id: int | None = None,
    date: str | None = None,
    platform_id: str | None = None,
    state: str | None = None,
    limit: int = 50,
    cursor: tuple[int, str] | None = None,
) -> tuple[list[dict[str, Any]], tuple[int, str] | None]:
    clauses = ["1=1"]
    params: list[Any] = []
    if owner_user_id is not None:
        clauses.append("a.owner_user_id=?")
        params.append(owner_user_id)
    if date:
        clauses.append("j.business_date=?")
        params.append(date)
    if platform_id:
        clauses.append("a.platform_id=?")
        params.append(platform_id)
    if state:
        clauses.append("j.state=?")
        params.append(state)
    if cursor:
        clauses.append("(j.created_at < ? OR (j.created_at = ? AND j.id < ?))")
        params.extend([cursor[0], cursor[0], cursor[1]])
    params.append(limit + 1)
    rows = conn.execute(
        "SELECT j.*, a.label AS account_label, a.platform_id FROM jobs j "
        "JOIN accounts a ON a.id=j.account_id WHERE "
        + " AND ".join(clauses)
        + " ORDER BY j.created_at DESC, j.id DESC LIMIT ?",
        params,
    ).fetchall()
    items = [dict(row) for row in rows[:limit]]
    next_cursor = None
    if len(rows) > limit and items:
        last = items[-1]
        next_cursor = (int(last["created_at"]), str(last["id"]))
    return items, next_cursor


def claim_next_job(
    conn: sqlite3.Connection,
    *,
    owner: str,
    now: int,
    lease_seconds: int = 120,
    paused: bool = False,
) -> dict[str, Any] | None:
    """Atomically lease one runnable job.

    While globally paused only RECONCILE may be claimed (an already sent write
    action may only be confirmed, never repeated).
    """
    runnable = "('RECONCILE')" if paused else "('QUEUED','RETRY_WAIT','RECONCILE')"
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            f"""
            UPDATE jobs SET state='RUNNING', lease_until=?, lease_owner=?, fence=fence+1,
                attempts=attempts+1, updated_at=?
            WHERE id = (
                SELECT j.id FROM jobs j
                JOIN accounts a ON a.id=j.account_id
                WHERE j.state IN {runnable}
                  AND j.due_at<=? AND j.deadline_at>?
                  AND a.archived_at IS NULL
                  AND (a.enabled=1 OR j.operation='VALIDATE')
                  AND NOT EXISTS (
                      SELECT 1 FROM jobs r WHERE r.account_id=j.account_id AND r.state='RUNNING'
                  )
                ORDER BY j.due_at, j.created_at LIMIT 1
            )
            RETURNING id, fence
            """,
            (now + lease_seconds, owner, now, now, now),
        ).fetchone()
        if row is None:
            conn.execute("COMMIT")
            return None
        conn.execute("COMMIT")
        return get_job(conn, row["id"])
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise


def update_job(conn: sqlite3.Connection, job_id: str, fence: int, **fields: Any) -> bool:
    allowed = {
        "state",
        "attempts",
        "due_at",
        "deadline_at",
        "lease_until",
        "lease_owner",
        "fence",
        "error_code",
        "result_json",
        "completed_at",
        "updated_at",
        "credential_version",
    }
    sets = []
    params: list[Any] = []
    for key, value in fields.items():
        if key not in allowed:
            continue
        sets.append(f"{key}=?")
        params.append(value)
    if not sets:
        return False
    sets.append("updated_at=?")
    params.append(now_ts())
    params.extend([job_id, fence])
    cur = conn.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id=? AND fence=?", params)
    return cur.rowcount > 0


def cancel_job(conn: sqlite3.Connection, job_id: str) -> tuple[str, bool]:
    """Return (state_after, cancelled). Only QUEUED is cancellable."""
    job = get_job(conn, job_id)
    if job is None:
        return "NOT_FOUND", False
    if job["state"] != "QUEUED":
        return job["state"], False
    ts = now_ts()
    result = {
        "outcome": "CANCELLED",
        "eligibility": "UNKNOWN",
        "unit": None,
        "reward": None,
        "balance": None,
        "observed_at": None,
        "evidence": "LOCAL",
        "remote_activity_id": None,
        "remote_receipt_id": None,
        "live": False,
        "contract_version": "internal-v1",
        "safe_reason": "已取消",
    }
    cur = conn.execute(
        "UPDATE jobs SET state='CANCELLED', updated_at=?, completed_at=?, error_code='CANCELLED', "
        "result_json=? WHERE id=? AND state='QUEUED'",
        (ts, ts, json.dumps(result, ensure_ascii=False), job_id),
    )
    return ("CANCELLED", cur.rowcount > 0) if cur.rowcount else (job["state"], False)


def reset_stale_leases(conn: sqlite3.Connection, at: int) -> list[str]:
    """Recover jobs whose worker died. SENT_UNKNOWN intents go to RECONCILE."""
    rows = conn.execute(
        "SELECT id, fence FROM jobs WHERE state='RUNNING' AND (lease_until IS NULL OR lease_until<?)",
        (at,),
    ).fetchall()
    recovered: list[str] = []
    for row in rows:
        sent = conn.execute(
            "SELECT 1 FROM claim_intents WHERE job_id=? AND state='SENT_UNKNOWN' LIMIT 1",
            (row["id"],),
        ).fetchone()
        target = "RECONCILE" if sent is not None else "QUEUED"
        conn.execute(
            "UPDATE jobs SET state=?, lease_until=NULL, lease_owner=NULL, fence=fence+1, updated_at=? "
            "WHERE id=? AND fence=?",
            (target, now_ts(), row["id"], row["fence"]),
        )
        recovered.append(row["id"])
    return recovered


def expire_overdue_jobs(conn: sqlite3.Connection, at: int) -> list[str]:
    """Expire QUEUED/RETRY_WAIT jobs whose deadline has passed (idempotent).

    Only unleased, non-RUNNING rows in the caller's writer transaction are
    touched; the fence + state + deadline guard makes a concurrent scan or
    execution a no-op. Every transition writes an EXPIRE phase and a result.
    """
    ts = now_ts()
    rows = conn.execute(
        "SELECT id, fence, attempts FROM jobs "
        "WHERE state IN ('QUEUED', 'RETRY_WAIT') AND deadline_at<=? "
        "AND (lease_until IS NULL OR lease_until<=?) "
        "ORDER BY due_at, created_at",
        (at, at),
    ).fetchall()
    result_json = json.dumps(
        {
            "outcome": "EXPIRED",
            "eligibility": "UNKNOWN",
            "unit": None,
            "reward": None,
            "balance": None,
            "observed_at": None,
            "evidence": "LOCAL",
            "remote_activity_id": None,
            "remote_receipt_id": None,
            "live": False,
            "contract_version": "internal-v1",
            "safe_reason": EXPIRY_SAFE_REASON,
        },
        ensure_ascii=False,
    )
    expired: list[str] = []
    for row in rows:
        cur = conn.execute(
            "UPDATE jobs SET state='EXPIRED', updated_at=?, completed_at=?, error_code='EXPIRED', "
            "result_json=?, lease_until=NULL, lease_owner=NULL "
            "WHERE id=? AND fence=? AND state IN ('QUEUED', 'RETRY_WAIT') AND deadline_at<=?",
            (ts, ts, result_json, row["id"], int(row["fence"]), at),
        )
        if cur.rowcount == 0:
            continue
        attempt_id = start_attempt(
            conn, job_id=row["id"], attempt_no=int(row["attempts"]), phase="EXPIRE"
        )
        finish_attempt(
            conn, attempt_id, safe_code="EXPIRED", safe_message=EXPIRY_SAFE_REASON
        )
        audit(conn, "job.expired", row["id"], f"safe_reason={EXPIRY_SAFE_REASON}", actor="scheduler")
        expired.append(row["id"])
    return expired


def count_jobs_for_day(conn: sqlite3.Connection, business_date: str) -> dict[str, int]:
    rows = conn.execute(
        "SELECT state, COUNT(*) AS n FROM jobs WHERE business_date=? GROUP BY state", (business_date,)
    ).fetchall()
    return {row["state"]: int(row["n"]) for row in rows}


def latest_checkin_completed_at(conn: sqlite3.Connection, account_id: str) -> int | None:
    row = conn.execute(
        "SELECT MAX(completed_at) AS ts FROM jobs WHERE account_id=? AND operation='CHECKIN' "
        "AND completed_at IS NOT NULL",
        (account_id,),
    ).fetchone()
    value = row["ts"] if row else None
    return int(value) if value is not None else None


def latest_job_for_operation(
    conn: sqlite3.Connection, account_id: str, operation: str
) -> dict[str, Any] | None:
    return row_to_dict(
        conn.execute(
            "SELECT * FROM jobs WHERE account_id=? AND operation=? ORDER BY created_at DESC LIMIT 1",
            (account_id, operation),
        ).fetchone()
    )


# --------------------------------------------------------------------------- #
# attempts / claim intents / drift
# --------------------------------------------------------------------------- #
def start_attempt(
    conn: sqlite3.Connection,
    *,
    job_id: str,
    attempt_no: int,
    phase: str,
) -> int:
    cur = conn.execute(
        "INSERT INTO attempts(job_id, attempt_no, phase, started_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(job_id, attempt_no, phase) DO UPDATE SET started_at=excluded.started_at",
        (job_id, attempt_no, phase, now_ts()),
    )
    if cur.lastrowid:
        return int(cur.lastrowid)
    row = conn.execute(
        "SELECT id FROM attempts WHERE job_id=? AND attempt_no=? AND phase=?",
        (job_id, attempt_no, phase),
    ).fetchone()
    return int(row["id"])


def finish_attempt(
    conn: sqlite3.Connection,
    attempt_id: int,
    *,
    http_status: int | None = None,
    safe_code: str | None = None,
    safe_message: str | None = None,
) -> None:
    conn.execute(
        "UPDATE attempts SET finished_at=?, http_status=?, safe_code=?, safe_message=? WHERE id=?",
        (now_ts(), http_status, safe_code, safe_message, attempt_id),
    )


def list_attempts(conn: sqlite3.Connection, job_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT attempt_no, phase, state, started_at, finished_at, http_status, safe_code, safe_message "
        "FROM (SELECT attempt_no, phase, "
        "CASE WHEN finished_at IS NULL THEN 'RUNNING' ELSE 'DONE' END AS state, "
        "started_at, finished_at, http_status, safe_code, safe_message, id FROM attempts WHERE job_id=?) "
        "ORDER BY attempt_no, id",
        (job_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def create_intent(
    conn: sqlite3.Connection,
    *,
    job_id: str,
    step: str,
    idempotency_key: str,
    remote_activity_id: str | None = None,
) -> dict[str, Any]:
    intent_id = new_intent_id()
    ts = now_ts()
    conn.execute(
        "INSERT INTO claim_intents(id, job_id, step, remote_activity_id, idempotency_key, state, "
        "created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'PREPARED', ?, ?)",
        (intent_id, job_id, step, remote_activity_id, idempotency_key, ts, ts),
    )
    return {
        "id": intent_id,
        "job_id": job_id,
        "step": step,
        "remote_activity_id": remote_activity_id,
        "idempotency_key": idempotency_key,
        "state": "PREPARED",
    }


def get_intent(conn: sqlite3.Connection, job_id: str, step: str) -> dict[str, Any] | None:
    return row_to_dict(
        conn.execute(
            "SELECT * FROM claim_intents WHERE job_id=? AND step=?", (job_id, step)
        ).fetchone()
    )


def set_intent_state(conn: sqlite3.Connection, intent_id: str, state: str) -> None:
    conn.execute(
        "UPDATE claim_intents SET state=?, updated_at=? WHERE id=?", (state, now_ts(), intent_id)
    )


def has_sent_unknown(conn: sqlite3.Connection, job_id: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM claim_intents WHERE job_id=? AND state='SENT_UNKNOWN' LIMIT 1", (job_id,)
        ).fetchone()
        is not None
    )


def add_drift_event(
    conn: sqlite3.Connection,
    *,
    drift_id: str,
    account_id: str,
    job_id: str | None,
    contract_version: str,
    fingerprint: str,
    safe_summary: str,
) -> None:
    conn.execute(
        "INSERT INTO drift_events(id, account_id, job_id, contract_version, fingerprint, "
        "safe_summary, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (drift_id, account_id, job_id, contract_version, fingerprint, safe_summary, now_ts()),
    )


def list_drift_events(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT d.*, a.platform_id, a.label AS account_label FROM drift_events d "
        "JOIN accounts a ON a.id=d.account_id ORDER BY d.created_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


# --------------------------------------------------------------------------- #
# rewards / balances
# --------------------------------------------------------------------------- #
def create_reward_event(
    conn: sqlite3.Connection,
    *,
    reward_id: str,
    job_id: str,
    platform_id: str,
    account_id: str,
    amount: str,
    unit: str,
    remote_receipt_hash: str | None,
    business_date: str,
    observed_at: int,
) -> None:
    conn.execute(
        "INSERT INTO reward_events(id, job_id, platform_id, account_id, amount, unit, "
        "remote_receipt_hash, business_date, observed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reward_id, job_id, platform_id, account_id, amount, unit, remote_receipt_hash, business_date, observed_at),
    )


def get_reward_for_job(conn: sqlite3.Connection, job_id: str) -> dict[str, Any] | None:
    return row_to_dict(conn.execute("SELECT * FROM reward_events WHERE job_id=?", (job_id,)).fetchone())


def count_rewards(conn: sqlite3.Connection, account_id: str, business_date: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM reward_events WHERE account_id=? AND business_date=?",
        (account_id, business_date),
    ).fetchone()
    return int(row["n"])


def insert_snapshot(
    conn: sqlite3.Connection,
    *,
    snapshot_id: str,
    account_id: str,
    unit: str,
    remaining: str | None,
    total: str | None,
    observed_at: int,
    completeness: str,
    source: str,
    job_id: str | None,
) -> None:
    conn.execute(
        "INSERT INTO balance_snapshots(id, account_id, unit, remaining, total, observed_at, "
        "completeness, source, job_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (snapshot_id, account_id, unit, remaining, total, observed_at, completeness, source, job_id),
    )


def insert_bucket(
    conn: sqlite3.Connection,
    *,
    snapshot_id: str,
    label: str,
    remote_bucket_key: str | None,
    remaining: str | None,
    total: str | None,
    expires_at: int | None,
) -> None:
    conn.execute(
        "INSERT INTO balance_buckets(snapshot_id, label, remote_bucket_key, remaining, total, expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (snapshot_id, label, remote_bucket_key, remaining, total, expires_at),
    )


def latest_snapshot(
    conn: sqlite3.Connection,
    account_id: str,
    *,
    only_source: str | None = "LIVE",
) -> dict[str, Any] | None:
    query = "SELECT * FROM balance_snapshots WHERE account_id=?"
    params: list[Any] = [account_id]
    if only_source is not None:
        query += " AND source=?"
        params.append(only_source)
    query += " ORDER BY observed_at DESC, rowid DESC LIMIT 1"
    return row_to_dict(conn.execute(query, params).fetchone())


def list_buckets(conn: sqlite3.Connection, snapshot_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM balance_buckets WHERE snapshot_id=? ORDER BY id", (snapshot_id,)
    ).fetchall()
    return [dict(row) for row in rows]


def list_latest_snapshots(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT s.*, a.platform_id, a.label AS account_label, p.unit AS platform_unit "
        "FROM accounts a "
        "JOIN platforms p ON p.id=a.platform_id "
        "JOIN balance_snapshots s ON s.id = ("
        "  SELECT s2.id FROM balance_snapshots s2 "
        "  WHERE s2.account_id=a.id AND s2.source='LIVE' "
        "  ORDER BY s2.observed_at DESC, s2.rowid DESC LIMIT 1) "
        "WHERE a.archived_at IS NULL "
        "ORDER BY a.created_at"
    ).fetchall()
    return [dict(row) for row in rows]


def history_snapshots(
    conn: sqlite3.Connection, account_id: str, from_ts: int, to_ts: int
) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM balance_snapshots WHERE account_id=? AND source='LIVE' "
        "AND observed_at>=? AND observed_at<=? "
        "ORDER BY observed_at",
        (account_id, from_ts, to_ts),
    ).fetchall()
    return [dict(row) for row in rows]


# --------------------------------------------------------------------------- #
# notification outbox
# --------------------------------------------------------------------------- #
def enqueue_notification(
    conn: sqlite3.Connection,
    *,
    dedup_key: str,
    kind: str,
    payload: dict[str, Any],
    due_at: int,
) -> str:
    existing = conn.execute(
        "SELECT id FROM notification_outbox WHERE dedup_key=?", (dedup_key,)
    ).fetchone()
    if existing:
        return str(existing["id"])
    outbox_id = new_outbox_id()
    conn.execute(
        "INSERT INTO notification_outbox(id, dedup_key, kind, payload_json, state, due_at, attempts, "
        "created_at) VALUES (?, ?, ?, ?, 'PENDING', ?, 0, ?)",
        (outbox_id, dedup_key, kind, json.dumps(payload, ensure_ascii=False), due_at, now_ts()),
    )
    return outbox_id


def claim_due_notification(
    conn: sqlite3.Connection, *, now: int, lease_seconds: int = 60
) -> dict[str, Any] | None:
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "UPDATE notification_outbox SET state='SENDING', lease_until=?, attempts=attempts+1 "
            "WHERE id = (SELECT id FROM notification_outbox WHERE state IN ('PENDING','RETRY') "
            "AND due_at<=? ORDER BY due_at LIMIT 1) RETURNING *",
            (now + lease_seconds, now),
        ).fetchone()
        conn.execute("COMMIT")
        return dict(row) if row else None
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise


def finish_notification(
    conn: sqlite3.Connection,
    outbox_id: str,
    *,
    state: str,
    due_at: int | None = None,
) -> None:
    if state == "SENT":
        conn.execute(
            "UPDATE notification_outbox SET state='SENT', sent_at=?, lease_until=NULL WHERE id=?",
            (now_ts(), outbox_id),
        )
    else:
        conn.execute(
            "UPDATE notification_outbox SET state=?, due_at=?, lease_until=NULL WHERE id=?",
            (state, due_at if due_at is not None else now_ts(), outbox_id),
        )


def get_outbox(conn: sqlite3.Connection, outbox_id: str) -> dict[str, Any] | None:
    return row_to_dict(
        conn.execute("SELECT * FROM notification_outbox WHERE id=?", (outbox_id,)).fetchone()
    )


def list_notification_outbox(
    conn: sqlite3.Connection,
    *,
    limit: int = 50,
    state: str | None = None,
) -> list[dict[str, Any]]:
    clauses = []
    params: list[Any] = []
    if state:
        clauses.append("state=?")
        params.append(state)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(limit)
    rows = conn.execute(
        "SELECT * FROM notification_outbox" + where + " ORDER BY created_at DESC, id DESC LIMIT ?",
        params,
    ).fetchall()
    return [dict(row) for row in rows]


# --------------------------------------------------------------------------- #
# announcements
# --------------------------------------------------------------------------- #
def create_announcement(
    conn: sqlite3.Connection,
    *,
    title: str,
    body: str,
    level: str = "info",
    pinned: bool = False,
    publish_at: int | None = None,
    expires_at: int | None = None,
) -> str:
    announcement_id = new_announcement_id()
    ts = now_ts()
    conn.execute(
        "INSERT INTO announcements(id, title, body, level, pinned, status, publish_at, "
        "published_at, expires_at, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, 'draft', ?, NULL, ?, ?, ?)",
        (
            announcement_id,
            title,
            body,
            level,
            1 if pinned else 0,
            publish_at,
            expires_at,
            ts,
            ts,
        ),
    )
    return announcement_id


def get_announcement(conn: sqlite3.Connection, announcement_id: str) -> dict[str, Any] | None:
    return row_to_dict(
        conn.execute("SELECT * FROM announcements WHERE id=?", (announcement_id,)).fetchone()
    )


def list_announcements(
    conn: sqlite3.Connection,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    clauses = []
    params: list[Any] = []
    if status:
        clauses.append("LOWER(status)=?")
        params.append(status.lower())
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.extend([limit, offset])
    rows = conn.execute(
        "SELECT * FROM announcements" + where
        + " ORDER BY pinned DESC, created_at DESC, id DESC LIMIT ? OFFSET ?",
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def count_announcements(conn: sqlite3.Connection, *, status: str | None = None) -> int:
    clauses = []
    params: list[Any] = []
    if status:
        clauses.append("LOWER(status)=?")
        params.append(status.lower())
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return int(
        conn.execute("SELECT COUNT(*) FROM announcements" + where, params).fetchone()[0]
    )


def update_announcement(
    conn: sqlite3.Connection, announcement_id: str, **fields: Any
) -> bool:
    allowed = {"title", "body", "level", "pinned", "publish_at", "expires_at"}
    sets = []
    params: list[Any] = []
    for key, value in fields.items():
        if key not in allowed:
            continue
        sets.append(f"{key}=?")
        params.append(int(value) if isinstance(value, bool) else value)
    if not sets:
        return False
    sets.append("updated_at=?")
    params.append(now_ts())
    params.append(announcement_id)
    cursor = conn.execute(
        "UPDATE announcements SET " + ", ".join(sets) + " WHERE id=?", params
    )
    return cursor.rowcount > 0


def publish_announcement(conn: sqlite3.Connection, announcement_id: str) -> bool:
    ts = now_ts()
    cursor = conn.execute(
        "UPDATE announcements SET status='published', "
        "published_at=COALESCE(published_at, ?), updated_at=? WHERE id=?",
        (ts, ts, announcement_id),
    )
    return cursor.rowcount > 0


def offline_announcement(conn: sqlite3.Connection, announcement_id: str) -> bool:
    ts = now_ts()
    cursor = conn.execute(
        "UPDATE announcements SET status='offline', updated_at=? WHERE id=?",
        (ts, announcement_id),
    )
    return cursor.rowcount > 0


def delete_announcement(conn: sqlite3.Connection, announcement_id: str) -> bool:
    cursor = conn.execute("DELETE FROM announcements WHERE id=?", (announcement_id,))
    return cursor.rowcount > 0


def list_online_announcements(
    conn: sqlite3.Connection, *, now: int | None = None
) -> list[dict[str, Any]]:
    at = now if now is not None else now_ts()
    rows = conn.execute(
        "SELECT * FROM announcements WHERE LOWER(status)='published' "
        "AND (publish_at IS NULL OR publish_at<=?) "
        "AND (expires_at IS NULL OR expires_at>?) "
        "ORDER BY pinned DESC, published_at DESC, id DESC",
        (at, at),
    ).fetchall()
    return [dict(row) for row in rows]


# --------------------------------------------------------------------------- #
# notification channels (item 20)
# --------------------------------------------------------------------------- #
def create_notification_channel(
    conn: sqlite3.Connection,
    *,
    channel: str,
    name: str,
    enabled: bool = True,
    events: list[str] | None = None,
    config: dict[str, Any] | None = None,
    secret_ciphertext: bytes | None = None,
    channel_id: str | None = None,
) -> str:
    channel_id = channel_id or new_channel_id()
    ts = now_ts()
    conn.execute(
        "INSERT INTO notification_channels(id, channel, name, enabled, events_json, "
        "config_json, secret_ciphertext, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            channel_id,
            channel,
            name,
            1 if enabled else 0,
            json.dumps(events or [], ensure_ascii=False),
            json.dumps(config or {}, ensure_ascii=False),
            secret_ciphertext,
            ts,
            ts,
        ),
    )
    return channel_id


def get_notification_channel(conn: sqlite3.Connection, channel_id: str) -> dict[str, Any] | None:
    return row_to_dict(
        conn.execute(
            "SELECT * FROM notification_channels WHERE id=?", (channel_id,)
        ).fetchone()
    )


def list_notification_channels(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM notification_channels ORDER BY created_at ASC, id ASC"
    ).fetchall()
    return [dict(row) for row in rows]


def list_enabled_notification_channels(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM notification_channels WHERE enabled=1 ORDER BY created_at ASC, id ASC"
    ).fetchall()
    return [dict(row) for row in rows]


def update_notification_channel(
    conn: sqlite3.Connection, channel_id: str, **fields: Any
) -> bool:
    allowed = {
        "channel",
        "name",
        "enabled",
        "events_json",
        "config_json",
        "secret_ciphertext",
    }
    sets = []
    params: list[Any] = []
    for key, value in fields.items():
        if key not in allowed:
            continue
        sets.append(f"{key}=?")
        params.append(int(value) if isinstance(value, bool) else value)
    if not sets:
        return False
    sets.append("updated_at=?")
    params.append(now_ts())
    params.append(channel_id)
    cursor = conn.execute(
        "UPDATE notification_channels SET " + ", ".join(sets) + " WHERE id=?",
        params,
    )
    return cursor.rowcount > 0


def delete_notification_channel(conn: sqlite3.Connection, channel_id: str) -> bool:
    cursor = conn.execute(
        "DELETE FROM notification_channels WHERE id=?", (channel_id,)
    )
    return cursor.rowcount > 0


# --------------------------------------------------------------------------- #
# audit
# --------------------------------------------------------------------------- #
def audit(
    conn: sqlite3.Connection,
    action: str,
    target_id: str | None,
    safe_detail: str,
    actor: str = "admin",
) -> None:
    from ..core.redaction import mask_id, redact_text

    conn.execute(
        "INSERT INTO audit_log(action, target_id, safe_detail, actor, ts) VALUES (?, ?, ?, ?, ?)",
        (action, mask_id(target_id), redact_text(safe_detail, max_length=300), actor, now_ts()),
    )


def list_audit(conn: sqlite3.Connection, limit: int = 100) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM audit_log ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
    return [dict(row) for row in rows]


# --------------------------------------------------------------------------- #
# M21d: read-only aggregates for the home overview
# --------------------------------------------------------------------------- #
def account_counts_for_summary(conn: sqlite3.Connection, *, owner_user_id: int | None = None) -> dict[str, int]:
    """Account totals for the page; archived rows never hide in ``total``.

    ``total`` is what the account page renders (non-archived), ``all`` is the
    historical row count, and ``archived`` is kept beside it so the history is
    still visible without being mixed into the current total.
    """
    row = conn.execute(
        "SELECT COUNT(*) AS all_rows, "
        "COALESCE(SUM(CASE WHEN archived_at IS NULL THEN 1 ELSE 0 END), 0) AS total, "
        "COALESCE(SUM(CASE WHEN archived_at IS NOT NULL THEN 1 ELSE 0 END), 0) AS archived, "
        "COALESCE(SUM(CASE WHEN archived_at IS NULL AND enabled=1 THEN 1 ELSE 0 END), 0) AS enabled "
        "FROM accounts WHERE (? IS NULL OR owner_user_id=?)",
        (owner_user_id, owner_user_id),
    ).fetchone()
    return {
        "total": int(row["total"]),
        "enabled": int(row["enabled"]),
        "archived": int(row["archived"]),
        "all": int(row["all_rows"]),
    }


def checkin_rollup_for_date(
    conn: sqlite3.Connection, business_date: str, *, owner_user_id: int | None = None
) -> list[dict[str, Any]]:
    """One row per non-archived account with its latest CHECKIN state for a day.

    The latest job (not the count of jobs) decides "signed today", so a retry
    that failed and then succeeded is one account, not two. The account's
    stored ``business_date`` is the date its own timezone produced when the job
    was created.
    """
    rows = conn.execute(
        "SELECT a.id AS account_id, a.label AS account_label, a.platform_id, "
        "a.enabled, a.auth_status, a.eligibility, "
        "p.evidence AS platform_evidence, p.manual_only, "
        "s.enabled AS schedule_enabled, s.timezone AS schedule_timezone, "
        "(SELECT j.state FROM jobs j "
        " WHERE j.account_id=a.id AND j.operation='CHECKIN' AND j.business_date=? "
        " ORDER BY j.created_at DESC, j.rowid DESC LIMIT 1) AS latest_state "
        "FROM accounts a "
        "JOIN platforms p ON p.id=a.platform_id "
        "LEFT JOIN schedules s ON s.account_id=a.id "
        "WHERE a.archived_at IS NULL AND (? IS NULL OR a.owner_user_id=?) "
        "ORDER BY a.created_at, a.id",
        (business_date, owner_user_id, owner_user_id),
    ).fetchall()
    return [dict(row) for row in rows]


def job_state_counts_for_day(
    conn: sqlite3.Connection, business_date: str, *, owner_user_id: int | None = None
) -> dict[str, int]:
    """Job counts for a business date, excluding jobs of archived accounts."""
    rows = conn.execute(
        "SELECT j.state, COUNT(*) AS n FROM jobs j "
        "JOIN accounts a ON a.id=j.account_id "
        "WHERE j.business_date=? AND a.archived_at IS NULL AND (? IS NULL OR a.owner_user_id=?) "
        "GROUP BY j.state",
        (business_date, owner_user_id, owner_user_id),
    ).fetchall()
    return {row["state"]: int(row["n"]) for row in rows}


def latest_snapshots_for_summary(conn: sqlite3.Connection, *, owner_user_id: int | None = None) -> list[dict[str, Any]]:
    """Latest LIVE snapshot of every enabled, non-archived account.

    Disabled and archived accounts are not part of the managed balance view;
    the service then drops platforms without a verified adapter so a legacy or
    synthetic row cannot leak into the total.
    """
    rows = conn.execute(
        "SELECT s.*, a.platform_id, a.label AS account_label, "
        "p.unit AS platform_unit, p.evidence AS platform_evidence "
        "FROM balance_snapshots s "
        "JOIN accounts a ON a.id=s.account_id "
        "JOIN platforms p ON p.id=a.platform_id "
        "WHERE a.archived_at IS NULL AND (? IS NULL OR a.owner_user_id=?) AND a.enabled=1 "
        "  AND s.source='LIVE' "
        "  AND s.id = ("
        "    SELECT s2.id FROM balance_snapshots s2 "
        "    WHERE s2.account_id=s.account_id AND s2.source='LIVE' "
        "    ORDER BY s2.observed_at DESC, s2.rowid DESC LIMIT 1) "
        "ORDER BY a.created_at, a.id",
        (owner_user_id, owner_user_id),
    ).fetchall()
    return [dict(row) for row in rows]


def open_incident_jobs_for_summary(
    conn: sqlite3.Connection, since_ts: int, limit: int = 20, *, owner_user_id: int | None = None
) -> list[dict[str, Any]]:
    """Still-current AUTH_REQUIRED/NEEDS_HUMAN jobs for active accounts.

    Only the latest job of each (account, operation) is considered, so an
    incident that a later successful job resolved is not shown again.
    """
    rows = conn.execute(
        "SELECT j.id, j.state, j.operation, j.account_id, j.updated_at, "
        "a.label AS account_label, a.platform_id "
        "FROM jobs j JOIN accounts a ON a.id=j.account_id "
        "WHERE j.state IN ('AUTH_REQUIRED','NEEDS_HUMAN') AND j.updated_at>=? "
        "  AND a.archived_at IS NULL AND (? IS NULL OR a.owner_user_id=?) AND a.enabled=1 "
        "  AND j.id = ("
        "    SELECT j2.id FROM jobs j2 "
        "    WHERE j2.account_id=j.account_id AND j2.operation=j.operation "
        "    ORDER BY j2.created_at DESC, j2.rowid DESC LIMIT 1) "
        "ORDER BY j.updated_at DESC LIMIT ?",
        (since_ts, owner_user_id, owner_user_id, limit),
    ).fetchall()
    return [dict(row) for row in rows]


def drift_events_for_summary(
    conn: sqlite3.Connection, limit: int = 20, *, owner_user_id: int | None = None
) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT d.*, a.platform_id, a.label AS account_label "
        "FROM drift_events d JOIN accounts a ON a.id=d.account_id "
        "WHERE a.archived_at IS NULL AND (? IS NULL OR a.owner_user_id=?) AND a.enabled=1 "
        "ORDER BY d.created_at DESC LIMIT ?",
        (owner_user_id, owner_user_id, limit),
    ).fetchall()
    return [dict(row) for row in rows]


def expiring_buckets_for_summary(
    conn: sqlite3.Connection, from_ts: int, to_ts: int, limit: int = 20, *, owner_user_id: int | None = None
) -> list[dict[str, Any]]:
    """Buckets expiring soon from each active account's latest LIVE snapshot."""
    rows = conn.execute(
        "SELECT b.id, b.label, b.expires_at, s.account_id, "
        "a.platform_id, a.label AS account_label "
        "FROM balance_buckets b "
        "JOIN balance_snapshots s ON s.id=b.snapshot_id "
        "JOIN accounts a ON a.id=s.account_id "
        "WHERE b.expires_at IS NOT NULL AND b.expires_at BETWEEN ? AND ? "
        "  AND a.archived_at IS NULL AND (? IS NULL OR a.owner_user_id=?) AND a.enabled=1 "
        "  AND s.id = ("
        "    SELECT s2.id FROM balance_snapshots s2 "
        "    WHERE s2.account_id=s.account_id AND s2.source='LIVE' "
        "    ORDER BY s2.observed_at DESC, s2.rowid DESC LIMIT 1) "
        "ORDER BY b.expires_at LIMIT ?",
        (from_ts, to_ts, owner_user_id, owner_user_id, limit),
    ).fetchall()
    return [dict(row) for row in rows]


def count_jobs(
    conn: sqlite3.Connection,
    *,
    owner_user_id: int | None = None,
    date: str | None = None,
    platform_id: str | None = None,
    state: str | None = None,
) -> int:
    """Count jobs matching the same filters as ``list_jobs`` (cursor ignored)."""
    clauses = ["1=1"]
    params: list[Any] = []
    needs_accounts = owner_user_id is not None or bool(platform_id)
    if owner_user_id is not None:
        clauses.append("a.owner_user_id=?")
        params.append(owner_user_id)
    if date:
        clauses.append("j.business_date=?")
        params.append(date)
    if platform_id:
        clauses.append("a.platform_id=?")
        params.append(platform_id)
    if state:
        clauses.append("j.state=?")
        params.append(state)
    source = "FROM jobs j JOIN accounts a ON a.id=j.account_id" if needs_accounts else "FROM jobs j"
    row = conn.execute(
        "SELECT COUNT(*) AS n " + source + " WHERE " + " AND ".join(clauses),
        params,
    ).fetchone()
    return int(row["n"])


# --------------------------------------------------------------------------- #
# cursors
# --------------------------------------------------------------------------- #
def encode_cursor(created_at: int, row_id: str) -> str:
    raw = f"{created_at}:{row_id}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_cursor(value: str | None) -> tuple[int, str] | None:
    if not value:
        return None
    try:
        raw = base64.urlsafe_b64decode(value.encode("ascii")).decode("utf-8")
        ts_part, row_id = raw.split(":", 1)
        return int(ts_part), row_id
    except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
        raise ValueError("invalid cursor") from exc
