"""讯飞星火（xfyun）与商汤日日新（sensenova）：只声明真做得到的能力。

端点证据（2026-12-18 无凭据实测，401 而非 404 = 路由存在）：

* ``spark-api-open.xf-yun.com/v1/models``、``/v1/user/balance``
  → ``401 HMAC signature cannot be verified: apikey not found``
* ``api.sensenova.cn/v1/llm/models``、``/v1/llm/chat-completions``
  → ``401 {"error":{"code":16,"message":"Forbidden"}}``

因此：讯飞有口令校验 + 余额（字段未验证 → PARTIAL，认不出就 NEEDS_HUMAN）；
商汤只有口令校验，余额/签到一律抛可读错误。
"""
from __future__ import annotations

import base64
import json

import httpx
import pytest

from app.adapters import sensenova_real, xfyun_real


# --------------------------------------------------------------------------- #
# 讯飞
# --------------------------------------------------------------------------- #
def test_xfyun_import_accepts_plain_password_and_json():
    plain = xfyun_real.parse_import("  my-api-password  ")
    assert plain["access_token"] == "my-api-password"
    assert plain["uid"].startswith("xfyun-")
    assert plain["kind"] == "API_KEY"
    # 同一口令 → 同一 uid（重复导入不会变成两个账号）
    assert xfyun_real.parse_import("my-api-password")["uid"] == plain["uid"]

    wrapped = xfyun_real.parse_import(json.dumps({"api_password": "pw-2", "uid": "u-9"}))
    assert wrapped["access_token"] == "pw-2"
    assert wrapped["uid"] == "u-9"

    with pytest.raises(ValueError):
        xfyun_real.parse_import("   ")
    with pytest.raises(ValueError):
        xfyun_real.parse_import('{"nope": 1}')


def test_xfyun_import_builds_apipassword_from_apikey_and_secret():
    """控制台常常只露 APIKey / APISecret（WebSocket 那套），要能自己拼成 APIPassword。"""
    built = xfyun_real.parse_import(
        json.dumps({"api_key": "k-1", "api_secret": "s-1", "app_id": "app-1"})
    )
    assert built["access_token"] == "k-1:s-1"
    assert built["app_id"] == "app-1"
    assert built["uid"].startswith("xfyun-")

    # 大小写与官方拼法都给
    upper = xfyun_real.parse_import(json.dumps({"APIKey": "K", "APISecret": "S"}))
    assert upper["access_token"] == "K:S"

    # 直接给的整串口令原样使用（不再二次拼接）
    direct = xfyun_real.parse_import(json.dumps({"api_password": "already:joined"}))
    assert direct["access_token"] == "already:joined"
    inline = xfyun_real.parse_import("k-inline:s-inline")
    assert inline["access_token"] == "k-inline:s-inline"

    # 只有 APIKey 也收（有些人控制台直接给 APIPassword，长度不规则）
    only_key = xfyun_real.parse_import(json.dumps({"api_key": "lonely"}))
    assert only_key["access_token"] == "lonely"


def test_xfyun_probe_uses_models_endpoint():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.url.host}{request.url.path}")
        return httpx.Response(200, json={"data": [{"id": "generalv3.5"}, {"id": "lite"}]})

    result = xfyun_real.probe(
        "xfyun", {"access_token": "pw"}, httpx.MockTransport(handler)
    )
    assert result.outcome == "SUCCESS"
    assert result.active is True
    assert "2" in (result.safe_reason or "")
    assert seen == ["spark-api-open.xf-yun.com/v1/models"]


def test_xfyun_probe_maps_failures():
    rejected = xfyun_real.probe(
        "xfyun", {"access_token": "pw"}, httpx.MockTransport(lambda r: httpx.Response(401))
    )
    assert rejected.outcome == "AUTH_REQUIRED"
    assert "口令" in (rejected.safe_reason or "")

    broken = xfyun_real.probe(
        "xfyun", {"access_token": "pw"}, httpx.MockTransport(lambda r: httpx.Response(503))
    )
    assert broken.outcome == "RETRY_WAIT"

    missing = xfyun_real.probe("xfyun", {}, None)
    assert missing.outcome == "AUTH_REQUIRED"


def test_xfyun_balance_parses_known_field_and_flags_unknown():
    parsed = xfyun_real.balance(
        "xfyun",
        {"access_token": "pw"},
        httpx.MockTransport(
            lambda r: httpx.Response(200, json={"data": {"remaining": "1234.5"}})
        ),
    )
    assert parsed.outcome == "SUCCESS"
    assert str(parsed.remaining) == "1234.5"
    assert parsed.unit == xfyun_real.BALANCE_UNIT
    assert parsed.completeness == "PARTIAL"  # 字段未经真实账号验证

    unknown = xfyun_real.balance(
        "xfyun",
        {"access_token": "pw"},
        httpx.MockTransport(lambda r: httpx.Response(200, json={"data": {"weird": "x"}})),
    )
    assert unknown.outcome == "NEEDS_HUMAN"
    assert unknown.remaining is None  # 不编数字

    rejected = xfyun_real.balance(
        "xfyun", {"access_token": "pw"}, httpx.MockTransport(lambda r: httpx.Response(401))
    )
    assert rejected.outcome == "AUTH_REQUIRED"


def test_xfyun_has_no_checkin():
    with pytest.raises(Exception) as excinfo:
        xfyun_real.claim("xfyun", {"access_token": "pw"})
    assert "签到" in str(excinfo.value)
    assert xfyun_real.supports_balance() is True


# --------------------------------------------------------------------------- #
# 商汤
# --------------------------------------------------------------------------- #
def test_sensenova_import_supports_aksk_and_api_key():
    aksk = sensenova_real.parse_import(json.dumps({"ak": "ak1", "sk": "sk1"}))
    assert aksk["kind"] == "AK_SK"
    assert aksk["access_token"] == ""
    assert aksk["uid"].startswith("sensenova-")

    inline = sensenova_real.parse_import("ak-inline:sk-inline")
    assert inline["ak"] == "ak-inline"
    assert inline["sk"] == "sk-inline"

    with_key = sensenova_real.parse_import(json.dumps({"api_key": "key-1"}))
    assert with_key["kind"] == "API_KEY"
    assert with_key["access_token"] == "key-1"

    with pytest.raises(ValueError):
        sensenova_real.parse_import('{"ak": "only"}')
    with pytest.raises(ValueError):
        sensenova_real.parse_import("")


def test_sensenova_jwt_is_hs256_with_iss_and_exp():
    token = sensenova_real._jwt("ak-1", "sk-1", 1700000000)
    head, body, signature = token.split(".")
    assert head and signature
    padded = body + "=" * (-len(body) % 4)
    claims = json.loads(base64.urlsafe_b64decode(padded))
    assert claims["iss"] == "ak-1"
    assert claims["exp"] == 1700000000 + sensenova_real.JWT_TTL_SECONDS
    assert base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))


def test_sensenova_probe_sends_bearer_and_maps_failures():
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((f"{request.url.host}{request.url.path}", request.headers["authorization"][:7]))
        return httpx.Response(200, json={"data": [{"id": "SenseChat-5"}]})

    result = sensenova_real.probe(
        "sensenova",
        {"ak": "ak-1", "sk": "sk-1", "access_token": ""},
        httpx.MockTransport(handler),
    )
    assert result.outcome == "SUCCESS"
    assert seen[0] == ("api.sensenova.cn/v1/llm/models", "Bearer ")

    rejected = sensenova_real.probe(
        "sensenova",
        {"access_token": "key-1"},
        httpx.MockTransport(lambda r: httpx.Response(401, json={"error": {"code": 16}})),
    )
    assert rejected.outcome == "AUTH_REQUIRED"

    missing = sensenova_real.probe("sensenova", {}, None)
    assert missing.outcome == "AUTH_REQUIRED"


def test_sensenova_declares_no_balance_or_checkin():
    assert sensenova_real.supports_balance() is False
    with pytest.raises(Exception) as balance_error:
        sensenova_real.balance("sensenova", {"api_key": "k"})
    assert "余额" in str(balance_error.value)
    with pytest.raises(Exception) as claim_error:
        sensenova_real.claim("sensenova", {"api_key": "k"})
    assert "签到" in str(claim_error.value)
