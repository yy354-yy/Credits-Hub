from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.errors import ConfigError
from app.db.connection import Database
from app.db.migrate import LATEST_VERSION, migrate, schema_version


def test_migrations_are_idempotent_and_set_pragmas(settings):
    db = Database(settings.db_path)
    assert migrate(db) == LATEST_VERSION
    assert migrate(db) == LATEST_VERSION
    with db.read() as conn:
        assert schema_version(conn) == LATEST_VERSION
        assert conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == LATEST_VERSION
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"


def test_foreign_keys_are_enforced(settings):
    db = Database(settings.db_path)
    migrate(db)
    with pytest.raises(sqlite3.IntegrityError):
        with db.write() as conn:
            conn.execute(
                "INSERT INTO accounts(id, platform_id, label, auth_status, enabled, live_enabled, "
                "eligibility, created_at, updated_at) VALUES ('acct-x', 'missing', 'x', "
                "'UNCONFIGURED', 0, 0, 'UNKNOWN', 1, 1)"
            )


def test_schema_version_mismatch_is_reported(settings):
    db = Database(settings.db_path)
    migrate(db)
    with db.write() as conn:
        conn.execute("INSERT INTO schema_version(version, applied_at) VALUES (99, 1)")
    with pytest.raises(ConfigError):
        migrate(db)


def test_live_only_migration_degrades_unintegrated_platform_rows(settings):
    db = Database(settings.db_path)
    migrate(db)
    with db.write() as conn:
        # migrate() 现在会把整份 manifest 落库（含 minimax_cn），所以这里用
        # REPLACE 覆盖成「未接入 + 伪造能力」的坏行，再让 003 去降级它。
        conn.execute(
            "INSERT OR REPLACE INTO platforms(id, display_name, region, unit, contract_version, "
            "evidence, approval_ref, capability_json, live_enabled, manual_only, updated_at, "
            "login_methods_json) "
            "VALUES ('minimax_cn', 'MiniMax', 'CN', 'p', 'internal-v1', 'SYNTHETIC', "
            "NULL, '[\"BALANCE_READ\"]', 1, 0, 1, '[]')"
        )
        sql = (
            Path(__file__).resolve().parents[2]
            / "backend"
            / "app"
            / "migrations"
            / "003_live_only_platforms.sql"
        ).read_text(encoding="utf-8")
        conn.execute(sql)
    with db.read() as conn:
        row = conn.execute(
            "SELECT capability_json, live_enabled FROM platforms WHERE id='minimax_cn'"
        ).fetchone()
    assert row["capability_json"] == "[]"
    assert row["live_enabled"] == 0
