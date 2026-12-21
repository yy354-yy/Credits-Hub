import httpx
import pytest
from decimal import Decimal
from app.adapters import live_dispatch, workbuddy_real as wb
from app.core.errors import UnsupportedOperation

AUTH = {"domain": "www.workbuddy.ai", "access_token": "mock"}


def test_intl_balance_and_claim():
    paths = []
    def handler(request):
        assert request.url.host == "www.workbuddy.ai"
        paths.append(request.url.path)
        if paths[-1].endswith("daily-checkin"):
            return httpx.Response(200, json={"code": 0, "data": {"credit": 25}})
        rows = [{"Status": 0, "CapacityUnit": "credit", "CapacityRemainPrecise": "250.125", "CapacitySize": 300},
                {"Status": 0, "CapacityUnit": "credits", "CapacityRemain": 100, "CapacitySize": 100}]
        return httpx.Response(200, json={"code": 0, "data": {"Response": {"Data": {
            "Accounts": rows, "TotalCount": 2, "TotalDosage": 998}}}})
    transport = httpx.MockTransport(handler)
    result = live_dispatch.balance(wb.INTL_PLATFORM_ID, AUTH, transport)
    assert result.remaining == Decimal("350.125") and result.total == 400
    assert len(result.buckets) == 2
    claim = live_dispatch.claim(wb.INTL_PLATFORM_ID, AUTH, transport)
    assert claim.outcome == "SUCCESS" and claim.credit == "25"
    assert paths == ["/v2/billing/meter/get-user-resource", "/v2/billing/meter/daily-checkin"]


@pytest.mark.parametrize("action", [wb.probe, wb.balance, wb.claim])
def test_wrong_region(action):
    with pytest.raises(UnsupportedOperation):
        action(wb.INTL_PLATFORM_ID, {"domain":"www.codebuddy.cn"})


def test_incomplete_response():
    result = wb.interpret_intl_balance(httpx.Response(200, json={"data": {"Response": {
        "Data": {"TotalCount": 1, "Accounts": []}}}}))
    assert result.outcome == "DRIFT" and result.remaining is None
