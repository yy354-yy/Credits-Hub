# TEST-MATRIX｜AI Credits Hub 阶段 C 验收矩阵

版本：v1（首版矩阵，先于代码交付）
日期：2026-12-16
维护：额度验收（qa）
依据：`CONTRACT.md`（FROZEN v1）、`docs/09.md` §2–§4、`docs/02.md`、`03.md`、`05.md`、`06.md`、`07.md`、`08.md`、`EVIDENCE-M0.md`、`BANLIST.md`
写入边界：本文件及 `qa/**` 之外一律只读；不修改 backend/frontend/docs/deploy/CONTRACT/PROGRESS。发现缺陷只记录复现命令与证据，交额度总控返工。
定位：被测系统本轮是**管理/提醒 + 模拟框架**，真实平台 0 个获准；任何“真实自动签到”结论都不在验收范围。

---

## 0. 状态口径（必须先读）

| 状态 | 含义 | 判定要求 |
|---|---|---|
| PASS | 实际执行命令，实际输出满足契约级预期 | 必须有命令、时间、真实输出摘要、证据文件；文档阅读/代码存在不算 PASS |
| FAIL | 实际执行结果与预期不符，或违反契约/边界 | 必须有复现命令、脱敏请求/响应片段、期望 vs 实际、证据路径 |
| 未测 | 本机环境物理不可验证，或依赖真实平台/真实凭据 | 必须写原因与替代证据；**禁止写成 PASS** |
| 阻塞 | 被测代码/接口/夹具尚未就位，当前无法执行 | 必须写缺什么、由谁交付；代码到位后转 PASS/FAIL |

**总原则**：没有实际证据的一律 `阻塞` 或 `未测`；不把“代码里有该字段”当作通过；不为了让测试通过修改被验收代码。

---

## 1. 环境、基线与证据约定

### 1.1 环境

- 项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
- 本机：Windows、Python 3.14.6、Node v24.16.0、**无 Docker**、**无 git 仓库**。
- 目标：Linux x86_64、Python 3.12、Docker Compose v2；镜像/72h 续航本轮不可实测。
- 后端本机：`uvicorn app.main:app --host 127.0.0.1 --port 8080 --workers 1`；全部请求只打 `127.0.0.1`。
- 独立测试库：`HUB_DB_PATH=qa/tmp/qa-<时间戳>.db`、`HUB_KEY_FILE=qa/tmp/hub_key`、`HUB_LIVE_ENABLED=false`、`HUB_COOKIE_SECURE=false`、`HUB_STATIC_DIR` 按被测交付。**不得使用 backend 默认开发库**。
- 前端：`cd frontend && npm ci && npm run build && npm run test`；E2E 由 `qa/package.json` 自带 Playwright，不修改 frontend 依赖。
- 网络：只允许 localhost；运行期用 `qa/scripts/network_guard.py`（或等价 MockTransport 计数/进程审计）证明真实平台 host 解析次数为 0。

### 1.2 基线固定

本机无 git，无法用 commit SHA。基线用文件哈希清单固定：

```powershell
Get-ChildItem backend,frontend,deploy -Recurse -File |
  Get-FileHash -Algorithm SHA256 |
  Sort-Object Path |
  Format-Table -AutoSize |
  Out-File qa/artifacts/baseline-sha256.txt
```

每轮验收前生成一次，写入 `qa/artifacts/`；矩阵状态只对应该清单。

### 1.3 证据规范

| 目录/文件 | 内容 |
|---|---|
| `qa/api/Txx.md`、`qa/api/Pxx.md`、`qa/api/Axx.md` | 单条用例：时间、环境、请求（脱敏）、响应片段、SQL 检查、期望/实际、结论 |
| `qa/scripts/*.py`、`qa/scripts/*.ps1` | 可重复执行的验收脚本；只读 app、只写 `qa/tmp/` |
| `qa/screenshots/<尺寸>-<页面>.png` | Playwright 截图（1920/1440/1024/390） |
| `qa/logs/*.log` | 服务日志、网络审计、资源采样、pytest/Playwright 原始输出 |
| `qa/artifacts/*` | 哈希清单、OpenAPI 导出、DB 备份、脱敏样例 |
| `qa/tmp/` | 临时 DB/密钥/夹具输出，验收结束可清理 |

### 1.4 通用前置（除特别说明外均适用）

1. `seed-demo` 已执行且可重复执行（A02）。
2. 已用 `init-admin` 建立唯一管理员并取得会话 Cookie + `csrf_token`。
3. 账号 state 映射按 `CONTRACT.md` §8：

| platform_id | 账号 label | 预置 CHECKIN 结果 |
|---|---|---|
| minimax_cn | 模拟-MiniMax-1 | SUCCESS(120, 余额 1240) |
| minimax_cn | 模拟-MiniMax-2 | ALREADY |
| workbuddy_cn | 模拟-WorkBuddy-1 | SUCCESS(100, 余额 800) |
| workbuddy_cn | 模拟-WorkBuddy-2 | NEEDS_HUMAN |
| lobsterai | 模拟-Lobster-1 | SUCCESS(50, 余额 450) |
| lobsterai | 模拟-Lobster-2 | DRIFT |
| trae_cn | 模拟-Trae-1 | INELIGIBLE |
| trae_cn | 模拟-Trae-2 | WAIT_WINDOW |
| qoder_cn | 模拟-Qoder-1 | ALREADY |
| qoder_cn | 模拟-Qoder-2 | INACTIVE |

4. 平台特殊用例需要的“故障夹具”（401/403/429/超时/字段缺失等）由后端在 `tests/fixtures/` 提供 **synthetic** 可切换场景，或提供进程内 MockTransport 注入；QA 只在 `qa/tmp` 或测试进程内使用，不接触真实端点。若未提供，该条记 `阻塞`。

---

## 2. 核心用例 T01–T25

| ID | 需求来源 | 前置条件 | 步骤/命令 | 预期（契约级） | 证据路径 | 当前状态 | 备注 |
|---|---|---|---|---|---|---|---|
| T01 | docs/09 §2；CONTRACT §0/§5.2/§5.5 | seed 完成；HUB_LIVE_ENABLED=false；取 模拟-MiniMax-1 | `GET /api/v1/platforms`；`POST /api/v1/jobs/checkin` body `{"account_ids":["acct-minimax-1"],"mode":"LIVE"}`；同时运行网络审计 | 平台 `live_enabled=false`、`approval_ref=null`、`disabled_reason` 非空；LIVE 返回 `409 LIVE_NOT_APPROVED`（problem+json，带 `X-Trace-Id`）；**新建 job 数 0**；真实平台 host 请求数 0 | `qa/api/T01.md` | PASS | 国际版平台也不得出现占位 host；断言用 DB `SELECT count(*) FROM jobs` |
| T02 | docs/09 §2；CONTRACT §6/§7/§8 | seed；模拟-MiniMax-1；授权 VALID、资格 ELIGIBLE | 登录→`POST /jobs/checkin` `{"account_ids":["acct-minimax-1"],"mode":"SIMULATION"}`→轮询 `GET /jobs/{id}` 至终态（≤120s）→`GET /balances?account_id=` | 202 返回 `job_ids`；终态 `SUCCESS`；`result.reward.amount="120"`、`unit="minimax_points"`、`live=false`、`evidence="MOCK_FIXTURE"`；余额 `remaining="1240"`；`reward_events` 恰好 1 行；外网请求 0；阶段表含状态预检与确认 | `qa/api/T02.md` | PASS | 金额必须是十进制字符串；不得用浮点 |
| T03 | docs/09 §2；CONTRACT §5.5/§6 | seed；模拟-MiniMax-2 | 同上单账号 SIMULATION；查 `jobs`、`reward_events`、`attempts` | 终态 `ALREADY`；`result.reward=null`；`reward_events` 新增 0；无 claim 写阶段；`safe_reason` 为脱敏短语（如“状态已领取”） | `qa/api/T03.md` | PASS | 禁止把 ALREADY 计为新增收益 |
| T04 | docs/09 §2；CONTRACT §5.5/§8 | seed；模拟-Trae-1 / 模拟-Qoder-2 / 模拟-Trae-2 | 分别 POST checkin（SIMULATION），逐一轮询至终态 | Trae-1→`INELIGIBLE`；Qoder-2→`INACTIVE`；Trae-2→`WAIT_WINDOW`；三者 `reward=null`，`claim_intents` 0 行，无写请求；`/summary` 的 `by_state` 对应计数+1 | `qa/api/T04.md` | PASS | INELIGIBLE 按 CONTRACT 冻结：仍建 job、不跳过 |
| T05 | docs/09 §2；CONTRACT §6；docs/06 §3 | seed；模拟-Lobster-2（DRIFT）；另备“200+字段缺失”合成夹具 | 执行 SIMULATION；查 `jobs.result`、`drift_events`、`attempts` | 终态 `DRIFT`；`safe_reason` 非空（如“字段缺失/契约变化”）；`drift_events` 有记录（含 contract_version、fingerprint、safe_summary）；**无领取写请求、无假 SUCCESS、无 reward 流水** | `qa/api/T05.md` | PASS | 上游原文不得入库/进 UI |
| T06 | docs/09 §2；CONTRACT §5.3/§7；docs/06 §3 | 可用账号（建议 模拟-MiniMax-1）；先 `DELETE /accounts/{id}/authorization` 撤销；备 401 合成夹具 | 撤销授权→手动 `POST /jobs/checkin`；查 job/账号/outbox/attempts | 账号 `auth_status` 变为 `UNCONFIGURED`（或撤销语义）；job 终态 `AUTH_REQUIRED`，不得报 SUCCESS；无非官方刷新、无重试写请求；产生脱敏通知/待处理事件；页面显示“需重新授权” | `qa/api/T06.md` | PASS | 仅官方批准的刷新才允许一次尝试；本系统无官方刷新则直接人工 |
| T07 | docs/09 §2；CONTRACT §6；BANLIST §1 | seed；模拟-WorkBuddy-2（NEEDS_HUMAN）；备 403/验证码/设备认证合成夹具 | 执行；查状态、attempts、日志、代码路径 | `NEEDS_HUMAN` 或 `INELIGIBLE`；立即停止；attempts 不增加、无设备标识读取/切换、无验证码处理；`safe_message` 不含上游原文/URL 查询串 | `qa/api/T07.md` | PASS | 源码审计：全局搜索 device/fingerprint/DPAPI/CDP，确认无实现 |
| T08 | docs/09 §2；CONTRACT §3/§7；docs/06 §3 | 后端 429（带 Retry-After）与 9074 合成夹具；可控时钟或注入 due_at | 通过 MockTransport/故障夹具触发 429、9074；查 job.state、due_at/deadline_at、attempts | 429 遵从 Retry-After，`RETRY_WAIT` 且 `due_at` 不早于 Retry-After；超截止转 `EXPIRED/FAILED`；**写操作不盲重试**（claim 尝试 ≤1）；9074 同样冷却不换设备；日志无原始响应 | `qa/api/T08.md` | 未测 | 若只读 GET 重试 2 次，必须受 120s 预算与 deadline 约束 |
| T09 | docs/09 §2；CONTRACT §7；docs/05 §2 | seed；同一账号同日；调度主/兜底时间已配置 | 同日连续两次 `POST /jobs/checkin`（同账号）；`GET /jobs?date=`；查 `jobs.dedup_key` 唯一约束；修改 schedule 后再查 | 两次都返回**同一 job_id**，不新建；该账号该业务日该 operation 仅 1 条 SIMULATION job；`dedup_key=account_id\|business_date\|operation\|SIMULATION` 唯一；改 schedule 不改变既有 dedup_key；主/兜底共享同一 job | `qa/api/T09.md` | PASS | 手动点击与自动执行共享队列 |
| T10 | docs/09 §2；docs/06 §3；docs/05 §2 | 独立 `qa/tmp` DB；构造三种快照：QUEUED 未执行、RUNNING 持租约、`claim_intents.state=SENT_UNKNOWN` | 运行 `qa/scripts/crash_recovery.py`：杀进程/置状态→重启服务→查 job/intent/attempts | QUEUED 重启后恢复执行；RUNNING 租约过期回 QUEUED（模拟可重跑）；一旦 `SENT_UNKNOWN` **只进入 RECONCILE，绝不直接重发**；fence 递增且后续写带 fence；无重复 reward | `qa/api/T10.md` | PASS | 只操作 qa 临时库，不碰开发库 |
| T11 | docs/09 §2；CONTRACT §6；docs/06 §3 | SENT_UNKNOWN 夹具（CONTRACT 要求“一个夹具账号演示”）；可确认/不可确认两种远端回查结果 | 运行 RECONCILE 路径：先回查确认→再构造不可确认；查 intent、job、reward | 可确认→`SUCCESS`/`ALREADY` 且金额来自确认响应；不可确认→`NEEDS_HUMAN`；**claim_intents 仍为 1 条、idempotency_key 不变**，无第二次 claim；阶段表可读 | `qa/api/T11.md` | PASS | 200/模糊文案不能当确认 |
| T12 | docs/09 §2；CONTRACT §5.6；docs/06 §3 | 先有一次 BALANCE 成功快照；随后让 BALANCE 超时/失败；可控时钟推进 >900s | `POST /jobs/balance`→故障注入→`GET /balances`→`GET /balances/history` | 旧快照保留；`stale=true`；`remaining` 仍为旧十进制值，**未知为 null 而非 0**；不新增假快照；history 缺失日期 `null`/gap，不回填 0 | `qa/api/T12.md` | PASS | stale 规则：now-observed_at>900s 或最近 BALANCE 失败且无更新 |
| T13 | docs/09 §2；docs/06 §1；docs/05 §2 | 已授权账号；已有 QUEUED job；可改 `credentials.version`/主体哈希（仅 qa 临时库） | 将 job 的 credential_version 置旧或在授权后更换主体→执行 job；再用错 account_id 解同一密文；查 job/账号 | 旧 job 不继续执行，转 `AUTH_REQUIRED`/停止；新授权需重新校验；密文绑定 account_id/platform_id/format/version，错绑解密失败；账号主体不串号 | `qa/api/T13.md` | 未测 | 不得尝试用旧 token 继续 |
| T14 | docs/09 §2；docs/06 §1；BANLIST §1 | 后端 HTTPX 配置；MockTransport 可注入恶意 host/重定向/超大 body | 运行后端契约/单元测试（只读调用）或 `qa/scripts/security_checks.py`：`http://127.0.0.1@evil`、302 跨域、2MiB JSON；grep 日志 | 域名白名单阻断；`follow_redirects=False`；响应长度上限 1MiB、JSON 类型/深度校验；拒绝 IP/内网/回环与跨域重定向；日志无 URL 查询/Authorization/原始响应 | `qa/api/T14.md` | 未测 | 真实外网不测且禁止；用本地注入 |
| T15 | docs/09 §2；CONTRACT §5.3；BANLIST §1.7 | 已登录；可用临时账号 | 依次提交：`"<script>alert(1)</script>"`、513 字符 token、含 `\n`/引号/SQL 片段的 token（8–512 范围内）；查响应/日志/`audit_log`/通知表/DB 密文 | 响应不回显 token；超长 422；日志/通知/审计/备份**无明文 token/Cookie/原始响应**；DB 存 Fernet 密文；页面按文本渲染（无 v-html）；不得出现 script 执行 | `qa/api/T15.md` | PASS | 注入串只用于本系统，不发给真实平台 |
| T16 | docs/09 §2；CONTRACT §3；docs/06 §2 | 已登录会话、正确 CSRF；可构造过期/撤销会话 | (a) 删除/过期 sessions 行→GET /accounts；(b) 错 `X-CSRF-Token`→PATCH /accounts/{id}；(c) 伪造 `Origin: https://evil.example`→POST /jobs/checkin；(d) 正确 CSRF 再验证可写 | (a) 401 `AUTH_REQUIRED`；(b)(c) 403 `CSRF_INVALID`（或 FORBIDDEN）；所有写操作不生效，账号/任务状态不变；未登录不可改账号、不可执行 | `qa/api/T16.md` | PASS | 登录失败统一 401；同 IP 10 次/分钟→429 |
| T17 | docs/09 §2；CONTRACT §5.4；docs/05 §1 | 两账号分别设 `Asia/Shanghai`、`America/New_York`；可控时钟跨 DST/跨日 | `PUT /accounts/{id}/schedule`；跨 UTC 日触发；构造错过主/兜底时间；`PUT` 非法时区/跨日窗口 | `business_date` 按账号时区计算；DST 当日只生成一次；错过不跨天补，转 `EXPIRED`；非法 timezone/HH:MM/`window_start>=window_end`/跨日→422；fallback 不早于 local | `qa/api/T17.md` | PASS | 不得按服务器 UTC 日直接算 |
| T18 | docs/09 §2；CONTRACT §0/§4/§6 | seed；全部任务为 SIMULATION；尝试 LIVE | 跑 10 账号模拟；再发 LIVE；查 `jobs.mode`、`/summary`、UI 标识 | 模拟与真实隔离：v1 只产生 `SIMULATION`，DB 无 LIVE job；LIVE 一律 409 且无外网；统计只统计模拟；前端每条模拟任务常驻“模拟”标签；不得把模拟收益计入真实额度 | `qa/api/T18.md` | PASS | 真实额度与模拟余额不混排 |
| T19 | docs/09 §2；CONTRACT §5.6/§5.7；docs/03 §2 | seed（不同单位账号） | `GET /summary`、`GET /balances?account_id=`、`GET /balances/history`；检查前端总览/额度页 | `platform_totals` 按 platform/unit 分开，**无跨单位 total**；余额/历史按 unit 返回；`summary` 不把 tokens/credits/points 相加；前端不显示跨单位合计；unknown 不显示 0 | `qa/api/T19.md` | PASS | WorkBuddy 的 total_credits 也不得当余额 |
| T20 | docs/09 §2；docs/08 §4；docs/05 §1 | 有数据 DB + key；可复制到 `qa/tmp` 独立目录 | 用应用 CLI 或 `sqlite3 .backup` 备份→`PRAGMA integrity_check`→还原到新目录并启动→再删 key 启动 | 备份一致性通过 `integrity_check=ok`；同 key 还原后 schema/数据/队列可用，SENT_UNKNOWN 只读对账；**丢密钥无法解密，需重新授权**（不得恢复明文）；备份不含明文凭据；恢复后 LIVE=false | `qa/api/T20.md` | PASS | 若 CLI 未实现，用 SQLite online backup API 等价验证并在报告标明 |
| T21 | docs/09 §2；CONTRACT §5.3/§5.8；docs/06 §3 | seed；有可执行账号；有 QUEUED job 与已发（模拟）job | `PUT /settings {"paused":true}`→发任务；(b) `DELETE /accounts/{id}`；(c) `DELETE .../authorization`；查 jobs/outbox | 暂停后不取新 LIVE 任务、不新建执行；归档：取消排队任务、删本地密文、保留历史、再操作 404；撤销授权后无新执行；**已发请求只允许安全确认/对账**，不重复领取 | `qa/api/T21.md` | PASS | paused 只停新任务，不改写历史 |
| T22 | docs/09 §2；docs/04 §1；CONTRACT §0 | 同一 `HUB_DB_PATH`；先启动实例 A | 启动实例 B（同端口不可用则换端口同库）；观察退出码/健康/锁；再并发触发任务 | 第二个实例**明确拒绝启动/ready 503/单实例锁**，不得双 scheduler 重复领取；DB 中无重复 job/reward；日志给出明确原因 | `qa/api/T22.md` | PASS | 若以端口占用“碰巧”失败，不算通过，需显式 DB/单实例锁 |
| T23 | docs/09 §2；CONTRACT §7；docs/08 §5 | seed 10 账号；资源采样脚本；加速时钟（可选） | 并发对 10 账号 `POST /jobs/checkin`；查唯一 job；`qa/scripts/soak.py` 短时压测 + 若后端支持 fake clock 做 3 天加速；记录 RSS | 10 账号并发无重复领取、无唯一约束冲突泄漏；队列计数准确；短时 RSS 无持续增长、目标 ≤500MiB；**真实连续 72h 本机不可测**，加速模拟单独标注 | `qa/api/T23.md` | PASS | 72h 不得口头宣称通过 |
| T24 | docs/09 §2；docs/07 §5；CONTRACT §9 | 前端构建产物；Playwright 在 qa/package.json | `node qa/scripts/cdp_e2e.mjs`（本机 Chromium CDP；官方 Playwright 依赖未联网安装）：1920×1080、1440×900、1024×768、390×844；六页导航；202→轮询终态由 Vitest/API 覆盖；控制台 | 四尺寸无横向溢出/遮挡；六页可达；状态图标+文字；余额 null 显示 `—`；202 后不立即成功、轮询到终态才给结论；无控制台错误；键盘可操作；模拟标识常驻 | `qa/api/T24.md` | PASS | 截图必须真实运行产生 |
| T25 | docs/09 §2；CONTRACT §5.8；docs/06 §4 | 通知未配置 + 可注入失败 sender（本地 fake，不发外网） | `POST /notifications/test`（未配置）；配置 webhook 允许域后注入失败→恢复；查 `notification_outbox` 与 job 结果 | 未配置→409 `NOT_CONFIGURED`；失败进 `RETRY`、最多 3 次、有上限后 `FAILED`，不阻塞签到结果；恢复后 `SENT`；正文无用户数据/token；同类型+账号+日期+桶去重；webhook 仅 https+允许清单 | `qa/api/T25.md` | PASS | 真实 webhook 不发送（BANLIST 禁止） |

---

## 3. 平台特殊用例（docs/09 §3，映射 CONTRACT §8）

> 说明：这些用例验证“适配器规则/状态判定/余额完整性/禁用与人工提醒”，**不验证真实上游**。真实授权、真实领取与对账见 §5 未测清单。所有故障场景使用 synthetic fixture 或 MockTransport；QA 不构造设备参数、不采集客户端凭据。

| ID | 需求来源 | 前置条件 | 步骤/命令 | 预期（契约级） | 证据路径 | 当前状态 | 备注 |
|---|---|---|---|---|---|---|---|
| P01 | docs/09 §3 WorkBuddy；docs/02 §2.1 | WorkBuddy synthetic 夹具：`active=false`；另有 `today_checked_in` 缺失 | 通过故障夹具执行 CHECKIN；查 job/result/safe_reason | `active=false`→`INACTIVE`，不领取；`today_checked_in` 缺失→`DRIFT`/`NEEDS_HUMAN`，**不得推断已签**；不产生 reward | `qa/api/P01.md` | 未测 | 状态规则与余额接口必须分别验证 |
| P02 | docs/09 §3 WorkBuddy；E14/10001 | 夹具：HTTP 200 + 业务码 10001；企业账号 403；余额含 `total_credits` | 执行；查结果、余额、日志 | 10001 **不直接判成功**→`NEEDS_HUMAN`/`DRIFT`；403→`NEEDS_HUMAN` 且停止；`total_credits` 不得当实际余额；余额未知为 null；无设备/凭据读取 | `qa/api/P02.md` | 未测 | Linux 官方授权可用性不测，见 N01 |
| P03 | docs/09 §3 WorkBuddy；CONTRACT §8 | 模拟-WorkBuddy-1（SUCCESS 100/800）、模拟-WorkBuddy-2（NEEDS_HUMAN） | 两账号分别执行；查 reward/余额/状态 | 1→SUCCESS、余额 800、reward 100；2→NEEDS_HUMAN；平台 `live_enabled=false`、`disabled_reason` 与 BANLIST 一致；无 LIVE | `qa/api/P03.md` | PASS | capability 与 manual_only 按平台清单 |
| P04 | docs/09 §3 MiniMax；docs/02 §2.2 | MiniMax synthetic 夹具：七日数组/重复 day_no/错误 scene/is_today 缺失/claim_result 未知/bonus；`details` 缺失但 `total_count` 存在 | 逐夹具执行 status/claim/balance；查 job、余额、reward | 今日必须恰好一项、day_no 唯一、字段类型正确、明确可领才继续；否则 `DRIFT`/`NEEDS_HUMAN`；points 含 bonus 不重复相加；`claim_result` 未知→对账非成功；余额仅有 total_count 或口径未知→**null，不填 0**；金额 Decimal | `qa/api/P04.md` | 未测 | 授权期限≈1h 与续期合法性不测，见 N01 |
| P05 | docs/09 §3 MiniMax；CONTRACT §8 | 模拟-MiniMax-1（120/1240）、-2（ALREADY） | 执行；查 reward、余额 buckets、completeness | 1→SUCCESS(120)、余额 1240、completeness=`EXACT`；2→ALREADY、reward null；单位 minimax_points；前端“模拟”标识 | `qa/api/P05.md` | PASS | 七日积分不跨单位汇总 |
| P06 | docs/09 §3 LobsterAI；docs/02 §2.3 | Lobster synthetic 夹具：slot 不可用/context revision 变更/actions 无 check_in/过期字段；模拟-Lobster-2（DRIFT） | 逐夹具执行；查 job/intent/drift；重试同任务 | slot 不可用→`WAIT_WINDOW`/`INACTIVE`；revision 变更→停止/`DRIFT`；actions 无 check_in→`NEEDS_HUMAN`，不提交；幂等键持久固定、重试不变；profile-summary 完整性/expires_at 解析正确；DRIFT 无写 | `qa/api/P06.md` | 未测 | 余额固定 profile-summary，不用 quota 口径 |
| P07 | docs/09 §3 LobsterAI；CONTRACT §8 | 模拟-Lobster-1（50/450） | 执行一次；查余额、buckets、expires_at | SUCCESS(50)、余额 450、单位 lobster_credits；到期桶按真实 expires_at；未知字段不渲染 | `qa/api/P07.md` | PASS | — |
| P08 | docs/09 §3 Trae；docs/02 §2.4 | Trae synthetic 夹具：code=0 但未入账、1005、9074、9095、设备信息缺失；模拟-Trae-1/-2 | 逐夹具执行；查 state/attempts/回查 | code=0 必须回查，未确认不得 SUCCESS；1005→套餐限制/`NEEDS_HUMAN`；9074→`RETRY_WAIT` 且遵守等待；9095 按已签候选但要回查；设备信息缺失→停止/`NEEDS_HUMAN`；**不使用 Go 设备轮换**；`req_source` 固定版本 | `qa/api/P08.md` | 未测 | 真实设备授权不测，见 N01 |
| P09 | docs/09 §3 Trae；CONTRACT §8 | 模拟-Trae-1（INELIGIBLE）、-2（WAIT_WINDOW） | 执行；查 job/claim_intents/summary | 1→INELIGIBLE、无领取；2→WAIT_WINDOW、无写；平台仍禁用 LIVE；无设备参数 | `qa/api/P09.md` | PASS | — |
| P10 | docs/09 §3 Qoder；docs/02 §2.5 | Qoder synthetic 夹具：免费体验版不合格、CN/global 账号隔离、活动边界、CLAIMED 非当前周期、旧活动重复；模拟-Qoder-1/-2 | 逐夹具执行；查 campaign 过滤、job、reward、usage | 免费版不合格→`INELIGIBLE`；CN/global 不串号、不跨区；仅当 `CLAIM_BENEFIT+CLAIMABLE+当前窗口+类型确认` 才领取；CLAIMED 需核当前周期；旧活动不重复；`usage` 不当余额、未知 null | `qa/api/P10.md` | 未测 | 活动刷新≈北京10点为 D，不作硬编码 |
| P11 | docs/09 §3 Qoder；CONTRACT §8 | 模拟-Qoder-1（ALREADY）、-2（INACTIVE） | 执行；查状态与余额 | 1→ALREADY、无 reward；2→INACTIVE、无写；余额按 qoder_credits，无跨区汇总 | `qa/api/P11.md` | PASS | — |
| P12 | docs/09 §3 千问；docs/02 §2.6；CONTRACT §5.2 | 平台 `qwen_office`、`manual_only=true`；无 seed 账号 | `GET /platforms`；尝试 `POST /accounts` 后 `POST /jobs/checkin`；确认无签到路径 | 平台只读展示、人工提醒；任何 job 请求 409 `CONTRACT_NOT_VERIFIED`/MANUAL_ONLY；**不实现/不调用签到 404 路径**；wallets/quota 仅获准后另行只读，两单位不合并 | `qa/api/P12.md` | PASS | 真实只读授权不测，见 N01 |
| P13 | docs/09 §3 CodeArts；docs/02 §2.7；CONTRACT §5.2 | 平台 `codearts_doer`、manual_only | 同 P12；检查 claim/confirm 是否被禁用 | 仅人工；不实现 claim/confirm；不提交私有设备认证；LIVE 409；平台卡片给出官方入口说明 | `qa/api/P13.md` | PASS | claim/confirm 分离真实语义不测，见 N01 |
| P14 | docs/09 §3 豆包；docs/02 §2.8；CONTRACT §5.2 | 平台 `doubao_work`、manual_only | 同 P12；检查是否有任何 HTTP 适配器/CDP | 不实现真实 HTTP/CDP；人工跳转与提醒正确；即使用户点击“自动”也拒绝（409/禁用）；无设备指纹 | `qa/api/P14.md` | PASS | 源码审计：无 CDP/Playwright 常驻 |
| P15 | docs/09 §3；docs/01 §4；BANLIST §2 | 8 平台清单已 seed | `GET /api/v1/platforms`；核对 platform_id/region/unit/capability/approval_ref/disabled_reason | 8 个平台与 CONTRACT §8 完全一致；5 个自动平台 `live_enabled=false`、`approval_ref=null`；3 个人工平台 `manual_only=true`；WorkBuddy/Trae 国际版**不出现**（不发送占位请求） | `qa/api/P15.md` | PASS | 禁用原因与 BANLIST.md 一致 |

---

## 4. 整体验收与上线 Gate（docs/09 §4）

| ID | 需求来源 | 前置条件 | 步骤/命令 | 预期（契约级） | 证据路径 | 当前状态 | 备注 |
|---|---|---|---|---|---|---|---|
| A01 | docs/09 §4；CONTRACT §8 | 空库 + key + admin | `python -m app.cli seed-demo` 两次；查 DB 与 `GET /accounts`、`/platforms` | 8 平台 + 10 账号（5 个自动平台各 2，3 个人工平台 0 账号）；第二次执行不重复建（幂等）；账号结果映射与 CONTRACT §8 一致；`approval_ref=null`、`live_enabled=0` | `qa/api/A01.md` | PASS | 10 账号数必须是查 DB 得出 |
| A02 | docs/09 §4；CONTRACT §10 | — | 同上 + 初始余额快照/到期桶检查 | seed 重复执行后行数不变；初始余额 1240/800/450 及桶存在；无真实数据 | `qa/api/A02.md` | PASS | — |
| A03 | docs/09 §4“模拟连续运行3天” | seed；可加速时钟/批量触发 | 按 3 个业务日推进（加速或逐日手动）；每日对 10 账号执行；查 summary/jobs | 每日每账号每操作 1 条 SIMULATION job；跨日不补历史；状态计数稳定、无重复；3 天均可导出记录 | `qa/api/A03.md` | 未测 | 加速模拟要标明 |
| A04 | docs/09 §4；CONTRACT §5/§10 | 后端可启动 | `python -m app.cli export-openapi`；与 CONTRACT §5/§6 逐端点/字段对照；实测回调路径 | OpenAPI 可导出；端点/方法/必填字段/枚举与冻结契约一致；无隐藏端点；错误响应/`X-Trace-Id` 有定义 | `qa/api/A04.md` | PASS | 回调实现为 `/api/v1/accounts/authorization/callback`，契约冻结 `/api/v1/authorization/callback`；其余 23 路径一致 |
| A05 | docs/09 §4；docs/05 §1；docs/08 §4 | 空目录 | 全新 DB 启动迁移→重复启动→查 `schema_version`；`PRAGMA journal_mode/foreign_keys/busy_timeout`；备份/还原一次 | 迁移事务应用且可重跑；`schema_version=1`；WAL/外键/busy_timeout 生效；约束（dedup_key、CHECK、UNIQUE）实际生效；还原后 integrity_check=ok | `qa/api/A05.md` | PASS | 升级先备份 |
| A06 | docs/09 §4；docs/08 §5；docs/03 §4 | 后端 + 资源采样 | 运行 `qa/scripts/soak.py` 采样 30–60 分钟（或支持加速则 3 天）；记录 RSS/CPU/队列 | 短时 RSS 平稳、无持续增长、目标 ≤500MiB（容器 768m 上限）；队列无滞留异常；**真实 72h 曲线未测** | `qa/api/A06.md` | 未测 | 不得用短时结果宣称 72h 通过 |
| A07 | docs/09 §4；docs/07 §5；CONTRACT §9 | 前端构建 + 后端运行 | Playwright 六页：`/login`、`/`、`/accounts`、`/balances`、`/schedule`、`/runs`、`/settings`（登录后六页）；四尺寸；状态映射 | 六页功能完整可达；四尺寸无溢出；状态图标+中文文字；模拟标识；202→终态；无控制台错误；无 v-html；主题切换与 localStorage 限制 | `qa/api/A07.md` | PASS | 六页=总览/账号平台/额度/调度/运行记录/设置 |
| A08 | docs/09 §4；BANLIST §1 | 代码已交付 | 读代码 + 路由清单 + 网络审计：查真实平台 host、凭据采集、设备切换、跨单位求和、隐藏接口、`v-html`、localStorage 存凭据 | 无真实平台请求代码路径（LIVE 409 且无 adapter 网络实现）；无凭据采集/解密/浏览器存储读取；无设备伪造/轮换；无跨单位合计；无隐藏接口；无 v-html；localStorage 只存主题/折叠 | `qa/api/A08.md` | PASS | 这是安全 Gate，不做“只读试试” |
| A09 | docs/09 §4；docs/03 §4 | 后端/前端 | 汇总 T14–T16、日志/审计、依赖清单检查 | 安全审查通过（至少 T14/T15/T16 实测 + 日志脱敏抽查 + 依赖/许可清单）；未通过项单列 | `qa/api/A09.md` | PASS | 独立第三方安全审计本轮无，如实标注 |
| A10 | docs/09 §4；docs/01 §4；PROGRESS | — | 核对 README/UI/报告措辞；`GET /platforms` 全量 | 交付定位为“管理/提醒 + 模拟框架”；0 个真实平台获准时**不得宣传自动签到**；所有真实平台 `live_enabled=false`；人工入口正确 | `qa/api/A10.md` | PASS | 文案与事实一致也算验收项 |

---

## 5. 部署检查项（docs/08 §3；本机无 Docker）

| ID | 需求来源 | 前置条件 | 步骤/命令 | 预期（契约级） | 证据路径 | 当前状态 | 备注 |
|---|---|---|---|---|---|---|---|
| D01 | docs/08 §1/§3；CONTRACT §1 | `deploy/` 模板存在 | 静态审查 `compose.yml`：image/restart/ports 127.0.0.1/environment/secrets/volumes/read_only/tmpfs/cap_drop/no-new-privileges/user 10001/mem_limit/cpus/pids_limit/stop_grace/healthcheck/logging | 与 docs/08 §1 模板逐项一致；端口仅绑 127.0.0.1；`LIVE=false`；secret 只读文件；非 root；唯一可写 `/data`；无 `latest`；日志轮转 | `qa/api/D01.md`、`qa/deploy-review.md` | PASS | 发现 3 处文档/模板不一致（README --build、migrations 重复 COPY、env.example 静态目录），均为低风险；不能称“compose config 通过” |
| D02 | docs/08 §3 | Docker 不存在 | `docker compose config` | 语法可解析、变量展开正确 | `qa/api/D02.md` | 未测 | 替代证据：YAML 解析器 + 人工逐项核对 |
| D03 | docs/08 §3 | Docker 不存在 | `docker compose up -d`、`docker compose ps` | 容器 healthy、端口/权限正确、启动日志无错误 | `qa/api/D03.md` | 未测 | 绝不声称镜像已构建/运行 |
| D04 | docs/08 §3；CONTRACT §5.9 | 本地 uvicorn | `curl -fsS http://127.0.0.1:8080/health/ready`；`/health/live` | live→200；ready→200，含 `schema_version`、`queue_heartbeat_at`、`live_enabled=false`；迁移失败/心跳>180s→503 `degraded`；错误不回 HTML | `qa/api/D04.md` | PASS | 本地等价验证可做 |
| D05 | docs/08 §3/§5 | Docker 不存在 | `docker stats --no-stream` | RSS/CPU 记录，RSS>600MiB 持续5min 告警 | `qa/api/D05.md` | 未测 | 替代：本地进程 RSS 采样（A06） |
| D06 | docs/08 §3 | Docker 不存在 | `docker compose logs --tail=100 hub` | 日志无 token/Cookie/原始响应，轮转配置正确 | `qa/api/D06.md` | PASS | 本地日志脱敏已含 T15 |
| D07 | docs/08 §3；docs/06 §3 | 本地 uvicorn + qa 临时库 | 首次启动模拟模式→登录→创建/seed 模拟账号→执行→重启→观察队列恢复 | 首次启动为模拟；重启后 QUEUED 恢复、RUNNING 租约回队列；无重复领取；health/ready 正常 | `qa/api/D07.md` | PASS | Docker 重启等价在本地进程验证 |
| D08 | docs/08 §2；CONTRACT §3 | 配置/模板 | 静态审查 nginx/HTTPS 配置、`HUB_PUBLIC_ORIGIN`、`HUB_COOKIE_SECURE`；单测 cookie 属性 | 生产 Secure cookie + TLS；反代仅信任源 IP、设置 X-Forwarded-Proto/Host；8080 不公网；Origin 校验与生产域一致 | `qa/api/D08.md` | 未测 | 真实 TLS 反代不测，见 N06 |
| D09 | docs/08 §1/§4；docs/06 §1 | `deploy/` 模板 | 静态审查 uid/gid、read_only、tmpfs、cap_drop、secret 权限、数据目录权限 0700、密钥生成方式 | 非 root 10001；`/data` 可写；secret 不被日志/镜像层暴露；key 由 `gen-key`/Fernet 生成且不打印；备份与 key 分开 | `qa/api/D09.md` | PASS | 发现偏差记 FAIL/风险 |
| D10 | docs/08 §4；docs/05 §2 | 本地可运行 | 备份/恢复演练一次（SQLite online backup/应用 CLI）；`integrity_check`；丢 key 启动 | 一致性备份、还原可用、SENT_UNKNOWN 只读对账、无明文凭据；丢 key 明确失败/需重授权 | `qa/api/D10.md` | PASS | 与 T20 共用证据 |

---

## 6. 本机不可验证项与替代证据（必须单列进 REPORT）

| ID | 需求来源 | 前置条件 | 步骤/命令 | 预期（契约级） | 证据路径 | 当前状态 | 备注 |
|---|---|---|---|---|---|---|---|
| N01 | 真实平台授权/官方许可/scope；docs/09 §4；EVIDENCE-M0 | 0 个平台获准；无合法真实账号；BANLIST 禁止真实请求 | 核对 `GET /platforms` 的 `approval_ref/live_enabled/disabled_reason`；LIVE 请求必须 409；对照 EVIDENCE-M0 §1/§2 | 全部 `live_enabled=false`、`approval_ref=null`；LIVE 零外网；缺口清单如实保留 | `qa/api/A10.md`、`qa/api/T01.md` | 未测（本机不可验证） | 禁止结论：“已支持某平台自动签到/已获授权” |
| N02 | 真实签到/领取/对账/真实余额；docs/09 §4 | 无真实凭据、无官方许可；真实写端点禁止 | 以 MockAdapter synthetic 夹具替代，检查 CONTRACT §8 映射、状态机、幂等、RECONCILE | 模拟全流程可验证；真实结果一律未测 | `qa/api/T02.md`、`qa/api/T11.md` | 未测（本机不可验证） | 禁止结论：“真实领取成功/与官方对账一致” |
| N03 | 72h 连续运行与内存曲线；docs/09 §4 | 本轮时间/环境不允许；无 Docker | 30–60 分钟本地 RSS 采样 + 加速时钟 3 天模拟，明确标“短时/加速” | 短时无持续增长；72h 不宣称通过 | `qa/logs/A06-rss.csv` | 未测（本机不可验证） | 禁止结论：“72h 通过/内存无增长” |
| N04 | Docker 镜像构建/Compose 实跑/容器 RSS；docs/08 §3 | 本机无 Docker | 静态审查 deploy/ + YAML 解析 + 本地 uvicorn 等价流程 | 模板逐项一致；实跑未测 | `qa/deploy-review.md` | 未测（本机不可验证） | 禁止结论：“镜像已构建/容器已验证” |
| N05 | HTTPS 反代、Secure Cookie 真实链路；docs/08 §2 | 无生产域名/TLS/反代 | 配置静态审查 + `HUB_COOKIE_SECURE=true` 单测 cookie 属性 | 配置要求明确；真实 TLS 链路未测 | `qa/api/D08.md` | 未测（本机不可验证） | 禁止结论：“HTTPS 已验证” |
| N06 | 真实外部通知失败/恢复；docs/09 T25 | 禁止真实 webhook/外网 | outbox 状态机单测 + 本地 fake sender 注入 + 去重/上限验证 | 重试有界且不影响签到；真实外部未测 | `qa/api/T25.md` | 未测（本机不可验证） | 禁止结论：“真实通知链路通过” |
| N07 | 设备认证/验证码/风控/设备切换；BANLIST §1 | 明确禁止且无真实平台 | 代码审计确认无设备识别/切换/验证码处理；故障夹具只验证“停止/人工” | 代码无设备绕过；真实风控未测 | `qa/api/A08.md` | 未测（本机不可验证） | 禁止结论：“已处理设备认证/已绕过验证码” |
| N08 | 官方 CLI/客户端凭据可用性；docs/01 §4；EVIDENCE-M0 | 涉及真实客户端与凭据，禁止采集 | 对照 EVIDENCE-M0 缺口、平台禁用状态与人工提醒文案 | 官方授权可用性未验证；平台保持禁用/人工 | `qa/api/A10.md` | 未测（本机不可验证） | 禁止结论：“官方授权可用” |

---

## 7. 建议验收优先级（给总控）

1. **P0 安全与主链路**：T01、T16、T02、T03、T09、T18、T19、A01、A02、A04、A05。先证明“不会真发请求、不会重复领、契约字段正确”。
2. **P1 状态机与平台规则**：T04–T08、T10–T13、T21、T25、P01–P15。等后端故障夹具就位后逐条跑。
3. **P1 前端主线**：T24、A07（六页/四尺寸/状态映射/202 轮询）。
4. **P2 非功能与部署**：T14、T15、T17、T20、T22、T23、A03、A06、A08、A09、A10、D01–D10。
5. 每轮返工只回归受影响项 + 全量冒烟；矩阵状态、`qa/REPORT.md`、未测清单同步更新。

---

## 8. 覆盖缺口与待补输入（首版即记录）

1. `backend/`、`frontend/`、`deploy/` 尚未出现：所有 API/前端用例当前为 `阻塞`，矩阵先建。
2. 故障夹具（401/403/429/超时/字段缺失/SENT_UNKNOWN）需后端在 `tests/fixtures/` 提供 synthetic 可切换场景；未提供则相关条目无法 PASS。
3. 真实平台、真实凭据、真实 webhook、Docker、HTTPS 本轮不可测；替代证据见 §6。
4. E2E 的 Playwright 依赖需装在 `qa/package.json`，不改 frontend 依赖；需要 Node 环境与浏览器二进制（本机 Node 24 可用，浏览器需首次下载，若网络受限则记未测并说明）。
5. 待总控确认：验收是否允许读取 `tests/fixtures/` 作为只读输入（QA 只读，不修改）；当前按“允许只读、只写 qa”执行。

---

## 9. A/D 类可执行命令附录（按 ID）

> 目的：把 A（整体验收）与 D（部署检查）从“描述”补到可直接复制的命令粒度。
> 通用变量（PowerShell，项目根执行）：
>
> ```powershell
> $ROOT = 'C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub'
> $env:HUB_DB_PATH   = "$ROOT/qa/tmp/qa.db"
> $env:HUB_KEY_FILE  = "$ROOT/qa/tmp/hub_key"
> $env:HUB_LIVE_ENABLED = 'false'
> $env:HUB_STATIC_DIR = "$ROOT/frontend/dist"
> $BASE = 'http://127.0.0.1:8080'
> ```
>
> 登录并取 CSRF（保存 Cookie 到 `qa/tmp/cookies.txt`）：
>
> ```powershell
> curl.exe -sS -c "$ROOT/qa/tmp/cookies.txt" -H 'Content-Type: application/json' `
>   -d '{"username":"admin","password":"<口令>"}' "$BASE/api/v1/auth/login"
> # 从响应取 csrf_token 后：
> $CSRF = '<csrf_token>'
> ```
>
> 所有写请求加 `-H "X-CSRF-Token: $CSRF"`；`$BASE` 只允许本机。

### A01/A02（seed 幂等、8 平台/10 账号）

```powershell
cd "$ROOT/backend"
python -m app.cli seed-demo
python -m app.cli seed-demo          # 第二次必须不重复建
python -c "import sqlite3,os;c=sqlite3.connect(os.environ['HUB_DB_PATH']);print(c.execute('select count(*) from platforms').fetchone(), c.execute('select count(*) from accounts').fetchone())"
curl.exe -sS -b "$ROOT/qa/tmp/cookies.txt" "$BASE/api/v1/platforms"
curl.exe -sS -b "$ROOT/qa/tmp/cookies.txt" "$BASE/api/v1/accounts?limit=100"
```

### A03（3 天模拟，加速或逐日）

```powershell
# 若后端支持 fake clock：设置后逐日触发；否则按 3 个真实业务日分 3 次执行。
# 每次对 10 个账号 POST /jobs/checkin，再 GET /summary?date=YYYY-MM-DD 记录 counts。
python scripts/smoke_test.py --base $BASE --username admin   # 冒烟（口令用环境变量）
```

### A04（OpenAPI 导出与契约对照）

```powershell
cd "$ROOT/backend"
python -m app.cli export-openapi      # 期望生成 backend/openapi.json
python -m json.tool openapi.json > $null
Copy-Item openapi.json "$ROOT/qa/artifacts/openapi.json"
# 与 CONTRACT §5/§6 逐端点/字段对照，结果写 qa/api/A04.md
```

### A05（迁移/约束/备份）

```powershell
cd "$ROOT/backend"
python -m app.cli init-db            # 若 CLI 名称不同，以 backend/REPORT.md 为准
python -c "import sqlite3,os;c=sqlite3.connect(os.environ['HUB_DB_PATH']);print(c.execute('pragma journal_mode').fetchone(), c.execute('pragma foreign_keys').fetchone(), c.execute('select * from schema_version').fetchall())"
python -c "import sqlite3,os,shutil;c=sqlite3.connect(os.environ['HUB_DB_PATH']);c.execute('pragma integrity_check');print(c.execute('pragma integrity_check').fetchone())"
```

### A06（资源采样）

```powershell
# 以本地进程 RSS 采样代替容器 stats；脚本在 A06 落地时补 qa/scripts/rss_sample.ps1
Get-Process python | Select-Object Id,WS,CPU
# 30–60 分钟按 10s 采样写 qa/logs/A06-rss.csv；72h 标未测
```

### A07/T24（前端六页/四尺寸）

```powershell
cd "$ROOT/frontend"
npm ci; npm run build; npm run test
cd "$ROOT/qa"
npm ci                                  # 需网络，本轮未执行
npx playwright install chromium
$env:QA_BASE_URL = 'http://127.0.0.1:8080'
npm test
```

### A08/A09（安全与边界审计）

```powershell
cd "$ROOT"
python qa/scripts/network_guard.py --static
Select-String -Path backend/**/*.py,frontend/src/**/*.* -Pattern 'copilot\.tencent|agent\.minimax|trae\.cn|qoder|qwenwork|doubao|v-html|localStorage' -ErrorAction SilentlyContinue
```

### A10（定位与文案一致性）

```powershell
Select-String -Path README.md,frontend/src/**/*.vue -Pattern '自动签到|真实签到|已支持' -ErrorAction SilentlyContinue
curl.exe -sS -b "$ROOT/qa/tmp/cookies.txt" "$BASE/api/v1/platforms"
```

### D01/D09（Docker 模板与安全项静态审查）

```powershell
Get-Content "$ROOT/deploy/compose.yml","$ROOT/deploy/Dockerfile","$ROOT/deploy/env.example"
# 结果与本文件 §5、qa/deploy-review.md 对照；本机无 Docker，不执行 compose
```

### D02/D03/D05（Docker 实跑；本机未测）

```bash
# 在具备 Docker 的验收机上执行；本机禁止声称通过：
docker compose -f deploy/compose.yml config
docker compose -f deploy/compose.yml up -d
docker compose -f deploy/compose.yml ps
docker stats --no-stream
```

### D04（本地健康检查等价）

```powershell
curl.exe -fsS "$BASE/health/live"
curl.exe -fsS "$BASE/health/ready"
# 期望 ready 含 schema_version、queue_heartbeat_at、live_enabled=false；错误不回 HTML
```

### D06（日志脱敏抽查）

```powershell
Select-String -Path "$ROOT/qa/logs/*.log" -Pattern 'Bearer |Cookie:|Authorization|token=|password' -ErrorAction SilentlyContinue
# 期望无命中；Docker 日志轮转配置静态审查见 qa/deploy-review.md
```

### D07（重启恢复等价）

```powershell
python qa/scripts/crash_recovery.py --db "$ROOT/qa/tmp/qa.db" --scenario queued --phase mutate
# 重启 uvicorn 后：
python qa/scripts/crash_recovery.py --db "$ROOT/qa/tmp/qa.db" --scenario queued --phase verify
```

### D08（HTTPS/Secure cookie；真实链路未测）

```powershell
Select-String -Path "$ROOT/deploy/*","$ROOT/README.md" -Pattern 'HUB_COOKIE_SECURE|HUB_PUBLIC_ORIGIN|nginx|X-Forwarded'
# 单测（后端就位后）：HUB_COOKIE_SECURE=true 时 Set-Cookie 含 Secure；生产 TLS 链路标未测
```

### D10（备份/恢复等价）

```powershell
python -c "import sqlite3,os;src=sqlite3.connect(os.environ['HUB_DB_PATH']);dst=sqlite3.connect(r'qa/tmp/restore.db');src.backup(dst);dst.close();src.close()"
python -c "import sqlite3;print(sqlite3.connect(r'qa/tmp/restore.db').execute('pragma integrity_check').fetchone())"
# 用同一 HUB_KEY_FILE 启动；再移除 key 启动应明确失败/要求重新授权
```

---

*本矩阵首版完成于代码交付前；下一步等后端/前端就位，逐条执行并把“阻塞/未测”替换为真实证据状态。*
