"""System announcements: CRUD, publish/offline and active display (item 19)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ..core.clock import from_iso, now_ts, to_iso
from ..core.errors import not_found, validation_error
from ..db import repositories as repo
from ..services import outbox
from .deps import AuthContext, get_db, require_admin, require_admin_csrf

router = APIRouter(prefix="/announcements", tags=["announcements"])

LEVELS = ("info", "warning", "critical")
STATUSES = ("draft", "published", "offline")


class AnnouncementCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    # Canonical field is ``body``; ``content`` is accepted for compatibility
    # with the earlier request shape.
    body: str | None = Field(default=None, max_length=20000)
    content: str | None = Field(default=None, max_length=20000)
    level: str = Field(default="info", max_length=16)
    pinned: bool = False
    publish_at: str | None = None
    expires_at: str | None = None


class AnnouncementPutBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=120)
    body: str | None = Field(default=None, max_length=20000)
    content: str | None = Field(default=None, max_length=20000)
    level: str | None = Field(default=None, max_length=16)
    pinned: bool | None = None
    publish_at: str | None = None
    expires_at: str | None = None


def _parse_time(value: str | None, field: str) -> int | None:
    if value is None:
        return None
    try:
        return from_iso(value)
    except (TypeError, ValueError):
        raise validation_error(f"{field} 必须是 ISO8601 时间")


def _validate_level(level: str) -> str:
    if level not in LEVELS:
        raise validation_error("level 必须为 info|warning|critical")
    return level


def _out(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "body": row["body"],
        "level": row["level"],
        "pinned": bool(row["pinned"]),
        "status": row["status"],
        "published_at": to_iso(row.get("published_at")),
        "expires_at": to_iso(row.get("expires_at")),
        "created_at": to_iso(row["created_at"]),
        "updated_at": to_iso(row["updated_at"]),
    }


def _get_or_404(conn, announcement_id: str) -> dict[str, Any]:
    row = repo.get_announcement(conn, announcement_id)
    if row is None:
        raise not_found("公告不存在")
    return row


@router.get("")
def list_announcements(
    request: Request,
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int | None = Query(default=None, ge=1, le=100),
    limit: int | None = Query(default=None, ge=1, le=100),
    _auth: AuthContext = Depends(require_admin),
):
    normalized_status = None
    if status is not None:
        normalized_status = status.strip().lower()
        if normalized_status not in STATUSES:
            raise validation_error("status 必须为 draft|published|offline")
    effective_size = page_size or limit or 20
    db = get_db(request)
    offset = (page - 1) * effective_size
    with db.read() as conn:
        rows = repo.list_announcements(
            conn, status=normalized_status, limit=effective_size, offset=offset
        )
        total = repo.count_announcements(conn, status=normalized_status)
    return {"items": [_out(row) for row in rows], "total": total}


@router.get("/active")
def active_announcements(request: Request):
    """Public display: published, non-expired announcements for the console banner."""
    db = get_db(request)
    with db.read() as conn:
        rows = repo.list_online_announcements(conn, now=now_ts())
    return {"items": [_out(row) for row in rows]}


# Backward-compatible alias kept from the first iteration of this endpoint.
@router.get("/online")
def online_announcements(request: Request):
    return active_announcements(request)


@router.get("/{announcement_id}")
def get_announcement(
    announcement_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_admin),
):
    db = get_db(request)
    with db.read() as conn:
        row = _get_or_404(conn, announcement_id)
    return _out(row)


@router.post("", status_code=201)
def create_announcement(
    request: Request,
    body: AnnouncementCreateBody,
    _auth: AuthContext = Depends(require_admin_csrf),
):
    title = body.title.strip()
    raw_content = body.body if body.body is not None else body.content
    content = (raw_content or "").strip()
    if not title or not content:
        raise validation_error("title/body 不能为空")
    level = _validate_level(body.level)
    publish_at = _parse_time(body.publish_at, "publish_at")
    expires_at = _parse_time(body.expires_at, "expires_at")
    db = get_db(request)
    with db.write() as conn:
        announcement_id = repo.create_announcement(
            conn,
            title=title,
            body=content,
            level=level,
            pinned=body.pinned,
            publish_at=publish_at,
            expires_at=expires_at,
        )
        repo.audit(
            conn,
            "announcement.create",
            announcement_id,
            f"level={level} pinned={int(body.pinned)}",
            actor=_auth.username,
        )
        row = _get_or_404(conn, announcement_id)
    return _out(row)


def _apply_announcement_update(
    announcement_id: str,
    request: Request,
    body: AnnouncementPutBody,
    auth: AuthContext,
) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True)
    if "title" in changes and changes["title"] is not None:
        changes["title"] = changes["title"].strip()
        if not changes["title"]:
            raise validation_error("title 不能为空")
    # Canonical ``body`` plus legacy ``content`` alias; ``body`` wins if both.
    legacy_content = changes.pop("content", None)
    if "body" in changes and changes["body"] is not None:
        changes["body"] = changes["body"].strip()
        if not changes["body"]:
            raise validation_error("body 不能为空")
    elif legacy_content is not None:
        content = str(legacy_content).strip()
        if not content:
            raise validation_error("body 不能为空")
        changes["body"] = content
    if "level" in changes and changes["level"] is not None:
        changes["level"] = _validate_level(changes["level"])
    if "publish_at" in changes:
        changes["publish_at"] = _parse_time(changes["publish_at"], "publish_at")
    if "expires_at" in changes:
        changes["expires_at"] = _parse_time(changes["expires_at"], "expires_at")
    db = get_db(request)
    with db.write() as conn:
        _get_or_404(conn, announcement_id)
        repo.update_announcement(conn, announcement_id, **changes)
        repo.audit(
            conn,
            "announcement.update",
            announcement_id,
            f"fields={','.join(sorted(changes))}",
            actor=auth.username,
        )
        row = _get_or_404(conn, announcement_id)
    return _out(row)


@router.put("/{announcement_id}")
def put_announcement(
    announcement_id: str,
    request: Request,
    body: AnnouncementPutBody,
    auth: AuthContext = Depends(require_admin_csrf),
):
    return _apply_announcement_update(announcement_id, request, body, auth)


@router.patch("/{announcement_id}")
def patch_announcement(
    announcement_id: str,
    request: Request,
    body: AnnouncementPutBody,
    auth: AuthContext = Depends(require_admin_csrf),
):
    return _apply_announcement_update(announcement_id, request, body, auth)


@router.post("/{announcement_id}/publish")
def publish_announcement(
    announcement_id: str,
    request: Request,
    auth: AuthContext = Depends(require_admin_csrf),
):
    db = get_db(request)
    with db.write() as conn:
        _get_or_404(conn, announcement_id)
        repo.publish_announcement(conn, announcement_id)
        repo.audit(
            conn,
            "announcement.publish",
            announcement_id,
            "status=published",
            actor=auth.username,
        )
        row = _get_or_404(conn, announcement_id)
    outbox.enqueue_announcement_event(db, request.app.state.settings, row)
    return _out(row)


@router.post("/{announcement_id}/offline")
def offline_announcement(
    announcement_id: str,
    request: Request,
    auth: AuthContext = Depends(require_admin_csrf),
):
    db = get_db(request)
    with db.write() as conn:
        _get_or_404(conn, announcement_id)
        repo.offline_announcement(conn, announcement_id)
        repo.audit(
            conn,
            "announcement.offline",
            announcement_id,
            "status=offline",
            actor=auth.username,
        )
        row = _get_or_404(conn, announcement_id)
    return _out(row)


@router.delete("/{announcement_id}", status_code=204)
def delete_announcement(
    announcement_id: str,
    request: Request,
    auth: AuthContext = Depends(require_admin_csrf),
):
    db = get_db(request)
    with db.write() as conn:
        _get_or_404(conn, announcement_id)
        repo.delete_announcement(conn, announcement_id)
        repo.audit(
            conn,
            "announcement.delete",
            announcement_id,
            "deleted",
            actor=auth.username,
        )
    return Response(status_code=204)
