"""M10: SESSION_JSON sanitization and ciphertext binding."""
from __future__ import annotations

import pytest

from app.core.errors import CredentialError
from app.core.security import CredentialCipher
from app.db import repositories as repo
from app.db.connection import Database
from app.services import credentials
from tests.helpers import prepare

SESSION = {
    "cookies": [
        {"name": "skey", "value": "s3cr3t-cookie-value", "domain": "copilot.tencent.com"},
        {"name": "", "value": "dropped"},
    ],
    "local_storage": {
        "access_token": "s3cr3t-token-value",
        "userInfo": '{"name":"x"}',
        "theme": "dark",
        "random_cache": "drop-me",
    },
}


def test_sanitize_session_keeps_only_cookies_and_whitelisted_keys():
    sanitized = credentials.sanitize_session(SESSION)
    assert [cookie["name"] for cookie in sanitized["cookies"]] == ["skey"]
    assert sanitized["local_storage"] == {
        "access_token": "s3cr3t-token-value",
        "userInfo": '{"name":"x"}',
    }
    assert "theme" not in sanitized["local_storage"]


def test_sanitize_session_rejects_empty_or_malformed():
    with pytest.raises(ValueError):
        credentials.sanitize_session({})
    with pytest.raises(ValueError):
        credentials.sanitize_session({"cookies": "no"})
    with pytest.raises(ValueError):
        credentials.sanitize_session({"cookies": [{"name": "a", "value": "x"}] * 51})
    with pytest.raises(ValueError):
        credentials.sanitize_session(
            {"local_storage": {"access_token": "x" * (credentials.MAX_VALUE_LENGTH + 1)}}
        )


def test_session_ciphertext_is_bound_to_account_and_has_no_plaintext(settings):
    prepare(settings, seed=True)
    db = Database(settings.db_path)
    cipher = CredentialCipher.from_key_file(settings.key_file)
    with db.write() as conn:
        account = repo.get_account_by_label(conn, "workbuddy_cn", "测试-WorkBuddy-1")
        assert account is not None
        credentials.store_session(conn, cipher, account=account, session=SESSION)
        row = repo.get_credential(conn, account["id"])
        assert row is not None
        blob = bytes(row["ciphertext"])
        assert row["format"] == "SESSION_JSON"
        assert b"s3cr3t-cookie-value" not in blob
        assert b"s3cr3t-token-value" not in blob

        loaded = credentials.load_session(conn, cipher, account)
        assert loaded is not None
        assert loaded["cookies"][0]["value"] == "s3cr3t-cookie-value"

    # The same ciphertext must not decrypt for any other account binding.
    with pytest.raises(CredentialError):
        cipher.decrypt(
            blob,
            account_id="acct-someone-else",
            platform_id=account["platform_id"],
            format="SESSION_JSON",
            version=1,
        )


def test_revoke_clears_credential_and_probe(settings):
    prepare(settings, seed=True)
    db = Database(settings.db_path)
    cipher = CredentialCipher.from_key_file(settings.key_file)
    with db.write() as conn:
        account = repo.get_account_by_label(conn, "workbuddy_cn", "测试-WorkBuddy-1")
        credentials.store_session(conn, cipher, account=account, session=SESSION)
        credentials.record_probe(
            conn, account["id"], outcome="SUCCESS", http_status=200, safe_reason=None
        )
        assert credentials.probe_record(conn, account["id"]) is not None
        credentials.revoke(conn, account["id"])
        assert repo.get_credential(conn, account["id"]) is None
        assert credentials.probe_record(conn, account["id"]) is None
        refreshed = repo.get_account(conn, account["id"])
        assert refreshed["auth_status"] == "UNCONFIGURED"
