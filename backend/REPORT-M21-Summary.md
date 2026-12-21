# M21 后端2：首页总览/汇总接口计算口径审计与修复

日期：2026-12-17（Asia/Shanghai）
范围：`GET /api/v1/summary`、`GET /api/v1/jobs` 列表/分页。
边界遵守：只改 `backend/app/services/balances.py`（summary 相关）、`backend/app/db/repositories.py`（仅新增只读聚合）、`backend/app/api/jobs.py`（仅列表读取）、`tests/**`、本报告。未改 adapters、scheduler、executor、auth/accounts、迁移、前端、qa、docs、根文档；未写 `data/hub.db`、未重启 8080。

**第二轮边界收口（G2/M1/M4/B1–B3/E 裁定后）**：额度后端正在改 `balances.py` 以接入三个新平台的 usage 余额口径，为避免双写，后续不再修改 `app/services/balances.py`、`app/api/jobs.py`、`app/db/repositories.py`、`app/adapters/**`、`app/api/auth*`。summary 的响应组装迁到新文件 `app/services/summary.py`，`app/api/summary.py` 只负责取时区并调用它；本轮新增测试放 `tests/integration/test_summary_contract.py`。第一轮对 balances/jobs/repositories 的修改保留，但余额写入口径归额度后端统一维护。

## 1. 结论先说

1. 原 `summary` 的 `counts` 是**任务条数**，不是账号数：同一天一个账号的多次重试/余额/校验会重复计数；`CANCELLED` 既不在 `executed` 也不在 `pending`，被静默丢弃；已归档账号的任务仍被算进去。
2. 原 `summary` 根本没有「账号总数 / 启用 / 归档」「今日已签到 / 应签到」「成功率」这些页面数字，前端只能拿 `/accounts` + `/jobs` 自己二次聚合；`/jobs` 又被前端截断到 5 页 × 100 条，任务多时「已签到」会少算。
3. `platform_totals` 取的是所有未归档账号的最新快照：包含停用账号、未接入平台、以及超过 TTL 的旧快照；按 `platform_id` 分组，同一平台若出现两个单位会被加在一起。`stale` 只看平台内最新的一条，不能代表整个合计已过期。
4. `incidents` 会返回已归档账号的异常，且任务类异常的 `account_id` 恒为 `null`；已被后续成功任务解决的 `AUTH_REQUIRED/NEEDS_HUMAN` 仍会出现。
5. `GET /jobs` 没有 `total`；`date` 只做了字符串拼接，非法日期静默返回空列表而不是 422。
6. 修复后：summary 新增 `generated_at`、`accounts`（含 `disabled`）、`checkin`（`expected/checked/need_login`）与 `checkin_today`，`counts` 补齐 `failed/ineligible/inactive/cancelled/expired/total/checkin_success_accounts` 并满足 `total = executed + pending + cancelled = sum(by_state)`，`platform_totals` 过滤并逐单位合计、逐账号标过期，`incidents` 过滤归档/已解决；`/jobs` 增加与过滤条件一致的 `total` 并校验 `date`。最终全库 **222 passed 全绿**（summary 相关 18 条）。
7. **04:45 已重启 8080（schema 4）到新代码，线上 summary 即本报告口径。**

   **04:45 重启后线上实测一致**：`accounts{total:2, archived:16, disabled:0}`、`checkin{expected:2, signed:2, checked:2, need_login:0}`、`counts{executed:20, total:20, by_state:{SUCCESS:20}}`、`incidents=[]`、`platform_totals{remaining:4400, stale:true, stale_accounts:2}`，`generated_at=2026-12-16T20:58:44Z`；不再存在「8080 跑旧代码」的情况。下方第 3 节「修复后」数字也以这次线上实测为准。

## 2. 逐字段口径表

### 2.1 `GET /api/v1/summary`

| 字段 | 旧口径 | 新口径 | 选择理由 / 对页面的影响 |
|---|---|---|---|
| `accounts.total` | 不存在 | **未归档账号数** | 页面「总账号数」应与 `/accounts` 列表一致；归档账号单独放 `archived`，历史总数放 `all`，避免把归档混进当前总数。 |
| `accounts.enabled` | 不存在 | 未归档且 `enabled=1` | 停用账号仍可被查询，但不应算「可用」；页面「启用数」直接用它。 |
| `accounts.disabled` | 不存在 | 未归档且 `enabled=0`（= `total - enabled`） | M1 裁定：前端显示「共 X 个账号（另有 Y 个归档）」，停用数单独可见。 |
| `accounts.archived` / `all` | 不存在 | 归档数 / 全部历史行数 | 让页面能说明「2 个当前 / 16 个已归档」，而不是二选一。 |
| `accounts.live` | 不存在 | **启用 + 非仅人工 + 真实接入平台**的账号数（不看签到能力） | 只回答「有多少账号接了真平台」；种子数据为 **8**（workbuddy/qoder/trae/minimax 各 2）。 |
| `accounts.scheduled` | 不存在 | 可签到子集 = **`checkin.expected`**：在 `live` 基础上再要求平台有 `CHECKIN_CLAIM`、调度启用、资格非 INELIGIBLE/INACTIVE | 种子数据为 **6**：8 个 live 里 2 个 MiniMax 账号只有 `VALIDATE`、不能自动签到，所以不进分母。恒等式 **`scheduled <= live`**，差额 = 「接了但只能人工签到」的平台账号；页面「应签到」只用 `scheduled`/`checkin.expected`，不要拿 `live` 当分母。 |
| `counts.executed/success/already/need_human/by_state` | 当天全部任务（含归档账号、含 BALANCE/VALIDATE），契约公式 | **保持任务级口径**，但排除已归档账号；`executed` = 全部终态（含 EXPIRED），`CANCELLED` 不算执行过 | 契约明确 `executed` 是任务状态求和，不能偷换成账号数；归档账号当天任务不再进首页，任务历史仍在 `/jobs`。总控裁定 A：CANCELLED 没执行就取消，不进 executed；EXPIRED 是执行后的终态，进 executed。 |
| `counts.expired` | 不存在；EXPIRED 既不在 executed 也不在 pending | `executed` 的子集，单列 EXPIRED | 单列后页面能解释「其中 1 条过期」，同时 executed 不丢状态。 |
| `counts.checkin_success_accounts` | 不存在 | = `checkin.checked` | M4/B1：给消费方一个明确字段，避免把任务条数当账号数。 |
| `counts.failed` | 不存在 | FAILED+DRIFT+NEEDS_HUMAN+AUTH_REQUIRED（**都是 `executed` 的子集**） | 原来只暴露 `need_human`，失败类任务没有汇总；`NEEDS_HUMAN` 同时计入 `need_human` 和 `failed`（不是成功）。`EXPIRED` 单列，见下一行。 |
| `counts.ineligible/inactive/cancelled/total` | 不存在；CANCELLED 被丢弃 | 原样补出；`total = executed + pending + cancelled = by_state 之和` | 不再有状态消失在页面上，取消/排队/过期都能被页面解释。 |
| `checkin.expected` | 不存在（前端自己算） | 启用 + 真实接入 + **平台有 `CHECKIN_CLAIM`** + 非仅人工 + **调度启用** + 资格非 INELIGIBLE/INACTIVE 的未归档账号 | 「应签到」= 系统今天真会/应该自动签的账号。没有调度、未接入、停用、归档的不进分母；登录过期**仍留在分母**（用户还有活要干），用 `need_login` 标出。MiniMax 降级为仅 `VALIDATE` 后没有签到能力，其账号不计入。 |
| `checkin.signed` | 不存在 | 上述账号中，当天 **最新一条** CHECKIN 为 `SUCCESS`/`ALREADY` 的数量 | 按账号去重：先失败后成功的重试算 1 个账号，不是 2 个；`ALREADY` 算已签。保留旧名仅作兼容。 |
| `checkin.checked` | 不存在 | 与 `checkin.signed` 同值；G2 裁定的正式字段 | 前端「今日已签 x/y」读 `expected / checked / need_login`，不再自己从 jobs 拼。 |
| `checkin_today` | 不存在 | `{eligible_accounts, checked_accounts, unchecked_accounts, need_login_accounts}` | B1 要求的账号维度视图；数字与 `checkin.*` 同源，不重复聚合。`unchecked_accounts` = 未签总数（含失败/未运行），页面可按需再细分。 |
| `checkin.by_state` | 不存在 | 上述账号最新 CHECKIN 状态分布 | 页面可解释「2/5，1 个待登录，2 个失败」而不必再拉任务列表。 |
| `checkin.failed/pending/ineligible/cancelled/not_run/need_login` | 不存在 | 同为按账号的互斥分类（`need_login` 是诊断叠加项） | `not_run` = 应签但今天完全没有 CHECKIN 任务；`pending` = 排队/运行/等窗口。 |
| `checkin.success_rate/failure_rate` | 不存在 | `success_rate = checked/expected`，`failure_rate = 1 - success_rate`，**expected=0 时都返回 `null`** | C 裁定：分母是应签到账号全集，未登录/未运行也留在分母，所以未签部分自然体现为失败率；`NEEDS_HUMAN` 的账号没有 checked，仍计入失败。 |
| `business_date` / `timezone` | 默认全局时区今日；显式 date 原样 | 不变（契约 5.9） | 默认仍取 `app.timezone`；E 裁定后任务写入侧也使用**全局业务时区**，账号时区只决定排程窗口；summary 始终按 `business_date` 列统计。`api/jobs.py` 与 `scheduler.py` 均已落地，见 2.3。 |
| `generated_at` | 不存在 | 本次计算的服务端 UTC 时间 | `platform_totals.observed_at` 是余额读取时间，不是「现在」；两者分开，前端才能显示「数字于 X 读取 / 页面于 Y 计算」。 |
| `next_run_at` | 所有启用调度（含停用账号排除） | 不变 | 与 scheduler 使用同一 `list_enabled_schedules`，不制造第二套调度口径。 |
| `platform_totals.platform_id/unit/remaining` | 所有未归档账号最新快照，按 platform 分组 | 只含**启用 + 未归档 + 真实接入平台**的最新 LIVE 快照；按 `(platform_id, unit)` 分组，单位不同绝不相加 | 停用账号的冻结余额不算当前；未接入平台即使有历史行也不冒充真实余额；多币种不再被误加。 |
| `platform_totals.completeness` | 任一非 EXACT 即 PARTIAL，但仍只把 EXACT 计入 | 不变（只有 EXACT 的 `remaining` 计入，其余置 PARTIAL） | 宁可显示 PARTIAL 也不把不完整值当精确合计。 |
| `platform_totals.stale` | 平台内**最新**一条超过 900s | 平台内**任一**账号快照超过 900s | 合计里混了旧值，整个合计就应标旧；新增 `stale_accounts` 给出具体几个账号旧。 |
| `platform_totals.observed_at` | 平台内最新一条的时间 | 不变 | 它表示最近一次成功读取，不是页面刷新时间。 |
| `incidents`（DRIFT） | 所有 drift 事件 | 只含启用且未归档账号 | 归档账号的历史漂移不再占用首页异常数。 |
| `incidents`（AUTH_REQUIRED/NEEDS_HUMAN） | 近 7 天所有此类任务，`account_id=null`，已解决也出现 | 每个 `(账号, 操作)` **只取最新任务**，排除归档/停用账号，`account_id` 填真实账号 | 后续成功即视为已解决；前端能按 id 正确定位账号，不再靠 label 猜。 |
| `incidents`（EXPIRY） | 任意快照里 3 天内到期的 bucket | 只取每个账号**最新 LIVE 快照**的 bucket，排除归档/停用 | 旧快照里的额度包可能已不存在，不能重复报。 |

### 2.2 `GET /api/v1/jobs`

| 项 | 旧 | 新 | 说明 |
|---|---|---|---|
| `total` | 不存在 | 过滤后的总行数（忽略 cursor/limit） | 与逐页 items 求和一致；分页不再只能靠「没有 next_cursor」猜总数。 |
| 排序稳定性 | `created_at DESC, id DESC`，cursor 用 `created_at:id` | 不变 | 已验证同一秒内多条任务不会重复/漏页。 |
| `state` 过滤 | 已实现 | 不变（`total` 使用同一 WHERE） | 补了测试，确保 total 与 state 过滤一致。 |
| `date` 校验 | 非法日期静默 200 + 空列表 | 非法日期 422 `VALIDATION_ERROR` | 避免前端把「日期写错」显示成「今天没有任务」。 |

### 2.3 时区边界

- `business_date` 默认取全局 `app.timezone` 的今天（契约 5.9），**不是 UTC 日期**。
- E 裁定：任务写入侧也应使用**全局业务时区**生成 `business_date`，账号时区只决定排程窗口；历史数据不迁移。summary/checkin 始终按 `business_date` 列聚合，跨日不会把 23:59 的任务算到第二天。
- 当前状态：`api/jobs.py` 的 CHECKIN/BALANCE 在 04:39、`scheduler.py` 在 05:01 都已改用全局 `app.timezone` 生成 `business_date`，账号时区只用于排程窗口。
- 测试：`test_created_checkin_business_date_uses_global_timezone` 锁手工任务；`test_scheduler_uses_global_business_date` 用固定时刻（洛杉矶仍是 12-17、上海已是 12-18）锁排程任务必须归属 12-18，两条都通过。
- `test_summary_default_date_is_global_timezone_today` 锁定 summary 默认日期取全局设置时区；`test_summary_business_date_uses_account_local_label` 锁定显式日期只按 `business_date` 列归属。
- `test_summary_default_date_is_global_timezone_today` 锁定 summary 默认日期取全局设置时区；`test_summary_business_date_uses_account_local_label` 锁定显式日期只按 `business_date` 列归属。

## 3. 真实库前后对比（修复前 vs 04:45 重启后线上）

数据来源：修复前数字取自 `data/hub.db` 只读副本（计算于 `2026-12-16T20:13Z`）；修复后数字取自 **04:45 重启后的线上 8080 `GET /api/v1/summary`**（实测于 `2026-12-16T20:58:44Z`，`today=2026-12-17` Asia/Shanghai）。原库未被本任务写入；重启由总控完成。

| 数字 | 修复前 | 修复后 | 原因 |
|---|---|---|---|
| 账号 | 无字段；`/accounts` 返回 2 | `total=2, enabled=2, disabled=0, archived=16, all=18, live=2, scheduled=2` | 18 行账号里 16 个已归档，旧接口没有汇总，页面只能自己数；新口径当前总数只算 2，归档与停用单列。 |
| 今日已签到 / 应签到 | 无字段（前端自己数） | **2 / 2**（`checkin.expected=2, checked=2, need_login=0`） | 两个未归档 workbuddy 账号调度启用、真实接入、已登录；最新 CHECKIN 都是 SUCCESS。`counts.checkin_success_accounts=2` 与账号口径一致，不再和 20 条任务混淆。 |
| 成功率 / 失败率 | 无 | **1.0 / 0.0** | C 口径：`checked/expected = 2/2`，`failure = 1 - success = 0`。 |
| `counts.executed` / `success` | 16 / 16 | **20 / 20** | 旧值把 1 条已归档账号的 SUCCESS 任务算进来了；修复后排除归档。线上重启后又产生任务，故为 20。 |
| `counts.total` | 无（raw 20 条：16 SUCCESS + 4 CANCELLED） | **20** | 原 4 条 CANCELLED 属于归档账号；新口径 `total = executed + pending + cancelled = sum(by_state)`，线上当前全部 SUCCESS。 |
| `counts.failed/need_human` | 0 / 0 | 0 / 0 | 今日无失败。 |
| `platform_totals` | `remaining=4400, stale=true, accounts=2` | `remaining=4400, stale=true, stale_accounts=2, accounts=2` | 数值一致；现在能明确「2 个快照都超过 15 分钟」，而不是只给一个笼统的 stale。 |
| 余额读取时间 vs 计算时间 | 只有 `observed_at=2026-12-16T19:39:12Z`，容易被当成「现在」 | `observed_at=2026-12-16T20:34:54Z` 与 `generated_at=2026-12-16T20:58:44Z` 分开返回 | 页面必须分别显示「余额读取于 20:34」和「本次计算于 20:58」，不能把旧快照当实时值。 |
| `incidents` | 1 条：已归档账号的 AUTH_REQUIRED，`account_id=null` | **0 条** | 该账号已归档，且异常应只报当前账号；不再污染首页待办。 |
| `GET /jobs` | 无 `total` | `total` 与过滤后实际条数一致 | 新测试覆盖 state 过滤 + 3 页分页。 |

说明：任务里举例的「3/8 → 3/5」在本库没有对应数据（本库只有 2 个在用账号）。同样的口径变化在测试库里可复现：10 个种子账号中只有 2 个 workbuddy 账号满足「真实接入 + 调度启用」，所以 10 → 2；若把其中一个归档，立即变成 1。

## 4. 前端二次计算：现状与点名

审计时前端2 已在改 `OverviewView.vue` / `components/overview/overviewMetrics.ts`，所以按**当前代码**点名，不引用已删除的旧实现：

1. `overviewMetrics.ts:bucketAccounts` 的 `checkinable` 分母 = 启用 + 已接入 + 非人工 + **`auth_status=VALID`** + 资格非 INELIGIBLE/INACTIVE。G2 已裁定：后端 `checkin.expected` **不要求已登录**（登录过期的账号仍算「应签」并计入 `need_login`）。前端应直接读 `checkin.expected / checkin.checked / checkin.need_login`，不要再自己算；本库两个账号都是 VALID，暂时看不出差异，登录一过期就会分叉。
2. `stores/today.ts:39` 最多拉 5 页 × 100 = 500 条任务，再在 `checkinByAccount` 里取每账号最新 CHECKIN。本库 20 条任务没问题；任务多的日子会静默漏账号，导致「已签到」偏少。**建议改用 `summary.checkin`，不要再从 `/jobs` 全量推断**。
3. `OverviewView.vue:274` 的 `updatedAt` 是本机请求完成时间，`overviewMetrics` 的 `observedAt` 才是余额读取时间；页面目前在用前者说「更新于 X」。后端已提供 `generated_at`，建议页面显示「页面计算于 generated_at，余额读取于 observed_at」，避免把旧快照当实时值。
4. `summarizeBalances` 已按单位分组、只计启用账号、过期快照计入但 `staleCount` 标注——与后端新口径一致，可以保留；它拿的是 `/balances` 而非 summary，两边口径现在是同一套。若以后要「只信一个接口」，可直接用 `summary.platform_totals`。
5. `splitIncidents` 按账号 id/label 把归档异常分出去，属于防御性处理；后端修复后已不再下发归档账号异常，前端这段可保留但不再是必需。旧实现用 `account_label` 匹配在「新账号复用旧 label」时会误判，后端现在填真实 `account_id`，建议优先按 id。
6. `bucketAccounts.total = accounts.length` 与后端 `accounts.total`（未归档）一致；`archived` 由后端新增，前端无需再从 `/accounts` 推断归档数。

## 5. 业务定义（总控已裁定，summary 侧以此为准）

1. **「应签到」包含待登录账号**（A 已确认）。条件：启用 + 平台已接入 + 非人工 + **有启用排程** + 有资格；`auth_status != VALID` 仍留在分母，单列 `checkin.need_login`。
2. **必须有启用调度**（B 已确认）。没有排程的账号系统不会自动签，不进分母。
3. **`NEEDS_HUMAN` 算失败**（C 已确认）。`success_rate = checked / expected`，`failure_rate = 1 - success_rate`；`NEEDS_HUMAN` 的账号没有 checked，因此算在失败部分，同时 `checkin.failed` / `counts.need_human` 单列。`expected=0` 时两个 rate 返回 `null`。
4. **过期快照计入但标注**（D 已确认）。`stale` 平台级 + `stale_accounts` 数量同时给；前端文案用「N 个快照超过 15 分钟未更新（合计仍含旧值）」。
5. **单一业务时区**（E 已确认）。`job.business_date` 一律用全局设置时区（Asia/Shanghai）的 today，账号时区只影响排程窗口与展示；历史数据不迁移。summary 继续按 `business_date` 列统计。`api/jobs.py`（04:39）与 `scheduler.py`（05:01）都已落地全局时区，见 2.3。
6. **`counts` 是任务计数，不是账号数**（M4 已确认）。BALANCE/VALIDATE/CHECKIN 混计；账号维度用 `checkin` / `checkin_today` / `counts.checkin_success_accounts`。
7. **`accounts.live` 与 `accounts.scheduled` 语义分开**（F1 能力判定）。`live` = 启用 + 非人工 + 真实接入平台（不看签到能力），种子 8；`scheduled` = 可签到子集 ≡ `checkin.expected`，种子 6（2 个 MiniMax 只有 `VALIDATE`）。因此 `scheduled <= live`，差额是「接了但只能人工签到」的平台账号；页面分母只能用 `scheduled`。

   任务计数书面定义（与 `by_state` 恒等）：

   - `total` = 当天该业务日、**未归档账号**的全部任务数 = `by_state` 各状态之和。
   - `pending` = `QUEUED/RUNNING/RECONCILE/RETRY_WAIT/WAIT_WINDOW` 的任务数。
   - `cancelled` = `CANCELLED` 的任务数；取消是没执行就取消，**不算 executed**。
   - `executed` = `total - pending - cancelled`，即所有终态（**含 EXPIRED**）。
   - `success` / `already` / `need_human` / `failed` / `ineligible` / `inactive` / `expired` 都是 `executed` 的子集；`failed = FAILED + DRIFT + NEEDS_HUMAN + AUTH_REQUIRED`（EXPIRED 单列）。
   - 恒等式：`total = executed + pending + cancelled`，且 `total = sum(by_state.values())`；`executed = success + already + failed + expired + ineligible + inactive`。
   - 代码在 `app/services/summary.py:_counts` 用同一份 `by_state` 一次算出，避免 `executed` 与 `by_state` 两套 SQL。

## 6. 改动文件

| 文件 | 改动 |
|---|---|
| `backend/app/db/repositories.py` | 新增只读聚合：`account_counts_for_summary`、`checkin_rollup_for_date`、`job_state_counts_for_day`、`latest_snapshots_for_summary`、`open_incident_jobs_for_summary`、`drift_events_for_summary`、`expiring_buckets_for_summary`、`count_jobs`。未改既有查询。 |
| `backend/app/services/balances.py` | 第一轮重写 `summary()` 内部计算（账号/签到/比率/余额/异常、`generated_at`）；第二轮起按边界冻结，余额口径归额度后端，本轮不再修改。 |
| `backend/app/api/jobs.py` | 第一轮：列表 `date` 校验（422），返回过滤后的 `total`；第二轮起不再修改。 |
| `backend/app/services/summary.py` | **新增**：summary 响应组装。用同一份 `by_state` 重算 `counts` 分区（`total = executed + pending + cancelled`）、补 `accounts.disabled`、`checkin.checked`、`checkin_today`、`counts.checkin_success_accounts`；不缓存、不写库。 |
| `backend/app/api/summary.py` | 改为调用 `summary_service.build_summary`；日期校验与全局时区默认值保持原样。 |
| `tests/contract/test_m21d_summary_audit.py` | 第一轮新增 9 条测试，锁定账号/归档计数、可签分母、按账号去重、ALREADY 算已签、零分母、余额过滤与 stale、异常排除、业务日归属、`/jobs` total；第二轮只更新常量以匹配 A 裁定（executed 含 EXPIRED、accounts.disabled）。 |
| `tests/integration/test_summary_contract.py` | **新增** 9 条：counts 分区恒等式（含 CANCELLED/EXPIRED）、账号维度与 `checkin.checked`/`checkin_today`、C 的成功/失败率、expected=0 时 rate 为 null、A 的登录失效仍在分母并进 `need_login`、B 的关闭排程退出分母但余额照算、默认全局业务日、E 手工任务、E 排程任务（固定跨时区时刻）。 |
| `backend/REPORT-M21-Summary.md` | 本报告。 |

## 7. 测试

- 基线（本任务开始时）：`167 passed`（任务书写 163，并行后端已先加了 4 条）。
- 最终：`222 passed` 全绿，命令：`cd backend && python -m pytest -q`。其中 summary 相关 18 条：`test_m21d_summary_audit.py` 9 条 + `tests/integration/test_summary_contract.py` 9 条。
- 未新增依赖，未改 openapi 路径（`test_openapi_matches_frozen_contract` 仍通过）。
- 「应签到」分母在测试库当前是 6：10 个种子账号里 8 个在 REAL_PLATFORM_IDS，但 MiniMax 降级为仅 `VALIDATE`、没有 `CHECKIN_CLAIM`，所以它的 2 个账号不计入；测试已按平台能力推导，不再硬编码。
- E 的手工任务与排程任务两条测试都通过：`api/jobs.py`（04:39）与 `scheduler.py`（05:01）都已改为全局业务时区。

## 8. 仍存疑 / 未覆盖

1. **E 写入侧已全部落地**：`api/jobs.py`（04:39）与 `scheduler.py`（05:01）都用全局业务时区生成 `business_date`，账号时区只影响排程窗口；历史数据未迁移，手工任务与排程任务各有一条测试锁定。
2. **`incidents` 同账号多操作**：同一账号可能同时有 CHECKIN 和 VALIDATE 两条 `NEEDS_HUMAN`，当前不跨操作去重（各自确实需要处理）。若页面要求「一账号一行」，需要在返回层再合并。
3. **未接入平台是否该出现在账号/告警里**：本次只把它们排除出「可签分母/余额合计」，`/accounts` 列表仍展示（用户能看到历史账号）。这是有意的。
4. **缓存**：后端 summary 不缓存，每次实时计算；但前端 silent refresh 会保留旧数据，`generated_at` 可让页面判断数据年龄，本次未改前端。
5. **真实库只读副本的时间**：对比数字取自计算时刻 `2026-12-16T20:13:08Z`；若线上继续产生任务，数字会变，但口径与差异原因不变。
6. **历史 job 的 account_id 为空**：本轮统一为「归档/停用账号的旧事件不进 incidents」，所以这类历史行不再下发；若以后要看历史异常，走 `/jobs` 或审计，不在首页补查账号快照。数据缺陷见第 9 节。

## 9. 数据缺陷：历史 label / summary 的双重编码

真实库里 `acct-90a62214...` 的 `label` 是 `??-WorkBuddy-1`，部分 `incidents.summary` 是 `ææå¤±æ…` 一类乱码。这是**入库时就把 UTF-8 字节按错误编码写进了库**，不是接口序列化或页面渲染问题；同一段字节再解码一次可能更糟。

处理口径（本次选择）：**接口层不做兜底修复**。

- 不在 `summary`/`jobs`/序列化层做“看起来像乱码就二次解码”的启发式：合法中文、日文、emoji 与损坏串可能互相误判，读路径改字会把数据缺陷变成不可追溯的新数据。
- 首页只保证不再放大问题：归档账号的这类旧事件已不返回；仍在用的账号若 label 损坏，页面原样显示，由数据负责人用一次性修复脚本（停写、备份、按原编码 `latin-1`/`cp1252` 还原后 UPDATE）处理，并记录审计。
- 已有异常文案 `safe_reason` 属于任务结果历史，不建议在 API 层改写；如要修，应走数据修复流程并补一条“编码异常”数据质量告警，而不是在每个读接口里加兜底。
- 建议后续加一个只读数据质量检查（不在本任务边界内）：扫描 `accounts.label` / `jobs.result_json` / `incidents.summary` 是否含 `Ã/Â/æ/å¤±` 等典型双重编码片段，输出清单交数据负责人，而不是自动改。
