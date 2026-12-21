"""Adapter contracts and normalized result objects.

Adapters never touch the database, never retry, never schedule and never manage
sessions. Only real platform adapters are active; a platform without one is
never silently replaced by a synthetic result.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol, runtime_checkable

from ..core.errors import UnsupportedOperation


@dataclass(frozen=True)
class Status:
    eligible: bool | None
    claimable: bool | None
    claimed_today: bool | None
    activity_id: str | None = None


@dataclass(frozen=True)
class Bucket:
    label: str
    remaining: Decimal | None
    total: Decimal | None = None
    expires_at: int | None = None
    remote_key: str | None = None


@dataclass(frozen=True)
class Balance:
    unit: str
    remaining: Decimal | None
    observed_at: int
    completeness: str = "EXACT"
    total: Decimal | None = None
    buckets: tuple[Bucket, ...] = ()


@dataclass(frozen=True)
class ClaimReceipt:
    receipt_id: str
    amount: Decimal
    unit: str


@dataclass(frozen=True)
class AdapterContext:
    account_id: str
    platform_id: str
    label: str
    trace_id: str
    business_date: str
    timezone_name: str
    mode: str = "LIVE"
    deadline_at: int | None = None


@dataclass
class ManualOnlyAdapter:
    """Placeholder that refuses every operation for human-only platforms."""

    platform_id: str
    reason: str = "该平台仅人工操作，未取得官方集成许可"

    def _fail(self) -> None:
        raise UnsupportedOperation(self.reason)

    def validate(self, ctx: AdapterContext) -> bool:
        self._fail()
        return False

    def checkin_status(self, ctx: AdapterContext) -> Status:
        self._fail()
        raise AssertionError

    def claim(self, ctx: AdapterContext, intent: dict) -> ClaimReceipt:
        self._fail()
        raise AssertionError

    def balance(self, ctx: AdapterContext) -> Balance:
        self._fail()
        raise AssertionError

    def reconcile(self, ctx: AdapterContext, intent: dict) -> str:
        self._fail()
        raise AssertionError

    def scripted_outcome(self, ctx: AdapterContext) -> str:
        self._fail()
        raise AssertionError

    def expected_reward(self, ctx: AdapterContext) -> Decimal | None:
        self._fail()
        raise AssertionError


@runtime_checkable
class PlatformAdapter(Protocol):
    platform_id: str

    def validate(self, ctx: AdapterContext) -> bool: ...

    def checkin_status(self, ctx: AdapterContext) -> Status: ...

    def claim(self, ctx: AdapterContext, intent: dict) -> ClaimReceipt: ...

    def balance(self, ctx: AdapterContext) -> Balance: ...

    def reconcile(self, ctx: AdapterContext, intent: dict) -> str: ...

    def scripted_outcome(self, ctx: AdapterContext) -> str: ...

    def expected_reward(self, ctx: AdapterContext) -> Decimal | None: ...
