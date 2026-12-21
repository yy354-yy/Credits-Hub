#!/usr/bin/env python3
"""AI Credits Hub 验收：TEST-MATRIX.md 结构与覆盖率自检（无被测代码也可运行）。

检查：
  1) 8 个必需列存在；
  2) T01–T25、P01–P15、A01–A10、D01–D10、N01–N08 全部存在；
  3) 每行状态属于 PASS/FAIL/未测/阻塞；
  4) 每行证据路径非空（允许 N 类写“—”或替代证据）；
  5) 证据文件存在性：PASS/FAIL 行必须指向存在的 qa 文件（未测/阻塞可不存在）；
  6) 重复 ID / 空备注告警。

用法：python qa/scripts/matrix_check.py [--missing-ok]
退出码：0=结构通过；1=有错误。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

QA = Path(__file__).resolve().parents[1]
MATRIX = QA / "TEST-MATRIX.md"
COLUMNS = ["ID", "需求来源", "前置条件", "步骤/命令", "预期（契约级）", "证据路径", "当前状态", "备注"]
EXPECTED = {
    "T": [f"T{i:02d}" for i in range(1, 26)],
    "P": [f"P{i:02d}" for i in range(1, 16)],
    "A": [f"A{i:02d}" for i in range(1, 11)],
    "D": [f"D{i:02d}" for i in range(1, 11)],
    "N": [f"N{i:02d}" for i in range(1, 9)],
}
STATUSES = ("PASS", "FAIL", "未测", "阻塞")
ID_RE = re.compile(r"^(T|P|A|D|N)\d{2}$")


def cells(line: str) -> list[str]:
    # 支持 Markdown 表格内的转义管道 \|；按未转义的 | 切分并去掉首尾空段
    body = line.strip().strip("|")
    parts = [p.strip().replace("\\|", "|") for p in re.split(r"(?<!\\)\|", body)]
    return parts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--missing-ok", action="store_true", help="只告警，不因证据文件缺失失败")
    args = ap.parse_args()

    if not MATRIX.exists():
        print(f"FAIL  矩阵不存在：{MATRIX}")
        return 1
    lines = MATRIX.read_text(encoding="utf-8").splitlines()

    header = None
    rows: list[dict] = []
    errors: list[str] = []
    warnings: list[str] = []

    for lineno, line in enumerate(lines, 1):
        if not line.startswith("|"):
            continue
        cols = cells(line)
        if cols and cols[0] == "ID" and "需求来源" in cols:
            if header is None:
                header = cols
            continue
        if not cols or not ID_RE.match(cols[0]):
            continue
        rows.append({"line": lineno, "cols": cols, "id": cols[0]})

    if header is None:
        print("FAIL  找不到表头（首列为 ID 的表格行）")
        return 1
    missing_cols = [c for c in COLUMNS if c not in header]
    if missing_cols:
        errors.append(f"缺少必需列：{missing_cols}（实际表头：{header}）")
    if len(header) != 8:
        warnings.append(f"表头列数={len(header)}，期望 8：{header}")

    seen: dict[str, int] = {}
    for row in rows:
        rid, cols = row["id"], row["cols"]
        if rid in seen:
            errors.append(f"{rid} 重复（行 {seen[rid]} 与 {row['line']}）")
        seen[rid] = row["line"]
        if len(cols) != 8:
            errors.append(f"{rid} 列数={len(cols)}，期望 8（行 {row['line']}）")
            continue
        status, evidence, note = cols[6], cols[5], cols[7]
        if not any(s in status for s in STATUSES):
            errors.append(f"{rid} 状态非法：{status!r}（行 {row['line']}）")
        if not evidence or evidence in {"—", "-"}:
            if not rid.startswith("N"):
                errors.append(f"{rid} 证据路径为空（行 {row['line']}）")
        if not note:
            warnings.append(f"{rid} 备注为空（行 {row['line']}）")
        # PASS/FAIL 必须有真实证据文件（允许 qa/api/xxx.md 或 qa/logs/*.log 等）
        if "PASS" in status or "FAIL" in status:
            first = evidence.split("、")[0].split(",")[0].strip().strip("`")
            if first.startswith("qa/"):
                if not (QA.parent / first).exists():
                    msg = f"{rid} 标 {status} 但证据不存在：{first}（行 {row['line']}）"
                    (warnings if args.missing_ok else errors).append(msg)
            elif first and not first.startswith(("http", "—")):
                warnings.append(f"{rid} 证据路径不是 qa/ 相对路径：{first}（行 {row['line']}）")

    for prefix, ids in EXPECTED.items():
        for rid in ids:
            if rid not in seen:
                errors.append(f"缺少条目：{rid}")

    counts = {p: sum(1 for r in rows if r["id"].startswith(p)) for p in EXPECTED}
    status_counts = {s: 0 for s in STATUSES}
    for row in rows:
        if len(row["cols"]) >= 7:
            for s in STATUSES:
                if s in row["cols"][6]:
                    status_counts[s] += 1
                    break

    print(f"矩阵：{MATRIX}")
    print(f"条目：{len(rows)}  分类：{counts}")
    print(f"状态：{status_counts}")
    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"FAIL  {e}")
    print("结论：", "PASS" if not errors else "FAIL")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
