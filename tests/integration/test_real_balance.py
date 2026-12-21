"""Real balance path only: no synthetic fallback exists."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.adapters import workbuddy_real as wb
from app.db import repositories as repo
from app.services import balances, credentials
from tests.helpers import run_all_jobs

CLI_RECORD = {
    "access_token": "tok-secret-value",
    "uid": "user-123456789",
    "nickname": "测试昵称",
    "domain": "www.codebuddy.cn",
    "expires_at": 1900000000,
}
SESSION = {
    "cookies": [{"name": "skey", "value": "cookie-secret-value"}],
    "local_storage": {},
}
OBSERVED_AT = 1797500000


def _make_real_account(
    authed,
    label: str,
    *,
    kind: str = "CLI_AUTH",
    live: bool = True,
    platform_live: bool = True,
) -> str:
    created = authed.post(
        "/api/v1/accounts", json={"platform_id": "workbuddy_cn", "label": label}
    )
    assert created.status_code == 201, created.text
    account_id = created.json()["id"]
    db = authed.app.state.db
    cipher = authed.app.state.cipher
    with db.write() as conn:
        account = repo.get_account(conn, account_id)
        if kind == "CLI_AUTH":
            credentials.store_cli_auth(conn, cipher, account=account, record=CLI_RECORD)
        else:
            credentials.store_session(conn, cipher, account=account, session=SESSION)
        repo.update_account(
            conn,
            account_id,
            enabled=1,
            live_enabled=1 if live else 0,
            auth_status="VALID",
        )
        conn.execute(
            "UPDATE platforms SET live_enabled=? WHERE id='workbuddy_cn'",
            (1 if platform_live else 0,),
        )
    return account_id


def _queue(authed, account_id: str, mode: str = "LIVE"):
    return authed.post(
        "/api/v1/jobs/balance", json={"account_ids": [account_id], "mode": mode}
    )


def _job(authed, job_id: str) -> dict:
    return authed.get(f"/api/v1/jobs/{job_id}").json()["job"]


def _items(authed, account_id: str) -> list[dict]:
    return authed.get(f"/api/v1/balances?account_id={account_id}").json()["items"]


def _real_balance(remaining="2200"):
    def fake(platform_id, auth):
        return wb.BalanceResult(
            "SUCCESS",
            200,
            None,
            0,
            remaining=Decimal(remaining),
            total=Decimal(remaining),
            completeness="EXACT",
            observed_at=OBSERVED_AT,
        )

    return fake


@pytest.mark.parametrize("kind", ["CLI_AUTH", "SESSION_JSON"])
def test_live_balance_on_real_account(authed, monkeypatch, kind):
    account_id = _make_real_account(authed, f"M18-真实-{kind}", kind=kind)
    monkeypatch.setattr(wb, "balance", _real_balance())

    response = _queue(authed, account_id, mode="LIVE")
    assert response.status_code == 202, response.text
    job_id = response.json()["job_ids"][0]
    run_all_jobs(authed.app)

    job = _job(authed, job_id)
    assert job["state"] == "SUCCESS"
    assert job["mode"] == "LIVE"
    assert job["result"]["evidence"] == "LIVE"
    assert job["result"]["live"] is True
    assert job["result"]["balance"] == {
        "remaining": "2200",
        "total": "2200",
        "completeness": "EXACT",
    }
    items = _items(authed, account_id)
    assert len(items) == 1
    assert items[0]["source"] == "LIVE"
    assert items[0]["remaining"] == "2200"
    assert items[0]["unit"] == "workbuddy_credits"
    with authed.app.state.db.read() as conn:
        sources = [
            row["source"]
            for row in conn.execute(
                "SELECT source FROM balance_snapshots WHERE account_id=?", (account_id,)
            )
        ]
    assert sources == ["LIVE"]


def test_balance_with_real_account_without_switch_writes_nothing(authed, monkeypatch):
    account_id = _make_real_account(authed, "M18-双开关关", live=False)

    def unexpected(*args, **kwargs):  # pragma: no cover - must never run
        raise AssertionError("real adapter must not be reached without switches")

    monkeypatch.setattr(wb, "balance", unexpected)

    response = _queue(authed, account_id, mode="LIVE")
    assert response.status_code == 202, response.text
    job_id = response.json()["job_ids"][0]
    run_all_jobs(authed.app)

    job = _job(authed, job_id)
    assert job["state"] == "NEEDS_HUMAN"
    assert job["error_code"] == "LIVE_NOT_APPROVED"
    assert job["result"]["evidence"] == "LIVE"
    assert job["result"]["safe_reason"] == "真实执行未开启：请在账号页打开该账号的真实执行开关"
    assert _items(authed, account_id) == []
    with authed.app.state.db.read() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM balance_snapshots WHERE account_id=?", (account_id,)
        ).fetchone()[0]
    assert count == 0


def test_balance_without_credential_needs_login(authed):
    created = authed.post(
        "/api/v1/accounts", json={"platform_id": "workbuddy_cn", "label": "M18-未授权"}
    )
    assert created.status_code == 201, created.text
    account_id = created.json()["id"]
    authed.patch(f"/api/v1/accounts/{account_id}", json={"enabled": True})

    response = _queue(authed, account_id, mode="LIVE")
    assert response.status_code == 202, response.text
    job_id = response.json()["job_ids"][0]
    run_all_jobs(authed.app)

    job = _job(authed, job_id)
    assert job["state"] == "NEEDS_HUMAN"
    assert job["error_code"] == "AUTH_REQUIRED"
    assert job["result"]["safe_reason"] == "该账号未授权，请先登录"
    assert _items(authed, account_id) == []


def test_balance_401_marks_auth_expired_and_writes_no_snapshot(authed, monkeypatch):
    account_id = _make_real_account(authed, "M18-401")
    monkeypatch.setattr(
        wb,
        "balance",
        lambda platform_id, auth: wb.BalanceResult("AUTH_REQUIRED", 401, "认证被拒绝"),
    )
    response = _queue(authed, account_id, mode="LIVE")
    job_id = response.json()["job_ids"][0]
    run_all_jobs(authed.app)

    job = _job(authed, job_id)
    assert job["state"] == "AUTH_REQUIRED"
    assert _items(authed, account_id) == []
    status = authed.get(f"/api/v1/accounts/{account_id}/authorization/status").json()
    assert status["auth_status"] == "EXPIRED"


def test_legacy_synthetic_snapshot_is_hidden_and_not_cached(authed, monkeypatch):
    from app.adapters.base import Balance
    from app.core.clock import now_ts

    account_id = _make_real_account(authed, "M18-历史快照")
    db = authed.app.state.db
    with db.write() as conn:
        account = repo.get_account(conn, account_id)
        balances.record_balance(
            conn,
            account=account,
            balance=Balance(
                unit="workbuddy_credits",
                remaining=Decimal("209"),
                observed_at=now_ts(),
                completeness="EXACT",
            ),
            job_id=None,
            source="LEGACY_SYNTHETIC",
        )
    assert _items(authed, account_id) == []

    monkeypatch.setattr(wb, "balance", _real_balance())
    response = _queue(authed, account_id, mode="LIVE")
    assert response.status_code == 202, response.text
    payload = response.json()
    assert payload["cached"] == []
    assert len(payload["job_ids"]) == 1
    run_all_jobs(authed.app)

    items = _items(authed, account_id)
    assert len(items) == 1
    assert items[0]["source"] == "LIVE"
    assert items[0]["remaining"] == "2200"
