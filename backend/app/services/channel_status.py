"""Channel status for the console (items 16-20).

The owner wants the channel-status surface to answer only two questions:
"which forwardable channels are usable right now?" and "which model names does
each one offer?". Account details (pool roster, per-account call counts, etc.)
are intentionally no longer returned.

Proxyability comes from ``manifest.PROXYABLE_PLATFORM_IDS``. ``workbuddy_cn``
is not proxyable by owner instruction, so it never appears here; ``workbuddy_intl``
is exposed by owner request. A newly added provider enters the list automatically
once it is marked proxyable in the manifest and has at least one usable account.

Model discovery
---------------
Existing lanes try to read the model list from the upstream API when real
traffic is enabled (``HUB_LIVE_ENABLED=true``); zhima_cn has a verified model
endpoint. The result is cached in the ``settings`` table for a short TTL. When
the upstream list cannot be fetched (live disabled, network error, empty list,
missing credential, or a lane without a known model endpoint), the fallback
chain is: fresh cache -> static/config list (``LANE_MODELS`` or the manifest)
-> expired cache -> empty list. Upstream failures never fail the request.
"""
from __future__ import annotations

from typing import Any

from ..adapters import manifest
from ..core.clock import now_ts
from ..db import repositories as repo
from . import credentials, zhima_lane
from . import gateway as lanes

MODEL_CACHE_PREFIX = "channel_models:"
MODEL_CACHE_TTL_SECONDS = 300


def _cache_key(channel: str) -> str:
    return MODEL_CACHE_PREFIX + channel


def _read_cache(db, channel: str) -> dict[str, Any] | None:
    with db.read() as conn:
        value = repo.get_setting(conn, _cache_key(channel), None)
    return value if isinstance(value, dict) else None


def _write_cache(db, channel: str, models: list[str], source: str) -> None:
    with db.write() as conn:
        repo.set_setting(
            conn,
            _cache_key(channel),
            {"models": list(models), "source": source, "fetched_at": now_ts()},
        )


def _load_first_credential(db, cipher, account: dict[str, Any]) -> dict[str, Any] | None:
    if cipher is None:
        return None
    try:
        with db.read() as conn:
            return credentials.load_cli_auth(conn, cipher, account)
    except Exception:  # noqa: BLE001 - discovery must never break status
        return None


def _fetch_upstream_models(
    channel: str, account: dict[str, Any], record: dict[str, Any]
) -> list[str]:
    """Best-effort upstream model list. Only verified endpoints are called."""
    token = record.get("access_token") or record.get("token")
    if not token:
        return []
    if channel == "zhima":
        # Verified endpoints: /copilot/providers/models/all, /models?modelType=llm
        return list(zhima_lane.models(str(token)))
    # workbuddy/minimax/trae have no verified public model-list endpoint in the
    # upstream contract, so they fall back to the configured static list.
    return []


def models_for_channel(
    db,
    settings,
    cipher,
    channel: str,
    accounts: list[dict[str, Any]],
    *,
    refresh: bool = False,
    configured_models: list[str] | None = None,
    model_fetcher=None,
) -> tuple[list[str], str, str | None]:
    """Return ``(models, models_status, models_error)`` for one usable channel.

    ``models_status`` is one of ``upstream``/``cached``/``static``/``unavailable``.
    ``models_error`` is a sanitized reason only when models are unavailable;
    raw upstream exceptions (which could contain URLs/tokens) are never exposed.
    """
    now = now_ts()
    cached = _read_cache(db, channel)
    if not refresh and cached:
        models = list(cached.get("models") or [])
        fetched_at = int(cached.get("fetched_at") or 0)
        if models and now - fetched_at < MODEL_CACHE_TTL_SECONDS:
            return models, "cached", None

    reason = "未启用实时模式，未获取到上游模型列表"
    if getattr(settings, "live_enabled", False) and accounts:
        reason = "缺少上游凭据，未获取到上游模型列表"
        for account in accounts:
            record = _load_first_credential(db, cipher, account)
            if not record:
                continue
            reason = "未获取到上游模型列表"
            try:
                fetcher = model_fetcher or _fetch_upstream_models
                fetched = fetcher(channel, account, record)
            except Exception:  # noqa: BLE001 - fall back without failing status
                fetched = []
            fetched = [str(name) for name in fetched if str(name).strip()]
            if fetched:
                _write_cache(db, channel, fetched, "upstream")
                return fetched, "upstream", None
            reason = "未获取到上游模型列表"
    elif not accounts:
        reason = "没有可用账号，未获取到上游模型列表"

    # Stale cache (fresh cache was already returned above) is preferred over
    # static configuration and is still reported as "cached".
    if cached:
        models = list(cached.get("models") or [])
        if models:
            return models, "cached", None

    static = list(lanes.LANE_MODELS.get(channel) or configured_models or [])
    if static:
        return static, "static", None
    return [], "unavailable", reason


def _platform_accounts(db, user_id: int | None, platform_id: str) -> list[dict[str, Any]]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT * FROM accounts WHERE platform_id=? AND archived_at IS NULL "
            "AND enabled=1 AND auth_status='VALID' "
            "AND (owner_user_id=? OR owner_user_id IS NULL) "
            "ORDER BY CASE WHEN owner_user_id=? THEN 0 ELSE 1 END, updated_at DESC, id ASC",
            (platform_id, user_id if user_id is not None else -1,
             user_id if user_id is not None else -1),
        ).fetchall()
    return [dict(row) for row in rows]


def _public_row(
    *,
    channel: str,
    platform_id: str,
    title: str,
    models: list[str],
    models_status: str,
    models_error: str | None,
) -> dict[str, Any]:
    return {
        "channel": channel,
        "platform_id": platform_id,
        "title": title,
        "available": True,
        "models": models,
        "models_status": models_status,
        "models_error": models_error,
    }


def channel_status(
    db,
    settings,
    cipher=None,
    *,
    user_id: int | None = None,
    own_details_only: bool = False,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """Available proxyable channels only, with model names and no account data."""
    out: list[dict[str, Any]] = []
    lanes_by_platform: dict[str, list[str]] = {}
    for channel, platform_id in lanes.LANE_PLATFORM.items():
        if not manifest.is_proxyable(platform_id):
            continue
        lanes_by_platform.setdefault(platform_id, []).append(channel)

    for platform in manifest.PLATFORMS:
        platform_id = platform["platform_id"]
        if not manifest.is_proxyable(platform_id):
            continue
        channel_names = lanes_by_platform.get(platform_id)
        if channel_names:
            for channel in channel_names:
                # Availability uses the same pool as routing: own accounts
                # first, shared accounts as fallback. No roster is returned.
                pool = lanes.pool_accounts(db, user_id, channel)
                if not pool:
                    continue
                models, models_status, models_error = models_for_channel(
                    db, settings, cipher, channel, pool, refresh=refresh
                )
                out.append(
                    _public_row(
                        channel=channel,
                        platform_id=platform_id,
                        title=lanes.LANE_TITLE.get(channel, channel),
                        models=models,
                        models_status=models_status,
                        models_error=models_error,
                    )
                )
            continue

        # New proxyable provider without a dedicated lane implementation yet:
        # expose it only when it actually has a usable account, with its
        # configured model list (empty until the manifest/upstream supplies one).
        pool = _platform_accounts(db, user_id, platform_id)
        if not pool:
            continue
        models, models_status, models_error = models_for_channel(
            db,
            settings,
            cipher,
            platform_id,
            pool,
            refresh=refresh,
            configured_models=list(platform.get("models") or []),
        )
        out.append(
            _public_row(
                channel=platform_id,
                platform_id=platform_id,
                title=platform["display_name"],
                models=models,
                models_status=models_status,
                models_error=models_error,
            )
        )
    return out


def public_channels(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The API response keeps exactly the agreed channel-status fields."""
    return [
        {
            "channel": row["channel"],
            "platform_id": row["platform_id"],
            "title": row["title"],
            "available": True,
            "models": list(row.get("models") or []),
            "models_status": row.get("models_status", "unavailable"),
            "models_error": row.get("models_error"),
        }
        for row in rows
    ]
