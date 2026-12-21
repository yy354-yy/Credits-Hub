#!/usr/bin/env python3
"""补充 API 边界检查：取消 409、OAuth 回调路径、OpenAPI、SPA/API fallback、历史缺口、登录限频。"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

QA = Path(__file__).resolve().parents[1]
RESULTS = []


class C:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = None

    def req(self, method, path, body=None, csrf=True):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Accept": "application/json", "Origin": self.base}
        if data:
            h["Content-Type"] = "application/json"
        if csrf and self.csrf and method not in {"GET", "HEAD"}:
            h["X-CSRF-Token"] = self.csrf
        r = urllib.request.Request(self.base + path, data=data, headers=h, method=method)
        try:
            with self.op.open(r, timeout=20) as resp:
                raw, st, ctype = resp.read(), resp.status, resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            raw, st, ctype = e.read(), e.code, e.headers.get("Content-Type", "")
        try:
            parsed = json.loads(raw) if raw and "json" in ctype else None
        except json.JSONDecodeError:
            parsed = None
        return st, parsed, raw, ctype


def rec(name, ok, expected, actual):
    RESULTS.append({"name": name, "pass": bool(ok), "expected": expected, "actual": str(actual)[:400]})
    print(f"{'PASS' if ok else 'FAIL'}  {name}  | 期望: {expected} | 实际: {str(actual)[:200]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8081")
    ap.add_argument("--username", default="admin")
    ap.add_argument("--password", default="password123")
    a = ap.parse_args()
    c = C(a.base)
    st, b, _, _ = c.req("POST", "/api/v1/auth/login", {"username": a.username, "password": a.password})
    c.csrf = b["csrf_token"]

    st, jobs, _, _ = c.req("GET", "/api/v1/jobs?limit=100")
    done = next((j for j in jobs["items"] if j["state"] in {"SUCCESS", "ALREADY"}), None)
    if done:
        st, body, raw, _ = c.req("POST", f"/api/v1/jobs/{done['id']}/cancel")
        rec("T21 已执行 job 取消 → 409 JOB_ALREADY_SENT", st == 409 and (body or {}).get("code") == "JOB_ALREADY_SENT",
            "409 JOB_ALREADY_SENT", f"{st} {body}")

    st, body, _, _ = c.req("GET", "/api/v1/authorization/callback")
    rec("A04 CONTRACT 路径 /api/v1/authorization/callback 为 409", st == 409 and (body or {}).get("code") == "AUTH_MODE_UNSUPPORTED",
        "409 AUTH_MODE_UNSUPPORTED", f"{st} {body}")
    st2, body2, _, _ = c.req("GET", "/api/v1/accounts/authorization/callback")
    rec("A04 旧错误路径 /api/v1/accounts/authorization/callback 已移除（404）", st2 == 404 and (body2 or {}).get("code") == "NOT_FOUND",
        "404 NOT_FOUND", f"{st2} {body2}")

    st, body, _, _ = c.req("GET", "/openapi.json")
    rec("A04 /openapi.json 可匿名导出", st == 200 and isinstance(body, dict) and "/api/v1/jobs/checkin" in body.get("paths", {}),
        "200 + paths", f"{st} paths={len((body or {}).get('paths', {}))}")

    st, body, raw, ctype = c.req("GET", "/api/v1/definitely-not-exist")
    rec("CONTRACT API 404 回 problem+json 非 HTML", st == 404 and "json" in ctype and (body or {}).get("code") == "NOT_FOUND",
        "404 application/problem+json", f"{st} {ctype} {body}")
    st, body, raw, ctype = c.req("GET", "/accounts")
    rec("SPA fallback 非 API GET 返回 HTML", st == 200 and "text/html" in ctype and b"<div id=\"app\"" in raw,
        "200 text/html + #app", f"{st} {ctype}")

    st, body, _, _ = c.req("GET", "/api/v1/balances/history?account_id=acct-demo-minimax_cn-1")
    rec("T12 history 返回 points/gaps 且不补 0", st == 200 and isinstance(body, dict) and "points" in body and "gaps" in body,
        "200 points/gaps", f"{st} keys={list((body or {}).keys())}")

    # 登录限频：连续错误口令，10/min 后应 429（放最后）
    statuses = []
    for _ in range(12):
        st, body, _, _ = c.req("POST", "/api/v1/auth/login", {"username": a.username, "password": "wrong-password"})
        statuses.append(st)
    rec("T16 登录限频 10/min 出现 429", 429 in statuses, "至少一个 429", statuses)

    ok = all(r["pass"] for r in RESULTS)
    (QA / "logs").mkdir(exist_ok=True)
    (QA / "logs" / "api-edge-checks.json").write_text(
        json.dumps({"base": a.base, "results": RESULTS}, ensure_ascii=False, indent=2), encoding="utf-8")
    (QA / "logs" / "api-edge-checks.txt").write_text(
        "\n".join(f"{'PASS' if r['pass'] else 'FAIL'}  {r['name']}  期望={r['expected']}  实际={r['actual']}" for r in RESULTS)
        + f"\n\n结论：{'PASS' if ok else 'FAIL'}\n", encoding="utf-8")
    print(f"\n结论：{'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
