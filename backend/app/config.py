"""Runtime configuration for the AI Credits Hub backend.

All configuration is read from environment variables documented in CONTRACT.md
section 2. The module never generates or prints secrets.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("hub.config")

APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
PROJECT_DIR = BACKEND_DIR.parent


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_int_in_range(name: str, default: int, minimum: int, maximum: int) -> int:
    """Read an int; an invalid or out-of-range value falls back to the default.

    A warning is logged once per call (i.e. once per Settings construction).
    """
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        value = None
    if value is None or not minimum <= value <= maximum:
        logger.warning(
            "%s=%r 非法（允许 %d-%d），回落默认值 %d",
            name,
            raw,
            minimum,
            maximum,
            default,
        )
        return default
    return value


def _env_list(name: str) -> tuple[str, ...]:
    raw = os.environ.get(name, "")
    return tuple(part.strip() for part in raw.split(",") if part.strip())


@dataclass(frozen=True)
class Settings:
    db_path: Path
    key_file: Path
    static_dir: Path
    live_enabled: bool = False
    # Empty/None means "use the OS default CodeBuddy CLI auth path" (CONTRACT §11.1).
    cli_auth_path: Path | None = None
    public_origin: str = "http://127.0.0.1:8080"
    cookie_secure: bool = False
    log_level: str = "INFO"
    scheduler_enabled: bool = True
    instance_lock: bool = True
    session_ttl_seconds: int = 28800
    login_limit: int = 10
    login_window_seconds: int = 60
    webhook_allowlist: tuple[str, ...] = ()
    allowed_origins: tuple[str, ...] = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:8080",
    )
    worker_count: int = 1
    # Parallel job execution inside one scan round (1-32; 1 preserves the
    # original strictly-sequential behaviour).
    executor_concurrency: int = 1
    # Minimum spacing between starts of jobs on the same platform (0 = no
    # self-imposed limit; the owner accepts the platform's risk controls).
    platform_min_interval_ms: int = 0
    # Gateway usage rows older than this are removed by the daily retention
    # scan (1-3650 days; defaults to 90).
    usage_retention_days: int = 90

    @classmethod
    def from_env(cls) -> "Settings":
        db_raw = os.environ.get("HUB_DB_PATH", "./data/hub.db")
        db_path = Path(db_raw)
        if not db_path.is_absolute():
            db_path = (Path.cwd() / db_path).resolve()

        key_raw = os.environ.get("HUB_KEY_FILE", "./data/hub.key")
        key_file = Path(key_raw)
        if not key_file.is_absolute():
            key_file = (Path.cwd() / key_file).resolve()

        static_raw = os.environ.get("HUB_STATIC_DIR")
        static_dir = Path(static_raw) if static_raw else (APP_DIR / "static")
        if not static_dir.is_absolute():
            static_dir = (Path.cwd() / static_dir).resolve()

        public_origin = os.environ.get("HUB_PUBLIC_ORIGIN", "http://127.0.0.1:8080").rstrip("/")
        cli_raw = os.environ.get("HUB_CLI_AUTH_PATH", "").strip()
        cli_auth_path = None
        if cli_raw:
            cli_auth_path = Path(cli_raw)
            if not cli_auth_path.is_absolute():
                cli_auth_path = (Path.cwd() / cli_auth_path).resolve()
        local_origins = (
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://127.0.0.1:8080",
        )
        allowed = tuple(dict.fromkeys((public_origin, *local_origins)))

        return cls(
            db_path=db_path,
            key_file=key_file,
            static_dir=static_dir,
            live_enabled=_env_bool("HUB_LIVE_ENABLED", False),
            cli_auth_path=cli_auth_path,
            public_origin=public_origin,
            cookie_secure=_env_bool("HUB_COOKIE_SECURE", False),
            log_level=os.environ.get("HUB_LOG_LEVEL", "INFO").upper(),
            scheduler_enabled=_env_bool("HUB_SCHEDULER_ENABLED", True),
            instance_lock=_env_bool("HUB_INSTANCE_LOCK", True),
            session_ttl_seconds=_env_int("HUB_SESSION_TTL_SECONDS", 28800),
            login_limit=_env_int("HUB_LOGIN_LIMIT", 10),
            login_window_seconds=_env_int("HUB_LOGIN_WINDOW_SECONDS", 60),
            webhook_allowlist=_env_list("HUB_WEBHOOK_HOST_ALLOWLIST"),
            allowed_origins=allowed,
            executor_concurrency=_env_int_in_range("HUB_EXECUTOR_CONCURRENCY", 1, 1, 32),
            platform_min_interval_ms=_env_int_in_range(
                "HUB_PLATFORM_MIN_INTERVAL_MS", 0, 0, 60000
            ),
            usage_retention_days=_env_int_in_range(
                "HUB_USAGE_RETENTION_DAYS", 90, 1, 3650
            ),
        )
