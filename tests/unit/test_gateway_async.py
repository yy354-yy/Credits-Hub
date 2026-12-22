"""Gateway async streaming / shared connection pool / threadpool tests.

Covers the concurrent forwarding path added for item 13: one lifespan-owned
``httpx.AsyncClient`` for all upstream calls, async SSE pass-through for every
lane, prompt upstream close on disconnect/cancel, usage logging with the merged
touch_key transaction, and AnyIO threadpool configuration.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import time
from dataclasses import replace
from types import SimpleNamespace

import anyio
import httpx
import pytest
from fastapi import Request
from starlette.requests import ClientDisconnect

from app import lifespan
from app.api import gateway as gateway_api
from app.db.connection import Database
from app.main import create_app
from app.services import gateway, users, zhima_lane
from tests.helpers import make_client, prepare


def _sse(events: list[dict]) -> bytes:
    return "".join("data: " + json.dumps(event) + "\n\n" for event in events).encode()


class FakeAsyncStream(httpx.AsyncByteStream):
    """Async response body that records close/cancel interaction."""

    def __init__(self, chunks: list[bytes], *, block_after_first: bool = False):
        self.chunks = list(chunks)
        self.closed = False
        self.aclose_calls = 0
        self.block_after_first = block_after_first
        self._block_event: asyncio.Event | None = None

    def block_after_first_chunk(self) -> None:
        self._block_event = asyncio.Event()

    async def __aiter__(self):
        for index, chunk in enumerate(self.chunks):
            yield chunk
            if self.block_after_first and index == 0 and self._block_event is not None:
                await self._block_event.wait()

    async def aclose(self) -> None:
        self.closed = True
        self.aclose_calls += 1


def _client_for(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False)


def _prepare_workbuddy(settings):
    prepare(settings, seed=True)
    db = Database(settings.db_path)
    with db.write() as conn:
        conn.execute(
            "UPDATE accounts SET auth_status='VALID', enabled=1 "
            "WHERE platform_id='workbuddy_cn'"
        )
    user_id = users.create_user(db, "async-user", "password123")
    plain = users.issue_key(db, user_id, "async-test", channels="workbuddy,zhima")
    with db.read() as conn:
        key_row = dict(
            conn.execute(
                "SELECT * FROM gateway_keys WHERE name=?", ("async-test",)
            ).fetchone()
        )
    return db, key_row, plain


def _request(app, path: str, plain_key: str) -> Request:
    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": [
                (b"authorization", ("Bearer " + plain_key).encode()),
                (b"content-type", b"application/json"),
            ],
            "client": ("testclient", 123),
            "server": ("testserver", 80),
            "app": app,
        }
    )


def test_gateway_endpoints_are_async():
    assert inspect.iscoroutinefunction(gateway_api.chat_completions)
    assert inspect.iscoroutinefunction(gateway_api.messages)


def test_lifespan_creates_one_shared_client_closes_it_and_logs_usage(settings, monkeypatch):
    db, key, plain = _prepare_workbuddy(settings)
    calls: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        text = _sse(
            [
                {"model": "auto", "choices": [{"index": 0, "delta": {"content": "hi"},
                                                "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 3, "completion_tokens": 2,
                           "total_tokens": 5}},
                {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}},
            ]
        )
        return httpx.Response(
            200, text=text.decode(), headers={"content-type": "text/event-stream"}
        )

    created: list[httpx.AsyncClient] = []

    def fake_build(settings_=None):
        client = _client_for(handler)
        created.append(client)
        return client

    monkeypatch.setattr(gateway, "build_async_client", fake_build)
    monkeypatch.setattr(
        gateway, "account_secret", lambda *args, **kwargs: {"token": "t", "user_id": "u"}
    )

    with make_client(settings) as client:
        client.headers["Authorization"] = "Bearer " + plain
        assert len(created) == 1
        assert client.app.state.gateway_client is created[0]
        assert client.app.state.threadpool_size == settings.threadpool_size

        def forbid_new_async_client(*args, **kwargs):
            raise AssertionError("AsyncClient must be shared, not created per request")

        monkeypatch.setattr(httpx, "AsyncClient", forbid_new_async_client)

        plain_response = client.post(
            "/v1/chat/completions",
            json={"model": "wb/auto", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert plain_response.status_code == 200, plain_response.text
        assert plain_response.json()["choices"][0]["message"]["content"] == "hi"

        streamed = client.post(
            "/v1/chat/completions",
            json={"model": "wb/auto", "stream": True,
                  "messages": [{"role": "user", "content": "hi"}]},
        )
        assert streamed.status_code == 200, streamed.text
        assert "data: [DONE]" not in streamed.text  # wb_stream only forwards upstream lines
        assert '"content": "hi"' in streamed.text
        assert len(calls) == 2
        assert len(created) == 1
        assert gateway.get_async_client() is created[0]
        assert created[0].is_closed is False

        with db.read() as conn:
            rows = [
                dict(row)
                for row in conn.execute(
                    "SELECT endpoint, status, stream, tokens_in, tokens_out "
                    "FROM gateway_usage WHERE channel='workbuddy' ORDER BY id"
                )
            ]
            last_used = conn.execute(
                "SELECT last_used_at FROM gateway_keys WHERE id=?", (key["id"],)
            ).fetchone()[0]

    assert created[0].is_closed is True
    assert gateway._async_client is None
    assert rows == [
        {"endpoint": "openai", "status": 200, "stream": 0, "tokens_in": 3, "tokens_out": 2},
        {"endpoint": "openai", "status": 200, "stream": 1, "tokens_in": 3, "tokens_out": 2},
    ]
    assert last_used is not None


def test_async_anthropic_messages_streaming_uses_shared_client_and_logs_usage(settings, monkeypatch):
    db, _key, plain = _prepare_workbuddy(settings)

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["model"]
        return httpx.Response(
            200,
            text=_sse(
                [
                    {"model": "auto", "choices": [{"index": 0, "delta": {"content": "ok"},
                                                    "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 4, "completion_tokens": 1}},
                ]
            ).decode(),
            headers={"content-type": "text/event-stream"},
        )

    shared = _client_for(handler)

    def fake_build(settings_=None):
        return shared

    monkeypatch.setattr(gateway, "build_async_client", fake_build)
    monkeypatch.setattr(
        gateway, "account_secret", lambda *args, **kwargs: {"token": "t", "user_id": "u"}
    )

    with make_client(settings) as client:
        client.headers["Authorization"] = "Bearer " + plain
        response = client.post(
            "/v1/messages",
            json={
                "model": "wb/auto",
                "max_tokens": 32,
                "stream": True,
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        assert response.status_code == 200, response.text
        assert "event: message_start" in response.text
        assert '"text": "ok"' in response.text
        assert "event: message_stop" in response.text
        assert gateway.get_async_client() is shared
        assert shared.is_closed is False

    with db.read() as conn:
        row = dict(
            conn.execute(
                "SELECT endpoint, stream, status, tokens_in, tokens_out "
                "FROM gateway_usage WHERE channel='workbuddy' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        )
    assert row == {
        "endpoint": "anthropic",
        "stream": 1,
        "status": 200,
        "tokens_in": 4,
        "tokens_out": 1,
    }


def test_build_async_client_pool_defaults_and_override(settings):
    defaults = gateway.build_async_client()
    try:
        pool = defaults._transport._pool
        assert pool._max_connections == 100
        assert pool._max_keepalive_connections == 20
    finally:
        asyncio.run(defaults.aclose())

    custom = gateway.build_async_client(
        replace(settings, gateway_max_connections=7, gateway_max_keepalive_connections=99)
    )
    try:
        pool = custom._transport._pool
        assert pool._max_connections == 7
        assert pool._max_keepalive_connections == 7
    finally:
        asyncio.run(custom.aclose())


def test_async_workbuddy_retries_before_first_chunk():
    calls = {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(
            200,
            text=_sse([{"choices": [{"delta": {"content": "ok"}}]}]).decode(),
            headers={"content-type": "text/event-stream"},
        )

    async def scenario():
        client = _client_for(handler)
        try:
            chunks = [
                chunk
                async for chunk in gateway.wb_stream(
                    {"token": "t"}, {"model": "auto", "messages": []}, client=client
                )
            ]
            assert calls["n"] == 2
            assert b'"content": "ok"' in b"".join(chunks)
            assert client.is_closed is False
        finally:
            await client.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout("slow upstream"),
        httpx.ReadError("connection reset"),
    ],
)
def test_async_stream_error_and_timeout_become_retryable_lane_errors(error):
    calls = {"n": 0}

    class FailingStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield _sse([{"choices": [{"delta": {"content": "partial"}}]}])
            raise error

        async def aclose(self):
            self.closed = True

    async def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, stream=FailingStream(),
                              headers={"content-type": "text/event-stream"})

    async def scenario():
        client = _client_for(handler)
        try:
            seen = []

            async def consume():
                async for piece in gateway.wb_stream(
                    {"token": "t"}, {"model": "auto", "messages": []}, client=client
                ):
                    seen.append(piece)

            with pytest.raises(gateway.LaneError) as exc:
                await consume()
            assert exc.value.status == 502
            assert exc.value.retryable is True
            # Partial content was already forwarded, so no second upstream call.
            assert calls["n"] == 1
            assert seen and b"partial" in seen[0]
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_async_minimax_stream_maps_events_and_closes_upstream():
    events = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 5}}},
        {"type": "content_block_delta", "index": 0,
         "delta": {"type": "text_delta", "text": "hello"}},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"},
         "usage": {"output_tokens": 3}},
        {"type": "message_stop"},
    ]
    raw = "".join(
        "event: " + event["type"] + "\ndata: " + json.dumps(event) + "\n\n"
        for event in events
    ).encode()
    stream = FakeAsyncStream([raw])

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=stream,
                              headers={"content-type": "text/event-stream"})

    async def scenario():
        client = _client_for(handler)
        try:
            pieces = [
                piece
                async for piece in gateway.mm_stream(
                    {"token": "t"},
                    {"model": "MiniMax-M3",
                     "messages": [{"role": "user", "content": "hi"}]},
                    client=client,
                )
            ]
            text = b"".join(pieces).decode()
            assert '"role": "assistant"' in text
            assert '"content": "hello"' in text
            assert '"prompt_tokens": 5' in text and '"completion_tokens": 3' in text
            assert text.rstrip().endswith("data: [DONE]")
            assert stream.closed is True
            assert client.is_closed is False
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_closing_gateway_stream_async_generator_closes_upstream_promptly():
    stream = FakeAsyncStream(
        [_sse([{"choices": [{"delta": {"content": "one"}}]}]), b"never-read"]
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=stream, headers={"content-type": "text/event-stream"})

    async def scenario():
        client = _client_for(handler)
        try:
            gen = gateway.stream(
                "workbuddy",
                {"token": "t"},
                {"model": "auto", "messages": []},
                client=client,
            )
            first = await anext(gen)
            assert b"one" in first
            assert stream.closed is False
            await gen.aclose()
            assert stream.closed is True
            assert client.is_closed is False
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_cancel_during_stream_closes_upstream_and_keeps_shared_client_open(settings, monkeypatch):
    db, key, plain = _prepare_workbuddy(settings)
    stream = FakeAsyncStream(
        [
            _sse(
                [
                    {"model": "auto", "choices": [{"index": 0, "delta": {"content": "first"}}],
                     "usage": {"prompt_tokens": 6, "completion_tokens": 2}},
                ]
            ),
            _sse([{"choices": [{"delta": {"content": "late"}}]}]),
        ],
        block_after_first=True,
    )
    stream.block_after_first_chunk()

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=stream, headers={"content-type": "text/event-stream"})

    shared = _client_for(handler)
    monkeypatch.setattr(gateway, "get_async_client", lambda: shared)
    monkeypatch.setattr(
        gateway, "account_secret", lambda *args, **kwargs: {"token": "t", "user_id": "u"}
    )
    app = create_app(settings)

    async def scenario():
        response = await gateway_api.chat_completions(
            _request(app, "/v1/chat/completions", plain),
            {
                "model": "wb/auto",
                "stream": True,
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        body_iter = response.body_iterator
        first = await anext(body_iter)
        assert b"first" in first

        async def next_block():
            return await anext(body_iter)

        task = asyncio.create_task(next_block())
        await asyncio.sleep(0.05)
        assert stream.closed is False
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # Cancellation unwinds the relay's shielded finally: upstream closed and
        # usage logged. The shared client itself must stay open for other calls.
        assert stream.closed is True
        assert shared.is_closed is False
        await body_iter.aclose()

    try:
        asyncio.run(scenario())
    finally:
        asyncio.run(shared.aclose())

    with db.read() as conn:
        rows = [
            dict(row)
            for row in conn.execute(
                "SELECT status, stream, tokens_in, tokens_out FROM gateway_usage "
                "WHERE channel='workbuddy' ORDER BY id DESC"
            )
        ]
        last_used = conn.execute(
            "SELECT last_used_at FROM gateway_keys WHERE id=?", (key["id"],)
        ).fetchone()[0]
    assert rows
    assert rows[0] == {"status": 200, "stream": 1, "tokens_in": 6, "tokens_out": 2}
    assert last_used is not None


def test_asgi_disconnect_after_first_chunk_closes_upstream_and_logs_usage(settings, monkeypatch):
    """Drive the real app through Starlette's ASGI 2.3 StreamingResponse path.

    Uvicorn advertises spec_version 2.3: on http.disconnect Starlette cancels
    the stream task. Blocking ``send`` reproduces the worst case where the relay
    generator is suspended at ``yield`` (not inside an upstream await). The
    shielded response-level close must still release upstream and log usage.
    """
    db, key, plain = _prepare_workbuddy(settings)
    stream = FakeAsyncStream(
        [
            _sse(
                [
                    {"model": "auto",
                     "choices": [{"index": 0, "delta": {"content": "first"}}],
                     "usage": {"prompt_tokens": 6, "completion_tokens": 2}},
                ]
            ),
            _sse([{"choices": [{"delta": {"content": "late"}}]}]),
        ],
        block_after_first=True,
    )
    stream.block_after_first_chunk()

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=stream,
                              headers={"content-type": "text/event-stream"})

    shared = _client_for(handler)
    monkeypatch.setattr(gateway, "build_async_client", lambda settings_=None: shared)
    monkeypatch.setattr(
        gateway, "account_secret", lambda *args, **kwargs: {"token": "t", "user_id": "u"}
    )
    app = create_app(settings)
    payload = json.dumps(
        {"model": "wb/auto", "stream": True,
         "messages": [{"role": "user", "content": "hi"}]}
    ).encode()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/chat/completions",
        "raw_path": b"/v1/chat/completions",
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"authorization", ("Bearer " + plain).encode()),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(payload)).encode()),
        ],
        "client": ("testclient", 123),
        "server": ("testserver", 80),
    }

    async def scenario():
        async with app.router.lifespan_context(app):
            sent_chunks: list[bytes] = []
            first_sent = asyncio.Event()
            request_delivered = False

            async def receive():
                nonlocal request_delivered
                if not request_delivered:
                    request_delivered = True
                    return {"type": "http.request", "body": payload, "more_body": False}
                await first_sent.wait()
                return {"type": "http.disconnect"}

            async def send(message):
                if message["type"] == "http.response.body" and message.get("body"):
                    sent_chunks.append(message["body"])
                    first_sent.set()

            task = asyncio.create_task(app(scope, receive, send))
            await asyncio.wait_for(first_sent.wait(), 2)
            await asyncio.wait_for(task, 2)
            assert sent_chunks
            assert b"first" in sent_chunks[0]
            assert stream.closed is True
            assert shared.is_closed is False

        with db.read() as conn:
            row = dict(
                conn.execute(
                    "SELECT status, stream, tokens_in, tokens_out FROM gateway_usage "
                    "WHERE channel='workbuddy' ORDER BY id DESC LIMIT 1"
                ).fetchone()
            )
            last_used = conn.execute(
                "SELECT last_used_at FROM gateway_keys WHERE id=?", (key["id"],)
            ).fetchone()[0]
        assert row == {"status": 200, "stream": 1, "tokens_in": 6, "tokens_out": 2}
        assert last_used is not None

    asyncio.run(scenario())
    assert shared.is_closed is True
    assert gateway._async_client is None


def test_streaming_response_closes_generator_when_cancelled_while_suspended_at_yield():
    closed = {"flag": False}

    async def body():
        try:
            yield b"one"
            yield b"two"
        finally:
            closed["flag"] = True
            await asyncio.sleep(0.01)

    response = gateway_api._GatewayStreamingResponse(
        body(), media_type="text/event-stream"
    )

    async def send(message):
        if message["type"] == "http.response.body" and message.get("body"):
            # Simulate the ASGI send call that is in flight when the response
            # task is cancelled by Starlette's disconnect listener.
            await asyncio.Event().wait()

    async def receive():
        return {"type": "http.disconnect"}

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/chat/completions",
        "raw_path": b"/v1/chat/completions",
        "query_string": b"",
        "root_path": "",
        "headers": [],
        "client": ("testclient", 123),
        "server": ("testserver", 80),
    }

    async def scenario():
        await asyncio.wait_for(response(scope, receive, send), 2)
        assert closed["flag"] is True

    asyncio.run(scenario())


def test_streaming_response_closes_generator_when_send_raises_client_disconnect():
    closed = {"flag": False}

    async def body():
        try:
            yield b"one"
            yield b"two"
        finally:
            closed["flag"] = True

    response = gateway_api._GatewayStreamingResponse(
        body(), media_type="text/event-stream"
    )
    sends = 0

    async def send(message):
        nonlocal sends
        if message["type"] == "http.response.body" and message.get("body"):
            sends += 1
            if sends == 2:
                raise OSError("client gone")

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/chat/completions",
        "raw_path": b"/v1/chat/completions",
        "query_string": b"",
        "root_path": "",
        "headers": [],
        "client": ("testclient", 123),
        "server": ("testserver", 80),
    }
    with pytest.raises(ClientDisconnect):
        asyncio.run(response(scope, receive, send))
    assert closed["flag"] is True


def test_async_zhima_stream_and_chat_preserve_wire_format_and_usage(monkeypatch):
    requests_seen: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests_seen.append(json.loads(request.content))
        text = _sse(
            [
                {"model": "TJmodel", "choices": [{"index": 0,
                                                   "delta": {"content": "你好"}}]},
                {"model": "TJmodel", "choices": [{"index": 0, "delta": {},
                                                    "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 35, "completion_tokens": 26,
                           "total_tokens": 61}},
            ]
        ).decode() + "data: [DONE]\n\n"
        return httpx.Response(
            200, text=text, headers={"content-type": "text/event-stream"}
        )

    async def fake_alias(access_token, *, client=None):
        return {"deepseek-v4.1-flash": "TJmodel"}

    monkeypatch.setattr(zhima_lane, "amodel_alias", fake_alias)

    async def scenario():
        client = _client_for(handler)
        try:
            body = {
                "model": "deepseek-v4.1-flash",
                "messages": [{"role": "user", "content": "hi"}],
            }
            chunks = [
                chunk
                async for chunk in zhima_lane.astream("token", body, client=client)
            ]
            raw = b"".join(chunks).decode()
            assert '"content": "你好"' in raw
            assert '"total_tokens": 61' in raw
            assert raw.rstrip().endswith("data: [DONE]")

            payload, usage = await zhima_lane.achat("token", body, client=client)
            assert payload["choices"][0]["message"]["content"] == "你好"
            assert payload["usage"]["total_tokens"] == 61
            assert usage == {"prompt_tokens": 35, "completion_tokens": 26}
            assert [item["model"] for item in requests_seen] == ["TJmodel", "TJmodel"]
            assert client.is_closed is False
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_async_zhima_closes_upstream_on_cancel_and_auth_error(monkeypatch):
    stream = FakeAsyncStream(
        [_sse([{"choices": [{"index": 0, "delta": {"content": "part"}}]}]), b"late"]
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=stream, headers={"content-type": "text/event-stream"})

    async def fake_alias(access_token, *, client=None):
        return {"deepseek-v4.1-flash": "TJmodel"}

    monkeypatch.setattr(zhima_lane, "amodel_alias", fake_alias)

    async def scenario():
        client = _client_for(handler)
        try:
            gen = zhima_lane.astream(
                "token",
                {"model": "deepseek-v4.1-flash",
                 "messages": [{"role": "user", "content": "hi"}]},
                client=client,
            )
            first = await anext(gen)
            assert b"part" in first
            assert stream.closed is False
            await gen.aclose()
            assert stream.closed is True
        finally:
            await client.aclose()

    asyncio.run(scenario())

    auth_stream = FakeAsyncStream([b'{"message":"expired"}'])

    async def auth_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, stream=auth_stream,
                              headers={"content-type": "application/json"})

    async def auth_scenario():
        client = _client_for(auth_handler)
        try:
            with pytest.raises(zhima_lane.ZhimaError) as exc:
                async for _ in zhima_lane.astream(
                    "token",
                    {"model": "deepseek-v4.1-flash",
                     "messages": [{"role": "user", "content": "hi"}]},
                    client=client,
                ):
                    pass
            assert exc.value.status == 401
            assert auth_stream.closed is True
        finally:
            await client.aclose()

    asyncio.run(auth_scenario())


def test_async_zhima_vision_stream_wraps_pieces_and_closes_inner():
    closed = {"flag": False}

    async def fake_vision(model, token, prompt, images, usage, *, client=None):
        try:
            yield "he"
            yield "llo"
            usage["prompt_tokens"] = 8
            usage["completion_tokens"] = 2
        finally:
            closed["flag"] = True

    original = zhima_lane._ai_avision_stream
    zhima_lane._ai_avision_stream = fake_vision
    try:
        async def scenario():
            client = _client_for(lambda request: httpx.Response(200))
            try:
                chunks = [
                    chunk
                    async for chunk in zhima_lane.astream_vision(
                        "token", "vision-model", "prompt", [], client=client
                    )
                ]
            finally:
                await client.aclose()
            return b"".join(chunks).decode()

        raw = asyncio.run(scenario())
        assert '"content": "he"' in raw and '"content": "llo"' in raw
        assert '"total_tokens": 10' in raw
        assert raw.rstrip().endswith("data: [DONE]")
        assert closed["flag"] is True
    finally:
        zhima_lane._ai_avision_stream = original


def test_threadpool_and_gateway_pool_env_config(settings, monkeypatch, caplog):
    monkeypatch.delenv("HUB_THREADPOOL_SIZE", raising=False)
    monkeypatch.delenv("HUB_GATEWAY_MAX_CONNECTIONS", raising=False)
    monkeypatch.delenv("HUB_GATEWAY_MAX_KEEPALIVE_CONNECTIONS", raising=False)
    defaults = type(settings).from_env()
    assert defaults.threadpool_size == 100
    assert defaults.gateway_max_connections == 100
    assert defaults.gateway_max_keepalive_connections == 20

    monkeypatch.setenv("HUB_THREADPOOL_SIZE", "123")
    monkeypatch.setenv("HUB_GATEWAY_MAX_CONNECTIONS", "40")
    monkeypatch.setenv("HUB_GATEWAY_MAX_KEEPALIVE_CONNECTIONS", "50")
    configured = type(settings).from_env()
    assert configured.threadpool_size == 123
    assert configured.gateway_max_connections == 40
    assert configured.gateway_max_keepalive_connections == 40
    assert "已按后者封顶" in caplog.text

    monkeypatch.setenv("HUB_THREADPOOL_SIZE", "0")
    monkeypatch.setenv("HUB_GATEWAY_MAX_CONNECTIONS", "9999")
    clamped = type(settings).from_env()
    assert clamped.threadpool_size == 100
    assert clamped.gateway_max_connections == 100


def test_configured_threadpool_runs_more_than_old_40_worker_ceiling():
    async def scenario():
        limiter = anyio.to_thread.current_default_thread_limiter()
        old = limiter.total_tokens
        try:
            lifespan.configure_threadpool(SimpleNamespace(threadpool_size=100))
            active = {"now": 0, "peak": 0}

            def work():
                active["now"] += 1
                active["peak"] = max(active["peak"], active["now"])
                time.sleep(0.08)
                active["now"] -= 1

            await asyncio.gather(
                *(anyio.to_thread.run_sync(work) for _ in range(60))
            )
            assert active["peak"] > 40
        finally:
            limiter.total_tokens = old

    anyio.run(scenario)


def test_lifespan_applies_configured_threadpool(settings):
    async def scenario():
        limiter = anyio.to_thread.current_default_thread_limiter()
        old = limiter.total_tokens
        try:
            assert lifespan.configure_threadpool(SimpleNamespace(threadpool_size=77)) == 77
            assert limiter.total_tokens == 77
        finally:
            limiter.total_tokens = old

    anyio.run(scenario)

    prepare(settings)
    tuned = replace(settings, threadpool_size=135)
    with make_client(tuned) as client:
        assert client.app.state.threadpool_size == 135
        assert client.app.state.gateway_client is not None
        assert client.app.state.gateway_client.is_closed is False
    assert gateway._async_client is None
