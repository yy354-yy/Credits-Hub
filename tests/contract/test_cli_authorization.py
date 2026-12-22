"""M10-B contract: CLI auth endpoint errors, status metadata and no plaintext."""
from __future__ import annotations

import base64
import json
from dataclasses import replace

from app.adapters import workbuddy_real as wb
from tests.helpers import auth_headers, login, make_client, prepare

UID = "user-123456789"


def _b64(value: dict) -> str:
    raw = json.dumps(value).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _jwt() -> str:
    return f"{_b64({'alg': 'none'})}.{_b64({'exp': 1900000000})}.sig"


def _write_auth(path) -> None:
    path.write_text(
        json.dumps(
            {
                "account": {"uid": UID, "nickname": "测试昵称"},
                "auth": {"accessToken": _jwt(), "tokenType": "Bearer", "domain": "tencent.com"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _seed_account(client, platform_id: str = "workbuddy_cn", label: str = "CLI-账号") -> str:
    created = client.post("/api/v1/accounts", json={"platform_id": platform_id, "label": label})
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _open(settings, path):
    prepare(settings, seed=True)
    return make_client(replace(settings, cli_auth_path=path))


def test_missing_file_returns_cli_auth_missing(settings, case_dir):
    with _open(settings, case_dir / "missing.info") as client:
        login(client)
        client.headers.update(auth_headers(client))
        account_id = _seed_account(client)
        response = client.post(f"/api/v1/accounts/{account_id}/authorization/cli")
        assert response.status_code == 409
        assert response.json()["code"] == "CLI_AUTH_MISSING"


def test_invalid_file_returns_cli_auth_invalid(settings, case_dir):
    path = case_dir / "bad.info"
    path.write_text("not-json", encoding="utf-8")
    with _open(settings, path) as client:
        login(client)
        client.headers.update(auth_headers(client))
        account_id = _seed_account(client)
        response = client.post(f"/api/v1/accounts/{account_id}/authorization/cli")
        assert response.status_code == 409
        assert response.json()["code"] == "CLI_AUTH_INVALID"


def test_manual_only_and_other_platforms_are_rejected(settings, case_dir):
    _write_auth(case_dir / "auth.info")
    with _open(settings, case_dir / "auth.info") as client:
        login(client)
        client.headers.update(auth_headers(client))
        manual_id = _seed_account(client, "qwen_office", "CLI-人工账号")
        manual = client.post(f"/api/v1/accounts/{manual_id}/authorization/cli")
        assert manual.status_code == 409
        assert manual.json()["code"] == "CONTRACT_NOT_VERIFIED"

        minimax_id = _seed_account(client, "minimax_cn", "CLI-其他平台")
        other = client.post(f"/api/v1/accounts/{minimax_id}/authorization/cli")
        assert other.status_code == 409
        assert other.json()["code"] == "CONTRACT_NOT_VERIFIED"


def test_401_probe_returns_cli_auth_rejected(settings, case_dir, monkeypatch):
    _write_auth(case_dir / "auth.info")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, auth: wb.ProbeResult("AUTH_REQUIRED", 401, "认证被拒绝"),
    )
    with _open(settings, case_dir / "auth.info") as client:
        login(client)
        client.headers.update(auth_headers(client))
        account_id = _seed_account(client)
        response = client.post(f"/api/v1/accounts/{account_id}/authorization/cli")
        assert response.status_code == 409
        assert response.json()["code"] == "CLI_AUTH_REJECTED"
        status = client.get(f"/api/v1/accounts/{account_id}/authorization/status").json()
        assert status["format"] is None


def test_success_stores_encrypted_cli_auth_and_masked_status(settings, case_dir, monkeypatch):
    _write_auth(case_dir / "auth.info")
    monkeypatch.setattr(
        wb,
        "probe",
        lambda platform_id, auth: wb.ProbeResult(
            "SUCCESS", 200, None, 0, eligibility="ELIGIBLE", claimed_today=False, active=True
        ),
    )
    with _open(settings, case_dir / "auth.info") as client:
        login(client)
        client.headers.update(auth_headers(client))
        account_id = _seed_account(client)
        response = client.post(f"/api/v1/accounts/{account_id}/authorization/cli")
        assert response.status_code == 202, response.text
        assert set(response.json()) == {"validate_job_id"}
        assert _jwt() not in response.text

        status = client.get(f"/api/v1/accounts/{account_id}/authorization/status").json()
        assert status["mode"] == "CLI_AUTH"
        assert status["format"] == "CLI_AUTH"
        assert status["external_account"] == {"masked_uid": "***6789", "nickname": "测试昵称"}
        assert status["expires_at"] == "2030-03-17T17:46:40Z"
        assert status["auth_status"] == "REVIEW"
        # 其他渠道保持既有提示语义，不因为有效期临近就标成自动续期。
        assert status["auto_refresh"] is False

    for suffix in ("", "-wal", "-shm"):
        path = settings.db_path.with_name(settings.db_path.name + suffix)
        if path.exists():
            assert _jwt().encode() not in path.read_bytes()
