"""HUB_ZHIMA_PROXY：芝麻出口代理接线测试。"""
from __future__ import annotations

import asyncio

import httpx

from app.services import zhima_lane


def test_proxy_off_by_default(monkeypatch):
    monkeypatch.delenv("HUB_ZHIMA_PROXY", raising=False)
    assert zhima_lane._proxy() is None
    shared = httpx.AsyncClient()
    # 未配置代理：共享连接池原样返回，行为与以前一致。
    assert zhima_lane._entry_client(shared) is shared


def test_sync_client_wires_proxy(monkeypatch):
    from app.services import zhima_lane

    captured: dict = {}
    real_client = httpx.Client

    def fake_client(**kwargs):
        captured.update(kwargs)
        return real_client(**kwargs)

    monkeypatch.setattr(zhima_lane.httpx, "Client", fake_client)

    monkeypatch.setenv("HUB_ZHIMA_PROXY", "http://127.0.0.1:7890")
    with zhima_lane._client(30.0) as c:
        assert captured.get("proxy") == "http://127.0.0.1:7890"

    # 测试注入 transport 时不叠加 proxy（保持 MockTransport 语义）。
    captured.clear()
    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    with zhima_lane._client(30.0, transport=transport) as c:
        assert "proxy" not in captured


def test_entry_client_uses_dedicated_pool_under_proxy(monkeypatch):
    monkeypatch.setenv("HUB_ZHIMA_PROXY", "http://127.0.0.1:7890")
    zhima_lane._PROXY_ACLIENT = None
    try:
        shared = httpx.AsyncClient()
        got = zhima_lane._entry_client(shared)
        assert got is not shared
        again = zhima_lane._entry_client(shared)
        assert again is got  # 复用同一个代理客户端
    finally:
        pending = zhima_lane._PROXY_ACLIENT
        zhima_lane._PROXY_ACLIENT = None
        if pending is not None and not pending.is_closed:
            asyncio.run(pending.aclose())


def test_proxy_pool_rotation(monkeypatch):
    """多代理池：同步调用按次轮换出口；异步转发固定走主代理（池子第一个）。"""
    monkeypatch.setenv(
        "HUB_ZHIMA_PROXY",
        "http://10.0.0.1:8080, http://10.0.0.2:8080\nhttp://10.0.0.3:8080",
    )
    assert zhima_lane._proxy_pool() == [
        "http://10.0.0.1:8080",
        "http://10.0.0.2:8080",
        "http://10.0.0.3:8080",
    ]
    assert zhima_lane._proxy() == "http://10.0.0.1:8080"  # 主代理固定第一个

    zhima_lane._PROXY_CURSOR = 0
    picks = [zhima_lane._pick_proxy() for _ in range(6)]
    assert picks == [
        "http://10.0.0.1:8080",
        "http://10.0.0.2:8080",
        "http://10.0.0.3:8080",
        "http://10.0.0.1:8080",
        "http://10.0.0.2:8080",
        "http://10.0.0.3:8080",
    ]

    monkeypatch.setenv("HUB_ZHIMA_PROXY", "  ")  # 空配置回退：直连
    assert zhima_lane._pick_proxy() is None
    assert zhima_lane._proxy() is None
