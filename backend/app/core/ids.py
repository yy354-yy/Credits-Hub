"""Stable, opaque identifiers.

Trace ids look like ULIDs (26 Crockford base32 characters) so clients can
correlate a request with a job without seeing internal database ids.
"""
from __future__ import annotations

import secrets
import time
import uuid

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def _encode_base32(value: int, length: int) -> str:
    chars = []
    for _ in range(length):
        chars.append(_ALPHABET[value & 31])
        value >>= 5
    return "".join(reversed(chars))


def new_trace_id() -> str:
    millis = int(time.time() * 1000) & ((1 << 48) - 1)
    randomness = secrets.randbits(80)
    return _encode_base32(millis, 10) + _encode_base32(randomness, 16)


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


def new_account_id() -> str:
    return new_id("acct")


def new_job_id() -> str:
    return new_id("job")


def new_reward_id() -> str:
    return new_id("rew")


def new_snapshot_id() -> str:
    return new_id("bal")


def new_outbox_id() -> str:
    return new_id("out")


def new_drift_id() -> str:
    return new_id("drift")


def new_intent_id() -> str:
    return new_id("intent")


def new_announcement_id() -> str:
    return new_id("ann")


def new_channel_id() -> str:
    return new_id("ch")
