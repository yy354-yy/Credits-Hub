"""Application-owned sequential migrations (no Alembic)."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from ..core.clock import now_ts
from ..core.errors import ConfigError
from .connection import Database

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
LATEST_VERSION = 12
_LATEST_VERSION = LATEST_VERSION


def _announcements_compat_sql(conn: sqlite3.Connection) -> str:
    """Upgrade an old (pre-canonical) announcements table in place.

    Databases created by the earlier 009 build have ``content``/``important``/
    uppercase statuses and may lack ``publish_at``; upgrade them preserving
    existing rows before 010 runs. Fresh databases already have the canonical
    shape from 009, so this is a no-op for them.
    """
    columns = {row[1] for row in conn.execute("PRAGMA table_info(announcements)")}
    if not columns:
        return ""
    statements: list[str] = []
    if "body" not in columns and "content" in columns:
        publish_expr = "publish_at" if "publish_at" in columns else "NULL"
        if "published_at" in columns:
            published_expr = "published_at"
        else:
            published_expr = (
                "CASE WHEN LOWER(status)='published' "
                f"THEN COALESCE({publish_expr}, updated_at) ELSE NULL END"
            )
        expires_expr = "expires_at" if "expires_at" in columns else "NULL"
        created_expr = "created_at" if "created_at" in columns else "updated_at"
        statements.append(
            f"""
            ALTER TABLE announcements RENAME TO announcements_legacy;
            CREATE TABLE announcements (
                id           TEXT PRIMARY KEY,
                title        TEXT NOT NULL,
                body         TEXT NOT NULL,
                level        TEXT NOT NULL DEFAULT 'info'
                    CHECK (level IN ('info', 'warning', 'critical')),
                pinned       INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
                status       TEXT NOT NULL DEFAULT 'draft'
                    CHECK (status IN ('draft', 'published', 'offline')),
                publish_at   INTEGER,
                published_at INTEGER,
                expires_at   INTEGER,
                created_at   INTEGER NOT NULL,
                updated_at   INTEGER NOT NULL
            );
            INSERT INTO announcements(
                id, title, body, level, pinned, status, publish_at,
                published_at, expires_at, created_at, updated_at
            )
            SELECT
                id,
                title,
                content,
                CASE
                    WHEN LOWER(level) IN ('info', 'warning', 'critical') THEN LOWER(level)
                    WHEN LOWER(level) = 'important' THEN 'critical'
                    ELSE 'info'
                END,
                pinned,
                CASE LOWER(status)
                    WHEN 'published' THEN 'published'
                    WHEN 'offline' THEN 'offline'
                    ELSE 'draft'
                END,
                {publish_expr},
                {published_expr},
                {expires_expr},
                {created_expr},
                updated_at
            FROM announcements_legacy;
            DROP TABLE announcements_legacy;
            """
        )
        columns = {
            "id",
            "title",
            "body",
            "level",
            "pinned",
            "status",
            "publish_at",
            "published_at",
            "expires_at",
            "created_at",
            "updated_at",
        }
    if "publish_at" not in columns:
        statements.append("ALTER TABLE announcements ADD COLUMN publish_at INTEGER;")
    return "\n".join(statements)


def _sync_platforms(conn: sqlite3.Connection) -> None:
    """Mirror the code manifest into ``platforms`` (idempotent).

    The audit found rows still carrying ``evidence=SYNTHETIC`` and an empty
    ``capability_json``; the API renders those verbatim, so every migrate()
    (CLI, startup, test fixture) realigns the catalog here.
    """
    from ..adapters.manifest import CONTRACT_VERSION, PLATFORMS, is_forwardable

    for platform in PLATFORMS:
        platform_id = platform["platform_id"]
        # A platform is "integrated" when the manifest advertises a real
        # capability for it: WorkBuddy/Qoder/TRAE (check-in) and MiniMax
        # (VALIDATE only). Manual-only and empty platforms stay off, so a
        # human-reminder platform never fires an automatic call.
        integrated = bool(platform["capabilities"]) and not platform["manual_only"]
        if integrated:
            evidence = "LIVE"
        elif platform["manual_only"]:
            evidence = "MANUAL_ONLY"
        else:
            evidence = "NOT_INTEGRATED"
        # live_enabled 表示"允许真实执行"。真正的读写能力（签到状态/领取/余额）
        # 才打开；只做文本转发或只有 VALIDATE 的通道（如 zhima_cn）保持关闭，
        # 否则「设置」页会把它读成"已许可写入"。
        # M23：判据从「必须 CHECKIN_CLAIM」放宽为「除 VALIDATE 之外还有真实能力」，
        # 这样只有签到状态可读的 MiniMax 国际版不会被双开关挡在门外。
        real_caps = set(platform["capabilities"]) - {"VALIDATE"}
        live_enabled = 1 if real_caps and not platform["manual_only"] else 0
        forwardable = 1 if is_forwardable(platform_id) else 0
        # 目录里新增的平台（M23 起：MiniMax 国际版 + 待接入渠道）需要先落行，
        # 否则 UPDATE 影响 0 行、供应商页永远看不到它们。
        conn.execute(
            "INSERT OR IGNORE INTO platforms("
            "id, display_name, region, unit, contract_version, evidence, approval_ref, "
            "capability_json, login_methods_json, live_enabled, manual_only, forwardable, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                platform_id,
                platform["display_name"],
                platform["region"],
                platform["unit"],
                CONTRACT_VERSION,
                evidence,
                None,
                json.dumps(list(platform["capabilities"])),
                json.dumps(list(platform["login_methods"])),
                live_enabled,
                1 if platform["manual_only"] else 0,
                forwardable,
                now_ts(),
            ),
        )
        conn.execute(
            "UPDATE platforms SET display_name=?, region=?, unit=?, evidence=?, "
            "capability_json=?, "
            "login_methods_json=?, manual_only=?, live_enabled=?, forwardable=?, "
            "contract_version=?, updated_at=? WHERE id=?",
            (
                platform["display_name"],
                platform["region"],
                platform["unit"],
                evidence,
                json.dumps(list(platform["capabilities"])),
                json.dumps(list(platform["login_methods"])),
                1 if platform["manual_only"] else 0,
                # Derived from the manifest, never from a hard-coded id list:
                # a previous version reset Qoder/TRAE/MiniMax to 0 on every
                # start, so an M21 restart silently downgraded them to
                # "not integrated" in the UI (M21f problem 1).
                live_enabled,
                forwardable,
                CONTRACT_VERSION,
                now_ts(),
                platform_id,
            ),
        )


def _applied_versions(conn: sqlite3.Connection) -> set[int]:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_version'"
    ).fetchone()
    if not exists:
        return set()
    return {int(row[0]) for row in conn.execute("SELECT version FROM schema_version")}


def migrate(db: Database) -> int:
    """Apply pending migrations; safe to run repeatedly. Returns schema version."""
    db.initialize_directory()
    conn = db.connect()
    try:
        applied = _applied_versions(conn)
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            match = re.match(r"^(\d+)_", path.name)
            if not match:
                raise ConfigError(f"迁移文件名不合法：{path.name}")
            version = int(match.group(1))
            if version in applied:
                continue
            sql = path.read_text(encoding="utf-8")
            if version == 10:
                compat = _announcements_compat_sql(conn)
                if compat:
                    sql = compat + "\n" + sql
            try:
                conn.executescript(
                    "BEGIN IMMEDIATE;\n"
                    + sql
                    + "\nINSERT INTO schema_version(version, applied_at) VALUES ("
                    + str(version)
                    + ", unixepoch());\nCOMMIT;"
                )
            except sqlite3.Error as exc:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise ConfigError(f"迁移 {path.name} 失败：{exc}") from exc
            applied.add(version)
        _sync_platforms(conn)
        conn.commit()
        version = schema_version(conn)
        if version != _LATEST_VERSION:
            raise ConfigError(
                f"数据库 schema_version={version} 与代码期望 {_LATEST_VERSION} 不一致"
            )
        return version
    finally:
        conn.close()


def schema_version(conn: sqlite3.Connection | None = None, db: Database | None = None) -> int:
    close = False
    if conn is None:
        if db is None:
            raise ValueError("conn or db is required")
        conn = db.connect()
        close = True
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_version'"
        ).fetchone()
        if not exists:
            return 0
        row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
        return int(row[0] or 0)
    finally:
        if close:
            conn.close()


def record_heartbeat(conn: sqlite3.Connection) -> None:
    import json

    conn.execute(
        "INSERT INTO settings(key, value_json, updated_at) VALUES ('queue_heartbeat_at', ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
        (json.dumps(now_ts()), now_ts()),
    )
