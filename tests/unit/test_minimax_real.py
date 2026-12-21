from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import parse_qs

import httpx
import pytest

from app.adapters import minimax_real
from app.adapters.livebase import AuthRejected
from app.core.clock import now_ts

TOKEN = "mmoat_test_access"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _device_json(**overrides) -> dict:
    payload = {
        "device_code": "dev-code-1",
        "user_code": "ABCD-EFGH",
        "verification_uri_complete": "https://account.minimax.cn/device?user_code=ABCD-EFGH",
        "expires_in": 600,
        "interval": 5,
    }
    payload.update(overrides)
    return payload


def _ok(**data) -> dict:
    return {"base_resp": {"status_code": 0, "status_msg": "ok"}, **data}


def _today(status: int = 3) -> dict:
    return {
        "data": {
            "days": [
                {"is_today": False, "status": 3, "day_no": 4},
                {"is_today": True, "status": status, "day_no": 5, "points": 20, "bonus_points": 5},
            ]
        }
    }


# --------------------------------------------------------------------------- #
# device code
# --------------------------------------------------------------------------- #
def test_start_device_login_uses_rfc8628_and_s256_pkce():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["method"] = request.method
        seen["form"] = parse_qs(request.content.decode("utf-8"))
        return httpx.Response(200, json=_device_json())

    started = minimax_real.start_device_login(httpx.MockTransport(handler))
    assert seen["method"] == "POST"
    assert seen["url"] == "https://account.minimax.cn/oauth2/device/code"
    form = seen["form"]
    assert form["client_id"] == ["mcode-public"]
    assert form["scope"] == ["agent.default"]
    assert form["audience"] == ["agent-backend"]
    assert form["code_challenge_method"] == ["S256"]
    verifier = started["verifier"]
    expected = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    assert form["code_challenge"] == [expected]
    # RFC 7636: no base64 padding in verifier or challenge.
    assert "=" not in verifier and "=" not in expected
    assert started["auth_url"].startswith("https://")
    assert started["user_code"] == "ABCD-EFGH"
    assert started["state"] == "PENDING"
    assert started["interval_ms"] == 5000
    assert started["expires_at"] > 0


def test_start_device_login_rejects_non_https_url():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json=_device_json(verification_uri_complete="http://account.minimax.cn/x"),
        )
    )
    with pytest.raises(minimax_real.UpstreamError) as excinfo:
        minimax_real.start_device_login(transport)
    assert "https" in str(excinfo.value)


def test_start_device_login_reports_upstream_failure():
    transport = httpx.MockTransport(lambda request: httpx.Response(503, json={}))
    with pytest.raises(minimax_real.UpstreamError):
        minimax_real.start_device_login(transport)


def test_poll_device_login_pending_and_errors():
    pending = httpx.MockTransport(
        lambda request: httpx.Response(400, json={"error": "authorization_pending"})
    )
    assert isinstance(
        minimax_real.poll_device_login({"device_code": "d", "verifier": "v"}, pending),
        minimax_real.Pending,
    )
    slow = httpx.MockTransport(
        lambda request: httpx.Response(400, json={"error": "slow_down"})
    )
    assert isinstance(
        minimax_real.poll_device_login({"device_code": "d", "verifier": "v"}, slow),
        minimax_real.Pending,
    )
    expired = httpx.MockTransport(
        lambda request: httpx.Response(400, json={"error": "expired_token"})
    )
    assert isinstance(
        minimax_real.poll_device_login({"device_code": "d", "verifier": "v"}, expired),
        minimax_real.Expired,
    )
    denied = httpx.MockTransport(
        lambda request: httpx.Response(400, json={"error": "access_denied"})
    )
    assert isinstance(
        minimax_real.poll_device_login({"device_code": "d", "verifier": "v"}, denied),
        minimax_real.Denied,
    )


def test_poll_device_login_returns_tokens():
    def handler(request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode("utf-8"))
        assert form["grant_type"] == [minimax_real.DEVICE_GRANT]
        assert form["device_code"] == ["dev-code-1"]
        assert form["code_verifier"] == ["verifier-1"]
        return httpx.Response(
            200,
            json={
                "access_token": TOKEN,
                "refresh_token": "mmort_1",
                "expires_in": 3600,
            },
        )

    result = minimax_real.poll_device_login(
        {"device_code": "dev-code-1", "verifier": "verifier-1"},
        httpx.MockTransport(handler),
    )
    assert isinstance(result, minimax_real.Tokens)
    assert result.access_token == TOKEN
    assert result.refresh_token == "mmort_1"
    assert result.expires_at > 0


# --------------------------------------------------------------------------- #
# refresh
# --------------------------------------------------------------------------- #
def test_refresh_rotates_tokens_and_rejects_a_reused_refresh_token():
    valid = {"mmort_old"}

    def handler(request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode("utf-8"))
        assert form["grant_type"] == ["refresh_token"]
        assert form["client_id"] == ["mcode-public"]
        token = form["refresh_token"][0]
        if token not in valid:
            return httpx.Response(400, json={"error": "invalid_grant"})
        valid.discard(token)
        valid.add("mmort_new")
        return httpx.Response(
            200,
            json={
                "access_token": "mmoat_new",
                "refresh_token": "mmort_new",
                "expires_in": 3600,
            },
        )

    transport = httpx.MockTransport(handler)
    record = {"access_token": "mmoat_old", "refresh_token": "mmort_old", "uid": "u1"}
    refreshed = minimax_real.refresh(record, transport)
    assert refreshed["access_token"] == "mmoat_new"
    assert refreshed["refresh_token"] == "mmort_new"
    # The old value is now dead: a second refresh with it must fail.
    with pytest.raises(AuthRejected):
        minimax_real.refresh(record, transport)


def test_refresh_without_refresh_token_makes_no_request():
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no refresh token, no request")

    assert minimax_real.refresh({"access_token": TOKEN}, httpx.MockTransport(handler)) is None


# --------------------------------------------------------------------------- #
# business reads
# --------------------------------------------------------------------------- #
def test_fetch_checkin_status_status_3_means_checked():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=_ok(**_today(3))))
    status = minimax_real.fetch_checkin_status(TOKEN, transport)
    assert status == {
        "checked": True,
        "streak_days": 5,
        "points": 20,
        "bonus_points": 5,
    }


def test_fetch_checkin_status_status_other_than_3_means_not_checked():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=_ok(**_today(1))))
    status = minimax_real.fetch_checkin_status(TOKEN, transport)
    assert status is not None
    assert status["checked"] is False


def test_fetch_checkin_status_without_today_is_none():
    payload = {"data": {"days": [{"is_today": False, "status": 3}]}}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=_ok(**payload)))
    assert minimax_real.fetch_checkin_status(TOKEN, transport) is None


def test_base_resp_failure_is_a_chinese_upstream_error():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"base_resp": {"status_code": 1004, "status_msg": "internal detail"}}
        )
    )
    with pytest.raises(minimax_real.UpstreamError) as excinfo:
        minimax_real.fetch_checkin_status(TOKEN, transport)
    message = str(excinfo.value)
    assert "MiniMax" in message
    assert "internal detail" not in message


def test_http_401_is_auth_rejected():
    transport = httpx.MockTransport(lambda request: httpx.Response(401, json={}))
    with pytest.raises(AuthRejected):
        minimax_real.fetch_checkin_status(TOKEN, transport)


def test_profile_follows_official_minimax_redirect():
    """国际版 profile 会回 307；必须跟随官方域内跳转，否则登录被判「读不到资料」。"""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "agent.minimax.io" and request.url.path == "/matrix/api/v1/user/profile":
            return httpx.Response(
                307, headers={"location": "https://api.minimax.io/matrix/api/v1/user/profile"}
            )
        assert request.url.host == "api.minimax.io"
        return httpx.Response(
            200,
            json={"base_resp": {"status_code": 0}, "user_id": "intl-uid", "user_name": "Intl"},
        )

    profile = minimax_real.fetch_profile(
        TOKEN, httpx.MockTransport(handler), agent_base="https://agent.minimax.io"
    )
    assert profile["uid"] == "intl-uid"
    assert seen[0] == "https://agent.minimax.io/matrix/api/v1/user/profile"
    assert seen[1] == "https://api.minimax.io/matrix/api/v1/user/profile"


def test_profile_refuses_redirect_outside_minimax_domains():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(307, headers={"location": "https://evil.example/p"})
    )
    with pytest.raises(minimax_real.UpstreamError) as excinfo:
        minimax_real.fetch_profile(TOKEN, transport, agent_base="https://agent.minimax.io")
    assert "跳转" in str(excinfo.value)


def test_fetch_credits_parses_summary():
    payload = _ok(
        op_credit_summary={
            "total_remaining_amount": 123.456,
            "free_remaining_amount": 100,
            "purchased_remaining_amount": 23.456,
        },
        plan_name="Pro",
    )
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=payload)
    )
    credits = minimax_real.fetch_credits(TOKEN, transport)
    assert str(credits["total"]) == "123.46"
    assert str(credits["free"]) == "100.00"
    assert str(credits["purchased"]) == "23.46"
    assert credits["plan"] == "Pro"


def test_fetch_credits_falls_back_to_legacy_fields():
    payload = _ok(total_remains_credit=88, is_pro_builder=True)
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=payload)
    )
    credits = minimax_real.fetch_credits(TOKEN, transport)
    assert str(credits["total"]) == "88.00"
    assert credits["plan"] == "Pro"


def test_claim_checkin_maps_already_and_success():
    already = httpx.MockTransport(
        lambda request: httpx.Response(200, json=_ok(data={"claim_result": 2}))
    )
    assert minimax_real.claim_checkin(TOKEN, already)["status"] == "already"
    claimed = httpx.MockTransport(
        lambda request: httpx.Response(
            200, json=_ok(data={"claim_result": 1, "points": 30, "day_no": 6})
        )
    )
    result = minimax_real.claim_checkin(TOKEN, claimed)
    assert result == {"status": "claimed", "points": 30, "streak_days": 6}


# --------------------------------------------------------------------------- #
# executor-facing probe
# --------------------------------------------------------------------------- #
def test_probe_checked_today_is_success_and_claimed():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=_ok(**_today(3))))
    result = minimax_real.probe(
        "minimax_cn", {"access_token": TOKEN, "uid": "u1"}, transport
    )
    assert result.outcome == "SUCCESS"
    assert result.claimed_today is True
    assert result.eligibility == "ELIGIBLE"


def test_probe_without_today_is_eligible():
    payload = {"data": {"days": []}}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=_ok(**payload)))
    result = minimax_real.probe(
        "minimax_cn", {"access_token": TOKEN, "uid": "u1"}, transport
    )
    assert result.outcome == "SUCCESS"
    assert result.claimed_today is False


def test_probe_base_resp_failure_needs_human_with_chinese_reason():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"base_resp": {"status_code": 7}})
    )
    result = minimax_real.probe(
        "minimax_cn", {"access_token": TOKEN, "uid": "u1"}, transport
    )
    assert result.outcome == "NEEDS_HUMAN"
    assert "MiniMax" in (result.safe_reason or "")
    assert result.claimed_today is None


def test_probe_401_requires_auth():
    transport = httpx.MockTransport(lambda request: httpx.Response(401, json={}))
    result = minimax_real.probe(
        "minimax_cn", {"access_token": TOKEN, "uid": "u1"}, transport
    )
    assert result.outcome == "AUTH_REQUIRED"
    assert result.http_status == 401


def test_probe_reports_missing_credential():
    result = minimax_real.probe("minimax_cn", {})
    assert result.outcome == "AUTH_REQUIRED"


def test_claim_is_never_a_fake_success_without_credential():
    result = minimax_real.claim("minimax_cn", {})
    assert result.outcome == "AUTH_REQUIRED"


# --------------------------------------------------------------------------- #
# import parsing / capability honesty
# --------------------------------------------------------------------------- #
def test_parse_import_accepts_auth_store_records():
    raw = json.dumps(
        {
            "records": {
                "com.minimax.code": {
                    "accessToken": "mmoat_abc",
                    "refreshToken": "mmort_def",
                    "expiresAtMs": 1_800_000_000_000,
                    "userId": "u1",
                }
            }
        }
    )
    record = minimax_real.parse_import(raw)
    assert record["access_token"] == "mmoat_abc"
    assert record["refresh_token"] == "mmort_def"
    assert record["expires_at"] == 1_800_000_000
    assert record["uid"] == "u1"
    assert record["kind"] == "IMPORT"


def test_parse_import_rejects_garbage():
    for raw in ("not-json", "{}", '{"records": {}}'):
        try:
            minimax_real.parse_import(raw)
        except ValueError as exc:
            assert "MiniMax" in str(exc)
        else:  # pragma: no cover
            raise AssertionError(f"accepted {raw}")


def test_no_reverse_engineered_signing_and_balance_is_real():
    """不逆向签名；余额走官方 membership 接口（M23 起已声明 BALANCE_READ）。"""
    for name in ("_SIGNATURE_SALT", "_signed", "_encode_uri_component"):
        assert not hasattr(minimax_real, name), name
    assert minimax_real.supports_balance() is True


def test_balance_reads_membership_credits():
    """`balance()` 打 get_membership_info，读 op_credit_summary.total_remaining_amount。"""
    import json

    import httpx

    from app.adapters.livebase import BalanceRead

    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["auth"] = request.headers.get("authorization")
        payload = {
            "base_resp": {"status_code": 0},
            "op_credit_summary": {
                "total_remaining_amount": "1234.56",
                "free_remaining_amount": "1000.00",
                "purchased_remaining_amount": "234.56",
            },
            "plan_name": "Pro",
        }
        return httpx.Response(200, json=payload)

    transport = httpx.MockTransport(handler)
    auth = {"access_token": "tok-1", "uid": "u-1", "access_expires_at": now_ts() + 600}
    result = minimax_real.balance("minimax_cn", auth, transport)

    assert isinstance(result, BalanceRead)
    assert result.outcome == "SUCCESS"
    assert result.unit == "minimax_points"
    assert str(result.remaining) == "1234.56"
    # 不编造总量
    assert result.total is None
    assert result.completeness == "EXACT"
    assert seen["path"] == "/matrix/api/v1/commerce/get_membership_info"
    assert seen["auth"] == "Bearer tok-1"


def test_balance_reports_auth_and_upstream_failures_without_fake_numbers():
    import httpx

    auth = {"access_token": "tok-1", "uid": "u-1"}

    rejected = minimax_real.balance(
        "minimax_cn", auth, httpx.MockTransport(lambda r: httpx.Response(401))
    )
    assert rejected.outcome == "AUTH_REQUIRED"
    assert rejected.remaining is None

    down = minimax_real.balance(
        "minimax_cn", auth, httpx.MockTransport(lambda r: httpx.Response(502))
    )
    assert down.outcome == "RETRY_WAIT"
    assert down.remaining is None

    # base_resp 非 0（业务失败）同样不能当成功
    bad_business = minimax_real.balance(
        "minimax_cn",
        auth,
        httpx.MockTransport(
            lambda r: httpx.Response(200, json={"base_resp": {"status_code": 1001}})
        ),
    )
    assert bad_business.outcome == "RETRY_WAIT"
    assert bad_business.remaining is None

    missing_token = minimax_real.balance("minimax_cn", {"uid": "u-1"})
    assert missing_token.outcome == "AUTH_REQUIRED"
