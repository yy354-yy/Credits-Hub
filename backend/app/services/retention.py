"""Retention: remove only old terminal records, in foreign-key order."""
from __future__ import annotations

from ..core.clock import now_ts
from ..db.connection import Database

TERMINAL = (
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
)


def run_retention(
    db: Database, retention_days: int, *, usage_retention_days: int = 90
) -> int:
    cutoff = now_ts() - max(30, int(retention_days)) * 86400
    removed = 0
    with db.write() as conn:
        jobs = conn.execute(
            "SELECT id FROM jobs WHERE state IN ("
            + ",".join("?" for _ in TERMINAL)
            + ") AND completed_at IS NOT NULL AND completed_at<?",
            (*TERMINAL, cutoff),
        ).fetchall()
        for row in jobs:
            job_id = row["id"]
            snapshot_ids = [
                r["id"]
                for r in conn.execute(
                    "SELECT id FROM balance_snapshots WHERE job_id=?", (job_id,)
                ).fetchall()
            ]
            for snapshot_id in snapshot_ids:
                conn.execute("DELETE FROM balance_buckets WHERE snapshot_id=?", (snapshot_id,))
            conn.execute("DELETE FROM balance_snapshots WHERE job_id=?", (job_id,))
            conn.execute("DELETE FROM attempts WHERE job_id=?", (job_id,))
            conn.execute("DELETE FROM claim_intents WHERE job_id=?", (job_id,))
            conn.execute("DELETE FROM drift_events WHERE job_id=?", (job_id,))
            conn.execute("DELETE FROM reward_events WHERE job_id=?", (job_id,))
            conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))
            removed += 1
        conn.execute("DELETE FROM audit_log WHERE ts<?", (now_ts() - 90 * 86400,))
        conn.execute(
            "DELETE FROM notification_outbox WHERE state='SENT' AND sent_at<?",
            (now_ts() - 90 * 86400,),
        )
    # Gateway usage cleanup is batched in its own short transactions so a large
    # history delete never holds the write lock for long.
    from . import users

    users.purge_usage(db, max(1, int(usage_retention_days)))
    return removed
