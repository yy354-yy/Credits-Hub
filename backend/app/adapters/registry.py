"""Explicit adapter registry for the live-only backend.

There is no synthetic adapter. WorkBuddy's real adapter is constructed per
account because it needs that account's decrypted credential, so it is not a
singleton here. Manual-only platforms get a refusing adapter; every other
platform resolves to "not integrated" instead of making startup fail.
"""
from __future__ import annotations

from ..core.errors import UnsupportedOperation
from .base import ManualOnlyAdapter, PlatformAdapter
from .manifest import NOT_INTEGRATED_REASON, PLATFORM_BY_ID


class AdapterRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, PlatformAdapter] = {}
        for platform_id, manifest in PLATFORM_BY_ID.items():
            if manifest["manual_only"]:
                self._adapters[platform_id] = ManualOnlyAdapter(
                    platform_id, manifest["disabled_reason"]
                )

    def get(self, platform_id: str) -> PlatformAdapter:
        adapter = self._adapters.get(platform_id)
        if adapter is None:
            raise UnsupportedOperation(NOT_INTEGRATED_REASON)
        return adapter

    def platform_ids(self) -> tuple[str, ...]:
        return tuple(self._adapters)


registry = AdapterRegistry()


def get_adapter(platform_id: str) -> PlatformAdapter:
    return registry.get(platform_id)
