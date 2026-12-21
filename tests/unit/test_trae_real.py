from __future__ import annotations

import base64
import hashlib
import json
import re

import httpx
import pytest

from app.adapters import trae_real


def _jwt(uid: str = "u-web-1", extra: dict | None = None) -> str:
    payload = {"uid": uid, "exp": 1800000000}
    if extra:
        payload.update(extra)
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    return f"{header}.{body}.sig"


def _no_network(request: httpx.Request) -> httpx.Response:  # pragma: no cover
    raise AssertionError(f"unexpected request {request.method} {request.url}")


def _encrypt(payload: dict) -> str:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    body = json.dumps(payload).encode("utf-8")
    plain = hashlib.sha512(body).digest() + body
    random_part = bytes(range(32))
    salt = bytes(a ^ b for a, b in zip(trae_real._SALT_A, trae_real._SALT_B))
    derived = hashlib.sha512(hashlib.sha512(random_part).digest() + salt).digest()
    encryptor = Cipher(algorithms.AES(derived[:16]), modes.CBC(derived[16:32])).encryptor()
    cipher_text = encryptor.update(plain + bytes([16 - len(plain) % 16]) * (16 - len(plain) % 16))
    cipher_text += encryptor.finalize()
    return base64.b64encode(trae_real._HEADER_AES + random_part + cipher_text).decode("ascii")


def test_parse_import_decrypts_storage_json():
    value = _encrypt({"token": "jwt-abc", "refresh_token": "rt-1", "user_id": "u-1"})
    record = trae_real.parse_import(json.dumps({"iCubeAuthInfo://icube.cloudide": value}))
    assert record["access_token"] == "jwt-abc"
    assert record["refresh_token"] == "rt-1"
    assert record["uid"] == "u-1"
    assert record["cookie"] is None
    assert record["api_host"] == "https://api.trae.cn"


def test_parse_import_accepts_plain_record_and_rejects_international():
    record = trae_real.parse_import(
        json.dumps({"token": "jwt-abc", "refresh_token": "rt", "user_id": "u-1"})
    )
    assert record["uid"] == "u-1"
    try:
        trae_real.parse_import(
            json.dumps({"token": "jwt", "user_id": "u", "host": "https://api.trae.ai"})
        )
    except ValueError as exc:
        assert "国际" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("accepted international host")


def test_parse_import_rejects_bad_ciphertext():
    try:
        trae_real.parse_import(
            json.dumps({"iCubeAuthInfo://icube.cloudide": base64.b64encode(b"x" * 200).decode()})
        )
    except ValueError as exc:
        assert "TRAE" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("accepted garbage")


def test_parse_import_web_cookie_exchanges_get_user_token():
    token = _jwt("u-web-1")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.method == "POST"
        assert request.url.host == "api.trae.cn"
        assert request.url.path == "/cloudide/api/v3/common/GetUserToken"
        assert request.headers["Cookie"] == "sid=abc; token=xyz"
        assert request.headers["Origin"] == "https://www.trae.cn"
        assert request.headers["Referer"] == "https://www.trae.cn/agent"
        assert request.headers["Content-Type"] == "application/json"
        assert json.loads(request.content) == {}
        return httpx.Response(
            200, json={"Result": {"Token": token, "ExpiredAt": 1790000000000}}
        )

    record = trae_real.parse_import("sid=abc; token=xyz", httpx.MockTransport(handler))
    assert len(seen) == 1
    assert record["access_token"] == token
    assert record["uid"] == "u-web-1"
    assert record["cookie"] == "sid=abc; token=xyz"
    assert record["expires_at"] == 1790000000
    assert record["api_host"] == "https://api.trae.cn"


def test_parse_import_accepts_cookie_header_line():
    token = _jwt("u-web-2")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Cookie"] == "sid=abc; token=xyz"
        return httpx.Response(
            200, json={"Result": {"Token": token, "ExpiredAt": 1790000000000}}
        )

    record = trae_real.parse_import("Cookie: sid=abc; token=xyz", httpx.MockTransport(handler))
    assert record["uid"] == "u-web-2"
    assert record["cookie"] == "sid=abc; token=xyz"


@pytest.mark.parametrize(
    "raw_template",
    [
        "{token}",
        "Cloud-IDE-JWT {token}",
        "Bearer {token}",
        "x-cloudide-token: {token}",
        "X-Cloudide-Token: {token}",
        "Authorization: Cloud-IDE-JWT {token}",
    ],
)
def test_parse_import_accepts_web_token_forms(raw_template: str):
    token = _jwt("u-web-3")
    record = trae_real.parse_import(
        raw_template.format(token=token), httpx.MockTransport(_no_network)
    )
    assert record["access_token"] == token
    assert record["uid"] == "u-web-3"
    assert record["cookie"] is None


def test_parse_import_accepts_get_user_token_json_response():
    token = _jwt("u-web-4")
    raw = json.dumps({"Result": {"Token": token, "ExpiredAt": 1790000000000}})
    record = trae_real.parse_import(raw, httpx.MockTransport(_no_network))
    assert record["access_token"] == token
    assert record["uid"] == "u-web-4"
    assert record["expires_at"] == 1790000000
    assert record["cookie"] is None


def _raw_jwt(payload: dict) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    return f"{header}.{body}.sig"


def test_parse_import_reads_uid_from_nested_data_id():
    token = _raw_jwt(
        {
            "data": {
                "id": 4334729181528842,
                "source": "session",
                "source_id": "src-1",
                "tenant_id": "tenant-1",
                "type": "user",
            },
            "exp": 1797823398,
            "iat": 1797794598,
        }
    )
    record = trae_real.parse_import(token, httpx.MockTransport(_no_network))
    assert record["access_token"] == token
    assert record["uid"] == "4334729181528842"
    assert record["cookie"] is None


def test_parse_import_get_user_token_json_uses_userid_fallback():
    token = _raw_jwt({"exp": 1797823398})
    raw = json.dumps(
        {
            "Result": {
                "Token": token,
                "ExpiredAt": 1790000000000,
                "UserID": 4334729181528842,
            }
        }
    )
    record = trae_real.parse_import(raw, httpx.MockTransport(_no_network))
    assert record["access_token"] == token
    assert record["uid"] == "4334729181528842"
    assert record["expires_at"] == 1790000000


def test_parse_import_cookie_exchange_uses_result_userid_fallback():
    token = _raw_jwt({"data": {"source": "session"}, "exp": 1797823398})

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.trae.cn"
        return httpx.Response(
            200,
            json={
                "Result": {
                    "Token": token,
                    "ExpiredAt": 1790000000000,
                    "UserID": "4334729181528842",
                }
            },
        )

    record = trae_real.parse_import("sid=abc", httpx.MockTransport(handler))
    assert record["access_token"] == token
    assert record["uid"] == "4334729181528842"
    assert record["cookie"] == "sid=abc"


def test_parse_import_web_errors_are_chinese_and_do_not_leak():
    secret = "sid=super-secret-cookie-value"

    with pytest.raises(ValueError) as exc:
        trae_real.parse_import("   ")
    assert "TRAE" in str(exc.value)

    with pytest.raises(ValueError) as exc:
        trae_real.parse_import("not a login state")
    assert "TRAE" in str(exc.value)
    assert "not a login state" not in str(exc.value)

    bad_jwt = base64.urlsafe_b64encode(b'{"alg":"HS256"}').rstrip(b"=").decode()
    bad_body = base64.urlsafe_b64encode(b'{"foo":1}').rstrip(b"=").decode()
    bad_token = f"{bad_jwt}.{bad_body}.sig"
    with pytest.raises(ValueError) as exc:
        trae_real.parse_import(bad_token, httpx.MockTransport(_no_network))
    assert "JWT" in str(exc.value)
    assert bad_token not in str(exc.value)

    def h401(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "expired"})

    with pytest.raises(ValueError) as exc:
        trae_real.parse_import(secret, httpx.MockTransport(h401))
    assert str(exc.value) == trae_real.WEB_EXPIRED_REASON
    assert secret not in str(exc.value)

    def h403(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    with pytest.raises(ValueError) as exc:
        trae_real.parse_import(secret, httpx.MockTransport(h403))
    assert str(exc.value) == trae_real.WEB_EXPIRED_REASON

    def hbad(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.trae.cn"
        return httpx.Response(200, text="<!doctype html><html>oops</html>")

    with pytest.raises(ValueError) as exc:
        trae_real.parse_import(secret, httpx.MockTransport(hbad))
    assert "异常" in str(exc.value)
    assert "api.trae.cn" in str(exc.value)
    assert secret not in str(exc.value)
    assert "oops" not in str(exc.value)

    def hnone(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"Result": {}})

    with pytest.raises(ValueError) as exc:
        trae_real.parse_import(secret, httpx.MockTransport(hnone))
    assert "未返回令牌" in str(exc.value)
    assert secret not in str(exc.value)

    def h500(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="internal-secret")

    with pytest.raises(ValueError) as exc:
        trae_real.parse_import(secret, httpx.MockTransport(h500))
    assert "HTTP 500" in str(exc.value)
    assert secret not in str(exc.value)
    assert "internal-secret" not in str(exc.value)


def test_web_import_uses_trae_cn_client_device_shape():
    token = _jwt("u-web-shape")
    record = trae_real.parse_import(token, httpx.MockTransport(_no_network))
    assert record["device_id"] == trae_real._seed_device_id("u-web-shape")
    assert record["machine_id"] == trae_real._seed_machine_id("u-web-shape")
    assert re.fullmatch(r"[1-9]\d{14}", record["device_id"])
    assert re.fullmatch(r"[0-9a-f]{64}", record["machine_id"])
    # Same account stays on the same device; another account gets its own.
    again = trae_real.parse_import(token, httpx.MockTransport(_no_network))
    assert again["device_id"] == record["device_id"]
    other = trae_real.parse_import(_jwt("u-web-other"), httpx.MockTransport(_no_network))
    assert other["device_id"] != record["device_id"]


def test_desktop_import_keeps_its_own_device_and_headers_fallback_uses_new_shape():
    record = trae_real.parse_import(
        json.dumps(
            {
                "token": "jwt-abc",
                "refresh_token": "rt",
                "user_id": "u-1",
                "device_id": "1234567890123456",
                "machine_id": "ab" * 16,
            }
        )
    )
    assert record["device_id"] == "1234567890123456"
    assert record["machine_id"] == "ab" * 16
    headers = trae_real._headers({"access_token": "jwt", "uid": "u-header"})
    assert headers["X-Device-Id"] == trae_real._seed_device_id("u-header")
    assert headers["X-Machine-Id"] == trae_real._seed_machine_id("u-header")


def test_probe_and_claim_headers_and_codes():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["Authorization"] == "Cloud-IDE-JWT jwt-abc"
        assert request.headers["X-Uid"] == "u-1"
        assert request.headers["X-App-Id"] == trae_real.APP_ID
        assert json.loads(request.content) == {"req_source": 1}
        if request.url.path.endswith("/status"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "checked_in": False,
                    "credits": 20,
                    "total_credits": 100,
                    "enable": True,
                },
            )
        return httpx.Response(200, json={"code": 0, "gained_credits": 20})

    auth = {"access_token": "jwt-abc", "uid": "u-1"}
    probe = trae_real.probe("trae_cn", auth, httpx.MockTransport(handler))
    assert probe.outcome == "SUCCESS"
    assert probe.claimed_today is False
    assert probe.total_credits == "100"
    claim = trae_real.claim("trae_cn", auth, httpx.MockTransport(handler))
    assert claim.outcome == "SUCCESS"
    assert claim.credit == "20"
    assert len(seen) == 2


def test_probe_claim_expired_message_for_web_cookie():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401)

    auth = {"access_token": "jwt", "uid": "u-1", "cookie": "sid=abc"}
    probe = trae_real.probe("trae_cn", auth, httpx.MockTransport(handler))
    assert probe.outcome == "AUTH_REQUIRED"
    assert probe.safe_reason == "网页登录态已失效，请重新复制 Cookie"
    claim = trae_real.claim("trae_cn", auth, httpx.MockTransport(handler))
    assert claim.outcome == "AUTH_REQUIRED"
    assert claim.safe_reason == "网页登录态已失效，请重新复制 Cookie"


def test_claim_device_rejected_is_needs_human():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 9074, "message": "same device"})

    result = trae_real.claim(
        "trae_cn", {"access_token": "jwt", "uid": "u"}, httpx.MockTransport(handler)
    )
    assert result.outcome == "NEEDS_HUMAN"
    assert "设备" in (result.safe_reason or "")


def test_refresh_uses_legacy_exchange():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/cloudide/api/v3/trae/oauth/ExchangeToken"
        body = json.loads(request.content)
        assert body["ClientID"] == "ono9krqynydwx5"
        assert body["RefreshToken"] == "rt-1"
        return httpx.Response(200, json={"Result": {"Token": "jwt-new"}})

    result = trae_real.refresh(
        "trae_cn",
        {"access_token": "jwt", "refresh_token": "rt-1", "uid": "u"},
        httpx.MockTransport(handler),
    )
    assert result is not None
    assert result["access_token"] == "jwt-new"


def test_refresh_web_cookie_exchanges_new_token():
    token = _jwt("u-web-1")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.trae.cn"
        assert request.url.path == "/cloudide/api/v3/common/GetUserToken"
        assert request.headers["Cookie"] == "sid=abc"
        assert request.headers["Origin"] == "https://www.trae.cn"
        return httpx.Response(
            200, json={"Result": {"Token": token, "ExpiredAt": 1790000000000}}
        )

    result = trae_real.refresh(
        "trae_cn",
        {"access_token": "old", "uid": "u-web-1", "cookie": "sid=abc"},
        httpx.MockTransport(handler),
    )
    assert result is not None
    assert result["access_token"] == token
    assert result["cookie"] == "sid=abc"
    assert result["expires_at"] == 1790000000


def test_refresh_web_expired_cookie_returns_none():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    assert (
        trae_real.refresh(
            "trae_cn",
            {"access_token": "old", "uid": "u-web-1", "cookie": "sid=abc"},
            httpx.MockTransport(handler),
        )
        is None
    )

def test_trae_session_context_roundtrip(monkeypatch):
    from app.core.security import CredentialCipher
    from app.services import credentials as creds

    row = {}
    monkeypatch.setattr(creds.repo, "get_credential", lambda *_: row)
    monkeypatch.setattr(creds.repo, "upsert_credential", lambda conn, **kw: row.update(kw))
    for name in ("set_setting", "update_account", "audit"):
        monkeypatch.setattr(creds.repo, name, lambda *a, **kw: None)
    monkeypatch.setattr(creds, "clear_probe", lambda *_: None)
    account = {"platform_id": "trae_cn", "id": "unit-test"}
    cipher = CredentialCipher(base64.urlsafe_b64encode(bytes(32)))
    context = dict(device_id="test-device", machine_id="test-machine",
                   ide_version="test-version", client_id="test-client")
    meta = creds.store_cli_auth(None, cipher, account=account,
                                record=dict(uid="test", access_token="test", **context))
    assert not context.keys() & meta.keys()
    for profile in (None, {"device_id": "new-test-device"}, None):
        saved = creds.load_cli_auth(None, cipher, account)
        assert context.items() <= saved.items()
        creds.save_cli_tokens(None, cipher, account=account, access_token="renewed",
                              refresh_token=None, expires_at=None, refresh_expires_at=None,
                              profile=profile)
        context.update(profile or {})
    assert context.items() <= creds.load_cli_auth(None, cipher, account).items()
