"""Notification test endpoint (CONTRACT 5.8)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..services import outbox
from .deps import AuthContext, get_db, require_admin_csrf

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.post("/test", status_code=202)
def test_notification(request: Request, _auth: AuthContext = Depends(require_admin_csrf)):
    db = get_db(request)
    outbox_id = outbox.enqueue_test_notification(db, request.app.state.settings)
    return {"outbox_id": outbox_id}
