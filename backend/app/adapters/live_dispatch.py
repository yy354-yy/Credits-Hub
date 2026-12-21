"""Dispatch real platform operations to their adapter module.

The executor only knows a readonly/check-in operation and a ``platform_id``;
provider-specific headers, hosts and failure codes stay in the adapter modules.
Adding a provider means adding its module here and its manifest entry.
"""
from __future__ import annotations

from ..core.errors import UnsupportedOperation
from . import (
    minimax_intl,
    minimax_real,
    qoder_real,
    sensenova_real,
    trae_real,
    workbuddy_real,
    api_credits,
    xfyun_real,
)

_MODULES = {
    **dict.fromkeys(api_credits.PLATFORMS, api_credits),
    workbuddy_real.PLATFORM_ID: workbuddy_real,
    workbuddy_real.INTL_PLATFORM_ID: workbuddy_real,
    qoder_real.PLATFORM_ID: qoder_real,
    # 国际版复用同一套 Qoder 流程，主机在模块内按 platform_id 选。
    qoder_real.INTL_PLATFORM_ID: qoder_real,
    trae_real.PLATFORM_ID: trae_real,
    minimax_real.PLATFORM_ID: minimax_real,
    minimax_intl.PLATFORM_ID: minimax_intl,
    xfyun_real.PLATFORM_ID: xfyun_real,
    sensenova_real.PLATFORM_ID: sensenova_real,
}

REAL_PLATFORM_IDS: tuple[str, ...] = tuple(_MODULES)


def module_for(platform_id: str):
    module = _MODULES.get(platform_id)
    if module is None:
        raise UnsupportedOperation("该平台尚未接入真实接口")
    return module


def supports_balance(platform_id: str) -> bool:
    module = _MODULES.get(platform_id)
    if module is None:
        return False
    checker = getattr(module, "supports_balance", None)
    if checker is None:
        # WorkBuddy predates the M21 helper; it always has a balance reader.
        return True
    return bool(checker())


def probe(platform_id: str, auth: dict, transport=None, *, now: int | None = None):
    module = module_for(platform_id)
    if platform_id == workbuddy_real.INTL_PLATFORM_ID:
        return module.probe(platform_id, auth, transport=transport)
    if module is workbuddy_real:
        return module.probe(platform_id, auth)
    return module.probe(platform_id, auth, transport, now=now)


def claim(platform_id: str, auth: dict, transport=None, *, now: int | None = None):
    module = module_for(platform_id)
    if platform_id == workbuddy_real.INTL_PLATFORM_ID:
        return module.claim(platform_id, auth, transport=transport)
    if module is workbuddy_real:
        return module.claim(platform_id, auth)
    return module.claim(platform_id, auth, transport, now=now)


def balance(platform_id: str, auth: dict, transport=None):
    module = module_for(platform_id)
    if not supports_balance(platform_id):
        raise UnsupportedOperation("该平台未接入余额查询")
    if platform_id == workbuddy_real.INTL_PLATFORM_ID:
        return module.balance(platform_id, auth, transport=transport)
    if module is workbuddy_real:
        return module.balance(platform_id, auth)
    return module.balance(platform_id, auth, transport)


def refresh(platform_id: str, auth: dict, transport=None):
    module = _MODULES.get(platform_id)
    if module is None:
        return None
    refresher = getattr(module, "refresh", None)
    if refresher is None:
        return None
    if module is minimax_real:
        # MiniMax rotates its refresh token; its signature is refresh(record).
        return refresher(auth, transport)
    return refresher(platform_id, auth, transport)
