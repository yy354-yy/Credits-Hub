#!/usr/bin/env python3
"""创建一个已启用、已用 MOCK_TOKEN 授权并通过 VALIDATE 的临时账号（qa/tmp 库用）。

用法：python qa/scripts/create_authorized_account.py --base http://127.0.0.1:8081 \
        --username admin --password password123 --label QA-CRASH-1
输出：account_id（stdout 最后一行）与 JSON 摘要（qa/tmp/created-account.json）。
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

QA = Path(__file__).resolve().parents[1]
TERMINAL = {"SUCCESS", "ALREADY", "INELIGIBLE", "INACTIVE", "AUTH_REQUIRED", "EXPIRED",
            "CANCELLED", "DRIFT", "FAILED", "NEEDS_HUMAN", "WAIT_WINDOW"}


class C:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = None

    def req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Accept": "application/json", "Origin": self.base}
        if data:
            h["Content-Type"] = "application/json"
        if self.csrf and method not in {"GET", "HEAD"}:
            h["X-CSRF-Token"] = self.csrf
        r = urllib.request.Request(self.base + path, data=data, headers=h, method=method)
        try:
            with self.op.open(r, timeout=20) as resp:
                raw, st = resp.read(), resp.status
        except urllib.error.HTTPError as e:
            raw, st = e.read(), e.code
        try:
            return st, json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return st, None


def poll(c, jid, timeout=70):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        st, b = c.req("GET", f"/api/v1/jobs/{jid}")
        if st == 200 and b:
            last = b.get("job", b)
            if last.get("state") in TERMINAL:
                return last
        time.sleep(1)
    return last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8081")
    ap.add_argument("--username", default="admin")
    ap.add_argument("--password", default="password123")
    ap.add_argument("--label", required=True)
    ap.add_argument("--platform", default="minimax_cn")
    a = ap.parse_args()
    c = C(a.base)
    st, b = c.req("POST", "/api/v1/auth/login", {"username": a.username, "password": a.password})
    if st != 200 or not b:
        raise SystemExit(f"登录失败 {st}")
    c.csrf = b["csrf_token"]
    st, acc = c.req("POST", "/api/v1/accounts", {"platform_id": a.platform, "label": a.label})
    if st != 201:
        raise SystemExit(f"创建账号失败 {st} {acc}")
    aid = acc["id"]
    c.req("PATCH", f"/api/v1/accounts/{aid}", {"enabled": True})
    st, b = c.req("POST", f"/api/v1/accounts/{aid}/authorization/start", {"mode": "MOCK_TOKEN"})
    st, b = c.req("POST", f"/api/v1/accounts/{aid}/authorization/token", {"token": f"synthetic-{a.label}-token"})
    if st != 202:
        raise SystemExit(f"授权失败 {st} {b}")
    v = poll(c, b["validate_job_id"])
    # 等账号 auth_status=VALID
    account = None
    for _ in range(30):
        st, page = c.req("GET", f"/api/v1/accounts/{a.platform}?limit=100")
        items = (page or {}).get("items", []) if isinstance(page, dict) else []
        account = next((x for x in items if x["id"] == aid), None)
        if account and account.get("auth_status") == "VALID":
            break
        time.sleep(1)
    out = {"account_id": aid, "label": a.label, "validate_job": b["validate_job_id"],
           "validate_state": (v or {}).get("state"), "auth_status": (account or {}).get("auth_status")}
    (QA / "tmp").mkdir(parents=True, exist_ok=True)
    (QA / "tmp" / "created-account.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False))
    print(aid)
    return 0 if out["auth_status"] == "VALID" else 1


if __name__ == "__main__":
    sys.exit(main())
