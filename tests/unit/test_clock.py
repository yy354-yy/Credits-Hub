from datetime import datetime, timezone

from app.core.clock import (
    business_date,
    from_iso,
    next_schedule_run,
    now_ts,
    to_iso,
    window_bounds,
)


def test_iso_roundtrip_is_utc_z():
    ts = 1_765_000_000
    text = to_iso(ts)
    assert text.endswith("Z")
    assert from_iso(text) == ts


def test_business_date_uses_account_timezone():
    # 2026-12-16T17:30Z is already 2026-12-17 in Asia/Shanghai
    instant = int(datetime(2026, 12, 16, 17, 30, tzinfo=timezone.utc).timestamp())
    assert business_date(instant, "UTC") == "2026-12-16"
    assert business_date(instant, "Asia/Shanghai") == "2026-12-17"
    assert business_date(instant, "America/New_York") == "2026-12-16"


def test_next_schedule_run_today_or_tomorrow():
    # 2026-12-16 01:00 UTC == 09:00 Asia/Shanghai
    base = int(datetime(2026, 12, 16, 1, 0, tzinfo=timezone.utc).timestamp())
    upcoming = next_schedule_run(
        timezone_name="Asia/Shanghai",
        local_time="10:20",
        fallback_time="13:40",
        window_start="08:00",
        window_end="23:00",
        enabled=True,
        base_ts=base,
    )
    assert to_iso(upcoming) == "2026-12-16T02:20:00Z"

    disabled = next_schedule_run(
        timezone_name="Asia/Shanghai",
        local_time="10:20",
        fallback_time=None,
        window_start="08:00",
        window_end="23:00",
        enabled=False,
        base_ts=base,
    )
    assert disabled is None


def test_window_bounds_same_day():
    start, end = window_bounds("2026-12-16", "Asia/Shanghai", "08:00", "23:00")
    assert to_iso(start) == "2026-12-16T00:00:00Z"
    assert to_iso(end) == "2026-12-16T15:00:00Z"
