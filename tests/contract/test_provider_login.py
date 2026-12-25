from __future__ import annotations

import json
import time

import httpx
import pytest

from app.adapters import live_dispatch, minimax_real, qoder_real
from app.db import repositories as repo
from app.services import credentials, executor, provider_login
from tests.helpers import account_map, auth_headers


def _headers(client):
    return auth_headers(client)


def _status_transport(*, checked: bool = False) -> httpx.MockTransport:
    days = (
        [{"is_today": True, "status": 3, "day_no": 5}]
        if checked
        else [{"is_today": False, "status": 3, "day_no": 4}]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "agent.minimax.cn"
        return httpx.Response(
            200,
            json={"base_resp": {"status_code": 0}, "data": {"days": days}},
        )

    return httpx.MockTransport(handler)


def _device_transport(
    calls: list[str],
    *,
    auth_url: str = "https://account.minimax.cn/device?user_code=ABCD-EFGH",
    token_error: str | None = None,
    pending_polls: int = 1,
) -> httpx.MockTransport:
    state = {"polls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        calls.append(f"{request.method} {path}")
        if path == "/oauth2/device/code":
            return httpx.Response(
                200,
                json={
                    "device_code": "dev-code-1",
                    "user_code": "ABCD-EFGH",
                    "verification_uri_complete": auth_url,
                    "expires_in": 600,
                    "interval": 3,
                },
            )
        if path == "/oauth2/token":
            if token_error is not None:
                return httpx.Response(400, json={"error": token_error})
            state["polls"] += 1
            if state["polls"] <= pending_polls:
                return httpx.Response(
                    400, json={"error": "authorization_pending"}
                )
            return httpx.Response(
                200,
                json={
                    "access_token": "mmoat_device",
                    "refresh_token": "mmort_device",
                    "expires_in": 3600,
                },
            )
        if path == "/matrix/api/v1/user/profile":
            return httpx.Response(
                200,
                json={
                    "base_resp": {"status_code": 0},
                    "user_id": "mm-uid-9",
                    "user_name": "MiniMax 用户",
                    "email": "user@example.com",
                },
            )
        if path == "/minimax-cloud/api/v1/signin/status":
            return httpx.Response(
                200,
                json={
                    "base_resp": {"status_code": 0},
                    "data": {"days": [{"is_today": False, "status": 3, "day_no": 4}]},
                },
            )
        raise AssertionError(f"unexpected request {request.method} {request.url}")


    return httpx.MockTransport(handler)


def test_platform_list_exposes_login_methods(authed):
    items = authed.get("/api/v1/platforms").json()["items"]
    methods = {item["platform_id"]: item["login_methods"] for item in items}
    assert methods["workbuddy_cn"] == ["QR"]
    assert methods["qoder_cn"] == ["PAT", "IMPORT"]
    assert methods["trae_cn"] == ["IMPORT"]
    assert methods["minimax_cn"] == ["DEVICE_CODE", "IMPORT"]
    assert methods["lobsterai"] == []


def test_qoder_pat_login_is_authorized_and_stores_secret(authed, monkeypatch):
    monkeypatch.setattr(
        qoder_real,
        "fetch_account",
        lambda pat, transport=None: {"uid": "qoder-uid-1", "nickname": "Qoder 用户"},
    )
    monkeypatch.setattr(
        qoder_real,
        "probe",
        lambda platform_id, auth, transport=None, now=None: qoder_real.Probe(
            "SUCCESS", 200, eligibility="ELIGIBLE", active=True, claimed_today=False
        ),
    )
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "qoder_cn",
            "method": "PAT",
            "payload": {"pat": "pat-secret-value"},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "AUTHORIZED"
    assert body["method"] == "PAT"
    assert body["account"]["id"]
    assert "pat-secret-value" not in response.text

    created = account_map(authed)[body["account"]["label"]]
    assert created["platform_id"] == "qoder_cn"
    assert created["auth_status"] == "VALID"


def test_qoder_invalid_pat_is_201_failed(authed, monkeypatch):
    def reject(pat, transport=None):
        raise qoder_real.AuthRejected()

    monkeypatch.setattr(qoder_real, "fetch_account", reject)
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "qoder_cn", "method": "PAT", "payload": {"pat": "bad"}},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["state"] == "FAILED"
    assert body["safe_reason"] == "令牌无效或已过期，请在Qoder重新生成"
    assert "bad" not in json.dumps(body, ensure_ascii=False)


def test_minimax_malformed_import_is_201_failed(authed):
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "minimax_cn", "method": "IMPORT", "payload": {"auth_json": "{}"}},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["state"] == "FAILED"
    assert body["safe_reason"] == "这不是有效的 MiniMax 登录态文件，请重新导出"


def test_minimax_import_is_probed_and_stored(authed, monkeypatch):
    monkeypatch.setattr(provider_login, "_TRANSPORT", _status_transport(checked=True))
    auth_json = json.dumps(
        {
            "records": {
                "com.minimax.code": {
                    "accessToken": "mmoat_secret",
                    "refreshToken": "mmort_secret",
                    "userId": "minimax-uid-1",
                }
            }
        }
    )
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "minimax_cn",
            "method": "IMPORT",
            "payload": {"auth_json": auth_json},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "AUTHORIZED"
    assert body["account"]["id"]
    assert "mmoat_secret" not in response.text
    created = account_map(authed)[body["account"]["label"]]
    assert created["platform_id"] == "minimax_cn"
    assert created["auth_status"] == "VALID"


def test_minimax_device_code_login_persists_encrypted_tokens(authed, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(provider_login, "_TRANSPORT", _device_transport(calls))
    created = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "minimax_cn", "method": "DEVICE_CODE", "payload": {}},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["state"] == "PENDING"
    assert body["method"] == "DEVICE_CODE"
    assert body["auth_url"].startswith("https://")
    assert body["user_code"] == "ABCD-EFGH"
    assert body["poll_after_ms"] >= 2000
    assert body["account"] is None
    assert "mmoat" not in created.text
    session_id = body["id"]

    pending = authed.get(f"/api/v1/auth/sessions/{session_id}").json()
    assert pending["state"] == "PENDING"
    assert "mmoat" not in json.dumps(pending, ensure_ascii=False)

    done = authed.get(f"/api/v1/auth/sessions/{session_id}").json()
    assert done["state"] == "AUTHORIZED", done
    assert done["account"]["label"] == "MiniMax 用户"
    assert "mmoat_device" not in json.dumps(done, ensure_ascii=False)
    # polled pending once and succeeded once; profile fetched once
    assert calls.count("POST /oauth2/token") == 2
    assert calls.count("GET /matrix/api/v1/user/profile") == 1

    account_id = done["account"]["id"]
    db = authed.app.state.db
    cipher = authed.app.state.cipher
    with db.read() as conn:
        row = repo.get_credential(conn, account_id)
        account = repo.get_account(conn, account_id)
        record = credentials.load_cli_auth(conn, cipher, account)
    assert row is not None
    assert b"mmoat_device" not in bytes(row["ciphertext"])
    assert record["access_token"] == "mmoat_device"
    assert record["refresh_token"] == "mmort_device"
    assert record["kind"] == "DEVICE"
    assert record["region"] == "CN"


def test_minimax_device_code_rejects_non_https_auth_url(authed, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        provider_login,
        "_TRANSPORT",
        _device_transport(calls, auth_url="http://account.minimax.cn/device"),
    )
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "minimax_cn", "method": "DEVICE_CODE", "payload": {}},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["state"] == "FAILED"
    assert "https" in (body["safe_reason"] or "")
    assert body["auth_url"] is None


def test_minimax_device_code_denied_and_expired(authed, monkeypatch):
    for error, expected in (
        ("access_denied", "拒绝"),
        ("expired_token", "过期"),
    ):
        calls: list[str] = []
        monkeypatch.setattr(
            provider_login, "_TRANSPORT", _device_transport(calls, token_error=error)
        )
        created = authed.post(
            "/api/v1/auth/sessions",
            headers=_headers(authed),
            json={"platform_id": "minimax_cn", "method": "DEVICE_CODE", "payload": {}},
        )
        session_id = created.json()["id"]
        result = authed.get(f"/api/v1/auth/sessions/{session_id}").json()
        assert result["state"] == "FAILED", result
        assert expected in (result["safe_reason"] or "")


def test_minimax_pending_session_can_be_canceled(authed, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        provider_login, "_TRANSPORT", _device_transport(calls, pending_polls=99)
    )
    created = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "minimax_cn", "method": "DEVICE_CODE", "payload": {}},
    )
    session_id = created.json()["id"]
    canceled = authed.delete(
        f"/api/v1/auth/sessions/{session_id}", headers=_headers(authed)
    )
    assert canceled.status_code == 204
    assert authed.get(f"/api/v1/auth/sessions/{session_id}").json()["state"] == "CANCELED"


def test_login_session_binds_to_existing_account(authed, monkeypatch):
    monkeypatch.setattr(provider_login, "_TRANSPORT", _status_transport(checked=False))
    accounts = account_map(authed)
    bound = accounts["测试-MiniMax-1"]
    before = len(accounts)
    auth_json = json.dumps(
        {
            "records": {
                "com.minimax.code": {
                    "accessToken": "mmoat_bound",
                    "userId": "minimax-bound-uid",
                }
            }
        }
    )
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "minimax_cn",
            "method": "IMPORT",
            "account_id": bound["id"],
            "payload": {"auth_json": auth_json},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "AUTHORIZED"
    assert body["account"]["id"] == bound["id"]
    # No new account: the credential was attached to the chosen one.
    assert len(account_map(authed)) == before
    assert "mmoat_bound" not in response.text


def test_sync_login_session_cannot_be_canceled(authed):
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "minimax_cn", "method": "IMPORT", "payload": {"auth_json": "{}"}},
    )
    assert response.status_code == 201
    session_id = response.json()["id"]
    canceled = authed.delete(
        f"/api/v1/auth/sessions/{session_id}", headers=_headers(authed)
    )
    assert canceled.status_code == 409
    assert canceled.json()["code"] == "SESSION_NOT_CANCELABLE"


# --------------------------------------------------------------------------- #
# M21i: one automatic VALIDATE probe right after binding
# --------------------------------------------------------------------------- #
def _device_session(authed, monkeypatch, transport) -> dict:
    monkeypatch.setattr(provider_login, "_TRANSPORT", transport)
    created = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "minimax_cn", "method": "DEVICE_CODE", "payload": {}},
    )
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]
    assert authed.get(f"/api/v1/auth/sessions/{session_id}").json()["state"] == "PENDING"
    done = authed.get(f"/api/v1/auth/sessions/{session_id}").json()
    assert done["state"] == "AUTHORIZED", done
    return done


def _probe_record(authed, account_id: str) -> dict:
    with authed.app.state.db.read() as conn:
        return credentials.probe_record(conn, account_id) or {}


def _account(authed, account_id: str) -> dict:
    with authed.app.state.db.read() as conn:
        return repo.get_account(conn, account_id)


def test_device_login_auto_validates_account(authed, monkeypatch):
    calls: list[str] = []
    done = _device_session(authed, monkeypatch, _device_transport(calls))
    account_id = done["account"]["id"]
    account = _account(authed, account_id)
    assert account["auth_status"] == "VALID"
    assert account["live_enabled"] == 1
    record = _probe_record(authed, account_id)
    assert record["outcome"] == "SUCCESS"
    assert record["http_status"] == 200


def test_device_login_probe_401_keeps_session_but_marks_auth_required(
    authed, monkeypatch
):
    monkeypatch.setattr(
        live_dispatch,
        "probe",
        lambda platform_id, auth, transport=None, now=None: minimax_real.Probe(
            "AUTH_REQUIRED", 401, "登录态已失效"
        ),
    )
    monkeypatch.setattr(
        live_dispatch, "refresh", lambda platform_id, auth, transport=None: None
    )
    calls: list[str] = []
    done = _device_session(authed, monkeypatch, _device_transport(calls))
    account_id = done["account"]["id"]
    account = _account(authed, account_id)
    # Binding succeeded, but the credential is not usable: never VALID.
    assert account["auth_status"] == "EXPIRED"
    record = _probe_record(authed, account_id)
    assert record["outcome"] == "AUTH_REQUIRED"
    assert record["http_status"] == 401
    # The tokens were still stored, and the session is still AUTHORIZED.
    with authed.app.state.db.read() as conn:
        stored = credentials.load_cli_auth(
            conn, authed.app.state.cipher, repo.get_account(conn, account_id)
        )
    assert stored["access_token"] == "mmoat_device"
    assert done["state"] == "AUTHORIZED"


def test_device_login_probe_timeout_stays_review(authed, monkeypatch):
    monkeypatch.setattr(executor, "AUTO_VALIDATE_TIMEOUT_SECONDS", 0.05)

    def slow_probe(platform_id, auth, transport=None, now=None):
        time.sleep(0.5)
        return minimax_real.Probe(
            "SUCCESS", 200, eligibility="ELIGIBLE", active=True, claimed_today=False
        )

    monkeypatch.setattr(live_dispatch, "probe", slow_probe)
    calls: list[str] = []
    done = _device_session(authed, monkeypatch, _device_transport(calls))
    account_id = done["account"]["id"]
    assert _account(authed, account_id)["auth_status"] == "REVIEW"
    record = _probe_record(authed, account_id)
    assert record["outcome"] == "TIMEOUT"
    assert "自动校验" in (record["safe_reason"] or "")


def test_device_login_probe_exception_stays_review(authed, monkeypatch):
    def broken_probe(platform_id, auth, transport=None, now=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(live_dispatch, "probe", broken_probe)
    calls: list[str] = []
    done = _device_session(authed, monkeypatch, _device_transport(calls))
    account_id = done["account"]["id"]
    assert _account(authed, account_id)["auth_status"] == "REVIEW"
    record = _probe_record(authed, account_id)
    assert "自动校验" in (record["safe_reason"] or "")


def test_import_auto_validates_account(authed, monkeypatch):
    monkeypatch.setattr(provider_login, "_TRANSPORT", _status_transport(checked=True))
    auth_json = json.dumps(
        {
            "records": {
                "com.minimax.code": {
                    "accessToken": "mmoat_import",
                    "refreshToken": "mmort_import",
                    "userId": "minimax-uid-import",
                }
            }
        }
    )
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "minimax_cn",
            "method": "IMPORT",
            "payload": {"auth_json": auth_json},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "AUTHORIZED"
    account_id = body["account"]["id"]
    assert _account(authed, account_id)["auth_status"] == "VALID"
    record = _probe_record(authed, account_id)
    assert record["outcome"] == "SUCCESS"


def test_pat_auto_validates_account(authed, monkeypatch):
    monkeypatch.setattr(
        qoder_real,
        "fetch_account",
        lambda pat, transport=None: {"uid": "qoder-auto-uid", "nickname": "Qoder 自动"},
    )
    monkeypatch.setattr(
        qoder_real,
        "probe",
        lambda platform_id, auth, transport=None, now=None: qoder_real.Probe(
            "SUCCESS", 200, eligibility="ELIGIBLE", active=True, claimed_today=False
        ),
    )
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "qoder_cn",
            "method": "PAT",
            "payload": {"pat": "pat-auto-validate"},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "AUTHORIZED"
    account_id = body["account"]["id"]
    assert _account(authed, account_id)["auth_status"] == "VALID"
    record = _probe_record(authed, account_id)
    assert record["outcome"] == "SUCCESS"

def test_zhima_sms_login_is_authorized_and_stores_cli_auth(authed, monkeypatch):
    """芝麻短信登录：一等登录方式，同步 AUTHORIZED，凭据加密存 CLI_AUTH。"""
    from app.services import zhima_lane

    monkeypatch.setattr(
        zhima_lane,
        "login",
        lambda phone, code, captcha_id=None: {
            "access_token": "zm-access-token-1",
            "refresh_token": "zm-refresh-token-1",
            "uid": phone,
            "nickname": phone,
            "domain": "zhima.taiji.com.cn",
            "kind": "SMS",
            "expires_at": None,
        },
    )
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "zhima_cn",
            "region": "CN",
            "method": "SMS",
            "payload": {"phone": "13800001111", "code": "123456", "captcha_id": "cap-1"},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "AUTHORIZED"
    assert body["method"] == "SMS"
    assert body["account"]["id"]
    assert "zm-access-token-1" not in response.text

    created = account_map(authed)[body["account"]["label"]]
    assert created["platform_id"] == "zhima_cn"
    assert created["label"] == "138****1111"
    assert created["auth_status"] == "VALID"


def test_zhima_sms_login_rejected_is_201_failed(authed, monkeypatch):
    from app.services import zhima_lane

    def reject(phone, code, captcha_id=None):
        raise zhima_lane.ZhimaError(401, "登录被拒绝：验证码错误", kind="auth")

    monkeypatch.setattr(zhima_lane, "login", reject)
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "zhima_cn",
            "method": "SMS",
            "payload": {"phone": "13800001112", "code": "000000"},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "FAILED"
    assert "验证码错误" in body["safe_reason"]
    assert body["account"] is None


def test_zhima_sms_login_without_code_is_201_failed(authed):
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "zhima_cn", "method": "SMS", "payload": {"phone": "13800001113"}},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "FAILED"
    assert "验证码" in body["safe_reason"]


def test_auth_sms_code_sends_via_zhima_lane(authed, monkeypatch):
    from app.services import zhima_lane

    sent: list[str] = []
    monkeypatch.setattr(
        zhima_lane, "send_sms", lambda phone: (sent.append(phone), "cap-9")[1]
    )
    response = authed.post(
        "/api/v1/auth/sms/code",
        headers=_headers(authed),
        json={"platform_id": "zhima_cn", "phone": "13800001114"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["sent"] is True
    assert body["phone"] == "138****1114"
    assert body["captcha_id"] == "cap-9"
    assert sent == ["13800001114"]

    refused = authed.post(
        "/api/v1/auth/sms/code",
        headers=_headers(authed),
        json={"platform_id": "workbuddy_cn", "phone": "13800001114"},
    )
    assert refused.status_code == 409, refused.text


def test_send_sms_surfaces_upstream_business_error(monkeypatch):
    """芝麻把业务失败包在 HTTP 200 里；必须透出上游 message，不能当发送成功。"""
    from app.services import zhima_lane

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/agent/system/login/sms/code"
        return httpx.Response(
            200,
            json={"code": 200, "data": None,
                  "message": "短信发送失败：触发云通信流控限制,请稍后再试",
                  "status": "error"},
        )

    monkeypatch.setattr(zhima_lane, "_client", lambda timeout=120.0, transport=None, **kwargs:
                        httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(zhima_lane.ZhimaError) as exc:
        zhima_lane.send_sms("13800001114")
    assert exc.value.status == 502
    assert "触发云通信流控限制" in exc.value.message


# --------------------------------------------------------------------------- #
# 浏览器 Token 登录：短信被风控收不到时的替代入口
# --------------------------------------------------------------------------- #
def _fake_jwt(claims: dict) -> str:
    import base64 as _b64

    def part(obj) -> str:
        raw = _b64.urlsafe_b64encode(
            json.dumps(obj, ensure_ascii=False).encode("utf-8")
        ).decode("ascii").rstrip("=")
        return raw

    return f"{part({'alg': 'none'})}.{part(claims)}.sig"


def test_zhima_browser_token_login_creates_account(authed, monkeypatch):
    """粘贴有效 access token：校验通过即建号，uid/手机号取自 JWT claims。"""
    import time

    from app.services import zhima_lane

    token = _fake_jwt({"loginName": "13800001114", "nickname": "测试号",
                       "exp": int(time.time()) + 3600})
    monkeypatch.setattr(
        zhima_lane, "verify_token", lambda access_token: ["deepseek-v4.1-flash"]
    )
    response = authed.post(
        "/api/v1/zhima/token",
        headers=_headers(authed),
        json={"token": f"Bearer {token}"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["label"] == "138****1114"
    assert body["auth_status"] == "VALID"
    assert body["models"] == 1
    assert body["has_refresh_token"] is False
    assert body["expires_at"] == int(time.time()) + 3600

    accounts = authed.get(
        "/api/v1/accounts", headers=_headers(authed)
    ).json()
    zhima = [a for a in accounts["items"] if a["platform_id"] == "zhima_cn"]
    assert any(a["id"] == body["account_id"] for a in zhima)


def test_zhima_browser_token_login_rejects_invalid_token(authed, monkeypatch):
    """上游 401：透传为 401，提示重新复制，不建账号。"""
    from app.services import zhima_lane

    def deny(access_token: str):
        raise zhima_lane.ZhimaError(
            401, "Token 无效或已过期，请重新从芝麻网页版复制", kind="auth"
        )

    monkeypatch.setattr(zhima_lane, "verify_token", deny)
    response = authed.post(
        "/api/v1/zhima/token",
        headers=_headers(authed),
        json={"token": _fake_jwt({"loginName": "13800001114"})},
    )
    assert response.status_code == 401, response.text
    assert "重新从芝麻网页版复制" in response.json()["message"]


def test_send_sms_accepts_code_zero_success(monkeypatch):
    """短信接口常见 code=0；成功码不能被当成服务不可用。"""
    from app.services import zhima_lane

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"code": 0, "data": {"captchaId": "cid-1"}, "message": "成功"},
        )

    monkeypatch.setattr(zhima_lane, "_client", lambda timeout=120.0, transport=None, **kwargs:
                        httpx.Client(transport=httpx.MockTransport(handler)))
    assert zhima_lane.send_sms("13800001114") == "cid-1"


# --------------------------------------------------------------------------- #
# minimax_intl：设备码必须走国际版主机，且不能被并发轮询写坏
# （业主实测：网页授权完成后回网关「没反应」，根因就是下面两条）
# --------------------------------------------------------------------------- #
def _intl_device_transport(calls: list[str], *, pending_polls: int = 1) -> httpx.MockTransport:
    state = {"polls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        calls.append(f"{host} {request.method} {request.url.path}")
        assert host in ("account.minimax.io", "agent.minimax.io"), calls
        path = request.url.path
        if path == "/oauth2/device/code":
            return httpx.Response(
                200,
                json={
                    "device_code": "intl-dev-code",
                    "user_code": "BHUT-B6JQ",
                    "verification_uri_complete": (
                        "https://account.minimax.io/oauth-authorize?user_code=BHUT-B6JQ"
                    ),
                    "expires_in": 300,
                    "interval": 3,
                },
            )
        if path == "/oauth2/token":
            state["polls"] += 1
            if state["polls"] <= pending_polls:
                return httpx.Response(400, json={"error": "authorization_pending"})
            return httpx.Response(
                200,
                json={
                    "access_token": "intl-access",
                    "refresh_token": "intl-refresh",
                    "expires_in": 3600,
                },
            )
        if path == "/minimax-cloud/api/v1/credit/details":
            # 国际版没有 user/profile：账号标识与昵称都从积分明细里取
            return httpx.Response(
                200,
                json={
                    "base_resp": {"status_code": 0},
                    "data": {
                        "user_id": "intl-uid-1",
                        "user_name": "Intl 用户",
                        "credit_list": [],
                    },
                },
            )
        if path == "/matrix/api/v1/user/profile":
            return httpx.Response(
                200,
                json={
                    "base_resp": {"status_code": 0},
                    "user_id": "intl-uid-1",
                    "user_name": "Intl 用户",
                    "email": "intl@example.com",
                },
            )
        if path == "/minimax-cloud/api/v1/signin/status":
            return httpx.Response(
                200,
                json={
                    "base_resp": {"status_code": 0},
                    "data": {"days": [{"is_today": False, "status": 3, "day_no": 4}]},
                },
            )
        raise AssertionError(f"unexpected request {host} {path}")

    return httpx.MockTransport(handler)


def test_minimax_intl_device_code_login_uses_intl_hosts(authed, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        provider_login, "_TRANSPORT", _intl_device_transport(calls, pending_polls=1)
    )
    created = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "minimax_intl",
            "region": "GLOBAL",
            "method": "DEVICE_CODE",
            "payload": {},
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["state"] == "PENDING"
    assert body["user_code"] == "BHUT-B6JQ"
    assert body["auth_url"].startswith("https://account.minimax.io/oauth-authorize")
    session_id = body["id"]

    assert authed.get(f"/api/v1/auth/sessions/{session_id}").json()["state"] == "PENDING"
    done = authed.get(f"/api/v1/auth/sessions/{session_id}").json()
    assert done["state"] == "AUTHORIZED", done
    assert done["account"]["label"] == "Intl 用户"
    # 一次未授权 + 一次授权成功；资料走 agent.minimax.io 的 credit/details
    assert calls.count("account.minimax.io POST /oauth2/token") == 2
    assert any("agent.minimax.io GET /minimax-cloud/api/v1/credit/details" == call for call in calls)
    assert all("workbuddy" not in call for call in calls)

    db = authed.app.state.db
    cipher = authed.app.state.cipher
    with db.read() as conn:
        account = repo.get_account(conn, done["account"]["id"])
        record = credentials.load_cli_auth(conn, cipher, account)
    assert account["platform_id"] == "minimax_intl"
    assert record["access_token"] == "intl-access"
    assert record["region"] == "GLOBAL"


def test_intl_device_session_is_not_polled_as_workbuddy(authed, monkeypatch):
    """后台 session_scan 必须把国际版设备码会话交给 provider_login，而不是扫码轮询。"""
    from app.services import login_sessions

    calls: list[str] = []
    monkeypatch.setattr(
        provider_login, "_TRANSPORT", _intl_device_transport(calls, pending_polls=99)
    )
    created = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "minimax_intl",
            "region": "GLOBAL",
            "method": "DEVICE_CODE",
            "payload": {},
        },
    )
    session_id = created.json()["id"]

    def _boom(*args, **kwargs):  # pragma: no cover - 只有回归才会被调用
        raise AssertionError("国际版设备码会话被送进了 WorkBuddy 扫码轮询")

    monkeypatch.setattr(login_sessions, "_poll", _boom)
    db = authed.app.state.db
    cipher = authed.app.state.cipher
    # 会话刚建时被 poll_after_ms 节流挡住，先把它「放置」几秒模拟后台扫描。
    with db.write() as conn:
        conn.execute(
            "UPDATE auth_sessions SET updated_at=updated_at-10 WHERE id=?", (session_id,)
        )
    assert login_sessions.scan(db, cipher) >= 1
    assert any("account.minimax.io POST /oauth2/token" == call for call in calls)
    assert authed.get(f"/api/v1/auth/sessions/{session_id}").json()["state"] == "PENDING"


def test_authorized_session_is_not_overwritten_by_late_failed_poll(authed, monkeypatch):
    """并发轮询里输掉的那一次拿到 400，不得把已成功的授权抹成 FAILED。"""
    calls: list[str] = []
    monkeypatch.setattr(
        provider_login, "_TRANSPORT", _intl_device_transport(calls, pending_polls=99)
    )
    created = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "minimax_intl",
            "region": "GLOBAL",
            "method": "DEVICE_CODE",
            "payload": {},
        },
    )
    session_id = created.json()["id"]
    db = authed.app.state.db

    provider_login._finish(db, session_id, "AUTHORIZED", account_id=None)
    provider_login._finish(db, session_id, "FAILED", reason="登录授权已过期，请重新发起登录")

    assert authed.get(f"/api/v1/auth/sessions/{session_id}").json()["state"] == "AUTHORIZED"


def _trae_web_jwt(uid: str = "trae-web-uid-1") -> str:
    import base64

    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
    body = (
        base64.urlsafe_b64encode(json.dumps({"uid": uid}).encode())
        .rstrip(b"=")
        .decode()
    )
    return f"{header}.{body}.sig"


def test_trae_web_cookie_import_is_authorized_and_keeps_cookie(authed, monkeypatch):
    token = _trae_web_jwt()
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.host}{request.url.path}")
        if request.url.path == "/cloudide/api/v3/common/GetUserToken":
            assert request.url.host == "api.trae.cn"
            assert request.headers["Cookie"] == "sid=web-cookie-secret; other=1"
            assert request.headers["Origin"] == "https://www.trae.cn"
            assert request.headers["Referer"] == "https://www.trae.cn/agent"
            return httpx.Response(
                200, json={"Result": {"Token": token, "ExpiredAt": 1790000000000}}
            )
        assert request.url.host == "api.trae.cn"
        assert request.headers["Authorization"] == f"Cloud-IDE-JWT {token}"
        assert request.headers["X-Cloudide-Token"] == token
        assert request.url.path == "/trae/api/v2/ug/checkin_credits/status"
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

    monkeypatch.setattr(provider_login, "_TRANSPORT", httpx.MockTransport(handler))
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "trae_cn",
            "method": "IMPORT",
            "payload": {"auth_json": "Cookie: sid=web-cookie-secret; other=1"},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "AUTHORIZED"
    assert "web-cookie-secret" not in response.text
    assert token not in response.text
    created = account_map(authed)[body["account"]["label"]]
    assert created["platform_id"] == "trae_cn"
    assert created["auth_status"] == "VALID"
    assert calls.count("POST api.trae.cn/cloudide/api/v3/common/GetUserToken") == 1
    assert calls.count("POST api.trae.cn/trae/api/v2/ug/checkin_credits/status") >= 1

    db = authed.app.state.db
    cipher = authed.app.state.cipher
    with db.read() as conn:
        account = repo.get_account(conn, body["account"]["id"])
        auth = credentials.load_cli_auth(conn, cipher, account)
        row = repo.get_credential(conn, account["id"])
    assert auth["cookie"] == "sid=web-cookie-secret; other=1"
    assert auth["access_token"] == token
    assert auth["uid"] == "trae-web-uid-1"
    assert b"web-cookie-secret" not in bytes(row["ciphertext"])


def test_trae_web_cookie_expired_import_is_failed_with_chinese_reason(authed, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.trae.cn"
        assert request.url.path == "/cloudide/api/v3/common/GetUserToken"
        return httpx.Response(401, json={"message": "session expired"})

    monkeypatch.setattr(provider_login, "_TRANSPORT", httpx.MockTransport(handler))
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "trae_cn",
            "method": "IMPORT",
            "payload": {"auth_json": "sid=secret-cookie-value"},
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["state"] == "FAILED"
    assert body["safe_reason"] == "网页登录态已失效，请重新复制 Cookie"
    assert "secret-cookie-value" not in response.text
