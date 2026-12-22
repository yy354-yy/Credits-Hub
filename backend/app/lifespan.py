"""Application lifespan: migration, key file, instance lock, scheduler."""
from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from anyio import to_thread

from .core.clock import now_ts
from .core.security import CredentialCipher
from .db import repositories as repo
from .db.connection import Database
from .db.migrate import migrate
from .services import gateway as gateway_service
from .services import instance
from .services.scheduler import HubScheduler

logger = logging.getLogger("hub.lifespan")


def configure_threadpool(settings) -> int:
    """Apply the configured AnyIO worker-thread limit once per app startup.

    AnyIO's default is 40 tokens and is process-wide; sync endpoints, sqlite
    helpers and run_in_threadpool all share it. Raising it to HUB_THREADPOOL_SIZE
    keeps DB/other sync work from starving concurrent async gateway streams.
    """
    size = max(1, int(getattr(settings, "threadpool_size", 100)))
    limiter = to_thread.current_default_thread_limiter()
    limiter.total_tokens = size
    return size


@asynccontextmanager
async def lifespan(app):
    settings = app.state.settings
    app.state.threadpool_size = configure_threadpool(settings)
    db = Database(settings.db_path)
    migrate(db)
    cipher = CredentialCipher.from_key_file(settings.key_file)
    app.state.db = db
    app.state.cipher = cipher

    owner = f"{instance.owner_name()}:{uuid.uuid4().hex[:8]}"
    app.state.instance_owner = owner
    if settings.instance_lock:
        instance.acquire(db, owner)
    with db.write() as conn:
        repo.set_setting(conn, "queue_heartbeat_at", now_ts())

    gateway_client = await gateway_service.init_async_client(settings)
    app.state.gateway_client = gateway_client
    hub_scheduler = HubScheduler(db, settings, cipher, owner=owner)
    app.state.scheduler = hub_scheduler
    hub_scheduler.start()
    logger.info(
        "AI Credits Hub backend started (scheduler=%s, threadpool=%d, gateway_pool=%d/%d)",
        hub_scheduler.backend,
        app.state.threadpool_size,
        settings.gateway_max_connections,
        settings.gateway_max_keepalive_connections,
    )
    try:
        yield
    finally:
        try:
            try:
                hub_scheduler.stop()
            finally:
                await gateway_service.close_async_client()
        finally:
            try:
                if settings.instance_lock:
                    instance.release(db, owner)
                logger.info("AI Credits Hub backend stopped")
            finally:
                db.close()
