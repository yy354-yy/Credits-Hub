# M21 首页总览独立审计

- 审计：额度审计（只读）
- 时点：2026-12-17 04:16 +08:00（UTC 2026-12-16 20:16Z）
- 对象：`AI-Credits-Hub` 首页总览（`OverviewView.vue` + `/api/v1/summary`、`/accounts`、`/balances`、`/jobs`）+ M21 回归
- 边界：未改任何产品文件/数据库/服务；只写 `qa/AUDIT-M21-Overview.md` 与 `qa/evidence/m21/**`
- 重要背景：**8080 进程仍在跑 M21d 之前的代码**（`/summary` 只有 6 个字段），而仓库源码在 04:05–04:10 仍被并行开发修改。本报告的"真实接口"结论针对 8080 现状，"源码"结论针对 04:10 快照，两者已分开标注。

## 一、结论

**需修复。** 阻断 0 个、高 2 个、中 5 个、低 4 个；未验证 5 项。

页面当前展示本身是准的：今日已签 2/2 与数据库 2 条 CHECKIN SUCCESS 一致，4,400 的分项与过期标注一致，归档异常已排除，375px 无横向溢出、无 console 错误。真正的问题是**跨层口径尚未收敛**（同一件事后端和前端各算一套）和**多时区策略缺失**；这两类现在都因为"只有 2 个 WorkBuddy 账号、都在 +08"而没有暴露，一旦加账号就会变成错数。

## 二、问题清单

| 编号 | 严重度 | 问题 | 影响面 | 证据 |
|---|---|---|---|---|
| G1 | 高 | 任务按账号时区落 `business_date`，总览却按全局时区取"今天"，多时区账号会被漏计/重复计 | 今日已签、成功率、待办列表 | `api/jobs.py:39,74-85,139-150`；`api/summary.py:23-31`；`repositories.py:1100-1125`；`stores/today.ts:40` |
| G2 | 高 | 前端"今日已签"分母与后端 `checkin.expected` 定义不同（是否要求已登录/有资格/有排程三处不一致） | 同一页/跨页出现两个"应签"数 | `overviewMetrics.ts:63-127`；`balances.py:196-207,250-274` |
| M1 | 中 | 总账号数只算未归档：页面"共 2 个账号"，库里 18 个（16 个归档）；后端新 `accounts` 字段前端未接线 | 归档规模不可见，与后端口径不一致 | `overviewMetrics.ts:304-312`；`api/accounts.py:137`（无 total）；`balances.py` 的 `account_counts_for_summary`/`live` 计数 |
| M2 | 中 | 前端余额合计只按"账号启用"过滤，未按"平台已接入"过滤；后端 summary 按 `REAL_PLATFORM_IDS` 过滤 | 未接入平台若留有历史 LIVE 快照，UI 合计会含它、接口合计不含 | `repositories.py:960-971`；`overviewMetrics.ts:190-221`；`balances.py:285-286` |
| M3 | 中 | 8080 仍是旧代码：`/summary` 无 `accounts/checkin/generated_at/counts.total`，`/jobs` 无 `total`；源码已实现 | 本轮真实接口核验只覆盖旧口径 | `evidence/api_summary.json` vs `balances.py:367-393`；`api/jobs.py:200-206` |
| M4 | 中 | `counts.success/executed` 仍是全 operation 的 job 计数（BALANCE/VALIDATE/CHECKIN 混计），与新增 `checkin.*` 并存易误用；`executed` 不含 CANCELLED 而 `total` 含 | 任何按 `counts.success` 当"签到成功"的消费方都会算错 | `balances.py:212-234,390-401`；04:15 实测 17 = 10 BALANCE + 5 VALIDATE + 2 CHECKIN（另有 4 CANCELLED） |
| M5 | 中 | 未接入平台直接调签到：`_precheck` 不拦，返回 202 后由 executor 转 NEEDS_HUMAN，而不是 422/跳过码；前端已用 `isLive` 拦截 | 直接调 API 的调用方会先看到"已提交" | `api/jobs.py` `_precheck`；`services/executor.py` `UnsupportedOperation`；无 `PLATFORM_NOT_INTEGRATED` |
| L1 | 低 | `summarizeBalances.observedAt` 注释写"新鲜快照"，代码把过期快照也纳入取最大值 | "最近一次读取"可能来自过期快照（当前恰好是新鲜那条） | `overviewMetrics.ts:156,219-220` |
| L2 | 低 | `unit` 为空时聚合键为 `''`，缺 unit 的不同额度可能落进同一组 | 合计行可能混单位（当前 unit 均存在） | `overviewMetrics.ts:215` |
| L3 | 低 | 批量"全部签到"与单行签到可并发（`batchRunning` 只禁用批量按钮），依赖后端 dedup 兜底 | 极端情况下多一次请求 | `OverviewView.vue:397-420,539-559` |
| L4 | 低 | 归档账号标签本身是 `??-WorkBuddy-1`（数据脏），虽已从"需处理异常"排除，但历史异常提示里不可读 | 数据质量 | `evidence/api_summary.json` incidents；DB `acct-90a62214…` |

### G1 多时区细节（最需要总控裁决）

- 创建任务时：`jobs.py:39` 取账号排程的 timezone，`jobs.py:74` 用 `business_date(now_ts(), tz)` 落日期。
- 汇总时：`summary.py:31` 默认 `today_in(app.timezone)`（全局设置），`repositories.py:1116` 用 `WHERE j.business_date=?` 过滤。
- 前端：`OverviewView.vue:87-89` 用 summary 返回的单个 `business_date`，`stores/today.ts:40` 只拉这一天的任务。
- 结果：非 +08 账号的签到被记在它的本地日期，全局"今天"取不到 → 显示"还没签"并允许再点一次；成功率分母也被排除。当前 2 个账号都是 Asia/Shanghai，所以实测 2/2 正确，但这是**策略缺口不是实现细节**。

### G2 口径分叉细节

| 条件 | 前端分母（`bucketAccounts`） | 后端 `expected`（`_is_signable`） |
|---|---|---|
| 已登录 `auth_status=VALID` | **要求** | 不要求（过期也算"该签"，计入未运行） |
| `eligibility` | 排除 INELIGIBLE/INACTIVE | 排除 INELIGIBLE/INACTIVE |
| 启用排程 `schedule_enabled` | **不要求** | **要求** |
| 平台已接入 | 要求 `REAL_PLATFORM_IDS`（经 `isLive`） | 要求 `REAL_PLATFORM_IDS` |

当前 2 个账号都满足两边，恰好都是 2/2；只要出现"授权过期"或"无排程"账号，页面写 1/1、接口写 1/2（或反之），M21c 第 3 条要求的"数字一致"即被破坏。

## 三、实测数据（8080，04:07–04:10）

- `business_date=2026-12-17`（UTC 20:07Z = 本地 04:07，业务时区 Asia/Shanghai），正确。
- 今日 CHECKIN：2 条 SUCCESS（`acct-24f7…`、`acct-ce7c…`），与页面"2 / 2、0 个还没签"一致；失败/取消不计入。
- 余额：`acct-24f7…` = 2100，observed 19:39:12Z（37 分钟前，stale）；`acct-ce7c…` = 2300，observed 20:05:35Z（新鲜）→ 合计 4,400。
  - 页面：`可领积分合计 4,400`，副标题 `1 个快照超过 15 分钟未更新（合计仍含旧值）`，`最近一次读取：10 分钟前`。**过期值确实计入合计，但已明确标注**，与 M21c 约定一致。
- 旧接口的 `platform_totals[0].stale=false`（04:15 实测）与页面"1 个快照超过 15 分钟未更新"同时成立：旧代码只看最新一条 `observed_at`，单个账号过期会被掩盖；新源码已改为 `stale_accounts>0`（M3 部署后复验）。
- 异常：`需处理异常 0 / 0 件事要处理 / 另有 1 条历史异常不计入`；历史异常来自已归档账号 `acct-90a62214…`，未污染当前数字。
- 账号：`共 2 个账号`（接口只返回未归档；库内 18，16 归档）。
- 下次自动执行：`08:00 · 2026-12-17 · 约 4 小时后`（2 个启用排程 10:20、08:00，取最早）。
- 非法日期 `2026-13-01` → `422`；`mode=SIMULATION` → `422`；`/auth/sessions` 对 trae/qoder/minimax → `409 CONTRACT_NOT_VERIFIED`。
- 375px：`scrollW=375, clientW=375, overflow=false`；`consoleErrors=[]`。

## 四、通过项

1. "今日已签"按账号去重（失败重试后成功只算 1 个），不是按 job 行数。
2. 0/0 显示 `—`，不出现 NaN/undefined；金额千分位 `4,400`、null → `—`。
3. 过期快照计入但显式标注，且给出"最近一次读取"的相对时间。
4. 已停用账号不计入余额合计并单独计数；归档账号不计入账号列表、余额、今日任务、异常。
5. 历史异常（归档）从"需处理异常"剥离，单独提示。
6. 刷新/批量按钮请求期禁用；批量与单行均有提交流程；dedup 由后端兜底。
7. 默认业务日期正确；非法日期 422。
8. 未接入平台 `capabilities=[]`、`live_enabled=false`，前端 `isLive` 拦截签到，无编造数据（B 证据：`qa/evidence/m21/m21b-provider-truthfulness.md`）。
9. 登录响应、任务结果、`data/*.log` 未发现 token 明文（`accessToken/access_token/refresh_token/Bearer …/eyJ…` 均无命中）。
10. 窄屏无横向滚动；无 console 错误。

## 五、回归结果（含并行开发的瞬时红）

| 项 | 结果 | 证据 |
|---|---|---|
| 后端 `pytest -q` | **175 passed, exit 0**（04:16:43） | `qa/evidence/m21/pytest.txt` |
| 前端 `npm run build` | **exit 0，✓ built in 0.92s**（04:16） | `qa/evidence/m21/frontend-build.txt` |
| 前端 `npx vitest run` | **14 files / 139 tests passed**（04:16:46） | `qa/evidence/m21/frontend-vitest.txt` |

说明：04:16:46 的最终一轮为 175/139/构建绿。04:08:12 的同一轮 pytest 曾是 `3 failed, 172 passed`（`test_m21d_summary_audit.py` 的 204/200 状态码断言与一个 totals 断言），04:07:52 测试文件被修正后复跑全绿；更早 03:58 的构建也因子变量 `TS6133` 瞬时失败，04:02 起为绿。这些是并行开发的中间态，不作为缺陷计数，但说明**验收前需要一次冻结后的完整复跑**。

## 六、未验证

1. 新供应商 trae_cn/qoder_cn/minimax_cn 的真实登录与签到：实现未交付（409），无凭据；核查记录见 `qa/evidence/m21/m21b-provider-truthfulness.md`。
2. 未接入平台直接调 `/jobs/checkin` 的 202→NEEDS_HUMAN 实际行为：需新建账号，超出只读边界（仅代码路径判断）。
3. 归档账号数/总账号数在页面上的最终呈现：后端字段未部署、前端未接线。
4. 非 +08 时区账号的真实表现：需建账号/改排程，超出只读边界（G1 为代码级结论）。
5. 768/1024 断点与长列表：只实测 375/1440。

## 七、需总控立即处理的三件事

1. **冻结后再验收一次，并先部署 8080**：当前接口是旧代码（M3），`accounts/checkin/generated_at/counts.total`、`jobs.total` 在真实接口上看不到；请给重启窗口，我按新代码复跑真实数字。
2. **裁决并统一"今日已签"口径（G2 + M1）**：让前端直接消费 `summary.checkin` 与 `summary.accounts`（单一事实源），或把两端条件写成同一份契约测试；否则同一页会长期存在两套分母，归档数也继续不可见。
3. **定多时区策略（G1）**：要么总览明确只支持单一业务时区并移除账号级时区，要么按账号本地日期聚合（summary 返回每个账号的 local date/状态）。在加第一个非 +08 账号之前必须定，否则今日已签和成功率会直接错。

## 八、证据文件

`qa/evidence/m21/`：

- `overview-1440.png`、`overview-375.png`、`overview-dom.json`（M21c 落地后，04:07）
- `overview-1440-pre-m21c.png`、`overview-375-pre-m21c.png`、`overview-dom-pre-m21c.json`（改动前，03:59）
- `api_summary.json`、`api_accounts.json`、`api_jobs.json`、`api_platforms.json`、`api_balances.json`、`api_summary_2026-12-15.json`、`api_summary_2026-12-17.json`、`api_summary_2026-12-18.json`
- `derived-findings.json`（口径推导 + 409/422 探针）
- `pytest.txt`、`frontend-build.txt`、`frontend-vitest.txt`、`frontend-build-0358-transient-fail.txt`


## 九、后记（04:40，重启前新状态；不改变上文 04:16 的结论）

- 源码已新增 `trae_real.py` / `qoder_real.py` / `minimax_real.py` 与迁移 `004_m21_providers.sql`（04:36–04:38）；上文"新供应商实现未交付"仅指 8080 时点。
- **当前工作树不可启动**：`backend/app/api/jobs.py:58` 字符串未闭合（中文写成乱码 `"璇ュ钩鍙板皻鏈帴鍏ョ湡瀹炴帴鍙?, 422`，缺右引号），`backend/app/main.py:18` 导入即 `SyntaxError`。04:39 实跑 `pytest -q` = **23 failed / 88 passed / 96 errors**，错误全部源于此。修复并全绿前不得重启 8080。
- 迁移 004 首版（04:36）第 30 行有一个没有 `SET` 的重复 `UPDATE platforms`，且未更新 workbuddy 的 evidence；04:38 版已补 workbuddy=LIVE、未接入=NOT_INTEGRATED、人工=MANUAL_ONLY，方向正确。真库尚未应用（`platforms` 无 `login_methods_json` 列，8 行 evidence 仍 `SYNTHETIC`）。
- 待裁决：`REAL_PLATFORM_IDS` 现在含 `minimax_cn`，但 minimax 只有 `VALIDATE` 能力、`live_enabled` 被 004 置 1；前端 `isLive` 会把它当"可签到"，后端 `checkin.expected` 也可能把它计入分母。建议以 capabilities 是否含 `CHECKIN_CLAIM` 决定分母与按钮。
