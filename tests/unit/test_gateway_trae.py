import asyncio
import json

import httpx
import pytest

from app.db.connection import Database
from app.services import gateway, users
from tests.helpers import make_client, prepare

MODEL = "glm-5.3-flash"
BODY = {"model": MODEL, "messages": [{"role": "user", "content": "hi"}]}
AUTH = {"access_token": "unit-test", "uid": "test"}


def upstream(monkeypatch, events):
    calls = []

    async def handler(req):
        calls.append(json.loads(req.content))
        return httpx.Response(200, text="".join("data: " + json.dumps(e) + "\n\n" for e in events))

    async_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(gateway, "get_async_client", lambda: async_client)
    monkeypatch.setattr(
        gateway, "build_async_client", lambda settings: async_client
    )
    return calls


def _run_chat(*args, **kwargs):
    return asyncio.run(gateway.chat(*args, **kwargs))


def _collect_stream(*args, **kwargs):
    async def collect():
        return [piece async for piece in gateway.stream(*args, **kwargs)]

    return asyncio.run(collect())


def test_shared_trae_routes(settings, monkeypatch):
    prepare(settings)
    db = Database(settings.db_path)
    with db.write() as conn:
        conn.execute("UPDATE accounts SET auth_status='VALID' WHERE platform_id='trae_cn'")
    uid = users.create_user(db, "trae-test", "password123")
    key = users.issue_key(db, uid, "test", channels="traecode,traework")
    work = users.issue_key(db, uid, "work", channels="traework")
    monkeypatch.setattr(gateway, "account_secret", lambda *a: AUTH)
    calls = upstream(monkeypatch, [{"reasoning_content": "private"}, {"response": "O"},
                                   {"response": "K"}, {"finish_reason": "stop",
                                   "usage": {"input_tokens": 3, "output_tokens": 2}}])
    with make_client(settings) as client:
        client.headers["Authorization"] = "Bearer " + key
        models = client.get("/v1/models").json()["data"]
        assert {m["id"] for m in models} == {"traecode/" + MODEL, "traework/" + MODEL}
        for prefix in ("trae", "traecode", "traework"):
            stream = prefix == "traework"
            r = client.post("/v1/chat/completions", json={**BODY, "model": prefix + "/" + MODEL, "stream": stream})
            assert r.status_code == 200
            assert "private" not in r.text
            assert calls[-1]["function"] == ("solo_work_lite" if stream else "solo_agent")
            assert calls[-1]["model"] == calls[-1]["config_name"] == MODEL
            if stream:
                assert r.text.endswith("data: [DONE]\n\n")
                assert '"content": "O"' in r.text and '"content": "K"' in r.text
            else:
                assert r.json()["choices"][0]["message"]["content"] == "OK"
                assert r.json()["usage"]["total_tokens"] == 5
        client.headers["Authorization"] = "Bearer " + work
        assert client.post("/v1/chat/completions", json={**BODY, "model": "trae/" + MODEL}).status_code == 403
        assert len(calls) == 3


@pytest.mark.parametrize("events,status", [
    ([{"code": 4011}, {"finish_reason": "stop"}], 429),
    ([{"finish_reason": "stop"}], 502),
    ([{"response": "truncated"}], 502),
])
def test_invalid_response(monkeypatch, events, status):
    upstream(monkeypatch, events)
    for run in [lambda: _run_chat("traecode", AUTH, BODY),
                lambda: _collect_stream("traework", AUTH, BODY)]:
        with pytest.raises(gateway.LaneError) as error:
            run()
        assert error.value.status == status


def test_unsupported_input(monkeypatch):
    calls = upstream(monkeypatch, [])
    for extra in ({"model": "unknown"}, {"tools": [{}]}, {"messages": []}):
        with pytest.raises(gateway.LaneError) as error:
            _run_chat("traecode", AUTH, {**BODY, **extra})
        assert error.value.status == 400
    assert not calls
