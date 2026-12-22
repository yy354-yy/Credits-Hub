"""Item 17: accounts grouped by provider while keeping the flat list intact."""
from __future__ import annotations


def test_accounts_grouped_endpoint_and_flat_compatibility(authed):
    flat = authed.get("/api/v1/accounts?limit=100")
    assert flat.status_code == 200, flat.text
    flat_body = flat.json()
    assert set(flat_body) == {"items", "next_cursor"}
    assert len(flat_body["items"]) == 10

    grouped = authed.get("/api/v1/accounts/grouped")
    assert grouped.status_code == 200, grouped.text
    body = grouped.json()
    assert set(body) == {"groups", "items", "total"}
    assert body["total"] == 10
    assert len(body["items"]) == 10
    groups = {group["platform_id"]: group for group in body["groups"]}
    assert set(groups) == {
        "minimax_cn",
        "workbuddy_cn",
        "lobsterai",
        "trae_cn",
        "qoder_cn",
    }
    assert sum(group["count"] for group in groups.values()) == 10
    assert all(group["items"] for group in groups.values())
    for group in groups.values():
        assert {
            "platform_id",
            "display_name",
            "count",
            "items",
            "account_count",
            "accounts",
        } <= set(group)
        assert group["count"] == len(group["items"])
        assert group["account_count"] == group["count"]
        assert group["accounts"] == group["items"]
        assert all(account["platform_id"] == group["platform_id"] for account in group["items"])
        assert group["display_name"]

    # The grouped payload reuses the exact existing account fields.
    flat_by_id = {item["id"]: item for item in flat_body["items"]}
    for item in body["items"]:
        assert item == flat_by_id[item["id"]]


def test_accounts_grouped_filters_and_group_by_flag(authed):
    filtered = authed.get("/api/v1/accounts/grouped?platform=minimax_cn")
    assert filtered.status_code == 200, filtered.text
    groups = filtered.json()["groups"]
    assert [group["platform_id"] for group in groups] == ["minimax_cn"]
    assert groups[0]["count"] == 2
    assert groups[0]["account_count"] == 2
    assert groups[0]["items"] == groups[0]["accounts"]

    with_empty = authed.get("/api/v1/accounts/grouped?include_empty=true")
    assert with_empty.status_code == 200, with_empty.text
    assert len(with_empty.json()["groups"]) == 21
    assert sum(1 for g in with_empty.json()["groups"] if g["count"] == 0) == 16

    flagged = authed.get("/api/v1/accounts?group_by=platform&limit=100")
    assert flagged.status_code == 200, flagged.text
    flagged_body = flagged.json()
    assert "groups" in flagged_body
    assert len(flagged_body["items"]) == 10
    assert sum(g["count"] for g in flagged_body["groups"]) == 10

    # Flat response with no group_by stays unchanged.
    plain = authed.get("/api/v1/accounts?limit=100").json()
    assert "groups" not in plain

    assert authed.get("/api/v1/accounts?group_by=region").status_code == 422
    assert authed.get("/api/v1/accounts/grouped?platform=missing").json() == {
        "groups": [],
        "items": [],
        "total": 0,
    }
