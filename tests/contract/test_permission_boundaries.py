"""Normal users must not change global runtime or notification settings."""
from __future__ import annotations

from app.services.users import create_user
from tests.helpers import login


def test_normal_user_cannot_change_global_settings(authed):
    client = authed
    db = client.app.state.db
    create_user(db, "ordinary", "password123", "user")
    session = login(client, "ordinary", "password123")
    headers = {"X-CSRF-Token": session["csrf_token"]}

    assert client.get("/api/v1/settings").status_code == 200
    changed = client.put("/api/v1/settings", headers=headers, json={"paused": True})
    assert changed.status_code == 403, changed.text
    assert changed.json()["code"] == "FORBIDDEN"

    tested = client.post("/api/v1/notifications/test", headers=headers)
    assert tested.status_code == 403, tested.text
    assert client.get("/api/v1/settings").json()["paused"] is False
