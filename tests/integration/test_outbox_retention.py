from __future__ import annotations

from app.core.clock import now_ts
from app.db import repositories as repo
from app.services import outbox, retention
from tests.helpers import account_map, run_all_jobs


def test_outbox_none_mode_marks_sent_without_external_call(authed):
    client = authed
    db = client.app.state.db
    with db.write() as conn:
        outbox_id = repo.enqueue_notification(
            conn,
            dedup_key="test:none-mode",
            kind="test",
            payload={"text": "测试通知", "kind": "test"},
            due_at=now_ts(),
        )
    assert outbox.process_due(db, client.app.state.settings) == 1
    with db.read() as conn:
        row = repo.get_outbox(conn, outbox_id)
    assert row["state"] == "SENT"
    assert row["sent_at"] is not None


def test_retention_only_removes_old_terminal_jobs(authed):
    client = authed
    account_id = account_map(client)["测试-MiniMax-1"]["id"]
    old_job = client.post("/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}).json()["job_ids"][0]
    run_all_jobs(client.app)
    db = client.app.state.db
    old_ts = now_ts() - 40 * 86400
    with db.write() as conn:
        conn.execute(
            "UPDATE jobs SET completed_at=?, created_at=?, updated_at=? WHERE id=?",
            (old_ts, old_ts, old_ts, old_job),
        )
    removed = retention.run_retention(db, 30)
    assert removed == 1
    with db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM jobs WHERE id=?", (old_job,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM attempts WHERE job_id=?", (old_job,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM reward_events WHERE job_id=?", (old_job,)).fetchone()[0] == 0
