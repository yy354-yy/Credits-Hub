"""Measure click-to-terminal latency for a real balance job.

Usage:
    python scripts/measure_job.py [--base URL] [--account acct-...] [--password ...]

Prints every state transition with timestamps. Exit 1 if the job never reaches a
terminal state inside 90 s.
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.request

TERMINAL = {"SUCCESS", "FAILED", "NEEDS_HUMAN", "AUTH_REQUIRED", "EXPIRED", "ALREADY", "CANCELLED"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8080")
    parser.add_argument("--account", default="acct-ce7cb3c7e17549569949071f7b263416")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", default="password123")
    args = parser.parse_args()
    base = args.base.rstrip("/")

    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(method: str, path: str, body=None, extra=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(base + path, data=data, method=method)
        request.add_header("Content-Type", "application/json")
        for key, value in (extra or {}).items():
            request.add_header(key, value)
        try:
            with opener.open(request, timeout=60) as response:
                return response.status, response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")

    status, body = call("POST", "/api/v1/auth/login", {"username": args.username, "password": args.password})
    if status != 200:
        print(f"login failed: {status} {body[:200]}")
        return 1
    csrf = json.loads(body)["csrf_token"]

    started = time.time()
    status, body = call(
        "POST", "/api/v1/jobs/balance", {"account_ids": [args.account], "mode": "LIVE"}, {"X-CSRF-Token": csrf}
    )
    if status not in (200, 201, 202):
        print(f"enqueue failed: {status} {body[:300]}")
        return 1
    payload = json.loads(body)
    if not payload.get("job_ids"):
        print("cached: no job created", payload)
        return 0
    job_id = payload["job_ids"][0]

    seen: list[str] = []
    while time.time() - started < 90:
        status, body = call("GET", "/api/v1/jobs?limit=10")
        item = next((row for row in json.loads(body).get("items", []) if row["id"] == job_id), None)
        if item is not None and (not seen or seen[-1] != item["state"]):
            seen.append(item["state"])
            print(f"t+{time.time() - started:.1f}s  {item['state']}")
        if item is not None and item["state"] in TERMINAL:
            break
        time.sleep(0.5)

    print(f"total {time.time() - started:.1f}s  states: {seen}")
    return 0 if seen and seen[-1] in TERMINAL else 1


if __name__ == "__main__":
    sys.exit(main())
