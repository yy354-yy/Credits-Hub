from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx

from app.adapters import qoder_real

UTC8 = timezone(timedelta(hours=8))


def _now() -> int:
    return int(datetime(2026, 12, 17, 12, 30, tzinfo=UTC8).timestamp())


class Recorder:
    def __init__(self, routes):
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        for suffix, response in self.routes:
            if request.url.path == suffix:
                return response(request) if callable(response) else response
        return httpx.Response(404, json={})


def test_probe_reads_campaigns_and_marks_claimed():
    now = _now()
    campaigns = {
        "campaigns": [
            {
                "campaignId": "cmp-1",
                "actionType": "CLAIM_BENEFIT",
                "claimStatus": "CLAIMED",
                "startAt": now - 3600,
                "endAt": now + 3600,
                "benefit": {"kind": "CREDITS", "amount": 120},
            }
        ]
    }
    recorder = Recorder(
        [
            ("/api/v1/jobToken/exchange", httpx.Response(200, json={"token": "job-token"})),
            ("/sash/api/v1/me/campaigns", httpx.Response(200, json=campaigns)),
            ("/sash/api/v2/me/usage", httpx.Response(200, json={})),
        ]
    )
    result = qoder_real.probe(
        "qoder_cn", {"access_token": "pat-1"}, httpx.MockTransport(recorder), now=now
    )
    assert result.outcome == "SUCCESS"
    assert result.claimed_today is True
    assert result.total_credits == "120"
    assert result.activity_id == "cmp-1"
    exchange = recorder.requests[0]
    assert exchange.headers["User-Agent"] == "Qoder"
    assert exchange.headers["Cosy-ClientType"] == "5"
    campaigns_request = recorder.requests[1]
    assert campaigns_request.headers["Authorization"] == "Bearer job-token"
    assert campaigns_request.headers["Cosy-ClientType"] == "10"
    assert campaigns_request.url.params.get("forceRefresh") == "true"


def test_probe_claimable_and_trial_eligibility():
    now = _now()
    claimable = {
        "campaigns": [
            {
                "campaignId": "cmp-2",
                "actionType": "CLAIM_BENEFIT",
                "claimStatus": "CLAIMABLE",
                "startAt": now - 60,
                "endAt": now + 3600,
                "benefit": {"kind": "CREDITS", "amount": 50},
            }
        ]
    }
    recorder = Recorder(
        [
            ("/api/v1/jobToken/exchange", httpx.Response(200, json={"token": "job-token"})),
            ("/sash/api/v1/me/campaigns", httpx.Response(200, json=claimable)),
        ]
    )
    result = qoder_real.probe(
        "qoder_cn", {"access_token": "pat-1"}, httpx.MockTransport(recorder), now=now
    )
    assert (result.active, result.claimed_today) == (True, False)

    trial = Recorder(
        [
            ("/api/v1/jobToken/exchange", httpx.Response(200, json={"token": "job-token"})),
            ("/sash/api/v1/me/campaigns", httpx.Response(200, json={"campaigns": []})),
            (
                "/sash/api/v2/me/usage",
                httpx.Response(200, json={"qoderUsage": {"userType": "personal_standard"}}),
            ),
        ]
    )
    result = qoder_real.probe(
        "qoder_cn", {"access_token": "pat-1"}, httpx.MockTransport(trial), now=now
    )
    assert result.outcome == "SUCCESS"
    assert result.eligibility == "INELIGIBLE"
    assert result.active is False
    assert result.safe_reason


def test_probe_before_refresh_window_is_inactive():
    now = int(datetime(2026, 12, 17, 8, 0, tzinfo=UTC8).timestamp())
    recorder = Recorder(
        [
            ("/api/v1/jobToken/exchange", httpx.Response(200, json={"token": "job-token"})),
            ("/sash/api/v1/me/campaigns", httpx.Response(200, json={"campaigns": []})),
        ]
    )
    result = qoder_real.probe(
        "qoder_cn", {"access_token": "pat-1"}, httpx.MockTransport(recorder), now=now
    )
    assert result.outcome == "SUCCESS"
    assert result.active is False
    assert "10:00" in (result.safe_reason or "")


def test_invalid_pat_and_rate_limit():
    unauthorized = Recorder(
        [("/api/v1/jobToken/exchange", httpx.Response(401, json={}))]
    )
    result = qoder_real.probe(
        "qoder_cn", {"access_token": "pat-1"}, httpx.MockTransport(unauthorized), now=_now()
    )
    assert result.outcome == "AUTH_REQUIRED"

    limited = Recorder(
        [
            ("/api/v1/jobToken/exchange", httpx.Response(200, json={"token": "job-token"})),
            ("/sash/api/v1/me/campaigns", httpx.Response(429, json={})),
        ]
    )
    result = qoder_real.probe(
        "qoder_cn", {"access_token": "pat-1"}, httpx.MockTransport(limited), now=_now()
    )
    assert result.outcome == "RETRY_WAIT"
    assert result.retry_after >= 1


def test_claim_sends_empty_body_and_returns_credit():
    now = _now()
    campaigns = {
        "campaigns": [
            {
                "campaignId": "cmp-9",
                "actionType": "CLAIM_BENEFIT",
                "claimStatus": "CLAIMABLE",
                "startAt": now - 60,
                "endAt": now + 3600,
                "benefit": {"kind": "CREDITS", "amount": 80},
            }
        ]
    }
    recorder = Recorder(
        [
            ("/api/v1/jobToken/exchange", httpx.Response(200, json={"token": "job-token"})),
            ("/sash/api/v1/me/campaigns", httpx.Response(200, json=campaigns)),
            (
                "/sash/api/v1/me/campaigns/cmp-9/claim",
                httpx.Response(200, json={"status": "CLAIMED", "benefit": {"amount": 80}}),
            ),
        ]
    )
    result = qoder_real.claim(
        "qoder_cn", {"access_token": "pat-1"}, httpx.MockTransport(recorder), now=now
    )
    assert result.outcome == "SUCCESS"
    assert result.credit == "80"
    assert result.receipt_id == "cmp-9"
    claim_request = recorder.requests[-1]
    assert claim_request.content == b""
    assert claim_request.headers["Content-Type"] == "application/json"


def test_claim_replay_is_already():
    now = _now()
    campaigns = {
        "campaigns": [
            {
                "campaignId": "cmp-9",
                "actionType": "CLAIM_BENEFIT",
                "claimStatus": "CLAIMABLE",
                "startAt": now - 60,
                "endAt": now + 3600,
                "benefit": {"kind": "CREDITS", "amount": 80},
            }
        ]
    }
    recorder = Recorder(
        [
            ("/api/v1/jobToken/exchange", httpx.Response(200, json={"token": "job-token"})),
            ("/sash/api/v1/me/campaigns", httpx.Response(200, json=campaigns)),
            (
                "/sash/api/v1/me/campaigns/cmp-9/claim",
                httpx.Response(200, json={"status": "CLAIMED", "replayed": True}),
            ),
        ]
    )
    result = qoder_real.claim(
        "qoder_cn", {"access_token": "pat-1"}, httpx.MockTransport(recorder), now=now
    )
    assert result.outcome == "ALREADY"


def test_exchange_400_bad_request_is_rejected_token():
    """实测上游对假 PAT 回 400 BadRequest（不是 401），必须归成令牌无效。"""
    recorder = Recorder(
        [
            (
                "/api/v1/jobToken/exchange",
                httpx.Response(400, json={"errorCode": "BadRequest", "errorMessage": "Bad request"}),
            )
        ]
    )
    transport = httpx.MockTransport(recorder)
    try:
        qoder_real.fetch_account("bad-pat", transport)
        raise AssertionError("400 应该被当成令牌无效")
    except qoder_real.AuthRejected:
        pass
    except qoder_real.UpstreamError as exc:  # pragma: no cover - 回归时才走到
        raise AssertionError(f"400 被误判成上游故障: {exc.message}") from exc


def test_exchange_and_userinfo_400_on_intl_land_as_auth_rejected():
    """换到了 jobToken 但 userinfo 回 400 TOKEN_INVALID，同样是令牌问题。"""
    recorder = Recorder(
        [
            ("/api/v1/jobToken/exchange", httpx.Response(200, json={"token": "job-token"})),
            (
                "/api/v1/userinfo",
                httpx.Response(400, json={"code": "TOKEN_INVALID", "message": "invalid token"}),
            ),
        ]
    )
    transport = httpx.MockTransport(recorder)
    try:
        qoder_real.fetch_account("pat-1", transport, base=qoder_real.INTL_BASE)
        raise AssertionError("userinfo 400 应该被当成令牌无效")
    except qoder_real.AuthRejected:
        pass
    assert recorder.requests[0].url.host == "openapi.qoder.sh"


def test_exchange_5xx_stays_upstream_error():
    recorder = Recorder([("/api/v1/jobToken/exchange", httpx.Response(503, json={}))])
    try:
        qoder_real.fetch_account("any-pat", httpx.MockTransport(recorder))
        raise AssertionError("5xx 不该被当成令牌问题")
    except qoder_real.UpstreamError as exc:
        assert exc.status == 503


# 2026-12-18 用真实 PAT 抓到的 /sash/api/v2/me/usage 原文（截取关键字段），
# 余额就藏在 qoderUsage.userQuota 里。
REAL_USAGE = {
    "displayMode": "qoder",
    "qoderUsage": {
        "userType": "personal_standard",
        "usageType": "credits",
        "totalUsagePercentage": 0,
        "isQuotaExceeded": True,
        "userQuota": {"total": 0, "used": 0, "remaining": 0, "percentage": 0, "unit": "credits"},
        "isPlanQuotaProrated": False,
    },
}


def test_balance_reads_user_quota_exactly():
    recorder = Recorder(
        [
            ("/api/v1/jobToken/exchange", httpx.Response(200, json={"token": "job-token"})),
            ("/sash/api/v2/me/usage", httpx.Response(200, json=REAL_USAGE)),
        ]
    )
    result = qoder_real.balance(
        "qoder_cn", {"access_token": "pat-1"}, httpx.MockTransport(recorder)
    )
    assert result.outcome == "SUCCESS"
    assert str(result.remaining) == "0"
    assert str(result.total) == "0"
    assert result.unit == "qoder_credits"
    assert result.completeness == "EXACT"  # 字段是实名实测出来的，不是猜的
    assert result.observed_at
    assert "额度已用尽" in (result.safe_reason or "")
    # 走的是 SASH 那套头
    usage_request = recorder.requests[-1]
    assert usage_request.headers["Authorization"] == "Bearer job-token"
    assert usage_request.headers["Cosy-ClientType"] == "10"


def test_balance_keeps_numbers_when_quota_has_them():
    usage = {
        "qoderUsage": {
            "userType": "personal_pro",
            "userQuota": {"total": 2000, "used": 740, "remaining": 1260, "unit": "credits"},
        }
    }
    recorder = Recorder(
        [
            ("/api/v1/jobToken/exchange", httpx.Response(200, json={"token": "job-token"})),
            ("/sash/api/v2/me/usage", httpx.Response(200, json=usage)),
        ]
    )
    result = qoder_real.balance(
        "qoder_cn", {"access_token": "pat-1"}, httpx.MockTransport(recorder)
    )
    assert result.outcome == "SUCCESS"
    assert str(result.remaining) == "1260"
    assert str(result.total) == "2000"
    assert result.safe_reason is None


def test_balance_never_invents_numbers():
    unknown = {"qoderUsage": {"userType": "personal_pro"}}
    recorder = Recorder(
        [
            ("/api/v1/jobToken/exchange", httpx.Response(200, json={"token": "job-token"})),
            ("/sash/api/v2/me/usage", httpx.Response(200, json=unknown)),
        ]
    )
    result = qoder_real.balance(
        "qoder_cn", {"access_token": "pat-1"}, httpx.MockTransport(recorder)
    )
    assert result.outcome == "NEEDS_HUMAN"
    assert result.remaining is None

    rejected = Recorder(
        [
            ("/api/v1/jobToken/exchange", httpx.Response(200, json={"token": "job-token"})),
            ("/sash/api/v2/me/usage", httpx.Response(401, json={"code": "TOKEN_INVALID"})),
        ]
    )
    auth = qoder_real.balance(
        "qoder_intl", {"access_token": "pat-1"}, httpx.MockTransport(rejected)
    )
    assert auth.outcome == "AUTH_REQUIRED"
    assert "Qoder 国际版" in (auth.safe_reason or "")
    assert qoder_real.supports_balance() is True


