"""MiniMax 国际版（minimax_intl）：与国内版隔离的最小可信实现。

只验证真做得到的三件事：
* 登录态导入（凭据标 GLOBAL，不跨域）；
* 签到状态读取走 ``agent.minimax.io``，时区参数是 ``timezone_id``；
* 领取/余额明确「未接入」，不假装成功。

主机约定（2026-12-18 实测）：授权 ``account.minimax.io``，业务 ``agent.minimax.io``；
业务 API 只有 ``/minimax-cloud/api/v1/*`` 一族，``/matrix/api/v1/*`` 在 ``.io`` 上只是
把请求 307 甩到 ``.com`` 的遗留代理（``.com`` 不认 ``.io`` 的 token → 401）。
"""
from __future__ import annotations

import json

import httpx
import pytest

from app.adapters import minimax_intl


def _auth(**overrides) -> dict:
    base = {"access_token": "mmoat_intl", "uid": "intl-user-1"}
    base.update(overrides)
    return base


def test_probe_uses_intl_host_and_timezone_id():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.url.host}{request.url.path}?{request.url.query}")
        payload = {
            "base_resp": {"status_code": 0},
            "data": {"days": [{"is_today": True, "status": 3, "day_no": 4, "points": 100}]},
        }
        return httpx.Response(200, json=payload)

    result = minimax_intl.probe(
        "minimax_intl", _auth(), httpx.MockTransport(handler), now=1
    )

    assert result.outcome == "SUCCESS"
    assert result.claimed_today is True
    assert seen and seen[0].startswith("agent.minimax.io/minimax-cloud/api/v1/signin/status?")
    assert "timezone_id=Asia%2FShanghai" in seen[0] or "timezone_id=Asia/Shanghai" in seen[0]


def test_probe_honours_account_timezone():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.query.decode())
        return httpx.Response(200, json={"base_resp": {"status_code": 0}, "data": {}})

    result = minimax_intl.probe(
        "minimax_intl",
        _auth(timezone_name="America/New_York"),
        httpx.MockTransport(handler),
        now=1,
    )
    assert result.claimed_today is None
    assert result.eligibility == "UNKNOWN"
    assert "timezone_id=America/New_York" in seen[0]


def test_probe_auth_and_upstream_failures_are_explicit():
    rejected = minimax_intl.probe(
        "minimax_intl", _auth(), httpx.MockTransport(lambda r: httpx.Response(401)), now=1
    )
    assert rejected.outcome == "AUTH_REQUIRED"

    broken = minimax_intl.probe(
        "minimax_intl", _auth(), httpx.MockTransport(lambda r: httpx.Response(500)), now=1
    )
    assert broken.outcome == "NEEDS_HUMAN"

    business = minimax_intl.probe(
        "minimax_intl",
        _auth(),
        httpx.MockTransport(
            lambda r: httpx.Response(200, json={"base_resp": {"status_code": 700}})
        ),
        now=1,
    )
    assert business.outcome == "NEEDS_HUMAN"

    missing = minimax_intl.probe("minimax_intl", {"uid": "x"}, None, now=1)
    assert missing.outcome == "AUTH_REQUIRED"


def test_claim_and_balance_stay_unadvertised():
    """未实测的写接口和能力一律不开，而且失败原因是可读的中文。"""
    with pytest.raises(Exception) as claim_error:
        minimax_intl.claim("minimax_intl", _auth())
    assert "领取" in str(claim_error.value)

    assert minimax_intl.supports_balance() is False
    with pytest.raises(Exception) as balance_error:
        minimax_intl.balance("minimax_intl", _auth())
    assert "余额" in str(balance_error.value)

    assert minimax_intl.supports_device_login() is True


def test_device_login_is_browser_based_on_intl_host():
    """国际版登录是「打开网页输入 code」，不是让用户导 JSON。"""
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = f"{request.url.scheme}://{request.url.host}{request.url.path}"
        seen["form"] = request.read().decode()
        return httpx.Response(
            200,
            json={
                "device_code": "dev-intl",
                "user_code": "ABCD-EFGH",
                "verification_uri": "https://account.minimax.io/oauth-authorize",
                "verification_uri_complete": (
                    "https://account.minimax.io/oauth-authorize?user_code=ABCD-EFGH"
                ),
                "expires_in": 300,
                "interval": 3,
            },
        )

    started = minimax_intl.start_device_login(httpx.MockTransport(handler))

    assert seen["url"] == "https://account.minimax.io/oauth2/device/code"
    assert "code_challenge_method=S256" in seen["form"]
    assert started["user_code"] == "ABCD-EFGH"
    assert started["auth_url"].startswith("https://account.minimax.io/oauth-authorize")
    # 会话里只留 device_code + verifier，绝不含 token
    assert "access_token" not in started


def test_fetch_identity_reads_uid_from_credit_details():
    """国际版没有 user/profile，账号标识从 credit/details 里取。"""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.url.host}{request.url.path}")
        return httpx.Response(
            200,
            json={
                "base_resp": {"status_code": 0},
                "data": {"user_id": "intl-uid-7", "credit_list": []},
            },
        )

    profile = minimax_intl.fetch_identity("mmoat_intl", httpx.MockTransport(handler))
    assert profile["uid"] == "intl-uid-7"
    assert seen == ["agent.minimax.io/minimax-cloud/api/v1/credit/details"]


def test_fetch_identity_picks_up_friendly_name():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "base_resp": {"status_code": 0},
                "data": {"user_id": "intl-uid-8", "user_name": "国际版用户"},
            },
        )
    )
    profile = minimax_intl.fetch_identity("mmoat_intl", transport)
    assert profile == {"uid": "intl-uid-8", "nickname": "国际版用户", "email": None}


def test_fetch_profile_falls_back_to_matrix_route():
    """credit/details 拿不到标识时，退回 matrix 路由继续试。"""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.url.host}{request.url.path}")
        if request.url.path == "/minimax-cloud/api/v1/credit/details":
            return httpx.Response(200, json={"base_resp": {"status_code": 0}, "data": {}})
        return httpx.Response(
            200,
            json={
                "base_resp": {"status_code": 0},
                "user_id": "intl-uid-9",
                "user_name": "Intl 用户",
            },
        )

    profile = minimax_intl.fetch_profile("mmoat_intl", httpx.MockTransport(handler))
    assert profile["uid"] == "intl-uid-9"
    assert seen[0] == "agent.minimax.io/minimax-cloud/api/v1/credit/details"
    assert seen[1] == "agent.minimax.io/matrix/api/v1/user/profile"


def test_import_keeps_regions_separate():
    document = {
        "records": {
            "k1": {
                "accessToken": "mmoat_intl_token",
                "expiresAtMs": 1893456000000,
                "userId": "intl-user-9",
            }
        }
    }
    record = minimax_intl.parse_import(json.dumps(document))
    assert record["uid"] == "intl-user-9"
    assert record["region"] == "GLOBAL"
    assert record["kind"] == "IMPORT"

    with pytest.raises(ValueError):
        minimax_intl.parse_import("not-json")


def test_mask_never_leaks_the_token():
    view = minimax_intl.mask({"uid": "intl-user-123456", "nickname": "测试", "access_token": "secret"})
    assert "secret" not in json.dumps(view)
    assert view["nickname"] == "测试"
    assert view["uid"].startswith("in") and view["uid"].endswith("56")


def test_nested_profile_when_credit_list_contains_unrelated_ids():
    calls = []
    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/details"):
            data = {"credit_list": [{"user_id": "another"}]}
        else:
            data = {"user": {"userId": 12345, "nickname": "demo"}}
        return httpx.Response(200, json={"base_resp": {"status_code": 0}, "data": data})
    profile = minimax_intl.fetch_profile("test", httpx.MockTransport(handler))
    assert profile["uid"] == "12345"
    assert len(calls) == 2
