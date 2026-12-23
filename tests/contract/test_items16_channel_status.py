"""Item 16: channel status only lists available proxyable channels + models."""
from __future__ import annotations

from dataclasses import replace

from app.adapters import manifest
from app.core.clock import now_ts
from app.core.ids import new_account_id
from app.db import repositories as repo
from app.services import channel_status as channel_service
from app.services import gateway as lanes
from app.services import zhima_lane


def _status(client, path="/api/v1/gateway/channels", **params):
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_channel_status_contract_hides_non_proxyable_and_accounts(authed):
    db = authed.app.state.db
    with db.write() as conn:
        conn.execute("UPDATE accounts SET auth_status='VALID', enabled=1")

    for path in ("/api/v1/gateway/channels", "/api/v1/gateway/channel-status"):
        body = _status(authed, path)
        assert set(body) == {"channels"}
        items = {item["channel"]: item for item in body["channels"]}
        # Both WorkBuddy lanes are proxyable per owner request (2026-12-23).
        assert "workbuddy" in items
        # Only proxyable lanes with a valid account are advertised.
        assert set(items) == {"minimax", "traecode", "traework", "workbuddy"}
        for item in items.values():
            assert set(item) == {
                "channel",
                "platform_id",
                "title",
                "available",
                "models",
                "models_status",
                "models_error",
            }
            assert item["available"] is True
            assert item["platform_id"] in {"minimax_cn", "trae_cn", "workbuddy_cn"}
            assert item["models"] == lanes.LANE_MODELS[item["channel"]]
            assert item["models_status"] == "static"
            assert item["models_error"] is None
            raw = str(item)
            assert "pool" not in raw and "accounts" not in raw and "balanced" not in raw


def test_channel_status_only_available_and_filters_disabled_or_invalid(authed):
    db = authed.app.state.db
    with db.write() as conn:
        conn.execute("UPDATE accounts SET auth_status='VALID', enabled=1")
        # Invalidate MiniMax accounts -> miniMax disappears.
        conn.execute("UPDATE accounts SET auth_status='EXPIRED' WHERE platform_id='minimax_cn'")
    channels = {c["channel"] for c in _status(authed)["channels"]}
    assert "minimax" not in channels
    assert {"traecode", "traework", "workbuddy"} <= channels

    with db.write() as conn:
        conn.execute("UPDATE accounts SET enabled=0 WHERE platform_id='trae_cn'")
    assert {c["channel"] for c in _status(authed)["channels"]} == {"workbuddy"}


def test_zhima_model_fetch_cache_static_fallback_and_live_guard(authed, monkeypatch):
    db = authed.app.state.db
    settings = authed.app.state.settings
    platform_id = "zhima_cn"
    with db.write() as conn:
        account_id = new_account_id()
        repo.create_account(
            conn,
            account_id=account_id,
            platform_id=platform_id,
            label="zhima-test",
            enabled=True,
        )
        conn.execute(
            "UPDATE accounts SET auth_status='VALID', live_enabled=1 WHERE id=?",
            (account_id,),
        )

    live_settings = replace(settings, live_enabled=True)
    monkeypatch.setattr(
        channel_service,
        "_load_first_credential",
        lambda db_, cipher, account: {"access_token": "test-token"},
    )
    calls = {"n": 0}

    def fake_models(token):
        calls["n"] += 1
        assert token == "test-token"
        return ["upstream-model-1", "upstream-model-2"]

    monkeypatch.setattr(zhima_lane, "models", fake_models)
    rows = channel_service.channel_status(
        db, live_settings, cipher=None, user_id=None, refresh=True
    )
    zhima = next(row for row in rows if row["channel"] == "zhima")
    assert zhima["models"] == ["upstream-model-1", "upstream-model-2"]
    assert zhima["models_status"] == "upstream"
    assert zhima["models_error"] is None
    assert calls["n"] == 1

    # Fresh cache is reused without hitting upstream again.
    def broken_models(token):
        raise RuntimeError("upstream down")

    monkeypatch.setattr(zhima_lane, "models", broken_models)
    rows = channel_service.channel_status(
        db, live_settings, cipher=None, user_id=None, refresh=False
    )
    zhima = next(row for row in rows if row["channel"] == "zhima")
    assert zhima["models"] == ["upstream-model-1", "upstream-model-2"]
    assert zhima["models_status"] == "cached"
    assert zhima["models_error"] is None

    # Expired cache is still used as "cached" when upstream fails.
    with db.write() as conn:
        cache = repo.get_setting(conn, "channel_models:zhima", None)
        cache["fetched_at"] = now_ts() - channel_service.MODEL_CACHE_TTL_SECONDS - 10
        repo.set_setting(conn, "channel_models:zhima", cache)
    rows = channel_service.channel_status(
        db, live_settings, cipher=None, user_id=None, refresh=True
    )
    zhima = next(row for row in rows if row["channel"] == "zhima")
    assert zhima["models"] == ["upstream-model-1", "upstream-model-2"]
    assert zhima["models_status"] == "cached"
    assert zhima["models_error"] is None

    # No cache + upstream failure -> static configured fallback.
    with db.write() as conn:
        repo.set_setting(conn, "channel_models:zhima", None)
    rows = channel_service.channel_status(
        db, live_settings, cipher=None, user_id=None, refresh=True
    )
    zhima = next(row for row in rows if row["channel"] == "zhima")
    assert zhima["models"] == lanes.LANE_MODELS["zhima"]
    assert zhima["models_status"] == "static"
    assert zhima["models_error"] is None

    # With live disabled the upstream fetch is never attempted.
    with db.write() as conn:
        repo.set_setting(conn, "channel_models:zhima", None)
    called = {"n": 0}

    def should_not_be_called(token):
        called["n"] += 1
        return ["should-not-appear"]

    monkeypatch.setattr(zhima_lane, "models", should_not_be_called)
    rows = channel_service.channel_status(
        db, replace(settings, live_enabled=False), cipher=None, user_id=None, refresh=True
    )
    zhima = next(row for row in rows if row["channel"] == "zhima")
    assert zhima["models"] == lanes.LANE_MODELS["zhima"]
    assert zhima["models_status"] == "static"
    assert zhima["models_error"] is None
    assert called["n"] == 0


def test_new_proxyable_provider_is_listed_with_configured_models(authed, monkeypatch):
    db = authed.app.state.db
    platform_id = "new_proxy_provider"
    platform = {
        "platform_id": platform_id,
        "display_name": "New Proxy Provider",
        "region": "CN",
        "unit": "points",
        "capabilities": ["CHECKIN_CLAIM"],
        "login_methods": ["IMPORT"],
        "manual_only": False,
        "models": ["new-model-a", "new-model-b"],
    }
    monkeypatch.setattr(
        manifest, "PLATFORMS", [*manifest.PLATFORMS, platform]
    )
    monkeypatch.setattr(
        manifest,
        "PROXYABLE_PLATFORM_IDS",
        frozenset({*manifest.PROXYABLE_PLATFORM_IDS, platform_id}),
    )
    with db.write() as conn:
        repo.upsert_platform(
            conn,
            {
                "id": platform_id,
                "display_name": platform["display_name"],
                "region": "CN",
                "unit": "points",
                "contract_version": "internal-v1",
                "evidence": "LIVE",
                "approval_ref": None,
                "capability_json": '["CHECKIN_CLAIM"]',
                "login_methods_json": '["IMPORT"]',
                "live_enabled": 1,
                "manual_only": 0,
                "forwardable": 1,
                "updated_at": now_ts(),
            },
        )
        account_id = new_account_id()
        repo.create_account(
            conn,
            account_id=account_id,
            platform_id=platform_id,
            label="new-provider-account",
            enabled=True,
        )
        conn.execute(
            "UPDATE accounts SET auth_status='VALID' WHERE id=?", (account_id,)
        )
    rows = _status(authed)["channels"]
    item = next(row for row in rows if row["channel"] == platform_id)
    assert item["platform_id"] == platform_id
    assert item["title"] == "New Proxy Provider"
    assert item["available"] is True
    assert item["models"] == ["new-model-a", "new-model-b"]
    assert item["models_status"] == "static"
    assert item["models_error"] is None
    assert set(item) == {
        "channel",
        "platform_id",
        "title",
        "available",
        "models",
        "models_status",
        "models_error",
    }


def test_unavailable_models_status_has_sanitized_error(authed, monkeypatch):
    db = authed.app.state.db
    platform_id = "no_models_provider"
    platform = {
        "platform_id": platform_id,
        "display_name": "No Models Provider",
        "region": "CN",
        "unit": "points",
        "capabilities": ["CHECKIN_CLAIM"],
        "login_methods": ["IMPORT"],
        "manual_only": False,
        "models": [],
    }
    monkeypatch.setattr(manifest, "PLATFORMS", [*manifest.PLATFORMS, platform])
    monkeypatch.setattr(
        manifest,
        "PROXYABLE_PLATFORM_IDS",
        frozenset({*manifest.PROXYABLE_PLATFORM_IDS, platform_id}),
    )
    with db.write() as conn:
        repo.upsert_platform(
            conn,
            {
                "id": platform_id,
                "display_name": platform["display_name"],
                "region": "CN",
                "unit": "points",
                "contract_version": "internal-v1",
                "evidence": "LIVE",
                "approval_ref": None,
                "capability_json": '["CHECKIN_CLAIM"]',
                "login_methods_json": '["IMPORT"]',
                "live_enabled": 1,
                "manual_only": 0,
                "forwardable": 1,
                "updated_at": now_ts(),
            },
        )
        account_id = new_account_id()
        repo.create_account(
            conn,
            account_id=account_id,
            platform_id=platform_id,
            label="no-models-account",
            enabled=True,
        )
        conn.execute(
            "UPDATE accounts SET auth_status='VALID' WHERE id=?", (account_id,)
        )
    item = next(
        row
        for row in _status(authed)["channels"]
        if row["channel"] == platform_id
    )
    assert item["models"] == []
    assert item["models_status"] == "unavailable"
    assert isinstance(item["models_error"], str) and item["models_error"]
    assert "http" not in item["models_error"]
