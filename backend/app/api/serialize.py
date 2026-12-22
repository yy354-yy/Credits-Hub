"""Response serializers shared by the API modules."""
from __future__ import annotations

import json
from typing import Any

from ..core.clock import next_schedule_run, to_iso
from ..adapters.manifest import (
    REAL_PLATFORM_IDS,
    disabled_reason,
    is_forwardable,
    login_methods,
    platform_category,
)


def platform_out(row: dict, account_count: int) -> dict[str, Any]:
    integrated = row["id"] in REAL_PLATFORM_IDS
    parse_caps = integrated or bool(row["manual_only"])
    try:
        capabilities = json.loads(row["capability_json"]) if parse_caps else []
    except (TypeError, ValueError):
        capabilities = []
    try:
        methods = json.loads(row.get("login_methods_json") or "[]")
    except (TypeError, ValueError):
        methods = []
    if not isinstance(methods, list):
        methods = []
    if integrated and not methods:
        methods = login_methods(row["id"])
    forwardable = bool(row.get("forwardable")) or is_forwardable(row["id"])
    category = platform_category(
        row["id"],
        capabilities=capabilities,
        manual_only=bool(row["manual_only"]),
        forwardable=forwardable,
    )
    return {
        "platform_id": row["id"],
        "display_name": row["display_name"],
        "region": row["region"],
        "unit": row["unit"],
        "contract_version": row["contract_version"],
        "evidence": row["evidence"],
        "approval_ref": row["approval_ref"],
        "capabilities": capabilities,
        "login_methods": methods,
        "live_enabled": bool(row["live_enabled"]) and integrated,
        "manual_only": bool(row["manual_only"]),
        "forwardable": forwardable,
        "categories": ["forwardable"] if forwardable else [],
        "category": category,
        "account_count": account_count,
        "disabled_reason": disabled_reason(row["id"]),
    }


def masked_subject(remote_subject_hash: str | None) -> str | None:
    if not remote_subject_hash:
        return None
    return "sub_" + remote_subject_hash[:6] + "…" + remote_subject_hash[-2:]


def account_out(
    row: dict,
    *,
    capabilities: list[str],
    last_checked_at: int | None,
) -> dict[str, Any]:
    return {
        "id": row["id"],
        "platform_id": row["platform_id"],
        "label": row["label"],
        "auth_status": row["auth_status"],
        "eligibility": row["eligibility"],
        "enabled": bool(row["enabled"]),
        "live_enabled": bool(row["live_enabled"]),
        "capabilities": capabilities,
        "masked_subject": masked_subject(row.get("remote_subject_hash")),
        "mode_support": {"live": True},
        "last_checked_at": to_iso(last_checked_at),
        "created_at": to_iso(row["created_at"]),
        "updated_at": to_iso(row["updated_at"]),
    }


def job_out(row: dict) -> dict[str, Any]:
    result = None
    if row.get("result_json"):
        try:
            result = json.loads(row["result_json"])
        except (TypeError, ValueError):
            result = None
    return {
        "id": row["id"],
        "account_id": row["account_id"],
        "platform_id": row["platform_id"],
        "account_label": row.get("account_label"),
        "operation": row["operation"],
        "business_date": row["business_date"],
        "mode": row["mode"],
        "source": row["source"],
        "state": row["state"],
        "attempts": row["attempts"],
        "due_at": to_iso(row["due_at"]),
        "deadline_at": to_iso(row["deadline_at"]),
        "created_at": to_iso(row["created_at"]),
        "updated_at": to_iso(row["updated_at"]),
        "completed_at": to_iso(row.get("completed_at")),
        "error_code": row.get("error_code"),
        # Schema 05 has no dedicated trace column; the job id is the stable
        # trace correlation value (also used in execution logs).
        "trace_id": row["id"],
        "result": result,
    }


def phase_out(row: dict) -> dict[str, Any]:
    return {
        "attempt_no": row["attempt_no"],
        "phase": row["phase"],
        "state": row["state"],
        "started_at": to_iso(row["started_at"]),
        "finished_at": to_iso(row["finished_at"]),
        "http_status": row["http_status"],
        "safe_code": row["safe_code"],
        "safe_message": row["safe_message"],
    }


def schedule_out(row: dict) -> dict[str, Any]:
    next_run = next_schedule_run(
        timezone_name=row["timezone"],
        local_time=row["local_time"],
        fallback_time=row["fallback_time"],
        window_start=row["window_start"],
        window_end=row["window_end"],
        enabled=bool(row["enabled"]),
    )
    return {
        "account_id": row["account_id"],
        "timezone": row["timezone"],
        "local_time": row["local_time"],
        "fallback_time": row["fallback_time"],
        "window_start": row["window_start"],
        "window_end": row["window_end"],
        "enabled": bool(row["enabled"]),
        "next_run_at": to_iso(next_run),
    }
