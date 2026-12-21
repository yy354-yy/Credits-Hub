"""多模态：网关不能悄悄丢图片，也不能把「模型不支持」当成网关故障。

背景（2026-12-18 业主实测）：芝麻的 deepseek-v4.1-flash 传图片报
「模型[deepseek-v4.1-flash]不支持图片输入」。查上游目录发现
``supportsVision: 0``，而 ``qwen4-35b-a3b`` 是 ``supportsVision: 1`` —— 说明
限制在模型能力上，不在网关。这里把三件事钉死：

1. OpenAI 请求体（``/v1/chat/completions``）原样透传 messages，图片不丢；
2. Anthropic 请求体（``/v1/messages``）把 image block 转成 image_url，不再静默丢弃；
3. MiniMax 通道（Anthropic 线）把 image_url 转成 image block；
4. 「不支持图片」转成 400 + 指路，而不是含混的上游故障。
"""
from __future__ import annotations

import base64

from app.api.gateway import _anthropic_to_openai
from app.services import gateway, zhima_lane

PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=="
DATA_URL = "data:image/png;base64," + PNG_B64


def test_anthropic_image_block_becomes_image_url():
    body = {
        "model": "zhima/qwen4-35b-a3b",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "这是什么颜色"},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG_B64}},
                ],
            }
        ],
    }
    out = _anthropic_to_openai(body)
    content = out["messages"][0]["content"]
    assert isinstance(content, list), "有图片时必须保留 block 结构"
    assert content[0] == {"type": "text", "text": "这是什么颜色"}
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"] == DATA_URL


def test_anthropic_text_only_still_plain_string():
    body = {
        "model": "zhima/deepseek-v4.1-flash",
        "messages": [{"role": "user", "content": [{"type": "text", "text": "只回复收到"}]}],
    }
    out = _anthropic_to_openai(body)
    assert out["messages"][0]["content"] == "只回复收到"


def test_anthropic_url_image_source_kept():
    body = {
        "model": "mm/MiniMax-M3",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "url", "url": "https://example.com/a.png"}},
                ],
            }
        ],
    }
    out = _anthropic_to_openai(body)
    assert out["messages"][0]["content"][0]["image_url"]["url"] == "https://example.com/a.png"


def test_minimax_lane_maps_image_url_to_anthropic_block():
    payload = gateway._mm_payload(
        {
            "model": "MiniMax-M3.1-Flash",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "看图"},
                        {"type": "image_url", "image_url": {"url": DATA_URL}},
                    ],
                }
            ],
        }
    )
    content = payload["messages"][0]["content"]
    assert isinstance(content, list)
    assert content[1]["type"] == "image"
    assert content[1]["source"]["type"] == "base64"
    assert content[1]["source"]["media_type"] == "image/png"
    assert base64.b64decode(content[1]["source"]["data"])[:4] == b"\x89PNG"


def test_minimax_lane_keeps_plain_text_as_string():
    payload = gateway._mm_payload(
        {"model": "MiniMax-M3.1-Flash", "messages": [{"role": "user", "content": "你好"}]}
    )
    assert payload["messages"][0]["content"] == "你好"


def test_zhima_model_whitelist_matches_upstream_catalog():
    models = gateway.LANE_MODELS["zhima"]
    assert "qwen4-35b-a3b" in models  # 实测 supportsVision=1
    assert "qwen3.6-27b" not in models  # 上游已下架，会回「模型不存在」
    assert zhima_lane.VISION_MODELS == ("qwen4-35b-a3b",)


def test_zhima_vision_rejection_becomes_actionable_400():
    hint = zhima_lane._vision_hint(
        "模型[deepseek-v4.1-flash]不支持图片输入", "zhima/deepseek-v4.1-flash"
    )
    assert hint is not None
    assert hint.status == 400
    assert "supportsVision=0" in hint.message
    assert "qwen4-35b-a3b" in hint.message
    # 模型本身是多模态的，提示里要指到能用的通道，别把责任推给模型
    assert "wb/deepseek-v4.1-flash" in hint.message
    # 其他错误不套这层解释
    assert zhima_lane._vision_hint("模型[qwen3.6-27b]不存在", "qwen3.6-27b") is None


def test_zhima_prepare_resolves_display_name_to_upstream_id(monkeypatch):
    mapping = {
        "deepseek-v4.1-flash": "TJa1251d02037a41c2995e5076bdb044",
        "qwen4-35b-a3b": "TJfc056680ad6a4c498c601d0937bc50",
        # 目录里 id 也映射到自身，直接传内部 id 的调用照旧能用
        "TJa1251d02037a41c2995e5076bdb044": "TJa1251d02037a41c2995e5076bdb044",
        "TJfc056680ad6a4c498c601d0937bc50": "TJfc056680ad6a4c498c601d0937bc50",
    }
    monkeypatch.setattr(zhima_lane, "model_alias", lambda token: dict(mapping))
    call = zhima_lane._prepare({"model": "qwen4-35b-a3b"}, "t")
    assert call["model"] == "TJfc056680ad6a4c498c601d0937bc50"
    # 已经是内部 id 就照旧
    assert zhima_lane._prepare({"model": "TJfc056680ad6a4c498c601d0937bc50"}, "t")["model"] == (
        "TJfc056680ad6a4c498c601d0937bc50"
    )


def test_zhima_prepare_rejects_unknown_model_with_the_real_list(monkeypatch):
    monkeypatch.setattr(
        zhima_lane,
        "model_alias",
        lambda token: {
            "deepseek-v4.1-flash": "TJa1",
            "qwen4-35b-a3b": "TJfc",
            "TJa1": "TJa1",
        },
    )
    try:
        zhima_lane._prepare({"model": "qwen3.6-27b"}, "t")
        raise AssertionError("不存在的模型应该直接报给调用方")
    except zhima_lane.ZhimaError as exc:
        assert exc.status == 400
        assert "qwen3.6-27b" in exc.message
        assert "qwen4-35b-a3b" in exc.message
        assert "deepseek-v4.1-flash" in exc.message


def test_zhima_prepare_reports_missing_catalog(monkeypatch):
    monkeypatch.setattr(zhima_lane, "model_alias", lambda token: {})
    try:
        zhima_lane._prepare({"model": "deepseek-v4.1-flash"}, "t")
        raise AssertionError("拿不到目录时不该猜")
    except zhima_lane.ZhimaError as exc:
        assert exc.status == 502
        assert "模型清单" in exc.message
