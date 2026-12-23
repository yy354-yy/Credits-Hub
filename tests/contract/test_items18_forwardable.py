"""Item 18: platform forwardable category + migration/sync compatibility."""
from __future__ import annotations

from app.adapters import manifest
from app.db.migrate import LATEST_VERSION, migrate


def test_forwardable_category_filter_and_platform_out(authed):
    all_items = authed.get("/api/v1/platforms").json()["items"]
    by_id = {item["platform_id"]: item for item in all_items}
    for item in all_items:
        assert isinstance(item["forwardable"], bool)
        assert item["category"] in {
            "forwardable",
            "checkin_only",
            "manual_only",
            "other",
        }
        assert (item["category"] == "forwardable") == item["forwardable"]
        assert item["categories"] == (["forwardable"] if item["forwardable"] else [])
    assert by_id["minimax_cn"]["forwardable"] is True
    assert by_id["minimax_cn"]["category"] == "forwardable"
    assert by_id["minimax_cn"]["categories"] == ["forwardable"]
    assert by_id["trae_cn"]["forwardable"] is True
    assert by_id["trae_cn"]["category"] == "forwardable"
    # Both WorkBuddy lanes are proxyable per owner request (2026-12-23); zhima
    # can be proxied but does not support check-in, so it is not forwardable.
    assert by_id["workbuddy_cn"]["forwardable"] is True
    assert by_id["workbuddy_cn"]["category"] == "forwardable"
    assert by_id["workbuddy_intl"]["forwardable"] is True
    assert by_id["workbuddy_intl"]["category"] == "forwardable"
    assert by_id["zhima_cn"]["forwardable"] is False
    assert by_id["zhima_cn"]["category"] == "other"
    assert by_id["zhima_cn"]["categories"] == []
    assert by_id["qwen_office"]["category"] == "manual_only"
    assert by_id["qwen_office"]["forwardable"] is False
    assert manifest.is_proxyable("zhima_cn") is True
    assert manifest.is_proxyable("workbuddy_cn") is True
    assert manifest.is_forwardable("workbuddy_cn") is True
    assert manifest.is_proxyable("workbuddy_intl") is True
    assert manifest.is_forwardable("workbuddy_intl") is True

    filtered = authed.get("/api/v1/platforms?category=forwardable")
    assert filtered.status_code == 200, filtered.text
    assert {item["platform_id"] for item in filtered.json()["items"]} == {
        "minimax_cn",
        "trae_cn",
        "workbuddy_cn",
        "workbuddy_intl",
    }
    by_flag = authed.get("/api/v1/platforms?forwardable=true").json()["items"]
    assert {item["platform_id"] for item in by_flag} == {
        "minimax_cn",
        "trae_cn",
        "workbuddy_cn",
        "workbuddy_intl",
    }
    not_forwardable = authed.get("/api/v1/platforms?forwardable=false").json()["items"]
    assert len(not_forwardable) == len(all_items) - 4
    assert all(item["forwardable"] is False for item in not_forwardable)

    assert authed.get("/api/v1/platforms?category=unknown").status_code == 422


def test_migration_009_seeds_and_repairs_forwardable(authed):
    db = authed.app.state.db
    assert LATEST_VERSION == 12
    with db.read() as conn:
        rows = {
            row["id"]: row["forwardable"]
            for row in conn.execute("SELECT id, forwardable FROM platforms").fetchall()
        }
        assert conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='announcements'"
        ).fetchone() is not None
    assert {pid for pid, flag in rows.items() if flag} == {
        "minimax_cn",
        "trae_cn",
        "workbuddy_cn",
        "workbuddy_intl",
    }

    # Simulate drifted/legacy data: restart migration realigns from manifest.
    with db.write() as conn:
        conn.execute(
            "UPDATE platforms SET forwardable=1 WHERE id='zhima_cn'"
        )
        conn.execute(
            "UPDATE platforms SET forwardable=0 WHERE id='workbuddy_cn'"
        )
    migrate(db)
    with db.read() as conn:
        rows = {
            row["id"]: row["forwardable"]
            for row in conn.execute("SELECT id, forwardable FROM platforms").fetchall()
        }
    assert rows["workbuddy_cn"] == 1
    assert rows["minimax_cn"] == 1
    assert rows["trae_cn"] == 1
    assert rows["workbuddy_intl"] == 1
    assert rows["zhima_cn"] == 0

