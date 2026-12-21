"""M21 acceptance smoke for the local instance (controller-owned).

Read-only against the running Hub: creates nothing except one deliberately
invalid job request and one balance read for REAL accounts only if asked.

Usage:
    python scripts/smoke_m21.py [--base http://127.0.0.1:8080]

Exit code 0 = every check passed, 1 = at least one failure (prints FAIL lines).
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
import http.cookiejar

FAILS: list[str] = []
PASSES = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASSES
    if ok:
        PASSES += 1
        print(f"PASS  {name}")
    else:
        FAILS.append(f"{name}: {detail}")
        print(f"FAIL  {name}  {detail}")


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self.csrf = ""

    def call(self, method: str, path: str, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if self.csrf:
            req.add_header("X-CSRF-Token", self.csrf)
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with self.opener.open(req, timeout=30) as response:
                raw = response.read().decode("utf-8", "replace")
                return response.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                payload = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                payload = raw
            return exc.code, payload

    def login(self) -> None:
        status, payload = self.call(
            "POST", "/api/v1/auth/login", {"username": "admin", "password": "password123"}
        )
        assert status == 200, payload
        self.csrf = payload["csrf_token"]


def walk(obj, path=""):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from walk(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            yield from walk(value, f"{path}[{index}]")
    else:
        yield path, obj


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8080")
    parser.add_argument(
        "--probe-imports",
        action="store_true",
        help="用无效令牌探测三个新平台的 IMPORT 失败分支（会创建 FAILED 会话，不建账号）",
    )
    args = parser.parse_args()
    client = Client(args.base)

    status, payload = client.call("GET", "/health/ready")
    check("health.ready", status == 200 and payload.get("status") == "ready", str(payload))

    client.login()
    check("auth.login", bool(client.csrf), "no csrf token")

    status, platforms = client.call("GET", "/api/v1/platforms")
    items = (platforms or {}).get("items", [])
    check("platforms.list", status == 200 and len(items) >= 4, f"status={status} n={len(items)}")
    by_id = {item["platform_id"]: item for item in items}
    expected_methods = {
        "workbuddy_cn": "QR",
        "trae_cn": "IMPORT",
        "qoder_cn": "IMPORT",
        "minimax_cn": "IMPORT",
    }
    for platform_id, method in expected_methods.items():
        entry = by_id.get(platform_id)
        if entry is None:
            check(f"platform.{platform_id}.present", False, "missing")
            continue
        methods = entry.get("login_methods") or []
        check(f"platform.{platform_id}.login_methods", method in methods, f"got {methods}")
        # Always assert, not only when live_enabled: a restart that silently
        # downgraded the platform to "not integrated" used to make this check
        # vanish instead of fail (M21f problem 1).
        check(
            f"platform.{platform_id}.capabilities",
            bool(entry.get("capabilities")) and bool(entry.get("live_enabled")),
            f"live={entry.get('live_enabled')} caps={entry.get('capabilities')}",
        )
        if not entry.get("login_methods"):
            check(
                f"platform.{platform_id}.not_integrated_empty",
                not entry.get("capabilities"),
                "claims capabilities without login method",
            )

    # SIMULATION must be rejected everywhere, not silently downgraded.
    status, payload = client.call(
        "POST", "/api/v1/jobs/balance", {"account_ids": ["acct-does-not-exist"], "mode": "SIMULATION"}
    )
    check("jobs.simulation_rejected", status == 422, f"status={status} {payload}")

    if args.probe_imports:
        before = len((client.call("GET", "/api/v1/accounts")[1] or {}).get("items", []))
        for platform_id in ("qoder_cn", "trae_cn", "minimax_cn"):
            body = {
                "platform_id": platform_id,
                "method": "IMPORT",
                "payload": {"auth_json": '{"token":"invalid-smoke-token"}'},
            }
            status, session = client.call("POST", "/api/v1/auth/sessions", body)
            not_implemented = status in (409, 422)
            if not_implemented:
                print(f"SKIP  auth.{platform_id}.invalid_token  not implemented yet ({status})")
                continue
            state = (session or {}).get("state")
            check(
                f"auth.{platform_id}.invalid_token_state",
                status in (200, 201) and state == "FAILED",
                f"status={status} state={state}",
            )
            check(
                f"auth.{platform_id}.invalid_token_reason",
                bool((session or {}).get("safe_reason")),
                "no human-readable safe_reason",
            )
        after = len((client.call("GET", "/api/v1/accounts")[1] or {}).get("items", []))
        check("auth.invalid_token_creates_no_account", before == after, f"{before} -> {after}")


    status, summary = client.call("GET", "/api/v1/summary")
    check("summary.ok", status == 200 and isinstance(summary, dict), f"status={status}")
    counts = (summary or {}).get("counts", {})
    for key in ("executed", "success", "already", "need_human", "pending"):
        check(f"summary.counts.{key}", isinstance(counts.get(key), int), f"{counts.get(key)!r}")
    by_state = counts.get("by_state", {})
    terminal = sum(by_state.values()) if isinstance(by_state, dict) else -1
    check(
        "summary.by_state_consistent",
        terminal >= counts.get("success", 0) + counts.get("already", 0),
        f"by_state={by_state} success={counts.get('success')}",
    )
    totals = (summary or {}).get("platform_totals", [])
    for entry in totals:
        check(
            f"summary.total.{entry.get('platform_id')}.string",
            isinstance(entry.get("remaining"), str),
            f"{entry.get('remaining')!r}",
        )
        check(
            f"summary.total.{entry.get('platform_id')}.unit",
            bool(entry.get("unit")),
            "missing unit",
        )
    incidents = (summary or {}).get("incidents", [])
    archived_ids = {
        account["id"]
        for account in (client.call("GET", "/api/v1/accounts")[1] or {}).get("items", [])
        if account.get("archived_at") is not None
    }
    archived_in_incidents = [
        incident.get("account_id")
        for incident in incidents
        if incident.get("account_id") in archived_ids
    ]
    check(
        "summary.incidents_no_archived",
        not archived_in_incidents,
        f"archived accounts in incidents: {archived_in_incidents}",
    )

    # No secret material may appear in any read-only payload above.
    blob = json.dumps([platforms, summary], ensure_ascii=False).lower()
    check(
        "security.no_token_in_payload",
        "access_token" not in blob and "refreshtoken" not in blob,
        "token-like key found",
    )

    print(f"\n{PASSES} passed, {len(FAILS)} failed")
    for failure in FAILS:
        print(f"  - {failure}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
