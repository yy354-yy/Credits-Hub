"""Item 19: system announcements aligned with the frontend contract."""
from __future__ import annotations

from app.core.clock import now_ts, to_iso
from app.db import repositories as repo
from app.services import outbox
from app.services.users import create_user
from tests.helpers import login

_FIELDS = {
    "id",
    "title",
    "body",
    "level",
    "pinned",
    "status",
    "published_at",
    "expires_at",
    "created_at",
    "updated_at",
}


def _create(client, **overrides):
    body = {
        "title": "系统维护公告",
        "body": "今晚 23:00 进行例行维护。",
        "level": "info",
    }
    if "content" in overrides and "body" not in overrides:
        body.pop("body", None)
    body.update(overrides)
    return client.post("/api/v1/announcements", json=body)


def test_announcement_crud_publish_offline_and_active(authed):
    created = _create(authed, level="warning", pinned=True)
    assert created.status_code == 201, created.text
    draft = created.json()
    announcement_id = draft["id"]
    assert set(draft) == _FIELDS
    assert draft["status"] == "draft"
    assert draft["body"] == "今晚 23:00 进行例行维护。"
    assert draft["pinned"] is True
    assert draft["published_at"] is None
    assert draft["expires_at"] is None

    assert authed.get("/api/v1/announcements/active").json()["items"] == []
    listing = authed.get("/api/v1/announcements").json()
    assert listing["total"] == 1
    assert [item["id"] for item in listing["items"]] == [announcement_id]

    # PUT edits a draft; body/title/level/pinned/expires_at all work.
    updated = authed.put(
        f"/api/v1/announcements/{announcement_id}",
        json={
            "title": "系统维护公告（更新）",
            "body": "维护时间改为 23:30。",
            "level": "critical",
            "pinned": False,
            "expires_at": to_iso(now_ts() + 7200),
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["title"] == "系统维护公告（更新）"
    assert updated.json()["body"] == "维护时间改为 23:30。"
    assert updated.json()["level"] == "critical"
    assert updated.json()["pinned"] is False
    assert updated.json()["expires_at"] is not None
    assert updated.json()["status"] == "draft"

    published = authed.post(f"/api/v1/announcements/{announcement_id}/publish")
    assert published.status_code == 200, published.text
    first_published_at = published.json()["published_at"]
    assert published.json()["status"] == "published"
    assert first_published_at is not None
    assert set(published.json()) == _FIELDS

    # Published announcements remain editable (PATCH kept as compatibility).
    edited_published = authed.patch(
        f"/api/v1/announcements/{announcement_id}",
        json={"title": "已发布后修改", "content": "兼容 content 别名"},
    )
    assert edited_published.status_code == 200, edited_published.text
    assert edited_published.json()["status"] == "published"
    assert edited_published.json()["title"] == "已发布后修改"
    assert edited_published.json()["body"] == "兼容 content 别名"

    active = authed.get("/api/v1/announcements/active")
    assert active.status_code == 200, active.text
    items = active.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == announcement_id
    assert set(items[0]) == _FIELDS
    # Alias remains functional and returns the same payload.
    assert authed.get("/api/v1/announcements/online").json() == active.json()

    # Republish preserves the original published_at timestamp.
    offline = authed.post(f"/api/v1/announcements/{announcement_id}/offline")
    assert offline.status_code == 200, offline.text
    assert offline.json()["status"] == "offline"
    assert authed.get("/api/v1/announcements/active").json()["items"] == []
    republished = authed.post(f"/api/v1/announcements/{announcement_id}/publish")
    assert republished.status_code == 200, republished.text
    assert republished.json()["published_at"] == first_published_at

    assert authed.delete(f"/api/v1/announcements/{announcement_id}").status_code == 204
    assert authed.get(f"/api/v1/announcements/{announcement_id}").status_code == 404
    assert authed.post(f"/api/v1/announcements/{announcement_id}/publish").status_code == 404
    assert authed.delete(f"/api/v1/announcements/{announcement_id}").status_code == 404


def test_announcement_active_filtering_ordering_and_pagination(authed):
    now = now_ts()
    expired = _create(
        authed, title="已过期公告", expires_at=to_iso(now - 60), pinned=True
    )
    assert expired.status_code == 201, expired.text
    assert authed.post(
        f"/api/v1/announcements/{expired.json()['id']}/publish"
    ).status_code == 200

    older = _create(authed, title="普通公告")
    assert authed.post(
        f"/api/v1/announcements/{older.json()['id']}/publish"
    ).status_code == 200

    pinned = _create(authed, title="置顶公告", pinned=True)
    assert authed.post(
        f"/api/v1/announcements/{pinned.json()['id']}/publish"
    ).status_code == 200

    unexpired = _create(authed, title="有效公告", expires_at=to_iso(now + 3600))
    assert authed.post(
        f"/api/v1/announcements/{unexpired.json()['id']}/publish"
    ).status_code == 200

    active_ids = [
        item["id"]
        for item in authed.get("/api/v1/announcements/active").json()["items"]
    ]
    assert active_ids[0] == pinned.json()["id"]
    assert expired.json()["id"] not in active_ids
    assert set(active_ids) == {
        pinned.json()["id"],
        older.json()["id"],
        unexpired.json()["id"],
    }

    page1 = authed.get("/api/v1/announcements?page=1&page_size=2")
    assert page1.status_code == 200, page1.text
    body1 = page1.json()
    assert body1["total"] == 4
    assert len(body1["items"]) == 2
    page2 = authed.get("/api/v1/announcements?page=2&page_size=2").json()
    assert page2["total"] == 4
    assert len(page2["items"]) == 2
    assert {item["id"] for item in body1["items"]}.isdisjoint(
        {item["id"] for item in page2["items"]}
    )

    drafts = authed.get("/api/v1/announcements?status=draft").json()
    assert drafts["total"] == 0 and drafts["items"] == []
    published = authed.get("/api/v1/announcements?status=published").json()
    assert published["total"] == 4
    assert authed.get("/api/v1/announcements?status=PUBLISHED").json()["total"] == 4
    assert (
        authed.get("/api/v1/announcements?page=1&limit=1").json()["items"]
        and len(authed.get("/api/v1/announcements?page=1&limit=1").json()["items"]) == 1
    )

    # Legacy content alias on create and publish_at scheduling compatibility.
    legacy = _create(authed, title="兼容字段公告", content="旧 content 字段")
    assert legacy.status_code == 201, legacy.text
    assert legacy.json()["body"] == "旧 content 字段"
    scheduled = _create(authed, title="定时公告", publish_at=to_iso(now + 3600))
    assert scheduled.status_code == 201, scheduled.text
    assert authed.post(
        f"/api/v1/announcements/{scheduled.json()['id']}/publish"
    ).status_code == 200
    assert scheduled.json()["id"] not in [
        item["id"] for item in authed.get("/api/v1/announcements/active").json()["items"]
    ]
    moved = authed.put(
        f"/api/v1/announcements/{scheduled.json()['id']}",
        json={"publish_at": to_iso(now - 60)},
    )
    assert moved.status_code == 200, moved.text
    assert scheduled.json()["id"] in [
        item["id"] for item in authed.get("/api/v1/announcements/active").json()["items"]
    ]

    assert _create(authed, title="").status_code == 422
    assert _create(authed, body="").status_code == 422
    assert _create(authed, title="x", content="").status_code == 422
    assert _create(authed, level="important").status_code == 422
    assert _create(authed, expires_at="not-a-date").status_code == 422
    assert authed.get("/api/v1/announcements?status=UNKNOWN").status_code == 422


def test_announcement_permissions_and_publication_events(authed, monkeypatch):
    db = authed.app.state.db
    password = "test-password-123"
    create_user(db, "reader", password)

    created = _create(authed, title="权限测试公告")
    assert created.status_code == 201, created.text
    announcement_id = created.json()["id"]

    # Active display is public; management list/detail are admin-only and
    # normal logged-in users cannot write.
    headers = {"X-CSRF-Token": login(authed, "reader", password)["csrf_token"]}
    assert authed.get("/api/v1/announcements/active").status_code == 200
    assert authed.get("/api/v1/announcements").status_code == 403
    assert authed.get(f"/api/v1/announcements/{announcement_id}").status_code == 403
    assert _create(authed).status_code == 403
    assert authed.put(
        f"/api/v1/announcements/{announcement_id}", json={"title": "x"}
    ).status_code == 403
    assert authed.post(
        f"/api/v1/announcements/{announcement_id}/publish", headers=headers
    ).status_code == 403
    assert authed.delete(
        f"/api/v1/announcements/{announcement_id}"
    ).status_code == 403
    authed.cookies.clear()
    assert authed.get("/api/v1/announcements/active").status_code == 200
    assert authed.get("/api/v1/announcements").status_code == 401

    # Admin without CSRF fails; admin with CSRF succeeds.
    admin_login = login(authed)
    authed.headers.update({"X-CSRF-Token": admin_login["csrf_token"]})
    authed.headers.pop("X-CSRF-Token", None)
    assert _create(authed).status_code == 403
    authed.headers.update({"X-CSRF-Token": admin_login["csrf_token"]})

    # DB channel subscribed only to announcement.published receives the event.
    channel = authed.post(
        "/api/v1/notifications/channels",
        json={
            "channel": "feishu",
            "name": "公告渠道",
            "config": {
                "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/token-a"
            },
            "events": ["announcement.published"],
        },
    )
    assert channel.status_code == 201, channel.text
    channel_id = channel.json()["id"]
    other = authed.post(
        "/api/v1/notifications/channels",
        json={
            "channel": "webhook",
            "name": "失败渠道",
            "config": {"webhook_url": "https://hooks.example.com/notify"},
            "events": ["checkin.failed"],
        },
    )
    assert other.status_code == 201, other.text

    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        outbox,
        "_send_feishu",
        lambda url, secret, text: sent.append((url, secret, text)),
    )
    published = authed.post(f"/api/v1/announcements/{announcement_id}/publish")
    assert published.status_code == 200, published.text
    # Publishing again (idempotent) should not duplicate the event.
    assert authed.post(f"/api/v1/announcements/{announcement_id}/publish").status_code == 200

    with db.read() as conn:
        rows = repo.list_notification_outbox(conn, limit=20)
    announcement_events = [
        row for row in rows if row["kind"] == "announcement.published"
    ]
    assert len(announcement_events) == 1
    event_row = announcement_events[0]
    assert event_row["state"] == "PENDING"
    assert channel_id in event_row["payload_json"]
    assert other.json()["id"] not in event_row["payload_json"]
    assert "token-a" not in event_row["payload_json"]
    assert "系统公告" in event_row["payload_json"]

    assert outbox.process_due(db, authed.app.state.settings, cipher=authed.app.state.cipher) == 1
    assert len(sent) == 1
    assert sent[0][0].endswith("/token-a")


def test_publish_event_also_uses_legacy_configured_channel(authed):
    db = authed.app.state.db
    created = _create(authed, title="旧配置公告")
    assert created.status_code == 201, created.text
    # Mode none and no DB channels -> no outbox row.
    assert authed.post(
        f"/api/v1/announcements/{created.json()['id']}/publish"
    ).status_code == 200
    with db.read() as conn:
        assert repo.list_notification_outbox(conn, limit=10) == []

    from dataclasses import replace

    authed.app.state.settings = replace(
        authed.app.state.settings,
        feishu_webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/legacy",
    )
    assert authed.put(
        "/api/v1/settings", json={"notification": {"mode": "feishu"}}
    ).status_code == 200
    second = _create(authed, title="旧配置公告2")
    assert authed.post(
        f"/api/v1/announcements/{second.json()['id']}/publish"
    ).status_code == 200
    with db.read() as conn:
        rows = repo.list_notification_outbox(conn, limit=10)
    assert len(rows) == 1
    assert rows[0]["kind"] == "announcement.published"
    assert '"channel": "feishu"' in rows[0]["payload_json"]
    assert "open.feishu.cn" not in rows[0]["payload_json"]
    assert "/legacy" not in rows[0]["payload_json"]


def test_migration_010_upgrades_legacy_announcements_and_creates_channels(tmp_path):
    from app.db.connection import Database
    from app.db.migrate import LATEST_VERSION, migrate, schema_version

    db = Database(tmp_path / "hub.sqlite")
    assert migrate(db) == LATEST_VERSION
    with db.write() as conn:
        conn.execute("DROP TABLE announcements")
        conn.execute(
            """
            CREATE TABLE announcements (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                level TEXT NOT NULL DEFAULT 'info',
                pinned INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'DRAFT',
                publish_at INTEGER,
                expires_at INTEGER,
                created_by TEXT,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            "INSERT INTO announcements(id,title,content,level,pinned,status,publish_at,"
            "expires_at,created_at,updated_at) VALUES "
            "('ann-legacy','旧公告','旧正文','important',1,'PUBLISHED',100,200,10,20)"
        )
        conn.execute("DROP TABLE notification_channels")
        # Roll the schema back to version 9 so 010, 011 and 012 run again.
        conn.execute("ALTER TABLE gateway_keys DROP COLUMN account_ids")
        conn.execute("DROP INDEX IF EXISTS ix_auth_sessions_owner")
        conn.execute("ALTER TABLE auth_sessions DROP COLUMN owner_user_id")
        conn.execute("DELETE FROM schema_version WHERE version>=10")
    assert schema_version(db=db) == 9
    assert migrate(db) == LATEST_VERSION
    with db.read() as conn:
        key_columns = {
            r[1] for r in conn.execute("PRAGMA table_info(gateway_keys)").fetchall()
        }
        assert "account_ids" in key_columns
        auth_columns = {
            r[1] for r in conn.execute("PRAGMA table_info(auth_sessions)").fetchall()
        }
        assert "owner_user_id" in auth_columns
        row = repo.get_announcement(conn, "ann-legacy")
        assert row["title"] == "旧公告"
        assert row["body"] == "旧正文"
        assert row["level"] == "critical"
        assert row["status"] == "published"
        assert bool(row["pinned"]) is True
        assert row["publish_at"] == 100
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "notification_channels" in tables
