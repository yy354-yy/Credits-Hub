"""芝麻通道传输层：生产走 curl_cffi（Chrome TLS/JA3 + HTTP/2 指纹），缺库或
显式 ``HUB_ZHIMA_HTTP=httpx`` 时回退 httpx（本地单测 / CI 使用）。

curl_cffi 的 Chrome impersonate 会原样复刻 Chrome 的 ClientHello（JA3/JA4）
和 HTTP/2 SETTINGS 帧，配合 zhima_lane 的官网同款请求头，协议层与真实浏览器
基本一致。本模块把它的接口包装成 httpx 风格：调用方（zhima_lane）现有的
``except httpx.HTTPError``、连接重试、流式消费逻辑完全不用改 —— curl_cffi
的网络错误会被翻译成对应的 httpx 异常抛出。
"""
from __future__ import annotations

import json as _json
import os
from typing import Any

import httpx

try:  # pragma: no cover - 依赖环境
    from curl_cffi.requests import AsyncSession as _CffiAsyncSession
    from curl_cffi.requests import Session as _CffiSession

    _INSTALLED = True
except Exception:  # noqa: BLE001 - 没装 curl_cffi 时自动回退 httpx
    _INSTALLED = False

# 显式 HUB_ZHIMA_HTTP=httpx 强制 httpx 路径（测试确定性）。
CURL = _INSTALLED and os.environ.get("HUB_ZHIMA_HTTP", "curl") != "httpx"

DEFAULT_IMPERSONATE = "chrome131"


def _translate(exc: Exception) -> httpx.TransportError:
    """curl_cffi 异常 → httpx 传输异常，保证 lane 里的 except 家族继续生效。"""
    text = str(exc).lower()
    if "timed out" in text or "timeout" in text:
        return httpx.ReadTimeout(str(exc))
    return httpx.ConnectError(str(exc))


class CffiResponse:
    """curl_cffi 响应的 httpx 风格适配（只暴露 zhima_lane 用到的属性）。"""

    def __init__(self, raw: Any) -> None:
        self._raw = raw
        self.status_code = int(raw.status_code)
        # curl_cffi 的 Headers 本身大小写不敏感，.get 可直接用。
        self.headers = raw.headers
        version = str(getattr(raw, "http_version", "") or "")
        self.http_version = "HTTP/2" if version.strip() in ("2", "HTTP/2", "h2") else (version or "HTTP/1.1")

    @property
    def text(self) -> str:
        return self._raw.text

    @property
    def content(self) -> bytes:
        return self._raw.content

    def json(self) -> Any:
        return _json.loads(self._raw.text)

    def read(self) -> bytes:
        return self.content

    def iter_lines(self):
        return iter(self._raw.iter_lines())

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"上游返回 HTTP {self.status_code}", request=None, response=None
            )

    def close(self) -> None:
        try:
            self._raw.close()
        except Exception:  # noqa: BLE001
            pass


class CffiClient:
    """curl_cffi Session 的 httpx 风格壳；独立连接，不跨线程共享。"""

    def __init__(
        self,
        timeout: float = 120.0,
        proxy: str | None = None,
        impersonate: str = DEFAULT_IMPERSONATE,
    ) -> None:
        self._timeout = timeout
        kwargs: dict[str, Any] = {
            "impersonate": impersonate,
            # 请求头由 zhima_lane 全量提供（官网同款），不让 curl 再加一份。
            "default_headers": False,
            "timeout": timeout,
        }
        if proxy:
            kwargs["proxy"] = proxy
        self._session = _CffiSession(**kwargs)

    def _adapt(self, fn, *args, **kwargs) -> CffiResponse:
        try:
            return CffiResponse(fn(*args, **kwargs))
        except httpx.HTTPError:
            raise
        except Exception as exc:  # noqa: BLE001 - curl 错误翻译成 httpx 家族
            raise _translate(exc) from exc

    def get(self, url, params=None, headers=None, timeout=None):
        return self._adapt(
            self._session.get,
            url,
            params=params,
            headers=headers,
            timeout=timeout or self._timeout,
        )

    def post(
        self,
        url,
        json=None,
        data=None,
        files=None,
        params=None,
        headers=None,
        timeout=None,
        stream: bool = False,
    ):
        return self._adapt(
            self._session.post,
            url,
            json=json,
            data=data,
            files=files,
            params=params,
            headers=headers,
            timeout=timeout or self._timeout,
            stream=stream,
        )

    def request(self, method, url, params=None, json=None, headers=None, timeout=None):
        return self._adapt(
            self._session.request,
            method.upper(),
            url,
            params=params,
            json=json,
            headers=headers,
            timeout=timeout or self._timeout,
        )

    # 流式接口（同步 chat）：模拟 httpx 的 build_request + send(stream=True)。
    def build_request(self, method, url, json=None, headers=None):
        return {"method": method, "url": url, "json": json, "headers": headers}

    def send(self, request, stream: bool = False):
        return self.post(
            request["url"],
            json=request.get("json"),
            headers=request.get("headers"),
            stream=stream,
        )

    def close(self) -> None:
        try:
            self._session.close()
        except Exception:  # noqa: BLE001
            pass

    def __enter__(self) -> "CffiClient":
        return self

    def __exit__(self, *exc_info) -> bool:
        self.close()
        return False


class AsyncCffiClient:
    """异步最小壳：目前只有 arefresh（非流式 POST）在用，逐请求新会话。"""

    def __init__(
        self,
        timeout: float = 120.0,
        proxy: str | None = None,
        impersonate: str = DEFAULT_IMPERSONATE,
    ) -> None:
        self._timeout = timeout
        self._proxy = proxy
        self._impersonate = impersonate

    async def post(self, url, json=None, headers=None, timeout=None):
        timeout = timeout or self._timeout
        try:
            async with _CffiAsyncSession(
                impersonate=self._impersonate,
                proxy=self._proxy,
                default_headers=False,
                timeout=timeout,
            ) as session:
                # 非流式：响应体在上下文退出前已缓冲完整。
                raw = await session.post(url, json=json, headers=headers, timeout=timeout)
        except httpx.HTTPError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _translate(exc) from exc
        return CffiResponse(raw)

    async def aclose(self) -> None:
        return None


def cookie_pairs(response: Any) -> dict[str, str]:
    """从 httpx / curl_cffi 响应里取 Set-Cookie 键值对（best-effort）。"""
    raw = getattr(response, "_raw", response)
    jar = getattr(raw, "cookies", None)
    pairs: dict[str, str] = {}
    if jar is None:
        return pairs
    try:
        for key, value in dict(jar).items():
            pairs[str(key)] = str(value)
        if pairs:
            return pairs
    except Exception:  # noqa: BLE001
        pass
    try:
        for cookie in getattr(jar, "jar", []):
            pairs[str(cookie.name)] = str(cookie.value)
    except Exception:  # noqa: BLE001
        pass
    return pairs
