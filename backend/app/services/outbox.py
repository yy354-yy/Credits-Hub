"""Notification outbox: legacy settings notification + configurable channels.

Two compatible layers share one durable outbox:

* Legacy ``settings.notification`` (mode none/webhook/feishu/wechat/email plus
  environment credentials) keeps old callers and existing tests working.
* ``notification_channels`` rows (item 20) are admin-managed external channels
  with per-channel event subscriptions, config and Fernet-encrypted secrets.

Sensitive config fields (``webhook_url`` for Feishu/WeChat/webhook bots and
``smtp_password`` for email) are encrypted with the application Fernet key and
never stored in plaintext, returned by an API, written to a log, or embedded in
an error message. Responses mask them as ``***`` and add ``has_*`` flags.

Supported channels: Feishu custom bot webhook, WeCom (企业微信) group robot
webhook, SMTP email, generic HTTPS webhook. Personal WeChat has no official bot
API, so the feasible ``wechat`` implementation is the WeCom group robot.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import random
import smtplib
import time
from email.message import EmailMessage
from typing import Any
from urllib.parse import urlparse

from ..core.clock import now_ts, to_iso
from ..core.errors import ApiError, not_found, validation_error
from ..core.redaction import safe_log_fields
from ..db import repositories as repo
from ..db.connection import Database

logger = logging.getLogger("hub.outbox")
MAX_ATTEMPTS = 3
NOTIFICATION_MODES = ("none", "webhook", "feishu", "email", "wechat")
CHANNEL_TYPES = ("feishu", "wechat", "email", "webhook")
EVENT_NAMES = (
    "announcement.published",
    "checkin.failed",
    "balance.low",
    "auth.expired",
    "test",
)
TRIGGER_EVENTS = EVENT_NAMES[:-1]
CHANNEL_ALLOWED_CONFIG: dict[str, set[str]] = {
    "feishu": {"webhook_url"},
    "wechat": {"webhook_url"},
    "webhook": {"webhook_url"},
    "email": {
        "smtp_host",
        "smtp_port",
        "smtp_username",
        "smtp_password",
        "from_addr",
        "to_addrs",
        "use_tls",
    },
}
SENSITIVE_FIELDS = {"webhook_url", "smtp_password"}
_SECRET_BINDING = {
    "platform_id": "notification",
    "format": "CHANNEL_CONFIG",
    "version": 1,
}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _mask_email(value: str | None) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    if "@" not in text:
        return "***"
    local, domain = text.split("@", 1)
    return (local[:1] or "*") + "***@" + domain


def _valid_url(value: str | None) -> str | None:
    text = (value or "").strip()
    if not text:
        return None
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    return text


def _https_url(value: str | None) -> str | None:
    text = _valid_url(value)
    if not text:
        return None
    return text if urlparse(text).scheme == "https" else None


def _host_of(value: str | None) -> str | None:
    if not value:
        return None
    parsed = urlparse(str(value).strip())
    return parsed.hostname or None


def _stored(conn) -> dict[str, Any]:
    value = repo.get_setting(conn, "notification", None)
    return value if isinstance(value, dict) else {}


def _cfg_get(config: Any, key: str, default: Any = None) -> Any:
    if isinstance(config, dict):
        return config.get(key, default)
    return getattr(config, key, default)


def _resolve_cipher(settings, cipher):
    if cipher is not None:
        return cipher
    key_file = getattr(settings, "key_file", None)
    if key_file is None:
        return None
    try:
        from ..core.security import CredentialCipher

        return CredentialCipher.from_key_file(key_file)
    except Exception:  # noqa: BLE001 - caller may still deliver legacy channels
        return None


def _binding(channel_id: str) -> dict[str, Any]:
    return {"account_id": channel_id, **_SECRET_BINDING}


def _encrypt_secrets(cipher, channel_id: str, secrets: dict[str, Any]) -> bytes | None:
    cleaned = {
        key: str(value)
        for key, value in secrets.items()
        if value is not None and str(value) != ""
    }
    if not cleaned:
        return None
    if cipher is None:
        raise ApiError("CONFIG_ERROR", "通知渠道加密密钥不可用", 500)
    plaintext = json.dumps(cleaned, ensure_ascii=False, separators=(",", ":"))
    return cipher.encrypt(plaintext, **_binding(channel_id))


def _decrypt_secrets(cipher, row: dict[str, Any]) -> dict[str, Any]:
    blob = row.get("secret_ciphertext")
    if not blob or cipher is None:
        return {}
    try:
        decrypted = cipher.decrypt(bytes(blob), **_binding(row["id"]))
        if isinstance(decrypted, (bytes, bytearray)):
            decrypted = decrypted.decode("utf-8")
        payload = json.loads(decrypted)
    except Exception:  # noqa: BLE001 - delivery reports failure without leaking
        return {}
    return payload if isinstance(payload, dict) else {}


def _parse_events(raw: Any) -> list[str]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            raw = []
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if isinstance(item, str)]


def _parse_config(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            raw = {}
    return raw if isinstance(raw, dict) else {}


# --------------------------------------------------------------------------- #
# legacy settings notification (kept compatible)
# --------------------------------------------------------------------------- #
def _legacy_channel_state(conn, settings) -> dict[str, dict[str, Any]]:
    stored = _stored(conn)
    allowlist = [str(host) for host in settings.webhook_allowlist]
    webhook_url = stored.get("webhook_url")
    webhook_valid = _https_url(webhook_url)
    webhook_ok = bool(webhook_valid and _host_of(webhook_valid) in set(allowlist))

    feishu_url = _https_url(getattr(settings, "feishu_webhook_url", ""))
    wechat_url = _https_url(getattr(settings, "wechat_webhook_url", ""))
    smtp_host = str(getattr(settings, "smtp_host", "") or "").strip()
    smtp_from = str(getattr(settings, "smtp_from", "") or "").strip()
    smtp_to = str(getattr(settings, "smtp_to", "") or "").strip()
    email_ok = bool(smtp_host and smtp_from and smtp_to)

    return {
        "none": {"configured": False},
        "webhook": {
            "configured": webhook_ok,
            "url": webhook_valid if webhook_ok else None,
            "target": _host_of(webhook_valid) if webhook_ok else None,
            "source": "database" if webhook_valid else "none",
        },
        "feishu": {
            "configured": bool(feishu_url),
            "url": feishu_url,
            "secret": getattr(settings, "feishu_webhook_secret", "") or "",
            "target": _host_of(feishu_url),
            "source": "env" if feishu_url else "none",
        },
        "wechat": {
            "configured": bool(wechat_url),
            "url": wechat_url,
            "target": _host_of(wechat_url),
            "source": "env" if wechat_url else "none",
        },
        "email": {
            "configured": email_ok,
            "target": _mask_email(smtp_to) if email_ok else None,
            "source": "env" if email_ok else "none",
        },
    }


def legacy_channels_status(conn, settings) -> list[dict[str, Any]]:
    states = _legacy_channel_state(conn, settings)
    notes = {
        "webhook": "通用 HTTPS Webhook（域名白名单）",
        "feishu": "飞书自定义机器人 Webhook（可选签名校验）",
        "email": "SMTP 邮件通知",
        "wechat": "企业微信群机器人 Webhook（个人微信无官方 Bot API）",
    }
    return [
        {
            "channel": channel,
            "configured": bool(states[channel]["configured"]),
            "target": states[channel].get("target"),
            "credentials_source": states[channel].get("source", "none"),
            "note": notes[channel],
        }
        for channel in ("webhook", "feishu", "email", "wechat")
    ]


# Preserve the old symbol for callers/tests of the first iteration.
channels_status = legacy_channels_status


def notification_config(conn, settings) -> dict[str, Any]:
    stored = _stored(conn)
    mode = stored.get("mode", "none")
    if mode not in NOTIFICATION_MODES:
        mode = "none"
    states = _legacy_channel_state(conn, settings)
    allowlist = [str(host) for host in settings.webhook_allowlist]
    configured = bool(states[mode]["configured"])
    return {
        "mode": mode,
        "configured": configured,
        "webhook_url": stored.get("webhook_url"),
        "email": stored.get("email"),
        "webhook_host_allowlist": allowlist,
        "channels": legacy_channels_status(conn, settings),
    }


def settings_view(conn, settings) -> dict[str, Any]:
    config = notification_config(conn, settings)
    return {
        "mode": config["mode"],
        "configured": config["configured"],
        "webhook_host_allowlist": config["webhook_host_allowlist"],
        "channels": config["channels"],
    }


# --------------------------------------------------------------------------- #
# admin-managed channels (item 20)
# --------------------------------------------------------------------------- #
def channel_out(row: dict[str, Any]) -> dict[str, Any]:
    """Masked channel object; secrets are never echoed in plaintext."""
    channel = row["channel"]
    base = _parse_config(row.get("config_json"))
    config: dict[str, Any] = {}
    allowed = CHANNEL_ALLOWED_CONFIG.get(channel, set())
    for key, value in base.items():
        if key in allowed and key not in SENSITIVE_FIELDS:
            config[key] = value
    has_secret = row.get("secret_ciphertext") is not None
    if channel in {"feishu", "wechat", "webhook"}:
        config["webhook_url"] = "***" if has_secret else ""
        config["has_webhook_url"] = has_secret
    else:
        config["smtp_password"] = "***" if has_secret else ""
        config["has_smtp_password"] = has_secret
    return {
        "id": row["id"],
        "channel": channel,
        "name": row["name"],
        "enabled": bool(row["enabled"]),
        "events": _parse_events(row.get("events_json")),
        "config": config,
        "created_at": to_iso(row["created_at"]),
        "updated_at": to_iso(row["updated_at"]),
    }


def list_channel_views(conn) -> list[dict[str, Any]]:
    return [channel_out(row) for row in repo.list_notification_channels(conn)]


def _validate_events(events: list[str]) -> list[str]:
    cleaned: list[str] = []
    for item in events:
        event = str(item).strip()
        if event not in EVENT_NAMES:
            raise validation_error("events 含未知事件")
        if event not in cleaned:
            cleaned.append(event)
    return cleaned


def _split_config(
    channel: str,
    incoming: dict[str, Any],
    existing_config: dict[str, Any],
    existing_secrets: dict[str, Any],
    *,
    channel_changed: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    allowed = CHANNEL_ALLOWED_CONFIG[channel]
    nonsensitive = {} if channel_changed else {
        key: value
        for key, value in existing_config.items()
        if key in allowed and key not in SENSITIVE_FIELDS
    }
    secrets = {} if channel_changed else {
        key: value
        for key, value in existing_secrets.items()
        if key in allowed and key in SENSITIVE_FIELDS
    }
    for key, value in (incoming or {}).items():
        if key not in allowed:
            continue
        if key in SENSITIVE_FIELDS:
            if value is None or value == "***":
                continue
            secrets[key] = str(value)
            continue
        if key == "to_addrs":
            if isinstance(value, str):
                value = [part.strip() for part in value.split(",") if part.strip()]
            elif isinstance(value, list):
                value = [str(part).strip() for part in value if str(part).strip()]
            else:
                raise validation_error("config.to_addrs 必须是邮箱列表")
        if key == "smtp_port":
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise validation_error("config.smtp_port 必须是整数")
        if key == "use_tls":
            value = bool(value)
        nonsensitive[key] = value
    return nonsensitive, secrets


def _validate_config(channel: str, config: dict[str, Any], secrets: dict[str, Any]) -> None:
    if channel in {"feishu", "wechat", "webhook"}:
        if not _valid_url(secrets.get("webhook_url")):
            raise validation_error("config.webhook_url 必须是合法的 HTTP(S) URL")
        return
    host = str(config.get("smtp_host") or "").strip()
    sender = str(config.get("from_addr") or "").strip()
    recipients = config.get("to_addrs") or []
    port = config.get("smtp_port", 587)
    if not host:
        raise validation_error("config.smtp_host 不能为空")
    if not sender:
        raise validation_error("config.from_addr 不能为空")
    if not isinstance(recipients, list) or not recipients:
        raise validation_error("config.to_addrs 不能为空")
    if not isinstance(port, int) or port < 1 or port > 65535:
        raise validation_error("config.smtp_port 不合法")


def create_channel(
    db: Database,
    cipher,
    *,
    channel: str,
    name: str,
    enabled: bool = True,
    events: list[str] | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if channel not in CHANNEL_TYPES:
        raise validation_error("channel 必须为 feishu|wechat|email|webhook")
    clean_name = (name or "").strip()
    if not clean_name:
        raise validation_error("name 不能为空")
    event_list = _validate_events(
        list(events) if events is not None else list(TRIGGER_EVENTS)
    )
    nonsensitive, secrets = _split_config(
        channel, config or {}, {}, {}, channel_changed=True
    )
    _validate_config(channel, nonsensitive, secrets)
    channel_id = repo.new_channel_id()
    secret_blob = _encrypt_secrets(cipher, channel_id, secrets)
    with db.write() as conn:
        repo.create_notification_channel(
            conn,
            channel_id=channel_id,
            channel=channel,
            name=clean_name,
            enabled=enabled,
            events=event_list,
            config=nonsensitive,
            secret_ciphertext=secret_blob,
        )
        row = repo.get_notification_channel(conn, channel_id)
    return channel_out(row)


def update_channel(
    db: Database,
    cipher,
    channel_id: str,
    *,
    channel: str | None = None,
    name: str | None = None,
    enabled: bool | None = None,
    events: list[str] | None = None,
    config: dict[str, Any] | None = None,
    fields_set: set[str] | None = None,
) -> dict[str, Any]:
    with db.read() as conn:
        row = repo.get_notification_channel(conn, channel_id)
    if row is None:
        raise not_found("通知渠道不存在")
    new_channel = channel or row["channel"]
    if new_channel not in CHANNEL_TYPES:
        raise validation_error("channel 必须为 feishu|wechat|email|webhook")
    channel_changed = new_channel != row["channel"]
    if name is not None:
        clean_name = name.strip()
        if not clean_name:
            raise validation_error("name 不能为空")
    else:
        clean_name = row["name"]
    if events is not None:
        event_list = _validate_events(list(events))
    else:
        event_list = _parse_events(row.get("events_json"))
    existing_config = {} if channel_changed else _parse_config(row.get("config_json"))
    existing_secrets = {} if channel_changed else _decrypt_secrets(cipher, row)
    config_provided = bool(fields_set is None or "config" in fields_set)
    if not config_provided and not channel_changed:
        # No config change: keep existing values verbatim.
        nonsensitive = existing_config
        secrets = existing_secrets
    else:
        nonsensitive, secrets = _split_config(
            new_channel,
            config or {},
            existing_config,
            existing_secrets,
            channel_changed=channel_changed,
        )
    _validate_config(new_channel, nonsensitive, secrets)
    secret_blob = _encrypt_secrets(cipher, channel_id, secrets)
    with db.write() as conn:
        repo.update_notification_channel(
            conn,
            channel_id,
            channel=new_channel,
            name=clean_name,
            enabled=bool(row["enabled"]) if enabled is None else bool(enabled),
            events_json=json.dumps(event_list, ensure_ascii=False),
            config_json=json.dumps(nonsensitive, ensure_ascii=False),
            secret_ciphertext=secret_blob,
        )
        updated = repo.get_notification_channel(conn, channel_id)
    return channel_out(updated)


def delete_channel(db: Database, channel_id: str) -> None:
    with db.write() as conn:
        if not repo.delete_notification_channel(conn, channel_id):
            raise not_found("通知渠道不存在")


# --------------------------------------------------------------------------- #
# delivery helpers
# --------------------------------------------------------------------------- #
def feishu_payload(text: str, *, secret: str = "", timestamp: int | None = None) -> dict[str, Any]:
    """Build a Feishu custom-bot text payload (signed when a secret is set)."""
    body: dict[str, Any] = {"msg_type": "text", "content": {"text": text}}
    if secret:
        ts = int(timestamp if timestamp is not None else time.time())
        string_to_sign = f"{ts}\n{secret}".encode("utf-8")
        digest = hmac.new(string_to_sign, b"", hashlib.sha256).digest()
        body["timestamp"] = str(ts)
        body["sign"] = base64.b64encode(digest).decode("ascii")
    return body


def wechat_payload(text: str) -> dict[str, Any]:
    return {"msgtype": "text", "text": {"content": text}}


def _send_webhook(url: str, payload: dict[str, Any]) -> None:
    import httpx

    with httpx.Client(timeout=10.0, follow_redirects=False, trust_env=False) as client:
        response = client.post(
            url,
            json={
                "kind": payload.get("kind", "notice"),
                "event": payload.get("event"),
                "text": payload.get("text", ""),
                "platform_id": payload.get("platform_id"),
            },
            headers={"Content-Type": "application/json"},
        )
    if not (200 <= response.status_code < 300):
        raise RuntimeError(f"webhook returned HTTP {response.status_code}")


def _send_feishu(url: str, secret: str, text: str) -> None:
    import httpx

    with httpx.Client(timeout=10.0, follow_redirects=False, trust_env=False) as client:
        response = client.post(
            url,
            json=feishu_payload(text, secret=secret),
            headers={"Content-Type": "application/json"},
        )
    if not (200 <= response.status_code < 300):
        raise RuntimeError(f"feishu returned HTTP {response.status_code}")


def _send_wechat(url: str, text: str) -> None:
    import httpx

    with httpx.Client(timeout=10.0, follow_redirects=False, trust_env=False) as client:
        response = client.post(
            url,
            json=wechat_payload(text),
            headers={"Content-Type": "application/json"},
        )
    if not (200 <= response.status_code < 300):
        raise RuntimeError(f"wechat returned HTTP {response.status_code}")


def _send_email(config: Any, subject: str, text: str) -> None:
    """Send SMTP mail; accepts a channel config dict or legacy Settings."""
    host = str(_cfg_get(config, "smtp_host", "") or "").strip()
    port = int(_cfg_get(config, "smtp_port", 587) or 587)
    sender = str(
        _cfg_get(config, "from_addr", "") or _cfg_get(config, "smtp_from", "") or ""
    ).strip()
    raw_to = _cfg_get(config, "to_addrs", None)
    if raw_to is None:
        raw_to = _cfg_get(config, "smtp_to", "")
    if isinstance(raw_to, list):
        recipients = [str(part).strip() for part in raw_to if str(part).strip()]
    else:
        recipients = [part.strip() for part in str(raw_to).split(",") if part.strip()]
    if not host or not sender or not recipients:
        raise RuntimeError("smtp not configured")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message.set_content(text)
    username = str(_cfg_get(config, "smtp_username", "") or "")
    password = str(_cfg_get(config, "smtp_password", "") or "")
    use_tls = bool(_cfg_get(config, "use_tls", _cfg_get(config, "smtp_use_tls", True)))
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=10) as smtp:
            if username:
                smtp.login(username, password)
            smtp.send_message(message)
        return
    with smtplib.SMTP(host, port, timeout=10) as smtp:
        if use_tls:
            smtp.starttls()
        if username:
            smtp.login(username, password)
        smtp.send_message(message)


def _deliver_to_target(
    *,
    channel: str,
    target: dict[str, Any],
    config: Any,
    payload: dict[str, Any],
    text: str,
    subject: str,
) -> None:
    if channel == "webhook":
        _send_webhook(str(target["url"]), payload)
    elif channel == "feishu":
        _send_feishu(
            str(target["url"]), str(target.get("secret") or ""), text
        )
    elif channel == "wechat":
        _send_wechat(str(target["url"]), text)
    elif channel == "email":
        _send_email(config, subject, text)
    else:
        raise RuntimeError("unknown notification channel")


# --------------------------------------------------------------------------- #
# enqueue / dispatch
# --------------------------------------------------------------------------- #
def _legacy_target(conn, settings, channel: str | None = None) -> tuple[str, dict[str, Any]]:
    config = notification_config(conn, settings)
    mode = channel or config["mode"]
    if mode not in NOTIFICATION_MODES:
        mode = "none"
    if mode == "none":
        return "none", {}
    state = _legacy_channel_state(conn, settings)[mode]
    if not state.get("configured"):
        return mode, {"configured": False}
    target = {"configured": True, "url": state.get("url"), "secret": state.get("secret", "")}
    if mode == "email":
        target["config"] = settings
    return mode, target


def enqueue_channel_test(db: Database, settings, channel_id: str) -> str:
    with db.read() as conn:
        row = repo.get_notification_channel(conn, channel_id)
    if row is None:
        raise not_found("通知渠道不存在")
    with db.write() as conn:
        outbox_id = repo.enqueue_notification(
            conn,
            dedup_key=f"test:{channel_id}:{now_ts()}:{random.randint(1, 1_000_000)}",
            kind="test",
            payload={
                "text": "这是一条测试通知：AI Credits Hub 通知通道可用。",
                "kind": "test",
                "title": "AI Credits Hub 测试通知",
                "event": "test",
                "channel_id": channel_id,
                "channel_type": row["channel"],
            },
            due_at=now_ts(),
        )
    return outbox_id


def enqueue_test_notification(
    db: Database,
    settings,
    channel: str | None = None,
    *,
    channel_id: str | None = None,
) -> str:
    if channel_id:
        return enqueue_channel_test(db, settings, channel_id)
    target = (channel or "").strip().lower() or None
    if target is None:
        with db.read() as conn:
            config = notification_config(conn, settings)
            enabled = repo.list_enabled_notification_channels(conn)
        # Prefer an enabled admin-managed channel; fall back to the legacy
        # configured environment channel (settings page) for compatibility.
        if enabled:
            return enqueue_channel_test(db, settings, enabled[0]["id"])
        if config["configured"] and config["mode"] != "none":
            target = config["mode"]
        else:
            raise ApiError("NOT_CONFIGURED", "通知渠道未配置", 409)
    if target not in NOTIFICATION_MODES or target == "none":
        raise ApiError("NOT_CONFIGURED", "通知渠道未配置", 409)
    with db.write() as conn:
        state = _legacy_channel_state(conn, settings)[target]
        if not state.get("configured"):
            raise ApiError("NOT_CONFIGURED", "通知渠道未配置", 409)
        outbox_id = repo.enqueue_notification(
            conn,
            dedup_key=f"test:{target}:{now_ts()}:{random.randint(1, 1_000_000)}",
            kind="test",
            payload={
                "text": "这是一条测试通知：AI Credits Hub 通知通道可用。",
                "kind": "test",
                "title": "AI Credits Hub 测试通知",
                "event": "test",
                "channel": target,
            },
            due_at=now_ts(),
        )
    return outbox_id


def _event_channels(conn, event: str) -> list[dict[str, Any]]:
    rows = repo.list_enabled_notification_channels(conn)
    return [row for row in rows if event in _parse_events(row.get("events_json"))]


def enqueue_event(
    db: Database,
    settings,
    *,
    kind: str,
    payload: dict[str, Any],
    dedup_key: str,
    event: str | None = None,
) -> str | None:
    """Queue an event on every subscribed enabled channel (+ legacy if set)."""
    event_name = event or str(payload.get("event") or "")
    first_id: str | None = None
    with db.write() as conn:
        legacy_config = notification_config(conn, settings)
        legacy_ok = bool(
            legacy_config["configured"] and legacy_config["mode"] != "none"
        )
        subscribed = _event_channels(conn, event_name) if event_name else []
        if not legacy_ok and not subscribed:
            return None
        base_payload = {
            **payload,
            "event": event_name or kind,
            "kind": kind,
        }
        if legacy_ok:
            out_id = repo.enqueue_notification(
                conn,
                dedup_key=f"{dedup_key}|legacy",
                kind=kind,
                payload={**base_payload, "channel": legacy_config["mode"]},
                due_at=now_ts(),
            )
            first_id = first_id or out_id
        for row in subscribed:
            out_id = repo.enqueue_notification(
                conn,
                dedup_key=f"{dedup_key}|{row['id']}",
                kind=kind,
                payload={
                    **base_payload,
                    "channel_id": row["id"],
                    "channel_type": row["channel"],
                },
                due_at=now_ts(),
            )
            first_id = first_id or out_id
    return first_id


def enqueue_incident(
    db: Database,
    settings,
    *,
    kind: str,
    account_id: str,
    platform_id: str,
    business_date: str,
    summary: str,
    event: str | None = None,
) -> str | None:
    return enqueue_event(
        db,
        settings,
        kind=kind,
        event=event,
        payload={
            "text": f"{summary}（{platform_id}）",
            "platform_id": platform_id,
            "business_date": business_date,
        },
        dedup_key=f"{kind}:{account_id}:{business_date}",
    )


def enqueue_announcement_event(
    db: Database, settings, announcement: dict[str, Any]
) -> str | None:
    title = str(announcement.get("title") or "系统公告")
    body = str(announcement.get("body") or "").strip().replace("\n", " ")
    if len(body) > 180:
        body = body[:177] + "…"
    return enqueue_event(
        db,
        settings,
        kind="announcement.published",
        event="announcement.published",
        payload={
            "text": f"【系统公告】{title}\n{body}",
            "title": title,
            "announcement_id": announcement.get("id"),
        },
        dedup_key=(
            f"announcement.published:{announcement.get('id')}:"
            f"{announcement.get('published_at') or announcement.get('updated_at')}"
        ),
    )


def dispatch_event(
    db: Database,
    settings,
    *,
    event: str,
    payload: dict[str, Any],
    dedup_key: str | None = None,
) -> str | None:
    """Unified dispatch entry point for external event triggers."""
    return enqueue_event(
        db,
        settings,
        kind=event,
        event=event,
        payload=payload,
        dedup_key=dedup_key or f"{event}:{now_ts()}",
    )


# --------------------------------------------------------------------------- #
# delivery
# --------------------------------------------------------------------------- #
def process_due(db: Database, settings, *, limit: int = 5, cipher=None) -> int:
    resolved_cipher = _resolve_cipher(settings, cipher)
    processed = 0
    for _ in range(limit):
        with db.read() as conn:
            row = repo.claim_due_notification(conn, now=now_ts())
        if row is None:
            break
        _deliver(db, settings, row, resolved_cipher)
        processed += 1
    return processed


def _deliver(db: Database, settings, row: dict, cipher=None) -> None:
    payload = json.loads(row["payload_json"])
    text = str(payload.get("text", ""))
    subject = str(payload.get("title") or "AI Credits Hub 通知")
    channel_id = payload.get("channel_id")
    ok = False
    try:
        if channel_id:
            with db.read() as conn:
                channel_row = repo.get_notification_channel(conn, str(channel_id))
            if channel_row is None:
                raise RuntimeError("channel not found")
            channel_type = channel_row["channel"]
            if channel_type not in CHANNEL_TYPES:
                raise RuntimeError("unknown channel type")
            config = {
                **_parse_config(channel_row.get("config_json")),
                **_decrypt_secrets(cipher, channel_row),
            }
            if channel_type in {"feishu", "wechat", "webhook"}:
                url = str(config.get("webhook_url") or "")
                if not url:
                    raise RuntimeError("channel config missing")
                target = {
                    "url": url,
                    "secret": str(config.get("secret") or ""),
                }
            else:
                target = {}
            _deliver_to_target(
                channel=channel_type,
                target=target,
                config=config,
                payload=payload,
                text=text,
                subject=subject,
            )
        else:
            requested = payload.get("channel")
            with db.read() as conn:
                config_view = notification_config(conn, settings)
                channel = str(requested or config_view["mode"])
                mode, target = _legacy_target(
                    conn, settings, channel if requested else None
                )
            if mode == "none":
                ok = True
            elif not target.get("configured"):
                ok = False
            else:
                _deliver_to_target(
                    channel=mode,
                    target=target,
                    config=target.get("config", settings),
                    payload=payload,
                    text=text,
                    subject=subject,
                )
                ok = True
    except Exception:  # noqa: BLE001 - outbox must not break business results
        ok = False
        logger.warning(
            "notification delivery failed %s",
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
