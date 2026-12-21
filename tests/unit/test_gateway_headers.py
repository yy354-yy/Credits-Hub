"""回归：账号标签带中文时，网关响应头不能让整个请求变成 500。

现场（2026-12-18）：workbuddy 那条账号 label 是 ``YY-微信号``，网关把 label 直接塞进
``X-Hub-Account`` 响应头，Starlette 用 latin-1 编码头值 → ``UnicodeEncodeError`` →
请求被错误中间件兜成 500「服务内部错误」，纯文本请求一样挂。
"""
from __future__ import annotations

import pytest
from fastapi.responses import JSONResponse

from app.api.gateway import _header_value


def test_header_value_percent_encodes_non_latin1():
    encoded = _header_value("YY-微信号")
    assert encoded == "YY-%E5%BE%AE%E4%BF%A1%E5%8F%B7"
    # 编码结果必须能塞进 HTTP 头（latin-1 是 Starlette 的硬限制）
    encoded.encode("latin-1")
    assert _header_value("yy") == "yy"
    assert _header_value(None) == ""


def test_header_value_truncates_before_quoting():
    long_label = "号" * 80
    encoded = _header_value(long_label)
    # 只在字符上截断，不会把 %XX 转义截成半截
    assert "%" not in encoded.replace("%E5%8F%B7", "")


def test_json_response_with_chinese_label_header_is_constructible():
    JSONResponse({"ok": True}, headers={"X-Hub-Account": _header_value("YY-微信号")})
    with pytest.raises(UnicodeEncodeError):
        # 旧写法（原样塞 label）会在这里炸，这正是线上 500 的根因
        JSONResponse({"ok": True}, headers={"X-Hub-Account": "YY-微信号"})
