"""M24：讯飞 / 商汤 / Qoder 国际版的登录链路（IMPORT 与 PAT）。

都只看本地 MockTransport，不触网。断言的重点是「打对了主机、落对了平台、
凭据不回声、失败原因是中文」。
"""
from __future__ import annotations

import json

import httpx

from app.adapters import qoder_real, sensenova_real, xfyun_real
from app.services import provider_login
from tests.helpers import account_map, auth_headers


def _headers(client):
    return auth_headers(client)


def _xfyun_transport(calls: list[str], *, balance: dict | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.url.host}{request.url.path}")
        assert request.url.host == "spark-api-open.xf-yun.com"
        assert request.headers["authorization"].startswith("Bearer ")
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "generalv3.5"}]})
        if request.url.path == "/v1/user/balance":
            return httpx.Response(200, json=balance or {"data": {"remaining": "88"}})
        raise AssertionError(f"unexpected request {request.url}")

    return httpx.MockTransport(handler)


def _sensenova_transport(calls: list[str]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.url.host}{request.url.path}")
        assert request.url.host == "api.sensenova.cn"
        return httpx.Response(200, json={"data": [{"id": "SenseChat-5"}]})

    return httpx.MockTransport(handler)


def _qoder_intl_transport(calls: list[str]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.url.host}{request.url.path}")
        assert request.url.host == "openapi.qoder.sh", calls
        path = request.url.path
        if path == "/api/v1/jobToken/exchange":
            return httpx.Response(200, json={"token": "job-token-1"})
        if path == "/api/v1/userinfo":
            return httpx.Response(200, json={"id": "qoder-intl-uid", "name": "Intl Dev"})
        if path == "/sash/api/v1/me/campaigns":
            return httpx.Response(
                200,
                json={
                    "campaigns": [
                        {
                            "campaignId": "camp-1",
                            "actionType": "CLAIM_BENEFIT",
                            "claimStatus": "CLAIMABLE",
                            "benefit": {"amount": 100},
                        }
                    ]
                },
            )
        raise AssertionError(f"unexpected request {path}")

    return httpx.MockTransport(handler)


def test_xfyun_import_stores_api_password(authed, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(provider_login, "_TRANSPORT", _xfyun_transport(calls))
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "xfyun", "method": "IMPORT", "payload": {"auth_json": "pw-abcdef"}},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "AUTHORIZED", body
    assert body["account"]["id"]
    assert "pw-abcdef" not in response.text
    account = account_map(authed)[body["account"]["label"]]
    assert account["platform_id"] == "xfyun"
    assert "spark-api-open.xf-yun.com/v1/models" in calls


def test_xfyun_bad_password_is_201_failed(authed, monkeypatch):
    monkeypatch.setattr(
        provider_login,
        "_TRANSPORT",
        httpx.MockTransport(lambda r: httpx.Response(401, json={"message": "apikey not found"})),
    )
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "xfyun", "method": "IMPORT", "payload": {"auth_json": "bad"}},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["state"] == "FAILED"
    assert "口令" in (body["safe_reason"] or "")


def test_xfyun_empty_payload_is_201_failed(authed):
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "xfyun", "method": "IMPORT", "payload": {"auth_json": "  "}},
    )
    assert response.status_code == 201
    assert response.json()["state"] == "FAILED"


def test_sensenova_import_stores_aksk(authed, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(provider_login, "_TRANSPORT", _sensenova_transport(calls))
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "sensenova",
            "method": "IMPORT",
            "payload": {"auth_json": json.dumps({"ak": "ak-1", "sk": "sk-1"})},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "AUTHORIZED", body
    assert "sk-1" not in response.text
    account = account_map(authed)[body["account"]["label"]]
    assert account["platform_id"] == "sensenova"
    assert calls == ["api.sensenova.cn/v1/llm/models"]


def test_qoder_intl_pat_login_uses_intl_host(authed, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(provider_login, "_TRANSPORT", _qoder_intl_transport(calls))
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "qoder_intl", "method": "PAT", "payload": {"pat": "pat-intl-1"}},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "AUTHORIZED", body
    assert "pat-intl-1" not in response.text
    account = account_map(authed)[body["account"]["label"]]
    assert account["platform_id"] == "qoder_intl"
    assert calls[0] == "openapi.qoder.sh/api/v1/jobToken/exchange"
    assert all(call.startswith("openapi.qoder.sh/") for call in calls)


def test_qoder_intl_import_accepts_the_same_pat(authed, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(provider_login, "_TRANSPORT", _qoder_intl_transport(calls))
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "qoder_intl",
            "method": "IMPORT",
            "payload": {"auth_json": json.dumps({"personal_token": "pat-intl-2"})},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "AUTHORIZED", body
    assert "pat-intl-2" not in response.text


def test_qoder_intl_invalid_pat_is_201_failed(authed, monkeypatch):
    monkeypatch.setattr(
        provider_login,
        "_TRANSPORT",
        httpx.MockTransport(lambda r: httpx.Response(401, json={"code": "TOKEN_INVALID"})),
    )
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={"platform_id": "qoder_intl", "method": "PAT", "payload": {"pat": "nope"}},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["state"] == "FAILED"
    assert "国际版" in (body["safe_reason"] or "")


def test_sensenova_unreachable_upstream_is_not_recorded_as_valid(authed, monkeypatch):
    """上游没答上来（网络抖动/5xx）不能算校验通过——凭据存下来，状态落 REVIEW。"""
    monkeypatch.setattr(
        provider_login,
        "_TRANSPORT",
        httpx.MockTransport(
            lambda r: (_ for _ in ()).throw(httpx.ConnectError("boom", request=r))
        ),
    )
    response = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "sensenova",
            "method": "IMPORT",
            "payload": {"auth_json": json.dumps({"ak": "ak-2", "sk": "sk-2"})},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "FAILED", body
    assert "没从上游拿到确定结果" in (body["safe_reason"] or "")
    assert "sk-2" not in response.text

    # 凭据存下来了（账号已建），但状态是 REVIEW、线上开关没开；响应里不给 account
    # 对象是契约：FAILED 不代表账号可用。
    assert body["account"] is None
    entries = [
        item
        for item in account_map(authed).values()
        if item["platform_id"] == "sensenova"
    ]
    assert len(entries) == 1
    account = entries[0]
    assert account["auth_status"] == "REVIEW"
    assert account["live_enabled"] is False


def test_validate_only_platform_can_still_be_validated(authed, monkeypatch):
    """商汤只有 VALIDATE 能力（平台写入许可为 0），手动校验仍必须能跑。"""
    from tests.helpers import run_all_jobs

    calls: list[str] = []
    monkeypatch.setattr(provider_login, "_TRANSPORT", _sensenova_transport(calls))
    created = authed.post(
        "/api/v1/auth/sessions",
        headers=_headers(authed),
        json={
            "platform_id": "sensenova",
            "method": "IMPORT",
            "payload": {"auth_json": json.dumps({"api_key": "key-1"})},
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["state"] == "AUTHORIZED", body
    account_id = body["account"]["id"]

    platforms = authed.get("/api/v1/platforms").json()["items"]
    sensenova = next(p for p in platforms if p["platform_id"] == "sensenova")
    assert sensenova["live_enabled"] is False  # 平台级写入许可仍是关的
    assert sensenova["capabilities"] == ["VALIDATE"]

    # 执行器走真实网络，这里把上游探测替换成本地成功（测的是闸门，不是网络）。
    from app.adapters.livebase import Probe
    from app.services import executor as executor_module

    monkeypatch.setattr(
        executor_module.live_dispatch,
        "probe",
        lambda platform_id, auth, transport=None, now=None: Probe("SUCCESS", 200, active=True),
    )

    queued = authed.post(f"/api/v1/accounts/{account_id}/validate")
    assert queued.status_code == 202, queued.text
    job_id = queued.json()["job_id"]
    run_all_jobs(authed.app)
    job = authed.get(f"/api/v1/jobs/{job_id}").json()["job"]
    assert job["state"] == "SUCCESS", job
    assert job["error_code"] is None
