from __future__ import annotations

import logging

from app.core.clock import now_ts
from app.db.connection import Database
from app.db.migrate import migrate
from app.services import retention, users
from tests.helpers import make_client, prepare


def _usage_row(key_id, created_at):
    return (
        key_id, 1, "workbuddy", None, "auto", "openai", 200, 10, 5, 100, 0, created_at
    )


def test_migration_008_creates_perf_indexes_and_drops_duplicate_owner_index(settings):
    db = Database(settings.db_path)
    migrate(db)
    with db.read() as conn:
        names = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
    assert {
        "ix_gateway_usage_account_cover",
        "ix_gateway_usage_user_id_desc",
        "ix_gateway_usage_created_at",
        "ix_jobs_state_created",
        "ix_jobs_account_created",
        "ix_jobs_created_id",
        "ix_jobs_account_running",
        "ix_balance_buckets_snapshot",
    } <= names
    assert "ix_accounts_owner" in names
    assert "idx_accounts_owner" not in names


def test_purge_usage_deletes_in_batches(settings):
    prepare(settings, seed=False)
    db = Database(settings.db_path)
    now = now_ts()
    old = now - 100 * 86400
    with db.write() as conn:
        conn.executemany(
            "INSERT INTO gateway_usage(key_id, user_id, channel, account_id, model, endpoint, "
            "status, tokens_in, tokens_out, ms, stream, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            [_usage_row(None, old + i) for i in range(5)] + [_usage_row(None, now - 86400)],
        )
    assert users.purge_usage(db, 90, batch_size=2) == 5
    with db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM gateway_usage").fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM gateway_usage WHERE created_at<?", (old + 10,)
        ).fetchone()[0] == 0


def test_run_retention_purges_old_gateway_usage_by_default_90_days(settings):
    prepare(settings, seed=False)
    db = Database(settings.db_path)
    now = now_ts()
    with db.write() as conn:
        conn.executemany(
            "INSERT INTO gateway_usage(key_id, user_id, channel, account_id, model, endpoint, "
            "status, tokens_in, tokens_out, ms, stream, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                _usage_row(None, now - 100 * 86400),
                _usage_row(None, now - 10 * 86400),
            ],
        )
    assert retention.run_retention(db, 30) == 0
    with db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM gateway_usage").fetchone()[0] == 1


def test_static_cache_headers_and_gzip(settings):
    static = settings.static_dir
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html><body>hub-spa</body></html>", encoding="utf-8")
    (static / "assets" / "app.js").write_text("console.log('hub');\n" * 800, encoding="utf-8")
    prepare(settings, seed=False)
    with make_client(settings) as client:
        root = client.get("/")
        assert root.status_code == 200
        assert root.headers["cache-control"] == "no-cache"
        fallback = client.get("/accounts")
        assert fallback.status_code == 200
        assert fallback.headers["cache-control"] == "no-cache"
        asset = client.get("/assets/app.js")
        assert asset.status_code == 200
        assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"
        compressed = client.get("/assets/app.js", headers={"Accept-Encoding": "gzip"})
        assert compressed.status_code == 200
        assert compressed.headers.get("content-encoding") == "gzip"


def test_health_trace_logs_are_debug_but_normal_requests_keep_fields(settings, caplog):
    prepare(settings, seed=False)
    with make_client(settings) as client:
        with caplog.at_level(logging.INFO, logger="hub.http"):
            caplog.clear()
            assert client.get("/health/live").status_code == 200
            assert "/health/live" not in caplog.text
            assert client.get("/api/v1/not-a-route").status_code == 404
        assert "/api/v1/not-a-route" in caplog.text
        assert "'method': 'GET'" in caplog.text
        assert "'status': '404'" in caplog.text
        assert "'duration_ms'" in caplog.text
