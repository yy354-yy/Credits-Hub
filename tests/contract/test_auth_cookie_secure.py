from __future__ import annotations

from dataclasses import replace

from tests.helpers import make_client, prepare


def test_secure_cookie_when_configured(settings):
    secure_settings = replace(settings, cookie_secure=True)
    prepare(secure_settings, seed=False)
    with make_client(secure_settings) as client:
        response = client.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "password123"}
        )
        assert response.status_code == 200
        cookie = response.headers["set-cookie"]
        assert "Secure" in cookie
        assert "HttpOnly" in cookie
