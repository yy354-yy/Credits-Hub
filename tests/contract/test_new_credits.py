import json
from decimal import Decimal

import httpx
import pytest

from app.adapters import api_credits
from app.core.clock import now_ts, today_in
from app.db import repositories as repo
from app.services import provider_login


@pytest.mark.parametrize("platform", ["deepseek", "openrouter"])
def test_login_read_and_failed_rotation(authed, platform):
    key = "sk-test-key-1234"
    payload = key if platform == "deepseek" else json.dumps({"code": "approved", "verifier": "v"*43})
    def reply(request):
        if request.method == "POST":
            assert request.url.path == "/api/v1/auth/keys"
            assert json.loads(request.content)["code_verifier"] == "v"*43
            return httpx.Response(200, json={"key": key})
        assert request.headers["Authorization"] == "Bearer " + key
        if platform == "deepseek":
            assert request.url.path == "/user/balance"
            return httpx.Response(200, json={"balance_infos": [
                {"currency": "USD", "total_balance": "100"},
                {"currency": "CNY", "total_balance": "2.45"}]})
        assert request.url.path == "/api/v1/key"
        return httpx.Response(200, json={"data": {"limit": 10, "limit_remaining": 2.45}})

    state = authed.app.state
    def login(transport, account=None):
        return provider_login.create(state.db, state.cipher, platform_id=platform,
            method="IMPORT", region="GLOBAL" if platform == "openrouter" else "CN",
            payload={"auth_json": payload}, transport=transport, bound_account_id=account)
    result = login(httpx.MockTransport(reply))
    assert result["state"] == "AUTHORIZED", result
    assert key not in str(result)
    reading = api_credits.balance(platform, {"access_token":key}, httpx.MockTransport(reply))
    assert reading.remaining == Decimal("2.45")
    failed = login(httpx.MockTransport(lambda r: httpx.Response(401)), result["account"]["id"])
    assert failed["state"] == "FAILED"
    assert key not in str(failed)


def test_unlimited_key_does_not_invent_a_balance():
    response = httpx.Response(200, json={"data": {"limit": None, "limit_remaining": None}})
    result = api_credits.balance("openrouter", {"access_token":"test"}, httpx.MockTransport(lambda r: response))
    assert result.remaining is None and result.outcome == "SUCCESS"


def test_rewards_once_per_account_day(authed):
    with authed.app.state.db.write() as conn:
        account = conn.execute("SELECT id FROM accounts LIMIT 1").fetchone()["id"]
        date = today_in(str(repo.get_setting(conn, "app.timezone", "Asia/Shanghai")))
        reward = {"amount": "25", "unit": "points"}
        for i, state in enumerate(("SUCCESS", "ALREADY", "FAILED")):
            repo.create_job(conn, job_id=f"trend-{i}", account_id=account, operation="CHECKIN",
                business_date=date, dedup_key=f"trend-{i}", source="MANUAL", state=state,
                due_at=now_ts(), deadline_at=now_ts()+3600, trace_id="test",
                result_json=json.dumps({"reward": reward if i == 0 else {"amount":"0", "unit":"points"}}))
    data = authed.get("/api/v1/summary/credits", params={"account_id":account}).json()
    assert data["checkins"] == [{"date":date, "reward":reward}]
    assert len(data["recent"]) == 3


def test_deepseek_usd_only():
    response = httpx.Response(200, json={"balance_infos": [{"currency":"USD","total_balance":"9.01"}]})
    result = api_credits.balance("deepseek", {"access_token":"test"}, httpx.MockTransport(lambda r: response))
    assert result.unit == "USD" and result.remaining == Decimal("9.01")
