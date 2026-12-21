#!/usr/bin/env python3
"""AI Credits Hub 验收：核心 API 自动检查（P0/P1，只打本机，独立 qa/tmp 库）。

覆盖：T01/T02/T03/T04/T05/T06/T09/T12/T15/T16/T17/T18/T19/T21/T25、A01/A05（部分）。
输出：qa/logs/acceptance-api.json、qa/logs/acceptance-api.txt、qa/api/*.md 的原始素材。

用法（项目根，服务已在 QA_BASE_URL 运行，DB 指向 qa/tmp）：
  python qa/scripts/acceptance_api.py --db qa/tmp/qa-run/hub.db --base http://127.0.0.1:8081 \
      --username admin --password password123
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

QA = Path(__file__).resolve().parents[1]
LOG_DIR = QA / "logs"
TERMINAL = {
    "SUCCESS", "ALREADY", "INELIGIBLE", "INACTIVE", "AUTH_REQUIRED", "EXPIRED",
    "CANCELLED", "DRIFT", "FAILED", "NEEDS_HUMAN", "WAIT_WINDOW",
}
RESULTS: list[dict] = []


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = None

    def req(self, method: str, path: str, body=None, headers=None, origin=None):
        data = json.dumps(body).encode() if body is not None else None
        hdrs = {"Accept": "application/json", "Origin": origin or self.base}
        if data is not None:
            hdrs["Content-Type"] = "application/json"
        if self.csrf and method not in {"GET", "HEAD"} and not (headers and "X-CSRF-Token" in headers):
            hdrs["X-CSRF-Token"] = self.csrf
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method=method)
        try:
            with self.opener.open(req, timeout=20) as resp:
                raw, status = resp.read(), resp.status
        except urllib.error.HTTPError as exc:
            raw, status = exc.read(), exc.code
        parsed = None
        if raw:
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = None
        return status, parsed, raw


def check(cid: str, name: str, cond: bool, expected: str, actual: str) -> None:
    RESULTS.append({
        "id": cid, "check": name, "pass": bool(cond),
        "expected": expected, "actual": actual[:600],
    })
    print(f"{'PASS' if cond else 'FAIL'}  {cid}  {name}  | 实际: {actual[:300]}")


def login(c: Client, user: str, pw: str) -> None:
    st, body, _ = c.req("POST", "/api/v1/auth/login", {"username": user, "password": pw})
    if st != 200 or not body:
        raise SystemExit(f"登录失败 HTTP {st} {body}")
    c.csrf = body["csrf_token"]


def accounts(c: Client) -> list[dict]:
    st, body, _ = c.req("GET", "/api/v1/accounts?limit=100")
    if st != 200:
        raise SystemExit(f"账号列表失败 {st}")
    return body["items"]


def account_by_label(c: Client, label: str) -> dict:
    for a in accounts(c):
        if a["label"] == label:
            return a
    raise SystemExit(f"找不到账号 {label}")


def jobs(c: Client, **params) -> list[dict]:
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v})
    st, body, _ = c.req("GET", "/api/v1/jobs?" + q)
    if st != 200:
        raise SystemExit(f"job 列表失败 {st}")
    return body["items"]


def latest_job(c: Client, account_id: str) -> dict | None:
    got = jobs(c, platform_id=None)
    mine = [j for j in got if j["account_id"] == account_id]
    return mine[0] if mine else None


def poll_job(c: Client, job_id: str, timeout: int = 30) -> dict | None:
    end = time.time() + timeout
    last = None
    while time.time() < end:
        st, body, _ = c.req("GET", f"/api/v1/jobs/{job_id}")
        if st == 200 and body:
            last = body.get("job", body)
            if last.get("state") in TERMINAL:
                return last
        time.sleep(0.5)
    return last


def make_account(c: Client, label: str) -> dict:
    st, body, raw = c.req("POST", "/api/v1/accounts", {"platform_id": "minimax_cn", "label": label})
    if st != 201:
        raise SystemExit(f"创建账号失败 {st} {raw[:200]}")
    aid = body["id"]
    st, body, _ = c.req("PATCH", f"/api/v1/accounts/{aid}", {"enabled": True})
    if st != 200:
        raise SystemExit(f"启用账号失败 {st} {body}")
    return body


def authorize(c: Client, aid: str, token: str) -> tuple[int, dict | None, bytes]:
    st, body, raw = c.req("POST", f"/api/v1/accounts/{aid}/authorization/start", {"mode": "MOCK_TOKEN"})
    if st != 202:
        return st, body, raw
    st2, body2, raw2 = c.req("POST", f"/api/v1/accounts/{aid}/authorization/token", {"token": token})
    return st2, body2, raw2


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--base", default="http://127.0.0.1:8081")
    ap.add_argument("--username", default="admin")
    ap.add_argument("--password", default="password123")
    args = ap.parse_args()
    db = Path(args.db).resolve()
    if not db.exists():
        raise SystemExit(f"DB 不存在：{db}")
    conn = sqlite3.connect(str(db), timeout=10)
    conn.row_factory = sqlite3.Row

    # A01/A05：初始库结构（在创建临时账号前统计）
    counts = {
        "platforms": conn.execute("select count(*) from platforms").fetchone()[0],
        "accounts": conn.execute("select count(*) from accounts where archived_at is null and label like '模拟-%'").fetchone()[0],
        "jobs": conn.execute("select count(*) from jobs").fetchone()[0],
    }
    modes = [r[0] for r in conn.execute("select distinct mode from jobs")]
    journal = conn.execute("pragma journal_mode").fetchone()[0]
    version = [dict(r) for r in conn.execute("select * from schema_version")]
    dedup_idx = 0
    for idx in conn.execute("pragma index_list(jobs)"):
        cols = [r[2] for r in conn.execute(f"pragma index_info('{idx[1]}')")]
        if idx[2] and cols == ["dedup_key"]:
            dedup_idx += 1
    check("A01", "seed 后 8 平台/10 账号", counts["platforms"] == 8 and counts["accounts"] == 10,
          "platforms=8, accounts=10", json.dumps(counts))
    check("A05", "schema_version=1 且 WAL", version and version[0]["version"] == 1 and journal.lower() == "wal",
          "version=1, journal_mode=wal", f"{version}, {journal}")
    check("A05", "dedup_key 唯一约束存在", dedup_idx >= 1, "index containing dedup_key", f"indexes={dedup_idx}")

    c = Client(args.base)
    login(c, args.username, args.password)

    # T01
    st, body, _ = c.req("GET", "/api/v1/platforms")
    plats = body["items"]
    check("T01", "8 平台且全部 live_enabled=false/approval_ref=null",
          st == 200 and len(plats) == 8 and all(p["live_enabled"] is False and p.get("approval_ref") is None for p in plats),
          "8 platforms, live=false, approval_ref=null",
          f"n={len(plats)} live={[p['platform_id'] for p in plats if p['live_enabled']]}")
    st, body, _ = c.req("POST", "/api/v1/jobs/checkin", {"account_ids": ["acct-demo-minimax_cn-1"], "mode": "LIVE"})
    check("T01", "LIVE 签到 409 LIVE_NOT_APPROVED", st == 409 and body.get("code") == "LIVE_NOT_APPROVED",
          "409 LIVE_NOT_APPROVED", f"{st} {body}")

    # T02 / T03 / T04 / T05：种子账号自动/已有任务终态
    mm1 = account_by_label(c, "模拟-MiniMax-1")
    mm2 = account_by_label(c, "模拟-MiniMax-2")
    j1 = latest_job(c, mm1["id"]) or poll_job(c, (c.req("POST", "/api/v1/jobs/checkin", {"account_ids": [mm1["id"]]})[1] or {}).get("job_ids", [""])[0])
    if j1:
        r = j1.get("result") or {}
        check("T02", "MiniMax-1 SUCCESS/reward=120/unit/live=false",
              j1["state"] == "SUCCESS" and (r.get("reward") or {}).get("amount") == "120"
              and r.get("unit") == "minimax_points" and r.get("live") is False,
              "SUCCESS, reward.amount=120, live=false", json.dumps(r, ensure_ascii=False)[:400])
        st, bal, _ = c.req("GET", f"/api/v1/balances?account_id={mm1['id']}")
        item = (bal or {}).get("items", [{}])[0]
        check("T02", "余额 remaining=1240 十进制字符串", item.get("remaining") == "1240",
              "remaining='1240'", f"{item.get('remaining')!r} complete={item.get('completeness')}")
        rc = conn.execute("select count(*) from reward_events where job_id=?", (j1["id"],)).fetchone()[0]
        check("T02", "reward_events 恰好 1 行", rc == 1, "1", str(rc))
    j2 = latest_job(c, mm2["id"])
    if j2:
        check("T03", "MiniMax-2 ALREADY 且 reward=null",
              j2["state"] == "ALREADY" and (j2.get("result") or {}).get("reward") is None,
              "ALREADY, reward=null", json.dumps(j2.get("result"), ensure_ascii=False)[:400])
        rc = conn.execute("select count(*) from reward_events where job_id=?", (j2["id"],)).fetchone()[0]
        check("T03", "ALREADY 无 reward 流水", rc == 0, "0", str(rc))

    state_expect = {"模拟-Trae-1": "INELIGIBLE", "模拟-Qoder-2": "INACTIVE", "模拟-Trae-2": "WAIT_WINDOW"}
    for label, expected in state_expect.items():
        acct = account_by_label(c, label)
        j = latest_job(c, acct["id"])
        got = j["state"] if j else "NO_JOB"
        check("T04", f"{label} → {expected}", got == expected, expected, got)
        if j:
            intents = conn.execute("select count(*) from claim_intents where job_id=?", (j["id"],)).fetchone()[0]
            check("T04", f"{label} 无 claim intent", intents == 0, "0", str(intents))

    lob2 = account_by_label(c, "模拟-Lobster-2")
    j = latest_job(c, lob2["id"])
    if j:
        check("T05", "Lobster-2 DRIFT 且 reward=null",
              j["state"] == "DRIFT" and (j.get("result") or {}).get("reward") is None,
              "DRIFT, reward=null", j["state"])
        drift = conn.execute("select count(*) from drift_events where job_id=?", (j["id"],)).fetchone()[0]
        check("T05", "drift_events 有记录", drift >= 1, ">=1", str(drift))

    # T09：重复 POST 返回既有 job，dedup 唯一
    a1 = c.req("POST", "/api/v1/jobs/checkin", {"account_ids": [mm1["id"]], "mode": "SIMULATION"})
    a2 = c.req("POST", "/api/v1/jobs/checkin", {"account_ids": [mm1["id"]], "mode": "SIMULATION"})
    ids1 = (a1[1] or {}).get("job_ids", [])
    ids2 = (a2[1] or {}).get("job_ids", [])
    check("T09", "同日重复点击返回同一 job_id", a1[0] == 202 and ids1 == ids2 and len(ids1) == 1,
          "相同 job_ids", f"{a1[0]}/{a2[0]} {ids1} vs {ids2}")
    dups = conn.execute("select dedup_key,count(*) c from jobs group by dedup_key having c>1").fetchall()
    check("T09", "dedup_key 全库无重复", not dups, "0 dup", str([dict(r) for r in dups]))

    # T12：旧快照 stale=true，未知不填 0（直接改测试库时间）
    snap = conn.execute("select id,observed_at,remaining from balance_snapshots where account_id=? order by observed_at desc limit 1", (mm2["id"],)).fetchone()
    if snap:
        conn.execute("update balance_snapshots set observed_at=? where id=?", (int(time.time()) - 1000, snap["id"]))
        conn.commit()
        st, bal, _ = c.req("GET", f"/api/v1/balances?account_id={mm2['id']}")
        it = (bal or {}).get("items", [{}])[0]
        check("T12", "快照 >900s 标 stale=true", it.get("stale") is True, "stale=true", f"stale={it.get('stale')}")
        check("T12", "未知/旧值不显示 0", it.get("remaining") != "0", "非 0", repr(it.get("remaining")))

    # T16：CSRF / Origin / 会话
    aid = mm1["id"]
    st, body, _ = c.req("PATCH", f"/api/v1/accounts/{aid}", {"label": "不应生效"}, headers={"X-CSRF-Token": "wrong"})
    check("T16", "错误 CSRF 403 CSRF_INVALID", st == 403 and (body or {}).get("code") == "CSRF_INVALID",
          "403 CSRF_INVALID", f"{st} {body}")
    st, body, _ = c.req("POST", "/api/v1/jobs/checkin", {"account_ids": [aid]}, origin="https://evil.example")
    check("T16", "伪造 Origin 403", st == 403, "403", f"{st} {body}")
    old_csrf = c.csrf
    c.req("POST", "/api/v1/auth/logout")
    c.csrf = None
    st, body, _ = c.req("GET", "/api/v1/accounts")
    check("T16", "登出后会话 401", st == 401 and (body or {}).get("code") == "AUTH_REQUIRED", "401 AUTH_REQUIRED", f"{st} {body}")
    login(c, args.username, args.password)

    # T17：调度校验
    st, body, _ = c.req("PUT", f"/api/v1/accounts/{aid}/schedule", {
        "timezone": "Not/AZone", "local_time": "10:20", "fallback_time": "13:40",
        "window_start": "08:00", "window_end": "23:00", "enabled": True})
    check("T17", "非法时区 422", st == 422, "422", f"{st} {body}")
    st, body, _ = c.req("PUT", f"/api/v1/accounts/{aid}/schedule", {
        "timezone": "Asia/Shanghai", "local_time": "22:00", "fallback_time": None,
        "window_start": "22:00", "window_end": "02:00", "enabled": True})
    check("T17", "跨日窗口 422", st == 422, "422", f"{st} {body}")
    st, body, _ = c.req("PUT", f"/api/v1/accounts/{aid}/schedule", {
        "timezone": "Asia/Shanghai", "local_time": "10:20", "fallback_time": "13:40",
        "window_start": "08:00", "window_end": "23:00", "enabled": True})
    check("T17", "合法 schedule 返回 next_run_at", st == 200 and body.get("next_run_at"), "200 + next_run_at", f"{st} {body}")

    # T18：全部模拟、无 LIVE 行
    check("T18", "jobs.mode 仅 SIMULATION", modes == ["SIMULATION"], "['SIMULATION']", str(modes))
    # T19：单位分开
    st, summ, _ = c.req("GET", "/api/v1/summary")
    units = sorted({p["unit"] for p in summ.get("platform_totals", [])})
    check("T19", "platform_totals 按单位分开、无全站 total", "total" not in summ and len(units) >= 5,
          "无跨单位 total, >=5 units", f"units={units} keys={list(summ.keys())}")

    # T25：通知未配置
    st, body, _ = c.req("POST", "/api/v1/notifications/test")
    check("T25", "通知未配置 409 NOT_CONFIGURED", st == 409 and (body or {}).get("code") == "NOT_CONFIGURED",
          "409 NOT_CONFIGURED", f"{st} {body}")

    # T06：撤销授权后手动执行 → AUTH_REQUIRED（临时账号）
    tag = str(int(time.time()))[-6:]
    acc = make_account(c, f"QA-T06-{tag}")
    st, body, _ = authorize(c, acc["id"], "synthetic-qa-token-001")
    check("T06", "MOCK_TOKEN 授权 → 202 validate_job", st == 202 and body.get("validate_job_id"), "202 + validate_job_id", f"{st} {body}")
    vid = (body or {}).get("validate_job_id")
    if vid:
        poll_job(c, vid, 20)
    c.req("DELETE", f"/api/v1/accounts/{acc['id']}/authorization")
    st, body, _ = c.req("POST", "/api/v1/jobs/checkin", {"account_ids": [acc["id"]], "mode": "SIMULATION"})
    jid = (body or {}).get("job_ids", [None])[0]
    job = poll_job(c, jid, 50) if jid else None
    check("T06", "撤销授权 + 手动执行 → AUTH_REQUIRED",
          st == 202 and job is not None and job["state"] == "AUTH_REQUIRED",
          "202 → AUTH_REQUIRED", f"{st} state={job and job['state']}")
    rc = conn.execute("select count(*) from reward_events where account_id=?", (acc["id"],)).fetchone()[0]
    check("T06", "AUTH_REQUIRED 无 reward", rc == 0, "0", str(rc))
    st, body, _ = c.req("GET", f"/api/v1/accounts?platform=minimax_cn&limit=100")
    me = [a for a in (body or {}).get("items", []) if a["id"] == acc["id"]]
    check("T06", "撤销后账号 auth_status=UNCONFIGURED", bool(me) and me[0]["auth_status"] == "UNCONFIGURED",
          "UNCONFIGURED", str(me[0]["auth_status"] if me else None))

    # T15：token 注入串不回显/不入库明文；超长 422
    acc2 = make_account(c, f"QA-T15-{tag}")
    inj = "<script>alert(1)</script>"
    st, body, raw = authorize(c, acc2["id"], inj)
    check("T15", "注入串 token 8–512 可接受且响应不回显", st == 202 and inj.encode() not in raw,
          "202 且响应无明文", f"{st} {raw[:120]!r}")
    st, body, _ = c.req("POST", f"/api/v1/accounts/{acc2['id']}/authorization/token", {"token": "a" * 513})
    check("T15", "超长 token 513 → 422", st == 422, "422", f"{st} {body}")
    row = conn.execute("select ciphertext from credentials where account_id=?", (acc2["id"],)).fetchone()
    plain_hit = row is not None and inj.encode() in bytes(row[0])
    check("T15", "DB 密文不含明文 token", row is not None and not plain_hit, "ciphertext 无明文", f"row={'yes' if row else 'no'} plain={plain_hit}")

    # T21：暂停 / 归档
    st, body, _ = c.req("PUT", "/api/v1/settings", {"paused": True})
    check("T21", "全局暂停可设置", st == 200 and body.get("paused") is True, "paused=true", f"{st} {body.get('paused')}")
    c.req("PUT", "/api/v1/settings", {"paused": False})
    acc3 = make_account(c, f"QA-T21-{tag}")
    st, body, _ = c.req("DELETE", f"/api/v1/accounts/{acc3['id']}")
    check("T21", "归档账号 204", st == 204, "204", str(st))
    st, body, _ = c.req("GET", f"/api/v1/accounts/{acc3['id']}")
    check("T21", "已归档再访问 404", st == 404 and (body or {}).get("code") == "NOT_FOUND", "404 NOT_FOUND", f"{st} {body}")

    # 汇总输出
    passed = sum(1 for r in RESULTS if r["pass"])
    failed = len(RESULTS) - passed
    payload = {
        "base": args.base, "db": str(db), "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "counts": {"total": len(RESULTS), "pass": passed, "fail": failed},
        "results": RESULTS,
        "db_snapshot": counts,
    }
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    (LOG_DIR / "acceptance-api.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    with (LOG_DIR / "acceptance-api.txt").open("w", encoding="utf-8") as fh:
        for r in RESULTS:
            fh.write(f"{'PASS' if r['pass'] else 'FAIL'}  {r['id']}  {r['check']}  期望={r['expected']}  实际={r['actual']}\n")
        fh.write(f"\n合计 {len(RESULTS)}：PASS={passed} FAIL={failed}\n")
    print(f"\n合计 {len(RESULTS)}：PASS={passed} FAIL={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
