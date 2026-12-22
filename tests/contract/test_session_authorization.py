"""M10 contract: SESSION_JSON submission, status and revoke behaviour."""
from __future__ import annotations

import logging

from tests.helpers import account_map

SECRET_COOKIE = "s3cr3t-cookie-value"
SECRET_TOKEN = "s3cr3t-token-value"

SESSION_BODY = {
    "session": {
        "cookies": [
            {"name": "skey", "value": SECRET_COOKIE, "domain": "copilot.tencent.com"}
        ],
        "local_storage": {"access_token": SECRET_TOKEN, "theme": "dark"},
    },
    "source": "BROWSER_HELPER",
    "expires_hint": "2026-12-20T00:00:00Z",
}


def _workbuddy_account(client, label: str) -> str:
    created = client.post(
        "/api/v1/accounts", json={"platform_id": "workbuddy_cn", "label": label}
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


def test_session_endpoint_requires_login_and_csrf(authed):
    account_id = _workbuddy_account(authed, "会话-鉴权账号")

    no_csrf = authed.post(
        f"/api/v1/accounts/{account_id}/authorization/session",
        json=SESSION_BODY,
        headers={"X-CSRF-Token": "wrong-token"},
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "CSRF_INVALID"

    # Drop the admin cookie: the endpoint must answer 401 before CSRF checks.
    authed.cookies.clear()
    anonymous_response = authed.post(
        f"/api/v1/accounts/{account_id}/authorization/session", json=SESSION_BODY
    )
    assert anonymous_response.status_code == 401
    assert anonymous_response.json()["code"] == "AUTH_REQUIRED"
    assert (
        authed.get(f"/api/v1/accounts/{account_id}/authorization/status").status_code
        == 401
    )


def test_session_submission_and_status_shape(authed, settings, caplog):
    caplog.set_level(logging.INFO)
    account_id = _workbuddy_account(authed, "会话-正常账号")

    response = authed.post(
        f"/api/v1/accounts/{account_id}/authorization/session", json=SESSION_BODY
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert set(body) == {"validate_job_id"}
    assert SECRET_COOKIE not in response.text
    assert SECRET_TOKEN not in response.text
    job_id = body["validate_job_id"]
    assert authed.get(f"/api/v1/jobs/{job_id}").json()["job"]["state"] == "QUEUED"
    assert authed.get(f"/api/v1/jobs/{job_id}").json()["job"]["mode"] == "LIVE"

    status = authed.get(f"/api/v1/accounts/{account_id}/authorization/status")
    assert status.status_code == 200
    payload = status.json()
    assert set(payload) == {
        "account_id",
        "auth_status",
        "format",
        "mode",
        "external_account",
        "captured_at",
        "expires_hint",
        "expires_at",
        "auto_refresh",
        "last_probe_at",
        "last_probe_result",
    }
    assert payload["account_id"] == account_id
    assert payload["auth_status"] == "REVIEW"
    assert payload["format"] == "SESSION_JSON"
    assert payload["mode"] == "SESSION_JSON"
    assert payload["external_account"] is None
    assert payload["captured_at"] is not None and payload["captured_at"].endswith("Z")
    assert payload["expires_hint"] == "2026-12-20T00:00:00Z"
    assert payload["auto_refresh"] is False
    assert payload["last_probe_at"] is None
    assert payload["last_probe_result"] is None
    assert SECRET_COOKIE not in status.text

    # Secrets never reach logs.
    assert SECRET_COOKIE not in caplog.text
    assert SECRET_TOKEN not in caplog.text

    # And never reach the SQLite files in plaintext (including WAL).
    for suffix in ("", "-wal", "-shm"):
        path = settings.db_path.with_name(settings.db_path.name + suffix)
        if path.exists():
            raw = path.read_bytes()
            assert SECRET_COOKIE.encode() not in raw
            assert SECRET_TOKEN.encode() not in raw


def test_session_rejects_bad_payload_and_manual_only(authed):
    account_id = _workbuddy_account(authed, "会话-校验账号")

    empty = authed.post(
        f"/api/v1/accounts/{account_id}/authorization/session",
        json={"session": {"cookies": [], "local_storage": {}}},
    )
    assert empty.status_code == 422

    bad_expiry = authed.post(
        f"/api/v1/accounts/{account_id}/authorization/session",
        json={**SESSION_BODY, "expires_hint": "not-a-date"},
    )
    assert bad_expiry.status_code == 422

    manual = authed.post(
        "/api/v1/accounts", json={"platform_id": "qwen_office", "label": "会话-人工账号"}
    )
    assert manual.status_code == 201
    manual_id = manual.json()["id"]
    rejected = authed.post(
        f"/api/v1/accounts/{manual_id}/authorization/session", json=SESSION_BODY
    )
    assert rejected.status_code == 409
    assert rejected.json()["code"] == "CONTRACT_NOT_VERIFIED"


def test_revoke_clears_session_and_probe(authed):
    account_id = _workbuddy_account(authed, "会话-撤销账号")
    authed.post(
        f"/api/v1/accounts/{account_id}/authorization/session", json=SESSION_BODY
    )
    revoked = authed.delete(f"/api/v1/accounts/{account_id}/authorization")
    assert revoked.status_code == 204

    payload = authed.get(f"/api/v1/accounts/{account_id}/authorization/status").json()
    assert payload["auth_status"] == "UNCONFIGURED"
    assert payload["format"] is None
    assert payload["captured_at"] is None
    assert payload["expires_hint"] is None
    assert payload["last_probe_result"] is None
    assert account_map(authed)["会话-撤销账号"]["auth_status"] == "UNCONFIGURED"
