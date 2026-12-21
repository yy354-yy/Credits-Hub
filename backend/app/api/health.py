"""Health endpoints (CONTRACT 5.9). Public, minimal, no configuration leakage."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..core.clock import now_ts, to_iso

router = APIRouter(prefix="/health", tags=["health"])

HEARTBEAT_MAX_AGE = 180


@router.get("/live")
def live():
    return {"status": "ok"}


@router.get("/ready")
def ready(request: Request):
    app = request.app
    settings = app.state.settings
    try:
        from .deps import bootstrap_app

        bootstrap_app(app)
        db = app.state.db
        from ..db.migrate import LATEST_VERSION, schema_version

        with db.read() as conn:
            version = schema_version(conn)
            from ..db import repositories as repo

            heartbeat = repo.get_setting(conn, "queue_heartbeat_at", None)
        heartbeat_age = now_ts() - int(heartbeat) if isinstance(heartbeat, int) else None
        healthy = version == LATEST_VERSION and heartbeat_age is not None and heartbeat_age <= HEARTBEAT_MAX_AGE
        if not healthy:
            return JSONResponse(status_code=503, content={"status": "degraded"})
        return {
            "status": "ready",
            "schema_version": version,
            "queue_heartbeat_at": to_iso(heartbeat),
            "live_enabled": bool(settings.live_enabled),
        }
    except Exception:  # noqa: BLE001 - ready must never leak internals
        return JSONResponse(status_code=503, content={"status": "degraded"})
