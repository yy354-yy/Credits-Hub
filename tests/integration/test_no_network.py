from __future__ import annotations

import socket

import pytest

import httpx

from tests.helpers import account_map, run_all_jobs


def test_unintegrated_live_request_makes_zero_network(authed, monkeypatch):
    client = authed
    calls = {"client": 0, "connect": 0}

    def forbidden_client(*args, **kwargs):
        calls["client"] += 1
        raise AssertionError("no HTTP client may be constructed")

    def forbidden_connect(*args, **kwargs):
        calls["connect"] += 1
        raise AssertionError("no network connection may be opened")

    monkeypatch.setattr(httpx, "Client", forbidden_client)
    monkeypatch.setattr(httpx, "AsyncClient", forbidden_client)
    monkeypatch.setattr(socket.socket, "connect", forbidden_connect)

    account_id = account_map(client)["测试-Lobster-1"]["id"]
    response = client.post(
        "/api/v1/jobs/checkin", json={"account_ids": [account_id], "mode": "LIVE"}
    )
    # M5: skipped before a job exists, still without any network call.
    assert response.status_code == 202
    body = response.json()
    assert body["job_ids"] == []
    assert body["skipped"][0]["code"] == "PLATFORM_NOT_INTEGRATED"
    assert calls == {"client": 0, "connect": 0}


def test_http_client_is_not_imported_for_registry():
    import app.adapters.registry as registry_module

    assert "httpx" not in registry_module.__dict__


def test_logs_contain_no_secret_material(authed, caplog):
    import logging

    caplog.set_level(logging.INFO)
    cookie = authed.cookies.get("hub_session")
    assert cookie
    authed.get("/api/v1/accounts")
    authed.post("/api/v1/settings", json={"paused": False})
    assert cookie not in caplog.text
    assert "password123" not in caplog.text
    assert "hub_session=" not in caplog.text
    assert "Authorization" not in caplog.text
