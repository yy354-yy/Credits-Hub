"""Manual WorkBuddy refreshToken probe (M15).

This call ROTATES the refresh token, so it never runs without ``--apply``.
With ``--apply`` it writes the new tokens back atomically:

* always to the CLI auth file (source of truth for the desktop CLI);
* also to the Hub credential store when ``--account-id`` is given (encrypted,
  version+1, audit line without token material). Without ``--account-id`` the
  Hub database is untouched and still holds the old token.

Host is fixed to ``copilot.tencent.com``; tokens are never printed.

Examples::

    python tools/refresh_probe.py --show-plan
    python tools/refresh_probe.py --apply
    python tools/refresh_probe.py --apply --account-id acct-...
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

from app.adapters import workbuddy_real  # noqa: E402
from app.core.clock import to_iso  # noqa: E402
from app.core.security import CredentialCipher  # noqa: E402
from app.db import repositories as repo  # noqa: E402
from app.db.connection import Database  # noqa: E402
from app.services import cli_auth, credentials  # noqa: E402


def _show(record: dict) -> dict:
    return {
        "endpoint": workbuddy_real.REFRESH_URL,
        "uid": cli_auth.mask_uid(record.get("uid")),
        "expires_at": to_iso(record["expires_at"]) if record.get("expires_at") else None,
        "refresh_expires_at": (
            to_iso(record["refresh_expires_at"])
            if record.get("refresh_expires_at")
            else None
        ),
        "has_refresh_token": bool(record.get("refresh_token")),
        "would_rotate": True,
    }


def _write_auth_file(path: Path, record: dict, result) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    auth = data.setdefault("auth", {})
    auth["accessToken"] = result.access_token
    if result.refresh_token:
        auth["refreshToken"] = result.refresh_token
    if result.expires_at is not None:
        auth["expiresAt"] = int(result.expires_at)
    if result.refresh_expires_at is not None:
        auth["refreshExpiresAt"] = int(result.refresh_expires_at)
    if result.token_expires_in is not None:
        auth["expiresIn"] = int(result.token_expires_in)
    if result.refresh_token_expires_in is not None:
        auth["refreshExpiresIn"] = int(result.refresh_token_expires_in)
    fd, temp_name = tempfile.mkstemp(prefix=".auth-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manual WorkBuddy token refresh probe")
    parser.add_argument("--path", help="custom CLI auth file")
    parser.add_argument("--account-id", help="also update this Hub account credential")
    parser.add_argument("--apply", action="store_true", help="perform the rotating call")
    parser.add_argument("--show-plan", action="store_true", help="print what would happen")
    args = parser.parse_args(argv)

    settings = SimpleNamespace(cli_auth_path=args.path)
    record = cli_auth.read(settings)
    plan = _show(record)
    if not args.apply:
        print(json.dumps({"plan": plan, "rotated": False}, ensure_ascii=False, indent=2))
        return 0
    if not record.get("refresh_token"):
        print(json.dumps({"error": "CLI 文件没有 refreshToken，请重新登录"}, ensure_ascii=False))
        return 1

    result = workbuddy_real.refresh(
        workbuddy_real.PLATFORM_ID,
        record,
        timeout=workbuddy_real.REFRESH_TIMEOUT_SECONDS,
    )
    report = {
        "outcome": result.outcome,
        "http_status": result.http_status,
        "safe_reason": result.safe_reason,
        "rotated": result.outcome == "SUCCESS",
    }
    if result.outcome != "SUCCESS":
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1

    path = cli_auth.resolve_path(settings)
    _write_auth_file(path, record, result)
    report["auth_file_updated"] = True
    report["expires_at"] = to_iso(result.expires_at) if result.expires_at else None
    report["refresh_expires_at"] = (
        to_iso(result.refresh_expires_at) if result.refresh_expires_at else None
    )

    if args.account_id:
        from app.config import Settings

        hub_settings = Settings.from_env()
        db = Database(hub_settings.db_path)
        cipher = CredentialCipher.from_key_file(hub_settings.key_file)
        with db.write() as conn:
            account = repo.get_account(conn, args.account_id)
            if account is None or account["platform_id"] != workbuddy_real.PLATFORM_ID:
                report["hub_credential_updated"] = False
                report["hub_error"] = "account not found or not WorkBuddy CN"
            else:
                version = credentials.save_cli_tokens(
                    conn,
                    cipher,
                    account=account,
                    access_token=result.access_token,
                    refresh_token=result.refresh_token,
                    expires_at=result.expires_at,
                    refresh_expires_at=result.refresh_expires_at,
                    token_expires_in=result.token_expires_in,
                    refresh_token_expires_in=result.refresh_token_expires_in,
                    actor="manual-probe",
                )
                report["hub_credential_updated"] = True
                report["credential_version"] = version
    else:
        report["hub_credential_updated"] = False
        report["hub_note"] = "未指定 --account-id；Hub 库未更新，请重新保存该账号凭据"

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
