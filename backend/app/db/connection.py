"""SQLite connection handling.

Each Database instance keeps one persistent connection per thread. Opening a
connection and setting PRAGMAs is expensive (~5ms), so reusing it inside request
and background-worker threads removes that cost from every query.

Transaction boundaries still come from ``read()`` and ``write()``:
- ``read()`` yields the thread's connection in autocommit mode. A few repository
  helpers (job/outbox claim) start and finish their own explicit transaction
  inside this context; any leftover transaction is rolled back on exit so the
  connection is always returned clean.
- ``write()`` starts ``BEGIN IMMEDIATE`` (with the existing bounded retry for
  lock contention), commits on success and rolls back on any exception. Nested
  writes use a SAVEPOINT so an inner failure cannot corrupt an outer transaction.

Connections are never shared across threads. ``close()`` closes every connection
this Database opened (called on application shutdown); direct ``connect()``
callers (migrations) still get a short-lived connection they own.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from ..core.errors import ConfigError

_LOCK_ATTEMPTS = 4
_LOCK_BASE_DELAY = 0.05
# Default WAL autocheckpoint is 1000 pages (~4MB); keep it explicit and cap the
# WAL file after checkpoints so a long-lived process cannot grow it forever.
_WAL_AUTOCHECKPOINT_PAGES = 1000
_JOURNAL_SIZE_LIMIT_BYTES = 64 * 1024 * 1024
# 1 MiB per connection keeps the per-thread pool small on a shared 4GB host.
_CACHE_SIZE_KIB = -1024


def is_lock_error(exc: BaseException) -> bool:
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    text = str(exc).lower()
    return "locked" in text or "busy" in text


def _retry_delay(attempt: int) -> None:
    time.sleep(_LOCK_BASE_DELAY * (2**attempt))


class _ThreadState:
    __slots__ = ("conn", "write_depth")

    def __init__(self) -> None:
        self.conn: sqlite3.Connection | None = None
        self.write_depth = 0


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._local = threading.local()
        self._connections: set[sqlite3.Connection] = set()
        self._connections_lock = threading.Lock()

    def initialize_directory(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ConfigError(f"无法创建数据库目录：{self.path.parent}（{exc}）") from exc

    def connect(self) -> sqlite3.Connection:
        self.initialize_directory()
        last_error: sqlite3.OperationalError | None = None
        for attempt in range(_LOCK_ATTEMPTS):
            conn = sqlite3.connect(
                str(self.path),
                timeout=5.0,
                isolation_level=None,
                check_same_thread=False,
            )
            try:
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute("PRAGMA busy_timeout=5000")
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                conn.execute("PRAGMA cache_size=%d" % _CACHE_SIZE_KIB)
                conn.execute("PRAGMA wal_autocheckpoint=%d" % _WAL_AUTOCHECKPOINT_PAGES)
                conn.execute("PRAGMA journal_size_limit=%d" % _JOURNAL_SIZE_LIMIT_BYTES)
                return conn
            except sqlite3.OperationalError as exc:
                conn.close()
                last_error = exc
                if not is_lock_error(exc) or attempt == _LOCK_ATTEMPTS - 1:
                    raise
                _retry_delay(attempt)
        raise last_error  # pragma: no cover - loop either returns or raises

    def _state(self) -> _ThreadState:
        state = getattr(self._local, "state", None)
        if state is None:
            state = _ThreadState()
            self._local.state = state
        return state

    def _get_conn(self, state: _ThreadState) -> sqlite3.Connection:
        conn = state.conn
        if conn is None:
            conn = self.connect()
            state.conn = conn
            with self._connections_lock:
                self._connections.add(conn)
        return conn

    def close(self) -> None:
        """Close all persistent connections opened by this Database.

        Safe to call more than once. The app calls it after the scheduler and
        instance lock are stopped; tests rely on it (or ``__del__``) so Windows
        can delete the temporary database directory.
        """
        with self._connections_lock:
            conns = list(self._connections)
            self._connections.clear()
        for conn in conns:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    def __del__(self) -> None:  # pragma: no cover - best-effort cleanup
        try:
            self.close()
        except Exception:  # noqa: BLE001 - interpreter shutdown
            pass

    @staticmethod
    def _rollback_quietly(conn: sqlite3.Connection) -> None:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        state = self._state()
        conn = self._get_conn(state)
        if state.write_depth == 0 and conn.in_transaction:
            # A previous explicit transaction leaked; start from a clean state.
            self._rollback_quietly(conn)
        try:
            yield conn
        finally:
            if state.write_depth == 0 and conn.in_transaction:
                self._rollback_quietly(conn)

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        state = self._state()
        conn = self._get_conn(state)
        outer = state.write_depth == 0
        savepoint: str | None = None
        if outer:
            if conn.in_transaction:
                self._rollback_quietly(conn)
            for attempt in range(_LOCK_ATTEMPTS):
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    break
                except sqlite3.OperationalError as exc:
                    if not is_lock_error(exc) or attempt == _LOCK_ATTEMPTS - 1:
                        raise
                    _retry_delay(attempt)
        else:
            savepoint = f"hub_sp_{state.write_depth}"
            conn.execute(f"SAVEPOINT {savepoint}")
        state.write_depth += 1
        try:
            yield conn
            if outer:
                conn.execute("COMMIT")
            else:
                conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        except BaseException:
            if outer:
                self._rollback_quietly(conn)
            elif savepoint is not None:
                try:
                    conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                    conn.execute(f"RELEASE SAVEPOINT {savepoint}")
                except sqlite3.Error:
                    pass
            raise
        finally:
            state.write_depth -= 1

    def pragmas(self) -> dict[str, object]:
        with self.read() as conn:
            result = {
                "foreign_keys": conn.execute("PRAGMA foreign_keys").fetchone()[0],
                "journal_mode": conn.execute("PRAGMA journal_mode").fetchone()[0],
                "busy_timeout": conn.execute("PRAGMA busy_timeout").fetchone()[0],
                "wal_autocheckpoint": conn.execute("PRAGMA wal_autocheckpoint").fetchone()[0],
            }
        return result
