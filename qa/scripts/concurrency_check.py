#!/usr/bin/env python3
"""T23 并发/幂等检查：10 个 seed 账号并发 POST /jobs/checkin，验证不重复、队列准确。

用法：python qa/scripts/concurrency_check.py --db qa/tmp/qa-run/hub.db \
        --base http://127.0.0.1:8081 --password password123
输出：qa/logs/T23-concurrency.json / T23-concurrency.txt
"""
from __future__ import annotations

import argparse
import concurrent.futures
import http.cookiejar
import json
import sqlite3
import time
import urllib.error
import urllib.request
from pathlib import Path

QA = Path(__file__).resolve().parents[1]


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
            with self.op.open(r, timeout=30) as resp:
                raw, st = resp.read(), resp.status
        except urllib.error.HTTPError as e:
            raw, st = e.read(), e.code
        try:
            return st, json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return st, None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--base", default="http://127.0.0.1:8081")
    ap.add_argument("--username", default="admin")
    ap.add_argument("--password", default="password123")
    a = ap.parse_args()
    db = Path(a.db).resolve()
    conn = sqlite3.connect(str(db), timeout=15)
    conn.row_factory = sqlite3.Row
    c = C(a.base)
    st, b = c.req("POST", "/api/v1/auth/login", {"username": a.username, "password": a.password})
    if st != 200:
        raise SystemExit(f"登录失败 {st}")
    c.csrf = b["csrf_token"]
    st, page = c.req("GET", "/api/v1/accounts?limit=100")
    accounts = [x for x in page["items"] if x["label"].startswith("模拟-")]
    ids = [x["id"] for x in accounts]
    before = conn.execute("select count(*) from jobs").fetchone()[0]
    started = time.time()

    def fire(aid):
        st, body = c.req("POST", "/api/v1/jobs/checkin", {"account_ids": [aid], "mode": "SIMULATION"})
        return {"account_id": aid, "status": st, "job_ids": (body or {}).get("job_ids", []),
                "skipped": (body or {}).get("skipped", [])}

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(fire, ids))
    elapsed = round(time.time() - started, 2)
    after = conn.execute("select count(*) from jobs").fetchone()[0]
    dup = [dict(r) for r in conn.execute("select dedup_key,count(*) c from jobs group by dedup_key having c>1")]
    got = [r["job_ids"][0] for r in results if r["job_ids"]]
    checks = [
        ("10 个账号都返回 202", all(r["status"] == 202 for r in results), [r["status"] for r in results]),
        ("10 个 job_id 互不相同", len(set(got)) == 10, len(set(got))),
        ("并发未新建重复 job", after == before, f"before={before} after={after}"),
        ("dedup_key 无重复", not dup, dup),
        ("队列结果与账号一一对应", len(got) == len(ids), f"{len(got)}/{len(ids)}"),
    ]
    out = {"elapsed_sec": elapsed, "accounts": len(ids), "results": results,
           "job_count_before": before, "job_count_after": after,
           "checks": [{"name": n, "pass": p, "detail": d} for n, p, d in checks]}
    ok = all(p for _, p, _ in checks)
    (QA / "logs").mkdir(exist_ok=True)
    (QA / "logs" / "T23-concurrency.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [f"{'PASS' if p else 'FAIL'}  {n}  {d}" for n, p, d in checks]
    lines.append(f"\n并发 {len(ids)} 账号，用时 {elapsed}s；结论 {'PASS' if ok else 'FAIL'}")
    (QA / "logs" / "T23-concurrency.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
