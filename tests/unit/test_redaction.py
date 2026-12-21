from app.core.redaction import mask_id, redact_text, safe_log_fields


def test_redact_text_strips_tokens_cookies_and_url_queries():
    raw = (
        "GET https://agent.minimax.cn/api?token=abc123&timezone_id=Asia/Shanghai "
        "Authorization: Bearer super-secret-token-value "
        "Cookie: hub_session=abcdef123456; other=1 password=hunter2 "
        + "A" * 60
    )
    cleaned = redact_text(raw)
    assert "abc123" not in cleaned
    assert "super-secret-token-value" not in cleaned
    assert "hub_session=abcdef" not in cleaned
    assert "hunter2" not in cleaned
    assert "A" * 60 not in cleaned
    assert "agent.minimax.cn" in cleaned


def test_redact_text_is_bounded():
    assert len(redact_text("x" * 1000, max_length=50)) <= 51


def test_safe_log_fields_whitelists_and_masks_ids():
    fields = {
        "trace_id": "01ABC",
        "method": "POST",
        "path": "/api/v1/jobs/checkin?debug=1",
        "status": 202,
        "account_id": "acct-1234567890abcdef",
        "job_id": "job-1234567890abcdef",
        "token": "should-not-appear",
        "password": "nope",
        "raw_response": "{secret}",
    }
    safe = safe_log_fields(fields)
    assert set(safe) == {"trace_id", "method", "path", "status", "account_id", "job_id"}
    assert "debug" not in safe["path"]
    assert safe["account_id"].startswith("acct-1")
    assert "34567890abcdef" not in safe["account_id"]
    assert "should-not-appear" not in str(safe)
    assert "nope" not in str(safe)


def test_mask_id_short_values():
    assert mask_id("abc") == "abc…"
    assert mask_id(None) is None
