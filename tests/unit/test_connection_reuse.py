"""Persistent per-thread SQLite connections: reuse, rollback, nesting, close."""
from __future__ import annotations

import threading

import pytest

from app.db.connection import Database
from tests.helpers import prepare


def test_read_and_write_reuse_one_connection_per_thread(settings):
    prepare(settings, seed=False)
    db = Database(settings.db_path)
    with db.read() as first:
        first_id = id(first)
    with db.write() as second:
        second_id = id(second)
    with db.read() as third:
        third_id = id(third)
    assert first_id == second_id == third_id


def test_write_rolls_back_and_leaves_connection_clean(settings):
    prepare(settings, seed=False)
    db = Database(settings.db_path)
    with pytest.raises(RuntimeError):
        with db.write() as conn:
            conn.execute(
                "INSERT INTO settings(key, value_json, updated_at) VALUES(?,?,?)",
                ("perf.rollback", "1", 1),
            )
            raise RuntimeError("boom")
    with db.read() as conn:
        assert not conn.in_transaction
        row = conn.execute("SELECT value_json FROM settings WHERE key=?", ("perf.rollback",)).fetchone()
        assert row is None


def test_nested_write_uses_savepoint(settings):
    prepare(settings, seed=False)
    db = Database(settings.db_path)
    with db.write() as conn:
        conn.execute(
            "INSERT INTO settings(key, value_json, updated_at) VALUES(?,?,?)",
            ("perf.outer", "1", 1),
        )
        with pytest.raises(RuntimeError):
            with db.write() as inner:
                inner.execute(
                    "INSERT INTO settings(key, value_json, updated_at) VALUES(?,?,?)",
                    ("perf.inner", "1", 1),
                )
                raise RuntimeError("inner failure")
        conn.execute(
            "INSERT INTO settings(key, value_json, updated_at) VALUES(?,?,?)",
            ("perf.after", "1", 1),
        )
    with db.read() as conn:
        keys = {
            row["key"]
            for row in conn.execute(
                "SELECT key FROM settings WHERE key LIKE 'perf.%'"
            ).fetchall()
        }
    assert keys == {"perf.outer", "perf.after"}


def test_leaked_explicit_transaction_in_read_is_rolled_back(settings):
    prepare(settings, seed=False)
    db = Database(settings.db_path)
    with db.read() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO settings(key, value_json, updated_at) VALUES(?,?,?)",
            ("perf.leak", "1", 1),
        )
        assert conn.in_transaction
    with db.read() as conn:
        assert not conn.in_transaction
        assert conn.execute("SELECT 1 FROM settings WHERE key=?", ("perf.leak",)).fetchone() is None


def test_threads_get_isolated_connections_and_writes_do_not_collide(settings):
    prepare(settings, seed=False)
    db = Database(settings.db_path)
    with db.read() as conn:
        main_id = id(conn)

    ids: list[int] = []
    errors: list[BaseException] = []
    id_lock = threading.Lock()

    def worker(index: int) -> None:
        try:
            with db.read() as conn:
                with id_lock:
                    ids.append(id(conn))
            for n in range(5):
                with db.write() as conn:
                    conn.execute(
                        "INSERT INTO settings(key, value_json, updated_at) VALUES(?,?,?)",
                        (f"perf.thread.{index}.{n}", "1", 1),
                    )
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors
    assert len(ids) == 4
    assert all(conn_id != main_id for conn_id in ids)
    assert len(set(ids)) == 4
    with db.read() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM settings WHERE key LIKE 'perf.thread.%'"
        ).fetchone()[0]
    assert count == 20
    db.close()
    assert not db._connections
