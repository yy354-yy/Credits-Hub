"""Single-instance guard (T22).

A DB row records the running owner. A second backend on the same database is
refused at startup while the recorded heartbeat is fresh.
"""
from __future__ import annotations

import json
import os
import socket

from ..core.clock import now_ts
from ..core.errors import ConfigError
from ..db import repositories as repo
from ..db.connection import Database

LOCK_KEY = "instance_lock"
STALE_SECONDS = 120


def owner_name() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def acquire(db: Database, owner: str) -> None:
    with db.write() as conn:
        existing = repo.get_setting(conn, LOCK_KEY, None)
        now = now_ts()
        if isinstance(existing, dict):
            heartbeat = int(existing.get("heartbeat_at", 0))
            if existing.get("owner") != owner and now - heartbeat < STALE_SECONDS:
                raise ConfigError(
                    "另一个后端实例正在使用同一个数据库（单实例锁）。"
                    f"当前锁持有者：{existing.get('owner')}；"
                    "请先停止旧实例，或为本次调试使用不同的 HUB_DB_PATH。"
                )
        repo.set_setting(conn, LOCK_KEY, {"owner": owner, "heartbeat_at": now})


def heartbeat(db: Database, owner: str) -> None:
    with db.write() as conn:
        existing = repo.get_setting(conn, LOCK_KEY, None)
        if isinstance(existing, dict) and existing.get("owner") not in (owner, None):
            return
        repo.set_setting(conn, LOCK_KEY, {"owner": owner, "heartbeat_at": now_ts()})


def release(db: Database, owner: str) -> None:
    try:
        with db.write() as conn:
            existing = repo.get_setting(conn, LOCK_KEY, None)
            if isinstance(existing, dict) and existing.get("owner") == owner:
                repo.set_setting(conn, LOCK_KEY, None)
    except Exception:  # noqa: BLE001 - shutdown must not raise
        pass
