"""Single-process scheduler with a bounded executor pool.

Uses APScheduler's AsyncIOScheduler when the pinned dependency is available and
falls back to plain asyncio interval loops otherwise (tests run without it).
Scans: schedules every 60s, queue every 30s, outbox every 30s, retention daily.

One `task_scan` call claims a bounded round of jobs (at least 5, or the
configured concurrency if larger), runs them in a thread pool with at most
`HUB_EXECUTOR_CONCURRENCY` workers, and waits for that round to finish before
returning. Claims stay atomic and same-account jobs remain mutually exclusive,
so different accounts can really run in parallel while scan rounds never
overlap.
"""
from __future__ import annotations

import asyncio
import logging
import random
import sqlite3
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import wait as futures_wait
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

from ..adapters.registry import AdapterRegistry, registry as default_registry
from ..core.clock import business_date, now_ts, parse_hhmm, to_iso, window_bounds
from ..core.ids import new_job_id
from ..core.security import CredentialCipher
from ..db import repositories as repo
from ..db.connection import Database
from . import executor, instance, keepalive, login_sessions, outbox, reconcile, retention

logger = logging.getLogger("hub.scheduler")

# Set while a HubScheduler is running; API handlers wake it the moment they
# enqueue work so a manual click never waits for the 30s fallback scan.
_ACTIVE: "HubScheduler | None" = None


def wake_executor() -> None:
    """Ask the running scheduler to claim queued jobs now (thread-safe, no-op if off)."""
    active = _ACTIVE
    if active is not None:
        active.kick()



def scan_schedules(db: Database, *, now: int | None = None) -> list[str]:
    """Create today's CHECKIN job for every due enabled schedule (dedup-safe)."""
    current = now_ts() if now is None else now
    created: list[str] = []
    with db.read() as conn:
        schedules = repo.list_enabled_schedules(conn)
        # One business date for the whole product (CONTRACT M21d G1): the date a
        # scheduled job belongs to is the global app day, never the account's
        # schedule timezone. The account timezone still decides *when* inside
        # the window the job runs.
        global_tz = str(repo.get_setting(conn, "app.timezone", "Asia/Shanghai"))
    for schedule in schedules:
        tz = schedule["timezone"]
        try:
            zone = ZoneInfo(tz)
        except Exception:  # noqa: BLE001 - invalid stored timezone: skip safely
            logger.warning("invalid timezone stored for account %s", schedule["account_id"])
            continue
        # job.business_date is the global product day (never the account's
        # schedule timezone); the account timezone only decides *when* inside
        # its own local day the window opens and closes.
        date_str = business_date(current, global_tz)
        local_date = business_date(current, tz)
        dedup = f"{schedule['account_id']}|{date_str}|CHECKIN|LIVE"
        with db.read() as conn:
            if repo.find_job_by_dedup(conn, dedup) is not None:
                continue
        start_ts, end_ts = window_bounds(
            local_date, tz, schedule["window_start"], schedule["window_end"]
        )
        local_dt = datetime.fromtimestamp(current, zone)
        due = start_ts <= current < end_ts and local_dt.time() >= parse_hhmm(schedule["local_time"])
        expired = current >= end_ts
        if not due and not expired:
            continue
        deadline = min(current + 120, end_ts) if end_ts > current else current + 120
        if not schedule["account_enabled"] or schedule["archived_at"] is not None:
            continue
        try:
            with db.write() as conn:
                job = repo.create_job(
                    conn,
                    job_id=new_job_id(),
                    account_id=schedule["account_id"],
                    operation="CHECKIN",
                    business_date=date_str,
                    dedup_key=dedup,
                    source="SCHEDULE",
                    due_at=current,
                    deadline_at=deadline,
                    trace_id="",
                    state="EXPIRED" if expired else "QUEUED",
                    error_code="EXPIRED" if expired else None,
                    completed_at=current if expired else None,
                    result_json='{"outcome":"EXPIRED","eligibility":"UNKNOWN","unit":null,'
                    '"reward":null,"balance":null,"observed_at":null,"evidence":"LOCAL",'
                    '"remote_activity_id":null,"remote_receipt_id":null,"live":false,'
                    '"contract_version":"internal-v1","safe_reason":"已错过当日窗口，不跨天补"}'
                    if expired
                    else None,
                )
            created.append(job["id"])
        except sqlite3.IntegrityError:
            # another scanner won the race; the unique dedup key protects us
            continue
    return created


class HubScheduler:
    def __init__(
        self,
        db: Database,
        settings,
        cipher: CredentialCipher,
        *,
        owner: str,
        adapter_registry: AdapterRegistry | None = None,
    ):
        self.db = db
        self.settings = settings
        self.cipher = cipher
        self.owner = owner
        self.registry = adapter_registry or default_registry
        self.stopping = threading.Event()
        self.backend: str | None = None
        self._scheduler = None
        self._tasks: list[asyncio.Task] = []
        self._last_retention_date: str | None = None
        self.concurrency = max(1, int(getattr(settings, "executor_concurrency", 1)))
        # Keep the original five jobs per round; a higher concurrency raises the
        # round size so all workers can be fed at once.
        self.round_limit = max(5, self.concurrency)
        self._pool = ThreadPoolExecutor(
            max_workers=self.concurrency, thread_name_prefix="hub-exec"
        )
        self._inflight: set[Future] = set()
        self._inflight_lock = threading.Lock()
        self._closed = False
        self._wake = threading.Event()
        self._wake_thread: threading.Thread | None = None

    # ------------------------------------------------------------------ wake
    def kick(self) -> None:
        """Wake the dispatcher thread; safe from any thread."""
        self._wake.set()

    def _wake_loop(self) -> None:
        """Run an immediate, non-blocking dispatch round whenever woken."""
        while not self.stopping.is_set():
            if not self._wake.wait(timeout=1.0):
                continue
            self._wake.clear()
            if self.stopping.is_set():
                return
            try:
                self.task_scan(block=False)
            except Exception:  # noqa: BLE001 - one bad wake must not kill dispatch
                logger.exception("wake dispatch failed")


    # ------------------------------------------------------------------ scans
    def heartbeat(self) -> None:
        instance.heartbeat(self.db, self.owner)
        with self.db.write() as conn:
            repo.set_setting(conn, "queue_heartbeat_at", now_ts())
            repo.purge_expired_sessions(conn)

    def task_scan(self, *, block: bool = True) -> None:
        if self.stopping.is_set():
            return
        self.heartbeat()
        now = now_ts()
        with self.db.write() as conn:
            recovered = repo.reset_stale_leases(conn, now)
            expired = repo.expire_overdue_jobs(conn, now)
        if recovered:
            logger.info("recovered %s stale lease(s)", len(recovered))
        if expired:
            logger.info("expired %s overdue job(s)", len(expired))
        reconcile.process_reconcile_jobs(
            self.db,
            self.settings,
            self.cipher,
            owner=f"{self.owner}:reconcile",
            limit=5,
            adapter_registry=self.registry,
        )
        self._dispatch_round()
        if block:
            self.wait_idle()

    def _dispatch_round(self) -> None:
        with self._inflight_lock:
            if self._closed:
                return
            capacity = self.round_limit - len(self._inflight)
        if capacity <= 0:
            return
        with self.db.read() as conn:
            paused = bool(repo.get_setting(conn, "app.paused", False))
        for _ in range(capacity):
            if self.stopping.is_set():
                break
            job = executor.claim_one(
                self.db,
                owner=f"{self.owner}:executor",
                paused=paused,
            )
            if job is None:
                break
            future = self._pool.submit(self._run_claimed, job)
            with self._inflight_lock:
                self._inflight.add(future)
            future.add_done_callback(self._on_done)

    def _run_claimed(self, job: dict) -> None:
        try:
            executor.execute_claimed(
                self.db,
                self.settings,
                self.cipher,
                job,
                adapter_registry=self.registry,
            )
        except Exception:  # noqa: BLE001 - a thread must never die silently
            logger.exception(
                "executor worker error for job %s", job.get("id", "")
            )

    def _on_done(self, future: Future) -> None:
        with self._inflight_lock:
            self._inflight.discard(future)

    def wait_idle(self, timeout: float | None = None) -> bool:
        """Wait for all jobs handed to the pool. False means the timeout hit."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            with self._inflight_lock:
                pending = list(self._inflight)
            if not pending:
                return True
            if deadline is None:
                remaining = None
            else:
                remaining = max(0.0, deadline - time.monotonic())
                if remaining <= 0:
                    return False
            futures_wait(pending, timeout=remaining)
            done = [future for future in pending if future.done()]
            with self._inflight_lock:
                self._inflight.difference_update(done)

    def shutdown(self, wait_seconds: float = 30.0) -> None:
        """Stop claiming, wait for in-flight jobs, then release pool threads."""
        self.stopping.set()
        with self._inflight_lock:
            self._closed = True
        if not self.wait_idle(wait_seconds):
            with self._inflight_lock:
                pending = len(self._inflight)
            logger.warning(
                "executor shutdown timed out after %.1fs; %s job(s) still running",
                wait_seconds,
                pending,
            )
        self._pool.shutdown(wait=False, cancel_futures=True)

    def schedule_scan(self) -> None:
        if self.stopping.is_set():
            return
        created = scan_schedules(self.db)
        if created:
            logger.info("scheduled %s checkin job(s)", len(created))
            self.kick()

    def outbox_scan(self) -> None:
        if self.stopping.is_set():
            return
        outbox.process_due(self.db, self.settings, cipher=self.cipher)

    def auth_scan(self) -> None:
        if self.stopping.is_set():
            return
        refreshed = keepalive.maybe_run(self.db, self.settings, self.cipher)
        if refreshed:
            logger.info("refreshed %s CLI token(s)", refreshed)

    def session_scan(self) -> None:
        if self.stopping.is_set():
            return
        try:
            login_sessions.scan(self.db, self.cipher)
        except Exception:  # noqa: BLE001 - a failed poll must not kill the loop
            logger.exception("login session scan failed")

    def retention_scan(self) -> None:
        if self.stopping.is_set():
            return
        today = datetime.now(timezone.utc).date().isoformat()
        if self._last_retention_date == today:
            return
        with self.db.read() as conn:
            days = int(repo.get_setting(conn, "app.retention_days", 180))
        removed = retention.run_retention(
            self.db,
            days,
            usage_retention_days=getattr(self.settings, "usage_retention_days", 90),
        )
        self._last_retention_date = today
        if removed:
            logger.info("retention removed %s old job(s)", removed)

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        global _ACTIVE
        if not self.settings.scheduler_enabled:
            self.backend = "disabled"
            return
        _ACTIVE = self
        self._wake_thread = threading.Thread(
            target=self._wake_loop, name="hub-wake", daemon=True
        )
        self._wake_thread.start()
        logger.info(
            "executor concurrency=%s round_limit=%s platform_min_interval_ms=%sms",
            self.concurrency,
            self.round_limit,
            getattr(self.settings, "platform_min_interval_ms", 0),
        )
        # APScheduler logs every job run at INFO; with session_scan on a 2s
        # cadence that floods the log. Keep warnings/errors, silence the rest.
        for name in (
            "apscheduler",
            "apscheduler.scheduler",
            "apscheduler.executors.default",
            "apscheduler.executors",
        ):
            logging.getLogger(name).setLevel(logging.WARNING)
        try:
            from apscheduler.schedulers.asyncio import AsyncIOScheduler

            scheduler = AsyncIOScheduler(timezone=timezone.utc)
            scheduler.add_job(self.schedule_scan, "interval", seconds=60, id="schedule_scan",
                              max_instances=1, coalesce=True)
            scheduler.add_job(self.task_scan, "interval", seconds=30, id="task_scan",
                              max_instances=1, coalesce=True)
            scheduler.add_job(self.outbox_scan, "interval", seconds=30, id="outbox_scan",
                              max_instances=1, coalesce=True)
            scheduler.add_job(self.auth_scan, "interval", seconds=1800, id="auth_scan",
                              max_instances=1, coalesce=True,
                              jitter=600)  # 去规律化：扫描时刻 ±10 分钟随机
            scheduler.add_job(self.session_scan, "interval", seconds=2, id="session_scan",
                              max_instances=1, coalesce=True)
            scheduler.add_job(self.retention_scan, "interval", hours=24, id="retention_scan",
                              max_instances=1, coalesce=True)
            scheduler.start()
            self._scheduler = scheduler
            self.backend = "apscheduler"
        except ImportError:
            self.backend = "asyncio"
            loop = asyncio.get_event_loop()
            self._tasks = [
                loop.create_task(self._loop(60, self.schedule_scan)),
                loop.create_task(self._loop(30, self.task_scan)),
                loop.create_task(self._loop(30, self.outbox_scan)),
                loop.create_task(self._loop(1800, self.auth_scan)),
                loop.create_task(self._loop(2, self.session_scan)),
                loop.create_task(self._loop(3600, self.retention_scan)),
            ]
        # Run one pass immediately so a restart recovers quickly.
        self.schedule_scan()
        self.task_scan()

    async def _loop(self, interval: int, func: Callable[[], Any]) -> None:
        while not self.stopping.is_set():
            try:
                await asyncio.to_thread(func)
            except Exception:  # noqa: BLE001 - keep the loop alive, log safely
                logger.exception("scheduler loop error")
            try:
                # 去规律化：长周期任务加随机抖动，避免整点式机器人节奏。
                extra = random.uniform(0, 300) if interval >= 600 else 0.0
                await asyncio.sleep(interval + extra)
            except asyncio.CancelledError:
                return

    def stop(self, wait_seconds: float = 30.0) -> None:
        global _ACTIVE
        if _ACTIVE is self:
            _ACTIVE = None
        self.stopping.set()
        self._wake.set()
        if self._wake_thread is not None:
            self._wake_thread.join(timeout=2.0)
            self._wake_thread = None
        if self._scheduler is not None:
            try:
                self._scheduler.shutdown(wait=min(wait_seconds, 30))
            except Exception:  # noqa: BLE001
                pass
            self._scheduler = None
        for task in self._tasks:
            task.cancel()
        self._tasks = []
        self.shutdown(wait_seconds)
        instance.release(self.db, self.owner)
