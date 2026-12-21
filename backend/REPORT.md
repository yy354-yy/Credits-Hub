# 阶段 A 交付报告（M0 证据缺口补充 + M1 后端与认证 + M2 调度/队列/幂等/恢复）

日期：2026-12-16｜负责人：额度后端｜契约：`CONTRACT.md` v1（FROZEN，未改动）
范围：仅 `backend/**`、`tests/{unit,contract,integration,fixtures}/**`；未改 docs、frontend、qa、deploy、CONTRACT、PROGRESS、BANLIST、README、scripts、dispatch。

> 2026-12-16 18:20：总控在 17:58–18:06 误覆盖了部分文件（services/seed.py、adapters/mock.py、tests 若干等）；已按原实现全量恢复、删除外来残留，恢复后 `python -m pytest -q` 为 66 passed。

## 1. 结论

- M1 + M2 后端已实现并可冷启动；`python -m pytest -q` 实测 **66 passed**，无 skip、无 xfail。
- 8 平台 / 10 模拟账号 / 5 个可模拟平台；CHECKIN 结果与 CONTRACT §8 逐账号一致（见 §4）。
- 全部业务路径零外网：仅 MockAdapter；LIVE 一律 409 `LIVE_NOT_APPROVED`；真实平台 adapter 一律 `UnsupportedOperation`。
- 未修改冻结契约；OpenAPI 导出 24 条路径，与 CONTRACT §5 端点集合一致（含 `/health/live`、`/health/ready`）。

## 2. 已实现（按派单条目）

1. 骨架/配置：`app/main.py`、`config.py`、`lifespan.py`；`/api/v1`、`/health/live`、`/health/ready`；`HUB_STATIC_DIR` 存在时挂载 `/assets` 与 SPA fallback，`/api/v1/*`、`/health/*` 不回退 HTML；目录不存在不报错（有测试）。
2. DB：`migrations/001_init.sql`（docs/05 基础 + `platforms.manual_only`）、`db/{connection,migrate,repositories}.py`；`foreign_keys=ON`、`journal_mode=WAL`、`busy_timeout=5000`；迁移可重跑并校验 `schema_version`。
3. 认证：单管理员 Argon2id；`init-admin` 交互式 + `--password-stdin`（不落 argv/日志）；会话 token 哈希入库、8h 过期、改密/重置撤销全部会话；CSRF 头 + Origin/Referer；登录 10 次/分钟；Cookie 属性按 `HUB_COOKIE_SECURE`。
4. 凭据：Fernet 密文绑定 account_id/platform_id/format/version；`HUB_KEY_FILE` 缺失时启动失败并提示 `gen-key`（不自动生成）；`gen-key` 生成 0600 文件。
5. 平台/账号/授权/调度 API：CONTRACT §5.2–5.4 全部端点；`seed-demo` 幂等创建 8 平台 + 10 账号 + 10 快照 + 5 个到期桶；账号结果映射见 §4；`approval_ref=null`、`live_enabled=0`。
6. 队列与执行器：`BEGIN IMMEDIATE + UPDATE ... RETURNING` 租约、`fence` 守卫、同账号互斥；`scheduler/executor/reconcile/balances/outbox/retention`；计划扫描 60s、任务扫描 30s、通知扫描 30s（APScheduler 可用时；另含 asyncio 回退）；CHECKIN 每账号每业务日一条 SIMULATION job；重复 POST 返回既有 job；`claim_intents` 按 05；`SENT_UNKNOWN` 只 RECONCILE 不重发；`attempts`/`phases` 落库；全局 pause 只放行 RECONCILE；SIGTERM 停止取新任务并持久化。
7. MockAdapter：`adapters/{base,registry,manifest,mock}.py`；10 账号 CHECKIN/BALANCE 确定性夹具；金额 Decimal → 字符串；`live=false`、`evidence="MOCK_FIXTURE"`；人工平台 adapter 拒绝且零 I/O。
8. 额度/汇总/设置/通知/日志：CONTRACT §5.6–5.9；按业务日与单位分开；`none` 通知不发；webhook 仅 https + 固定域名白名单（`notification/test` 未配置 409）；`audit_log` 记录动作；请求日志只留 trace/方法/路径/状态/耗时，`redaction.py` 有单测。
9. OpenAPI：`backend/openapi.json` 已导出（24 paths）。
10. 测试：`tests/` 66 项，覆盖登录/CSRF/过期、迁移与 seed 幂等、重复签到、ALREADY 无奖励、LIVE 409 且零网络、全部终态、租约/fence/重启恢复、SENT_UNKNOWN 只对账、金额字符串/未知 null、日志脱敏、限频、健康就绪、静态隔离、单实例锁、CLI。
11. 报告：本文件。

## 3. 命令与真实输出摘要

```
$ cd backend && python -m pytest -q
66 passed in 14.25s
```

```
$ python -m app.cli gen-key
已生成密钥文件：.../data/hub.key
$ "password123" | python -m app.cli init-admin --username admin --password-stdin
管理员初始化完成。
$ python -m app.cli seed-demo
{"platforms": 8, "accounts_created": 10, "accounts_existing": 0, "snapshots_created": 10}
$ python -m app.cli seed-demo
{"platforms": 8, "accounts_created": 0, "accounts_existing": 10, "snapshots_created": 0}
```

冷启动（真实 uvicorn 127.0.0.1:8099，另一份全新数据目录）：

```
$ python -m uvicorn app.main:app --host 127.0.0.1 --port 8099
GET /health/live -> 200 {"status":"ok"}
POST /auth/login -> 200 admin
GET /accounts -> 10
POST /jobs/checkin (10 账号) -> 202, queued=10, skipped=0
(等待一个 30s 扫描周期)
GET /summary -> {"executed":9,"success":3,"already":2,"need_human":1,"pending":1,
                 "by_state":{"SUCCESS":3,"ALREADY":2,"NEEDS_HUMAN":1,"DRIFT":1,
                             "INELIGIBLE":1,"INACTIVE":1,"WAIT_WINDOW":1}}
GET /jobs -> SUCCESS=3, ALREADY=2, NEEDS_HUMAN=1, DRIFT=1, INELIGIBLE=1, INACTIVE=1, WAIT_WINDOW=1
GET /balances -> 10 项（workbuddy-2 remaining=null，未用 0 冒充未知）
GET /health/ready -> 200 {"status":"ready","schema_version":1,...,"live_enabled":false}
```

```
$ python -m app.cli export-openapi --out openapi.json
已导出 OpenAPI：.../backend/openapi.json
paths = 24
```

## 4. CONTRACT §8 逐账号结果（实测）

| 账号 | 状态 | reward | 余额快照 |
|---|---|---|---|
| 模拟-MiniMax-1 | SUCCESS | 120 minimax_points | 1240（桶 240，到期 +10d） |
| 模拟-MiniMax-2 | ALREADY | — | 1120 |
| 模拟-WorkBuddy-1 | SUCCESS | 100 workbuddy_credits | 800（桶 100） |
| 模拟-WorkBuddy-2 | NEEDS_HUMAN | — | null / UNKNOWN（刻意演示未知非 0） |
| 模拟-Lobster-1 | SUCCESS | 50 lobster_credits | 450（桶 50） |
| 模拟-Lobster-2 | DRIFT | — | 400 / PARTIAL |
| 模拟-Trae-1 | INELIGIBLE | — | 300 |
| 模拟-Trae-2 | WAIT_WINDOW | — | 320 |
| 模拟-Qoder-1 | ALREADY | — | 260（桶 60） |
| 模拟-Qoder-2 | INACTIVE | — | 240 |

- `AUTH_REQUIRED`：撤销授权后手动签到 → `AUTH_REQUIRED`，无 reward（有测试）。
- 只有 3 笔新奖励流水；ALREADY/NEEDS_HUMAN/DRIFT 等均无 reward。

## 5. 未做 / 未测（明确边界）

- 真实平台 adapter、真实授权、真实 HTTP、OAuth 回调、真实 webhook 发送：按 BANLIST 不做；真实平台 adapter 会 `UnsupportedOperation`。
- Email 通知：设置接受 `mode=email` 并只存脱敏邮箱，但未实现 SMTP 发送，因此 `configured=false`，`notification/test` 返回 409（未伪装成功）。
- Docker/Compose、部署、72h 资源曲线、多 uvicorn worker、Linux 实机：本机无 Docker/无 Linux，未测。
- APScheduler 路径：本机已由总控安装 `APScheduler 3.10.4`（已按此钉版本），`HubScheduler.start()` 实测选择 `apscheduler` 后端（start/stop 正常）；依赖缺失时仍保留等价 asyncio 回退。
- 真实 3 天连续运行、移动端 UI、Playwright：不属于后端阶段。

## 6. 风险与待确认

1. **job.trace_id**：docs/05 的 `jobs` 表没有 trace_id 列，而 CONTRACT §5.5 的 Job 有 `trace_id`。为不改冻结 DDL，当前响应 `trace_id = job.id`（执行日志使用同一值）。若总控要求独立列，请升版 05 并告知，我再加 `trace_id` 列迁移。
2. **平台汇总**：`/summary.platform_totals.remaining` 只累加 `completeness=EXACT` 且非 null 的最新快照；存在 UNKNOWN/PARTIAL 账号时整平台标 `PARTIAL`，不做跨单位求和、不以 0 补未知。
3. **WAIT_WINDOW**：按枚举属于“进行中”，v1 模拟执行后保持该状态且不自动重试（不会跨窗口补跑）；`pending` 会计入它。若希望到窗口后自动再排队，需要新增调度规则（当前契约未定义）。
4. **保留策略**：仅删除终态且 `completed_at` 超过 retention 的 job 及其 attempts/intents/reward/drift/snapshot/bucket；审计日志固定 90 天。
5. **单实例锁**：DB 心跳锁 120s；异常硬退出后最长 120s 才能被新实例接管（避免双执行）。
6. **模拟延迟**：默认 0–800ms（`HUB_MOCK_MAX_DELAY_MS`）；测试置 0。
7. 接口无需变更（除第 1 条 trace_id 列的可选建议外）；未发现 CONTRACT 内部矛盾会阻塞实现。

## 7. 环境说明（重要）

- 本机 Python 3.14.6；代码不使用 3.14 专有语法，目标 3.12。
- 为验证 APScheduler 曾尝试 `pip install APScheduler`（PyPI，非任何平台端点），被本机沙箱拒绝；后由额度总控在环境中安装 3.10.4。业务运行与测试期间外网请求为 0（除本机 127.0.0.1 冷启动验证）。特此披露，不属于平台调用。
- 依赖已钉版本：`backend/requirements.txt`（fastapi 0.165.0、uvicorn 0.55.0、pydantic 2.14.4、argon2-cffi 25.1.0、cryptography 50.0.2、httpx 0.29.0、APScheduler 3.10.4），`requirements-dev.txt`（pytest 9.2.0、pytest-timeout 2.4.0）。
- 运行：`cd backend && python -m pytest -q`（pytest 配置 `testpaths=../tests`）。

## 8. 文件清单（新增）

```
backend/requirements.txt, requirements-dev.txt, pytest.ini, openapi.json, REPORT.md
backend/app/{__init__,main,config,lifespan,cli}.py
backend/app/api/{__init__,deps,serialize,auth,platforms,accounts,jobs,balances,summary,settings,notifications,health}.py
backend/app/adapters/{__init__,base,manifest,mock,registry}.py
backend/app/core/{__init__,clock,errors,ids,redaction,security}.py
backend/app/db/{__init__,connection,migrate,repositories}.py
backend/app/migrations/001_init.sql
backend/app/services/{__init__,credentials,balances,executor,reconcile,scheduler,outbox,retention,seed,instance}.py
tests/{conftest,helpers,__init__}.py
tests/unit/{test_redaction,test_security,test_clock,test_manifest}.py
tests/contract/{test_auth_contract,test_auth_cookie_secure,test_platforms_accounts,test_jobs,test_balances_summary_settings,test_health_openapi}.py
tests/integration/{test_migrations_seed,test_executor(见 test_recovery),test_recovery,test_no_network,test_cli,test_instance_lock,test_static,test_scheduler_scan,test_outbox_retention}.py
```

（注：文件清单中 `test_executor` 未单独建文件，执行器状态机/租约测试位于 `tests/contract/test_jobs.py` 与 `tests/integration/test_recovery.py`。）

## 9. 返工记录 R1-F2（2026-12-16 18:35）

- 问题（qa/REPORT.md F2）：CONTRACT §5.3 冻结回调为 `GET /api/v1/authorization/callback` → 409 `AUTH_MODE_UNSUPPORTED`；实现错误地挂在 `/api/v1/accounts/authorization/callback`，契约路径 404。
- 修复：`api/accounts.py` 新增顶层 `authorization_router`，回调改为 `/authorization/callback`，不要求会话（回调可能先于登录），保持 409 `AUTH_MODE_UNSUPPORTED`；`main.py` 挂载该 router；旧嵌套路径删除（现 404）。
- 测试：修正 `tests/contract/test_health_openapi.py` 的错误路径期望并加断言（契约路径存在、旧路径不存在）；新增 `test_oauth_callback_uses_frozen_path_and_needs_no_session`（无会话 409、旧路径 404）；`test_platforms_accounts.py` 改为调用契约路径。
- 真实输出：`cd backend && python -m pytest -q` → `67 passed in 14.61s`；`python -m app.cli export-openapi --out openapi.json` → 24 paths，包含 `/api/v1/authorization/callback`，不包含旧路径。
- 其他契约偏差：无新增；仍为第 6 节已披露的 trace_id（05 无列）、Email 通知未实现、WAIT_WINDOW 保持进行中、/balances 未知账号 404、summary PARTIAL 口径。

## 10. 返工记录 R3（2026-12-16 21:30）

问题：停用账号提交模拟授权后 `VALIDATE` 因 claim 条件 `a.enabled=1` 永久 QUEUED；过期任务无扫描清理；`VALIDATE/CHECKIN/BALANCE` 去重命中已终结任务时仍返回死任务，当天无法重试。

修复：

1. 过期清理：`repositories.expire_overdue_jobs()` 在 `HubScheduler.task_scan()` 的写事务内（紧跟 `reset_stale_leases`）把 `state IN ('QUEUED','RETRY_WAIT')` 且 `deadline_at<=now` 的任务置为 `EXPIRED`，清 lease，写 `error_code=EXPIRED`、`result_json.outcome=EXPIRED`、`safe_reason=超过执行截止时间`，并落 `EXPIRE` phase（`safe_code=EXPIRED`）。只处理未租约、非 RUNNING 的行，`fence + state + deadline` 守卫；重复扫描幂等（第二次不再产生 phase）。
2. 去重不再返回死任务：`repositories.find_reusable_job()` 只复用「进行中」（QUEUED/RUNNING/RECONCILE/RETRY_WAIT/WAIT_WINDOW）；CHECKIN 额外复用当日 `SUCCESS/ALREADY/INELIGIBLE/INACTIVE`（保持“每账号每业务日一条成功/进行中”的语义）；其余终态先把该行 `dedup_key` 加 `|retired:<job_id>` 后缀释放唯一键（不删历史、不改 schema），再由三个入口新建任务。`/jobs/checkin`、`/jobs/balance`、`/accounts/{id}/validate`（以及授权 token 入口）均走该策略。
3. 停用账号只读校验：`claim_next_job` 改为 `a.archived_at IS NULL AND (a.enabled=1 OR j.operation='VALIDATE')`；执行器闸门对归档仍 CANCELLED，对停用账号仅 `VALIDATE` 放行，`CHECKIN/BALANCE` 保持 `CANCELLED`（并有 GATE phase 证据）。

改动文件：

```
backend/app/db/repositories.py      （去重策略、retire dedup_key、expire_overdue_jobs、claim 条件）
backend/app/services/scheduler.py   （task_scan 接入过期清理）
backend/app/services/executor.py    （VALIDATE 闸门放行、CHECKIN/BALANCE 保留 CANCELLED）
backend/app/api/jobs.py             （CHECKIN/BALANCE 去重改用 find_reusable_job）
backend/app/api/accounts.py         （VALIDATE 去重改用 find_reusable_job）
tests/integration/test_expiry_and_validation.py（新增 6 个用例）
backend/REPORT.md                   （本小节）
```

测试真实输出：

```
$ cd backend && python -m pytest -q
73 passed in 23.00s
```

新增 6 个用例覆盖：停用账号 VALIDATE 可执行；停用账号 CHECKIN 不被领取；停用账号 CHECKIN 闸门仍 CANCELLED；task_scan 把 QUEUED/RETRY_WAIT 过期任务转 EXPIRED 且幂等、不碰带租约 RUNNING；VALIDATE 命中 EXPIRED 后新建任务并在启用后 SUCCESS；CHECKIN 命中 FAILED 新建任务、命中 SUCCESS 仍返回同一 job。`export-openapi` 重新导出与仓库内 `openapi.json` SHA256 完全一致（24 paths），端点/字段/枚举/状态码未变。

真实 uvicorn 验证（临时 DB + `127.0.0.1:8123 --workers 1`，`HUB_SCHEDULER_ENABLED=true`，仅本机回环）：

```
$ HUB_DB_PATH=<temp>/hub.db HUB_KEY_FILE=<temp>/hub.key python -m app.cli gen-key / init-admin / seed-demo
$ python -m uvicorn app.main:app --host 127.0.0.1 --port 8123 --workers 1

PATH1 新建账号 enabled=false → POST authorization/token
      → VALIDATE job job-eb22e763… 等待扫描后 state=SUCCESS，账号仍 enabled=false、auth_status=VALID
PATH2 新建账号 enabled=false → POST token（job-7df278da…）
      → 直接把该 job deadline_at 置为过去以模拟超时（未等真实 120s）
      → 扫描后 state=EXPIRED、error_code=EXPIRED、phases=EXPIRE、safe_reason=超过执行截止时间
      → POST /accounts/{id}/validate 返回新 job-357adbfb…（≠旧 id）→ PATCH enabled=true → SUCCESS
      → 同账号 POST /jobs/checkin 返回 skipped=[{"code":"ACCOUNT_DISABLED"}]（停用写任务仍不执行）
```

风险 / 未测：

1. 为绕开 `dedup_key UNIQUE`，重试时把历史终态行的 dedup_key 追加 `|retired:<job_id>`；新行仍使用契约键 `account|date|operation|SIMULATION`，无迁移、无唯一约束变更。若验收要求“历史行键永不变化”，需改为 schema 级部分唯一索引，请先确认再动。
2. 过期扫描按“写事务 + 非 RUNNING + 未租约 + fence/state/deadline”保证并发与租约安全；“只扫本实例可处理的行”在单实例锁模型下即全库可领取行，未引入 per-account 实例归属（当前架构无此概念）。
3. 仍不清理 `RECONCILE`（由对账器负责）与 `WAIT_WINDOW`（第 6 节已披露的既有行为）。
4. CHECKIN 命中 `INELIGIBLE/INACTIVE` 仍复用当日任务（非可重试业务结果，避免同日重复建任务）；若总控要求这两个状态也允许重试，需再确认。
5. 多实例并发扫描、真实 120s 超时等待、3 天连续运行未测；本次用临时库直接回拨 deadline 模拟超时。

## M10-B：WorkBuddy 真实授权（CodeBuddy CLI 登录态）

2026-12-16，依据 CONTRACT §11。写边界仍为 `backend/**`、`tests/**`、`tools/**`。

改动文件：

```
backend/app/services/cli_auth.py            新增：CLI auth 文件解析（路径/JWT/exp/脱敏），token 不外泄
backend/app/config.py                       新增 HUB_CLI_AUTH_PATH
backend/app/services/credentials.py         CLI_AUTH 加密入库/加载、外部账号元数据、status 增补
backend/app/api/accounts.py                 POST /authorization/cli + 错误映射（MISSING/INVALID/REJECTED）
backend/app/adapters/workbuddy_real.py      真实 status/claim、请求头、5xx 有限重试、主机白名单
backend/app/services/executor.py            CLI 只读探测、LIVE 签到双开关、幂等意图、429 回查
backend/app/api/jobs.py                     LIVE 仅 WorkBuddy 且双开关同时开启
tools/cli_auth_check.py                     新增：本地/在线只读排障（不打印 token）
tools/README.md                             两种模式说明
tests/unit/test_cli_auth.py                 新增
tests/unit/test_workbuddy_real.py           重写为真实契约 fixture + MockTransport
tests/contract/test_cli_authorization.py    新增
tests/integration/test_live_checkin.py      新增
tests/contract/test_session_authorization.py、test_health_openapi.py  字段/路由增补
backend/REPORT.md                           本小节
```

测试真实输出：

```
$ cd backend && python -m pytest -q
118 passed in 27.30s
```

真实只读验证（临时库 + `127.0.0.1:8143`，`HUB_SCHEDULER_ENABLED=true`；
**未触发任何写操作**，未调用 daily-checkin）：

```
account=acct-7a38…（新建 workbuddy_cn 账号，auth_status=UNCONFIGURED）
POST /authorization/cli -> 202 {"validate_job_id": "job-…"}
GET /authorization/status -> 200
  {"mode":"CLI_AUTH","external_account":{"masked_uid":"***a9b2","nickname":"tesão"},
   "expires_at":"2027-01-13T14:39:43Z","auth_status":"REVIEW","last_probe_result":null}
VALIDATE job -> SUCCESS, mode=LIVE, evidence=LIVE_PROBE, live=true
phases: GATE/GATE_OK, PROBE/http_status=200/safe_code=SUCCESS
status 复查 -> auth_status=VALID, last_probe_result={"outcome":"SUCCESS","http_status":200}
```

说明：端点按 §11.2 先做一次只读 status 探测，随后排队的 VALIDATE 任务再做一次，
因此本机真实只读请求共 2 次（均为 `checkin-activity-status`）。CLI 文件解析结果：
token 长度 1727、uid 脱敏 `***a9b2`、domain `www.codebuddy.cn`。

风险 / 未测：

1. 双开关目前只能直接改库启用：`PATCH account.live_enabled=true` 仍按 v1 冻结行为返回 409。
   是否开放 API/UI 开关由总控决定；默认账号与平台开关均为关闭。
2. 真实签到成功路径未实测（按要求只跑只读）。`total_credits` 只写审计注解，不写余额/快照。
3. 429+10001 只回查一次；回查仍处理中则 RETRY_WAIT。5xx/超时按 RETRY_WAIT 有界重试
   （同一 job 最多 3 次 attempts），依赖平台 10001 幂等，不做跨进程 RECONCILE。
4. JWT 过期时间优先 `auth.expiresAt`（毫秒自动归一化），缺失才用 JWT `exp`；
   过期不会本地拒绝，真被拒时由上游 401 映射为 AUTH_REQUIRED。
5. `HUB_CLI_AUTH_PATH` 为空时使用 OS 默认路径，服务进程需具备该文件读取权限
   （Windows 同一用户）；文件只在授权端点读取一次并加密快照，运行期不再读原文件。
6. 其他平台、真实写并发、多实例/重启恢复未测。



## M13：WorkBuddy 真实余额口径 + 禁止模拟余额落到真实账号

2026-12-17，依据业主反馈（应为 2200，却显示 209）与总控定位。写边界：`backend/**`、`tests/**`、`tools/**`、`backend/REPORT.md`；
未改 `frontend/`、`qa/`、`docs/`、根文档、`CONTRACT.md`、`dispatch/`，未写 `data/hub.db`，未重启 8080。

### 1. 结论

- **找到真实余额接口**：`POST https://copilot.tencent.com/billing/meter/get-user-resource-summary`（空 JSON body）。
  这是 WorkBuddy 桌面端自身计算余额时调用的接口；真实可消费余额字段是 `data.TotalCredits`，
  本次实测返回 **2200**，与业主口径一致；`data.Packages[].CycleRemainCapacity` 之和同样为 2200。
- 已知的 `checkin-activity-status.total_credits` 是累计签到积分（本次为 200），**不是**余额，代码与工具都不再把它当余额。
- 真实凭据账号（`CLI_AUTH` / `SESSION_JSON`）的 BALANCE 任务，无论请求 `mode` 是 `SIMULATION` 还是 `LIVE`，
  都只走真实路径，**不会**调用 MockAdapter，也**不会**写入 `MOCK_FIXTURE` 快照；因此 209 这类模拟数字不可能再落到真实账号。
- 真实余额路径仍受账号 `live_enabled` + 平台 `live_enabled` 双开关约束；未开启时终态 `NEEDS_HUMAN`
  （`LIVE_NOT_APPROVED`），不写任何快照，历史快照不受影响。

### 2. 真实只读探测记录（2026-12-17，脱敏）

```
POST /v2/billing/meter/checkin-activity-status  -> 200 (对照：累计签到，不是余额)
  code=0, active=true, today_checked_in=false, daily_credit=100, total_credits=200

POST /billing/meter/get-user-resource-summary   -> 200 (真实余额)
  code=0, data.TotalCredits="2200"
  data.Packages[]:
    - CycleRemainCapacity=200,  CycleTotalCapacity=200
    - CycleRemainCapacity=500,  CycleTotalCapacity=500
    - CycleRemainCapacity=1500, CycleTotalCapacity=1500
  data.SubscriptionPackageName="体验版", IsPaidUser=false

POST /v2/billing/meter/get-user-resource-summary -> 404 Route Not Found (仅用于确认路径)
```

- 未打印 token、uid 原文（探针只显示掩码 uid `***a9b2`），未调用 daily-checkin 或任何写接口。
- 复现：`python tools/workbuddy_balance_probe.py`；实测输出 `remaining=2200 workbuddy_credits`，`completeness=EXACT`。

### 3. 改动文件

```
backend/app/adapters/workbuddy_real.py   新增余额端点/响应解析/30s 超时/服务端 Date 作为 observed_at；
                                         真实 balance() 替换原 UnsupportedOperation
backend/app/services/executor.py         真实凭据 BALANCE 强制走真实路径；LIVE 快照 source=LIVE、
                                         evidence=LIVE；失败映射 AUTH_REQUIRED/NEEDS_HUMAN/DRIFT/RETRY_WAIT；
                                         不写 MOCK_FIXTURE；mock 账号路径保持原样
backend/app/api/jobs.py                  BALANCE 的 LIVE 请求改走双开关校验（不再一律 409），
                                         SIMULATION 仍可提交但真实账号内部走真实路径；
                                         真实账号不把旧 MOCK_FIXTURE 当作缓存命中
backend/app/services/balances.py         真实账号的 /balances 视图忽略 MOCK_FIXTURE 快照（只展示 LIVE）
backend/app/services/credentials.py      新增 has_real_credential()（CLI_AUTH/SESSION_JSON）
backend/app/db/repositories.py           latest_snapshot() 支持 exclude_source
tests/unit/test_workbuddy_balance.py     新增：真实响应解析、MockTransport、401/403/429/5xx、drift、host 白名单、token 不泄漏
tests/integration/test_real_balance.py   新增：CLI_AUTH/SESSION_JSON + SIMULATION 不产生 mock 快照；
                                         双开关关闭时 NEEDS_HUMAN 且零快照；LIVE 审批；401 过期；
                                         mock 账号仍走 mock；历史 209 快照不展示、不缓存
tools/workbuddy_balance_probe.py         新增：真实余额只读探测（不打印 token/uid）
tools/README.md                          新增 M13 说明
```

### 4. 测试真实输出

```
$ cd backend && python -m pytest -q
135 passed in 37.41s
```

（新增用例数 >= 15；原有用例全部保留。运行环境为临时库，`HUB_TEST_TMP` 指向临时目录。）

### 5. 真实账号当前能否查到正确余额

- 能，前提是真实余额路径的**双开关同时开启**，并且账号凭据仍为 `VALID`。
- 只读副本中该真实账号为 `live_enabled=0`、平台 `workbuddy_cn.live_enabled=0`；
  若总控不改库开启开关，BALANCE 任务会以 `NEEDS_HUMAN / LIVE_NOT_APPROVED` 结束，前端仍显示「—」，
  这是有意的安全门，而不是接口不可用。开启双开关后即可读取到 2200。
- 若平台侧未来变更 `TotalCredits` 或收窄权限，任务会分别落到 `DRIFT`、`NEEDS_HUMAN` 或 `AUTH_REQUIRED`，
  不会用 0、209 或其它猜测值填充。

### 6. 遗留风险

1. 双开关默认关闭；是否在运行库开启由总控/业主决定，本次未写库。
2. 企业账号走的是另一条 `get-enterprise-user-usage`（`X-Enterprise-Id`），当前账号非企业账号，未实现该分支。
3. 读取失败沿用任务 attempts 上限（429/5xx 有界重试），不做跨进程 RECONCILE。
4. `observed_at` 优先取上游 HTTP `Date`，缺失时回退本机时间；若上游缓存返回旧余额，快照时间为响应时间而非数据生成时间。
5. 未做真实写操作；真实余额接口只读，未触发 daily-checkin。真实签到路径保持 M10-B 行为。

## M14：多账号并行签到（可配置并发）

2026-12-17，接 M13。写边界：`backend/**`、`tests/**`、`backend/REPORT.md`。未改前端、qa、docs、根文档、CONTRACT；
未写 `data/hub.db`，未重启 8080。

### 1. 结论

- 新增 `HUB_EXECUTOR_CONCURRENCY`（默认 **1**，范围 **1–32**，非法值回落 1 并记录一次 `hub.config` 警告）。
  默认 1 与改造前完全一致；业主环境建议 4–8。
- `task_scan` 改为：扫描线程只做心跳/过期回收/对账，然后原子领取一批任务（每轮上限 `max(5, concurrency)`，
  保留原 5 个的下限；并发更大时一轮可喂满线程池），提交给 `max_workers=concurrency` 的线程池，
  并等待本批结束再返回（与旧扫描语义一致，调用方不会在任务完成前误判）。
  不同账号可真正并行，同账号仍由 `claim_next_job` 的 `NOT EXISTS (... RUNNING)` 互斥。
- `max_instances=1` 保留，扫描本身不重叠；一轮结束后下一轮扫描再领取下一批。
- 停机：`stopping` 置位后不再领取新任务；`shutdown()` 等待在跑任务，默认 30s，超时记录 `hub.scheduler` 警告。
- SQLite：`connect()` 与 `BEGIN IMMEDIATE` 增加有界退避重试（4 次，50/100/200ms，叠加 busy_timeout=5s）；
  执行器遇到 `database is locked` 时**不把任务标 FAILED**，保留 RUNNING 租约，交给 stale-lease 回收。
- 同平台最小启动间隔：`HUB_PLATFORM_MIN_INTERVAL_MS`（默认 **0**，范围 0–60000）。默认不限速；
  只要 429 仍走既有 `RETRY_WAIT`/`RETRY_EXHAUSTED`，写操作不重发。

### 2. 配置

```
HUB_EXECUTOR_CONCURRENCY        默认 1，合法 1–32；0/33/非数字回落 1 并警告
HUB_PLATFORM_MIN_INTERVAL_MS    默认 0，合法 0–60000；非法回落 0 并警告
```

仍为单实例、单调度器；未引入跨进程 worker。

### 3. 改动文件

```
backend/app/config.py                     新增上述两个配置与范围校验/警告
backend/app/db/connection.py              连接与 BEGIN IMMEDIATE 的 database is locked 有界重试
backend/app/services/executor.py          拆分 claim_one/process_one；线程安全平台节流；
                                          锁竞争不误标 FAILED
backend/app/services/scheduler.py         有界 ThreadPoolExecutor、每轮领取上限、wait_idle/shutdown、
                                          stopping 后停止领取
tests/integration/test_parallel_execution.py  新增 9 个用例（并发/互斥/上限/暂停/停机/节流/配置）
backend/REPORT.md                          本节
```

### 4. 并发压测真实输出

测试环境：临时库、8 个模拟账号、8 个 BALANCE 任务、`HUB_EXECUTOR_CONCURRENCY=8`、
桩适配器每次 sleep 0.4s。真实运行结果：

```
{'accounts': 8, 'jobs': 8, 'concurrency': 8, 'adapter_sleep_s': 0.4,
 'elapsed_s': 0.645, 'max_active': 8, 'adapter_calls': 8, 'unique_accounts': 8,
 'states': {'SUCCESS': 8}, 'snapshots_per_job': [1, 1, 1, 1, 1, 1, 1, 1]}
```

解读：8 个账号同时进入适配器（`max_active=8`），8 个任务各执行一次（无重复），
每个任务恰好 1 条余额快照，终态全部 SUCCESS；总耗时 0.645s，若串行约 3.2s。
测试同时断言无 `database is locked` 日志、无 FAILED。

补充验证：`concurrency=2` 时 `max_active=2`；同账号两个任务第一轮只执行一个，另一个保持 QUEUED，
第一轮结束后才执行；暂停时 CHECKIN 保持 QUEUED，只有 RECONCILE 状态任务被对账处理；
`stop()` 后已领取的 5 个任务跑完，第 6 个保持 QUEUED。

### 5. 测试结果

```
$ cd backend && python -m pytest -q
144 passed in 43.88s
```

（M13 结束时 135 passed，本次新增 9 个用例，全部通过。）

### 6. 风险与未测项

1. **平台风控无法由本系统保证**。业主已明确接受风险；本系统只做可配置的最小间隔和 429 退避，
   不绕过、不伪造、不重发写操作。真实多账号同时登录/签到是否触发平台风控，只有平台侧能决定。
2. 本轮所有并发测试使用模拟账号/桩适配器；**未做真实 N 账号并发写签到**，也遵守不触发真实写操作的要求。
   CLI_AUTH 凭据按账号分别加密存储，凭据层支持并行，但真实并发签到路径未实测。
3. 平台节流发生在任务领取之后、适配器调用之前；同平台间隔设得过大时，线程会持有租约等待
   （默认 0，不产生该等待）。
4. 停机超时（默认 30s）后，尚未开始的排队任务会被取消，其 job 保持 RUNNING，需等 120s 租约过期后
   由下一轮扫描回收；已在执行的任务不会被强杀。
5. SQLite 重试是有界的；若持续锁超过重试窗口，任务保持 RUNNING 交给租约回收，不会误标 FAILED，
   但该轮吞吐会下降。
6. 运行中的 8080 实例未重启，因此新配置要下次启动才生效；默认并发 1 保证旧行为不变。

## M13-b：真实余额口径收口（Packages/到期时间、禁止生产合成）

2026-12-17，接 M13 与总控返工要求。写边界：`backend/**`、`tests/**`、`tools/**`、`backend/REPORT.md`；
未改前端、qa、docs、根文档、CONTRACT，未写 `data/hub.db`，未重启 8080。

### 1. 结论

- 真实余额只认 `get-user-resource-summary` 的 `data.TotalCredits`；缺失即 `DRIFT`，绝不从
  `Packages` 反推、更不填 0/209。
- 新增只读 `POST /v2/billing/meter/get-user-resource` 补充每个积分包的到期时间：当摘要里的
  `CycleRemainCapacity` 被资源行拆分（例如 300 拆成 100+100+100）时，按资源行生成逐包 bucket；
  否则保持单 bucket。
- `mock.fallback_fixture` 已删除。没有显式模拟夹具的账号（包括真实凭据账号）一律
  `NEEDS_HUMAN`，生产路径不再生成任何模拟余额。
- 真实凭据账号的 BALANCE 永远不会写 `source=MOCK_FIXTURE`；历史 209 快照仅保留、不再展示/缓存。

### 2. 真实只读探测（2026-12-17，脱敏）

```
POST /billing/meter/get-user-resource-summary  -> 200
  data.TotalCredits = "2300"
  Packages: 007=300, 008=500, 030=1500

POST /v2/billing/meter/get-user-resource        -> 200
  007 拆为 3 行 x100，到期 2027-01-15 15:40:24 / 2027-01-16 16:19:27 / 2027-01-17 01:41:15
  008=500，到期 2026-12-31 23:59:59
  030=1500，到期 2027-01-15 15:26:31
```

时间按 Asia/Shanghai 墙上时间解析为 UTC 时间戳；未打印 token/uid 原文。

### 3. 改动文件

```
backend/app/adapters/workbuddy_real.py   Packages/资源行解析、逐包到期时间、缺失 TotalCredits -> DRIFT
backend/app/adapters/mock.py             删除 fallback_fixture；无显式夹具直接拒绝
backend/app/services/executor.py         UnsupportedOperation -> NEEDS_HUMAN / CONTRACT_NOT_VERIFIED
tests/unit/test_workbuddy_balance.py     2300/5 buckets/拆分/到期/DRIFT/资源失败降级/token 不泄漏
tests/integration/test_real_balance.py   显式模拟账号才走 mock；无夹具账号 NEEDS_HUMAN 且零快照
tests/contract/test_jobs.py              新账号余额任务期望 NEEDS_HUMAN
backend/REPORT.md                        本节
```

M13-b 定向测试 18 passed；与 M15 合并后全量 157 passed。

## M15：CLI refreshToken 持久化、自动续期与 12153 失效处理

2026-12-17，接 M14/M13-b。写边界：`backend/**`、`tests/**`、`tools/**`、`backend/REPORT.md`；
未改前端、qa、docs、根文档、CONTRACT，未写运行库 `data/hub.db`，未重启 8080。

### 1. 结论

- CLI 凭据解密后保留 `refresh_token`、`refresh_expires_at`、`token_expires_in`；
  这些字段只存在于 Fernet 密文和内存中，日志、审计、API 响应、通知都不含 token 原文。
- `keepalive` 每 30 分钟检查一次：仅当 accessToken 进入到期前 24h 窗口且存在 refreshToken 时，
  调用 `POST https://copilot.tencent.com/v2/plugin/auth/token/refresh`，**无 body**，refreshToken 放在
  `X-Refresh-Token`，并带 `X-Auth-Refresh-Source: workbuddy` 与现有 Bearer。成功后写回 access/refresh
  token、`credentials.version += 1`、审计 `auth.refresh`（不含 token）。
- `401/403/12153`：账号置 `EXPIRED`，保留凭据供人工重登，并投递“需重新登录”outbox；
  网络错误/5xx/429 只延后到下一轮，绝不把账号误标失效。
- 缺少 refreshToken 且 accessToken 尚未过期时，只提醒、保持现状；accessToken 已过期才置 `EXPIRED`。
- 12153 在状态、签到、余额、续期四条路径都映射为 `AUTH_REQUIRED`；写操作不重试。
- 区域：`codebuddy.cn` / `copilot.tencent.com` / 未知域名按 CN 处理；`workbuddy.ai` 识别为
  Global，但按 docs/01.md E04 明确“unsupported”，继续拒绝调用，不启用未验证端点。

### 2. 配置与运行方式

- APScheduler 与无 APScheduler 的回退循环都注册 `auth_scan`，间隔 1800s，`max_instances=1`。
- 本次**没有执行任何真实 refresh**（refresh 会轮换 token）；真实端点/字段仍需总控执行一次
  `tools/refresh_probe.py --apply` 验证。
- 手工探测脚本默认只打印计划；`--apply` 才会调用，并把新 token 原子写回 CLI 文件；
  带 `--account-id` 时同时加密写回 Hub 凭据（version+1）。不带 `--account-id` 时 Hub 库不更新，
  脚本会明确提示。

### 3. 改动文件

```
backend/app/services/cli_auth.py          解析并保留 refreshToken/refreshExpiresAt/expiresIn
backend/app/services/credentials.py       加密载荷扩展；save_cli_tokens() 轮换写回、version+1、审计
backend/app/services/keepalive.py         新增：30 分钟扫描、24h 窗口、成功/失败/失效分支
backend/app/services/scheduler.py         auth_scan 接入 APScheduler 与回退循环
backend/app/adapters/workbuddy_real.py    refresh()、12153 映射、region_for_domain/resolve_host
tests/unit/test_cli_auth.py               refresh 字段解析与脱敏
tests/unit/test_workbuddy_balance.py      12153 四路径、区域判定、Global 禁用
tests/integration/test_cli_refresh.py     续期成功/窗口跳过/网络失败/401/12153/无 refreshToken/限频
tools/refresh_probe.py                    手动轮换探测与安全回写
backend/REPORT.md                         本节
```

### 4. 测试真实输出

```
$ cd backend && python -m pytest -q
157 passed in 44.22s
```

全部使用 `httpx.MockTransport`，未发出真实网络请求；token 不落明文断言覆盖日志、审计和密文。

### 5. 真实 CLI 文件只读检查（2026-12-17，脱敏）

```
uid=***a9b2, domain=www.codebuddy.cn
expires_at=2027-01-13T...Z, refresh_expires_at=2027-01-15T15:22:47Z
has_refresh_token=true, within_24h=false
```

即当前 accessToken 尚未进入续期窗口，自动续期不会在本次交付时触发。

### 6. 风险与未验证项

1. 真实 refresh 端点与返回结构尚未用真实请求确认；在总控执行 `--apply` 前，自动续期只在 mock
   测试中验证。请求形态已按 CONTRACT §12 对齐为 header + 无 body；若上游字段仍不符，最坏是续期失败并延后，不会丢凭据。
2. 若上游对缺失/错误 header 返回 401 而非 400，可能被误判为 refreshToken 失效；首次真实探测需核对状态码。
3. Global 区域按 docs/01.md E04 继续保持禁用；本次只做识别，不启用 `workbuddy.ai` 端点。
4. 8080 运行实例未重启，因此新的 `auth_scan` 与 12153 映射要下次启动才生效。

## M16（第 1 部分）：服务端扫码登录会话

2026-12-17，接 M15。写边界不变；未改前端、qa、docs、根文档、CONTRACT，未写运行库 `data/hub.db`，
未重启 8080。

### 1. 结论

- 新增 CONTRACT §12.1 四个端点：
  - `POST /api/v1/auth/sessions`：服务端按 `region` 选择 CN/Global auth base，请求上游 `auth/state`，
    只把 `authUrl`、会话 id 和 1500ms 轮询间隔返回浏览器；
  - `GET /api/v1/auth/sessions/{id}`：服务端轮询 `auth/token`，拿到后再调 `login/account`，
    在服务端完成建号/绑号、token 加密入库；
  - `DELETE /api/v1/auth/sessions/{id}`：取消 PENDING 会话，不产生账号；
  - `POST /api/v1/accounts/{id}/login`：把新会话绑定到指定账号，用于“重新登录/替换失效凭据”。
- 另补 `POST /api/v1/accounts/{id}/token/refresh`：手动续期，成功 `200 {refreshed:true,expires_at}`，
  缺失或失效 refreshToken 返回 `409 AUTH_REQUIRED`；响应与日志均不含 token。
- 自动续期失败时：401/403/12153 → `EXPIRED` + 提醒；网络/5xx/429 保持 `VALID`，按账号
  30m/60m/120m…（上限 6h）指数退避，成功后清除退避状态。
- 会话状态 `PENDING|AUTHORIZED|EXPIRED|FAILED|CANCELED`；同时最多一个 PENDING，新会话把旧 PENDING
  置为 `CANCELED`。会话 15 分钟过期。
- 不在数据库中保存 access/refresh token 明文；浏览器只拿到会话信息，`account` 仅含 id/label/masked_uid。
- `region=GLOBAL` 的登录/续期使用 `https://www.workbuddy.ai`；CN 使用 `https://copilot.tencent.com`。
- 账号状态使用 CONTRACT §4 冻结枚举 `VALID`（来文写的 `ACTIVE` 不在冻结枚举内，故不新增该状态）；
  失效仍为 `EXPIRED`。
- 余额路径保持 CN 现状不变，未切换到 Global billing。
- 已按业主批准的参考实现移植协议细节：auth/state 的 `authUrl|auth_url|AuthURL`、`state|State`
  回退与 `/login?state=...` 兜底；login/account 的 `uid|UID`、`enterpriseId|EnterpriseID`、
  `nickname|Nickname` 回退及 JWT uid 兜底；refresh 使用 CLI UA、`X-Refresh-Token`、
  `X-Auth-Refresh-Source: workbuddy`、可选 `X-Enterprise-Id` 和空 JSON body `{}`（不带 Authorization）；
  `12153` 与 `Offline user session not found` 均判定会话失效。每处移植函数 docstring 已标注来源文件与函数名。
- 刷新窗口按 CONTRACT §12 保持“到期前 24h”；参考源码使用 5 天，这是本轮唯一有意保留的合同差异。

### 2. 调度与数据库

- `002_auth_sessions.sql` 新增 `auth_sessions` 表，schema_version 升至 2；
  `/health/ready` 与迁移契约测试同步接受 v2。
- APScheduler 每 2 秒执行 `session_scan`，无 APScheduler 时回退循环同样每 2 秒轮询；
  另外 GET 请求本身也会推进一步，避免只依赖调度器。

### 3. 改动文件

```
backend/app/services/login_sessions.py    新增：上游 state/token/account、绑定/建号、加密入库
backend/app/api/auth.py                   POST/GET/DELETE /auth/sessions
backend/app/api/accounts.py               /accounts/{id}/login、/accounts/{id}/token/refresh
backend/app/services/keepalive.py         refresh_account() 手动续期并写回
backend/app/services/scheduler.py         session_scan 5s（APScheduler + 回退循环）
backend/app/migrations/002_auth_sessions.sql
backend/app/db/migrate.py                 _LATEST_VERSION=2
backend/app/api/health.py                 ready 接受 schema v2
tests/integration/test_login_sessions.py  9 项
tests/integration/test_cli_refresh.py     refresh 轮换、Global 端点、指数退避、Offline 标记
tests/contract/test_health_openapi.py     新路径与 schema v2
tests/integration/test_migrations_seed.py schema v2
backend/REPORT.md                         本节
```

### 4. 测试真实输出

```
$ cd backend && python -m pytest -q
171 passed in 51.21s
```

全部使用 `httpx.MockTransport`，本节测试未发出真实网络请求；业主已在 2026-12-17
实测真实登录/续期通过（旧号重登、新号扫码、2300/2000 余额、refresh 200）。

### 5. 未验证项

1. 8080 运行实例未重启，2 秒轮询与手动 refresh 端点要下次启动才生效。
2. 新增扫码账号默认 `enabled=0`、`live_enabled=1`；是否自动启用仍需业主决定。

## M17 真实账号路径

- 执行器在闸门前读取凭据格式；`CLI_AUTH` / `SESSION_JSON` 账号统一标记为真实账号。
- 任何 operation（BALANCE/CHECKIN/VALIDATE，RECONCILE 在 reconcile 服务）都不再进入
  `MockAdapter`；CHECKIN 即使请求 `mode=SIMULATION` 也走真实适配器。
- 双开关（账号 `live_enabled` + 平台 `live_enabled`）未同时开启时，统一
  `NEEDS_HUMAN / LIVE_NOT_APPROVED`，`safe_reason` 为
  「真实执行未开启：请在账号/平台设置中开启」，`evidence=LIVE`，不含 mock/模拟/夹具。
- 扫码新建账号默认 `live_enabled=1`；重登已有账号不修改该开关。浏览器登录快照
  `authorization/session` 建的真实凭据也默认 `live_enabled=1`，避免只读 VALIDATE 被误挡。
- 真实账号失败 evidence 使用 `LIVE`，不再回落 `MOCK_FIXTURE`；模拟账号无夹具文案改为
  「该账号暂无可执行数据；请配置真实凭据或联系管理员」。
- 回归测试：`tests/integration/test_m17_real_accounts.py` 覆盖真实 CLI/SESSION 账号
  SIMULATION 签到不进 mock、双开关关闭文案、真实执行成功路径。

最终测试：`171 passed` → M17 后 **174 passed in 50.44s**。

## M18 删除全部模拟执行（只保留真实接口）

### 1. 删除清单

```
backend/app/adapters/mock.py                 删除（MockAdapter、MOCK_FIXTURE、fallback_fixture）
backend/app/services/seed.py                 删除（8 平台/10 模拟账号/演示快照）
backend/app/adapters/registry.py             只保留 ManualOnlyAdapter；未接入平台抛 UnsupportedOperation
backend/app/adapters/manifest.py             8 平台结构保留；仅 workbuddy_cn 有四项能力，其余
                                             capability=[]、live_enabled=0、evidence=UNVERIFIED
backend/app/services/credentials.py          删除 MOCK_FORMAT / store_mock_token
backend/app/config.py                        删除 mock_max_delay_ms（含 HUB_MOCK_MAX_DELAY_MS）
backend/app/cli.py                           删除 seed-demo；保留 init-admin/gen-key/migrate/
                                             set-password/export-openapi
backend/app/api/accounts.py                  删除 authorization/start 与 authorization/token
backend/app/api/serialize.py                 mode_support 只剩 {"live": true}
backend/app/services/executor.py             删除 mock 延迟/证据/适配器分支；只走真实执行
backend/app/services/reconcile.py            只按真实 claim_intent 对账；SENT_UNKNOWN 转人工
backend/app/api/jobs.py                      仅接受显式 mode=LIVE
backend/app/migrations/003_live_only_platforms.sql  保留 8 平台行，清空非真实平台能力并关开关
backend/app/db/migrate.py                    LATEST_VERSION=3
backend/app/api/health.py                    /health/ready 使用 LATEST_VERSION=3
tests/integration/test_parallel_execution.py 删除（依赖 mock registry 注入）
```

### 2. 关键契约

- `POST /api/v1/jobs/checkin`、`POST /api/v1/jobs/balance`：缺失 `mode` 和
  `mode=SIMULATION` 均返回 **422 `VALIDATION_ERROR`**，文案精确为
  `模拟执行已移除，只支持真实执行`；必须显式传 `mode=LIVE`。
- 无有效凭据：`NEEDS_HUMAN`，`error_code=AUTH_REQUIRED`，原因精确
  `该账号未授权，请先登录`。
- 平台无真实适配器：`NEEDS_HUMAN`，原因精确 `该平台尚未接入真实接口`。
- 所有执行结果 `evidence=LIVE`、`live=true`，不再返回 `MOCK_FIXTURE` / 模拟模式。
- 历史 `MOCK_FIXTURE` 快照不删除，但余额、历史、账号视图只读取 `source='LIVE'`，
  绝不会把旧模拟快照当作当前余额。

### 3. 验证

```
# 残留字面量（app 内为空）
$ grep -rn "MOCK_FIXTURE\|SIMULATION\|seed-demo\|mock_max_delay" backend/app
(no output)

# 全量测试
$ cd backend && python -m pytest -q
163 passed in 28.74s
```

运行库副本（只读复制 `data/hub.db` 到 `%TEMP%`，不触碰生产库）验证迁移与降级：

```
schema=3
minimax_cn capability_json=[]  live_enabled=0
BALANCE job -> NEEDS_HUMAN
safe_reason=该平台尚未接入真实接口  evidence=LIVE  live=true
```

临时实例（独立 `HUB_DB_PATH` / `HUB_KEY_FILE`，端口 8123，非生产 8080）：

```
GET /health/ready -> 200
{"status":"ready","schema_version":3,"queue_heartbeat_at":"...","live_enabled":false}

GET /api/v1/accounts -> 401 AUTH_REQUIRED（未登录）
登录 admin 后 GET /api/v1/accounts -> 200 {"items":[]}（临时空库）
```

## M19 任务入队即执行

### 1. 机制

- `services/scheduler.py` 新增进程内唤醒：`wake_executor()` → 当前 `HubScheduler.kick()` →
  专用 `hub-wake` 线程立即执行 `task_scan(block=False)`。
- `POST /jobs/checkin`、`POST /jobs/balance` 在事务提交后调用 `wake_executor()`；
  `POST /accounts/{id}/validate`（含浏览器会话/CLI 授权产生的 VALIDATE）同样唤醒。
- `schedule_scan()` 创建到期签到任务后调用 `kick()`，调度到期任务不再等下一轮。
- 30s `task_scan` 保留为兜底（崩溃恢复、漏唤醒）；没有删除任何扫描。
- 唤醒后仍走原有 `executor.claim_one()` 路径，租约、同账号 `NOT EXISTS RUNNING` 互斥、
  fence、`claim_intents`、单实例锁均未改动；执行轮在独立线程池中，不阻塞 API 事件循环。

### 2. 改动文件

```
backend/app/services/scheduler.py   新增 _ACTIVE/wake_executor/kick/_wake_loop；
                                    schedule_scan 创建任务后 kick；30s task_scan 保留
backend/app/api/jobs.py             checkin/balance 提交后 wake_executor
backend/app/api/accounts.py         validate 及授权后的 VALIDATE 唤醒执行器
tests/integration/test_immediate_dispatch.py  4 项：checkin/validate 唤醒 <1s、
                                    无唤醒时 task_scan 兜底、三个手动入口都调用唤醒
backend/REPORT.md                   本节
```

### 3. 验证

```text
$ cd backend && python -m pytest -q
167 passed in 28.21s
```

新增单元级延迟证据：

```text
202->RUNNING wake_dispatch_seconds=0.0323
```

即入队后约 **32ms** 进入 RUNNING，远低于 1s；HTTP 实际耗时另计。未修改 API 形状，
`backend/openapi.json` 无需变更。未写 `data/hub.db`，未重启 8080。

## M21a 真实登录 + 签到：Qoder CN / TRAE CN / MiniMax Code

> 2026-12-17 按总控红线与契约补充修订：MiniMax 只做登录态校验（不实现逆向签名/领取），
> Qoder UA 不再冒充参考客户端，TRAE 不声称 DeviceProof 自动续期；并补 M5/G1 两项契约修正。

### 1. 统一接入层

- `adapters/livebase.py`：新平台共用的结果类型（`Probe` / `Claim` / `BalanceRead`）、
  `AuthRejected`、HTTP 状态归一（401/403→AUTH_REQUIRED，429/5xx→RETRY_WAIT）、脱敏 uid。
- `adapters/live_dispatch.py`：执行器只传 `platform_id`，由它分派到
  `workbuddy_real` / `qoder_real` / `trae_real` / `minimax_real`；
  `supports_balance()` 决定余额列；`REAL_PLATFORM_IDS` 是唯一“已接入”名单。
- `adapters/manifest.py`：四个平台 `evidence=LIVE`；`login_methods` 只声明已实现的流程：
  WorkBuddy=`QR`、Qoder=`PAT` + `IMPORT`（同一 PAT 值的两个入口）、TRAE=`IMPORT`、
  MiniMax=`IMPORT`；MiniMax capabilities 仅 `VALIDATE`，`disabled_reason` 注明
  “已接入真实接口（签到需在官方客户端手动完成）”。
- `migrations/004_m21_providers.sql`：`platforms.login_methods_json`、
  `auth_sessions.method/user_code/verify_url`；只有 WorkBuddy 的平台级 live 开关为 1（已批准），
  Qoder/TRAE/MiniMax 保持 0，等真实凭据验证后再由业主批准打开（账号级 live 在登录后为 1）；
  `LATEST_VERSION=4`，启动自动迁移并拒绝版本不一致。
- **平台表与 manifest 同步**：`migrate()` 末尾执行幂等 `_sync_platforms()`，把 `evidence`/
  `capability_json`/`login_methods_json`/`manual_only`/`live_enabled` 以 manifest 为准写回；
  `evidence` 只会是 `LIVE`/`NOT_INTEGRATED`/`MANUAL_ONLY`，不再出现 `SYNTHETIC`。
  `/platforms` 字段清单（`accounts`: total/active/archived/enabled/live/scheduled，
  `checkin`: expected/signed/success/already/failed/pending/ineligible/cancelled/not_run/
  need_login）保持不变，没有新增同义字段；`accounts.disabled` 由 active−enabled 推出。
- `POST /api/v1/auth/sessions` 增加 `method` / `payload` / 可选 `account_id`：
  带 `account_id` 时更新该账号凭据而不是新建账号；同平台同 uid 仍会去重。
- 同步校验（PAT/IMPORT）直接落终态（`AUTHORIZED`/`FAILED`），不产生 PENDING 轮询，
  因此不可取消：`DELETE` 返回 `409 SESSION_NOT_CANCELABLE`；只有异步 `DEVICE_CODE`/`QR`
  的 PENDING 会话可取消。
- `auth_url`/`verify_url` 只输出 `https://`：上游若返回 http，字段省略并在
  `safe_reason` 说明拒绝原因。`expires_at` 仅在 PENDING 期间有意义。
- 审计只记 `platform=`/`method=`，不记任何令牌。

### 2. Qoder CN（PAT / IMPORT）

| 操作 | 方法与路径 | 关键请求 | 成功响应 |
| --- | --- | --- | --- |
| PAT→jobToken | `POST https://openapi.qoder.com.cn/api/v1/jobToken/exchange` | `{"personal_token":PAT}`；`Cosy-ClientType:5`、`Cosy-Version:1.0.1`、UA `Qoder` | `{"token":jobToken}` |
| 账号信息 | `GET /api/v1/userinfo` | `Authorization: Bearer <jobToken>`，同上 Cosy 头 | `{id,email,name/username}` |
| 签到活动 | `GET /sash/api/v1/me/campaigns?forceRefresh=true` | `Cosy-ClientType:10`、UA `Qoder` | `{campaigns:[{campaignId,actionType,claimStatus,startAt,endAt,benefit:{amount}}]}` |
| 领取 | `POST /sash/api/v1/me/campaigns/{id}/claim` | 空 body（`Content-Type: application/json`） | `{status:"CLAIMED",benefit:{amount},replayed}` |
| 资格 | `GET /sash/api/v2/me/usage` | 同上 | `qoderUsage.userType`/`addOn` |

- **协议来源与许可**：端点/字段/错误语义来自 MIT 的 `dsh-get-it-for-free`
  （`src/qoder-checkin.js`：活动解析、逐活动领取、`replayed` 幂等、体验版判定、UTC+8 10:00
  刷新前不判失败）与 GPL-3.0 的 `AutoCredit`（PAT 交换、userinfo、Cosy 头）。代码为本项目
  独立实现；GPL 项目仅参考协议事实，未复制代码、未声明 “ported from”。NOTICE 措辞由总控统一。
- **UA**：此前 `EXCHANGE_UA` 曾用参考实现的 `AutoCredit/1.0`，现改为 `Qoder`，不再冒充第三方
  客户端。若上游确实要求非官方 UA，需要单独确认并在文档中注明，而不是默认伪装。
- 结果映射：401/403→`AUTH_REQUIRED`（“令牌无效或已过期，请在 Qoder 重新生成”）；
  429/5xx/网络→`RETRY_WAIT`；体验版→`INELIGIBLE`；刷新前→`INACTIVE`+原因；
  已领取→`ALREADY`；领取成功→`SUCCESS`，`receipt_id=campaignId`。
- **能力只声明 `CHECKIN_STATUS/CHECKIN_CLAIM/VALIDATE`**：没有可信的“Qoder 积分余额”
  只读接口（usage 不返回数值余额），`BALANCE_READ` 未声明。
- 凭据：`CLI_AUTH` JSON `{access_token:PAT, uid, nickname, email, region:"CN", kind:"PAT",
  expires_at:null, refresh_token:null}`，Fernet 加密并按账号绑定；每次操作临时换 jobToken，
  jobToken 不落库、不出日志；PAT 不轮换。

### 3. TRAE CN（契约偏差：DEVICE_CODE → IMPORT）

- **偏差说明（已同步总控）**：`dispatch/M21-provider-contract.md` 写的是 `DEVICE_CODE`，
  但参考代码里没有 TRAE 设备码端点：`dsh-get-it-for-free` 是本地浏览器回调
  （`buildTraeLoginURL`，依赖本机 machineId/deviceId），`AutoCredit` 直接读桌面端
  `storage.json`。服务端不伪造端点，故按 `IMPORT` 落地并如实声明。
- 导入：`storage.json` 的 `iCubeAuthInfo://icube.cloudide` 值（AES-128-CBC，
  `sha512(random)`+salt 派生 key/iv，64 字节 sha512 头校验，PKCS7）或已解密的
  `{token,refresh_token,user_id,host}` 记录；`trae.ai` 国际版明确拒绝（无每日签到）。
- 签到：

| 操作 | 方法与路径 | 关键请求 | 成功响应 |
| --- | --- | --- | --- |
| 状态 | `POST https://api.trae.cn/trae/api/v2/ug/checkin_credits/status` | `{"req_source":1}`；`Authorization: Cloud-IDE-JWT <token>`、`X-Cloudide-Token`、`X-Uid`、`X-App-Id`、`X-Device-Id`、`X-Machine-Id`、`X-Request-Id`、`X-Ide-Version(-Code)`、`X-Device-Type`、`X-Os-Version` | `{code:0,checked_in,credits,extra_credits,total_credits,enable,streak_days}` |
| 领取 | 同前缀 `/claim` | 同上 | `{code:0,gained_credits/credits,...}`，`code=9074` 为设备校验拒绝 |
| 续期（旧版） | `POST /cloudide/api/v3/trae/oauth/ExchangeToken` | `{ClientID,RefreshToken,ClientSecret:"-",UserID}` | `{Result:{Token}}` |

- **DeviceProof 未实现**：桌面 v3 续期需要桌面私钥签名，服务端只拿到粘贴的登录态，
  没有私钥。因此只保留旧版 `ExchangeToken` 续期作为 best-effort，**不声称可自动续期 v3
  / 不声称 token 会无限期有效**；失效即 `AUTH_REQUIRED` 提示重新导入。
- 选了 AutoCredit 的 IDE 头路径（协议事实，GPL 代码未复制）：dsh 的 SOLO 头需要
  `X-Market-Client-Id`/派生 device/market/session id，未用真实 token 验证。
- `DEVICE_CODE` 请求返回 `409 LOGIN_METHOD_UNSUPPORTED`，不会静默降级。
- 未声明 `BALANCE_READ`：`total_credits` 的口径（累计/可消费）未在任何参考中确认。

### 4. MiniMax Code（仅 IMPORT + 校验；签到为人工）

- **红线（总控 2026-12-17）**：不实现逆向签名，不实现 `claim`，不读余额。已删除
  `_SIGNATURE_SALT`、`_signed`/`yy`/`x-signature`、`_encode_uri_component`、
  `CLAIM_PATH`、`claim()`；代码中不再出现可被误用的签名实现。
- 导入 `auth.json`：`{"records": {"<bundle>": {accessToken,refreshToken,expiresAtMs,...}}}`
  或单条记录；兼容旧 JWT（`token` 头）与 `mmoat_`；uid 取
  `uid/user_id/userId/realUserID`，缺失时从 JWT claim 回退；格式不对时统一提示
  “这不是有效的 MiniMax 登录态文件，请重新导出”。
- 校验为离线：解析结构 + uid，不构造任何签名请求；成功后账号 `AUTHORIZED`、
  凭据加密保存，会话终态 `AUTHORIZED`。
- 签到/余额作业：`probe()` 恒返回 `NEEDS_HUMAN`，原因
  “MiniMax Code 目前只能在其客户端内签到，本项目不实现逆向签名，请手动签到后再点查余额”；
  `claim()` 同样恒返回 `NEEDS_HUMAN`。执行器不会发出真实写请求。
- 保留 OAuth 续期：`POST https://account.minimax.cn/oauth2/token`
  （`grant_type=refresh_token&client_id=mcode-public&refresh_token=...`，轮换 refresh token），
  仅用于保持登录态。capabilities 仅 `VALIDATE`。

### 5. 契约修正（M5 / G1）

- **M5 不再入队**：`POST /api/v1/jobs/checkin|balance` 的 `_precheck` 在账号存在、
  未归档、未禁用、非 MANUAL_ONLY 之后，对不在 `REAL_PLATFORM_IDS` 的平台返回跳过码
  `PLATFORM_NOT_INTEGRATED`（“该平台尚未接入真实接口”），响应形状保持
  `{job_ids, skipped}` 不变（`job_ids` 可为空），不创建任何任务、不产生 NEEDS_HUMAN；
  既有跳过码顺序不变；执行器内的兜底分支保留，防旧任务/直接写库路径。
- **G1 统一业务日**：`job.business_date` 一律用全局设置时区 `app.timezone`
  （默认 `Asia/Shanghai`）计算，账号 schedule 时区只影响调度窗口与展示。
  已加跨时区回归测试（账号 `America/New_York`，业务日仍等于全局时区日期），
  `tests/integration/test_summary_contract.py` 的写侧用例已从 xfail 转为正式通过。

### 6. 金额/B4 决策：余额不新增每日定时作业

- 现状：四个平台中只有 WorkBuddy 有可信余额接口；Qoder 无余额数值接口，
  TRAE 口径未确认，MiniMax 红线不读余额。首页继续展示“最近一次成功快照”，
  并在快照旁标注 `fetched_at`/过期状态（stale），不显示为实时余额。
- 决定：**不新增每日 BALANCE 定时作业**。按账号每日拉取会让 3/4 平台每天产生
  `NEEDS_HUMAN` 噪声，并增加无意义的上游请求；余额改为按需
  `POST /api/v1/jobs/balance` 触发，结果写快照并带时间戳。
- 请求量影响：零新增定时请求；按需请求由用户显式触发，频率上限沿用既有队列与
  平台最小间隔（`HUB_PLATFORM_MIN_INTERVAL_MS`）。若后续 Qoder/TRAE 确认余额接口，
  再评估是否恢复每日快照。

### 7. 改动文件

```text
backend/app/adapters/livebase.py                  新增：共用结果/错误归一
backend/app/adapters/live_dispatch.py             新增：按 platform_id 分派
backend/app/adapters/qoder_real.py                新增：PAT、活动、领取、usage（UA=Qoder）
backend/app/adapters/trae_real.py                 新增：storage.json 解密、签到、旧版续期
backend/app/adapters/minimax_real.py              仅导入解析 + 离线校验 + OAuth 续期
backend/app/services/provider_login.py            PAT/IMPORT 一次性登录、account_id 绑定
backend/app/adapters/manifest.py                  login_methods、能力（MiniMax=VALIDATE）
backend/app/services/login_sessions.py            method/payload、同步会话不可取消、https 过滤
backend/app/api/auth.py                           method/payload/account_id、DELETE 409
backend/app/api/accounts.py                       accounts/{id}/login 支持 method/payload
backend/app/api/jobs.py                           全局时区业务日、PLATFORM_NOT_INTEGRATED
backend/app/api/serialize.py                      platform_out 输出 login_methods
backend/app/services/executor.py                  去 WorkBuddy 硬编码，改 live_dispatch
backend/app/db/migrate.py                         LATEST_VERSION=4、启动同步平台表
backend/app/migrations/004_m21_providers.sql      新增迁移
backend/openapi.json                              重新导出（含 account_id）
tests/unit/test_qoder_real.py                     6 项
tests/unit/test_trae_real.py                      6 项（含加密 storage 往返）
tests/unit/test_minimax_real.py                   7 项（导入/离线校验/无签名/续期）
tests/contract/test_provider_login.py             8 项（PAT/IMPORT/account_id/不可取消）
tests/integration/test_minimax_needs_human.py     1 项（签到恒 NEEDS_HUMAN）
tests/integration/test_platform_manifest_sync.py  2 项（无 SYNTHETIC、漂移自动修复）
tests/unit/test_manifest.py、tests/contract/test_platforms_accounts.py、
tests/contract/test_jobs.py（含 G1 跨时区）、tests/contract/test_balances_summary_settings.py、
tests/contract/test_m21d_summary_audit.py、tests/integration/test_no_network.py、
tests/integration/test_migrations_seed.py、tests/contract/test_health_openapi.py
backend/REPORT.md                                 本节
```

### 8. 测试真实输出

```text
$ cd backend && python -m pytest -q
222 passed in 37.11s
```

0 failed、0 error（2026-12-17 05:12 实测，包含并行后端补入的 G1 scheduler 写侧与 summary 用例）。
此前记录的 `tests/unit/test_cli_auth.py::test_default_path_uses_localappdata_on_windows`
error 已定位为测试沙箱自身的 ACL 现象：pytest 以 `0o700` 创建临时目录时，目录 ACL 不含沙箱账号，
后续在该目录下创建编号子目录被拒；在无该沙箱限制的环境（本机普通 shell / 总控实例）下同一命令全绿。
这不是产品代码或测试断言问题，本轮也未为此改 `tests/` 结构或 pytest 配置。
所有上游交互均用 `httpx.MockTransport`，没有真实网络请求、真实凭据或 `data/hub.db` 写入；
8080 未重启，前端/qa/docs 未改。

### 9. 未验证项（需真实凭据才能验证）

1. Qoder：真实 PAT 未使用；UA=`Qoder` 是否被上游接受、是否要求非官方 UA 未验证；
   多活动金额累加、`BLOCKED` 的 1.2s 回读（当前按 FAILED 上报）、UTC+8 10:00 刷新边界未验证。
2. TRAE：无 DEVICE_CODE 端点（契约偏差）；未用真实 `storage.json`；
   DeviceProof/v3 续期未实现，旧版 ExchangeToken 能否长期续期未验证；
   SOLO 专属 token 可能需要 SOLO 头；`x-device-id` 由 uid 派生而非真实设备；
   `9074` 后的设备轮换未实现（转人工）。
3. MiniMax：真实 `auth.json` 未使用；OAuth 续期未真实执行；签到按红线不实现，
   需用户在官方客户端手动完成后再点查余额。
4. 四个平台的真实写操作均未触发（符合 SOUL：只用 DeepSeek/模拟数据、不发真实请求）。

---

## M21g：MiniMax Code 设备码登录 + 签到状态查询（2026-12-17）

### 1. 协议来源

- 协议事实逐条取自 MIT 项目 `margrop/wrong-notebook` 的
  `src/lib/minimax-code/{api,auth,checkin,constants,status,store}.ts`（本机抓取副本
  `%TEMP%\wn-minimax\`）。只取端点、表单字段、返回字段与错误码等协议事实，未复制代码；
  AutoCredit（GPL-3.0）仅作背景参考，未使用。
- 参考实现调用业务接口只带 `Authorization: Bearer <access_token>` 与
  `Accept: application/json`；不存在 `yy` / `x-signature` 签名。上一版
  「不实现逆向签名，所以只能离线导入」的注释与分支已全部删除。

### 2. 契约差异（以参考实现为准）

- 业主消息里的 `timezone_id=Asia/Shanghai` 与参考实现不一致；参考实现与本实现都使用
  `timezone_offset=28800&is_desktop=1&client=desktop`（按北京时间结算）。

### 3. 落地内容

- `backend/app/adapters/minimax_real.py`
  - `start_device_login`：`POST https://account.minimax.cn/oauth2/device/code`，RFC 8628
    + S256 PKCE（`secrets` 生成 verifier，base64url 无填充），`verification_uri_complete`
    必须是 https，否则判失败。
  - `poll_device_login`：`POST /oauth2/token`（device grant）；`authorization_pending` /
    `slow_down` 继续等待，`expired_token` / `access_denied` 分别返回 `Expired` / `Denied`。
  - `refresh`：refresh grant，refresh_token 一次性轮换，成功返回新 token 集合。
  - `fetch_profile` / `fetch_checkin_status` / `claim_checkin` / `fetch_credits`：
    中国站 `https://agent.minimax.cn`，所有业务响应先校验 `base_resp.status_code == 0`；
    HTTP 401/403 抛 `AuthRejected`；`status == 3` 表示今天已领取；没有 today 记录映射为
    `checked=false`（不是错误）；积分两种字段形态（`op_credit_summary.*` 与
    `total_remains_credit`）都覆盖，保留 2 位小数。
  - `probe`：已签到 → `SUCCESS/claimed_today=true`；未签到 → `SUCCESS/claimed_today=false`；
    401 → `AUTH_REQUIRED`；网络/协议错 → `NEEDS_HUMAN` + 中文 safe_reason，绝不伪造成功。
  - `parse_import` 保持可用（旧的 `auth.json` 登录态导出仍可导入）。
- `backend/app/services/provider_login.py`
  - MiniMax 增加 `DEVICE_CODE`：`create` 只落 `PENDING` 会话（`auth_url`、`user_code`、
    `verify_url`、`expires_at`、`poll_after_ms`）与 `device_code`/`verifier`，
    不存 access_token；`GET /api/v1/auth/sessions/{id}` 每次调一次 `poll_device_login`，
    成功后取 profile 并按 uid 绑定账号、昵称落 label，凭据加密入库，会话置 `AUTHORIZED`；
    `expired` / `denied` → `FAILED` + 中文 safe_reason。
  - 会话取消：PENDING 可取消；AUTHORIZED 与同步 PAT/IMPORT 会话仍返回
    `409 SESSION_NOT_CANCELABLE`。
  - `_TRANSPORT` 仅作为测试注入点（`httpx.MockTransport`），生产路径没有 mock 分支。
- `backend/app/services/login_sessions.py`：`get` / `scan` 把 PENDING 的 MiniMax 设备码会话
  路由到 `provider_login.poll`；WorkBuddy QR 流程不变。
- `backend/app/services/executor.py`：MiniMax 的 `CHECKIN_STATUS` 走新 probe；凭据 401 时
  刷新一次并立即写回轮换后的 refresh_token，仍失败才 `AUTH_REQUIRED`；
  平台未声明 `CHECKIN_CLAIM` 时签到保持 `NEEDS_HUMAN`（中文提示去官方客户端手动领取），
  `BALANCE` 也维持能力未声明时的 `NEEDS_HUMAN`。
- `backend/app/adapters/manifest.py`：`minimax_cn` 最终值
  `login_methods = ("DEVICE_CODE", "IMPORT")`，
  `capabilities = ("CHECKIN_STATUS", "VALIDATE")`，
  `disabled_reason = "已接入真实接口"`。
- `backend/app/adapters/live_dispatch.py`：MiniMax 的 `refresh(record, transport)` 走专用
  分派（其余平台签名不变）。
- `backend/app/services/credentials.py`：CLI 凭据载荷额外保留非敏感来源信息
  `kind`（`DEVICE`/`IMPORT`）与 `email`，续期时保留。

### 4. 本轮改动文件

```text
backend/app/adapters/minimax_real.py          重写为真实适配器（设备码/续期/资料/签到状态/积分/探测）
backend/app/adapters/manifest.py              capabilities、login_methods、disabled_reason、新增 CLAIM_NOT_ENABLED_REASON
backend/app/adapters/live_dispatch.py         MiniMax refresh 分派
backend/app/services/provider_login.py        DEVICE_CODE 会话创建与轮询、payload 返回 auth_url/user_code、取消规则
backend/app/services/login_sessions.py        GET/scan 路由设备码会话、AUTHORIZED 不可取消
backend/app/services/executor.py              401 刷新一次并写回、未声明 CHECKIN_CLAIM 时 NEEDS_HUMAN
backend/app/services/credentials.py           CLI 载荷保留 kind/email
tests/unit/test_minimax_real.py               重写为设备码/续期/签到状态/积分/探测用例
tests/unit/test_manifest.py                   更新能力与登录方式期望
tests/contract/test_provider_login.py         新增设备码授权/失败/取消用例，更新导入用例
tests/contract/test_platforms_accounts.py     更新平台契约期望
tests/integration/test_minimax_needs_human.py 更新为真实状态探测 + 续期写回用例
tests/integration/test_platform_manifest_sync.py 更新 MiniMax 能力/登录方式
backend/REPORT.md                             本节
```

### 5. 测试真实输出

```text
$ cd backend && python -m pytest -q
244 passed in 38.19s
```

0 failed、0 error（2026-12-17 06:5x 实测）。全部上游交互经 `httpx.MockTransport`，
未发真实网络请求、未使用真实凭据、未写 `data/hub.db`、未重启 8080、未改 `frontend/`、
`qa/` 与 `docs/`。`tests/integration/test_no_network.py` 保持全绿。

### 6. 未验证项（照参考实现写、真实调用未测）

1. 真实设备码登录：未真实拉起 `account.minimax.cn` 的授权页，未扫码确认
   `verification_uri_complete`、轮询间隔和 `expires_in` 的实际表现。
2. 真实 refresh 轮换：未用真实 refresh_token 验证「旧值立即作废」；只用 MockTransport
   模拟了 400 拒绝。
3. 真实签到状态与积分：`status == 3` / 无 today 记录 / `op_credit_summary` 两种字段形态
   均按参考实现解析，但未真实请求 `agent.minimax.cn`。
4. `CHECKIN_CLAIM` 与 `BALANCE_READ` 代码已实现但本阶段不对外声明；真实领取与余额
   等业主验收后再开。
5. 平台 `live_enabled` 未在真实实例开启；本阶段未产生任何真实写操作。

### 7. 附：`tests/.tmp` 磁盘泄漏修复（测试设施，2026-12-17）

- **现象**：`tests/.tmp/` 累积 10,045 个 `case-<uuid>` 目录，每个含 `hub.db`（约 237KB）
  与 `hub.key`，合计约 2.09 GB；原因是原 `case_dir` fixture 只 `mkdir` 从不清理，
  每跑一次 pytest（245 个用例）就新增一批。
- **改动**（仅 `tests/conftest.py`）：
  - `case_dir` 改为 `yield` + `finally: rmtree(ignore_errors=True)`，失败时也清理；
    依赖它的 `settings`/`client` fixture 顺序不变，`empty_client` 的上下文管理器仍在
    `yield` 内关闭。
  - 新增 session 级 autouse fixture，会话开始删除 `BASE_TMP` 下超过 1 小时的
    `case-*` 残留；`HUB_TEST_TMP` 指到别处时同样生效，手工调试不受影响。
  - 删除加了一个小的有界重试 helper（最多 5 次、退避 0.1–0.5s），只针对 Windows
    偶发文件锁，避免一次瞬时锁把目录留到下一轮。
- **验证**：跑前在 `.tmp` 放一个 2 小时前的 `case-stalecheck`，第一遍 pytest 后即被清掉；
  连续两遍全量：

  ```text
  第一遍：245 passed in 37.83s    tests/.tmp 残留 case-* = 0
  第二遍：245 passed in 37.99s    tests/.tmp 残留 case-* = 0
  当前   tests/.tmp 目录数 0，占用 0 字节
  ```

  期间另一名队友正在改 M21h，曾观察到 1 条 in-flight 失败与 1 个并发 pytest 的 case 目录；
  等其落地后连续两遍全绿，上述数字为最终值。未改业务代码、未写 `data/hub.db`、
  未重启 8080、未真实外呼。

## M21h：MiniMax Code 真实领取 + 双开关提示点名（2026-12-17 18:3x，业主指令）

### 1. 业主报障

MiniMax 账号点签到，任务 `NEEDS_HUMAN`，理由「真实执行未开启：请在账号/平台设置中开启」，
业主按提示看账号和平台都像是开的，于是「签到不了」。

### 2. 定位（库内证据，不靠猜）

| 时间 | 事实 | 来源 |
|---|---|---|
| 18:21:49 | `job-19014825…` 只有一条 attempt：GATE `LIVE_NOT_APPROVED` | `attempts` 表 |
| 18:23:44 | `account.update fields=live_enabled`（业主手动开） | `audit_log` |
| 18:23:44 | 同一分钟的 CHECKIN → `AUTH_REQUIRED`（闸门顺序在前：凭据/授权先判） | `attempts` GATE `AUTH_REQUIRED` |
| 18:23:58 | VALIDATE → `SUCCESS`，`_apply_probe` 把 `live_enabled` 置 1 | `job-dd00716f…` |
| 18:24:00 | CHECKIN → GATE `GATE_OK` → `STATUS` 200 → `ALREADY 今天已签到` | `job-f9a633aa…` |

结论一：闸门没坏，`live_enabled`（账号侧）当时为 0；平台侧由 `migrate._sync_platforms`
按 manifest 能力推导，值为 1。`executor.py` 原来的文案把两侧一起念，导致误判。

结论二（更关键）：MiniMax 的 `capabilities` 只有 `CHECKIN_STATUS`/`VALIDATE`，
闸门全开后 `_execute_live_checkin` 也会在 `"CHECKIN_CLAIM" not in capabilities` 处返回
`NEEDS_HUMAN`「该平台暂未开放自动签到，请在官方客户端手动领取」——**结构上不可能真的领取**。

### 3. 改动

- `app/adapters/manifest.py`：`minimax_cn` → `("CHECKIN_STATUS", "CHECKIN_CLAIM", "VALIDATE")`；
  `BALANCE_READ` 仍不声明（业主没让把积分当余额）。
- `app/adapters/minimax_real.py`：仅注释/docstring 修正（`claim` 早已实现：
  `POST /minimax-cloud/api/v1/signin/claim`，`claim_result=2` → `ALREADY`）。
- `app/services/executor.py`：新增 `live_gate_reason()` + `LIVE_GATE_ACCOUNT_REASON` /
  `LIVE_GATE_PLATFORM_REASON`，三处闸门全部改用它；`app/services/reconcile.py` 对账路径同源复用。
  `error_code` 仍是 `LIVE_NOT_APPROVED`，前端映射不变。
- 能力扩散：`summary.checkin.expected` 会把 MiniMax 账号计入分母（它现在真的可签）。

### 4. 测试

- `tests/integration/test_minimax_needs_human.py` → 重写为 `test_minimax_checkin.py`：
  领取成功（`reward.amount=42`、claim 只调一次、结果不含 token）、`claim_result=2` → `ALREADY`、
  VALIDATE 401 单次 refresh 轮换（原样保留）。
- `test_manifest` / `test_platform_manifest_sync` / `test_platforms_accounts` /
  `test_signability` / `test_live_checkin` / `test_m17_real_accounts` / `test_real_balance`
  断言随能力与文案更新。
- `pytest`：**245 passed in 37.47s**（D 盘路径）。

### 5. 真实外呼验证（只读）

用 `secrets/hub_key` 解密库内 MiniMax 登录态，直接调 `signin/status`：
`{'checked': True, 'streak_days': 1, 'points': 400, 'bonus_points': 0}`。
即凭据有效、今日已签、400 分已到账；今天不需要再领，`signin/claim` 的真实首次调用
留到下一个未签到日（排程 `09:00`，`window 08:00–23:59`，`enabled=1`）。

### 6. 运维注意

- `schtasks /end /tn AICreditsHub` 只结束 `cmd.exe` 包装，python 子进程仍在监听 8080；
  强杀后 `settings.instance_lock` 心跳仍新鲜（120s），新实例启动会 `ConfigError`。
  本轮先后两次清锁后才拉起，`/health/ready` → `{"status":"ready","schema_version":4,"live_enabled":true}`。

## M21i：建号成功后自动校验一次（2026-12-17，业主指令）

### 1. 需求

设备码授权、IMPORT 导入、PAT 校验三条建号路径，绑定成功那一刻自动跑一次校验探测，
落库与 `POST /accounts/{id}/validate` 完全一致；探测最多等 15 秒，超时或异常保持
`REVIEW` 并写中文原因，绝不把已建好的账号回滚、也不让 `POST /auth/sessions` 出 5xx。

### 2. 实现（复用校验路径，不另写一套）

- `backend/app/services/executor.py` 新增
  `validate_account_after_bind(db, cipher, account_id, *, transport=None, timeout=None)`：
  - 加载账号/平台/凭据后调用现有 `_probe_with_refresh` —— 与手动 VALIDATE 相同，
    含 MiniMax 401 刷新一次并立即写回轮换后的 refresh_token；再用与手动校验相同的
    `_apply_session_probe` 落库（`last_probe_at` / `last_probe_result`），
    `SUCCESS` 时同样回写 eligibility。
  - 15 秒墙钟上限：探测在 worker 线程执行，`join(timeout)` 超时后把该结果标记为
    abandoned（晚到的结果直接丢弃，不会覆盖）、写 `outcome=TIMEOUT` 与
    `safe_reason="建号后自动校验超时，请手动校验"`，账号保持 `REVIEW`。
  - 探测或解析异常一律吞掉并记日志，写 `outcome=FAILED` 与
    `safe_reason="建号后自动校验失败，请手动校验"`；登录响应照常成功、账号不回滚。
  - 只有平台声明 `VALIDATE` 能力才执行（四个真实平台都声明了）。
- `backend/app/services/provider_login.py` 三个触发点（`_auto_validate` 永不抛异常）：
  - `_create_pat`：PAT 绑定成功后；
  - `_create_import`：IMPORT 绑定成功后（原探测与 `_apply_probe` 保留，自动校验再按真实结果落状态）；
  - `poll`：设备码换到 token 并绑定账号后，先置 `live_enabled=1`（与导入/PAT 的既有
    `_apply_probe` 行为一致，否则自动 VALID 后仍会被 `LIVE_NOT_APPROVED` 挡住），再自动校验。

### 3. 落库映射（与手动 VALIDATE 相同）

| probe 结果 | 账号 `auth_status` | probe 记录 |
|---|---|---|
| `SUCCESS` | `VALID` | outcome=SUCCESS，http_status，eligibility 回写 |
| `AUTH_REQUIRED`（401 等） | `EXPIRED`（不是 VALID） | outcome=AUTH_REQUIRED，http_status=401 |
| `NEEDS_HUMAN`（认证通过、活动层拒绝） | `VALID` | outcome=NEEDS_HUMAN |
| 超时 | 保持 `REVIEW` | outcome=TIMEOUT，safe_reason 含「自动校验」 |
| 其他异常 | 保持 `REVIEW` | outcome=FAILED，safe_reason 含「自动校验」 |
| 凭据无法解密 | 按手动校验记 `AUTH_REQUIRED` | 同手动 |

### 4. 测试

`tests/contract/test_provider_login.py` 新增 6 条（全部 `httpx.MockTransport`，无真实外呼）：

1. 设备码授权成功 + probe 200 → 会话 `AUTHORIZED`、账号 `VALID`、`last_probe_result.outcome=SUCCESS`；
2. 设备码授权成功 + probe 401 → 账号 `EXPIRED`、probe `AUTH_REQUIRED`，token 仍加密入库、会话仍 `AUTHORIZED`；
3. probe 超时 → 账号 `REVIEW`、probe `TIMEOUT`、reason 含「自动校验」，会话仍成功；
4. probe 抛异常 → 账号 `REVIEW`、reason 含「自动校验」；
5. IMPORT 建号即校验 → `VALID` + `SUCCESS`；
6. PAT 建号即校验 → `VALID` + `SUCCESS`。

```text
$ cd backend && python -m pytest -q
251 passed in 38.90s
```

0 failed、0 error（基线 245 passed，本轮 +6）；跑完 `tests/.tmp` 残留 `case-*` = 0。
未改业务闸门与能力声明（`CHECKIN_CLAIM`/`BALANCE_READ` 维持现状），未写 `data/hub.db`、
未重启 8080、无真实外呼。

### 5. 未验证项

- 自动校验没有用真实上游跑过；15 秒是墙钟上限，超时后 worker 线程被放弃（daemon），
  结果不会写库也不会重试，需人工点「校验」。
- 设备码路径把 `live_enabled` 置 1 是对齐导入/PAT 的既有行为，未改闸门逻辑本身；
  若业主希望建号后不自动打开真实执行开关，可单独回退这一行。

---

## 芝麻（zhima_cn）登录态自动续期

日期：2026-12-20

### 1. 问题

业主反馈芝麻提示登录态过期。核对：`zhima_cn` 账号 `credentials.expires_at` 已过期约 20 小时且
`version=1`，说明自上次短信登录后从未续期；原有 `zhima_lane.refresh()` 只被手动接口
`POST /api/v1/zhima/accounts/{id}/refresh` 调用，调度器与网关都未接入。

### 2. 改动

- `backend/app/services/keepalive.py`：现有 30 分钟 `auth_scan` / `keepalive.maybe_run`
  的 24h 续期窗口新增 `zhima_cn` 分支（不新建调度器、不加依赖）：
  - `expires_at` 在 24h 内或已过期且存在 `refresh_token` 时调用
    `zhima_lane.refresh(auth, transport=...)`；
  - 成功用 `credentials.save_cli_tokens` 写回新 access/refresh/expires_at（version+1，
    `auth_status=VALID`，审计 `auth.refresh`，清旧 probe）；失败置 `EXPIRED`，写 probe
    `AUTH_REQUIRED` 与中文 `safe_reason`（提示重新用手机号登录），并走现有
    `outbox.enqueue_incident(kind="auth_expired")` 通知；过期但缺 refreshToken 同样置
    `EXPIRED`。
  - 手动接口 `POST /api/v1/accounts/{id}/token/refresh` 的 `refresh_account` 同步补
    `zhima_cn` 分支：成功返回 `SUCCESS` 并落新凭据，失败/缺 refreshToken 返回
    `AUTH_REQUIRED` 并置 `EXPIRED` + probe safe_reason/outbox。
- `backend/app/services/zhima_lane.py`：`_client` / `refresh` 支持可选 `transport`
  （便于 MockTransport 测试）；导出 `PLATFORM_ID`；视觉流式接口在发出首块前先把
  建会话/鉴权阶段的 401/403 抛给网关，使重试路径同样覆盖图片流式请求。
- `backend/app/services/gateway.py`：`LaneError` 增加可选 `code`；新增
  `refresh_zhima_account()` 负责调 `zhima_lane.refresh` 并加密落库、清 probe。
- `backend/app/api/gateway.py`：`/v1/chat/completions`、`/v1/messages` 的流式与非流式
  对芝麻通道遇到 401/403 时刷新一次凭据并重试原请求；刷新失败或重试仍 401 时返回
  `401` 且 `error.type="AUTH_REQUIRED"`、中文提示重新用手机号登录，并把账号置
  `EXPIRED` + 记录中文 probe safe_reason。
- `backend/app/api/zhima.py`：更新手动续期接口 docstring（说明自动续期已接入）。

### 3. 测试

新增 `tests/integration/test_zhima_refresh.py` 11 条，全部 MockTransport / monkeypatch 假上游，
无真实外呼：

1. 到期前 24h 内定时刷新成功（token 轮换、version+1、VALID、审计、日志不含 token）；
2. 已过期但仍有 refresh_token 定时刷新成功；
3. 刷新失败置 EXPIRED、写中文 safe_reason、入 outbox 并审计；
4. 24h 窗口外跳过；
5. 已过期且无 refresh_token 置 EXPIRED；
6. 网关 401 → 刷新 → 落库 → 重试成功；
7. 刷新成功但重试仍 401 → 401 AUTH_REQUIRED、账号 EXPIRED、probe 中文原因；
8. 网关 401 且刷新失败 → 401 AUTH_REQUIRED、账号 EXPIRED；
9. 流式请求 401 → 刷新 → 重试成功；
10. `POST /api/v1/accounts/{id}/token/refresh` 对芝麻成功续期并更新 expires_at/version；
11. 同一手动接口在刷新失败时返回 409 AUTH_REQUIRED 并置 EXPIRED。

```text
$ cd backend && python -m pytest -q
368 passed in 62.16s
```

0 failed、0 error（非提权沙箱下 `tests/.tmp` 不可写会多 1 个 tmp_path 环境 error，提权后全绿）。
未写 `data/hub.db`、未重启 8080、未改 CONTRACT/PROGRESS/README、无真实外呼。

### 4. 未验证项 / 风险

- **真实上游续期未测**：需要用业主真实 refresh token 验证 `/agent/system/login/token/refresh`
  返回字段与轮换行为；若 refresh token 本身已失效，只会上报需要重新用短信验证码登录。
- 定时续期沿用现有 `auth_scan` 30 分钟周期，重启后首次自动扫描可能最多等 30 分钟；
  期间只要发起一次网关请求，401/403 路径会立即刷新并重试。
- 芝麻刷新失败（含网络错误）按需求直接置 `EXPIRED`，未像 WorkBuddy 那样区分网络失败退避重试。

---

## TRAE CN 网页 session 导入登录（项 56）

日期：2026-12-21

### 1. 需求

业主原话：「你给trae cn添加一个 网页的数据进行登录，我试试，但是写明白怎么取到这个session」。
TRAE 网页端（https://www.trae.cn/agent）的登录态是 www.trae.cn 的 Cookie；
带该 Cookie 调 `POST https://www.trae.cn/cloudide/api/v3/common/GetUserToken`
返回 `Result.Token`（JWT）与 `Result.ExpiredAt`，后续 `api.trae.cn` 接口沿用
`Authorization: Cloud-IDE-JWT <Token>` / `X-Cloudide-Token: <Token>`（与原有
`_headers()` 一致）。

### 2. 改动文件

- `backend/app/adapters/trae_real.py`
  - 新增 `WEB_BASE = https://www.trae.cn`、`USER_TOKEN_PATH = /cloudide/api/v3/common/GetUserToken`。
  - `parse_import(raw, transport=None)` 兼容原有 desktop `storage.json` / 解密 JSON 的前提下新增：
    - Cookie 串（`a=1; b=2`）或带 `Cookie:` 前缀的整行 → 调用 `GetUserToken`
      （`Cookie` 头、`Content-Type: application/json`、空 body `{}`），取
      `Result.Token` / `Result.ExpiredAt`；同时把原始 cookie 串保存在记录的
      `cookie` 字段（与其它凭据一起加密入库，不写明文日志/响应）。
    - 裸 JWT（`eyJ...`）、`Cloud-IDE-JWT <jwt>`、`Bearer <jwt>`、
      `x-cloudide-token: <jwt>`、`Authorization: Cloud-IDE-JWT <jwt>` 整行，
      或 `GetUserToken` 的 JSON 响应（`{"Result":{"Token":...}}` / `{"Token":...}`）→
      直接使用；uid 从 JWT 的 `uid` / `user_id` / `sub` 取，取不到报中文错误。
    - 所有错误均为中文且不回显 token / Cookie / 原始响应；
      `GetUserToken` 返回 401/403 固定提示「网页登录态已失效，请重新复制 Cookie」。
  - `probe` / `claim` 的 401/403 原因按凭据来源区分：带 cookie 的记录提示
    「网页登录态已失效，请重新复制 Cookie」，桌面记录保持原提示。
  - `refresh` 优先用已存 cookie 调 `GetUserToken` 换新 token；cookie 失效返回
    `None`（由调用方按 AUTH_REQUIRED 处理），无 cookie 时保持旧版 ExchangeToken。
  - 余额接口仍未接入（`supports_balance()` 为 False；TRAE 无可信余额接口，
    状态接口的 `credits` / `total_credits` 已在 probe 结果里）。
- `backend/app/services/credentials.py`
  - `store_cli_auth` / `save_cli_tokens` 的加密 payload 新增 `cookie` 字段；
    外部元数据 `external_account` 不含 cookie/token。
- `backend/app/services/provider_login.py`
  - `_create_import` 对 `trae_cn` 把 `transport` 传给 `parse_import`（便于 MockTransport 测试）；
  - `_expired_reason` 按记录是否带 cookie 返回网页/桌面各自的失效文案；
  - TRAE 导入失败兜底文案改为提示可粘贴网页 Cookie / Cloud-IDE-JWT 或导出 storage.json。
- `backend/app/services/executor.py`
  - `_refresh_credential_once` 允许 `trae_cn`：probe/validate 遇 AUTH_REQUIRED 时
    用 cookie（或 refresh_token）刷新一次并写回新 token，保留 cookie；
    刷新后重试一次。
- `backend/app/services/keepalive.py`
  - 手动 `POST /accounts/{id}/token/refresh` 支持 `trae_cn`：cookie 换新 token、
    持久化并清退避；失败置 EXPIRED 并写中文原因（cookie 失效时为
    「网页登录态已失效，请重新复制 Cookie」）。
- 测试：`tests/unit/test_trae_real.py`、`tests/contract/test_provider_login.py`。
- 取 session 说明：`dispatch/trae-web-session-howto.md`（供前端文案引用）。

### 3. 测试

新增 15 条（全部 `httpx.MockTransport`，无真实外呼）：

- 单元（`tests/unit/test_trae_real.py`）：
  Cookie 串换 token（断言 POST 到 www.trae.cn/GetUserToken、Cookie/JSON 头、空 body）；
  `Cookie:` 前缀；裸 JWT / Cloud-IDE-JWT / Bearer / x-cloudide-token / Authorization 六种形式；
  GetUserToken JSON 响应直接粘贴；错误路径（空、非 JSON 垃圾、JWT 无 uid、401、403、
  200 非 JSON、200 无 Token、500）均为中文且不泄露 cookie/token/原始响应；
  带 cookie 记录 probe/claim 401 的中文提示；cookie 刷新成功与失效返回 None。
- 契约（`tests/contract/test_provider_login.py`）：
  `POST /auth/sessions`（trae_cn/IMPORT）粘贴 `Cookie:` → 换 token → 绑定成功 →
  自动 VALIDATE 200 → `AUTHORIZED`/`auth_status=VALID`，cookie 已加密入库且
  响应/密文均不含 cookie 明文和 token；401 cookie 导入落 `FAILED` 且
  `safe_reason` 为「网页登录态已失效，请重新复制 Cookie」。

```text
$ cd backend && python -m pytest -q
398 passed in 65.78s (0:01:05)
```

基线 383 passed，本轮 +15；0 failed、0 error。
未写 `data/hub.db`、未重启 8080、未改前端、未改 CONTRACT/manifest 能力声明。

### 4. 未验证项

- **真实网页 session 未实测**：本派单未附真实 Cookie/JWT 样本，按 BANLIST 不读取/解密
  现有运行库里的真实凭据，也没有向 `www.trae.cn` 发真实请求。真实 `GetUserToken`
  200、`api.trae.cn` 状态/签到 200 需等业主提供网页 session（或部署后业主自测）再验；
  `Result.ExpiredAt` 的字段类型兼容秒/毫秒/ISO 字符串，但真实值形态未验证。
- 网页端 token 的登录设备校验（签到 code 9074）是否会被网页来源触发未实测；
  如触发仍按原逻辑提示 `NEEDS_HUMAN`。
- 余额：TRAE 仍无可信余额接口，`BALANCE_READ` 能力未声明；状态接口的
  `credits`/`total_credits` 已由 probe 回写，未新增余额调用。

## 2026-12-21 返工：TRAE 网页 GetUserToken 主机改为 api.trae.cn（项 56）

业主实测：`POST https://www.trae.cn/cloudide/api/v3/common/GetUserToken` 返回 HTML 页面（非 JSON），
CN 网页 API 主机应为 `https://api.trae.cn`。

- `backend/app/adapters/trae_real.py`
  - 新增 `WEB_API_HOST = "api.trae.cn"` / `WEB_API_BASE = "https://api.trae.cn"`；
    `_fetch_web_token` 的 URL 改为 `f"{WEB_API_BASE}{USER_TOKEN_PATH}"`。
  - `Origin` 仍为 `https://www.trae.cn`、`Referer` 仍为 `https://www.trae.cn/agent`（CORS 白名单）。
  - 200 但响应不是 JSON 时错误文案改为
    「TRAE 网页令牌接口返回异常（不是 JSON，可能是网页验证页），请从 api.trae.cn 的请求重新复制 Cookie」。
  - 直接粘贴裸 `Cloud-IDE-JWT` / `GetUserToken` 响应 JSON 的导入路径不变。
- `tests/unit/test_trae_real.py`：Cookie 换 token、刷新、200 非 JSON 用例断言主机为 `api.trae.cn`，
  并断言 `Origin`/`Referer` 仍为 www.trae.cn。
- `tests/contract/test_provider_login.py`：Cookie 导入、401 失效用例改断言 `api.trae.cn`；
  按路径区分 GetUserToken 与 status 请求并断言调用计数为 `POST api.trae.cn/.../GetUserToken` == 1。
- `dispatch/trae-web-session-howto.md`：复制 Cookie 来源改为 Network 里域名是 `api.trae.cn` 的请求
  （如 `CheckLogin` / `web_user_ent_usage` / `GetUserToken`），接口地址与 Console 示例同步为
  `https://api.trae.cn/cloudide/api/v3/common/GetUserToken`，并补充非 JSON 错误提示说明。

```text
$ cd backend && python -m pytest -q
398 passed in 66.90s (0:01:06)
```

全量 398 passed、0 failed、0 error；仅 `httpx.MockTransport`，未向 `api.trae.cn` 或 `www.trae.cn`
发真实请求，未写 `data/hub.db`、未重启 8080、未改前端。

## 2026-12-21 追加：网页 JWT 的 uid 兼容 data.id 与 Result.UserID 兜底（项 56）

业主用真实网页 token 实测：GetUserToken 返回的 JWT payload 为
`{"data":{"id":4334729181528842,"source":"session",...},"exp":...,"iat":...}`，
`_jwt_uid` 只看顶层 `uid/user_id/sub` 导致导入报「无法从 TRAE 令牌中解析用户 ID」；
GetUserToken JSON 外层带 `Result.UserID` 可兜底。手动补 uid 后真实 token 调 probe 返回 SUCCESS。

- `backend/app/adapters/trae_real.py`
  - `_jwt_uid`：先检查 `payload["data"]`（dict）里的 `id/uid/user_id/sub`，再回退顶层
    `uid/user_id/sub`；整型 id 转字符串。新增 `_uid_from_mapping` 小助手。
  - `_fetch_web_token`：额外从 `Result.UserID`/外层 `UserID`（兼容 `userId`）提取兜底 uid，
    返回 `(token, expires_at, user_id)`；`parse_import` 与 `refresh` 调用同步。
  - `_web_record(..., fallback_uid=None)`：JWT 里解析不到 uid 时使用 JSON 的
    `UserID`/`Result.UserID` 兜底；`_parse_json_import` 透传该兜底值。
- `tests/unit/test_trae_real.py`：新增 3 条——真实 `data.id` 结构 JWT 裸粘贴、
  `GetUserToken` JSON 的 `Result.UserID` 兜底、Cookie 换取响应的 `Result.UserID` 兜底。

```text
$ cd backend && python -m pytest -q
401 passed in 66.83s (0:01:06)
```

全量 401 passed、0 failed、0 error（较上轮 +3）；仅 `httpx.MockTransport`，未向真实主机发请求，
未写 `data/hub.db`、未重启 8080、未改前端。真实网页 token 的导入/校验/签到待业主实测。
