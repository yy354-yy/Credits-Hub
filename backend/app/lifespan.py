"""Application lifespan: migration, key file, instance lock, scheduler."""
from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from .core.clock import now_ts
from .core.security import CredentialCipher
from .db import repositories as repo
from .db.connection import Database
from .db.migrate import migrate
from .services import instance
from .services.scheduler import HubScheduler

logger = logging.getLogger("hub.lifespan")


@asynccontextmanager
async def lifespan(app):
    settings = app.state.settings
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

    hub_scheduler = HubScheduler(db, settings, cipher, owner=owner)
    app.state.scheduler = hub_scheduler
    hub_scheduler.start()
    logger.info("AI Credits Hub backend started (scheduler=%s)", hub_scheduler.backend)
    try:
        yield
    finally:
        try:
            hub_scheduler.stop()
            if settings.instance_lock:
                instance.release(db, owner)
            logger.info("AI Credits Hub backend stopped")
        finally:
            db.close()
