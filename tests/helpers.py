"""Shared test helpers."""
from __future__ import annotations

from fastapi.testclient import TestClient

ADMIN_USER = "admin"
ADMIN_PASSWORD = "password123"


def prepare(settings, *, seed: bool = True) -> None:
    """Create the database, admin and structural platform catalog.

    ``seed`` adds two uncredentialed accounts used by API tests. No synthetic
    balance, token or platform capability is ever created.
    """
    from app.adapters.manifest import manifest_rows
    from app.core.clock import now_ts
    from app.core.ids import new_account_id
    from app.core.security import generate_key_file, hash_password
    from app.db import repositories as repo
    from app.db.connection import Database
    from app.db.migrate import migrate

    generate_key_file(settings.key_file)
    db = Database(settings.db_path)
    migrate(db)
    with db.write() as conn:
        if not repo.admin_exists(conn):
            repo.create_admin(conn, ADMIN_USER, hash_password(ADMIN_PASSWORD))
        for row in manifest_rows(now_ts()):
            repo.upsert_platform(conn, row)
        if seed:
            for platform_id, suffix in (
                ("minimax_cn", "MiniMax"),
                ("workbuddy_cn", "WorkBuddy"),
                ("lobsterai", "Lobster"),
                ("trae_cn", "Trae"),
                ("qoder_cn", "Qoder"),
            ):
                for index in (1, 2):
                    account_id = new_account_id()
                    repo.create_account(
                        conn,
                        account_id=account_id,
                        platform_id=platform_id,
                        label=f"测试-{suffix}-{index}",
                        enabled=True,
                    )
                    repo.upsert_schedule(
                        conn,
                        account_id=account_id,
                        timezone_name="Asia/Shanghai",
                        local_time="10:30",
                        fallback_time="11:30",
                        window_start="10:00",
                        window_end="12:00",
                        enabled=True,
                    )


def make_client(settings) -> TestClient:
    from app.main import create_app

    return TestClient(create_app(settings))


def login(client: TestClient, username: str = ADMIN_USER, password: str = ADMIN_PASSWORD):
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def auth_headers(client: TestClient) -> dict[str, str]:
    response = client.get("/api/v1/auth/session")
    assert response.status_code == 200, response.text
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def account_map(client: TestClient) -> dict[str, dict]:
    response = client.get("/api/v1/accounts?limit=100")
    assert response.status_code == 200
    return {item["label"]: item for item in response.json()["items"]}


def run_all_jobs(app, limit: int = 100) -> int:
    from app.services import executor

    db = app.state.db
    settings = app.state.settings
    cipher = app.state.cipher
    count = 0
    for _ in range(limit):
        job = executor.process_one(db, settings, cipher)
        if job is None:
            break
        count += 1
    return count


def job_state(client: TestClient, job_id: str) -> str:
    response = client.get(f"/api/v1/jobs/{job_id}")
    assert response.status_code == 200, response.text
    return response.json()["job"]["state"]
