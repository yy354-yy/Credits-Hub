"""Notification outbox.

Modes: `none` (nothing is sent), `webhook` (https only, fixed allowlist), and
`email` (accepted in settings but not implemented in v1, so it never counts as
configured). Notification payloads never contain tokens, raw responses or full
account ids.
"""
from __future__ import annotations

import json
import logging
import random
from typing import Any
from urllib.parse import urlparse

from ..core.clock import now_ts
from ..core.errors import ApiError
from ..core.redaction import safe_log_fields
from ..db import repositories as repo
from ..db.connection import Database

logger = logging.getLogger("hub.outbox")
MAX_ATTEMPTS = 3


def notification_config(conn, settings) -> dict[str, Any]:
    stored = repo.get_setting(conn, "notification", None) or {}
    mode = stored.get("mode", "none")
    allowlist = list(settings.webhook_allowlist)
    webhook_url = stored.get("webhook_url")
    email = stored.get("email")
    configured = False
    if mode == "webhook" and webhook_url:
        parsed = urlparse(webhook_url)
        configured = (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.hostname in allowlist
        )
    # email is intentionally not configured in v1 (no SMTP sender implemented)
    return {
        "mode": mode,
        "configured": configured,
        "webhook_url": webhook_url,
        "email": email,
        "webhook_host_allowlist": allowlist,
    }


def settings_view(conn, settings) -> dict[str, Any]:
    config = notification_config(conn, settings)
    return {
        "mode": config["mode"],
        "configured": config["configured"],
        "webhook_host_allowlist": config["webhook_host_allowlist"],
    }


def enqueue_test_notification(db: Database, settings) -> str:
    with db.write() as conn:
        config = notification_config(conn, settings)
        if not config["configured"]:
            raise ApiError("NOT_CONFIGURED", "通知渠道未配置", 409)
        outbox_id = repo.enqueue_notification(
            conn,
            dedup_key=f"test:{now_ts()}:{random.randint(1, 1_000_000)}",
            kind="test",
            payload={
                "text": "这是一条测试通知：AI Credits Hub 通知通道可用。",
                "kind": "test",
            },
            due_at=now_ts(),
        )
    return outbox_id


def enqueue_incident(
    db: Database,
    settings,
    *,
    kind: str,
    account_id: str,
    platform_id: str,
    business_date: str,
    summary: str,
) -> str | None:
    with db.write() as conn:
        config = notification_config(conn, settings)
        if not config["configured"] or config["mode"] != "webhook":
            return None
        return repo.enqueue_notification(
            conn,
            dedup_key=f"{kind}:{account_id}:{business_date}",
            kind=kind,
            payload={
                "text": f"{summary}（{platform_id}）",
                "kind": kind,
                "platform_id": platform_id,
                "business_date": business_date,
            },
            due_at=now_ts(),
        )


def process_due(db: Database, settings, *, limit: int = 5) -> int:
    processed = 0
    for _ in range(limit):
        with db.read() as conn:
            row = repo.claim_due_notification(conn, now=now_ts())
        if row is None:
            break
        _deliver(db, settings, row)
        processed += 1
    return processed


def _deliver(db: Database, settings, row: dict) -> None:
    with db.read() as conn:
        config = notification_config(conn, settings)
    if config["mode"] == "none":
        with db.write() as conn:
            repo.finish_notification(conn, row["id"], state="SENT")
        return
    if config["mode"] != "webhook" or not config["configured"]:
        with db.write() as conn:
            repo.finish_notification(conn, row["id"], state="FAILED")
        return
    payload = json.loads(row["payload_json"])
    try:
        import httpx

        with httpx.Client(timeout=10.0, follow_redirects=False, trust_env=False) as client:
            response = client.post(
                config["webhook_url"],
                json={
                    "kind": payload.get("kind", "notice"),
                    "text": payload.get("text", ""),
                    "platform_id": payload.get("platform_id"),
                },
                headers={"Content-Type": "application/json"},
            )
        ok = 200 <= response.status_code < 300
    except Exception:  # noqa: BLE001 - outbox must not break business results
        ok = False
        logger.warning(
            "webhook delivery failed %s",
            safe_log_fields({"trace_id": row["id"], "phase": "OUTBOX"}),
        )
    with db.write() as conn:
        if ok:
            repo.finish_notification(conn, row["id"], state="SENT")
        elif int(row["attempts"]) >= MAX_ATTEMPTS:
            repo.finish_notification(conn, row["id"], state="FAILED")
        else:
            repo.finish_notification(
                conn,
                row["id"],
                state="RETRY",
                due_at=now_ts() + 60 * max(1, int(row["attempts"])),
            )
