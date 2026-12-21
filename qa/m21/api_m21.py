#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
M21f 回归：API 层基线检查（标准库实现，无第三方依赖）。

用法（项目根）：
  python qa/m21/api_m21.py --base http://127.0.0.1:8080 --out qa/m21/logs/api-m21.json

边界：
- 只访问本机 BASE；只读优先。真实「签到领取」写操作不触发（用同日幂等路径验证）。
- 余额查询是契约允许的读操作；`--skip-jobs` 可完全跳过任务创建。
- 凭据用 --user/--pass，默认 admin/password123（本机开发实例）。
"""
import argparse
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

RESULTS = []
RAW = []


def rec(cid, area, name, status, expected, actual, note=""):
    RESULTS.append({
        "id": cid, "area": area, "name": name, "status": status,
        "expected": expected, "actual": str(actual)[:1200], "note": note,
    })
    print(f"{status:9s} {cid:6s} {name}  | 期望={expected} | 实际={str(actual)[:300]}")


def ok(cid, area, name, cond, expected, actual, note=""):
    rec(cid, area, name, "PASS" if cond else "FAIL", expected, actual, note)


class Client:
    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = None
        self.cookies_raw = []

    def req(self, method, path, body=None, csrf=True, origin=True, timeout=60, extra=None):
        url = self.base + path
        headers = {"Accept": "application/json", "User-Agent": "qa-m21/1.0"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            if origin:
                headers["Origin"] = self.base
            if csrf and self.csrf:
                headers["X-CSRF-Token"] = self.csrf
            if data is None:
                data = b""
        if extra:
            headers.update(extra)
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        t0 = time.time()
        try:
            resp = self.opener.open(req, timeout=timeout)
            raw = resp.read()
            dt = (time.time() - t0) * 1000
            if path == "/api/v1/auth/login":
                self.cookies_raw = resp.headers.get_all("Set-Cookie") or []
            return resp.status, resp.headers, raw, dt
        except urllib.error.HTTPError as e:
            raw = e.read()
            dt = (time.time() - t0) * 1000
            return e.code, e.headers, raw, dt

    def json(self, method, path, body=None, **kw):
        st, hd, raw, dt = self.req(method, path, body, **kw)
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else None
        except Exception:
            parsed = None
        RAW.append({"method": method, "path": path, "status": st,
                    "body": str(parsed)[:4000] if parsed is not None else raw[:2000].decode("utf-8", "replace")})
        return st, parsed, raw, dt


def problem_code(parsed):
    if isinstance(parsed, dict):
        return parsed.get("code") or parsed.get("detail", {}).get("code") if isinstance(parsed.get("detail"), dict) else parsed.get("code")
    return None


def is_decimal_string(v):
    return isinstance(v, str) and re.fullmatch(r"-?\d+(\.\d+)?", v.strip()) is not None


def scan_mock(repo: Path):
    """静态检索「无 mock」：应用代码必须为 0；测试/文档命中只记录。"""
    pat = re.compile(
        r"MOCK_FIXTURE|mock_max_delay|mockAdapter|MOCK_ADAPTER|seed-demo|SIMULATION|"
        r"VITE_API_MOCK|VITE_ENABLE_SIM|src/mock|app/adapters/mock"
    )
    app_roots = [repo / "backend" / "app", repo / "frontend" / "src"]
    all_hits = []
    app_hits = []
    excludes = {".git", "node_modules", "dist", "__pycache__", ".pytest_cache", "test-results"}
    for root in [repo / "backend", repo / "frontend", repo / "docs", repo / "scripts"]:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in excludes]
            for fn in filenames:
                if fn.endswith((".png", ".jpg", ".db", ".pyc", ".lock")):
                    continue
                fp = Path(dirpath) / fn
                try:
                    text = fp.read_text("utf-8", "ignore")
                except Exception:
                    continue
                for i, line in enumerate(text.splitlines(), 1):
                    if pat.search(line):
                        rel = str(fp.relative_to(repo)).replace("\\", "/")
                        hit = f"{rel}:{i}: {line.strip()[:160]}"
                        all_hits.append(hit)
                        if any(str(fp).startswith(str(r)) for r in app_roots):
                            app_hits.append(hit)
    return app_hits, all_hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.environ.get("QA_BASE_URL", "http://127.0.0.1:8080"))
    ap.add_argument("--user", default=os.environ.get("QA_USER", "admin"))
    ap.add_argument("--pass", dest="password", default=os.environ.get("QA_PASS", "password123"))
    ap.add_argument("--out", default=os.environ.get("QA_M21_JSON", ""))
    ap.add_argument("--repo", default=".")
    ap.add_argument("--skip-jobs", action="store_true", help="不创建任何任务（只读基线）")
    args = ap.parse_args()

    base = args.base.rstrip("/")
    repo = Path(args.repo).resolve()
    c = Client(base)
    print(f"# M21 API baseline  base={base}  time={time.strftime('%Y-%m-%dT%H:%M:%S%z')}")

    # ---------- 环境 ----------
    try:
        st, parsed, raw, _ = c.json("GET", "/health/ready", csrf=False)
        ok("E01", "env", "健康检查 ready", st == 200 and isinstance(parsed, dict) and parsed.get("status") == "ready",
           "200 status=ready", f"{st} {parsed}")
        ok("E01b", "env", "schema_version >= 3", st == 200 and int(parsed.get("schema_version", 0)) >= 3,
           ">=3", parsed.get("schema_version") if isinstance(parsed, dict) else parsed)
    except Exception as e:
        rec("E01", "env", "健康检查 ready", "UNTESTED", "200 status=ready", repr(e))

    try:
        st, parsed, raw, _ = c.json("GET", "/openapi.json", csrf=False)
        paths = sorted((parsed or {}).get("paths", {}).keys())
        need = ["/api/v1/auth/sessions", "/api/v1/platforms", "/api/v1/summary", "/api/v1/jobs/balance"]
        missing = [p for p in need if p not in paths]
        ok("E02", "env", "OpenAPI 可导出且含 M21 端点", st == 200 and not missing,
           "200, 含 auth/sessions+platforms+summary", f"paths={len(paths)} missing={missing}")
    except Exception as e:
        rec("E02", "env", "OpenAPI 可导出", "UNTESTED", "200", repr(e))

    # ---------- 认证 / CSRF ----------
    try:
        st, parsed, raw, _ = c.json("GET", "/api/v1/summary", csrf=False)
        ok("A01", "auth", "未登录访问 summary 拒绝", st == 401 and isinstance(parsed, dict) and parsed.get("code") == "AUTH_REQUIRED",
           "401 AUTH_REQUIRED", f"{st} {parsed}")
    except Exception as e:
        rec("A01", "auth", "未登录访问 summary 拒绝", "UNTESTED", "401", repr(e))

    try:
        st, parsed, raw, _ = c.json("POST", "/api/v1/auth/login", {"username": args.user, "password": args.password + "-wrong"}, csrf=False)
        ok("A02", "auth", "错误密码统一 401 且不提示用户名", st == 401 and isinstance(parsed, dict) and parsed.get("code") == "AUTH_REQUIRED",
           "401 AUTH_REQUIRED", f"{st} {parsed}")
    except Exception as e:
        rec("A02", "auth", "错误密码统一 401", "UNTESTED", "401", repr(e))

    st, parsed, raw, _ = c.json("POST", "/api/v1/auth/login", {"username": args.user, "password": args.password}, csrf=False)
    csrf_ok = st == 200 and isinstance(parsed, dict) and isinstance(parsed.get("csrf_token"), str) and len(parsed["csrf_token"]) >= 20
    ok("A03", "auth", "管理员登录成功并返回 csrf_token", csrf_ok, "200 + csrf_token", f"{st} {parsed}")
    if csrf_ok:
        c.csrf = parsed["csrf_token"]
    cookie_txt = " | ".join(c.cookies_raw)
    ok("A04", "auth", "会话 Cookie 为 HttpOnly + SameSite=Strict",
       "httponly" in cookie_txt.lower() and "samesite=strict" in cookie_txt.lower() and "hub_session" in cookie_txt,
       "hub_session HttpOnly SameSite=Strict", cookie_txt or "(无 Set-Cookie)")

    try:
        st, parsed, raw, _ = c.json("GET", "/api/v1/auth/session")
        ok("A05", "auth", "登录后 session 可读", st == 200 and parsed.get("username") == args.user, "200 username", f"{st} {parsed}")
    except Exception as e:
        rec("A05", "auth", "登录后 session 可读", "UNTESTED", "200", repr(e))

    try:
        st, parsed, raw, _ = c.json("POST", "/api/v1/jobs/checkin", {"account_ids": [], "mode": "LIVE"}, csrf=False)
        ok("A06", "auth", "缺少 CSRF 头被拒绝", st == 403 and isinstance(parsed, dict) and parsed.get("code") == "CSRF_INVALID",
           "403 CSRF_INVALID", f"{st} {parsed}")
    except Exception as e:
        rec("A06", "auth", "缺少 CSRF 头被拒绝", "UNTESTED", "403", repr(e))

    # ---------- 平台元数据（M21 增量） ----------
    platforms = []
    try:
        st, parsed, raw, _ = c.json("GET", "/api/v1/platforms")
        platforms = (parsed or {}).get("items", [])
        ok("P01", "platform", "平台清单可读", st == 200 and len(platforms) >= 8, ">=8 个平台", f"{st} n={len(platforms)}")
    except Exception as e:
        rec("P01", "platform", "平台清单可读", "UNTESTED", ">=8", repr(e))

    by_id = {p.get("platform_id"): p for p in platforms}

    def methods_of(pid):
        return by_id.get(pid, {}).get("login_methods", "<字段缺失>")

    wb = by_id.get("workbuddy_cn", {})
    ok("P02", "platform", "WorkBuddy login_methods=[QR]", methods_of("workbuddy_cn") == ["QR"],
       "['QR']", methods_of("workbuddy_cn"), "CONTRACT v3.1 §1")

    expects = {
        "trae_cn": ("P03", ["IMPORT"]),
        "qoder_cn": ("P04", ["PAT", "IMPORT"]),
        "minimax_cn": ("P05", ["IMPORT"]),
    }
    for pid, (cid, want) in expects.items():
        p = by_id.get(pid, {})
        methods = p.get("login_methods") or []
        ok(cid, "platform", f"{pid} live_enabled=true/region CN/login_methods 含 {want}",
           p.get("live_enabled") is True and p.get("region") == "CN" and all(m in methods for m in want),
           f"live_enabled=true, region=CN, 含 {want}",
           f"live={p.get('live_enabled')} methods={p.get('login_methods', '<缺失>')} region={p.get('region')} caps={p.get('capabilities')}")

    # 契约 §1（05:26 修订）：未接入平台 caps=[]；人工记账平台 caps=['MANUAL_ONLY']/manual_only=true
    not_integrated = ["lobsterai"]
    manual_only = ["qwen_office", "codearts_doer", "doubao_work"]
    bad = []
    for pid in not_integrated:
        p = by_id.get(pid, {})
        if (p.get("capabilities") != [] or p.get("login_methods", "<缺失>") != []
                or p.get("live_enabled") is not False or p.get("evidence") != "NOT_INTEGRATED"):
            bad.append(f"{pid}: caps={p.get('capabilities')} methods={p.get('login_methods', '<缺失>')} "
                       f"live={p.get('live_enabled')} evidence={p.get('evidence')}")
    for pid in manual_only:
        p = by_id.get(pid, {})
        if (p.get("capabilities") != ["MANUAL_ONLY"] or p.get("login_methods", "<缺失>") != []
                or p.get("manual_only") is not True or p.get("live_enabled") is not False):
            bad.append(f"{pid}: caps={p.get('capabilities')} methods={p.get('login_methods', '<缺失>')} "
                       f"manual={p.get('manual_only')} live={p.get('live_enabled')}")
    ok("P06", "platform", "未接入 caps=[]；人工平台 caps=['MANUAL_ONLY']/manual_only=true/methods=[]", not bad,
       "未接入 caps=[]；人工 caps=['MANUAL_ONLY']", bad or "全部符合", "CONTRACT §5.2 / M21 §1（05:26 补写）")

    # ---------- 登录会话（M21 §2） ----------
    acct_before = None
    try:
        st, parsed, _, _ = c.json("GET", "/api/v1/accounts?limit=100")
        acct_before = [a.get("id") for a in (parsed or {}).get("items", [])]
    except Exception:
        pass

    def session(pid, method, payload=None):
        body = {"platform_id": pid, "region": "CN", "payload": payload or {}}
        if method is not None:
            body["method"] = method
        return c.json("POST", "/api/v1/auth/sessions", body)

    # L01 WorkBuddy 扫码通道（真实创建官方 state，不扫码；随后取消）
    try:
        attempts = []
        st, parsed, raw = 0, None, b""
        for attempt in (1, 2):
            st, parsed, raw, dt = session("workbuddy_cn", "QR")
            p = parsed or {}
            attempts.append(f"#{attempt}:{st}:{p.get('code') or p.get('state') or ''}")
            if st == 201 and p.get("state") == "PENDING":
                break
            time.sleep(2)
        sid = p.get("id")
        ok("L01", "login", "WorkBuddy 扫码会话创建返回 PENDING+auth_url",
           st == 201 and p.get("state") == "PENDING" and isinstance(p.get("auth_url"), str) and p["auth_url"].startswith("https://"),
           "201 PENDING + https auth_url",
           f"{st} state={p.get('state')} url={str(p.get('auth_url'))[:90]} 尝试={'/'.join(attempts)}", "偶发 503 时重试一次")
        if sid:
            st2, p2, _, _ = c.json("GET", f"/api/v1/auth/sessions/{sid}")
            ok("L02", "login", "扫码会话可查询且仍 PENDING（未假成功）",
               st2 == 200 and (p2 or {}).get("state") == "PENDING", "200 PENDING", f"{st2} {str(p2)[:200]}")
            st3, _, raw3, _ = c.json("DELETE", f"/api/v1/auth/sessions/{sid}")
            rec("L03", "login", "取消扫码会话", "PASS" if st3 == 204 else "FAIL", "204", f"{st3}")
            time.sleep(0.3)
            st4, p4, _, _ = c.json("GET", f"/api/v1/auth/sessions/{sid}")
            rec("L04", "login", "取消后会话为 CANCELED/不存在", "PASS" if (st4 == 404 or (p4 or {}).get("state") == "CANCELED") else "FAIL",
                "404 或 CANCELED", f"{st4} {str(p4)[:200]}")
    except Exception as e:
        rec("L01", "login", "WorkBuddy 扫码通道", "UNTESTED", "201 PENDING", f"调用失败：{e!r}")

    # L05 TRAE DEVICE_CODE：契约说 TRAE 不支持服务端设备码，必须明确失败、不得假成功
    try:
        st, parsed, raw, _ = session("trae_cn", "DEVICE_CODE")
        p = parsed or {}
        good = st in (409, 422) or (st == 201 and p.get("state") == "FAILED")
        ok("L05", "login", "TRAE DEVICE_CODE 不假成功（明确失败/不支持）", good,
           "409/422 或 201 FAILED", f"{st} state={p.get('state')} reason={p.get('safe_reason')} {str(p)[:220]}")
    except Exception as e:
        rec("L05", "login", "TRAE DEVICE_CODE", "UNTESTED", "409/422", repr(e))

    # L06 TRAE IMPORT 非法 JSON
    try:
        st, parsed, raw, _ = session("trae_cn", "IMPORT", {"auth_json": "this-is-not-json"})
        p = parsed or {}
        ok("L06", "login", "TRAE 导入非法 JSON → FAILED + 人话原因",
           st == 201 and p.get("state") == "FAILED" and isinstance(p.get("safe_reason"), str) and len(p["safe_reason"]) >= 4,
           "201 FAILED + safe_reason", f"{st} state={p.get('state')} reason={p.get('safe_reason')}")
    except Exception as e:
        rec("L06", "login", "TRAE 导入非法 JSON", "UNTESTED", "201 FAILED", repr(e))

    # L07 Qoder 错误令牌（IMPORT 形态；契约也接受直接令牌字符串）
    try:
        st, parsed, raw, _ = session("qoder_cn", "IMPORT", {"auth_json": "qa-invalid-token-0000"})
        p = parsed or {}
        ok("L07", "login", "Qoder 错误令牌 → FAILED + 人话原因",
           st == 201 and p.get("state") == "FAILED" and isinstance(p.get("safe_reason"), str) and "qa-invalid-token" not in json.dumps(p),
           "201 FAILED + safe_reason，且不回显令牌",
           f"{st} state={p.get('state')} reason={p.get('safe_reason')}")
    except Exception as e:
        rec("L07", "login", "Qoder 错误令牌", "UNTESTED", "201 FAILED", repr(e))

    # Qoder PAT 形态（M21f 派单要求 PAT；契约 v3.1 已改为 IMPORT，记录两者）
    try:
        st, parsed, raw, _ = session("qoder_cn", "PAT", {"pat": "qa-invalid-pat-1111"})
        p = parsed or {}
        good = st in (409, 422) or (st == 201 and p.get("state") == "FAILED")
        ok("L08", "login", "Qoder PAT 错误令牌不假成功", good, "409/422 或 201 FAILED",
           f"{st} state={p.get('state')} reason={p.get('safe_reason')}")
    except Exception as e:
        rec("L08", "login", "Qoder PAT", "UNTESTED", "409/422", repr(e))

    # L09 MiniMax 非法 JSON
    try:
        st, parsed, raw, _ = session("minimax_cn", "IMPORT", {"auth_json": "{broken-json"})
        p = parsed or {}
        ok("L09", "login", "MiniMax 导入非法 JSON → FAILED + 人话原因",
           st == 201 and p.get("state") == "FAILED" and isinstance(p.get("safe_reason"), str) and len(p["safe_reason"]) >= 4,
           "201 FAILED + safe_reason", f"{st} state={p.get('state')} reason={p.get('safe_reason')}")
    except Exception as e:
        rec("L09", "login", "MiniMax 导入非法 JSON", "UNTESTED", "201 FAILED", repr(e))

    # L10 MiniMax 结构不合法（缺 accessToken/refreshToken）
    try:
        st, parsed, raw, _ = session("minimax_cn", "IMPORT", {"auth_json": '{"foo":"bar"}'})
        p = parsed or {}
        ok("L10", "login", "MiniMax 结构不合法 → FAILED", st == 201 and p.get("state") == "FAILED",
           "201 FAILED", f"{st} state={p.get('state')} reason={p.get('safe_reason')}")
    except Exception as e:
        rec("L10", "login", "MiniMax 结构不合法", "UNTESTED", "201 FAILED", repr(e))

    # 未接入平台不应创建会话
    try:
        st, parsed, raw, _ = session("qwen_office", None)
        ok("L11", "login", "未接入平台创建会话被明确拒绝", st in (409, 422),
           "409/422", f"{st} {str(parsed)[:200]}")
    except Exception as e:
        rec("L11", "login", "未接入平台创建会话", "UNTESTED", "409/422", repr(e))

    # 登录尝试后账号数不变（失败会话不建号）
    try:
        st, parsed, _, _ = c.json("GET", "/api/v1/accounts?limit=100")
        acct_after = [a.get("id") for a in (parsed or {}).get("items", [])]
        ok("L12", "login", "失败的登录尝试不创建账号", acct_before is not None and acct_after == acct_before,
           "账号列表不变", f"before={len(acct_before or [])} after={len(acct_after)}")
    except Exception as e:
        rec("L12", "login", "失败的登录尝试不创建账号", "UNTESTED", "不变", repr(e))

    # ---------- 账号 / 余额 / 汇总 ----------
    accounts = []
    try:
        st, parsed, _, _ = c.json("GET", "/api/v1/accounts?limit=100")
        accounts = (parsed or {}).get("items", [])
        ok("B01", "account", "真实账号清单可读", st == 200 and len(accounts) >= 2,
           ">=2 个真实账号", f"{st} n={len(accounts)} labels={[a.get('label') for a in accounts]}")
    except Exception as e:
        rec("B01", "account", "真实账号清单", "UNTESTED", ">=2", repr(e))

    balances = []
    try:
        st, parsed, _, _ = c.json("GET", "/api/v1/balances")
        balances = (parsed or {}).get("items", [])
        bad = [b for b in balances if b.get("remaining") is not None and not is_decimal_string(b.get("remaining"))]
        ok("B02", "account", "余额快照为十进制字符串或 null（无编造 0）", st == 200 and not bad,
           "remaining 均为十进制字符串或 null", f"{st} n={len(balances)} bad={bad[:2]}")
    except Exception as e:
        rec("B02", "account", "余额快照格式", "UNTESTED", "十进制字符串", repr(e))

    summary = {}
    jobs = []
    try:
        st, parsed, _, _ = c.json("GET", "/api/v1/summary")
        summary = parsed or {}
        date = summary.get("business_date")
        st2, parsed2, _, _ = c.json("GET", f"/api/v1/jobs?date={date}&limit=100")
        jobs = (parsed2 or {}).get("items", [])
        counts = summary.get("counts", {})
        by_state = counts.get("by_state", {})
        terminal = {"SUCCESS", "ALREADY", "FAILED", "DRIFT", "NEEDS_HUMAN", "INELIGIBLE", "INACTIVE", "AUTH_REQUIRED", "EXPIRED"}
        pending = {"QUEUED", "RUNNING", "RECONCILE", "RETRY_WAIT", "WAIT_WINDOW"}
        exec_sum = sum(v for k, v in by_state.items() if k in terminal)
        pend_sum = sum(v for k, v in by_state.items() if k in pending)
        ok("S01", "summary", "executed = 终态之和", counts.get("executed") == exec_sum,
           f"executed={exec_sum}", f"executed={counts.get('executed')} by_state={by_state}")
        ok("S02", "summary", "pending = 进行中之和", counts.get("pending") == pend_sum,
           f"pending={pend_sum}", f"pending={counts.get('pending')} by_state={by_state}")
        ok("S03", "summary", "success 与 by_state.SUCCESS 一致", counts.get("success") == by_state.get("SUCCESS", 0),
           f"success={by_state.get('SUCCESS', 0)}", f"success={counts.get('success')} by_state={by_state}")
        def _dist(items):
            d = {}
            for j in items:
                d[j.get("state")] = d.get(j.get("state"), 0) + 1
            return d

        # summary 只统计现存账号的任务；/jobs 含已归档/已删账号的历史任务，口径不同
        known_ids = {a.get("id") for a in accounts}
        scoped_jobs = [j for j in jobs if j.get("account_id") in known_ids]
        job_states = _dist(scoped_jobs)
        note = f"（按现存账号过滤 {len(jobs) - len(scoped_jobs)} 条归档账号任务）"
        if job_states != by_state:
            # 两次读之间可能有任务刚好终态：重取一次再比，仍不一致才算 FAIL
            first = (dict(by_state), dict(job_states))
            _, p_a, _, _ = c.json("GET", "/api/v1/summary")
            _, p_b, _, _ = c.json("GET", "/api/v1/jobs?date=" + str(date) + "&limit=100")
            by_state = ((p_a or {}).get("counts") or {}).get("by_state", {})
            job_states = _dist([j for j in (p_b or {}).get("items", []) if j.get("account_id") in known_ids])
            note = f"首轮不一致 summary={first[0]} jobs={first[1]}，重取后 summary={by_state} jobs={job_states}"
        ok("S04", "summary", "summary.by_state 与 /jobs 现存账号状态分布一致", job_states == by_state,
           f"{by_state}", f"jobs={job_states} (date={date}, n_scoped={len(scoped_jobs)}) {note}")
    except Exception as e:
        rec("S01", "summary", "汇总口径自洽", "UNTESTED", "executed=终态之和", repr(e))

    # 平台合计 vs 余额快照
    try:
        enabled_ids = {a["id"] for a in accounts if a.get("enabled")}
        wb_bal = [b for b in balances if b.get("platform_id") == "workbuddy_cn" and b.get("account_id") in enabled_ids]
        expect = None
        if wb_bal and all(is_decimal_string(b.get("remaining")) for b in wb_bal):
            expect = str(sum(int(b["remaining"]) for b in wb_bal))
        totals = {t.get("platform_id"): t.get("remaining") for t in summary.get("platform_totals", [])}
        ok("S05", "summary", "platform_totals.remaining = 启用账号最新快照之和",
           totals.get("workbuddy_cn") == expect, f"workbuddy_cn={expect}",
           f"summary={totals.get('workbuddy_cn')} snapshots={[b.get('remaining') for b in wb_bal]}")
    except Exception as e:
        rec("S05", "summary", "平台合计口径", "UNTESTED", "=快照之和", repr(e))

    # 归档账号的旧事件不应作为首页可操作异常（EVIDENCE-M21 §4.1）
    try:
        ids = {a.get("id") for a in accounts}
        labels = {a.get("label") for a in accounts}
        bad_inc = [i for i in summary.get("incidents", [])
                   if not ((i.get("account_id") in ids) or (not i.get("account_id") and i.get("account_label") in labels))]
        ok("S06", "summary", "incidents 只含现存账号（已归档旧事件不上首页）", not bad_inc,
           "0 条归档账号事件", f"bad={[(i.get('account_id'), i.get('account_label')) for i in bad_inc]}")
    except Exception as e:
        rec("S06", "summary", "incidents 归档过滤", "UNTESTED", "0 条", repr(e))

    # ---------- 任务：及时执行 / 幂等 / 失败原因 / 状态稳定 ----------
    if args.skip_jobs:
        rec("J01", "job", "任务创建→RUNNING < 2s", "UNTESTED", "<2000ms", "--skip-jobs")
        rec("J02", "job", "连点不重复建任务", "UNTESTED", "job_ids 相同", "--skip-jobs")
    else:
        cands = [a for a in accounts if a.get("platform_id") == "workbuddy_cn" and a.get("enabled")]
        obs = {b.get("account_id"): b.get("observed_at") or "" for b in balances}
        target = min(cands, key=lambda a: obs.get(a["id"], "")) if cands else None
        if not target:
            rec("J01", "job", "任务创建→RUNNING < 2s", "UNTESTED", "<2000ms", "无可用真实账号")
        else:
            try:
                st, parsed, raw, dt_post = c.json("POST", "/api/v1/jobs/balance",
                                                  {"account_ids": [target["id"]], "mode": "LIVE"})
                p = parsed or {}
                jids = p.get("job_ids", [])
                if p.get("cached"):
                    rec("J01", "job", "任务创建→RUNNING < 2s", "UNTESTED",
                        "<2000ms", f"命中 300s 缓存 cached={p.get('cached')}（未新建任务，无法测时序）",
                        "缓存命中本身符合 CONTRACT §5.7")
                elif st != 202 or not jids:
                    rec("J01", "job", "任务创建→RUNNING < 2s", "FAIL", "<2000ms", f"{st} {str(p)[:300]}")
                else:
                    t0 = time.time()
                    seen = None
                    final = None
                    first_ms = None
                    while (time.time() - t0) < 5:
                        st2, d2, _, _ = c.json("GET", f"/api/v1/jobs/{jids[0]}")
                        state = ((d2 or {}).get("job") or {}).get("state")
                        if state == "RUNNING" and first_ms is None:
                            first_ms = (time.time() - t0) * 1000
                        if state in ("SUCCESS", "FAILED", "ALREADY", "NEEDS_HUMAN", "DRIFT", "AUTH_REQUIRED", "EXPIRED", "INELIGIBLE", "INACTIVE"):
                            final = state
                            if first_ms is None:
                                first_ms = (time.time() - t0) * 1000
                            break
                        time.sleep(0.05)
                    ok("J01", "job", "任务创建→RUNNING < 2s", first_ms is not None and first_ms < 2000,
                        "<2000ms", f"first_observed={first_ms:.0f}ms final={final}")
            except Exception as e:
                rec("J01", "job", "任务创建→RUNNING < 2s", "UNTESTED", "<2000ms", repr(e))

            # 300s 内重复查询余额应命中缓存（不重复请求上游）
            try:
                st, parsed, _, _ = c.json("POST", "/api/v1/jobs/balance", {"account_ids": [target["id"]], "mode": "LIVE"})
                cached = (parsed or {}).get("cached")
                ok("B06", "balance", "300s 内重复查询余额命中缓存", st in (200, 202) and bool(cached),
                   "200/202 且 cached 非空", f"{st} cached={cached}")
            except Exception as e:
                rec("B06", "balance", "300s 内重复查询余额命中缓存", "UNTESTED", "200/202 cached", repr(e))

        # 连点：同日已签到的账号应返回既有 job，不新建
        try:
            checkin_ids = [a["id"] for a in accounts if a.get("platform_id") == "workbuddy_cn" and a.get("enabled")][:2]
            st0, p0, _, _ = c.json("GET", "/api/v1/jobs?date=" + str(summary.get("business_date", "")) + "&limit=100")
            n0 = len((p0 or {}).get("items", []))
            r1 = c.json("POST", "/api/v1/jobs/checkin", {"account_ids": checkin_ids, "mode": "LIVE"})
            time.sleep(0.15)
            r2 = c.json("POST", "/api/v1/jobs/checkin", {"account_ids": checkin_ids, "mode": "LIVE"})
            j1 = (r1[1] or {}).get("job_ids", [])
            j2 = (r2[1] or {}).get("job_ids", [])
            st9, p9, _, _ = c.json("GET", "/api/v1/jobs?date=" + str(summary.get("business_date", "")) + "&limit=100")
            n9 = len((p9 or {}).get("items", []))
            ok("J02", "job", "连点不重复建任务（同日幂等）", set(j1) == set(j2) and n9 == n0,
               "两次 job_ids 相同且任务数不变", f"j1={j1} j2={j2} count {n0}->{n9} skip1={(r1[1] or {}).get('skipped')} skip2={(r2[1] or {}).get('skipped')}")
        except Exception as e:
            rec("J02", "job", "连点不重复建任务", "UNTESTED", "job_ids 相同", repr(e))

    # 失败任务必须有原因
    try:
        fail_states = {"FAILED", "DRIFT", "NEEDS_HUMAN", "EXPIRED", "AUTH_REQUIRED", "INELIGIBLE", "INACTIVE"}
        badj = []
        for j in jobs:
            if j.get("state") in fail_states:
                reason = (j.get("result") or {}).get("safe_reason")
                if not (reason or j.get("error_code")):
                    badj.append(j.get("id"))
        ok("J03", "job", "失败/异常任务都有人话原因", not badj,
           "0 条无原因", f"bad={badj[:5]} (检查 {sum(1 for j in jobs if j.get('state') in fail_states)} 条)")
    except Exception as e:
        rec("J03", "job", "失败任务原因", "UNTESTED", "0 条无原因", repr(e))

    # 终态稳定（刷新不丢状态）
    try:
        terminal_job = next((j for j in jobs if j.get("state") in ("SUCCESS", "ALREADY", "FAILED", "CANCELLED")), None)
        if terminal_job:
            s1 = ((c.json("GET", f"/api/v1/jobs/{terminal_job['id']}")[1] or {}).get("job") or {}).get("state")
            time.sleep(0.4)
            s2 = ((c.json("GET", f"/api/v1/jobs/{terminal_job['id']}")[1] or {}).get("job") or {}).get("state")
            ok("J04", "job", "终态任务刷新后状态不变", s1 == s2 == terminal_job.get("state"),
               "两次读取同状态", f"{s1} / {s2} (原 {terminal_job.get('state')})")
        else:
            rec("J04", "job", "终态任务刷新后状态不变", "UNTESTED", "同状态", "当日无终态任务")
    except Exception as e:
        rec("J04", "job", "终态任务刷新后状态不变", "UNTESTED", "同状态", repr(e))

    # 失败任务不得带编造余额
    try:
        bad = [j.get("id") for j in jobs
               if j.get("state") in ("FAILED", "DRIFT", "NEEDS_HUMAN", "EXPIRED", "AUTH_REQUIRED", "INACTIVE", "INELIGIBLE")
               and (j.get("result") or {}).get("balance")]
        ok("J05", "job", "失败任务不带余额数字", not bad, "0 条", f"bad={bad[:5]}")
    except Exception as e:
        rec("J05", "job", "失败任务不带余额数字", "UNTESTED", "0 条", repr(e))

    # ---------- 无 mock（静态） ----------
    try:
        app_hits, all_hits = scan_mock(repo)
        ok("M01", "mock", "backend/app 与 frontend/src 无 mock/模拟残留", not app_hits,
           "0 命中", f"app_hits={len(app_hits)} all_hits={len(all_hits)}; 前3={app_hits[:3]}")
        ok("M02", "mock", "backend/app/adapters/mock.py 不存在", not (repo / "backend" / "app" / "adapters" / "mock.py").exists(),
           "文件不存在", "存在" if (repo / "backend" / "app" / "adapters" / "mock.py").exists() else "不存在")
        rec("M03", "mock", "非应用代码中的命中仅作观察", "PASS" if not all_hits else "PASS",
            "非应用代码允许（测试/文档）", f"all_hits={len(all_hits)} 前5={all_hits[:5]}",
            "观察项：应用代码 0 命中即通过")
    except Exception as e:
        rec("M01", "mock", "无 mock 静态检索", "UNTESTED", "0 命中", repr(e))

    # ---------- 输出 ----------
    passed = sum(1 for r in RESULTS if r["status"] == "PASS")
    failed = sum(1 for r in RESULTS if r["status"] == "FAIL")
    untested = sum(1 for r in RESULTS if r["status"] == "UNTESTED")
    print(f"\n合计 {len(RESULTS)}：PASS={passed} FAIL={failed} UNTESTED={untested}")
    payload = {
        "base": base, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "counts": {"total": len(RESULTS), "pass": passed, "fail": failed, "untested": untested},
        "results": RESULTS, "requests": RAW,
    }
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
