"""Notification channel management + legacy test endpoint (item 20)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ..core.clock import to_iso
from ..core.errors import validation_error
from ..db import repositories as repo
from ..services import outbox
from .deps import (
    AuthContext,
    get_cipher,
    get_db,
    require_admin_csrf,
    require_session,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])


class ChannelCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: str = Field(max_length=16)
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)
    events: list[str] | None = None


class ChannelUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: str | None = Field(default=None, max_length=16)
    name: str | None = Field(default=None, min_length=1, max_length=80)
    enabled: bool | None = None
    config: dict[str, Any] | None = None
    events: list[str] | None = None


class TestNotificationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel_id: str | None = Field(default=None, max_length=64)
    # Legacy selector kept for the first iteration of this endpoint; new
    # callers should use channel_id.
    channel: str | None = Field(default=None, max_length=16)


@router.get("/channels")
def notification_channels(
    request: Request, _auth: AuthContext = Depends(require_session)
):
    """Logged-in read of channels with masked config + supported events."""
    db = get_db(request)
    with db.read() as conn:
        items = outbox.list_channel_views(conn)
    return {"items": items, "events": list(outbox.EVENT_NAMES)}


@router.post("/channels", status_code=201)
def create_notification_channel(
    request: Request,
    body: ChannelCreateBody,
    _auth: AuthContext = Depends(require_admin_csrf),
):
    db = get_db(request)
    return outbox.create_channel(
        db,
        get_cipher(request),
        channel=body.channel,
        name=body.name,
        enabled=body.enabled,
        events=body.events,
        config=body.config,
    )


@router.put("/channels/{channel_id}")
def update_notification_channel(
    channel_id: str,
    request: Request,
    body: ChannelUpdateBody,
    _auth: AuthContext = Depends(require_admin_csrf),
):
    fields_set = set(body.model_dump(exclude_unset=True).keys())
    db = get_db(request)
    return outbox.update_channel(
        db,
        get_cipher(request),
        channel_id,
        channel=body.channel,
        name=body.name,
        enabled=body.enabled,
        events=body.events,
        config=body.config,
        fields_set=fields_set,
    )


@router.delete("/channels/{channel_id}", status_code=204)
def delete_notification_channel(
    channel_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_admin_csrf),
):
    db = get_db(request)
    outbox.delete_channel(db, channel_id)
    return Response(status_code=204)


@router.post("/channels/{channel_id}/test", status_code=202)
def test_notification_channel(
    channel_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_admin_csrf),
):
    db = get_db(request)
    outbox_id = outbox.enqueue_channel_test(
        db, request.app.state.settings, channel_id
    )
    return {"outbox_id": outbox_id}


@router.get("/outbox")
def notification_outbox(
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    state: str | None = Query(default=None),
    _auth: AuthContext = Depends(require_session),
):
    """Recent outbox records for the notification console (logged-in read)."""
    db = get_db(request)
    with db.read() as conn:
        rows = repo.list_notification_outbox(conn, limit=limit, state=state)
    return {
        "items": [
            {
                "id": row["id"],
                "kind": row["kind"],
                "state": row["state"],
                "attempts": row["attempts"],
                "due_at": to_iso(row["due_at"]),
                "created_at": to_iso(row["created_at"]),
                "sent_at": to_iso(row.get("sent_at")),
            }
            for row in rows
        ]
    }


@router.post("/test", status_code=202)
def test_notification(
    request: Request,
    body: TestNotificationBody | None = None,
    _auth: AuthContext = Depends(require_admin_csrf),
):
    channel = body.channel if body else None
    channel_id = body.channel_id if body else None
    if channel is not None:
        channel = channel.strip().lower()
        if channel not in {"webhook", "feishu", "email", "wechat"}:
            raise validation_error("channel 必须为 webhook|feishu|email|wechat")
    db = get_db(request)
    outbox_id = outbox.enqueue_test_notification(
        db,
        request.app.state.settings,
        channel=channel,
        channel_id=channel_id,
    )
    return {"outbox_id": outbox_id}
