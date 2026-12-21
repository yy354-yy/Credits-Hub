from __future__ import annotations

from datetime import datetime, timezone

from app.core.clock import to_iso
from app.services.scheduler import scan_schedules


def _ts(*args) -> int:
    return int(datetime(*args, tzinfo=timezone.utc).timestamp())


def test_schedule_scan_creates_one_job_per_account_and_is_dedup_safe(client):
    db = client.app.state.db
    inside_window = _ts(2026, 12, 16, 2, 30)  # 10:30 Asia/Shanghai
    created = scan_schedules(db, now=inside_window)
    assert len(created) == 10
    again = scan_schedules(db, now=inside_window + 60)
    assert again == []
    with db.read() as conn:
        rows = conn.execute(
            "SELECT account_id, business_date, state, dedup_key FROM jobs WHERE operation='CHECKIN'"
        ).fetchall()
    assert len(rows) == 10
    assert {row["business_date"] for row in rows} == {"2026-12-16"}
    assert {row["state"] for row in rows} == {"QUEUED"}
    assert len({row["dedup_key"] for row in rows}) == 10


def test_schedule_scan_marks_missed_window_expired(client):
    db = client.app.state.db
    after_window = _ts(2026, 12, 16, 15, 30)  # 23:30 Asia/Shanghai
    created = scan_schedules(db, now=after_window)
    assert len(created) == 10
    with db.read() as conn:
        rows = conn.execute("SELECT state, completed_at FROM jobs").fetchall()
    assert {row["state"] for row in rows} == {"EXPIRED"}
    assert all(row["completed_at"] is not None for row in rows)

    # next day's window is not back-filled from a missed day
    next_day = _ts(2026, 12, 17, 2, 30)
    created_next = scan_schedules(db, now=next_day)
    assert len(created_next) == 10
