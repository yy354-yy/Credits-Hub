"""Account totals must use the same ownership boundary as the account list."""
from app.core.clock import now_ts
from app.db import repositories as repo
from app.services.users import create_user
from tests.helpers import login


def test_visible_account_counts(authed):
    db = authed.app.state.db
    password = "test-password-123"
    alice = create_user(db, "alice", password)
    bob = create_user(db, "bob", password)
    create_user(db, "empty-user", password)
    with db.write() as conn:
        rows = conn.execute(
            "SELECT id FROM accounts WHERE platform_id='minimax_cn' ORDER BY id"
        ).fetchall()
        for row, user in zip(rows, (alice, bob)):
            conn.execute("UPDATE accounts SET owner_user_id=? WHERE id=?", (user, row["id"]))
            repo.create_job(
                conn, job_id=f"job-{user}", account_id=row["id"], operation="CHECKIN",
                business_date="2026-01-01", dedup_key=f"test-{user}", source="MANUAL",
                due_at=now_ts(), deadline_at=now_ts()+3600, trace_id="test",
            )
            repo.insert_snapshot(
                conn, snapshot_id=f"snapshot-{user}", account_id=row["id"],
                unit="minimax_points", remaining="10", total="20", observed_at=now_ts(),
                completeness="EXACT", source="LIVE", job_id=None,
            )
        conn.execute("UPDATE accounts SET auth_status='VALID'")

    def read(path):
        result = authed.get("/api/v1/" + path)
        assert result.status_code == 200, result.text
        return result.json()

    def counts():
        return {p["platform_id"]: p["account_count"] for p in read("platforms")["items"]}

    assert counts()["minimax_cn"] == 2
    assert sum(counts().values()) == read("summary")["accounts"]["total"] == 10
    for username, own in [("alice", rows[0]["id"]), ("bob", rows[1]["id"]), ("empty-user", None)]:
        headers = {"X-CSRF-Token": login(authed, username, password)["csrf_token"]}
        date = read("summary")["business_date"]
        assert read("summary/credits")["handled"] == []
        for key in ["test", "test", None]:
            response = authed.post("/api/v1/summary/handled", json={"date": date, "key": key}, headers=headers)
            assert response.status_code == 200, response.text
            assert read("summary/credits")["handled"] == (["test"] if key else [])
        authed.post("/api/v1/summary/handled", json={"date":date, "key":"private"}, headers=headers)
        expected = {own} if own else set()
        assert {a["id"] for a in read("accounts")["items"]} == expected
        assert {a["id"] for a in read("checkin/config")["accounts"]} == expected
        assert counts()["minimax_cn"] == sum(counts().values()) == len(expected)
        assert read("summary")["accounts"]["total"] == len(expected)
        assert {j["account_id"] for j in read("summary/credits")["recent"]} == expected
        for row in rows:
            scoped = read("summary/credits?account_id=" + row["id"])
            assert len(scoped["recent"]) == int(row["id"] == own)
        assert read("jobs")["total"] == len(expected)
        assert read("summary?date=2026-01-01")["counts"]["total"] == len(expected)
        assert {item["account_id"] for item in read("jobs")["items"]} == expected
        assert {item["account_id"] for item in read("balances")["items"]} == expected
        assert authed.get(f"/api/v1/jobs/job-{alice}").status_code == (200 if username == "alice" else 404)
        channels = {c["channel"]: c for c in read("gateway/channels")["channels"]}
        assert all(
            set(item) == {
                "channel",
                "platform_id",
                "title",
                "available",
                "models",
                "models_status",
                "models_error",
            }
            for item in channels.values()
        )
        assert "workbuddy" not in channels
        assert ("minimax" in channels) == (own is not None)
        if own is not None:
            assert channels["minimax"]["models"]
        assert all(item["available"] is True for item in channels.values())
        points = read("gateway/stats")["points"]
        assert sum(p["accounts"] for p in points) == len(expected)
        for row in rows:
            if row["id"] != own:
                assert authed.get("/api/v1/balances", params={"account_id": row["id"]}).status_code == 404


def test_intl_gateway_status_exposed_to_owner_and_cn_stays_hidden(authed):
    from app.services import gateway
    db = authed.app.state.db
    password = "test-password-123"
    owner = create_user(db, "international-owner", password)
    create_user(db, "other-owner", password)
    with db.write() as conn:
        repo.create_account(conn, account_id="intl-status", platform_id="workbuddy_intl",
                            label="test-intl", auth_status="VALID", enabled=True, eligibility="UNKNOWN")
        conn.execute("UPDATE accounts SET owner_user_id=? WHERE id='intl-status'", (owner,))
    login(authed, "international-owner", password)
    rows = authed.get("/api/v1/gateway/channels").json()["channels"]
    intl_rows = [r for r in rows if r["channel"] == "workbuddy_intl"]
    assert len(intl_rows) == 1
    assert intl_rows[0]["platform_id"] == "workbuddy_intl"
    assert intl_rows[0]["models"] == gateway.LANE_MODELS["workbuddy_intl"]
    # The domestic WorkBuddy lane stays hidden per item 16.
    assert all(r["platform_id"] != "workbuddy_cn" for r in rows)
    # Another user cannot see the owner's private intl account.
    login(authed, "other-owner", password)
    other_rows = authed.get("/api/v1/gateway/channels").json()["channels"]
    assert all(r["channel"] != "workbuddy_intl" for r in other_rows)
    assert all(r["platform_id"] != "workbuddy_cn" for r in other_rows)
    assert "workbuddy_intl" in gateway.LANE_PLATFORM
