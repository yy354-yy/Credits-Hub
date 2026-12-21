#!/usr/bin/env python3
"""AI Credits Hub 冒烟验证（仅模拟，标准库，无外网）。

用法：
  python scripts/smoke_test.py --base http://127.0.0.1:8080 \
      --username admin --password '<口令>'
口令也可用环境变量 HUB_SMOKE_PASSWORD 提供，避免进入 shell 历史。

退出码 0 = 全部通过；1 = 有失败项。只读本机 localhost。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import http.cookiejar

FAILS: list[str] = []
CHECKS = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    if cond:
        print(f"PASS  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILS.append(f"{name} {detail}")


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self.csrf = None

    def request(self, method: str, path: str, body=None, headers=None, expect_error=False):
        url = self.base + path
        data = None
        hdrs = {"Accept": "application/json", "Origin": self.base}
        if body is not None:
            data = json.dumps(body).encode()
            hdrs["Content-Type"] = "application/json"
        if self.csrf and method not in ("GET", "HEAD"):
            hdrs["X-CSRF-Token"] = self.csrf
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with self.opener.open(req, timeout=15) as resp:
                raw = resp.read()
                status = resp.status
                ctype = resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = exc.code
            ctype = exc.headers.get("Content-Type", "")
        parsed = None
        if raw:
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = None
        if not expect_error and status >= 400:
            print(f"      HTTP {status} {method} {path} :: {raw[:300]!r}")
        return status, parsed, ctype


def poll_job(c: Client, job_id: str, timeout: float = 30.0) -> dict | None:
    terminal = {
        "SUCCESS", "ALREADY", "INELIGIBLE", "INACTIVE", "AUTH_REQUIRED", "EXPIRED",
        "CANCELLED", "DRIFT", "FAILED", "NEEDS_HUMAN",
    }
    deadline = time.time() + timeout
    job = None
    while time.time() < deadline:
        status, body, _ = c.request("GET", f"/api/v1/jobs/{job_id}")
        if status != 200 or not body:
            return None
        job = body.get("job", body)
        if job.get("state") in terminal:
            return job
        time.sleep(0.5)
    return job


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8080")
    ap.add_argument("--username", default=os.environ.get("HUB_SMOKE_USER", "admin"))
    ap.add_argument("--password", default=os.environ.get("HUB_SMOKE_PASSWORD", ""))
    args = ap.parse_args()
    if not args.password:
        print("缺少口令：--password 或 HUB_SMOKE_PASSWORD", file=sys.stderr)
        return 2

    c = Client(args.base)

    status, body, _ = c.request("GET", "/health/live")
    check("health/live 200", status == 200 and (body or {}).get("status") == "ok", f"status={status}")
    status, body, _ = c.request("GET", "/health/ready")
    check("health/ready 200 且 schema_version=1",
          status == 200 and (body or {}).get("schema_version") == 1, f"status={status} body={body}")

    status, body, _ = c.request("GET", "/api/v1/accounts", expect_error=True)
    check("未登录访问账号 401", status == 401, f"status={status}")

    status, body, _ = c.request("POST", "/api/v1/auth/login",
                                {"username": args.username, "password": args.password})
    check("登录 200 并返回 csrf", status == 200 and bool((body or {}).get("csrf_token")),
          f"status={status} body={body}")
    c.csrf = (body or {}).get("csrf_token")

    status, body, _ = c.request("GET", "/api/v1/auth/session")
    check("会话可读", status == 200 and bool((body or {}).get("username")), f"status={status}")

    status, body, _ = c.request("GET", "/api/v1/platforms")
    platforms = (body or {}).get("items", [])
    check("平台数 = 8", status == 200 and len(platforms) == 8, f"n={len(platforms)}")
    check("所有平台 live_enabled=false", all(not p.get("live_enabled") for p in platforms),
          str([p.get("platform_id") for p in platforms if p.get("live_enabled")]))

    status, body, _ = c.request("GET", "/api/v1/accounts")
    accounts = (body or {}).get("items", [])
    check("账号数 = 10", status == 200 and len(accounts) == 10, f"n={len(accounts)}")
    check("账号均 live_enabled=false", all(not a.get("live_enabled") for a in accounts))

    if accounts:
        target = next((a for a in accounts if a.get("platform_id") == "minimax_cn"), accounts[0])
        aid = target["id"]
        status, body, _ = c.request("POST", "/api/v1/jobs/checkin", {"account_ids": [aid], "mode": "SIMULATION"})
        job_ids = (body or {}).get("job_ids", [])
        check("模拟签到 202 且返回 job", status == 202 and len(job_ids) == 1, f"status={status} body={body}")
        if job_ids:
            job = poll_job(c, job_ids[0])
            check("模拟签到到达终态", bool(job) and job.get("state") in {
                "SUCCESS", "ALREADY", "INELIGIBLE", "INACTIVE", "WAIT_WINDOW",
                "NEEDS_HUMAN", "DRIFT"}, f"job={job}")
            check("模拟任务标记 live=false", bool(job) and (job.get("result") or {}).get("live") is False)

            status, body2, _ = c.request("POST", "/api/v1/jobs/checkin", {"account_ids": [aid], "mode": "SIMULATION"})
            again = (body2 or {}).get("job_ids", [])
            check("重复签到返回同一 job（幂等）", again[:1] == job_ids[:1], f"{again} vs {job_ids}")

        status, body, _ = c.request("POST", "/api/v1/jobs/checkin", {"account_ids": [aid], "mode": "LIVE"},
                                    expect_error=True)
        check("LIVE 签到 409 LIVE_NOT_APPROVED",
              status == 409 and (body or {}).get("code") == "LIVE_NOT_APPROVED",
              f"status={status} body={body}")

        status, body, _ = c.request("GET", f"/api/v1/balances?account_id={aid}")
        items = (body or {}).get("items", [])
        check("余额快照可读且为字符串或 null", status == 200 and (not items or isinstance(items[0].get("remaining"), (str, type(None)))))

        status, body, _ = c.request("GET", "/api/v1/summary")
        counts = (body or {}).get("counts", {})
        check("汇总 200 且含 counts.executed", status == 200 and "executed" in counts, f"body={body}")

    status, body, _ = c.request("GET", "/api/v1/settings")
    check("设置页 live_enabled_global=false",
          status == 200 and (body or {}).get("live_enabled_global") is False, f"status={status}")

    status, body, _ = c.request("POST", "/api/v1/jobs/checkin", {"account_ids": ["missing"], "mode": "SIMULATION"},
                                expect_error=True)
    check("不存在的账号被跳过而非 5xx", status in (202, 422, 404), f"status={status}")

    c.request("POST", "/api/v1/auth/logout")
    status, _, _ = c.request("GET", "/api/v1/accounts", expect_error=True)
    check("登出后 401", status == 401, f"status={status}")

    print(f"\n{CHECKS - len(FAILS)}/{CHECKS} 通过")
    if FAILS:
        print("失败项：")
        for f in FAILS:
            print(" -", f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
