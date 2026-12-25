"""芝麻伪装层单元测试：每账号指纹、Cookie 注入、聊天节流门。"""
from __future__ import annotations

import asyncio

import httpx
import pytest

from app.services import zhima_http, zhima_lane


def test_fingerprint_stable_and_consistent():
    a = zhima_lane._fingerprint("acct-1")
    assert zhima_lane._fingerprint("acct-1") is a  # 同账号永远同指纹
    assert a["ua"].startswith("Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
    # UA 版本必须与 sec-ch-ua 的大版本一致（WAF 会做一致性检查）。
    ua_version = a["ua"].split("Chrome/")[1].split(".")[0]
    assert f'v="{ua_version}"' in a["sec_ch_ua"]
    # 指纹散开：不同账号能拿到不同套。
    picked = {zhima_lane._fingerprint(f"acct-{i}")["impersonate"] for i in range(12)}
    assert len(picked) >= 2


def test_default_headers_match_official_client():
    headers = zhima_lane._headers()
    assert headers["Accept"] == "application/json, text/plain, */*"
    assert headers["appcode"] == zhima_lane.APPCODE
    assert headers["Origin"] == "https://zhima.taiji.com.cn"
    assert "zhima-gateway" not in headers["User-Agent"]
    assert "gzip" in headers["Accept-Encoding"]


def test_cookie_injection(monkeypatch):
    monkeypatch.setattr(
        zhima_lane, "_COOKIES", {"acw_tc": "abc123", "token": "x"}, raising=False
    )
    headers = zhima_lane._headers()
    assert "acw_tc=abc123" in headers["Cookie"]
    assert "token=x" in headers["Cookie"]


def test_waf_detection():
    assert zhima_lane._waf_hit("<html><script>acw_sc__v2='x'</script></html>")
    assert zhima_lane._waf_hit('<html>please solve captcha</html>')
    assert not zhima_lane._waf_hit('{"code":200,"status":"success"}')


def test_chat_gate_enforces_min_gap(monkeypatch):
    monkeypatch.setattr(zhima_lane, "CHAT_MIN_GAP_SECONDS", 0.05)
    zhima_lane._CHAT_LAST.clear()
    zhima_lane._chat_gate_sync("tok")  # 第一次直接放行
    start = __import__("time").monotonic()
    zhima_lane._chat_gate_sync("tok")  # 第二次必须等够最小间隔
    elapsed = __import__("time").monotonic() - start
    assert elapsed >= 0.04


def test_sync_client_httpx_under_test_env():
    # conftest 设 HUB_ZHIMA_HTTP=httpx：测试态必须走 httpx（MockTransport 语义）。
    assert zhima_http.CURL is False
    client = zhima_lane._client(5.0)
    assert isinstance(client, httpx.Client)
    client.close()


def test_cffi_client_available_in_prod_mode(monkeypatch):
    # 生产模式（去掉测试环境开关）：装了 curl_cffi 就该启用 Chrome 指纹客户端。
    monkeypatch.setenv("HUB_ZHIMA_HTTP", "curl")
    if not zhima_http._INSTALLED:
        pytest.skip("curl_cffi 未安装")
    with monkeypatch.context() as ctx:
        ctx.setattr(zhima_http, "CURL", True)
        client = zhima_lane._client(5.0, key="acct-9")
        assert isinstance(client, zhima_http.CffiClient)
        client.close()


def test_warmup_disabled_in_tests(monkeypatch):
    assert not zhima_lane._warm_enabled()
