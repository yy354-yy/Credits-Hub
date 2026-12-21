"""M13: real WorkBuddy balance parsing, read-only with httpx.MockTransport only."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import httpx
import pytest

from app.adapters import workbuddy_real as wb
from app.core.clock import now_ts
from app.core.errors import UnsupportedOperation

AUTH = {
    "access_token": "tok-secret-value",
    "uid": "user-123456789",
    "domain": "www.codebuddy.cn",
}

# Sanitized real response captured on 2026-12-17 (numbers/field names only).
BALANCE_BODY = {
    "code": 0,
    "msg": "OK",
    "requestId": "redacted-request-id",
    "data": {
        "Packages": [
            {
                "PackageCode": "TCACA_code_007_nzdH5h4Nl0",
                "CycleTotalCapacity": "300",
                "CycleRemainCapacity": "300",
                "CycleUsedCapacity": "0",
                "CapacityUnit": "credits",
            },
            {
                "PackageCode": "TCACA_code_008_cfWoLwvjU4",
                "CycleTotalCapacity": "500",
                "CycleRemainCapacity": "500",
                "CycleUsedCapacity": "0",
                "CapacityUnit": "credits",
            },
            {
                "PackageCode": "TCACA_code_030_BjSt89qTvr",
                "CycleTotalCapacity": "1500",
                "CycleRemainCapacity": "1500",
                "CycleUsedCapacity": "0",
                "CapacityUnit": "credits",
            },
        ],
        "TotalCredits": "2300",
        "SubscriptionPackageCode": "",
        "SubscriptionPackageName": "体验版",
        "IsPaidUser": False,
    },
}

RESOURCE_BODY = {
    "code": 0,
    "data": {
        "Response": {
            "Data": {
                "TotalDosage": 2300,
                "Accounts": [
                    {
                        "PackageCode": "TCACA_code_030_BjSt89qTvr",
                        "CapacityRemain": 1500,
                        "CapacitySize": 1500,
                        "CycleCapacityRemain": 1500,
                        "CycleEndTime": "2027-01-15 15:26:31",
                    },
                    {
                        "PackageCode": "TCACA_code_007_nzdH5h4Nl0",
                        "CapacityRemain": 100,
                        "CapacitySize": 100,
                        "CycleCapacityRemain": 100,
                        "CycleEndTime": "2027-01-15 15:40:24",
                    },
                    {
                        "PackageCode": "TCACA_code_007_nzdH5h4Nl0",
                        "CapacityRemain": 100,
                        "CapacitySize": 100,
                        "CycleCapacityRemain": 100,
                        "CycleEndTime": "2027-01-16 16:19:27",
                    },
                    {
                        "PackageCode": "TCACA_code_007_nzdH5h4Nl0",
                        "CapacityRemain": 100,
                        "CapacitySize": 100,
                        "CycleCapacityRemain": 100,
                        "CycleEndTime": "2027-01-17 01:41:15",
                    },
                    {
                        "PackageCode": "TCACA_code_008_cfWoLwvjU4",
                        "CapacityRemain": 500,
                        "CapacitySize": 500,
                        "CycleCapacityRemain": 500,
                        "CycleEndTime": "2026-12-31 23:59:59",
                    },
                ],
            }
        }
    },
}


def _shanghai_ts(text: str) -> int:
    moment = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    return int(moment.replace(tzinfo=timezone.utc).timestamp()) - 8 * 3600


class Capture:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []


def _transport(
    status: int,
    *,
    json_body=None,
    headers=None,
    capture: Capture | None = None,
    always_status: int | None = None,
    resource_status: int = 200,
    resource_body=None,
):
    def handler(request: httpx.Request) -> httpx.Response:
        if capture is not None:
            capture.requests.append(request)
        if request.url.path.endswith("/get-user-resource"):
            return httpx.Response(resource_status, json=resource_body or {})
        code = always_status if always_status is not None else status
        return httpx.Response(code, json=json_body, headers=headers)

    return httpx.MockTransport(handler)


def test_balance_200_uses_total_credits_and_buckets():
    capture = Capture()
    result = wb.balance(
        "workbuddy_cn",
        AUTH,
        transport=_transport(
            200,
            json_body=BALANCE_BODY,
            resource_body=RESOURCE_BODY,
            capture=capture,
        ),
    )
    assert result.outcome == "SUCCESS"
    assert result.remaining == Decimal("2300")
    assert result.total == Decimal("2300")
    assert result.completeness == "EXACT"
    assert abs(result.observed_at - now_ts()) <= 5

    assert len(result.buckets) == 5
    by_expiry = {bucket.expires_at: bucket for bucket in result.buckets}
    assert by_expiry[_shanghai_ts("2027-01-15 15:26:31")].remaining == Decimal("1500")
    assert by_expiry[_shanghai_ts("2026-12-31 23:59:59")].remaining == Decimal("500")
    for text in ("2027-01-15 15:40:24", "2027-01-16 16:19:27", "2027-01-17 01:41:15"):
        bucket = by_expiry[_shanghai_ts(text)]
        assert bucket.remaining == Decimal("100")
        assert bucket.remote_key == "TCACA_code_007_nzdH5h4Nl0"
    assert sum(bucket.remaining for bucket in result.buckets) == Decimal("2300")

    assert [request.url.path for request in capture.requests] == [
        "/billing/meter/get-user-resource-summary",
        "/v2/billing/meter/get-user-resource",
    ]
    request = capture.requests[0]
    assert request.method == "POST"
    assert request.headers["authorization"] == "Bearer tok-secret-value"
    assert request.headers["x-user-id"] == "user-123456789"
    assert request.headers["x-domain"] == "www.codebuddy.cn"
    assert request.headers["accept-language"] == "zh"
    assert request.headers["user-agent"] == "WorkBuddy"
    assert request.content == b"{}"


def test_balance_missing_total_credits_is_drift_not_package_sum():
    body = {"code": 0, "data": {"Packages": BALANCE_BODY["data"]["Packages"]}}
    result = wb.balance("workbuddy_cn", AUTH, transport=_transport(200, json_body=body))
    assert result.outcome == "DRIFT"
    assert result.remaining is None


def test_balance_drift_when_no_usable_fields():
    for body in (
        {"code": 0, "data": {}},
        {"code": 0, "data": {"Packages": []}},
        {"code": 0.0},
        {"code": 0, "msg": "OK"},
        {"code": 0, "data": {"TotalCredits": "not-a-number", "Packages": []}},
    ):
        result = wb.balance("workbuddy_cn", AUTH, transport=_transport(200, json_body=body))
        assert result.outcome == "DRIFT", body


def test_resource_failure_keeps_balance_without_guessed_expiry():
    for resource_status in (401, 403, 500):
        result = wb.balance(
            "workbuddy_cn",
            AUTH,
            transport=_transport(
                200,
                json_body=BALANCE_BODY,
                resource_status=resource_status,
            ),
        )
        assert result.outcome == "SUCCESS"
        assert result.remaining == Decimal("2300")
        assert len(result.buckets) == 3
        assert all(bucket.expires_at is None for bucket in result.buckets)


def test_balance_auth_permission_rate_limit_and_5xx():
    assert (
        wb.balance("workbuddy_cn", AUTH, transport=_transport(401, json_body={})).outcome
        == "AUTH_REQUIRED"
    )
    assert (
        wb.balance("workbuddy_cn", AUTH, transport=_transport(403, json_body={})).outcome
        == "NEEDS_HUMAN"
    )
    limited = wb.balance(
        "workbuddy_cn",
        AUTH,
        transport=_transport(429, json_body={}, headers={"Retry-After": "45"}),
    )
    assert limited.outcome == "RETRY_WAIT"
    assert limited.retry_after == 45
    count = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        count["n"] += 1
        return httpx.Response(503, json={})

    retry = wb.balance("workbuddy_cn", AUTH, transport=httpx.MockTransport(handler))
    assert retry.outcome == "RETRY_WAIT"
    assert count["n"] == wb.BALANCE_RETRIES + 1


def test_balance_business_error_needs_human():
    result = wb.balance(
        "workbuddy_cn",
        AUTH,
        transport=_transport(200, json_body={"code": 500123, "msg": "billing error"}),
    )
    assert result.outcome == "NEEDS_HUMAN"


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/billing/meter/get-user-resource-summary",
        "http://copilot.tencent.com/billing/meter/get-user-resource-summary",
        "https://copilot.tencent.com.evil.example/billing/meter/get-user-resource-summary",
    ],
)
def test_balance_rejects_non_whitelisted_hosts(url):
    with pytest.raises(wb.HostNotAllowed):
        wb.balance("workbuddy_cn", AUTH, url=url)


def test_12153_maps_to_auth_required_on_every_read_path():
    body = {"code": 12153, "msg": "session expired"}
    assert wb.interpret_status(httpx.Response(200, json=body)).outcome == "AUTH_REQUIRED"
    assert wb.interpret_claim(httpx.Response(200, json=body)).outcome == "AUTH_REQUIRED"
    assert (
        wb.balance(
            "workbuddy_cn",
            AUTH,
            transport=_transport(200, json_body=body),
        ).outcome
        == "AUTH_REQUIRED"
    )
    refreshed = wb.refresh(
        "workbuddy_cn",
        AUTH,
        transport=_transport(200, json_body=body),
    )
    assert refreshed.outcome == "AUTH_REQUIRED"


def test_domain_region_mapping_keeps_global_disabled():
    assert wb.region_for_domain("www.codebuddy.cn") == "CN"
    assert wb.region_for_domain("copilot.tencent.com") == "CN"
    assert wb.region_for_domain(None) == "CN"
    assert wb.region_for_domain("example.com") == "CN"
    assert wb.region_for_domain("www.workbuddy.ai") == "GLOBAL"
    assert wb.region_for_domain("workbuddy.ai") == "GLOBAL"
    with pytest.raises(UnsupportedOperation):
        wb.resolve_host("www.workbuddy.ai")
    assert wb.resolve_host("www.codebuddy.cn") == wb.HOST


def test_balance_platform_and_no_token_leak():
    with pytest.raises(UnsupportedOperation):
        wb.balance("minimax_cn", AUTH)
    result = wb.balance("workbuddy_cn", AUTH, transport=_transport(403, json_body={}))
    assert "tok-secret-value" not in repr(result)
    assert "tok-secret-value" not in (result.safe_reason or "")
