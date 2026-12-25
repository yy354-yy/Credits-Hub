from __future__ import annotations

import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Iterator

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BASE_TMP = Path(os.environ.get("HUB_TEST_TMP") or (PROJECT_ROOT / "tests" / ".tmp"))
BASE_TMP.mkdir(parents=True, exist_ok=True)

STALE_CASE_SECONDS = 3600

# 芝麻伪装层：测试关闭页面预热（不碰网络），同步传输强制 httpx（MockTransport 语义）。
os.environ.setdefault("HUB_ZHIMA_WARMUP", "0")
os.environ.setdefault("HUB_ZHIMA_HTTP", "httpx")


def _remove_tree(path: Path) -> None:
    """Best-effort delete; retries briefly on a transient Windows file lock."""
    for attempt in range(5):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        time.sleep(0.1 * (attempt + 1))


def _remove_stale_case_dirs(max_age_seconds: int = STALE_CASE_SECONDS) -> int:
    """Remove leftover ``case-*`` dirs so a killed run cannot fill the disk."""
    cutoff = time.time() - max_age_seconds
    removed = 0
    for entry in BASE_TMP.glob("case-*"):
        if not entry.is_dir():
            continue
        try:
            if entry.stat().st_mtime >= cutoff:
                continue
            _remove_tree(entry)
        except OSError:
            continue
        if not entry.exists():
            removed += 1
    return removed


@pytest.fixture(scope="session", autouse=True)
def _clean_stale_case_dirs() -> None:
    _remove_stale_case_dirs()


@pytest.fixture
def case_dir() -> Iterator[Path]:
    directory = BASE_TMP / f"case-{uuid.uuid4().hex}"
    directory.mkdir(parents=True)
    try:
        yield directory
    finally:
        # Always clean up, including on failure: keep the default simple. For
        # manual debugging point HUB_TEST_TMP at a scratch folder instead.
        _remove_tree(directory)


@pytest.fixture
def settings(case_dir, monkeypatch):
    monkeypatch.setenv("HUB_DB_PATH", str(case_dir / "hub.db"))
    monkeypatch.setenv("HUB_KEY_FILE", str(case_dir / "hub.key"))
    monkeypatch.setenv("HUB_STATIC_DIR", str(case_dir / "static"))
    monkeypatch.setenv("HUB_SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("HUB_LIVE_ENABLED", "false")
    monkeypatch.setenv("HUB_INSTANCE_LOCK", "true")
    monkeypatch.setenv("HUB_WEBHOOK_HOST_ALLOWLIST", "")
    from app.config import Settings

    return Settings.from_env()


@pytest.fixture
def empty_client(settings):
    from tests.helpers import make_client, prepare

    prepare(settings, seed=False)
    with make_client(settings) as client:
        yield client


@pytest.fixture
def client(settings):
    from tests.helpers import make_client, prepare

    prepare(settings, seed=True)
    with make_client(settings) as client:
        yield client


@pytest.fixture
def authed(client):
    from tests.helpers import auth_headers, login

    login(client)
    client.headers.update(auth_headers(client))
    return client
