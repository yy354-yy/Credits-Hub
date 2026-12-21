"""网关控制台（M23）：Key 找回、调用记录分页、调用统计、签到配置。

这些用例只碰 Hub 自己的表，不打上游：
* Key 密文往返（新建 → 读回 → 与创建时返回的一致；换用户读不到）；
* 调用记录的 10 条一页与筛选；
* 统计的桶/成功率/按通道聚合；
* 签到配置只列有签到能力的账号（芝麻不出现，硬塞它的 id 会被 409 拒绝）。
"""
from __future__ import annotations

from tests.helpers import account_map, auth_headers


def _headers(client) -> dict[str, str]:
    return auth_headers(client)


def _create_key(client, name: str = "测试密钥") -> dict:
    response = client.post(
        "/api/v1/gateway/keys",
        headers=_headers(client),
        json={"name": name, "channels": [], "rpm_limit": 0, "daily_limit": 0},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_key_secret_is_recoverable_by_owner(authed):
    created = _create_key(authed)
    keys = authed.get("/api/v1/gateway/keys").json()["keys"]
    row = next(item for item in keys if item["prefix"] == created["prefix"])
    assert row["has_secret"] is True

    secret = authed.get(f"/api/v1/gateway/keys/{row['id']}/secret")
    assert secret.status_code == 200, secret.text
    assert secret.json()["key"] == created["key"]


def test_key_secret_is_not_readable_by_other_users(authed):
    from app.core.security import hash_password
    from app.services import users as users_service

    db = authed.app.state.db
    user_id = users_service.create_user(db, "keyless", hash_password("secret-pass-1"), "user")
    created = _create_key(authed)
    key_row = next(
        item for item in authed.get("/api/v1/gateway/keys").json()["keys"]
        if item["prefix"] == created["prefix"]
    )

    # 直接用服务层验证作用域：普通用户只能读自己的 Key。
    assert users_service.get_key_secret(db, authed.app.state.cipher, key_row["id"], user_id) is None
    assert (
        users_service.get_key_secret(db, authed.app.state.cipher, key_row["id"], None)
        == created["key"]
    )


def test_rotate_revives_a_legacy_key(authed):
    """旧 Key 只存哈希时取不回来；重建后换成新值，且旧值立刻失效。"""
    from app.core.security import sha256_hex

    created = _create_key(authed)
    row = next(
        item for item in authed.get("/api/v1/gateway/keys").json()["keys"]
        if item["prefix"] == created["prefix"]
    )

    # 抹掉密文，模拟升级前的老 Key。
    db = authed.app.state.db
    with db.write() as conn:
        conn.execute(
            "UPDATE gateway_keys SET key_secret=NULL, secret_updated_at=NULL WHERE id=?",
            (row["id"],),
        )
    stale = authed.get(f"/api/v1/gateway/keys/{row['id']}/secret")
    assert stale.status_code == 409
    assert stale.json()["code"] == "KEY_SECRET_UNAVAILABLE"

    rotated = authed.post(f"/api/v1/gateway/keys/{row['id']}/rotate")
    assert rotated.status_code == 200, rotated.text
    new_key = rotated.json()["key"]
    assert new_key != created["key"]

    again = authed.get(f"/api/v1/gateway/keys/{row['id']}/secret")
    assert again.status_code == 200
    assert again.json()["key"] == new_key

    updated = next(
        item for item in authed.get("/api/v1/gateway/keys").json()["keys"]
        if item["id"] == row["id"]
    )
    assert updated["has_secret"] is True
    assert updated["prefix"] == new_key[:14]

    # 旧值已经换掉：库里只剩新值的哈希。
    with db.read() as conn:
        stored = conn.execute(
            "SELECT key_hash FROM gateway_keys WHERE id=?", (row["id"],)
        ).fetchone()["key_hash"]
    assert stored == sha256_hex(new_key)
    assert stored != sha256_hex(created["key"])


def test_legacy_admin_session_can_still_create_a_key(authed):
    """老版本只存 admin_id 的会话不能把 user_id=0 塞进外键（线上 500 的根因）。"""
    from app.core.clock import now_ts
    from app.core.security import new_token, sha256_hex

    db = authed.app.state.db
    cookie = new_token()
    token_hash = sha256_hex(cookie)
    with db.write() as conn:
        admin_id = conn.execute("SELECT id FROM admins ORDER BY id LIMIT 1").fetchone()["id"]
        conn.execute(
            "INSERT INTO sessions(token_hash, admin_id, csrf_hash, expires_at, created_at) "
            "VALUES(?,?,?,?,?)",
            (token_hash, admin_id, "x", now_ts() + 3600, now_ts()),
        )

    authed.cookies.set("hub_session", cookie)
    session = authed.get("/api/v1/auth/session")
    assert session.status_code == 200, session.text
    headers = {"X-CSRF-Token": session.json()["csrf_token"]}

    created = authed.post(
        "/api/v1/gateway/keys",
        headers=headers,
        json={"name": "旧会话密钥", "channels": [], "rpm_limit": 0, "daily_limit": 0},
    )
    assert created.status_code == 201, created.text

    rows = authed.get("/api/v1/gateway/keys").json()["keys"]
    row = next(item for item in rows if item["prefix"] == created.json()["prefix"])
    # 老会话被映射到同名 users 行，而不是 user_id=0
    assert row["username"] == "admin"
    assert row["user_id"] == 1


def test_usage_page_is_ten_per_page_and_filterable(authed):
    from app.services import users as users_service

    db = authed.app.state.db
    for index in range(13):
        users_service.log_usage(
            db,
            key=None,
            channel="workbuddy" if index % 2 == 0 else "zhima",
            account_id=None,
            model="auto",
            endpoint="openai",
            status=200 if index % 3 else 502,
            tokens_in=10,
            tokens_out=5,
            ms=120,
        )

    first = authed.get("/api/v1/gateway/usage")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["page_size"] == 10
    assert body["page"] == 1
    assert len(body["items"]) == 10
    assert body["total"] >= 13
    assert body["pages"] >= 2
    # 兼容字段仍在
    assert body["usage"] == body["items"]

    second = authed.get("/api/v1/gateway/usage?page=2")
    assert second.status_code == 200
    assert second.json()["page"] == 2

    filtered = authed.get("/api/v1/gateway/usage?channel=zhima&ok=ok")
    assert filtered.status_code == 200
    rows = filtered.json()["items"]
    assert rows and all(row["channel"] == "zhima" and row["status"] < 400 for row in rows)

    errors = authed.get("/api/v1/gateway/usage?ok=error").json()["items"]
    assert errors and all(row["status"] >= 400 for row in errors)


def test_stats_today_buckets_and_success_rate(authed):
    from app.services import users as users_service

    db = authed.app.state.db
    for index in range(4):
        users_service.log_usage(
            db,
            key=None,
            channel="workbuddy",
            account_id=None,
            model="hy4",
            endpoint="openai",
            status=200 if index < 3 else 500,
            tokens_in=100,
            tokens_out=50,
            ms=200,
            stream=index % 2 == 0,
        )

    response = authed.get("/api/v1/gateway/stats?period=today")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["period"] == "today"
    assert body["bucket"] == "hour"
    assert body["calls"] >= 4
    assert body["errors"] >= 1
    assert 0 <= body["success_rate"] <= 1
    assert body["series"], "今天应该有至少一个桶"
    assert all("slot" in bucket for bucket in body["series"])
    channels = {row["channel"]: row for row in body["channels"]}
    assert "workbuddy" in channels
    assert channels["workbuddy"]["calls"] >= 4
    assert body["points"], "通道都应该出现在积分区块里"

    bad = authed.get("/api/v1/gateway/stats?period=month&date=not-a-date")
    assert bad.status_code == 422

    week = authed.get("/api/v1/gateway/stats?period=week")
    assert week.status_code == 200
    assert week.json()["bucket"] == "day"

    custom = authed.get("/api/v1/gateway/stats?period=custom&start=2026-01-01&end=2026-01-03")
    assert custom.status_code == 200
    assert custom.json()["bucket"] == "day"


def test_checkin_config_lists_only_checkin_platforms(authed):
    response = authed.get("/api/v1/checkin/config")
    assert response.status_code == 200, response.text
    body = response.json()

    platform_ids = {account["platform_id"] for account in body["accounts"]}
    assert "zhima_cn" not in platform_ids, "芝麻没有签到接口，不能出现在签到配置里"
    assert platform_ids, "测试数据里有 WorkBuddy / MiniMax 等可签到账号"
    assert "zhima_cn" not in body["platforms"]
    assert body["account_ids"] == [a["id"] for a in body["accounts"] if a["selected"]]


def test_checkin_config_rejects_zhima_and_saves_selection(authed):
    from app.core.ids import new_account_id
    from app.db import repositories as repo

    db = authed.app.state.db
    zhima_id = new_account_id()
    with db.write() as conn:
        repo.create_account(
            conn, account_id=zhima_id, platform_id="zhima_cn", label="芝麻-测试", enabled=True
        )

    rejected = authed.put(
        "/api/v1/checkin/config",
        headers=_headers(authed),
        json={
            "timezone": "Asia/Shanghai",
            "local_time": "07:30",
            "fallback_time": "08:30",
            "window_start": "07:00",
            "window_end": "23:59",
            "account_ids": [zhima_id],
        },
    )
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["code"] == "CHECKIN_NOT_SUPPORTED"

    accounts = account_map(authed)
    target = accounts["测试-WorkBuddy-1"]["id"]
    saved = authed.put(
        "/api/v1/checkin/config",
        headers=_headers(authed),
        json={
            "timezone": "Asia/Shanghai",
            "local_time": "07:30",
            "fallback_time": "08:30",
            "window_start": "07:00",
            "window_end": "23:59",
            "account_ids": [target],
        },
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["account_ids"] == [target]
    assert body["local_time"] == "07:30"
    enabled = [a["id"] for a in body["accounts"] if a["selected"]]
    assert enabled == [target]
    with db.read() as conn:
        schedule = repo.get_schedule(conn, target)
    assert schedule is not None and schedule["enabled"] == 1 and schedule["local_time"] == "07:30"
