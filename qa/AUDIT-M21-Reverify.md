# M21 首页总览复验（8080 新代码 + schema 4）

- 审计：额度审计（只读）
- 时点：2026-12-17 04:58–05:00 +08:00（UTC 20:58Z）
- 环境：`/health/ready` → `{"status":"ready","schema_version":4,"queue_heartbeat_at":"2026-12-16T20:58:03Z","live_enabled":true}`
- 前端来源：8080 静态产物（dist 构建 04:52:57；前端源码最大 mtime 04:52:45）
- 证据目录：`qa/evidence/m21/reverify/`
- 本轮只读：未改 `qa/` 以外任何文件，未重跑 build（避免写 `frontend/dist`）；回归数据沿用 04:54 同一份源码的日志

## 一、结论

**通过。三项主判定全部 PASS，0 FAIL。** 另有 1 条规则层遗留（F1，当前无数据可触发）与 5 条低优先级观察。

## 二、逐条判定

| # | 判定项 | 期望 | 实测 | 结论 | 证据 |
|---|---|---|---|---|---|
| C1a | 页面「今日已签」分子/分母 | = `checkin.signed/expected` | 页面 `今日已签 2 / 2`；API `signed=2, expected=2` | **PASS** | `overview-1440.png`、`summary.json` |
| C1b | 账号卡数字 | = `summary.accounts.*`：total 2、archived 16、disabled 0 | 页面 `共 2 个账号（另有 16 个归档）`；API `{total:2, enabled:2, archived:16, all:18, live:2, scheduled:2, disabled:0}` | **PASS** | `overview-1440.png`、`summary.json` |
| C2a | `counts.total == sum(by_state)` | 20 == 20 | `total=20, by_state={SUCCESS:20}` | **PASS** | `summary.json`、`derived.json` |
| C2b | `counts.executed == total - cancelled - expired` | 20 == 20-0-0 | `executed=20, cancelled=0, expired=0` | **PASS** | 同上 |
| C2c | `counts.success == by_state.SUCCESS` | 20 == 20 | `success=20` | **PASS** | 同上 |
| C3 | `/platforms` evidence 不再是 SYNTHETIC | 4 LIVE / 1 NOT_INTEGRATED / 3 MANUAL_ONLY | workbuddy/qoder/trae/minimax=`LIVE`；lobsterai=`NOT_INTEGRATED`；qwen_office/codearts_doer/doubao_work=`MANUAL_ONLY`；`/providers` 页面文本无 `SYNTHETIC` | **PASS** | `platforms.json`、`providers-1440.png`、`reverify-dom.json` |
| C4 | 375px 无横向溢出 | scrollW == clientW | `scrollW=375, clientW=375` | **PASS** | `overview-375.png`、`reverify-dom.json` |
| C5 | 归档账号不进 incidents | 归档账号 0 条 | `summary.incidents=[]`；仓库查询 `drift_events JOIN accounts WHERE a.archived_at IS NULL AND a.enabled=1`；单测 `test_incidents_ignore_resolved_and_archived_accounts`；库内 `drift_events` 0 行、归档账号 16 个 | **PASS** | `derived.json`、`repositories.py:drift_events_for_summary` |
| C6 | `platform_totals` 合计 4400 且 stale 正确 | 4400、stale=true、2 个过期 | `{remaining:"4400", accounts:2, stale:true, stale_accounts:2, observed_at:"2026-12-16T20:34:54Z"}`；两账号快照 20:28:33Z / 20:34:54Z，距 20:58 均 >15 分钟；页面 `2 个快照超过 15 分钟未更新（合计仍含旧值）` | **PASS** | `balances.json`、`summary.json`、`overview-1440.png` |

## 三、实测原始值（摘要）

- `business_date=2026-12-17`、`timezone=Asia/Shanghai`、`generated_at=2026-12-16T20:58:19Z`、`next_run_at=2026-12-17T00:00:00Z`
- `checkin={expected:2, signed:2, success:2, already:0, failed:0, pending:0, ineligible:0, cancelled:0, not_run:0, need_login:0, by_state:{SUCCESS:2}, success_rate:1.0, failure_rate:0.0, checked:2}`
- `counts={executed:20, success:20, already:0, need_human:0, failed:0, ineligible:0, inactive:0, cancelled:0, expired:0, pending:0, total:20, by_state:{SUCCESS:20}, checkin_success_accounts:2}`
- `/jobs?date=2026-12-17`：`total=25`，`BALANCE/SUCCESS 14`、`CHECKIN/SUCCESS 2`、`VALIDATE/SUCCESS 5`、`VALIDATE/CANCELLED 4`
- 余额：`acct-24f7…=2100`（20:28:33Z，stale）、`acct-ce7c…=2300`（20:34:54Z，stale）
- 平台能力：workbuddy 全四项；qoder/trae 三项（无 BALANCE_READ）；minimax 仅 `VALIDATE`；人工三平台 `MANUAL_ONLY`；lobsterai `[]`
- 登录方式：workbuddy `["QR"]`、qoder `["PAT","IMPORT"]`、trae `["IMPORT"]`、minimax `["IMPORT"]`
- 页面其余：`可领积分合计 4,400`、`需处理异常 0`、`下次自动执行 08:00`、`consoleErrors=[]`、`/providers` minimax 显示「已接入 / 仅查询」

## 四、规则层遗留（非本次 FAIL）

**F1 `checkin.expected` 分母仍按平台名单而不是能力判定**

- 位置：`backend/app/services/balances.py` `_is_signable()` → `_is_real_platform()` → `REAL_PLATFORM_IDS`（含 `minimax_cn`）。
- 期望：只有 capabilities 含 `CHECKIN_CLAIM` 的账号进分母（此前预登记规则）。
- 实际：MiniMax 只有 `VALIDATE`、没有 `CHECKIN_CLAIM`；若给它建一个启用排程，`expected` 会 +1，而它永远无法自动签到。
- 现无法复现：库内 0 个 MiniMax 账号，当前 `expected` 只含 2 个 WorkBuddy 账号。
- 建议：`_is_signable` 改为按平台 capabilities 判定，或把 `minimax_cn` 从 `REAL_PLATFORM_IDS` 中拆出（保留 VALIDATE 适配器但不算可签到平台）。

## 五、低优先级观察（不判 FAIL）

1. **L1 相对时间向上取整**：05:00 距 08:00 为 3 小时，页面写「约 4 小时后」（`Math.ceil`）。建议 `round` 或写具体时分。
2. **L2 incidents 当前为 0**：库内 `drift_events` 0 行，所以「归档过滤」只能用代码与单测证明，无真实事件可演示；`summary.incidents` 只来自 drift（不包含 FAILED job），与 04:16 报告中「另有 1 条历史异常」的旧库状态不同，属数据变化不是回归。
3. **L3 两个 total 同名不同口径**：`counts.total=20`（仅未归档账号的 job）与 `/jobs.total=25`（该日全部 job，含归档账号的 5 条）。建议文档注明或改名 `active_total`。
4. **L4 详情页不显示归档数**：WorkBuddy 详情页写「账号总数 2 / 共 2 个账号」，不显示 16 个归档；总览已显示。两页并看会疑惑。
5. **L5 供应商页「已配置 1」**：4 个平台 `live_enabled=1`，页头「已配置 1」；若「已配置」指绑定账号的平台数则没问题，建议文案说明。

## 六、未验证

1. 新供应商端到端登录/签到：未做写操作（会建 auth_session/账号），依赖总控 `scripts/smoke_m21.py` 23/23、`--probe-imports` 30/30。
2. F1 真实触发：需要 1 个 MiniMax 账号 + 启用排程（越界）。
3. 768/1024 断点；长列表分页。
4. 归档 incidents 过滤的真实事件演示（当前无 drift 数据）。

## 七、证据文件

- 接口：`health.json`、`summary.json`、`platforms.json`、`accounts.json`、`jobs.json`、`balances.json`、`derived.json`
- 页面：`overview-1440.png`、`overview-375.png`、`providers-1440.png`、`provider-workbuddy-1440.png`、`reverify-dom.json`
- 回归（04:54 同源码）：`pytest.txt`（212 passed）、`frontend-build.txt`（exit 0）、`frontend-vitest.txt`（15 files / 151 tests）


## 八、追加复验（05:11 重启后）：F1 与 G1 排程业务日

复验时点 2026-12-17 05:14 +08:00；8080 重启后 `/health/ready` → `{"status":"ready","schema_version":4,"queue_heartbeat_at":"2026-12-16T21:14:28Z","live_enabled":true}`。证据：`postfix-*.json`、`pytest-targeted-f1-g1.txt`、`pytest-postfix.txt`。

### F1 可签到改为按能力判定 —— **PASS**

- 代码：`backend/app/services/balances.py:198-216`，`_is_signable` 在原有 enabled / 非 manual / 真实平台 / 有排程 / 非 ineligible 之后新增
  `if "CHECKIN_CLAIM" not in capabilities(row["platform_id"]): return False`（第 214 行）。`REAL_PLATFORM_IDS` 只保留“是否已验证平台”的含义，不再决定可签到。
- 单测：`tests/unit/test_signability.py` 5 条全部通过——MiniMax 为 False；workbuddy/qoder/trae 为 True；lobsterai 与人工平台为 False；disabled / 无排程 / INELIGIBLE / INACTIVE 为 False；`UNKNOWN`（过期登录态）仍为 True。
- 实测：`checkin.expected=2, signed=2`，与修复前一致；`minimax_cn` 的 capabilities 仍为 `["VALIDATE"]`。
- 限制（如实说明）：线上 0 个 MiniMax 账号，无法用真实数据演示“MiniMax 不进分母”；结论由代码路径 + 单测断言（显式 `_is_signable(_row("minimax_cn")) is False`）支撑，符合“不用造账号”的复验方式。

### G1 排程任务业务日 —— **PASS**

- 代码：`backend/app/services/scheduler.py:60` 读全局 `app.timezone`；`:71` 用 `business_date(current, global_tz)` 生成 `job.business_date`；`:72` 的 `local_date` 只用于 `:77-79 window_bounds()` 与 `:80-81 local_dt`，即账号时区只决定窗口在它本地日内的开闭；`:95` 写入 `business_date=date_str`。
- 测试：`tests/integration/test_summary_contract.py:155-189`，xfail 已移除（文件内已无 xfail）。钉住 `2026-12-17T20:00Z`，先断言洛杉矶仍是 12-17、上海已是 12-18，再调用 `scan_schedules(now=pinned)`，最后断言 `jobs.business_date == "2026-12-18"`。
- 实跑：定向 6 passed（5 条 signability + 1 条 scheduler）；全量 `pytest -q` **222 passed**（05:14，36.05s，exit 0）。
- 限制：线上无洛杉矶时区账号，未做真实排程落库的端到端验证；结论来自代码 + 集成测试。

### live / scheduled 口径 —— **PASS（以测试为准）**

- 线上：`accounts={total:2, enabled:2, archived:16, all:18, live:2, scheduled:2, disabled:0}`。
- `tests/contract/test_m21d_summary_audit.py:135-136` 用计算出的 `live_count` / `expected` 断言 `live` / `scheduled`；种子 8 个真实平台启用账号、6 个可签到子集，差集即不可签到平台账号。当前工作台 2 个账号同时满足 live 与 scheduled，故二者相等。

### 重启后线上值与恒等式

- `checkin={expected:2, signed:2, success:2, need_login:0, checked:2, by_state:{SUCCESS:2}}`
- `counts={executed:23, success:23, total:23, by_state:{SUCCESS:23}}`；三条恒等式仍全 true（23=23、23=23-0-0、23=SUCCESS 23）
- `/jobs?date=2026-12-17`：`total=28` = 17 BALANCE + 2 CHECKIN + 5 VALIDATE + 4 CANCELLED（含归档账号的 5 条；`counts` 只统计未归档账号，故 23 与 28 属口径差，见 L3）
- `evidence` 仍为 4 LIVE + 1 NOT_INTEGRATED + 3 MANUAL_ONLY

### 追加判定汇总

| 项 | 结论 |
|---|---|
| F1 能力判定 | **PASS** |
| G1 排程业务日 | **PASS** |
| live/scheduled 口径 | **PASS** |
| 本次新增 FAIL | **0** |

L1（`next_run_at` 向上取整）等低优先级观察不变，不影响本次追加判定。


## 九、重启降级修复复验（M21f，05:26 重启后）

复验时点 2026-12-17 05:30 +08:00。`/health/ready` → `{"status":"ready","schema_version":4,"queue_heartbeat_at":"2026-12-16T21:28:36Z","live_enabled":true}`。证据：`m21f-health.json`、`m21f-platforms.json`、`m21f-platform-view.json`、`m21f-checks.json`、`m21f-dom.json`、`m21f-*.png`、`pytest-m21f.txt`。

### 修复点核对 —— PASS

- `backend/app/db/migrate.py:33`：`integrated = bool(platform["capabilities"]) and not platform["manual_only"]`。
- `:53`：`live_enabled` 写入 `1 if integrated else 0`，不再有“只有 workbuddy_cn 为 1”的硬编码名单。
- `backend/app/migrations/001_init.sql:89`：`mode TEXT NOT NULL CHECK (mode IN ('LIVE'))`，只保留 LIVE。
- 契约已同步：`CONTRACT.md:253` 与 `dispatch/M21-provider-contract.md:29` 均把三个人工平台列为「人工记账 / MANUAL_ONLY / login_methods 空 / live=false」，并写明与「未接入」是两类、前端两者都禁用添加账号。

### 重启后开关保持 —— PASS（副本上模拟第二次启动）

没有重启服务（只读审计边界），改用等价做法：把 `data/hub.db` 复制到临时目录，在副本上连续执行 `_sync_platforms` 两次。结果：

- `ONCE_EQUALS_TWICE = True`、`STABLE = True`（第二次执行后 8 行的 live_enabled / evidence / capability_json 与执行前完全一致）；
- 副本执行后的值与线上现值逐行相同：workbuddy/qoder/trae/minimax = `1 / LIVE`，lobsterai = `0 / NOT_INTEGRATED / []`，人工三平台 = `0 / MANUAL_ONLY / ["MANUAL_ONLY"]`。
- 结论：同步函数只依赖 manifest，重复启动不再改写已接入平台的开关；05:26 重启后线上值也确实是 4 个 live=true。

### `/platforms` 实测 —— PASS（8/8）

| 平台 | live_enabled | evidence | capabilities | login_methods | manual_only |
|---|---|---|---|---|---|
| workbuddy_cn | true | LIVE | BALANCE_READ,CHECKIN_STATUS,CHECKIN_CLAIM,VALIDATE | QR | false |
| qoder_cn | true | LIVE | CHECKIN_STATUS,CHECKIN_CLAIM,VALIDATE | PAT, IMPORT | false |
| trae_cn | true | LIVE | CHECKIN_STATUS,CHECKIN_CLAIM,VALIDATE | IMPORT | false |
| minimax_cn | true | LIVE | VALIDATE | IMPORT | false |
| lobsterai | false | NOT_INTEGRATED | [] | [] | false |
| qwen_office | false | MANUAL_ONLY | ["MANUAL_ONLY"] | [] | true |
| codearts_doer | false | MANUAL_ONLY | ["MANUAL_ONLY"] | [] | true |
| doubao_work | false | MANUAL_ONLY | ["MANUAL_ONLY"] | [] | true |

`m21f-checks.json` 的 8 项断言（live 开关、evidence、login_methods、能力与 manual_only 的推导关系）全部 `true`。

### 页面三处一致 —— PASS

- **供应商卡片**：Qoder / Trae / MiniMax 均为「已接入」，MiniMax 另标「仅查询」；WorkBuddy 为「已绑定」且显示「今日已签 2/2 / 授权 CLI 登录态」；LobsterAI「尚未接入」；三个人工平台卡片为「尚未接入」——与契约一致（前端对未接入与人工都禁用添加账号，人工的具体差异在详情页说明）。
- **详情页登录方式**：Qoder「访问令牌（PAT）/ 导入登录态」；Trae「导入登录态」；MiniMax「导入登录态」；千问「尚未接入」，并显示「该平台仅人工，系统不创建自动账号：按钮已禁用，不会发起 422 请求」。
- **添加账号可用性**：Qoder / Trae / MiniMax 的「添加账号」按钮均 `disabled=false`（可点，各 2 个同文案按钮）；千问的按钮 `disabled=true`（禁用，符合“人工平台不发 422”）。
- MiniMax 详情页今日签到为「— 该平台不支持签到」，与 `capabilities=["VALIDATE"]` 自洽。
- 页面无 `SYNTHETIC` 文本，`consoleErrors=[]`。

### 回归

- 全量 `pytest -q`：**222 passed**（05:30，40.88s，exit 0）。
- `scripts/smoke_m21.py` 23/23 未由我独立重跑：该脚本会写账号/任务，超出只读边界；以其结果作为总控侧证据，本次只核对它与页面/API 的结论是否一致。

### 本节判定汇总

| 项 | 结论 |
|---|---|
| 重启不再降级（同步函数幂等） | **PASS** |
| `/platforms` 8 行开关与能力 | **PASS** |
| 卡片 / 登录方式 / 添加账号三处一致 | **PASS** |
| `001_init.sql` mode=CHECK(LIVE) | **PASS** |
| 本次新增 FAIL | **0** |

备注：卡片对「人工记账」与「未接入」都用「尚未接入」徽标，差异只在详情页文字；这与 M21-provider-contract §1 的“前端两者都禁用添加账号”一致，但若产品希望卡片层面区分，可再议。
