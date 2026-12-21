"""UTC clock, ISO-8601 formatting and business-date helpers.

Database timestamps are integer epoch seconds (UTC). API timestamps are
`YYYY-MM-DDTHH:MM:SSZ`. Business dates are computed in the account's IANA
timezone, never from the server's UTC date.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc


def now() -> datetime:
    return datetime.now(UTC)


def now_ts() -> int:
    return int(now().timestamp())


def ts(dt: datetime) -> int:
    if dt.tzinfo is None:
        raise ValueError("naive datetime is not allowed")
    return int(dt.timestamp())


def to_iso(ts_value: int | None) -> str | None:
    if ts_value is None:
        return None
    return datetime.fromtimestamp(int(ts_value), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_iso(value: str) -> int:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return ts(parsed)


def parse_date(value: str) -> str:
    """Validate a YYYY-MM-DD string and return it unchanged."""
    datetime.strptime(value, "%Y-%m-%d")
    return value


def local_now(tz_name: str) -> datetime:
    return now().astimezone(ZoneInfo(tz_name))


def business_date(ts_value: int, tz_name: str) -> str:
    return datetime.fromtimestamp(int(ts_value), ZoneInfo(tz_name)).date().isoformat()


def today_in(tz_name: str) -> str:
    return now().astimezone(ZoneInfo(tz_name)).date().isoformat()


def parse_hhmm(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def next_schedule_run(
    *,
    timezone_name: str,
    local_time: str,
    fallback_time: str | None,
    window_start: str,
    window_end: str,
    enabled: bool,
    base_ts: int | None = None,
) -> int | None:
    """Next occurrence of local_time (or fallback_time) inside the window.

    Only today's remaining window and tomorrow are considered; DST-safe via
    ZoneInfo. Returns epoch seconds or None when disabled / no window.
    """
    if not enabled:
        return None
    tz = ZoneInfo(timezone_name)
    reference = datetime.fromtimestamp(base_ts if base_ts is not None else now_ts(), tz)
    start = parse_hhmm(window_start)
    end = parse_hhmm(window_end)
    candidates: list[time] = [parse_hhmm(local_time)]
    if fallback_time:
        candidates.append(parse_hhmm(fallback_time))

    for day_offset in (0, 1, 2):
        day = (reference + timedelta(days=day_offset)).date()
        for candidate in sorted(candidates):
            if not (start <= candidate < end):
                continue
            local_dt = datetime.combine(day, candidate, tzinfo=tz)
            if local_dt > reference:
                return ts(local_dt)
    return None


def window_bounds(date_str: str, tz_name: str, window_start: str, window_end: str) -> tuple[int, int]:
    tz = ZoneInfo(tz_name)
    day = datetime.strptime(date_str, "%Y-%m-%d").date()
    start = datetime.combine(day, parse_hhmm(window_start), tzinfo=tz)
    end = datetime.combine(day, parse_hhmm(window_end), tzinfo=tz)
    return ts(start), ts(end)
