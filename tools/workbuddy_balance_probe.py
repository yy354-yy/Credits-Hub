"""Read-only WorkBuddy balance probe (M13).

Purpose: verify which upstream field is the real spendable credits balance
without touching the Hub database and without any write API call.

* exactly one HTTPS host: ``copilot.tencent.com``
* one endpoint: ``POST /billing/meter/get-user-resource-summary``
* the access token / uid / cookies are never printed; only masked uid and the
  normalized numbers are shown

Examples::

    python tools/workbuddy_balance_probe.py
    python tools/workbuddy_balance_probe.py --json
    python tools/workbuddy_balance_probe.py --path <custom auth file>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

try:  # Windows consoles may default to GBK; diagnostics must never fail on print.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

from app.adapters import workbuddy_real  # noqa: E402
from app.services import cli_auth  # noqa: E402


def run(path: str | None) -> dict:
    settings = SimpleNamespace(cli_auth_path=path)
    record = cli_auth.read(settings)
    result = workbuddy_real.balance(
        workbuddy_real.PLATFORM_ID,
        {
            "access_token": record["access_token"],
            "uid": record["uid"],
            "domain": record.get("domain"),
        },
    )
    return {
        "endpoint": workbuddy_real.BALANCE_URL,
        "uid": cli_auth.mask_uid(record.get("uid")),
        "outcome": result.outcome,
        "http_status": result.http_status,
        "unit": workbuddy_real.BALANCE_UNIT,
        "remaining": str(result.remaining) if result.remaining is not None else None,
        "total": str(result.total) if result.total is not None else None,
        "completeness": result.completeness,
        "observed_at": result.observed_at,
        "safe_reason": result.safe_reason,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="WorkBuddy 真实余额只读探测（不打印 token）")
    parser.add_argument("--path", default=None, help="覆盖 HUB_CLI_AUTH_PATH")
    parser.add_argument("--json", action="store_true", help="只输出一行 JSON")
    args = parser.parse_args(argv)
    try:
        payload = run(args.path)
    except cli_auth.CliAuthError as exc:
        print(f"CLI 登录态不可用：{exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(f"endpoint     : {payload['endpoint']}")
        print(f"uid          : {payload['uid']}")
        print(f"outcome      : {payload['outcome']} (HTTP {payload['http_status']})")
        print(f"remaining    : {payload['remaining']} {payload['unit']}")
        print(f"total        : {payload['total']} {payload['unit']}")
        print(f"completeness : {payload['completeness']}")
        print(f"observed_at  : {payload['observed_at']}")
        if payload["safe_reason"]:
            print(f"safe_reason  : {payload['safe_reason']}")
    return 0 if payload["outcome"] == "SUCCESS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
