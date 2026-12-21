from __future__ import annotations

import io
import json

from app import cli
from app.core.security import verify_password
from app.db import repositories as repo
from app.db.connection import Database


def test_cli_gen_key_and_init_admin(settings, monkeypatch):
    rc = cli.main(["gen-key"])
    assert rc == 0
    assert settings.key_file.exists()

    monkeypatch.setattr("sys.stdin", io.StringIO("password123\n"))
    rc = cli.main(["init-admin", "--username", "admin", "--password-stdin"])
    assert rc == 0, "init-admin should accept a piped password"

    db = Database(settings.db_path)
    with db.read() as conn:
        admin = repo.get_admin(conn)
    assert admin["username"] == "admin"
    assert verify_password(admin["password_hash"], "password123")
    assert admin["password_hash"].startswith("$argon2id$")

    # refusing to overwrite without --force
    monkeypatch.setattr("sys.stdin", io.StringIO("password456\n"))
    assert cli.main(["init-admin", "--username", "admin", "--password-stdin"]) == 2


def test_cli_set_password_revokes_sessions(settings, monkeypatch):
    from tests.helpers import auth_headers, login, make_client, prepare

    prepare(settings, seed=False)
    with make_client(settings) as client:
        login(client)
        assert client.get("/api/v1/auth/session").status_code == 200
        monkeypatch.setattr("sys.stdin", io.StringIO("new-strong-password\n"))
        assert cli.main(["set-password", "--password-stdin"]) == 0
        assert client.get("/api/v1/auth/session").status_code == 401
        old = client.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "password123"}
        )
        assert old.status_code == 401
        new = client.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "new-strong-password"}
        )
        assert new.status_code == 200


def test_cli_migrate_and_export_openapi(settings):
    assert cli.main(["gen-key"]) == 0
    assert cli.main(["migrate"]) == 0
    assert cli.main(["migrate"]) == 0

    out = settings.db_path.parent / "openapi-export.json"
    assert cli.main(["export-openapi", "--out", str(out)]) == 0
    schema = json.loads(out.read_text(encoding="utf-8"))
    assert "/api/v1/auth/login" in schema["paths"]
    assert "/health/ready" in schema["paths"]

    db = Database(settings.db_path)
    with db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
