"""Security primitives: Argon2id passwords, session/CSRF tokens, Fernet.

Secrets never appear in command line arguments or logs. The credential cipher
binds every ciphertext to account_id / platform_id / format / version, so a
copied blob cannot be decrypted for a different account.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken

from .errors import ConfigError, CredentialError

_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError, ValueError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except (InvalidHashError, ValueError):
        return True


def new_token() -> str:
    return secrets.token_urlsafe(32)


def sha256_hex(value: str | bytes) -> str:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def csrf_token_for(server_secret: str, session_token_hash: str) -> str:
    """Deterministic CSRF token for a session.

    The server only persists the session token hash; the CSRF token can be
    recomputed from it with a server-side secret, so GET /auth/session always
    returns the value the client must echo in X-CSRF-Token.
    """
    digest = hmac.new(
        server_secret.encode("utf-8"),
        session_token_hash.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


class CredentialCipher:
    """Fernet wrapper with encryption-time binding to its account/platform."""

    def __init__(self, key: bytes):
        try:
            self._fernet = Fernet(key)
        except (ValueError, TypeError) as exc:
            raise ConfigError(
                "HUB_KEY_FILE 内容不是合法的 Fernet 密钥；请用 `python -m app.cli gen-key` 重新生成"
            ) from exc

    @classmethod
    def from_key_file(cls, path: Path) -> "CredentialCipher":
        if not path.exists():
            raise ConfigError(
                f"凭据密钥文件不存在：{path}\n"
                "请先运行 `python -m app.cli gen-key --out <HUB_KEY_FILE>` 生成密钥，"
                "或设置 HUB_KEY_FILE 指向已有密钥文件。为避免凭据丢失，服务不会自动生成密钥。"
            )
        raw = path.read_bytes().strip()
        if not raw:
            raise ConfigError(f"凭据密钥文件为空：{path}；请用 `python -m app.cli gen-key` 重新生成")
        return cls(raw)

    def encrypt(
        self,
        plaintext: str,
        *,
        account_id: str,
        platform_id: str,
        format: str,
        version: int,
    ) -> bytes:
        envelope = {
            "account_id": account_id,
            "platform_id": platform_id,
            "format": format,
            "version": int(version),
            "secret": plaintext,
        }
        payload = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return self._fernet.encrypt(payload)

    def decrypt(
        self,
        ciphertext: bytes,
        *,
        account_id: str,
        platform_id: str,
        format: str,
        version: int,
    ) -> str:
        try:
            payload = json.loads(self._fernet.decrypt(bytes(ciphertext)).decode("utf-8"))
        except (InvalidToken, ValueError, TypeError) as exc:
            raise CredentialError("凭据密文无法解密") from exc
        expected = {
            "account_id": account_id,
            "platform_id": platform_id,
            "format": format,
            "version": int(version),
        }
        for key, value in expected.items():
            if payload.get(key) != value:
                raise CredentialError("凭据绑定校验失败：密文属于其他账号或版本")
        secret = payload.get("secret")
        if not isinstance(secret, str) or not secret:
            raise CredentialError("凭据内容缺失")
        return secret


def generate_key_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(str(path), flags, 0o600)
    try:
        os.write(fd, key + b"\n")
    finally:
        os.close(fd)
    try:
        os.chmod(path, 0o600)
    except OSError:
        # Windows ignores POSIX modes; the file still lives in a private folder.
        pass
