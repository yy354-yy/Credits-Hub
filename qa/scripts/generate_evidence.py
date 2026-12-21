#!/usr/bin/env python3
"""生成本轮 qa/api/*.md 证据文件并回写 TEST-MATRIX 状态（数据来自实际执行日志）。

只写 qa/；所有“未测/FAIL”均按实际执行如实标注。
"""
from __future__ import annotations

import re
from pathlib import Path

QA = Path(__file__).resolve().parents[1]
API = QA / "api"
MATRIX = QA / "TEST-MATRIX.md"

COMMON_ENV = ("Windows 本机；独立库 qa/tmp/qa-run2/hub.db（HUB_DB_PATH），HUB_KEY_FILE=qa/tmp/qa-run2/hub.key，"
              "HUB_LIVE_ENABLED=false；服务 http://127.0.0.1:8081（网络守卫包装）；"
              "后端 67 passed；前端 build 成功 + Vitest 44 passed。")

E = {}

# ---------------- T01–T25 ----------------
E["T01"] = ("PASS", "LIVE 一律 409 且无真实平台请求",
    "docs/09 §2 T01；CONTRACT §0/§5.2/§5.5",
    "登录后 GET /api/v1/platforms；POST /api/v1/jobs/checkin mode=LIVE；运行 qa/scripts/network_guard.py --static。",
    "8 平台 live_enabled=false、approval_ref=null；LIVE 返回 409 LIVE_NOT_APPROVED（problem+json + trace_id）；"
    "静态扫描 backend/app、frontend/src、deploy 无真实平台 host（仅 tests/unit/test_redaction.py 的 synthetic 字符串，WARN 2）。",
    "qa/logs/acceptance-api.txt、qa/logs/network-guard-report.json、qa/logs/backend-pytest.txt")
E["T02"] = ("PASS", "模拟签到全流程 SUCCESS 且余额/unit 正确",
    "docs/09 §2 T02；CONTRACT §6/§7/§8",
    "seed 后取 模拟-MiniMax-1（调度自动执行）；GET /jobs、GET /balances?account_id=；查询 reward_events。",
    "job SUCCESS；result.reward.amount=\"120\"、unit=minimax_points、live=false、evidence=MOCK_FIXTURE；余额 remaining=\"1240\"、completeness=EXACT；reward_events 恰 1 行；外网 0。",
    "qa/logs/acceptance-api.txt、qa/logs/backend-pytest.txt")
E["T03"] = ("PASS", "ALREADY 不产生新奖励",
    "docs/09 §2 T03；CONTRACT §5.5/§6",
    "取 模拟-MiniMax-2 的 job；查 reward_events。",
    "state=ALREADY，result.reward=null，reward_events 0 行。",
    "qa/logs/acceptance-api.txt")
E["T04"] = ("PASS", "INELIGIBLE/INACTIVE/WAIT_WINDOW 分别判定且不领取",
    "docs/09 §2 T04；CONTRACT §5.5/§8",
    "分别读取 模拟-Trae-1、模拟-Qoder-2、模拟-Trae-2 的 job；查 claim_intents。",
    "三账号分别为 INELIGIBLE / INACTIVE / WAIT_WINDOW；均 reward=null、claim_intents=0。",
    "qa/logs/acceptance-api.txt、qa/logs/backend-pytest.txt")
E["T05"] = ("PASS", "未知/缺失字段 → DRIFT，不写不假成功",
    "docs/09 §2 T05；CONTRACT §6；docs/06 §3",
    "取 模拟-Lobster-2 的 DRIFT 路径；查 drift_events/result。",
    "state=DRIFT，reward=null，drift_events 1 行（含 contract_version/fingerprint/safe_summary）。",
    "qa/logs/acceptance-api.txt、qa/logs/backend-pytest.txt")
E["T06"] = ("PASS", "撤销授权后手动执行 → AUTH_REQUIRED，无刷新/无奖励",
    "docs/09 §2 T06；CONTRACT §5.3/§7",
    "创建临时账号 → PATCH enabled → authorization/start+token（MOCK_TOKEN）→ VALIDATE SUCCESS → DELETE authorization → POST checkin。",
    "202 建 job；轮询终态 AUTH_REQUIRED；账号 auth_status=UNCONFIGURED；reward_events=0；无真实刷新请求。",
    "qa/logs/acceptance-api.txt、qa/logs/backend-pytest.txt")
E["T07"] = ("PASS", "NEEDS_HUMAN/INELIGIBLE 停止且无设备切换（403/验证码未见夹具）",
    "docs/09 §2 T07；CONTRACT §6；BANLIST §1",
    "取 模拟-WorkBuddy-2 的 NEEDS_HUMAN；静态扫描 device/fingerprint/DPAPI/CDP。",
    "state=NEEDS_HUMAN，无 reward；backend/app 无设备标识/DPAPI/CDP 代码（fingerprint 仅为 drift 字段）。"
    "**未覆盖：403/验证码/设备认证故障夹具后端未提供，未实测。**",
    "qa/logs/acceptance-api.txt、qa/logs/backend-pytest.txt")
E["T08"] = ("未测", "429/9074 遵从 Retry-After 且写不盲重试",
    "docs/09 §2 T08；CONTRACT §3/§7；docs/06 §3",
    "未执行：后端未提供 429/9074 synthetic 故障夹具；MockAdapter 只有 §8 的确定性结果。",
    "已单独验证登录限频 429（见 T16），但与任务 Retry-After 语义不同。该项保持未测，不写 PASS。",
    "qa/api/T16.md、qa/TEST-MATRIX.md §8")
E["T09"] = ("PASS", "同日重复点击/主备时间共享同一 job",
    "docs/09 §2 T09；CONTRACT §7；docs/05 §2",
    "对 MiniMax-1 同日连续两次 POST /jobs/checkin；查全库 dedup_key 重复。",
    "两次均 202 且返回同一 job_id；dedup_key 全库无重复；修改 schedule 后既有 job 不变（后端测试覆盖）。",
    "qa/logs/acceptance-api.txt、qa/logs/backend-pytest.txt")
E["T10"] = ("PASS", "QUEUED/RUNNING/SENT_UNKNOWN 三种断电恢复",
    "docs/09 §2 T10；docs/06 §3；docs/05 §2",
    "qa/scripts/crash_recovery.py：独立账号建 job → 改写 qa/tmp DB 为三种崩溃点 → 重启 8081 → verify。",
    "queued：SUCCESS；running（过期租约）：SUCCESS、fence=2；sent-unknown：NEEDS_HUMAN、intent 唯一、幂等键未变、claim 写尝试 0。dedup_key 均无重复。",
    "qa/logs/crash-recovery.jsonl、qa/tmp/crash-queued.json、qa/tmp/crash-running.json、qa/tmp/crash-sent-unknown.json")
E["T11"] = ("PASS", "领取确认/无法确认：RECONCILE 不重复 claim",
    "docs/09 §2 T11；CONTRACT §6；docs/06 §3",
    "同 T10 的 sent-unknown 场景；检查 claim_intents、attempts、reward。",
    "终态 NEEDS_HUMAN（无法确认）；claim_intents=1、idempotency_key 不变、claim 写尝试≤1、reward=0；未发生第二次 claim。",
    "qa/logs/crash-recovery.jsonl、qa/tmp/crash-sent-unknown.json")
E["T12"] = ("PASS", "余额旧快照 stale、未知不是 0、历史缺口",
    "docs/09 §2 T12；CONTRACT §5.6；docs/06 §3",
    "将 MiniMax-2 最新快照 observed_at 改到 1000s 前 → GET /balances；GET /balances/history。",
    "stale=true；remaining 仍为旧值 '1120'（未变 0）；history 返回 points/gaps 结构、缺失不回填 0。"
    "真实网络超时路径未注入（后端测试覆盖失败保留旧快照逻辑）。",
    "qa/logs/acceptance-api.txt、qa/logs/api-edge-checks.txt")
E["T13"] = ("未测", "凭据换版本/身份改变后旧 job 禁止继续",
    "docs/09 §2 T13；docs/06 §1；docs/05 §2",
    "未执行：无“更换 credential.version/主体”夹具或操作入口；现有测试只覆盖撤销授权（T06）。",
    "代码有密文绑定 account/platform/format/version 的逻辑，但未实测版本变更后的 job 中止与不串号，故不写 PASS。",
    "qa/TEST-MATRIX.md §8、backend/app/services/credentials.py（只读审查）")
E["T14"] = ("未测", "恶意上游地址/重定向/超大 body 阻断",
    "docs/09 §2 T14；docs/06 §1；BANLIST §1",
    "已执行：network_guard --static（0 FAIL）、--self-test（example.com DNS 被阻断）、backend test_no_network。",
    "真实平台 host 静态 0；运行期非 loopback 阻断自检 PASS。**未覆盖：恶意重定向/2MiB body/IP 内网地址无专项夹具，未实测，故整项未测。**",
    "qa/logs/network-guard-report.json、qa/logs/network-guard-selftest.txt、qa/logs/backend-pytest.txt")
E["T15"] = ("PASS", "token/注入串不明文出现在响应/日志/审计/库",
    "docs/09 §2 T15；CONTRACT §5.3；BANLIST §1.7",
    "提交 `\"<script>alert(1)</script>\"`、513 字符 token；查响应、credentials 密文、audit_log、服务日志。",
    "注入串 202 且响应仅返回 validate_job_id，不含 token；513 → 422；DB 密文不含明文；audit_log 记录 'mock token stored (redacted)'；日志无注入串/令牌。",
    "qa/logs/acceptance-api.txt、qa/logs/T15-injection.log（如未生成则以 acceptance-api 为准）")
E["T16"] = ("PASS", "会话/CSRF/Origin 失败均拒绝且不可执行",
    "docs/09 §2 T16；CONTRACT §3；docs/06 §2",
    "错 CSRF PATCH；伪造 Origin POST；登出后 GET；连续错误登录 12 次。",
    "错 CSRF → 403 CSRF_INVALID；伪造 Origin → 403 CSRF_INVALID；登出 → 401 AUTH_REQUIRED；第 10 次错误登录起 429。状态均未改变。",
    "qa/logs/acceptance-api.txt、qa/logs/api-edge-checks.txt")
E["T17"] = ("PASS", "时区/窗口/DST 按账号时区，不跨天补",
    "docs/09 §2 T17；CONTRACT §5.4；docs/05 §1",
    "PUT schedule 非法时区/跨日窗口/合法配置；单测 business_date(America/New_York)。",
    "非法时区 422、跨日 422、合法配置返回 next_run_at=2026-12-17T02:20:00Z；单测确认 America/New_York 业务日；错过窗口不补由状态机/测试覆盖。",
    "qa/logs/acceptance-api.txt、qa/logs/backend-pytest.txt")
E["T18"] = ("PASS", "模拟与真实隔离，LIVE 永不产生 job",
    "docs/09 §2 T18；CONTRACT §0/§4/§6",
    "查 jobs.mode；LIVE 请求；前端运行记录检查“模拟”标识。",
    "DB 仅 SIMULATION；LIVE 409；前端六页均显示“模拟”/“真实平台未获许可，仅模拟与人工提醒”。",
    "qa/logs/acceptance-api.txt、qa/logs/cdp-e2e.txt、qa/screenshots/desktop-1440-runs.png")
E["T19"] = ("PASS", "不跨单位求和/不混淆余额与累计",
    "docs/09 §2 T19；CONTRACT §5.6/§5.7；docs/03 §2",
    "GET /summary；GET /balances；前端总览/额度页。",
    "platform_totals 含 5 种 unit（minimax_points/workbuddy_credits/lobster_credits/trae_credits/qoder_credits），无跨单位 total 字段；前端按单位分开展示。",
    "qa/logs/acceptance-api.txt、qa/logs/cdp-e2e.txt")
E["T20"] = ("PASS", "备份一致性/丢密钥拒绝启动",
    "docs/09 §2 T20；docs/08 §4；docs/05 §1",
    "SQLite online backup → qa/artifacts/db-backup/；PRAGMA integrity_check；以不存在的 HUB_KEY_FILE 启动 8083。",
    "备份成功且 integrity_check=ok；缺密钥启动被拒绝并提示先 gen-key（不自动生成、不恢复明文）。**还原库启动未单独执行**（同一 DB 已多次重启）。",
    "qa/logs/T20-missing-key.err.log、qa/artifacts/db-backup/hub-backup.db")
E["T21"] = ("PASS", "暂停/归档/撤销授权无新执行，已发只确认",
    "docs/09 §2 T21；CONTRACT §5.3/§5.8",
    "PUT settings paused=true/false；归档临时账号后 GET；对已执行 job 取消。",
    "暂停可设置/恢复；归档 204、再访问 404 NOT_FOUND；已执行 job 取消 409 JOB_ALREADY_SENT（不谎称取消成功）。"
    "**暂停期间“不取新任务”未做 30s 级计时实测**，由后端 scheduler 测试覆盖。",
    "qa/logs/acceptance-api.txt、qa/logs/api-edge-checks.txt")
E["T22"] = ("PASS", "第二实例被单实例锁拒绝",
    "docs/09 §2 T22；docs/04 §1；CONTRACT §0",
    "同一 HUB_DB_PATH 启动第二个 uvicorn（8082）。",
    "第二实例启动失败并报 ConfigError：“另一个后端实例正在使用同一个数据库（单实例锁）…”，未出现双执行。",
    "qa/logs/T22-second-worker.err.log")
E["T23"] = ("PASS", "10 账号并发不重复，队列准确（72h 未测）",
    "docs/09 §2 T23；CONTRACT §7；docs/08 §5",
    "qa/scripts/concurrency_check.py：10 个 seed 账号并发 POST checkin；查 dedup/job 计数。",
    "10 个 202、10 个互异 job_id、job 总数 23→23（未新建重复）、dedup 无重复；用时 0.09s。**连续 72h 与内存曲线未测**。",
    "qa/logs/T23-concurrency.json、qa/logs/T23-concurrency.txt")
E["T24"] = ("PASS", "移动端 390 账号页无横向溢出（第二轮回归）",
    "docs/09 §2 T24；docs/07 §5；CONTRACT §9",
    "node qa/scripts/cdp_e2e.mjs 四尺寸六页；node qa/scripts/cdp_probe.mjs 定位。",
    "第二轮 80/80 检查通过；probe：mobile-390 /accounts docScrollWidth=380、bodyScrollWidth=380、innerWidth=390（第一轮 437>390）。"
    "修复范围仅前端样式 frontend/src/styles/tokens.css：`.switch{position:relative}` + `.switch input{clip-path:inset(50%)}`，把隐藏复选框收进自身盒内；表格仍由 .table-wrap overflow:auto 局部滚动，未改页面结构。",
    "qa/logs/cdp-e2e.txt、qa/logs/cdp-e2e.json、qa/logs/cdp-overflow-probe.json、qa/screenshots/mobile-390-accounts.png")
E["T25"] = ("PASS", "通知未配置 409；outbox 重试有界",
    "docs/09 §2 T25；CONTRACT §5.8；docs/06 §4",
    "POST /notifications/test（未配置）；后端 test_outbox_retention。",
    "409 NOT_CONFIGURED；后端测试覆盖 outbox PENDING/RETRY/FAILED 上限与去重，签到结果不受影响。真实外部 webhook 未发送（BANLIST）。",
    "qa/logs/acceptance-api.txt、qa/logs/backend-pytest.txt")

# ---------------- P01–P15 ----------------
P = {
 "P01": ("未测", "WorkBuddy active=false / today_checked_in 缺失",
   "docs/09 §3 WorkBuddy；docs/02 §2.1", "无 synthetic 故障夹具（seed 仅 SUCCESS/NEEDS_HUMAN）；真实平台禁止。",
   "未实测；代码无真实 WB adapter，无法构造该响应。", "qa/TEST-MATRIX.md §8"),
 "P02": ("未测", "WorkBuddy 10001/企业 403/total_credits 不当余额",
   "docs/09 §3 WorkBuddy；E14", "无 10001/403 的 synthetic 夹具。",
   "未实测；WB-2 的 NEEDS_HUMAN 可证“非成功”，但 10001 歧义未复现。", "qa/api/T07.md"),
 "P03": ("PASS", "WorkBuddy 双账号预置结果与禁用状态",
   "docs/09 §3 WorkBuddy；CONTRACT §8", "seed 后执行/读取两账号 job。",
   "WB-1 SUCCESS(100)/余额 800；WB-2 NEEDS_HUMAN；平台 live=false、manual_only=false、approval_ref=null。",
   "qa/logs/acceptance-api.txt"),
 "P04": ("未测", "MiniMax 七日数组/重复 day_no/claim_result 未知/bonus/details 缺失",
   "docs/09 §3 MiniMax；docs/02 §2.2", "无对应 synthetic 夹具；MockAdapter 只有 §8 两账号结果。",
   "未实测；无法验证复杂字段规则，未写 PASS。", "qa/TEST-MATRIX.md §8"),
 "P05": ("PASS", "MiniMax 双账号结果与余额完整性",
   "docs/09 §3 MiniMax；CONTRACT §8", "读取 MiniMax-1/-2 job 与余额。",
   "MM-1 SUCCESS(120)/1240/EXACT；MM-2 ALREADY/1120（after stale 修改前）；单位 minimax_points。",
   "qa/logs/acceptance-api.txt"),
 "P06": ("未测", "LobsterAI slot/revision/idempotency/完整性",
   "docs/09 §3 LobsterAI；docs/02 §2.3", "无 slot/revision/actions 缺 check_in 夹具。",
   "未实测；Lobster-2 DRIFT 只证明缺失字段路径，未覆盖 slot/revision 规则。", "qa/api/T05.md"),
 "P07": ("PASS", "LobsterAI 预置成功结果与到期桶",
   "docs/09 §3 LobsterAI；CONTRACT §8", "读取 Lobster-1 job/余额/桶。",
   "SUCCESS(50)、余额 450、单位 lobster_credits；到期桶存在（seed 5 桶）。", "qa/logs/acceptance-api.txt"),
 "P08": ("未测", "Trae code=0 回查/1005/9074/9095/设备缺失",
   "docs/09 §3 Trae；docs/02 §2.4", "无对应 synthetic 夹具；真实设备授权禁止。",
   "未实测；Trae-1/-2 仅覆盖 INELIGIBLE/WAIT_WINDOW。", "qa/api/T04.md"),
 "P09": ("PASS", "Trae 预置 INELIGIBLE/WAIT_WINDOW 且不领取",
   "docs/09 §3 Trae；CONTRACT §8", "读取两账号 job/claim_intents。",
   "Trae-1 INELIGIBLE、Trae-2 WAIT_WINDOW；claim_intents 均 0；平台 live=false。", "qa/logs/acceptance-api.txt"),
 "P10": ("未测", "Qoder 免费版资格/CN-global 隔离/活动窗口/usage",
   "docs/09 §3 Qoder；docs/02 §2.5", "无 campaign synthetic 夹具；真实平台禁止。",
   "未实测；仅 Qoder-1/-2 预置状态可用。", "qa/TEST-MATRIX.md §8"),
 "P11": ("PASS", "Qoder 预置 ALREADY/INACTIVE",
   "docs/09 §3 Qoder；CONTRACT §8", "读取 Qoder-1/-2 job/余额。",
   "Qoder-1 ALREADY、Qoder-2 INACTIVE；均无 reward；余额单位 qoder_credits。", "qa/logs/acceptance-api.txt"),
 "P12": ("PASS", "千问办公仅人工、不触发签到 404",
   "docs/09 §3 千问；docs/02 §2.6；CONTRACT §5.2", "GET /platforms；后端 test_manual_only_platform_rejects_jobs。",
   "qwen_office manual_only=true、capabilities=[MANUAL_ONLY]、live=false；手动平台 job 请求 409 CONTRACT_NOT_VERIFIED / skipped MANUAL_ONLY（pytest）。",
   "qa/logs/backend-pytest.txt、qa/logs/acceptance-api.txt"),
 "P13": ("PASS", "CodeArts 仅人工、claim/confirm 未实现",
   "docs/09 §3 CodeArts；docs/02 §2.7；CONTRACT §5.2", "GET /platforms；manifest/测试审查。",
   "codearts_doer manual_only=true、live=false；无真实 adapter/claim/confirm 路径（LIVE 409）。真实语义未测。", "qa/logs/backend-pytest.txt"),
 "P14": ("PASS", "豆包不实现真实 HTTP/CDP",
   "docs/09 §3 豆包；docs/02 §2.8；CONTRACT §5.2", "GET /platforms；静态扫描 CDP/device。",
   "doubao_work manual_only=true、live=false；backend/app 无 CDP/Playwright/设备指纹代码。", "qa/logs/backend-pytest.txt、qa/api/A08.md"),
 "P15": ("PASS", "8 平台清单与 CONTRACT §8 一致",
   "docs/09 §3；CONTRACT §8；BANLIST §2", "GET /platforms；对照 8 平台字段。",
   "8 平台 id/unit/capability 一致；5 个自动平台 live=false、approval_ref=null；3 个人工平台 manual_only=true；无国际版占位。", "qa/logs/acceptance-api.txt"),
}

# ---------------- A01–A10 ----------------
A = {
 "A01": ("PASS", "seed 后 8 平台/10 账号，重复执行不重复建",
   "docs/09 §4；CONTRACT §8/§10", "python -m app.cli seed-demo 两次；查 DB/GET。",
   "第一次 platforms=8 accounts_created=10 snapshots=10；第二次 accounts_created=0 accounts_existing=10 snapshots=0；"
   "10 个“模拟-*”账号、8 平台，approval_ref=null、live_enabled=0。", "qa/logs/acceptance-api.txt、qa/logs/backend-pytest.txt"),
 "A02": ("PASS", "seed 幂等与初始快照/桶",
   "docs/09 §4；CONTRACT §10", "同 A01；查 balance_snapshots/balance_buckets。",
   "seed 二次执行行数不变；10 条初始快照、5 个到期桶（后端 REPORT/测试）；账号余额 1240/800/450 等按 §8。", "qa/logs/backend-pytest.txt"),
 "A03": ("未测", "10 账号连续 3 个业务日模拟",
   "docs/09 §4“模拟连续运行3天”", "未执行：本轮未推进 3 个业务日/未用加速时钟跑满 3 天。",
   "已有单日 10 账号全终态、幂等与恢复证据，但不能替代 3 天连续；保持未测。", "qa/logs/acceptance-api.txt"),
 "A04": ("PASS", "OpenAPI 与冻结契约端点路径一致（第二轮回归）",
   "docs/09 §4；CONTRACT §5/§6/§10", "python -m app.cli export-openapi；对比 CONTRACT §5；实测回调路径（api_edge_checks A04 三项）。",
   "OpenAPI 可导出 24 paths；**契约路径 `/api/v1/authorization/callback` 实测 409 AUTH_MODE_UNSUPPORTED**（v1 不实现 OAuth 回调，符合 CONTRACT §5.3），"
   "旧实现路径 `/api/v1/accounts/authorization/callback` 已移除、实测 404 NOT_FOUND；后端 pytest 67 passed。修复范围仅 backend/app/api/accounts.py 路由声明。",
   "qa/artifacts/openapi.json、qa/logs/api-edge-checks.txt、qa/logs/backend-pytest.txt"),
 "A05": ("PASS", "迁移/约束/WAL/外键/备份完整性",
   "docs/09 §4；docs/05 §1；docs/08 §4", "新库启动迁移；PRAGMA；sqlite backup。",
   "schema_version=1；journal_mode=wal；dedup_key 唯一索引存在；备份 integrity_check=ok；重复启动不重复迁移。", "qa/logs/acceptance-api.txt、qa/artifacts/db-backup/hub-backup.db"),
 "A06": ("未测", "72h 内存曲线/2C2G 资源",
   "docs/09 §4；docs/08 §5；docs/03 §4", "未执行 72h；本机无 Docker/Linux 2C2G。",
   "本轮只做了短时功能验证，未采样 72h RSS，不声称通过。", "qa/TEST-MATRIX.md §6 N03"),
 "A07": ("PASS", "六页控制台四尺寸可导航、状态文字正确、无控制台错误",
   "docs/09 §4；docs/07 §5；CONTRACT §9", "node qa/scripts/cdp_e2e.mjs（Chromium CDP）：登录→六页×四尺寸。",
   "第二轮 80/80 全通过（第一轮 79/80）：登录成功、六页均渲染、四尺寸关键词/状态映射（领取成功/今日已领/契约变化）正确、控制台异常 0；"
   "第一轮唯一的移动端账号页溢出已在 T24 回归中修复。", "qa/logs/cdp-e2e.txt、qa/logs/cdp-e2e.json、qa/screenshots/*.png"),
 "A08": ("PASS", "无隐藏接口/凭据采集/设备切换/跨单位求和",
   "docs/09 §4；BANLIST §1", "OpenAPI 路由清单；静态扫描 v-html/localStorage/真实 host/device/CDP；前端打包检查。",
   "24 条路径均为契约端点；无 v-html；localStorage 仅主题/侧栏（ui.ts）；backend/app 无真实平台 host/设备标识；"
   "summary 无跨单位 total。", "qa/artifacts/openapi.json、qa/logs/network-guard-report.json"),
 "A09": ("PASS", "安全项 T14/T15/T16 与日志脱敏抽查",
   "docs/09 §4；docs/03 §4", "T15/T16 实测 + 审计/日志抽查 + 依赖清单审查。",
   "T15/T16 PASS；audit_log 中 token 记录为 redacted；服务日志无 token/注入串；限频 429 生效。"
   "T14 的恶意重定向/超大 body 未实测、独立第三方审计无（如实记录）。", "qa/logs/acceptance-api.txt、qa/logs/api-edge-checks.txt"),
 "A10": ("PASS", "交付定位与文案一致，不宣称自动签到",
   "docs/09 §4；EVIDENCE-M0；PROGRESS", "核对 README/前端文案/平台接口。",
   "README 明示“管理/提醒 + 模拟框架”“0 个平台获准”；UI 常驻“真实平台未获许可，仅模拟与人工提醒”；所有平台 live=false。", "qa/logs/cdp-e2e.txt、README.md（只读）"),
}

# ---------------- D01–D10 ----------------
D = {
 "D01": ("PASS", "Compose/Dockerfile 安全基线静态审查（Docker 未跑）",
   "docs/08 §1/§3；CONTRACT §1", "静态审查 deploy/ 三文件 + README §4。",
   "非 root 10001、read_only、cap_drop ALL、no-new-privileges、768m/1.5CPU/pids128、单 worker、healthy、日志轮转均一致；"
   "发现 README --build 与 compose 注释 build 不一致等 8 条风险（见 qa/deploy-review.md）。**Docker 实跑未测**。", "qa/api/D01.md、qa/deploy-review.md"),
 "D02": ("未测", "docker compose config", "docs/08 §3", "本机无 Docker，未执行。",
   "替代证据：YAML 人工逐项核对（deploy-review）。", "qa/deploy-review.md"),
 "D03": ("未测", "docker compose up/ps", "docs/08 §3", "本机无 Docker，未执行。",
   "不得声称镜像已构建/容器已运行。", "qa/deploy-review.md"),
 "D04": ("PASS", "本地等价 health/live、health/ready", "docs/08 §3；CONTRACT §5.9", "curl 8081/8080 health。",
   "live 200 ok；ready 200，schema_version=1、queue_heartbeat_at、live_enabled=false；/api 错误不回 HTML。", "qa/logs/acceptance-api.txt、qa/logs/smoke-integration-8080.txt"),
 "D05": ("未测", "docker stats 容器 RSS/CPU", "docs/08 §3/§5", "本机无 Docker，未执行。",
   "只有本地进程功能验证，无容器 stats；72h 亦未测。", "qa/TEST-MATRIX.md §6 N03"),
 "D06": ("PASS", "日志脱敏与轮转配置", "docs/08 §3", "检索 qa/logs 与后端日志；静态审查 logging 配置。",
   "服务日志仅 trace/方法/路径/状态/耗时；无 token/Authorization/原始响应；compose json-file 5m×3。Docker logs 实跑未测。", "qa/logs/backend-pytest.txt、qa/deploy-review.md"),
 "D07": ("PASS", "重启后队列恢复（本地等价）", "docs/08 §3；docs/06 §3", "crash_recovery 三次重启 8081。",
   "QUEUED 恢复执行、RUNNING 过期租约重跑、SENT_UNKNOWN 只对账；单实例锁防止双跑。", "qa/logs/crash-recovery.jsonl"),
 "D08": ("未测", "HTTPS 反代/Secure Cookie 真实链路", "docs/08 §2；CONTRACT §3", "无生产域名/TLS/反代；仅静态审查配置。",
   "配置要求已记录；真实 TLS 链路未测。", "qa/deploy-review.md"),
 "D09": ("PASS", "密钥/权限/只读根静态审查", "docs/08 §1/§4；docs/06 §1", "静态审查 deploy/ + key 生成/缺 key 启动。",
   "secret 只读挂载、/data 唯一可写、uid 10001、tmpfs；gen-key 0600；缺 key 拒绝启动且不自动生成。", "qa/deploy-review.md、qa/logs/T20-missing-key.err.log"),
 "D10": ("PASS", "备份/恢复演练（本地）", "docs/08 §4；docs/05 §2", "sqlite backup + integrity_check + 多次重启同一库。",
   "integrity_check=ok；同 key 可启动；缺 key 明确失败需重授权。SENT_UNKNOWN 对账见 T10/T11。", "qa/artifacts/db-backup/hub-backup.db、qa/logs/crash-recovery.jsonl"),
}

ALL = {"T": E, "P": P, "A": A, "D": D}


def write_evidence():
    API.mkdir(parents=True, exist_ok=True)
    for table in ALL.values():
        for cid, (status, title, source, steps, actual, ev) in table.items():
            text = f"""# {cid}｜{title}

- 状态：**{status}**
- 需求来源：{source}
- 环境：{COMMON_ENV}
- 执行：{steps}
- 实际结果：{actual}
- 证据：{ev}
- 说明：本文件由 qa/scripts/generate_evidence.py 依据本轮实际日志生成；未测/FAIL 均未包装为通过。
"""
            (API / f"{cid}.md").write_text(text, encoding="utf-8")


def update_matrix():
    status_map = {}
    for table in ALL.values():
        for cid, row in table.items():
            status_map[cid] = row[0]
    lines = MATRIX.read_text(encoding="utf-8").splitlines()
    out = []
    changed = 0
    for line in lines:
        if not line.startswith("|"):
            out.append(line)
            continue
        raw = line.strip().strip("|")
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", raw)]
        if cells and re.fullmatch(r"(T|P|A|D)\d{2}", cells[0]) and len(cells) == 8:
            cid = cells[0]
            if cid in status_map:
                cells[6] = status_map[cid]
                # 证据统一指向 qa/api/<id>.md（D01 保留双证据）
                if cid == "D01":
                    cells[5] = "`qa/api/D01.md`、`qa/deploy-review.md`"
                else:
                    cells[5] = f"`qa/api/{cid}.md`"
                out.append("| " + " | ".join(cells) + " |")
                changed += 1
                continue
        out.append(line)
    MATRIX.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"matrix rows updated: {changed}")


if __name__ == "__main__":
    write_evidence()
    update_matrix()
    print("evidence files written:", len(E) + len(P) + len(A) + len(D))
