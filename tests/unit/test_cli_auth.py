"""M10-B: CodeBuddy CLI auth-file parsing and metadata masking."""
from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import pytest

from app.services import cli_auth

USER = "user-123456789"


def _b64(value: dict) -> str:
    raw = json.dumps(value).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _jwt() -> str:
    return f"{_b64({'alg': 'none'})}.{_b64({'exp': 1900000000, 'sub': USER})}.sig"


def _write(path, payload) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _settings(path):
    return SimpleNamespace(cli_auth_path=path)


def _valid_payload():
    return {
        "account": {"uid": USER, "nickname": "测试昵称"},
        "auth": {
            "accessToken": _jwt(),
            "tokenType": "Bearer",
            "domain": "tencent.com",
        },
        "accounts": [{"uid": "other", "nickname": "other"}],
    }


def test_read_valid_file_keeps_only_needed_fields(case_dir):
    path = case_dir / "auth.info"
    _write(path, _valid_payload())
    record = cli_auth.read(_settings(path))
    assert record["uid"] == USER
    assert record["nickname"] == "测试昵称"
    assert record["domain"] == "tencent.com"
    assert record["expires_at"] == 1900000000
    assert record["access_token"] == _jwt()
    # public_view never exposes the token
    view = cli_auth.public_view(record)
    assert "access_token" not in view
    assert view["token_length"] == len(_jwt())
    assert view["uid"] == "***6789"


def test_read_keeps_refresh_fields_but_public_view_hides_tokens(case_dir):
    path = case_dir / "auth.info"
    payload = _valid_payload()
    payload["auth"].update(
        {
            "refreshToken": "rt-secret-value",
            "refreshExpiresAt": 1950000000,
            "expiresIn": 3600,
            "refreshExpiresIn": 86400,
        }
    )
    _write(path, payload)
    record = cli_auth.read(_settings(path))
    assert record["refresh_token"] == "rt-secret-value"
    assert record["refresh_expires_at"] == 1950000000
    assert record["token_expires_in"] == 3600
    assert record["refresh_token_expires_in"] == 86400
    view = cli_auth.public_view(record)
    assert "rt-secret-value" not in repr(view)
    assert view["has_refresh_token"] is True
    assert view["refresh_expires_at"] == 1950000000


def test_missing_file_raises_missing(case_dir):
    with pytest.raises(cli_auth.CliAuthMissing):
        cli_auth.read(_settings(case_dir / "nope.info"))


def test_invalid_json_and_shape(case_dir):
    path = case_dir / "auth.info"
    path.write_text("not json", encoding="utf-8")
    with pytest.raises(cli_auth.CliAuthInvalid):
        cli_auth.read(_settings(path))
    _write(path, {"auth": {}, "account": {}})
    with pytest.raises(cli_auth.CliAuthInvalid):
        cli_auth.read(_settings(path))


def test_non_jwt_token_is_rejected(case_dir):
    path = case_dir / "auth.info"
    payload = _valid_payload()
    payload["auth"]["accessToken"] = "opaque-token"
    _write(path, payload)
    with pytest.raises(cli_auth.CliAuthInvalid):
        cli_auth.read(_settings(path))


def test_millisecond_expiry_is_normalized(case_dir):
    path = case_dir / "auth.info"
    payload = _valid_payload()
    payload["auth"]["expiresAt"] = 1900000000000
    _write(path, payload)
    assert cli_auth.read(_settings(path))["expires_at"] == 1900000000


def test_mask_uid():
    assert cli_auth.mask_uid("user-123456789") == "***6789"
    assert cli_auth.mask_uid("abc") == "***"
    assert cli_auth.mask_uid(None) is None


def test_default_path_uses_localappdata_on_windows(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    resolved = cli_auth.default_path()
    assert resolved.name == "Tencent-Cloud.coding-copilot.info"
    assert "CodeBuddyExtension" in str(resolved)
