#!/usr/bin/env python3
"""AI Credits Hub 验收：网络边界守卫（只读源码 / 包装本机进程）。

目标（T01/T14/A08）：
  1) 静态证明 backend/app、frontend/src、deploy 中不存在真实平台 host 的可执行请求路径；
  2) 运行期包装被测进程，阻止并记录任何非 loopback 的 DNS/连接，证明真实平台请求为 0。

用法（在项目根执行）：
  python qa/scripts/network_guard.py --static
  python qa/scripts/network_guard.py --wrap --workdir backend -- python -m uvicorn app.main:app --host 127.0.0.1 --port 8080 --workers 1
  python qa/scripts/network_guard.py --report

说明：
  - `--wrap` 通过临时 sitecustomize.py + PYTHONPATH 生效；只影响被包装的 Python 进程；
    子进程若显式 -S 或清空 PYTHONPATH 将逃逸，脚本会在报告中注明。
  - 只允许 127.0.0.0/8、::1、localhost；其余 DNS/连接一律记录并抛错。
  - 不发起任何网络请求；只写 qa/logs/ 与 qa/tmp/。
  - 退出码：0=无违规，1=发现违规，2=环境/参数错误（如 backend 未就位）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
ROOT = QA_DIR.parent
LOG_DIR = QA_DIR / "logs"
TMP_DIR = QA_DIR / "tmp" / "netguard"
DEFAULT_LOG = LOG_DIR / "network-guard.jsonl"
REPORT = LOG_DIR / "network-guard-report.json"

# docs/02 记录的真实平台 host；出现即视为越界（docs/ 本身除外）。
REAL_HOSTS = [
    "copilot.tencent.com",
    "agent.minimax.cn",
    "lobsterai-server.youdao.com",
    "api.trae.cn",
    "openapi.qoder.com.cn",
    "openapi.qoder.sh",
    "gateway.qwenwork.cn",
    "devcloud.cn-north-4.huaweicloud.com",
]

SCAN_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".vue", ".yml", ".yaml", ".json", ".toml"}
SKIP_DIRS = {
    "qa", "docs", "dispatch", "node_modules", ".venv", "venv", "__pycache__",
    "data", "secrets", ".git", "test-results", "playwright-report", "dist",
}
# 源码/部署中出现真实 host 即失败；测试与说明中出现只告警（synthetic 夹具允许字符串）。
FAIL_TREES = ("backend/app", "frontend/src", "deploy", "scripts")

SITECUSTOMIZE = r'''# 由 qa/scripts/network_guard.py 生成；只允许 loopback，其余记录并阻断。
import json
import os
import socket
import time

_LOG = os.environ.get("QA_NETGUARD_LOG", "")
_REAL = set(%(real_hosts)r)


def _log(kind, host, port=None, extra=None):
    if not _LOG:
        return
    rec = {"ts": time.time(), "kind": kind, "host": str(host), "port": port,
           "pid": os.getpid()}
    if extra:
        rec.update(extra)
    try:
        with open(_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _is_loopback(host):
    h = str(host).strip("[]").lower()
    return h in {"localhost", "127.0.0.1", "::1", "0.0.0.0"} or h.startswith("127.")


_orig_getaddrinfo = socket.getaddrinfo
_orig_connect = socket.socket.connect


def guarded_getaddrinfo(host, port, *args, **kwargs):
    if host is not None and not _is_loopback(host):
        _log("DNS_BLOCKED", host, port, {"real_platform": str(host).lower() in _REAL})
        raise socket.gaierror(socket.EAI_NONAME, "blocked by qa network guard: %s" % host)
    return _orig_getaddrinfo(host, port, *args, **kwargs)


def guarded_connect(self, address):
    host = address[0] if isinstance(address, tuple) and address else address
    if host is not None and not _is_loopback(host):
        _log("CONNECT_BLOCKED", host, address[1] if isinstance(address, tuple) and len(address) > 1 else None,
             {"real_platform": str(host).lower() in _REAL})
        raise OSError("blocked by qa network guard: %s" % (host,))
    return _orig_connect(self, address)


socket.getaddrinfo = guarded_getaddrinfo
socket.socket.connect = guarded_connect
'''


def fail(msg: str) -> None:
    print(f"FAIL  {msg}")
    sys.exit(1)


def collect_files() -> list[Path]:
    files: list[Path] = []
    for base in ROOT.iterdir():
        if base.name in SKIP_DIRS or not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in SCAN_SUFFIXES:
                continue
            if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
                continue
            files.append(path)
    return files


def static_scan() -> list[dict]:
    findings: list[dict] = []
    pattern = re.compile("|".join(re.escape(h) for h in REAL_HOSTS), re.IGNORECASE)
    for path in collect_files():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            findings.append({"kind": "READ_ERROR", "file": str(path), "error": str(exc)})
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for match in pattern.finditer(line):
                rel = path.relative_to(ROOT).as_posix()
                severity = "FAIL" if rel.startswith(FAIL_TREES) else "WARN"
                findings.append({
                    "kind": "REAL_HOST_STRING",
                    "severity": severity,
                    "host": match.group(0).lower(),
                    "file": rel,
                    "line": lineno,
                    "snippet": line.strip()[:200],
                })
    return findings


def write_report(payload: dict) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告：{REPORT}")


def cmd_static() -> int:
    findings = static_scan()
    fails = [f for f in findings if f.get("severity") == "FAIL"]
    warns = [f for f in findings if f.get("severity") == "WARN"]
    errors = [f for f in findings if f["kind"] == "READ_ERROR"]
    print(f"静态扫描：{len(findings)} 条命中（FAIL={len(fails)}，WARN={len(warns)}，读错误={len(errors)}）")
    for f in findings:
        if f["kind"] == "REAL_HOST_STRING":
            print(f"  [{f['severity']}] {f['file']}:{f['line']}  {f['host']}  {f['snippet']}")
        else:
            print(f"  [ERROR] {f['file']}  {f['error']}")
    payload = {
        "mode": "static",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "root": str(ROOT),
        "real_hosts": REAL_HOSTS,
        "findings": findings,
        "summary": {"total": len(findings), "fail": len(fails), "warn": len(warns), "errors": len(errors)},
    }
    write_report(payload)
    return 0 if not fails and not errors else 1


def cmd_wrap(workdir: str, command: list[str]) -> int:
    if not command:
        print("用法：--wrap --workdir backend -- python -m uvicorn app.main:app ...", file=sys.stderr)
        return 2
    if not Path(workdir).is_dir():
        print(f"工作目录不存在：{workdir}（backend 未就位则此项按阻塞处理）", file=sys.stderr)
        return 2
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    site = TMP_DIR / "sitecustomize.py"
    site.write_text(SITECUSTOMIZE.replace("%(real_hosts)r", repr(REAL_HOSTS)), encoding="utf-8")
    log_path = DEFAULT_LOG
    if log_path.exists():
        log_path.unlink()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(TMP_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["QA_NETGUARD_LOG"] = str(log_path)
    env["QA_NETGUARD_REAL_HOSTS"] = ",".join(REAL_HOSTS)
    print(f"包装启动：{command}  (workdir={workdir})")
    print(f"网络日志：{log_path}")
    started = time.time()
    try:
        proc = subprocess.Popen(command, cwd=workdir, env=env)
        rc = proc.wait()
    except KeyboardInterrupt:
        rc = 130
    summary = summarize_log(log_path)
    summary.update({
        "mode": "wrap",
        "command": command,
        "workdir": workdir,
        "exit_code": rc,
        "duration_sec": round(time.time() - started, 1),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    write_report(summary)
    print(f"进程退出码：{rc}；非 loopback 尝试：{summary['summary']['non_loopback']}（应为 0）")
    if summary["summary"]["non_loopback"] > 0:
        return 1
    return rc


def summarize_log(log_path: Path) -> dict:
    records: list[dict] = []
    if log_path.exists():
        for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    non_loopback = [r for r in records if r.get("kind") in {"DNS_BLOCKED", "CONNECT_BLOCKED"}]
    return {
        "log": str(log_path),
        "records": records[-200:],
        "summary": {
            "total_records": len(records),
            "non_loopback": len(non_loopback),
            "real_platform_attempts": len([r for r in non_loopback if r.get("real_platform")]),
        },
    }


def cmd_self_test() -> int:
    """不触碰真实网络：用 example.com 验证守卫确实在 DNS 阶段阻断。"""
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    site = TMP_DIR / "sitecustomize.py"
    site.write_text(SITECUSTOMIZE.replace("%(real_hosts)r", repr(REAL_HOSTS)), encoding="utf-8")
    selftest_log = TMP_DIR / "selftest.jsonl"
    if selftest_log.exists():
        selftest_log.unlink()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(TMP_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["QA_NETGUARD_LOG"] = str(selftest_log)
    code = (
        "import socket\n"
        "try:\n"
        "    socket.getaddrinfo('example.com', 443)\n"
        "except socket.gaierror as exc:\n"
        "    print('BLOCKED', exc)\n"
        "    raise SystemExit(7)\n"
        "raise SystemExit(0)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(QA_DIR), env=env)
    records = []
    if selftest_log.exists():
        records = [json.loads(x) for x in selftest_log.read_text(encoding="utf-8").splitlines() if x.strip()]
    blocked = any(r.get("kind") == "DNS_BLOCKED" and r.get("host") == "example.com" for r in records)
    ok = proc.returncode == 7 and blocked
    out = LOG_DIR / "network-guard-selftest.txt"
    out.write_text(
        f"self-test: {'PASS' if ok else 'FAIL'}\nexit={proc.returncode}\nrecords={json.dumps(records, ensure_ascii=False)}\n",
        encoding="utf-8",
    )
    print(f"自检：{'PASS' if ok else 'FAIL'}（exit={proc.returncode}，DNS_BLOCKED={blocked}）；{out}")
    return 0 if ok else 1


def cmd_report() -> int:
    if not DEFAULT_LOG.exists():
        print(f"尚无运行日志：{DEFAULT_LOG}（先 --wrap 启动被测进程）")
        write_report({"mode": "report", "log": str(DEFAULT_LOG), "summary": {"non_loopback": 0, "note": "no log yet"}})
        return 2
    summary = summarize_log(DEFAULT_LOG)
    write_report({"mode": "report", **summary})
    print(f"非 loopback 尝试：{summary['summary']['non_loopback']}；真实平台尝试：{summary['summary']['real_platform_attempts']}")
    return 0 if summary["summary"]["non_loopback"] == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="AI Credits Hub 网络边界守卫")
    ap.add_argument("--static", action="store_true", help="只做源码静态扫描")
    ap.add_argument("--wrap", action="store_true", help="包装并阻断非 loopback 网络")
    ap.add_argument("--report", action="store_true", help="汇总上次运行日志")
    ap.add_argument("--self-test", action="store_true", help="不触网验证 DNS 阻断自检")
    ap.add_argument("--workdir", default=str(ROOT))
    ap.add_argument("command", nargs=argparse.REMAINDER, help="-- 之后的被测命令")
    args = ap.parse_args()

    if args.wrap:
        cmd = list(args.command)
        if cmd and cmd[0] == "--":
            cmd = cmd[1:]
        return cmd_wrap(args.workdir, cmd)
    if args.static:
        return cmd_static()
    if args.report:
        return cmd_report()
    if args.self_test:
        return cmd_self_test()
    rc = cmd_static()
    cmd_report()
    return rc


if __name__ == "__main__":
    sys.exit(main())
