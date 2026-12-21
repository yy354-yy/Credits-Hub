"""芝麻视觉通道（/ai-api 会话式接口）的单测。"""
import base64
import json

import pytest

from app.services import zhima_lane as lane


def _png() -> bytes:
    # 1x1 透明 PNG，够用来验证编解码与 mime 识别
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=="
    )


def _data_uri(blob: bytes, mime: str = "image/png") -> str:
    return f"data:{mime};base64," + base64.b64encode(blob).decode()


class TestCollectImages:
    def test_text_only_has_no_images(self):
        prompt, images = lane.collect_images([{"role": "user", "content": "你好"}])
        assert prompt == "user：你好"
        assert images == []

    def test_openai_image_url_data_uri(self):
        prompt, images = lane.collect_images(
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "这是什么颜色"},
                        {"type": "image_url", "image_url": {"url": _data_uri(_png())}},
                    ],
                }
            ]
        )
        assert prompt == "user：这是什么颜色"
        assert len(images) == 1
        name, mime, blob = images[0]
        assert name == "image-1.png"
        assert mime == "image/png"
        assert blob.startswith(b"\x89PNG")

    def test_anthropic_style_image_block(self):
        _, images = lane.collect_images(
            [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/jpeg",
                                "data": base64.b64encode(_png()).decode(),
                            },
                        }
                    ],
                }
            ]
        )
        assert len(images) == 1
        assert images[0][1] == "image/jpeg"
        assert images[0][0].endswith(".jpg")

    def test_multiple_images_are_numbered(self):
        message = {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": _data_uri(_png())}},
                {"type": "image_url", "image_url": {"url": _data_uri(_png())}},
            ],
        }
        _, images = lane.collect_images([message])
        assert [item[0] for item in images] == ["image-1.png", "image-2.png"]

    def test_remote_url_is_downloaded(self, monkeypatch):
        monkeypatch.setattr(
            lane, "_fetch_remote_image", lambda url: ("image/webp", b"RIFFxxxxWEBP")
        )
        _, images = lane.collect_images(
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": "https://example.com/a.webp"}}
                    ],
                }
            ]
        )
        assert images[0][1] == "image/webp"
        assert images[0][0].endswith(".webp")


class TestNeedsAiApi:
    @pytest.mark.parametrize("model", ["deepseek-v4.1-flash", "zm/deepseek-v4.1-flash"])
    def test_non_vision_models_use_ai_api(self, model):
        assert lane.needs_ai_api(model) is True

    @pytest.mark.parametrize("model", ["qwen4-35b-a3b", "zm/qwen4-35b-a3b:a1"])
    def test_vision_models_stay_on_compat_layer(self, model):
        assert lane.needs_ai_api(model) is False


class TestAiPiece:
    def test_reads_agent_message_chunk(self):
        event = {
            "type": "update",
            "data": {"sessionUpdate": "agent_message_chunk", "content": {"text": "红色"}},
        }
        assert lane._ai_piece(event) == "红色"

    def test_skips_commentary_phase(self):
        # 工具调用前的旁白也是 agent_message_chunk，但不是答案
        event = {
            "type": "update",
            "data": {
                "sessionUpdate": "agent_message_chunk",
                "content": {"text": "我先看看这张图"},
                "_meta": {"_zhima/messagePhase": "commentary"},
            },
        }
        assert lane._ai_piece(event) == ""

    def test_keeps_final_answer_phase(self):
        event = {
            "type": "update",
            "data": {
                "sessionUpdate": "agent_message_chunk",
                "content": {"text": "红色"},
                "_meta": {"_zhima/messagePhase": "final_answer"},
            },
        }
        assert lane._ai_piece(event) == "红色"

    def test_ignores_other_updates(self):
        assert lane._ai_piece({"data": {"sessionUpdate": "tool_call"}}) == ""
        assert lane._ai_piece({"data": {"sessionUpdate": "agent_thought_chunk"}}) == ""
        assert lane._ai_piece({}) == ""


class TestVisionRouting:
    def test_chat_routes_images_to_ai_api(self, monkeypatch):
        seen = {}

        def fake_stream(model, token, prompt, images, usage_out=None):
            seen["model"] = model
            seen["prompt"] = prompt
            seen["images"] = images
            if usage_out is not None:
                usage_out["prompt_tokens"] = 120
                usage_out["completion_tokens"] = 7
            yield "绿色"

        monkeypatch.setattr(lane, "_ai_vision_stream", fake_stream)
        body = {
            "model": "deepseek-v4.1-flash",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "什么颜色"},
                        {"type": "image_url", "image_url": {"url": _data_uri(_png())}},
                    ],
                }
            ],
        }
        payload, usage = lane.chat("token", body)
        assert payload["choices"][0]["message"]["content"] == "绿色"
        assert seen["model"] == "deepseek-v4.1-flash"
        assert len(seen["images"]) == 1
        # 视觉通道的用量来自 /ai-api 的 context_usage，不是写死的 0
        assert usage["prompt_tokens"] == 120
        assert usage["completion_tokens"] == 7
        assert payload["usage"]["total_tokens"] == 127

    def test_chat_without_images_keeps_compat_layer(self, monkeypatch):
        def boom(*args, **kwargs):
            raise AssertionError("不该走 /ai-api")

        monkeypatch.setattr(lane, "_ai_vision_stream", boom)
        monkeypatch.setattr(lane, "_prepare", lambda body, token: dict(body))
        monkeypatch.setattr(
            lane,
            "_post_chat",
            lambda token, body: (_ for _ in ()).throw(lane.ZhimaError(502, "不该真的发请求")),
        )
        with pytest.raises(lane.ZhimaError):
            lane.chat("token", {"model": "deepseek-v4.1-flash", "messages": [{"role": "user", "content": "你好"}]})

    def test_stream_vision_emits_openai_chunks(self, monkeypatch):
        def fake(model, token, prompt, images, usage_out=None):
            if usage_out is not None:
                usage_out["prompt_tokens"] = 30
                usage_out["completion_tokens"] = 2
            yield "红"
            yield "色"

        monkeypatch.setattr(lane, "_ai_vision_stream", fake)
        chunks = list(lane.stream_vision("token", "deepseek-v4.1-flash", "看图", [("a.png", "image/png", _png())]))
        texts = []
        finishes = []
        usage_block = None
        for raw in chunks:
            text = raw.decode("utf-8")
            assert text.startswith("data: ")
            for line in text.strip().splitlines():
                piece = line[5:].strip()
                if piece == "[DONE]":
                    continue
                obj = json.loads(piece)
                assert obj["object"] == "chat.completion.chunk"
                choice = obj["choices"][0]
                finishes.append(choice.get("finish_reason"))
                if obj.get("usage"):
                    usage_block = obj["usage"]
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    texts.append(delta["content"])
        assert "".join(texts) == "红色"
        # 客户端没有终止块就判「Stream ended without finish_reason」
        assert finishes[-1] == "stop"
        assert usage_block == {"prompt_tokens": 30, "completion_tokens": 2, "total_tokens": 32}

    def test_stream_vision_ends_with_error_event(self, monkeypatch):
        def failing(model, token, prompt, images, usage_out=None):
            yield "红色"
            raise lane.ZhimaError(502, "芝麻这一轮没有跑完（turnStatus=failed）")

        monkeypatch.setattr(lane, "_ai_vision_stream", failing)
        raw = b"".join(
            lane.stream_vision("token", "deepseek-v4.1-flash", "看图", [("a.png", "image/png", _png())])
        ).decode("utf-8")
        assert "没有跑完" in raw
        assert raw.rstrip().endswith("data: [DONE]")


class TestCompatStreamTerminalChunk:
    """兼容层：上游没给 finish_reason 时要自己补，否则客户端判定失败。"""

    def _body(self):
        return {"model": "deepseek-v4.1-flash", "messages": [{"role": "user", "content": "你好"}]}

    def _fake_response(self, payload: str):
        class FakeResponse:
            status_code = 200
            headers = {"content-type": "text/event-stream"}

            def iter_text(self):
                yield payload

            def read(self):
                return payload.encode()

        return FakeResponse()

    def test_synthesizes_finish_reason(self, monkeypatch):
        payload = (
            'data: {"choices":[{"index":0,"delta":{"content":"你"}}]}\n\n'
            'data: {"choices":[{"index":0,"delta":{"content":"好"}}]}\n\n'
            "data: [DONE]\n\n"
        )
        monkeypatch.setattr(lane, "_prepare", lambda body, token: dict(body))
        monkeypatch.setattr(lane, "_post_chat", lambda token, body: self._fake_response(payload))
        out = b"".join(lane.stream("token", self._body())).decode("utf-8")
        assert '"finish_reason": "stop"' in out
        finishes = [
            (json.loads(line[5:]).get("choices") or [{}])[0].get("finish_reason")
            for line in out.splitlines()
            if line.startswith("data:") and line[5:].strip() not in ("[DONE]", "")
        ]
        assert finishes[-1] == "stop"

    def test_keeps_upstream_finish_reason(self, monkeypatch):
        payload = (
            'data: {"choices":[{"index":0,"delta":{"content":"好"},"finish_reason":"length"}]}\n\n'
            "data: [DONE]\n\n"
        )
        monkeypatch.setattr(lane, "_prepare", lambda body, token: dict(body))
        monkeypatch.setattr(lane, "_post_chat", lambda token, body: self._fake_response(payload))
        out = b"".join(lane.stream("token", self._body())).decode("utf-8")
        assert '"finish_reason": "length"' in out
        assert out.count('"finish_reason": "stop"') == 0
