import pytest
from cryptography.fernet import Fernet

from app.core.errors import ConfigError, CredentialError
from app.core.security import (
    CredentialCipher,
    csrf_token_for,
    hash_password,
    sha256_hex,
    verify_password,
)


def test_argon2id_password_roundtrip():
    hashed = hash_password("correct horse battery staple")
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "correct horse battery staple")
    assert not verify_password(hashed, "wrong password")


def test_credential_cipher_binds_account_platform_format_version():
    cipher = CredentialCipher(Fernet.generate_key())
    token = "synthetic-token-value"
    blob = cipher.encrypt(
        token, account_id="acct-1", platform_id="minimax_cn", format="SESSION_JSON", version=1
    )
    assert token.encode() not in blob
    assert (
        cipher.decrypt(
            blob, account_id="acct-1", platform_id="minimax_cn", format="SESSION_JSON", version=1
        )
        == token
    )
    with pytest.raises(CredentialError):
        cipher.decrypt(
            blob, account_id="acct-2", platform_id="minimax_cn", format="SESSION_JSON", version=1
        )
    with pytest.raises(CredentialError):
        cipher.decrypt(
            blob, account_id="acct-1", platform_id="minimax_cn", format="SESSION_JSON", version=2
        )


def test_key_file_missing_raises_clear_config_error(case_dir):
    with pytest.raises(ConfigError) as exc:
        CredentialCipher.from_key_file(case_dir / "missing.key")
    assert "gen-key" in str(exc.value)


def test_csrf_token_deterministic_per_session_hash():
    session_hash = sha256_hex("raw-session")
    first = csrf_token_for("server-secret", session_hash)
    second = csrf_token_for("server-secret", session_hash)
    assert first == second
    assert first != csrf_token_for("other-secret", session_hash)
    assert len(first) > 20
