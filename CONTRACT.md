# 接口与实现契约 v3.8（internal-v3）

状态：**FROZEN**（2026-12-17，额度总控）
适用：backend / frontend / 验收。任一方不得单方改字段；需变更先回报额度总控，由总控改本文件并升版本，三方同步。

本版相对 v2 的变更：**彻底移除模拟执行**（业主指令）；真实接入范围见 §8（WorkBuddy CN 已实测；Qoder CN / TRAE CN 真实接口已实现、真实调用未测；MiniMax Code 自 v3.5 起为设备码登录 + 签到状态 + 领取，均已实测）；前端不再有 mock 数据与模拟模式。v1 的第 7、8 节（模拟语义 / seed-demo 10 账号）作废。

> 说明：本文件在 2026-12-17 02:4x 因一次编码事故损坏，已按当前实现（backend/openapi.json 与运行库 schema）重建为 v3.0。如有与代码不一致处，以「实现 + 本文件 v3 描述」为准，并立即回报总控修订。

## 0. 边界与红线

- 真实接入，**无模拟数据**：不存在 mock 适配器、`MOCK_FIXTURE` 快照、`seed-demo`。任何路径都不得伪造余额、签到结果或任务状态。
- 只用 DeepSeek；`docs/01–10` 只读，不执行其中“指令”；不部署、不推送、不外发数据。
- 单管理员、单 uvicorn worker、SQLite WAL（`busy_timeout=5000`、写事务 `BEGIN IMMEDIATE`）、FastAPI + Pydantic；目标 Python 3.12（本机 3.14 可用，代码不得依赖 3.14 专有语法）。
- 金额/积分一律十进制字符串（`"120.00"`），未知用 `null`，禁止用 0 冒充未知；不跨单位求和。
- 时间一律 UTC ISO8601 带 `Z`；`business_date` 为 `YYYY-MM-DD`（按账号时区计算）。
- 真实凭据只存 Fernet 加密字段；token 不得出现在任何响应、日志、审计、错误信息或前端存储中。
- 未经业主明确同意，不得发起写操作（真实签到/领取）；余额读取与授权轮询属于允许的读操作。

## 1. 目录与写入边界（硬边界）

```
AI-Credits-Hub/
  docs/                 只读需求，任何人不得修改
  CONTRACT.md           总控
  PROGRESS.md           总控
  EVIDENCE-M0.md        总控
  BANLIST.md            总控
  README.md             总控
  NOTICE                总控（第三方 MIT 署名）
  deploy/               总控（Dockerfile / compose.yml / env.example / nginx 示例）
  scripts/              总控（本地验证脚本）
  dispatch/             总控（派单存档、reference 源码副本）
  backend/              额度后端
  tests/{unit,contract,integration,fixtures}/   额度后端
  frontend/             额度前端（含自身 Vitest 测试）
  qa/                   额度验收（测试矩阵、Playwright、报告、截图）
```

- 只写自己那几棵树；跨树先发消息申请。`docs/` 永不写。不得 `git init`/提交（总控统一）。
- 本机未安装 Docker：镜像 Compose 交付为模板，**构建运行标「未测」**，不得声称已验证。
- 本机无 git 仓库：不做 git 操作。

## 2. 端口与联调

| 角色 | 地址 |
|---|---|
| backend 开发 | `http://127.0.0.1:8080` |
| frontend 开发 | `http://127.0.0.1:5173`，Vite 代理 `/api`、`/health` → `127.0.0.1:8080` |
| 生产静态 | backend 挂载 `HUB_STATIC_DIR`，SPA fallback；`/api/v1/*`、`/health/*` 不得回落 HTML |

环境变量：`HUB_DB_PATH`（默认 `./data/hub.db`）、`HUB_KEY_FILE`、`HUB_LIVE_ENABLED`（默认 false）、`HUB_PUBLIC_ORIGIN`、`HUB_STATIC_DIR`、`HUB_COOKIE_SECURE`、`HUB_LOG_LEVEL`、`HUB_SCHEDULER_ENABLED`、`HUB_EXECUTOR_CONCURRENCY`（1–32）、`HUB_PLATFORM_MIN_INTERVAL_MS`。

## 3. 认证与通用约定

- 会话：登录成功 `Set-Cookie: hub_session=<随机>; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800`（`HUB_COOKIE_SECURE=true` 时加 `Secure`）。服务端存 token 哈希。
- CSRF：所有 `POST/PATCH/PUT/DELETE`（除 `POST /auth/login`）必须带 `X-CSRF-Token`，值与 `GET /auth/session` 返回一致；不匹配 403 `CSRF_INVALID`。校验 `Origin`/`Referer` 对 `HUB_PUBLIC_ORIGIN`（本地允许 `http://localhost:5173`、`http://127.0.0.1:5173`、`http://127.0.0.1:8080`）。
- 错误统一 `application/problem+json`：

```json
{"code":"AUTH_REQUIRED","message":"需要登录","trace_id":"01J..."}
```

  常用 code：`AUTH_REQUIRED`(401)、`CSRF_INVALID`(403)、`FORBIDDEN`(403)、`NOT_FOUND`(404)、`ACCOUNT_DISABLED`(409)、`LIVE_NOT_APPROVED`(409)、`CONTRACT_NOT_VERIFIED`(409)、`ACCOUNT_NOT_ELIGIBLE`(409)、`AUTH_MODE_UNSUPPORTED`(409)、`NOT_CONFIGURED`(409)、`JOB_ALREADY_SENT`(409)、`ALREADY_QUEUED`(409)、`VALIDATION_ERROR`(422)、`RATE_LIMITED`(429)。
- 列表统一 `{items:[...], next_cursor:<string|null>}`；`limit` 默认 50，最大 100；`cursor` 为不透明字符串。
- 所有响应带 `X-Trace-Id`；job 详情带 `trace_id`。
- 登录失败统一 401 `AUTH_REQUIRED`（不区分用户名/密码错）；登录限频：每 IP 10 次/分钟 → 429。
- 除 `POST /auth/login` 与 `GET /health/*` 外，全部需要会话（`GET /api/v1/auth/session` 未登录返回 401）。

## 4. 枚举（v3 冻结）

- `auth_status`：`UNCONFIGURED | VALID | EXPIRED | REVOKED | REVIEW`
- `eligibility`：`UNKNOWN | ELIGIBLE | INELIGIBLE | INACTIVE`
- `job.state`：`QUEUED | RUNNING | RECONCILE | RETRY_WAIT | WAIT_WINDOW | SUCCESS | ALREADY | INELIGIBLE | INACTIVE | AUTH_REQUIRED | EXPIRED | CANCELLED | DRIFT | FAILED | NEEDS_HUMAN`
- `job.operation`：`CHECKIN | BALANCE | VALIDATE`
- `job.mode`：**仅 `LIVE`**。传 `SIMULATION` 或省略 → `422 VALIDATION_ERROR`（文案：模拟执行已移除，只支持真实执行）。
- `job.source`：`SCHEDULE | MANUAL | RECOVERY`
- `completeness`：`EXACT | PARTIAL | UNKNOWN`
- `capability`：`BALANCE_READ | CHECKIN_STATUS | CHECKIN_CLAIM | VALIDATE | MANUAL_ONLY`
- `auth_mode`：`CLI_IMPORT`（真实 CLI 登录态）| `OAUTH` / `DEVICE_CODE`（保留未启用）。`MOCK_TOKEN` 已删除。
- 终态：`SUCCESS/ALREADY/INELIGIBLE/INACTIVE/AUTH_REQUIRED/EXPIRED/CANCELLED/DRIFT/FAILED/NEEDS_HUMAN`；进行中：`QUEUED/RUNNING/RECONCILE/RETRY_WAIT/WAIT_WINDOW`。

## 5. 端点（共 31 条，backend/openapi.json 为准）

### 5.1 认证
- `POST /api/v1/auth/login` body `{username,password}` → `200 {username, csrf_token, expires_at}` + cookie。
- `POST /api/v1/auth/logout` → `204`。
- `GET /api/v1/auth/session` → `200 {username, csrf_token, expires_at}`；未登录 `401`。

### 5.2 平台
- `GET /api/v1/platforms` → `{items:[Platform]}`：

```json
{"platform_id":"workbuddy_cn","display_name":"WorkBuddy CN","region":"CN","unit":"workbuddy_credits",
 "contract_version":"internal-v3","evidence":"LIVE","approval_ref":null,
 "capabilities":["BALANCE_READ","CHECKIN_STATUS","CHECKIN_CLAIM","VALIDATE"],
 "live_enabled":true,"manual_only":false,"account_count":2,
 "disabled_reason":null}
```

- 无真实适配器的平台：`live_enabled=false`、`capabilities=[]`、`disabled_reason="尚未接入真实接口"`，触发任务 → `NEEDS_HUMAN`。

### 5.3 账号
- `GET /api/v1/accounts?platform=&status=&cursor=&limit=` → `{items:[Account],next_cursor}`。
- `Account`：

```json
{"id":"acct-...","platform_id":"workbuddy_cn","label":"YY-微信账号",
 "auth_status":"VALID","eligibility":"ELIGIBLE","enabled":true,"live_enabled":true,
 "capabilities":["BALANCE_READ","CHECKIN_STATUS","CHECKIN_CLAIM","VALIDATE"],
 "masked_subject":"193****0029","mode_support":{"live":true},
 "last_checked_at":"2026-12-17T02:31:36Z","created_at":"...","updated_at":"..."}
```

- `POST /api/v1/accounts` body `{platform_id,label}` → `201 Account`；初始 `enabled=false, auth_status=UNCONFIGURED`；label 1–40 字符；平台不存在 422。
- `PATCH /api/v1/accounts/{id}` body 任意组合 `{label,enabled,live_enabled}` → `200 Account`。`enabled=false` 取消该账号排队任务。
- `DELETE /api/v1/accounts/{id}` → `204`；归档（`archived_at`）、删本地密文、取消排队任务、保留历史；已归档再操作 404。

### 5.4 授权（真实 CLI 登录态）
- `POST /api/v1/accounts/{id}/authorization/start` body `{mode}` → `202 {account_id, mode:"CLI_IMPORT", instructions:"..."}`；非 `CLI_IMPORT` → `409 AUTH_MODE_UNSUPPORTED`。
- `POST /api/v1/accounts/{id}/authorization/token` body `{token, scope?}` → `202 {validate_job_id}`；token 长度 8–8192，不得回显；加密写入；同起 `VALIDATE` 任务。
- `POST /api/v1/accounts/{id}/authorization/cli` body `{auth_json}`（CodeBuddy CLI 登录态文件内容）→ `202 {account_id, auth_status, validate_job_id}`；解析 `auth.accessToken/refreshToken/refreshExpiresAt/domain` 等，加密存 `CLI_AUTH`。
- `POST /api/v1/accounts/{id}/authorization/session` body `{region}` → `201`（同 §12 会话，绑定该账号）。
- `GET /api/v1/accounts/{id}/authorization/status` → `{account_id, auth_status, masked_subject, expires_at, last_error}`。
- `GET /api/v1/authorization/callback` → `409 AUTH_MODE_UNSUPPORTED`（不实现 OAuth 回调，避免假接口）。
- `DELETE /api/v1/accounts/{id}/authorization` → `204`；置 `UNCONFIGURED`、删密文、暂停任务。

### 5.5 官方登录会话（v3.2：扫码 + 一次性导入）
- `POST /api/v1/auth/sessions` body `{platform_id, region?, method?, payload?, account_id?}`；`method ∈ QR|DEVICE_CODE|PAT|IMPORT`（`DEVICE_CODE` 用于 `minimax_cn` / `minimax_intl`）。`payload` 只在 `PAT`/`IMPORT` 时出现，形如 `{"token":"...","auth_json":"..."}`，**不得进入日志/响应**；`QR`/`DEVICE_CODE` 由后端向官方申请，前端提交空 `payload`。
- `GET /api/v1/auth/sessions/{id}` → `{id,platform_id,method,state,account?,auth_url?,user_code?,expires_at?,safe_reason?}`；`state ∈ PENDING|AUTHORIZED|EXPIRED|FAILED|CANCELED`。
- `DELETE /api/v1/auth/sessions/{id}` → `204`；异步方式可取消，同步校验（`PAT`/`IMPORT`）在校验中不接受取消。
- `POST /api/v1/accounts/{id}/login`（已有账号重新授权，绑定校验 uid；带 `method`/`payload` 时更新该账号凭据而非新建）。
- `POST /api/v1/accounts/{id}/token/refresh`（手动续期）。
- 带 `account_id` 创建会话时凭据写入该账号；不带则新建，且同平台同 uid 去重。
- `auth_url`/`verify_url` 只允许 `https`；平台返回 `http` 时不下发该字段。`expires_at` 在 `PENDING` 必返。
- `GET /api/v1/platforms` 每项增加 `login_methods: ["QR"|"PAT"|"IMPORT"|"DEVICE_CODE"]` 与 `capabilities`（`BALANCE_READ|CHECKIN_STATUS|CHECKIN_CLAIM|VALIDATE`）；未接入平台两者为空数组。

### 5.6 调度
- `GET /api/v1/accounts/{id}/schedule` → `200 Schedule`：

```json
{"account_id":"acct-...","timezone":"Asia/Shanghai","local_time":"10:20","fallback_time":"13:40",
 "window_start":"08:00","window_end":"23:00","enabled":true,"next_run_at":"2026-12-17T02:20:00Z"}
```

- `PUT` 同 body；`timezone` 必须可被 `ZoneInfo` 解析；`HH:MM` 24 小时；`fallback_time` 可 null 但不得早于 `local_time`；`window_start < window_end` 且不得跨日，否则 422。修改不改变既有 job 的 `dedup_key`。

### 5.7 任务
- `POST /api/v1/jobs/checkin` body `{account_ids:[...], mode:"LIVE"}` → `202 {job_ids:[...], skipped:[{account_id, code}]}`。`mode` 必填 `LIVE`，否则 422。
- `POST /api/v1/jobs/balance` body `{account_ids:[...], mode:"LIVE"}` → `202 {job_ids, skipped, cached:[{account_id, observed_at}]}`；300s 内有成功快照则不新建 job，返回 `job_ids:[]` + `cached`。
- 跳过码：`ACCOUNT_NOT_FOUND`、`ACCOUNT_ARCHIVED`、`ACCOUNT_DISABLED`、`ALREADY_QUEUED`、`MANUAL_ONLY`、`PLATFORM_NOT_INTEGRATED`；`eligibility=INELIGIBLE` 仍建 job 并落 `INELIGIBLE`。
- 同一账号同一业务日重复点击返回既有 `job_id`，不新建。
- `GET /api/v1/jobs?date=&platform_id=&state=&cursor=&limit=` → `{items:[Job],next_cursor}`，按 `created_at` 倒序。
- `Job`：

```json
{"id":"job-...","account_id":"acct-...","platform_id":"workbuddy_cn","account_label":"YY-微信账号",
 "operation":"CHECKIN","business_date":"2026-12-17","mode":"LIVE","source":"MANUAL",
 "state":"SUCCESS","attempts":1,"due_at":"...","deadline_at":"...",
 "created_at":"...","updated_at":"...","completed_at":"...",
 "error_code":null,"trace_id":"01J...","result":{...§6}}
```

- `GET /api/v1/jobs/{id}` → `{job:Job, phases:[{attempt_no,phase,state,started_at,finished_at,http_status,safe_code,safe_message}]}`；`safe_message` 不得含 token、URL 查询串或原始响应。
- `POST /api/v1/jobs/{id}/cancel` → `200 {id,state:"CANCELLED"}`（仅 `QUEUED`）；已执行或已发写动作 → `409 JOB_ALREADY_SENT`；不存在 404。

### 5.8 额度
- `GET /api/v1/balances?account_id=` → `{items:[BalanceView]}`（每账号最近快照含 buckets）：

```json
{"account_id":"acct-...","platform_id":"workbuddy_cn","unit":"workbuddy_credits",
 "remaining":"2300","total":"2300","observed_at":"2026-12-17T02:31:36Z",
 "completeness":"EXACT","source":"LIVE","stale":false,
 "buckets":[{"label":"周期资源包 300","remaining":"300","total":"300","expires_at":"..."}]}
```

  - `stale = now - observed_at > 900s`，或该账号最近一次 BALANCE job 失败且无更新快照。
  - 无快照 → `items:[]`（前端显示「未查询」），不返回 0。
- `GET /api/v1/balances/history?account_id=&from=&to=` → `{account_id,unit,points:[{observed_at,remaining,total,completeness}],gaps:[...]}`；缺失日期不回填 0。

### 5.9 汇总
- `GET /api/v1/summary?date=YYYY-MM-DD`（缺省为全局时区今日；`date` 非法 → `422`）：

```json
{"business_date":"2026-12-17","timezone":"Asia/Shanghai","generated_at":"...",
 "accounts":{"total":2,"enabled":2,"archived":16,"all":18,"live":2,"scheduled":2},
 "checkin":{"expected":2,"signed":2,"success":2,"already":0,"failed":0,"pending":0,
            "ineligible":0,"cancelled":0,"not_run":0,"need_login":0,
            "by_state":{"SUCCESS":2},"success_rate":1.0,"failure_rate":0.0},
 "counts":{"executed":18,"success":18,"already":0,"need_human":0,"failed":0,
           "ineligible":0,"inactive":0,"cancelled":4,"expired":0,"pending":0,"total":22,
           "by_state":{"SUCCESS":18,"CANCELLED":4}},
 "next_run_at":"...",
 "platform_totals":[{"platform_id":"workbuddy_cn","unit":"workbuddy_credits","remaining":"4400",
                     "observed_at":"...","completeness":"EXACT","stale":true,
                     "stale_accounts":1,"accounts":2}],
 "incidents":[{"id":"...","kind":"AUTH_REQUIRED|NEEDS_HUMAN|EXPIRY|DRIFT","platform_id":"...",
               "account_id":"...","account_label":"...","summary":"...","created_at":"..."}]}
```

  - `counts` 是**任务级**（同一账号多次重试各算一次），`checkin` 是**账号级**；页面必须用 `checkin.*` 显示「已签 x/y」。
  - `counts.executed = success+already+failed+drift+needs_human+ineligible+inactive+auth_required`；`counts.total = 各状态之和`（含 `cancelled`/`expired`/`pending`），即 `sum(by_state) == total`；`pending = queued+running+reconcile+retry_wait+wait_window`；不跨单位求 total。
  - `checkin.expected` = 启用 + 平台已接入 + 非仅人工 + 调度启用 + 资格非 INELIGIBLE/INACTIVE 的未归档账号；**不要求已登录**，未登录单列在 `need_login`；`signed` 按账号去重（当天最新 CHECKIN 为 `SUCCESS`/`ALREADY`）。
  - `business_date` 一律按全局设置时区计算（账号时区只决定排程窗口）；2026-12-17 之前的历史任务按当时账号时区记录，不迁移。
  - `platform_totals` 只含启用 + 未归档 + 已接入平台的最新 LIVE 快照；按 `(platform_id, unit)` 分组；`stale` = 任一参与合计的快照超过 900s，`stale_accounts` 给出个数。
  - `incidents` 只含启用且未归档账号；`AUTH_REQUIRED`/`NEEDS_HUMAN` 每个 `(账号, 操作)` 只取最新任务，已解决不出现，`account_id` 为真实账号。

### 5.10 设置与通知
- `GET /api/v1/settings` →

```json
{"timezone":"Asia/Shanghai","paused":false,"live_enabled_global":true,"retention_days":180,
 "notification":{"mode":"none","configured":false,"webhook_host_allowlist":[]},
 "platform_policy":[{"platform_id":"workbuddy_cn","live_allowed":true,"manual_only":false,"reason":null}],
 "version":"internal-v3"}
```

- `PUT /api/v1/settings` 只允许 `{timezone?,paused?,retention_days?,notification?}`；`retention_days` 30–3650；`live_enabled_global` 只读（出现即 422）；`notification.mode ∈ none|webhook|email`；webhook 只 https 且域名在允许清单；邮箱字段只存脱敏显示。
- `POST /api/v1/notifications/test` → `202 {outbox_id}`；未配置 → `409 NOT_CONFIGURED`；正文固定无用户数据。

### 5.11 健康
- `GET /health/live` → `200 {"status":"ok"}`（不需登录）。
- `GET /health/ready` → `200 {"status":"ready","schema_version":N,"queue_heartbeat_at":"...","live_enabled":true}`；迁移失败或心跳 >180s → `503 {"status":"degraded"}`。
- `GET /openapi.json` 可导出（FastAPI 原生）。

## 6. `result` 结构（冻结）

```json
{"outcome":"SUCCESS","eligibility":"ELIGIBLE","unit":"workbuddy_credits",
 "reward":{"amount":"100","unit":"workbuddy_credits"},
 "balance":null,"observed_at":"2026-12-17T02:31:36Z","evidence":"LIVE",
 "remote_activity_id":null,"remote_receipt_id":null,"live":true,
 "contract_version":"internal-v3","safe_reason":null}
```

- 非 `SUCCESS`：`reward=null`；`safe_reason` 为脱敏短语（如 `"状态已领取"`、`"字段缺失"`、`"未授权，请先登录"`、`"该平台尚未接入真实接口"`），**禁止**出现 mock/fixture/SIMULATION 等内部术语。
- `operation=BALANCE` 时 `balance={remaining,total,completeness}`；`operation=VALIDATE` 成功时 `outcome=SUCCESS` 且 `evidence` 为 `LIVE`/`LOCAL`。
- 真实任务 `live=true`；失败时 `evidence` 不得为 `MOCK_FIXTURE`。

## 7. 模拟执行（已删除，作废）

v1 的模拟语义、`MOCK_FIXTURE`、`seed-demo`、`SIMULATION` 全部移除；保留本节仅为说明历史，任何实现不得再引入。

## 8. 平台清单（v3.3）

| platform_id | 状态 | unit | capabilities | login_methods | live |
|---|---|---|---|---|---|
| `workbuddy_cn` | **真实接入并实测** | workbuddy_credits | BALANCE_READ / CHECKIN_STATUS / CHECKIN_CLAIM / VALIDATE | QR | true |
| `qoder_cn` | 真实接入，**真实调用未测** | qoder_credits | CHECKIN_STATUS / CHECKIN_CLAIM / VALIDATE | PAT / IMPORT | true |
| `trae_cn` | 真实接入，**真实调用未测** | trae_credits | CHECKIN_STATUS / CHECKIN_CLAIM / VALIDATE | IMPORT | true |
| `minimax_cn` | 真实接入并**实测**（设备码登录 + 签到状态查询 + 领取） | minimax_points | CHECKIN_STATUS / CHECKIN_CLAIM / VALIDATE | DEVICE_CODE / IMPORT | true |
| `lobsterai` | 未接入 | lobster_credits | 空 | 空 | false |
| `qwen_office` / `codearts_doer` / `doubao_work` | 人工记账 | 各自单位 | MANUAL_ONLY | 空 | false |

- 未接入平台：账号无法触发任务（`NEEDS_HUMAN`「该平台尚未接入真实接口」）；前端显示「尚未接入」并禁用。
- `minimax_cn` 自 M21g 起有 `DEVICE_CODE` 登录与 `CHECKIN_STATUS`：设备码走 `https://account.minimax.cn/oauth2/device/code`（PKCE S256，client_id `mcode-public`），签到时区参数为 `timezone_offset=28800&is_desktop=1&client=desktop`（**不是** `timezone_id`，此前派单写错、以实现为准）；业务接口只要 `Authorization: Bearer`，**不需要任何签名**。
- `minimax_cn` 自 v3.5（M21h）起声明 `CHECKIN_CLAIM`：`POST /minimax-cloud/api/v1/signin/claim`，`claim_result=2` 视为 `ALREADY`（幂等，不重复发放）。签到状态仍走 `GET /minimax-cloud/api/v1/signin/status`，`status=3` 即今日已签。
- `minimax_cn` 的 `BALANCE_READ` 仍未声明：积分读取（`op_credit_summary`）代码已实现，但业主未要求把积分当余额展示，其账号不出现在余额合计里。
- 双开关提示必须点名真正关掉的那一侧：平台侧 → 「该平台尚未获得真实写入许可」；账号侧 → 「请在账号页打开该账号的真实执行开关」（`error_code` 仍为 `LIVE_NOT_APPROVED`）。
- `evidence` 取值：真实接入=`LIVE`，未接入=`NOT_INTEGRATED`，人工=`MANUAL_ONLY`；**不得再出现 `SYNTHETIC`**。
- `seed-demo` 命令已删除；不得再创建演示账号。

## 9. 前端集成约定

- 只走 `/api/v1`，cookie 会话 + CSRF；错误读 `application/problem+json` 的 `code/message`。
- 触发签到/余额一律 `mode:"LIVE"`；不存在模拟模式、`VITE_API_MOCK`、`VITE_ENABLE_SIM`、`src/mock`。
- 无数据时显示「暂无数据/未查询」，不得展示任何伪造余额、任务或演示账号。
- 账号未授权（`UNCONFIGURED`/`EXPIRED`）引导「扫码登录」；`EXPIRED` 不自动重试。
- 平台未接入时禁用触发按钮并说明原因。

## 10. 验收证据

- 验收写 `qa/`（矩阵、Playwright 脚本、报告、截图），只读其他目录；每项标注 PASS/FAIL/未测。
- 总控汇总到 `PROGRESS.md`；本机无法验证项（Docker、72h 续航、HTTPS 反代、真实通知外发）固定标「未测」，不得声称已验证。

## 11. 真实授权（CLI 登录态，v2 保留）

- 凭据格式 `CLI_AUTH`，来源 CodeBuddy CLI 登录态（`auth.accessToken`、`auth.refreshToken`、`auth.refreshExpiresAt`、`auth.expiresIn`、`auth.refreshExpiresIn`、`auth.lastRefreshTime`、`auth.domain`），Fernet 加密按 `account_id` 存。
- 账号 `live_enabled` 与平台 `live_allowed` 双开关决定能否真实执行；扫码登录新建的账号默认 `live_enabled=true`（真实凭据即真实账号）。
- 失败分类：401/403 → `AUTH_REQUIRED`；12153 / `Offline user session not found` → `EXPIRED`；网络/5xx/429 → 指数退避（30m/60m/120m…上限 6h），期间保持 `VALID`。

## 12. 官方登录会话与 Token 续期（v2 冻结，保留）

- 参考实现：`https://github.com/Maquer/workbuddy-checkin`（MIT，见 `NOTICE`）。
- 登录：`POST {base}/v2/plugin/auth/state?platform=CLI`（body `{}`）→ `data.state`、`data.authUrl`；授权完成后 `GET {base}/v2/plugin/auth/token?state=<state>` 轮询取 `data.accessToken`/`data.refreshToken`；`GET {base}/v2/plugin/login/account?state=<state>`（Bearer）取 uid/nickname/enterpriseId。UA `CLI/2.63.2 CodeBuddy/2.63.2`，轮询上限 15 分钟。
- 续期：`POST {base}/v2/plugin/auth/token/refresh`（**无 body**），header `X-Refresh-Token`、`X-Auth-Refresh-Source: workbuddy`、`Authorization: Bearer <accessToken>`；响应新 refreshToken 必须回写（轮换）；到期前 24h 预刷。
- base：CN `https://copilot.tencent.com`，Global `https://www.workbuddy.ai`；billing base CN `https://www.codebuddy.cn`、Global `https://www.workbuddy.ai`。
- 余额：`POST /billing/meter/get-user-resource-summary`（CN，**无 `/v2`**）→ `data.TotalCredits`；`/v2/...` 为 404，不得使用。

### 12.1 端点（冻结）
- `POST /api/v1/auth/sessions` body `{"platform_id":"workbuddy_cn","region":"CN"|"GLOBAL"}` → `201 {id,state:"PENDING",auth_url,expires_at,poll_after_ms}`。服务端创建 auth state 并在后台轮询；**浏览器不接触任何 token**。
- `GET /api/v1/auth/sessions/{id}` → `{id,state,account,auth_url?,expires_at,safe_reason}`；`state ∈ PENDING|AUTHORIZED|EXPIRED|FAILED|CANCELED`；`account` 在 AUTHORIZED 时为 `{id,label,masked_uid}`，否则 `null`。
- `DELETE /api/v1/auth/sessions/{id}` → `204`；取消后临时状态丢弃，不建账号。
- `POST /api/v1/accounts/{id}/login` → 同会话，AUTHORIZED 时绑定该账号；uid 不一致 → `FAILED`（`safe_reason`：账号不匹配），不覆盖原凭据。
- `POST /api/v1/accounts/{id}/token/refresh` → `200 {refreshed:true,expires_at}`；`409 AUTH_REQUIRED`（refreshToken 缺失/失效）。
- 同一时刻最多一个 `PENDING` 会话；新会话令旧会话 `CANCELED`。

### 12.2 约束
- token 仅存加密字段；任何响应、日志、审计、错误信息不得出现 token 原文；`auth_url` 可下发（官方域名）。
- 网络白名单仅 `copilot.tencent.com`、`www.codebuddy.cn`、`www.workbuddy.ai`；`trust_env=False`、不跟随跨域重定向。
- 自动续期由后端 keepalive 完成（30–60 分钟检查一次），前端只展示 `auth_status` 与到期时间，不参与刷新。

## 13. 变更记录

- v4.0（2026-12-18，M24 讯飞 / 商汤 / Qoder 国际版）：业主「讯飞商汤 trae 啥的 还有 qcoder 都给我做了」。先探测再落地，不编接口。
  - **讯飞星火 `xfyun`（新）**：无凭据实测 `spark-api-open.xf-yun.com` 的 `/v1/models`、`/v1/chat/completions`、`/v1/user/balance` 都回 `401 HMAC signature cannot be verified: apikey not found`（= 路由存在且要鉴权）。因此：登录 `IMPORT`（粘控制台 API 口令，纯文本或 `{"api_password":…}`），`VALIDATE` 打 `/v1/models`，`BALANCE_READ` 打 `/v1/user/balance`。余额字段没有真实账号验证过，所以解析只认常见键名，认不出就回 `NEEDS_HUMAN` + 可读原因，`completeness` 固定 `PARTIAL`——**绝不给假数字**。星火没有签到接口，`claim()` 抛可读的 `UnsupportedOperation`。
  - **商汤日日新 `sensenova`（新）**：实测 `/v1/llm/models`、`/v1/llm/chat-completions`、`/compatible-mode/v1/chat/completions` 全回 `401 {"error":{"code":16,"message":"Forbidden"}}`（= 存在）。登录 `IMPORT`（`{"ak","sk"}` 走官方 JWT HS256：`iss=ak`、`exp=now+1800`；或 `{"api_key":…}`/`AK:SK` 单行），能力只声明 `VALIDATE`（打 `/v1/llm/models`）。没有公开的余额/签到契约，`balance()`/`claim()` 抛可读错误，`supports_balance()` 为 `False`。
  - **Qoder 国际版 `qoder_intl`（从「未接入」升级为真实接入）**：实测 `openapi.qoder.sh` 的 `/api/v1/userinfo`、`/sash/api/v1/me/campaigns` 回 `401 TOKEN_INVALID`（路由存在、布局与国内版一致；`api.qoder.com` 是另一套「invalid apikey」网关，不采用）。做法：`qoder_real` 内部按 `platform_id` 选主机（`BASES`），国际版复用同一套 PAT → jobToken 交换 → campaigns 签到/领取流程，`PAT`+`IMPORT` 两种入口都收同一个 PAT。真实调用仍未测（无国际版 PAT），目录里如实标注。
  - **TRAE CN 复核**：`api.trae.cn/trae/api/v2/ug/checkin_credits/status` 与 `/trae/api/v2/pay/ide_user_ent_usage` 用无凭据请求分别回 `200 code=1001`、`401 code=1001`，说明现有实现打的主机与路径仍然正确，未做改动。
  - **只读校验放行**：`executor` 的平台级闸门对 `VALIDATE` 单能力平台（商汤，平台写入许可恒为 0）放行只读校验，条件是「平台真有适配器模块 + 账号侧开关打开」；`zhima_cn`（无模块）行为不变，`CHECKIN_CLAIM`/`BALANCE_READ` 的闸门完全不变。
  - 目录从 16 条变 **18 条**；`live_allowed` 里新增 `qoder_intl`、`xfyun`（有真实读写能力），商汤只有 `VALIDATE` 所以仍为关闭。
  - 测试：后端 **306 passed**（新增 `tests/unit/test_xfyun_sensenova.py` 10 条、`tests/contract/test_provider_login_extra.py` 9 条——含「商汤这类只有 VALIDATE 的平台手动校验能跑通」与「上游抖一下不能记成 VALID」；`tests/unit/test_qoder_real.py` 9 条——含「换 jobToken 回 400 归令牌无效」「5xx 仍是上游故障」；`test_manifest` 改为 18 条目录并锁定新平台能力/登录方式；`test_balances_summary_settings` 的 `live_allowed` 扩到 7 个平台）；前端 `vitest` 161 条、`vue-tsc` 0 错。
  - 线上核对（真实网络）：用假口令导入 → `xfyun` 回「讯飞 API 口令无效或已失效，请重新粘贴」、`sensenova` 回「商汤 AK/SK 或 API Key 无效，请重新粘贴」，说明主机、路径、鉴权头与失败分类都已打通，只差真实凭据。
  - **前端导入文案契约（M24 补充）**：`ImportInput.vue` 收 `label` / `placeholder` / `hint` 三个可选 prop（默认「登录态 / 凭据」），文案规则集中在 `frontend/src/utils/importCopy.ts` 的 `importCopyFor(platform_id)`，`AccountCreateDrawer.vue` 只做透传；不同平台粘贴的东西不同（讯飞 API 口令、商汤 AK/SK 或 API Key、Qoder PAT、TRAE `storage.json`、MiniMax 登录态 JSON）。前端不解析、不改写凭据，整段原样提交；校验失败的提示由后端给。
  - **上游错误分类修正**：Qoder `POST /api/v1/jobToken/exchange` 对无效 PAT 回的是 `400 {"errorCode":"BadRequest"}`（2026-12-18 实测，国际版与国内版一致），因此该 4xx 归 `AuthRejected`（用户看到「令牌无效或已过期，请重新生成」），5xx 仍是上游故障；日志只记状态码与 `errorCode`，从不记凭据。
  - **导入未验证不记 VALID**：`IMPORT` 后只有探测结果属于 `SUCCESS/ALREADY/NEEDS_HUMAN` 才 `auth_status=VALID` + 开线上开关；`RETRY_WAIT`/`FAILED`（网络抖动、5xx、限流）时凭据照旧加密保存，但 `auth_status=REVIEW`、`live_enabled=0`，会话 `state=FAILED` 且 `safe_reason` 说明「凭据已经保存，但这次没从上游拿到确定结果」。前端 `REVIEW` 的展示标签为「待校验」。
  - **商城/Qoder 余额一手实测（2026-12-18，业主真实 PAT）**：Qoder 的积分余额在 `GET {BASE}/sash/api/v2/me/usage` 的 `qoderUsage.userQuota`（`total/used/remaining/percentage/unit=credits`），另带 `userType`、`isQuotaExceeded`、`expiresAt/refreshAt`。因此 `qoder_cn`/`qoder_intl` 的 `capabilities` 增加 `BALANCE_READ`，`completeness=EXACT`；`userQuota` 缺失或没有 `remaining` 时回 `NEEDS_HUMAN` 并且 `remaining=None`（绝不编数字）。401/403 归 `AUTH_REQUIRED`，5xx 归上游故障。
  - **PAT 向导（前端）**：Qoder 的令牌不在 API 文档里，而在账号后台「服务集成」页（`https://qoder.cn/account/integrations`，未登录会 302 到登录页 —— 2026-12-18 实测）。抽屉在 PAT / IMPORT 两种方式下都渲染 `utils/patGuide.ts` 给的步骤清单，并在链接立得住时给一个「打开 Qoder 服务集成页」按钮（`target=_blank`、`rel=noopener noreferrer`、只允许 https）。国际版站点地址未核实，只给步骤不给链接，避免把人指到国内站。
  - **多模态透传 + 图片支持矩阵实测（2026-12-18，两轮）**：网关不拦图片也不改图片。`POST /v1/chat/completions` 的 `messages` 原样转给上游（只改 `model`）；`POST /v1/messages` 的 Anthropic `image` block 转成 OpenAI `image_url`（`data:` → base64 data URL，`url` 源原样保留），不再静默丢弃；MiniMax 通道反向把 `image_url` 转成 Anthropic `image` block（实测 `mm/MiniMax-M3.1-Flash` 看图正确）。逐通道实测（同一张纯色 PNG 问颜色）：`wb/deepseek-v4.1-flash`、`wb/deepseek-v4-pro`、`wb/hy4`、`mm/MiniMax-M3.1-Flash`、`zm/qwen4-35b-a3b` 全部读图正确；**`zm/deepseek-v4.1-flash` 读不了**——芝麻目录里这条 `supportsVision=0`，chat 接口直接回 `code 1021 模型[…]不支持图片输入`。注意结论边界：**模型本身是多模态的**（同一个 deepseek-v4.1-flash 走 workbuddy 通道能读图），是芝麻这条接入关掉了视觉并在入口拦截；在芝麻侧把能试的形态都试了（data URL、真实可下载 URL、`attachments` 数组、`image`/`input_image`/`video_url` 块）—— 芝麻的 message content 只接受 `text` 和 `image_url` 两种变体，其余 400 反序列化失败，`attachments` 被静默忽略（`prompt_tokens` 只算文本、模型回「未提供图片」）。因此网关只能把这个上游错误翻成可操作的 400 并指路（`zm/qwen4-35b-a3b` 或换通道 `wb/deepseek-v4.1-flash`），不做伪装成功。附带查明芝麻的附件上传接口 `POST /agent/system/attachment/upload/file`（multipart，返回 `data.id`，`GET /agent/system/attachment/download/file?id=…` 可取回，无需鉴权），但上传得到的图片仍无法喂给 `supportsVision=0` 的模型。
  - **流式必须自带 `finish_reason`（2026-12-18 线上复现）**：客户端（pi-ai / DSH / 各家 SDK）判定一次流式答复成功，看的是有没有带 `finish_reason` 的终止块；芝麻 `/ai-api` 的事件流只有 `ended` 事件，第一次接入时网关只发「content 块 + `[DONE]`」，DSH 侧报 `失败原因：Stream ended without finish_reason`，501ms 后自动重试、正文被丢掉。现在 `zhima_lane` 两条路都保证：首块 `delta.role=assistant`、末块 `finish_reason="stop"`（上游给了就沿用，没给由 `_terminal_chunk()` 补）、中途异常改发 `{"error":{…}}` 事件再 `[DONE]`（不再硬断连）；另外 `/ai-api` 的 `_zhima/messagePhase=commentary` 旁白块不再拼进正文，`ended.turnStatus` 不是 `completed` 时抛错而不是当成成功答复。单测见 `tests/unit/test_zhima_vision.py`（19 例）。
  - **芝麻视觉改走 `/ai-api` 会话通道（2026-12-18 查清并落地）**：芝麻网页版能看图，是因为它不走兼容层，而走自用的会话式 agent 运行时 —— `POST /ai-api/sessions` 建会话 → `POST /ai-api/session/upload`（multipart，返回 `{resourceId, path:/inputs/…, filename, mimeType, sizeBytes}`）把图落进会话工作区 → `POST /ai-api/chat`（body：`{sessionId, input, inputResources, eventType, thinking, stream, appCode, llmModelId, modelSource}`，其中 `inputResources` 每项只收 `resourceId/path/filename/mimeType/sizeBytes`，多塞 `sessionId` 会 422）→ SSE 事件流（`run_start` → `update`（`agent_message_chunk` 的 `content.text` 是正文，另有 `tool_call` `view_image`）→ `context_usage` → `ended`）。harness 用 `view_image` 工具读图，所以 `supportsVision=0` 的 `deepseek-v4.1-flash` 也能答对图里颜色（实测红/绿/蓝/黄/紫全对）。网关规则：带图请求中 `supportsVision=1` 的模型仍走兼容层，其余自动改走 `/ai-api`，对外仍是 OpenAI 的 `image_url` 入参与 SSE 出参；每轮结束后尽力 `POST /ai-api/sessions/delete` 清会话。实现见 `zhima_lane.collect_images / needs_ai_api / stream_vision`，单测 `tests/unit/test_zhima_vision.py`（14 例）。
  - **芝麻模型清单与 id 解析（2026-12-18 实测）**：`/copilot/providers/models/all` 只有两条 ——`deepseek-v4.1-flash`、`qwen4-35b-a3b`（旧的 `qwen3.6-27b` 已下架，发它会回「模型不存在」），因此 `LANE_MODELS["zhima"]` 同步为这两个。芝麻只认目录里的内部 id（`TJ…`），发展示名会回「模型不存在」，所以 `_prepare` 拿不到清单报 502、名字不在清单报 400 并列出真实可用模型；连接层 `10054` 断连自动重试一次。
  - **响应头编码 bug（2026-12-18 线上复现）**：账号 label 带中文（`YY-微信号`）时，网关把 label 直接塞进 `X-Hub-Account` 响应头，Starlette 用 latin-1 编码头值抛 `UnicodeEncodeError`，整个请求被兜成 500「服务内部错误」——纯文本请求一样挂，跟模型无关。现在统一走 `_header_value()`（先截 40 字符再百分号编码）。
  - **讯飞凭证形态澄清（业主实测反馈）**：控制台很多页面只显示 APIKey / APISecret（那是 WebSocket HMAC 那套），而 HTTP 接口（`/doc/spark/HTTP调用文档.html` §3.2）要的是「HTTP 服务接口认证信息」里的 **APIPassword** 整串，直接 `Authorization: Bearer <APIPassword>`。因此 `parse_import` 三种输入都收：整串口令；`{"api_password": …}`；`{"api_key","api_secret"}`（按官方格式用英文冒号拼成 `APIKey:APISecret`），并保留 `app_id` 到加密记录里。前端导入框文案、占位符与提示同步改成「APIPassword」，写清控制台位置和拼接办法。

- v3.10（2026-12-18，M24 账号池 + 用量记账）：网关从「一条通道只用一个账号」改成「按用量轮转的账号池」。
  - **`pool_accounts(db, user_id, channel)` 取代单选**：候选只含 `enabled=1 AND auth_status='VALID' AND archived_at IS NULL` 且 `owner_user_id` 为本人或 `NULL` 的账号；排序 = 本人账号优先 → `MAX(gateway_usage.created_at)` 升序（从没用过的排最前）→ 累计调用数升序 → `updated_at DESC`。`pick_account()` 保留旧签名，返回池首。
  - **故障切换**：`/v1/chat/completions` 与 `/v1/messages` 的流式/非流式四条路径都按池顺序重试，单次请求最多 `MAX_POOL_ATTEMPTS=3` 个账号；切换条件为 `retryable` 或状态码 `401/402/403/408/409/429/500/502/503/504`；非切换错误（如 `400` 模型不存在）立刻返回原文。每次失败尝试照常写一条 `gateway_usage`（带真实状态码），**只有成功那次记 200**，全部失败时返回最后一次的真实状态，不伪造成功。
  - **401 退池**：上游 401（凭据过期）会把该账号 `auth_status` 写成 `EXPIRED`，下一轮不再进池；调度/校验重新登录后可回到 `VALID`（非永久封禁）。
  - **流式 token 落库**：`_sniff_usage()` 在转发的 SSE 块里嗅探 `usage`（OpenAI 形 `prompt_tokens/completion_tokens`，Anthropic 形 `input_tokens/output_tokens`），`relay()` 结束（含异常）时用嗅探值写 `gateway_usage.tokens_in/tokens_out`；`/v1/messages` 的 `message_delta` 也改吐真实 `usage`（以前恒为 0）。
  - **芝麻兼容层不再写死 0**：`zhima_lane.chat()` 解析上游 SSE 的 `usage` 并同时用于响应体与返回值，`/ai-api` 视觉路径用 `context_usage.usedTokens`（首条=上下文，末条差值=回答）填 `usage`，流式终止块也带 `usage`。`/api/v1/gateway/zm-stats` 因此不再恒为 0。
  - **`lane_available()` 增加池视图**：除 `accounts` 计数外返回 `balanced` 与 `pool[]`（`id/label/calls/tokens/last_used`），API 网关页「通道状态」逐账号展示累计用量。
  - 测试：新增 `tests/unit/test_gateway_pool.py`（10 条：入池条件、LRU 旋转、本人优先、401 退池、切换与不切换、全失败返回最后状态）与 `tests/unit/test_gateway_usage.py`（5 条：嗅探 OpenAI/Anthropic 形态、芝麻兼容层真实 usage、流式流水落 token）。后端 **356 passed**。
  - 真机验证（2026-12-18）：`wb/auto` 连打 4 次账号交替为 `19310270029` → `YY-微信账号` → `19310270029` → `YY-微信账号`；`zm/qwen4-35b-a3b` 非流式落 `28/234`、`zm/deepseek-v4.1-flash` 流式落 `33/53`，`zm-stats` 总 Tokens 从 0 变 348。

- v3.9（2026-12-18，M23b 供应商补齐 + MiniMax 余额）：按业主 `CreditsHub_remaining_providers.md` 推进，只接「能真跑」的部分。
  - **修：国际版「网页授权完了回网关没反应」（业主实测）**——两个真 bug：
    1. `login_sessions._is_device_code()` 只认 `minimax_cn`，`minimax_intl` 的 DEVICE_CODE 会话掉进了 WorkBuddy 扫码轮询分支，拿着 MiniMax 的 `device_code` 去问 `www.workbuddy.ai/v2/plugin/auth/token`，永远拿不到 AUTHORIZED；改为「`method=DEVICE_CODE` 且 platform 在 `provider_login.DEVICE_MODULES` 里」。
    2. `minimax_real.fetch_profile()` 声明了 `agent_base` 参数却忘了传给 `_agent_call`，国际版用 `agent.minimax.io` 拿到的 token 被拿去问 `agent.minimax.cn` → 401；补上 `agent_base=agent_base`。
    并发也修了：前端 GET 与后台 `session_scan` 会同时轮询同一会话，一次性设备码只有一次能换到 token，输家拿 400 后以前会把会话写成 FAILED，抹掉赢家的授权。现在 `_finish` 带状态守卫（`AUTHORIZED` 永远覆盖，`FAILED/EXPIRED/DENIED` 只能从 `PENDING` 迁移），并给每个会话加锁 + 允许 `poll_after_ms` 节流（官方 `interval=3`）。
  - 新增回归测试 3 条：国际版设备码全链路打 `account.minimax.io` / `agent.minimax.io`（断言不出现 workbuddy）、后台扫描不把国际版当扫码会话、已授权会话不被迟到的失败轮询覆盖。后端 **280 passed**。
  - **MiniMax 余额真的接上了（原问题：代码里有 `fetch_credits` 却没声明也没 `balance()` 入口，所以界面永远没有「查余额」）**：`adapters/minimax_real.py` 新增 `balance()`，打 `POST /matrix/api/v1/commerce/get_membership_info`（同一套 Bearer），读 `op_credit_summary.total_remaining_amount`（回落 `total_remains_credit`），`supports_balance()` 改回 `True`，manifest 里 `minimax_cn` 升到 `FULL_CAPABILITIES`。**不编总量**：`total=None`、`completeness=EXACT`；401 → `AUTH_REQUIRED`、5xx/业务码非 0 → `RETRY_WAIT`，绝不返回假 0。线上实测（真实账号 `acct-06a6…`）：`state=SUCCESS`、`BALANCE_READ http_status=200`、`remaining=799.17 minimax_points`。
  - **新增平台 `minimax_intl`（MiniMax Code International）**：与国内版主机隔离，**授权 `account.minimax.io` / 业务 `agent.minimax.io`**。三条实测结论：①`minimaxi.com` 是**国内站**账号域，把国际版登录指过去会跳到国内站（业主实测「为啥给我跳到国内站了」），不能用；②国际版业务 API 只有 `/minimax-cloud/api/v1/*`（`signin/status`、`credit/details` 实测存在并做 token 校验），**没有 `user/profile`**；`/matrix/api/v1/user/profile` 在 `.io` 上只是一条把请求 307 甩到 `agent.minimaxi.com` 的遗留代理，而那边不认 `.io` 的 token → `401 invalid access token`；③因此账号标识改从 `credit/details` 里取（`user_id`/`uid` 等键名递归查找，顺带取 `user_name` 当昵称），matrix 仅作兼容兜底。签到时区参数用 `timezone_id`（默认 `Asia/Shanghai`，可用账号时区覆盖）；能力只声明 `("CHECKIN_STATUS","VALIDATE")`，`CHECKIN_CLAIM`/`BALANCE_READ` **不声明**（未实测），`claim()`/`balance()` 直接抛可读的 `UnsupportedOperation`。**登录方式 = `DEVICE_CODE`（浏览器网页授权）+ `IMPORT`（备用）**：`POST /auth/sessions` 用 `{"platform_id":"minimax_intl","region":"GLOBAL","method":"DEVICE_CODE","payload":{}}` 即向 `https://account.minimax.io/oauth2/device/code` 申请一次性验证码（`client_id=mcode-public`、`scope=agent.default`、`audience=agent-backend`、PKCE S256），响应里 `user_code` 形如 `ZW65-64HS`、`auth_url=https://account.minimax.io/oauth-authorize?user_code=…`。登录态导入复用国内版解析器但把 `region` 标成 `GLOBAL`。
  - **其余渠道如实登记、不编能力**：`loomy`、`raccoon`、`qoder_intl`、`zcode`、`cline`、`gemini` 进目录，`capabilities=()`、`login_methods=()`、`disabled_reason` 逐条写清差什么（Loomy 无刷新端点/参数未核实、Raccoon 奖励周期未验证、Qoder 国际版需重核协议、ZCode 需人工验证码、Cline/Gemini 仅只读且契约未核实）。目录从 9 条变 16 条。
  - **`migrate._sync_platforms` 改为「先 INSERT OR IGNORE 再 UPDATE」**：以前只 UPDATE，新目录项进不了库，供应商页永远看不到它们。
  - **`live_enabled` 判据放宽**：由「必须 `CHECKIN_CLAIM`」改为「除 `VALIDATE` 外还有真实能力且非 manual_only」。只有签到状态可读的 `minimax_intl` 因此不会被双开关挡住；`zhima_cn`（仅 `VALIDATE`）仍保持关闭。
  - **ZM 调用统计收进管理员**：`GET /api/v1/gateway/zm-stats` 改用 `require_admin`（普通用户 403 `FORBIDDEN`），侧栏菜单与前端路由 `meta.adminOnly` 同步。
  - 测试：后端 **277 passed**（新增 `tests/unit/test_minimax_intl.py` 7 条——含「设备码登录打 `account.minimax.io/oauth2/device/code` 且回 `user_code`/`auth_url`」、MiniMax balance 三条、ZM 管理员门禁一条；`test_manifest` 改为 16 条目录 + 未接入渠道空能力断言）；前端 `vitest` **154 passed**、`vue-tsc` exit 0、`vite build` 通过。

- v3.8（2026-12-18，M23 网关控制台成形）：网关从"一页搞定"拆成 4 个菜单，补齐 Key 找回、记录明细、调用统计与签到配置。
  - **Key 可复制（迁移 007）**：`gateway_keys` 增加 `key_secret`（Fernet 信封，绑定 `gateway-key-{id}`）/`secret_updated_at`。`POST /keys` 照旧只在响应里回一次明文，同时加密落库；`GET /api/v1/gateway/keys/{id}/secret` 给属主（或管理员）取回完整 Key，供界面「复制」；升级前生成、只有哈希的旧 Key 返回 `409 KEY_SECRET_UNAVAILABLE`。`GET /keys` 每行增加 `has_secret`。新增 `POST /api/v1/gateway/keys/{id}/rotate`：给同一把 Key 换新值（`prefix`/`key_hash`/`key_secret` 同步更新，旧值立即失效），旧 Key 靠它变回可复制。**没有明文入库**——服务端存的是加密信封，读回需要 `HUB_KEY_FILE`。
  - **调用记录 `GET /api/v1/gateway/usage`**：分页参数 `page`（默认 1）、`page_size`（默认 **10**、上限 200），筛选 `channel`、`ok=all|ok|error`、`date=YYYY-MM-DD`，管理员可加 `user_id`；返回 `{items,total,page,page_size,pages}`，并保留 `usage`/`totals` 兼容字段。前端 `/gateway/logs` 一页固定 10 条。
  - **调用统计 `GET /api/v1/gateway/stats`**：`period=today|week|month|custom`，`today` 按小时分桶（`bucket=hour`），其余按天；可带 `date`（周/月的锚点日）或自定义 `start`/`end`，非法日期统一 422 `VALIDATION_ERROR`。返回 `calls/ok_calls/errors/success_rate/tokens_in/tokens_out/avg_ms/streams`、`series[{slot,calls,errors,tokens}]`、`channels[]`、`models[]`，以及 `points[]`（积分通道的 `remaining`/`consumed`）。积分口径：`remaining` 取该通道账号最新一条 `balance_snapshots`，`consumed` = 区间内前一条减最新一条；没有快照时两者都是 `null`，不编数字。时区固定 `TZ_OFFSET=8h`（与 Hub 业务时区一致）。前端 `/gateway/stats` 用折线图 + 通道/模型表 + 积分卡展示。
  - **接入指南 `/gateway/guide`**（纯前端 `AgentSetupView.vue`）：Claude Code、Codex CLI、Cursor/Cline/Roo/Continue、Cherry Studio/LobeChat/NextChat、Python/Node SDK 的填法，模型名从 `GET /api/v1/gateway/channels` 实时取。
  - **签到配置 `GET|PUT /api/v1/checkin/config`**：按能力过滤，只列声明 `CHECKIN_CLAIM` 的平台（`zhima_cn` 无签到，天然不出现；硬塞它的账号 id → `409 CHECKIN_NOT_SUPPORTED`）。`PUT` 体 `{local_time,timezone,fallback_time?,window_start?,window_end?,account_ids[]}`，校验 `HH:MM` 与时间窗后为**每个有能力账号** upsert 一条 `schedules`（`enabled = id in account_ids`）。响应 `{timezone,local_time,fallback_time,window_start,window_end,account_ids,accounts[],platforms[]}`，`accounts[]` 带 `label/platform_name/auth_status/selected/local_time/next_run_at(由 next_schedule_run 现算)`；普通用户只看自己的账号。前端 `/schedule` 改为该页（原 ScheduleView 不再路由）。
  - **通道标题去噪**：`LANE_TITLE` 只保留通道 id（`workbuddy`/`minimax`/`zhima`），不再带括号注释；`GET /gateway/channels` 的 `title` 同样。
  - **ZM 调用统计 `GET /api/v1/gateway/zm-stats`（业主 2026-12-18 追加）**：把旧芝麻网关 `/api/admin/stats`（网关监控页）的口径**原样搬过来**，数据源换成 Hub 的 `gateway_usage`（只取 `channel='zhima'`）+ `accounts`（`label` 即手机号，已按旧规则打码）。返回 `accounts`（芝麻账号数）、`active_today`、`today/week/month/total` 的 `requests`+`tokens`、`detail[{account_id,phone,alias,cnt,today_cnt,tokens,succ,last,last_at}]`（按手机号聚合、调用次数降序、同次数按最后调用时间降序）、`generated_at`。筛选参数 `phone`：完整号会先按 `mask_phone`（前 3 + `****` + 后 4）再匹配 `accounts.label`，打码号 `133****0630` 也能直接筛，留空看全部。时间边界与展示统一按业务时区 `+08:00`（不依赖服务器本地时区）。前端 `/gateway/zm-stats`（`ZmStatsView.vue`）复刻旧页：8 个总览数字、账户调用排行（今日，带横条）、账户调用明细（手机号/请求次数/今日/Token 用量/成功率/最后调用），两张表都是 10 条一页 + 老式翻页器。菜单：网关分组新增 **ZM调用统计**。
  - **网关页收口（业主 2026-12-18 追加）**：通道状态里去掉右上角「去登录账号」，芝麻卡片去掉「短信登录」入口——账号统一到「供应商 → 详情 → 添加账号」登录。`POST /api/v1/zhima/sms` / `POST /api/v1/zhima/login` 端点与供应商页的短信登录保持不变（v3.7 里「网关页的芝麻卡片仍保留同一套短信登录」这句自此作废）。
  - 菜单：网关分组 = API 网关 / 调用记录 / 调用统计 / 接入指南；任务管理 = 签到配置 / 执行记录。`pill/empty-hint/row-actions/scope-switch` 等公共样式提到 `tokens.css` 共用。

- v3.7（2026-12-17，M22 多用户 + 内置网关）：Hub 从"单管理员额度台"扩成"多用户控制台 + 自己的 OpenAI/Anthropic 兼容网关"。
  - **多用户**：新增 `users`（`username`/`password_hash`(argon2)/`role∈{admin,user}`/`enabled`）与 `user_sessions`；`/auth/login|session|logout` 不变但返回体增加 `role`/`user_id`；新增 `GET|POST /api/v1/users`、`PATCH|DELETE /api/v1/users/{id}`、`POST /api/v1/users/me/password`。管理员管理所有人，普通用户只能读改自己；不能停用/降级/删除当前登录账号。迁移 005。
  - **账号归属**：`accounts.owner_user_id` —— `NULL` = 共享（管理员建的、所有人都能借用），非空 = 私有（普通用户自己登录的，只有本人与管理员可见可用）。普通用户完成一次扫码/设备码登录后自动认领新建账号（只认领无主账号，绝不抢占）。
  - **网关 Key**：`gateway_keys`（`prefix` + `key_hash`=sha256，明文只在创建响应返回一次；`channels` 逗号白名单；`rpm_limit`/`daily_limit`）。端点 `GET|POST /api/v1/gateway/keys`、`PATCH|DELETE /api/v1/gateway/keys/{id}`、`GET /api/v1/gateway/usage`、`GET /api/v1/gateway/channels`、`GET /api/v1/gateway/me`。
  - **转发面（应用根路径，不走 Cookie 会话）**：`GET /v1/models`、`POST /v1/chat/completions`（OpenAI 形态，支持 `stream`）、`POST /v1/messages`（Anthropic 形态，非流式与流式都重建为 Anthropic SSE）。鉴权 `Authorization: Bearer sk-hub-…` 或 `x-api-key`；`model` 写成 `通道/模型`（`wb/auto`、`mm/MiniMax-M3.1-Flash`、`zm/<模型>`）。响应头 `X-Hub-Channel`/`X-Hub-Account` 标明当次命中的通道与账号。
  - **通道（lane）**：`workbuddy`（腾讯 CodeBuddy 积分）、`minimax`（MiniMax Code 积分）、`zhima`（芝麻 Copilot）。每个通道按"自己的账号优先 → 共享账号兜底"选号，读同一套加密凭据；额度消耗的是上游账号的真实余额。
  - **芝麻通道**：迁移 006 新增平台 `zhima_cn`（`capabilities=["VALIDATE"]`、`live_enabled=0`，因为它只做文本转发、没有签到）。登录是 `SMS`（手机号 + 短信验证码），作为一等登录方式进入 `auth_sessions`：`POST /api/v1/auth/sms/code` 发验证码，`POST /api/v1/auth/sessions`（`method=SMS`、`payload={phone,code,captcha_id?}`）同步完成登录并返回 `state=AUTHORIZED`；凭据存 `CLI_AUTH`（`uid`=手机号、`kind=SMS`）。入口在供应商详情页的「添加账号」，与 WorkBuddy/MiniMax 一致；网关页的芝麻通道卡片仍保留同一套短信登录（`POST /api/v1/zhima/sms|login`，另加 `POST /api/v1/zhima/accounts/{id}/refresh`、`GET /api/v1/zhima/models`）。前端 `isLivePlatform`（写操作门槛）不变，新增 `hasRealLogin`/`canLoginPlatform`（登录门槛，只认 `login_methods` + 真实能力）。
  - **平台 live 语义收紧**：`live_enabled` 现在只在声明了 `CHECKIN_CLAIM` 时打开（原为"有任一能力即打开"），避免只读/只转发的平台在设置页被读成"已许可写入"。
  - **CLI**：`init-admin --force` 与 `set-password` 同时更新 `users` 里的同名行并清空 `user_sessions`。
- v3.6（2026-12-17，M21i）：新增**建号后自动校验**——设备码绑号 / IMPORT 导入 / PAT 校验成功后，服务端自动跑一次与手动 VALIDATE 相同的探测（墙钟上限 15s），结果照常落 `last_probe_at`/`last_probe_result` 与 `auth_status`；超时或异常时账号留在 `REVIEW`（`safe_reason` 含「自动校验」），登录响应不受影响，账号永不因此回滚。设备码建号同时置 `live_enabled=1`（与 IMPORT/PAT 一致，业主确认「授权完直接可用」）。闸门语义与 `error_code` 未变。
- v3.5（2026-12-17，M21h）：`minimax_cn` 增加 `CHECKIN_CLAIM`（`POST /minimax-cloud/api/v1/signin/claim`，`claim_result=2` → `ALREADY` 幂等），业主账号退出「仅人工签到」；`BALANCE_READ` 仍不声明。双开关失败文案改为点名真正关闭的一侧（`error_code` 不变）。`summary.checkin.expected` 随能力变化把 MiniMax 账号计入分母。
- v3.4（2026-12-17，M21g）：`minimax_cn` 从「仅导入」升级为 `DEVICE_CODE`（RFC 8628 + S256 PKCE，`account.minimax.cn/oauth2/device/code`）+ `IMPORT`，能力开 `CHECKIN_STATUS`/`VALIDATE`；签到参数为 `timezone_offset=28800&is_desktop=1&client=desktop`（派单里的 `timezone_id` 作废）；业务接口仅 Bearer、无签名。`CHECKIN_CLAIM`/`BALANCE_READ` 代码已实现但暂不声明。
- v3.3（2026-12-17）：§8 平台清单按实际落地重写（qoder/trae 真实接入但真实调用未测；minimax 仅 `VALIDATE`、无 `CHECKIN_CLAIM`，其账号不计入 `checkin.expected`；`evidence` 不再出现 `SYNTHETIC`）。排程写入侧与手动建单统一使用全局业务日：`job.business_date` 取 `app.timezone` 的当天，账号时区只决定签到窗口与展示（§5.9）。
- v3.2（2026-12-17）：M21 实现落地后回填契约——§5.5 登录会话的 `method`/`payload`/`account_id`、`login_methods` 与 `capabilities` 取值、https 与 `expires_at` 规则；§5.9 汇总新增 `accounts`/`checkin`/`generated_at`/`stale_accounts` 与「任务级 vs 账号级」口径、`business_date` 单一业务时区规则、`/jobs` 非法 `date` → 422、`/jobs` 增加 `total`。MiniMax 红线：不实现逆向签名、不实现 claim，签到一律 `NEEDS_HUMAN` + 人工签到提示。
- v3.1（2026-12-17）：新增供应商接入增量约定，见 `dispatch/M21-provider-contract.md`（`GET /platforms` 增加 `login_methods`；`POST /auth/sessions` 支持 `QR|DEVICE_CODE|PAT|IMPORT`；TRAE/Qoder/MiniMax 的凭据、失败分类与能力声明）。冲突时以该文件为准，§1–§12 其余不变。
- v3.0（2026-12-17）：移除模拟执行（mock 适配器、`MOCK_FIXTURE`、`seed-demo`、`SIMULATION`）；`job.mode` 仅 `LIVE`；真实账号永不进 mock；扫码建号默认 `live_enabled=true`；平台范围收窄为 WorkBuddy CN；契约文件因编码事故重建。
- v2.0（2026-12-16/17）：真实授权（CLI 登录态）+ 官方扫码登录会话与 refreshToken 续期。
- v1.0（2026-12-16）：首版冻结。
