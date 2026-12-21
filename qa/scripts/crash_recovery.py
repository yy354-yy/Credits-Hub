#!/usr/bin/env python3
"""AI Credits Hub 验收：崩溃/重启恢复脚本骨架（T10/T11，只操作 qa 临时库）。

三个阶段（可重复执行）：
  1) mutate：通过 API 正常创建一个模拟 job，然后按场景改写 qa/tmp DB 状态；
  2) 重启被测后端（人工或 --restart-cmd）；
  3) verify：轮询 API 并检查 DB 不变量（幂等键、reward、intent、fence）。

场景：
  queued        QUEUED 未执行时断电 → 重启后应恢复执行并到终态；
  running       RUNNING 租约过期 → 应回到 QUEUED 后重跑（模拟可重跑）；
  sent-unknown  意图已置 SENT_UNKNOWN → 只允许 RECONCILE，不得直接重发 claim。

用法（项目根）：
  python qa/scripts/crash_recovery.py --db qa/tmp/qa.db --scenario queued --phase mutate
  # 重启后端 ...
  python qa/scripts/crash_recovery.py --db qa/tmp/qa.db --scenario queued --phase verify

  # 或让脚本执行重启命令：
  python qa/scripts/crash_recovery.py --db qa/tmp/qa.db --scenario running --phase all \
      --restart-cmd "python -m uvicorn app.main:app --host 127.0.0.1 --port 8080 --workers 1" \
      --workdir backend

安全：
  - 只接受路径中同时含 qa 与 tmp 的 DB（--allow-any-db 可显式覆盖，但不建议）；
  - 不修改 backend/frontend 源码；
  - 记录写在 qa/tmp/crash-<scenario>-<job>.json 与 qa/logs/crash-recovery.jsonl。
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
ROOT = QA_DIR.parent
RESULT_DIR = QA_DIR / "tmp"
LOG_DIR = QA_DIR / "logs"
TERMINAL = {
    "SUCCESS", "ALREADY", "INELIGIBLE", "INACTIVE", "AUTH_REQUIRED", "EXPIRED",
    "CANCELLED", "DRIFT", "FAILED", "NEEDS_HUMAN",
}
INFLIGHT = {"QUEUED", "RUNNING", "RECONCILE", "RETRY_WAIT", "WAIT_WINDOW"}


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf: str | None = None

    def request(self, method: str, path: str, body=None) -> tuple[int, dict | None]:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Accept": "application/json", "Origin": self.base}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if self.csrf and method not in {"GET", "HEAD"}:
            headers["X-CSRF-Token"] = self.csrf
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=15) as resp:
                raw, status = resp.read(), resp.status
        except urllib.error.HTTPError as exc:
            raw, status = exc.read(), exc.code
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = None
        return status, parsed


def now() -> int:
    return int(time.time())


def connect(db: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
    return row is not None


def resolve_account(client: Client, wanted: str | None) -> dict:
    status, body = client.request("GET", "/api/v1/accounts?limit=100")
    if status != 200 or not body:
        raise SystemExit(f"读取账号失败：HTTP {status} {body}")
    accounts = body.get("items", [])
    if not accounts:
        raise SystemExit("没有账号：先执行 seed-demo")
    if not wanted:
        return accounts[0]
    for acct in accounts:
        if wanted in {acct.get("id"), acct.get("label")}:
            return acct
    raise SystemExit(f"找不到账号：{wanted}")


def login(client: Client, username: str, password: str) -> None:
    status, body = client.request("POST", "/api/v1/auth/login", {"username": username, "password": password})
    if status != 200 or not body or not body.get("csrf_token"):
        raise SystemExit(f"登录失败：HTTP {status}")
    client.csrf = body["csrf_token"]


def health(base: str) -> bool:
    try:
        with urllib.request.urlopen(base.rstrip("/") + "/health/live", timeout=5) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError):
        return False


def record_path(scenario: str) -> Path:
    return RESULT_DIR / f"crash-{scenario}.json"


def save_record(scenario: str, payload: dict) -> Path:
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    path = record_path(scenario)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_record(scenario: str) -> dict:
    path = record_path(scenario)
    if not path.exists():
        raise SystemExit(f"没有 mutate 记录：{path}；先执行 --phase mutate")
    return json.loads(path.read_text(encoding="utf-8"))


def mutate(args, client: Client, conn: sqlite3.Connection) -> int:
    acct = resolve_account(client, args.account)
    aid = acct["id"]
    status, body = client.request("POST", "/api/v1/jobs/checkin", {"account_ids": [aid], "mode": "SIMULATION"})
    if status != 202 or not (body or {}).get("job_ids"):
        raise SystemExit(f"创建模拟 job 失败：HTTP {status} {body}")
    job_id = body["job_ids"][0]
    time.sleep(0.05)  # 让执行器可能已开始；随后立即改写为崩溃点
    row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        raise SystemExit(f"DB 中找不到 job {job_id}")
    pre_state = row["state"]
    if pre_state in TERMINAL:
        raise SystemExit(
            f"job {job_id} 已到终态 {pre_state}，改写会制造假重复；请换一个未执行账号或清空 qa 临时库后重试"
        )
    reward_before = conn.execute("SELECT count(*) FROM reward_events WHERE job_id=?", (job_id,)).fetchone()[0]
    intent_before = None

    conn.execute("BEGIN IMMEDIATE")
    if args.scenario == "queued":
        conn.execute(
            "UPDATE jobs SET state='QUEUED', lease_until=NULL, lease_owner=NULL, updated_at=? WHERE id=?",
            (now(), job_id),
        )
    elif args.scenario == "running":
        conn.execute(
            "UPDATE jobs SET state='RUNNING', lease_until=?, lease_owner='qa-crash', updated_at=? WHERE id=?",
            (now() - 5, now(), job_id),
        )
    elif args.scenario == "sent-unknown":
        existing = conn.execute(
            "SELECT * FROM claim_intents WHERE job_id=? AND step='claim'", (job_id,)
        ).fetchone()
        if existing:
            intent_before = dict(existing)
            key = existing["idempotency_key"]
            conn.execute(
                "UPDATE claim_intents SET state='SENT_UNKNOWN', updated_at=? WHERE id=?",
                (now(), existing["id"]),
            )
        else:
            key = f"qa-crash-{job_id}"
            conn.execute(
                "INSERT INTO claim_intents (id, job_id, step, remote_activity_id, idempotency_key, state, created_at, updated_at)"
                " VALUES (?, ?, 'claim', NULL, ?, 'SENT_UNKNOWN', ?, ?)",
                (f"qa-intent-{job_id}", job_id, key, now(), now()),
            )
        # 崩溃后可能停在 RECONCILE；不得把状态改成可直接重发
        conn.execute("UPDATE jobs SET state='RECONCILE', updated_at=? WHERE id=?", (now(), job_id))
    conn.commit()

    payload = {
        "scenario": args.scenario,
        "job_id": job_id,
        "account_id": aid,
        "account_label": acct.get("label"),
        "pre_state": pre_state,
        "mutated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "db": args.db,
        "base": args.base,
        "reward_count_before": reward_before,
        "intent_before": intent_before,
    }
    path = save_record(args.scenario, payload)
    print(f"已写入崩溃点：{args.scenario}  job={job_id}  pre_state={pre_state}")
    print(f"记录：{path}")
    if args.restart_cmd:
        cmd = shlex.split(args.restart_cmd, posix=(os.name != "nt"))
        print(f"重启命令：{cmd}")
        subprocess.Popen(cmd, cwd=args.workdir)
        print("已启动新进程；等待就绪后执行 --phase verify")
    else:
        print("下一步：重启后端进程，然后执行 --phase verify")
    return 0


def wait_job(client: Client, job_id: str, timeout: int) -> dict | None:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        status, body = client.request("GET", f"/api/v1/jobs/{job_id}")
        if status == 200 and body:
            last = body.get("job", body)
            if last.get("state") in TERMINAL:
                return last
        time.sleep(1.0)
    return last


def verify(args, client: Client, conn: sqlite3.Connection) -> int:
    rec = load_record(args.scenario)
    job_id = rec["job_id"]
    if not health(args.base):
        raise SystemExit(f"后端未就绪：{args.base}（先启动被测后端）")
    login(client, args.username, args.password)
    job = wait_job(client, job_id, args.timeout)
    if not job:
        raise SystemExit(f"轮询 job {job_id} 失败")
    state = job.get("state")
    checks: list[tuple[str, bool, str]] = []

    checks.append(("job 到达终态", state in TERMINAL, f"state={state}"))
    dup = conn.execute(
        "SELECT dedup_key, count(*) c FROM jobs GROUP BY dedup_key HAVING c>1"
    ).fetchall()
    checks.append(("dedup_key 无重复", not dup, str([dict(r) for r in dup])))
    rewards = conn.execute("SELECT count(*) FROM reward_events WHERE job_id=?", (job_id,)).fetchone()[0]
    checks.append(("该 job reward ≤1", rewards <= 1, f"count={rewards}"))
    intents = conn.execute("SELECT * FROM claim_intents WHERE job_id=?", (job_id,)).fetchall()
    checks.append(("claim_intent 唯一", len(intents) <= 1, f"count={len(intents)}"))
    if args.scenario == "sent-unknown":
        checks.append(("intent 保留 SENT_UNKNOWN/CONFIRMED/REJECTED", len(intents) == 1, f"count={len(intents)}"))
        if len(intents) == 1:
            key_now = intents[0]["idempotency_key"]
            before = (rec.get("intent_before") or {}).get("idempotency_key")
            checks.append(("幂等键未变化", before in (None, key_now), f"before={before} now={key_now}"))
            claim_attempts = conn.execute(
                "SELECT count(*) FROM attempts WHERE job_id=? AND lower(phase) LIKE '%%claim%%'", (job_id,)
            ).fetchone()[0]
            checks.append(("claim 写尝试 ≤1（不重发）", claim_attempts <= 1, f"claim_attempts={claim_attempts}"))
    lease_left = conn.execute("SELECT state, lease_until, fence FROM jobs WHERE id=?", (job_id,)).fetchone()
    checks.append(("无残留过期租约", lease_left is None or lease_left["lease_until"] in (None, 0, -1)
                   or lease_left["state"] in TERMINAL, str(dict(lease_left) if lease_left else None)))

    ok = all(c[1] for c in checks)
    for name, passed, detail in checks:
        print(f"{'PASS' if passed else 'FAIL'}  {name}  {detail}")
    result = {"scenario": args.scenario, "job_id": job_id, "state": state, "checks": checks, "pass": ok,
              "verified_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with (LOG_DIR / "crash-recovery.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(result, ensure_ascii=False) + "\n")
    save_record(args.scenario, {**rec, "verify": result})
    print(f"\n结论：{'PASS' if ok else 'FAIL'}（证据 qa/logs/crash-recovery.jsonl）")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="崩溃/重启恢复验收")
    ap.add_argument("--db", required=True, help="qa/tmp 下的临时 DB")
    ap.add_argument("--base", default=os.environ.get("QA_BASE_URL", "http://127.0.0.1:8080"))
    ap.add_argument("--username", default=os.environ.get("HUB_SMOKE_USER", "admin"))
    ap.add_argument("--password", default=os.environ.get("HUB_SMOKE_PASSWORD", ""))
    ap.add_argument("--account", default=None, help="账号 id 或 label，缺省用第一个")
    ap.add_argument("--scenario", choices=["queued", "running", "sent-unknown"], default="queued")
    ap.add_argument("--phase", choices=["mutate", "verify", "all"], default="all")
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--restart-cmd", default=None)
    ap.add_argument("--workdir", default=str(ROOT / "backend"))
    ap.add_argument("--allow-any-db", action="store_true")
    args = ap.parse_args()

    db = Path(args.db).resolve()
    if not db.exists():
        raise SystemExit(f"DB 不存在：{db}（先启动后端并 seed）")
    if not args.allow_any_db and not ({"qa", "tmp"} <= set(part.lower() for part in db.parts)):
        raise SystemExit(f"拒绝操作非 qa/tmp 的 DB：{db}（需要时显式 --allow-any-db）")
    if not args.password:
        raise SystemExit("缺少口令：--password 或 HUB_SMOKE_PASSWORD")

    conn = connect(str(db))
    if not table_exists(conn, "jobs"):
        raise SystemExit("DB 中没有 jobs 表：迁移未执行或路径不对")
    client = Client(args.base)

    if args.phase in {"mutate", "all"}:
        if not health(args.base):
            raise SystemExit(f"后端未就绪：{args.base}；此项按阻塞处理")
        login(client, args.username, args.password)
        rc = mutate(args, client, conn)
        if args.phase == "mutate":
            return rc
        if args.restart_cmd:
            time.sleep(3)
    if args.phase in {"verify", "all"}:
        return verify(args, client, conn)
    return 2


if __name__ == "__main__":
    sys.exit(main())
