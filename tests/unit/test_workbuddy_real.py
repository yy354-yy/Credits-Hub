"""M10-B: WorkBuddy real status/claim mapping with httpx.MockTransport only."""
from __future__ import annotations

import httpx
import pytest

from app.adapters import workbuddy_real as wb
from app.core.errors import UnsupportedOperation

AUTH = {
    "access_token": "tok-secret-value",
    "uid": "user-123456789",
    "domain": "tencent.com",
}

STATUS_BODY = {
    "code": 0,
    "msg": "OK",
    "data": {
        "active": True,
        "today_checked_in": False,
        "daily_credit": 100,
        "today_credit": 0,
        "total_credits": 200,
        "cumulative_days": 2,
        "streak_days": 2,
        "activity_name": "Buddy应用",
    },
}


class Capture:
    def __init__(self):
        self.requests: list[httpx.Request] = []


def _transport(
    status: int,
    *,
    json_body=None,
    headers=None,
    content: bytes | None = None,
    capture: Capture | None = None,
    always_status: int | None = None,
):
    def handler(request: httpx.Request) -> httpx.Response:
        if capture is not None:
            capture.requests.append(request)
        code = always_status if always_status is not None else status
        if content is not None:
            return httpx.Response(code, content=content, headers=headers)
        return httpx.Response(code, json=json_body, headers=headers)

    return httpx.MockTransport(handler)


def test_status_200_unclaimed_carries_real_fields_and_headers():
    capture = Capture()
    result = wb.probe(
        "workbuddy_cn", AUTH, transport=_transport(200, json_body=STATUS_BODY, capture=capture)
    )
    assert result.outcome == "SUCCESS"
    assert result.active is True
    assert result.claimed_today is False
    assert result.daily_credit == 100
    assert result.total_credits == 200
    assert result.activity_name == "Buddy应用"
    request = capture.requests[0]
    assert request.headers["authorization"] == "Bearer tok-secret-value"
    assert request.headers["x-user-id"] == "user-123456789"
    assert request.headers["x-domain"] == "tencent.com"
    assert request.headers["user-agent"] == "WorkBuddy"
    assert request.content in (b"", None)  # CONTRACT: no body


def test_status_200_claimed():
    body = {"code": 0, "data": {**STATUS_BODY["data"], "today_checked_in": True}}
    result = wb.probe("workbuddy_cn", AUTH, transport=_transport(200, json_body=body))
    assert result.outcome == "SUCCESS"
    assert result.claimed_today is True


def test_status_inactive_and_drift():
    inactive = {"code": 0, "data": {**STATUS_BODY["data"], "active": False}}
    result = wb.probe("workbuddy_cn", AUTH, transport=_transport(200, json_body=inactive))
    assert result.outcome == "SUCCESS"
    assert result.active is False

    missing = wb.probe(
        "workbuddy_cn",
        AUTH,
        transport=_transport(200, json_body={"code": 0, "data": {"active": True}}),
    )
    assert missing.outcome == "DRIFT"


def test_claim_success_returns_credit():
    capture = Capture()
    result = wb.claim(
        "workbuddy_cn",
        AUTH,
        transport=_transport(200, json_body={"code": 0, "data": {"credit": 100}}, capture=capture),
    )
    assert result.outcome == "SUCCESS"
    assert result.credit == "100"
    assert capture.requests[0].url.path.endswith("/daily-checkin")
    assert capture.requests[0].content in (b"", None)


def test_claim_400_code_10001_is_already():
    result = wb.claim(
        "workbuddy_cn",
        AUTH,
        transport=_transport(
            400, json_body={"code": 10001, "msg": "今天已签到，请明天再来"}
        ),
    )
    assert result.outcome == "ALREADY"


def test_claim_429_code_10001_is_processing_retry_wait():
    result = wb.claim(
        "workbuddy_cn",
        AUTH,
        transport=_transport(
            429,
            json_body={"code": 10001, "msg": "请求处理中，请勿重复操作"},
            headers={"Retry-After": "60"},
        ),
    )
    assert result.outcome == "RETRY_WAIT"
    assert result.processing is True
    assert result.retry_after == 60


def test_claim_401_403_and_5xx():
    assert (
        wb.claim("workbuddy_cn", AUTH, transport=_transport(401, json_body={})).outcome
        == "AUTH_REQUIRED"
    )
    assert (
        wb.claim("workbuddy_cn", AUTH, transport=_transport(403, json_body={})).outcome
        == "NEEDS_HUMAN"
    )
    retry = wb.claim("workbuddy_cn", AUTH, transport=_transport(500, json_body={}))
    assert retry.outcome == "RETRY_WAIT"


def test_status_5xx_is_retried_then_retry_wait():
    count = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        count["n"] += 1
        return httpx.Response(503, json={})

    result = wb.probe("workbuddy_cn", AUTH, transport=httpx.MockTransport(handler))
    assert result.outcome == "RETRY_WAIT"
    assert count["n"] == wb.STATUS_RETRIES + 1


def test_claim_drift_without_credit():
    result = wb.claim(
        "workbuddy_cn", AUTH, transport=_transport(200, json_body={"code": 0, "data": {}})
    )
    assert result.outcome == "DRIFT"


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/v2/billing/meter/checkin-activity-status",
        "http://copilot.tencent.com/v2/billing/meter/checkin-activity-status",
        "https://copilot.tencent.com.evil.example/v2/billing/meter/checkin-activity-status",
    ],
)
def test_non_whitelisted_hosts_are_rejected(url):
    with pytest.raises(wb.HostNotAllowed):
        wb.probe("workbuddy_cn", AUTH, url=url)


def test_non_workbuddy_platform_and_no_token_leak():
    with pytest.raises(UnsupportedOperation):
        wb.probe("minimax_cn", AUTH)
    result = wb.probe("workbuddy_cn", AUTH, transport=_transport(403, json_body={}))
    assert "tok-secret-value" not in repr(result)
    assert "tok-secret-value" not in (result.safe_reason or "")
