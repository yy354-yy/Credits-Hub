from __future__ import annotations

from app.core.clock import now_ts


def _login(client, password="password123"):
    return client.post("/api/v1/auth/login", json={"username": "admin", "password": password})


def test_login_session_logout_flow(empty_client):
    response = _login(empty_client)
    assert response.status_code == 200
    body = response.json()
    assert body["username"] == "admin"
    assert body["csrf_token"]
    assert body["expires_at"].endswith("Z")
    cookie = response.headers["set-cookie"]
    assert "hub_session=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie.replace("samesite", "SameSite")
    assert "Max-Age=28800" in cookie
    assert "Path=/" in cookie
    assert "Secure" not in cookie

    session = empty_client.get("/api/v1/auth/session")
    assert session.status_code == 200
    assert session.json()["csrf_token"] == body["csrf_token"]

    logout = empty_client.post(
        "/api/v1/auth/logout", headers={"X-CSRF-Token": body["csrf_token"]}
    )
    assert logout.status_code == 204
    assert empty_client.get("/api/v1/auth/session").status_code == 401


def test_login_failure_is_uniform_401(empty_client):
    wrong_password = _login(empty_client, password="wrong-password")
    assert wrong_password.status_code == 401
    wrong_user = empty_client.post(
        "/api/v1/auth/login", json={"username": "nobody", "password": "password123"}
    )
    assert wrong_user.status_code == 401
    assert wrong_password.json()["code"] == "AUTH_REQUIRED"
    assert wrong_user.json()["code"] == "AUTH_REQUIRED"


def test_csrf_required_and_origin_checked(authed):
    client = authed
    bad_origin = client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": client.headers["X-CSRF-Token"], "Origin": "https://evil.example"},
    )
    assert bad_origin.status_code == 403
    assert bad_origin.json()["code"] == "CSRF_INVALID"

    csrf = client.headers.pop("X-CSRF-Token")
    try:
        no_header = client.post("/api/v1/auth/logout")
        assert no_header.status_code == 403
        assert no_header.json()["code"] == "CSRF_INVALID"
    finally:
        client.headers["X-CSRF-Token"] = csrf

    bad = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "nope"})
    assert bad.status_code == 403
    assert bad.json()["code"] == "CSRF_INVALID"


def test_requires_session_for_protected_endpoints(empty_client):
    assert empty_client.get("/api/v1/accounts").status_code == 401
    assert empty_client.get("/api/v1/platforms").status_code == 401
    assert empty_client.get("/api/v1/settings").status_code == 401
    assert empty_client.get("/health/live").status_code == 200


def test_session_expiry(authed):
    client = authed
    # 多用户模式：登录会话落在 user_sessions（老的 sessions 表只服务 admins 单管理员）。
    with client.app.state.db.write() as conn:
        row = conn.execute("SELECT token_hash FROM user_sessions").fetchone()
        token_hash = row["token_hash"]
        conn.execute(
            "UPDATE user_sessions SET expires_at=? WHERE token_hash=?",
            (now_ts() - 1, token_hash),
        )
    response = client.get("/api/v1/auth/session")
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"


def test_login_rate_limit(empty_client):
    last = None
    for _ in range(10):
        last = _login(empty_client, password="bad-password")
        assert last.status_code == 401
    limited = _login(empty_client, password="bad-password")
    assert limited.status_code == 429
    assert limited.json()["code"] == "RATE_LIMITED"
    assert limited.headers.get("Retry-After")


def test_problem_json_and_trace_header(authed):
    response = authed.get("/api/v1/jobs/does-not-exist")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["X-Trace-Id"]
    assert response.json()["trace_id"] == response.headers["X-Trace-Id"]
    assert response.json()["code"] == "NOT_FOUND"


def test_oauth_callback_uses_frozen_path_and_needs_no_session(empty_client):
    # CONTRACT 5.3: GET /api/v1/authorization/callback -> 409 AUTH_MODE_UNSUPPORTED
    response = empty_client.get("/api/v1/authorization/callback")
    assert response.status_code == 409
    assert response.json()["code"] == "AUTH_MODE_UNSUPPORTED"
    # the old (wrong) nested path must not exist
    assert empty_client.get("/api/v1/accounts/authorization/callback").status_code == 404
