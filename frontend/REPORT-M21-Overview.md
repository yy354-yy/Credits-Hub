# REPORT-M21-Overview：首页总览显示 bug、计算口径与交互优化

- 执行：额度前端2（bot）
- 时间：2026-12-17 04:00–04:10（Asia/Shanghai）
- 写边界：`frontend/src/views/OverviewView.vue`、`frontend/src/components/overview/**`、`frontend/tests/overviewMetrics.spec.ts`、本报告。**未改** `frontend/src/api/**`、`components/accounts/**`、`components/providers/**`，未改后端/qa/docs/根文档，未装新依赖。
- 数据来源：本机 8080 真实后端（admin，只读 GET；未改任何数据、未重启服务），登录后读取
  `/summary`、`/accounts?limit=100`、`/balances`、`/jobs?date=2026-12-17&limit=100`、`/platforms`。

## 一、真实数据基线（审计当时的实际返回）

| 数据 | 实际值 |
| --- | --- |
| business_date / timezone | 2026-12-17 / Asia/Shanghai |
| 账号 | 2 个，均 `enabled=true`、`auth_status=VALID`、`eligibility=ELIGIBLE`、平台 `workbuddy_cn`（真实接口） |
| 今日任务 | 20 条：16 SUCCESS + 4 CANCELLED；其中**签到任务 2 条，均 SUCCESS**，其余是查余额/校验登录 |
| 余额 | 2 条快照：2100 / 2300（`workbuddy_credits`）；读取时已放置 27 分钟，`stale` 一条为 true |
| 异常 | 1 条：`AUTH_REQUIRED`，账号名 `??-WorkBuddy-1` —— **该账号已不在 /accounts 里（已归档）** |
| 下次自动执行 | `2026-12-17T00:00:00Z` = 本地 08:00，距当时约 4 小时 |

旧页面在这份数据上的实际表现（与代码逐条对照 + 本地复算）：
已签 `2 / 2`、合计 `4400`（无任何过期/来源说明）、**异常 `1` 但下面写「0 件事要处理」**、更新时间靠刷新才变。
新页面：已签 `2 / 2` + 「共 2 个账号」、合计 `4400` + 「2 个快照超过 15 分钟未更新（合计仍含旧值）」+「最近一次读取：27 分钟前」、
异常 `0` + 「另有 1 条历史异常不计入」、下次执行 `08:00` + 「约 4 小时后」。

## 二、问题清单（现象 / 根因 / 修复 / 验证）

> 行号：旧版指审计时我读到的 `OverviewView.vue`（已重写）；新版指当前文件。

### O1「已签到 x/y」分母不对：把没登录、没资格、停用、未接入的账号都算进分母
- 现象：分母取「启用 + 平台可写」，未排除 `auth_status≠VALID`、`eligibility=INELIGIBLE/INACTIVE`；分子只数 SUCCESS/ALREADY，于是出现「永远差几个」「已签 2/3 但待办里全是登录」。
- 根因：旧 `OverviewView.vue:91-101` 的 `signableAccounts` / `signedCount`，分母与 `todoItems` 的判断条件不是同一套。
- 修复：口径下沉到 `overviewMetrics.bucketAccounts()`（`components/overview/overviewMetrics.ts:63`）与 `todayProgress()`（:107）：分母 = 今日可签到（启用 + 已接入真实接口 + 非仅人工 + 已登录 + 有资格），分子 ⊆ 分母；待登录/无资格账号单独计数并在副标题说明。
- 验证：`tests/overviewMetrics.spec.ts` 覆盖停用、EXPIRED、INELIGIBLE/INACTIVE、仅人工、未接入 6 类；真实数据跑分 2/2。

### O2 总账号数看不见，停用账号混在「总数」里
- 现象：卡片区没有账号总数，唯一像总数的 `x/y` 又混着不可签账号，业主无法判断「停用了几个」。
- 根因：旧版只用账号列表算两个数字，没有「未归档总数 / 已停用 / 未接入 / 待登录」的拆分。
- 修复：账号卡副标题输出 `共 N 个账号 · M 个已停用 · K 个未接入真实接口 · J 个待登录`（`accountSubline()` :305）。
- 验证：单测断言副标题逐项；后端 `/accounts` 本身已排除归档账号（`backend/app/db/repositories.py:191`），页面不再重复过滤，报告里写明。

### O3 业务日期兜底用 UTC，凌晨 0–8 点会查错「今天」
- 现象：`summary` 未返回时用 `new Date().toISOString().slice(0,10)`，Asia/Shanghai 的 00:00–08:00 会变成前一天；`today.load()` 会拉错日期，出现「今天全都没签」。
- 根因：旧 `OverviewView.vue:69-72`。
- 修复：`businessDate = summary.data?.business_date ?? todayIsoIn(timezone)`（`OverviewView.vue:85`），时区缺省 `Asia/Shanghai`；所有时间展示继续统一走 `utils/format` 的 `timeZone`。
- 验证：单测 `describeNextRun` 断言 UTC→Asia/Shanghai 的 08:00/日期；`format.spec.ts` 原有跨时区用例仍通过。

### O4 余额合计把过期快照当当前值，且不说来源
- 现象：`可领积分合计` 直接对 `/balances` 求和，`stale=true` 的快照、超过 15 分钟未刷新的快照都算进去，副标题只写「按单位分开合计」，用户无从知道数字有多旧。
- 根因：旧 `unitTotals` 只判 `remaining !== null`，未用 `stale`/`observed_at`。
- 修复：`summarizeBalances()`（:178）统一口径：**合计仍包含过期快照**（后端调度只跑签到、不跑余额，若剔除，多数时段整卡为空），但 `staleCount` 单独计数，页面明确写「N 个快照超过 15 分钟未更新（合计仍含旧值）」并给出「最近一次读取：x 分钟前」；停用账号的余额不进合计（`inactiveCount`）。
- 验证：单测覆盖 fresh/stale/age>15min/停用/null；真实数据复算得 `4400`、`staleCount=2`、`observedAt=2026-12-16T19:39:12Z`。

### O5 余额「0」与「未获取」混为一谈
- 现象：拼字符串时 `0` 与空值都可能渲染成 `0` 或空白；缺失快照不会出现在任何提示里。
- 根因：旧模板把 `remaining` 直接拼进合计，空值静默丢弃。
- 修复：`remaining` 非十进制 → `missingCount`；合法 `0` 参与合计并原样显示；空合计显示 `—` 而不是 `0`，副标题写「N 个账号还没有额度快照」。
- 验证：单测「0 是合法余额，与未获取区分」。

### O6 异常数与待办自相矛盾（真实数据复现）
- 现象：真实返回里唯一一条异常属于已归档账号 `??-WorkBuddy-1`，卡片显示「异常 1」，下面却写「0 件事要处理」。
- 根因：旧版直接 `summary.incidents.length` 计数，没有和当前账号列表对齐；后端这条记录的 `account_id` 还是 `null`（见第六节 B2）。
- 修复：`splitIncidents()`（:247）按 `account_id` 或账号名匹配当前账号；只有能落到当前账号的异常计数与展示，历史异常归为「另有 N 条历史异常不计入」。真实数据：可处理 0、历史 1。
- 验证：单测三种匹配；真实数据断言 `actionable=0, archived=1`。

### O7 首屏把「还没读到」渲染成 0（闪烁 + 假数据）
- 现象：首次加载时卡片先出现 `0/0`、`—`，数据回来才跳变；用户会以为「今天一个账号都没有」。
- 根因：旧版没有 initial-loading 分支，全部用 computed 的初值。
- 修复：新增 `firstLoading`（`OverviewView.vue:176`）：未拿到 `summary` 且仍在加载时显示 4 张骨架卡 + 两条骨架列表（复用 `SkeletonBlock`）；数据未就绪时数值显示 `—` 并说明「正在读取账号数据」。
- 验证：`vue-tsc` + 构建通过；骨架分支由模板条件保证（无浏览器截图，见第八节）。

### O8 部分接口失败被静默吞掉
- 现象：只有 `summary` 失败会显示错误页；`accounts`/`platforms`/`balances`/`today` 失败时页面照常显示 0/0、空清单，看起来像「没有账号/没有待办」。
- 根因：旧版仅 `summary.error` 参与渲染，其余 store 的 `error` 从未读取。
- 修复：`warnings`（:183）汇总五个 store 的错误，用 `alert--warning` 列出并带「重试」；`summary` 有旧数据时提示「当前显示上次成功读取的数据」；`summary` 彻底失败才整页 `ErrorState`（带重试）。
- 验证：逻辑集中在 computed，类型检查通过；错误分支不依赖 mock（无模拟模式）。

### O9 30 秒轮询其实只刷新了 summary
- 现象：任务完成后首页数字不会自己变，「今日已签」要手动整页刷新；原因是 `accounts.load(force=false)` / `balances.load(false)` / `today.load(date,false)` 在 `loaded` 后直接 return。
- 根因：旧 `loadAll(true)` 只传了 silent，没传 force；`loadAll` 里 4 个 store 调用没有 force。
- 修复：`loadAll(silent, force)`（:266）显式传 force；轮询 tick 用 `loadAll(true, true)`（`startPolling()` :469），并**跳过挂载后的第一次立即 tick**，避免首屏重复请求；写操作成功后 `refreshAfterWrite()` 仍强制刷新。
- 验证：读代码路径 + `polling.spec.ts` 既有并发/停止用例全绿；真实数据刷新后 `signed` 随之变化（临时用真实 JSON 复算验证）。

### O10「更新于 N 分钟前」不会自己走
- 现象：相对时间只在数据刷新时重算；轮询失败或页面静置时，「更新于 3 分钟前」会一直停在 3 分钟前。
- 根因：旧模板 `formatRelative(updatedAt)` 未传 `now`，也没有时钟。
- 修复：`nowTick` 每 30s 自增，`formatRelative(updatedAt, nowTick)`、异常时间、余额观测时间都用它；标签页重新可见时立即对齐并 `poller.poke()`（:487 / onVisible）。
- 验证：`formatRelative(iso, now)` 单测已存在；`startClock`/`onVisible` 生命周期清理在 `onBeforeUnmount`。

### O11「下次自动执行」只给时间，不给「还有多久 / 是否已过」
- 现象：卡片只显示 `HH:mm`；调度时间若已过（后端异常/时区问题）也照常显示，看不出问题。
- 根因：旧模板直接 `formatTime(next_run_at)`。
- 修复：`describeNextRun()`（:273）返回时间 + 日期 + 相对提示（「约 4 小时后」），已过时间标黄并提示「请到设置页确认调度时间」。
- 验证：单测「约 4 小时后 / 约 10 分钟后 / 已过期 / null / 非法值」。

### O12 失败任务不能重试（「全部签到」把它排除）
- 现象：某账号今天签到 FAILED 后，`x/y` 显示没签，但「全部签到」不包含它，只能去账号页手动点。
- 根因：旧 `claimableAccounts` 的规则是「今天没有任务」，任何历史任务都会挡住重试。
- 修复：`claimableAccounts()` 只排除 SUCCESS/ALREADY、运行中（含 WAIT_WINDOW/RETRY_WAIT）与 NEEDS_HUMAN/DRIFT；FAILED/CANCELLED/EXPIRED 允许重试（后端有幂等与 RECONCILE，不会重复领取）。
- 验证：单测 7 种状态矩阵。**口径提示**：这是产品取舍，若后端认为 FAILED 不可重发，请回复我改回。

### O13 无账号时误导性空态；无手动刷新入口
- 现象：0 个账号时仍显示 `0/0` 和「今天都签好了」，且页头没有刷新按钮，只能靠顶栏或 F5。
- 根因：旧版没有「账号列表为空」分支；页头 `page-actions` 只有两个按钮。
- 修复：`noAccounts`（:180）显示专用空态「还没有账号」+「去添加账号」；页头加「刷新」（请求期间禁用并显示进度文案），刷新走静默 `loadAll(false,true)`，不清空旧数据、不整页闪烁。
- 验证：空态/刷新分支类型检查通过；`refreshing` 汇总各 store loading。

### O14 长账号名与长文案撑破布局（375/768 风险）
- 现象：批量行、待办行、异常行的账号名没有截断，窄屏会被长名/长错误文案顶出横向滚动。
- 根因：旧 `.batch-row__label` / `.todo-row__title` / `.incident__title` 无 `min-width:0` + ellipsis。
- 修复：三类行都加 `min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap`，并加 `title` 悬浮全文；余额单位行允许换行；`status-strip` 在 ≤1023 两列、≤560 单列（`OverviewView.vue` scoped style）。
- 验证：代码层处理；**浏览器 375/768 实测未做**（见第八节）。

### O15 键盘与反馈
- 现象/结论：弹层（登录抽屉、任务抽屉）走 `AppModal`，`Esc`/焦点回填/`aria-modal` 已有（`AppModal.vue:21-42`）；本次补：刷新/全部签到/单行按钮在请求期间 `disabled`，批量进度 `role=progressbar` + 文案 `aria-live=polite`，骨架 `role=status`，错误条 `role=status`。
- 修复：只动总览模板与样式；未改 `AppModal`（不在写边界）。
- 验证：模板属性 + 既有组件行为；Tab/Enter 触发原生 `button`/`RouterLink`。

### O16 审计后确认无问题的点（避免过度改动）
- 千分位/负数：`formatAmount` 已正确处理 `-1,240.5`、`0`、非法串原样，未改。
- 跨时区「今天」：首页统一使用后端 `business_date`（默认 Asia/Shanghai），不再前端自算；账号级 `schedule.timezone` 只影响调度窗口（如需按账号时区显示「今天」见 B8）。
- 成功率除零：首页没有百分比指标；已签进度在分母为 0 时显示 `—` +「今天没有可签到的账号」，不做 `0/0`。
- 缓存陈旧：见 O4/O10，已补观测时间与「上次成功读取」提示。

## 三、口径定稿（本次写入代码的规则）

| 指标 | 规则 |
| --- | --- |
| 账号总数 | 只读后端 `summary.accounts`（`total/archived/disabled/enabled`），显示「共 X 个账号（另有 Y 个归档）」；字段缺失时这行不显示（不再用 `/accounts` 自行汇总） |
| 已签到 x/y | 只读后端 `summary.checkin`（expected/signed/need_login，G2 唯一来源）；字段缺失时显示 —（不再本地估算分母）。已登录账号单列「待登录 N」 |
| 可领积分合计 | 账号启用 + 平台已接入（`isLive`，对齐后端 REAL_PLATFORM_IDS）的已知余额，按 `unit` 分组求和，不跨单位；`0` 合法；`remaining` 为空计入「未获取」；过期快照计入但标注数量；`unit` 为空单独显示「单位未知」 |
| 需处理异常 | 能匹配到当前账号的 incident 才计数；已归档账号的历史异常只提示；坏标签/坏文案走兜底文案 |
| 业务日期/时区 | 后端 `business_date` + `timezone`，缺省 Asia/Shanghai |
| 自动刷新 | 30s 一轮，强制刷新 summary/accounts/balances/today；写操作后立即强制刷新；不可见标签页跳过 |

## 四、前后对比

| 场景 | 修改前 | 修改后 |
| --- | --- | --- |
| 真实数据卡片 | 已签 2/2；合计 4400 无说明；异常 1 但 0 件事要处理 | 已签 2/2 + 共 2 个账号；4400 + 「2 个快照超过 15 分钟未更新」「最近一次读取 27 分钟前」；异常 0 + 「1 条历史异常不计入」 |
| 首次加载 | 先显示 0/0 再跳变 | 骨架卡 + `—`，无假数字 |
| 任务完成 | 数字不变（只有 summary 刷新） | 30s 内自动反映；写操作后立即刷新 |
| 部分接口 500 | 静默显示 0/空 | 顶部告警列出失败接口 + 重试，保留旧数据并注明 |
| 0 账号 | `0/0` +「今天都签好了」 | 「还没有账号」+ 去添加 |
| 账号名过长 | 撑宽行/出现横向滚动 | 省略号 + 悬浮全文 |
| 刷新 | 只能 F5/顶栏 | 页头「刷新」，静默更新不闪 |
| 调度时间 | 只显示 08:00 | 08:00 + 约 4 小时后；已过标黄 |

## 五、构建与测试（本次实际执行）

- `npm run build`：**通过**（`vue-tsc --noEmit` + `vite build`，最终一次 917ms）。
  产物：`dist/assets/OverviewView-*.js 21.8 kB`、`OverviewView-*.css 5.7 kB`。
- `npx vitest run`：**15 个测试文件 / 149 个用例全部通过**（最终一次）。
- `tests/overviewMetrics.spec.ts` **24 个用例全部通过**（账号分组、可重试集合、余额口径含单位缺失、异常拆分/坏文案兜底、下次执行，以及 schema 4 的 checkin/accounts/generated_at 严格读取：字段缺失返回 null）。
- 真实页面自查（8080 重启后，schema 4，真实数据）：`node frontend/verification/capture-overview.mjs --base http://127.0.0.1:8080` 用本机 Chromium + CDP 登录后抓首页文本与截图，**25/25 断言通过**（1440×900、390×844）：已签 2/2、「共 2 个账号（另有 16 个归档）」、合计 4,400、更新于（generated_at）、额度读取时间单独显示、无「待登录 N 个」（need_login=0）、异常空态、无 `??`/U+FFFD、两尺寸均无横向溢出、无页面异常。
  产物：`frontend/verification/overview-1440.png`、`frontend/verification/overview-390.png`、`frontend/verification/overview-check.json`/`.txt`。
- `/platforms` 的 `evidence`：概览页不展示、也不做「模拟」映射；`ProviderDetailView` 直接显示原始值，后端重启后返回 `LIVE/NOT_INTEGRATED/MANUAL_ONLY` 时前端自然跟随，无需改前端（该文件不归我改）。
- 真实数据验证：临时 spec 读取真实接口 JSON 喂给 `overviewMetrics`，断言并打印 `{accounts:2, signed:2, total:2, totals:[{workbuddy_credits:4400}], staleCount:2, incidentsActionable:0, incidentsArchived:1}`；验证后已删除临时文件与临时数据。

## 六、发现但改不了（需要后端/API 或他人负责）

| # | 问题 | 证据 | 建议 |
| --- | --- | --- | --- |
| B1 | `/summary.counts` 按**任务条数**统计，不是账号数（今天 `success=16`，账号只有 2 个），且没有账号维度 | `backend/app/services/balances.py:178-198` | 增加 `accounts_total/signable/signed` 或注明语义；否则前端只能 `/accounts`+`/jobs` 拼，跨页口径易分叉 |
| B2 | `AUTH_REQUIRED/NEEDS_HUMAN` 类 incident 的 `account_id` 恒为 `null`，前端只能按 label 匹配；7 天内已归档账号的旧异常也会返回 | `balances.py:251-272` | 返回真实 `account_id`，并带 `archived` 标记或过滤已归档账号 |
| B3 | `summary.platform_totals` 把过期快照求和，且 `stale` 只按「最近一条快照」判断，与 `/balances` 每账号 `stale` 可能不一致（04:13 复核：`/balances` 一条 `stale=true`、一条 `false`，`platform_totals.stale=false`） | `balances.py:200-235` | 返回 `stale_accounts`/`accounts` 明细，或明确「合计含过期」；前后端统一 15 分钟阈值来源 |
| B4 | 调度只排 CHECKIN，不排 BALANCE（`scheduler.py:51-96` 仅 CHECKIN），余额长期是旧快照，「可领合计」天然偏旧 | 真实数据 27 分钟未刷新 | 加每日 BALANCE 调度，或签到成功后顺带刷新余额 |
| B5 | 没有批量任务状态端点，「全部签到」要 N 次 `GET /jobs/{id}` + 最多 45s 前端轮询 | `OverviewView.vue` runAll/waitForJob | 增加 `GET /jobs?ids=` 或批量进度端点 |
| B6 | 跨时区账号共用同一个 `business_date`（后端默认 Asia/Shanghai）；账号 `schedule.timezone` 只影响调度窗口 | `CONTRACT` §5 / `/summary` | 若产品要求「按账号时区显示今天」，需后端每账号返回 `business_date`；否则首页口径需在文档里写死为全局业务日 |
| B7 | 401 由 `client.ts` 全局 `onUnauthorized` 统一跳登录，首页无法单独展示「登录已过期」空态 | `api/client.ts:114-118` | 若要首页内联提示，需要 API 层暴露 401 事件给页面（需额度前端配合，我不改 api/**） |
| B8 | `/balances` 的 `stale` 是响应时刻计算、不是字段；前端只能用 `observed_at` 自行判断，阈值需与后端同步 | `balances.py:74` | 后端直接返回 `stale_at`/`stale_ttl_s`，避免前后端各写 900s |

## 七、协作边界

- 未触碰 `api/**`、`components/accounts/**`、`components/providers/**`（额度前端正在改）。本页只新增纯函数模块 `components/overview/overviewMetrics.ts`，无 UI 组件、无样式冲突；若 M21b 需要同一套口径（账号页/记录页），可直接 import 该模块，避免双写。
- 按总控本期指示改了共享的 `stores/today.ts`：仅把「固定 5 页截断」换成 total/expected 驱动的分页，`load` 的第三个参数可选，账号页/平台页等既有调用不传时行为不变（仍翻到游标结束）。这是本页唯一触碰 store 的改动。
- 复用既有 `EmptyState/ErrorState/SkeletonBlock/StatusBadge/TaskDrawer/AccountCreateDrawer/AppModal`，未改它们。
- 未引入 mock/模拟模式；所有请求都是真实后端路径。

## 八、未验证 / 下一步

1. **浏览器视觉**：1440×900 与 390×844 已在真实 8080 上截图并逐条断言（25/25 通过，见第五节）；375/768 与 Tab/Enter/Esc 键盘仍交给「额度测试 M21f」（四尺寸截图 + 键盘）；总控确认 M21f 结果回来后由其统一补证据，我不重复跑。
2. `全部签到` 对 FAILED/CANCELLED 重试：总控已确认允许（后端 dedup，不会重复领取）；NEEDS_HUMAN/AUTH_REQUIRED 仍不盲目重发。
3. 余额过期标注的产品文案总控已确认保留「含但标注」：页面同时给出「N 个快照超过 15 分钟未更新」与「额度读取：x 分钟前（可能含过期快照）」。若以后要改成「过期不计入」，改 `summarizeBalances` 一个分支即可（单测已隔离）。
4. **后端字段状态**：`summary.checkin / accounts / generated_at` 与 `/jobs` 的 `total` 已在 05:12 上线、05:26 重启后实测稳定（8080，schema 4）；前端已删除兼容回退，字段缺失按缺失显示（—/空态），不再有两套算法。

## 九、复现用例复核（R1–R5，逐条）

复核时间 04:13–04:16（Asia/Shanghai），方法：`curl.exe` 取响应**原始字节**，PowerShell 里显式按 UTF-8 解码（绕开客户端按 Latin-1/GBK 误解码），再对照代码路径复算。

### R1 incidents 账号名是 `??-WorkBuddy-1`，且账号已归档
- 现象：`GET /summary` 返回的 `account_label` 就是字面的 `??-WorkBuddy-1`（原始字符入库时已丢），`account_id` 为 null，该账号已不在 `/accounts`（当前只有 2 个账号）。
- schema 4 变化：8080 重启后 `/summary.incidents` 已为空数组（后端不再返回这条已归档账号的历史异常），页面上是「最近没有需要处理的异常」而不是「另有 1 条历史异常」；前端折叠逻辑保留，旧响应仍可用。
- 处理：首页不展示归档账号的历史告警。`splitIncidents` 只把能匹配当前账号（id 或 label）的算「需处理异常」，其余折叠成一行「另有 N 条历史异常来自已归档账号，未计入上方数字」。
- 验证：`splitIncidents` 单测（id 命中 / label 命中 / 归档）；真实数据断言 `actionable=0, archived=1`。

### R2 incidents.summary 乱码
- 结论（需要纠正前提）：**接口返回的是正常中文，不是库里的乱码**。按 UTF-8 解码原始字节，`summary` 为「授权失效，需要重新授权」——这是 `backend/app/services/balances.py:267` 的代码字面量，不可能以乱码存进库。看到的 `ææå¤±æï¼éè¦éæ°ææ` 是「UTF-8 字节被按 Latin-1 解码」的客户端现象（`Invoke-RestMethod` 和部分终端会这样）。
- 但仍按建议加了兜底：`readableText()`（连续 `?` 占位、U+FFFD、或 Latin-1 补充区字符占比 >30% 判为不可读）→ `incidentSummaryText()` 按异常类型给通用文案（AUTH_REQUIRED / NEEDS_HUMAN / DRIFT / EXPIRY），`incidentLabelText()` 不可读时退到平台名或「已归档账号」。正常中文与 `Café` 这类零星重音字符不会误判。
- 验证：新增 5 个用例（正常中文/英文、Latin-1 乱码、`??`、按类型兜底、标题兜底）。

### R3 counts.by_state 加总 21 ≠ executed 17
- 复核数据：`counts={executed:17, success:17, by_state:{CANCELLED:4, SUCCESS:17}}`；`/jobs?date=2026-12-17` 实际 21 条（CHECKIN 2、BALANCE 10、VALIDATE 9，其中 VALIDATE 4 条 CANCELLED）。
- 结论：**首页没有使用 `summary.counts`**（也没用 `platform_totals`），因此不会把 by_state 加总成 20/21。「已签 x/y」分子来自 `/jobs` 的 CHECKIN 最新状态，分母来自 `/accounts`。代码里已加注释说明为何不用这两个字段，防止后续改回去。
- 需要后端：`by_state` 含 CANCELLED、`executed` 不含，语义不同；建议字段改名或在契约里写清，避免各端各算一套。

### R4 next_run_at 是 UTC 零点，页面本地化
- 复核：`next_run_at=2026-12-17T00:00:00Z` → `formatTime(..., 'Asia/Shanghai')` = `08:00`，日期 `2026-12-17`；04:13 本地距其 3h47m → 显示「约 4 小时后」。没有把 UTC 零点当成「今天 00:00」。
- 验证：`describeNextRun` 单测（08:00 / 日期 / 相对 / 过期）；时区取 `/summary.timezone`。

### R5 platform_totals.remaining 是字符串、归档账号是否被算进去
- 复核：`platform_totals[0].remaining` 确实是字符串 `"4400"`；`/balances` 两条 `"2100"`、`"2300"`。
- 结论：**首页不用 `platform_totals` 求和**，改用 `/balances` + `sumDecimals()`（十进制字符串加法，`2100+2300=4400`，不会拼成 `"21002300"`）；`0` 合法、缺失单独计数。归档账号：`/accounts`、`/balances` 都不含归档账号（后端 `list_latest_snapshots` 带 `archived_at IS NULL`，`repositories.py:965`），前端再按启用账号过滤；`platform_totals.accounts=2` 也一致。
- 验证：单测「同单位相加、不同单位分开」「0 与未获取」「停用账号不计入」；真实数据 2100+2300→4400。

| 用例 | 结论 | 本次改动 |
| --- | --- | --- |
| R1 归档账号告警 | 真实存在；已不计入 | 折叠提示，异常数只算当前账号 |
| R2 摘要乱码 | 接口本身正常，是终端按 Latin-1 解码 UTF-8 的假象；仍加兜底防真脏数据 | `readableText` + 按类型通用文案 |
| R3 by_state 冲突 | 首页未使用 counts，不受影响 | 代码注释说明口径 |
| R4 UTC 零点 | 已按业务时区正确显示 | 单测锁定 |
| R5 字符串余额/归档账号 | 首页走 `/balances` 十进制加法，归档已排除 | 单测 + 真实数据复算 |

## 十、审计裁定补修（G2 / M1 / M2 / L1–L3 + 坏数据兜底）

来源：`qa/AUDIT-M21-Overview.md` 与总控裁定「summary 为唯一来源」。以下条目是原 O1–O16 的补充/修订，均已有单测。

### G2「已签 x/y」分母改为读后端 `summary.checkin`（不再自己算）
- 现象：审计指出跨层口径分叉（前端按 `/accounts`+`/jobs` 自算、后端另有统计），可能对不上。
- 修复：`readCheckin(summary)` 读 `checkin.expected / signed / need_login`，页面直接显示 `signed / expected`，`need_login` 单列「待登录 N 个」。字段缺失（或类型不对）返回 null，页面显示 —；已删除本地估算 `todayProgress`，`bucketAccounts` 只用于账号分组与「全部签到」候选。
- 验证：8080 实测 `expected 2 / signed 2 / need_login 0`，页面显示「2 / 2 · 今天都签完了」；单测「字段缺失返回 null」「齐全时按后端显示」「signed 超 expected 时收敛」「负数视为非法」。

### M1 账号总数改读后端 `summary.accounts`
- 修复：`readAccounts` 读 schema 4 的 `total / archived / disabled / enabled`，副标题显示「共 X 个账号（另有 Y 个归档） · Z 个已停用」，停用数直接用后端 `disabled`；字段缺失返回 null，这行不显示（不再回退 `/accounts` 汇总）。
- 验证：8080 实测 `total 2 / archived 16 / disabled 0`，页面显示「共 2 个账号（另有 16 个归档）」；`accountCountsSubline` 单测（有归档/无归档/停用）。

### M2 余额合计补「平台已接入」过滤
- 修复：`balanceTotals` 的 `activeAccountIds` 改为「启用 + `isLive`（平台已接入真实接口、非仅人工）」，与后端 `REAL_PLATFORM_IDS` 对齐；`platforms` 尚未加载时**不**按 isLive 过滤，避免把全部账号误判成未接入而合计为空。
- 验证：真实数据 2 个 workbuddy 账号仍合计 4400；单测覆盖停用账号剔除。

### L1 `observedAt` 语义与文案对齐
- 选择：保留「过期快照也参与取最大值」，因为页面不能丢掉最后一次读到的数据；注释改为「最近一次观测时间（含过期快照）」，页面文案改为「最近一次读取（可能含过期快照）：x 分钟前」。
- 验证：单测「观测时间取最近一次（含过期快照）」——用一条 `stale=true` 但时间最新的快照断言取到它。

### L2 `unit` 为空不再混入 `''` 组
- 修复：内部用独立 key 分组，对外仍还原成空 `unit`，页面显示「单位未知」一行，绝不与真实单位相加。
- 验证：单测「unit 为空的单独成组，不和真实单位相加」。

### L3 批量运行中禁用单行签到
- 修复：批量进行中，单行「签到」按钮 `disabled`，`checkinOne` 里也加了 `batchRunning` 守卫，避免重复请求；「登录」按钮不受影响。
- 验证：模板条件 + handler 守卫；构建通过。

### 时间分开显示：页面更新时刻 vs 额度读取时刻
- 顶部「更新于」只读后端 `summary.generated_at`（数据生成时刻）；字段缺失/非法时整行不显示，不再退回本地收到响应的时刻（原 `updatedAt` ref 已删除）。`readGeneratedAt` 对非法时间串返回 null，不会显示 1970。
- 余额卡单独显示「额度读取：x 分钟前（可能含过期快照）」，时间取 `summary.platform_totals` 的最近 `observed_at`，缺失时退回 `/balances` 的最大 `observed_at`。两个时间不再混用。
- `platform_totals` 只用于取这个时间戳，**不用于求和**（合计仍走 `/balances` 逐账号核对）。

### 今日任务分页不再固定截断（`stores/today.ts`）
- 现象：`today.load` 原来固定翻 5 页 × 100 条，超过 500 条就被截断，账号多时「今天签了没」会漏判。
- 修复：`load(date, force, expected?)`——`expected` 来自后端 `summary.checkin.expected`，明确为 0 时直接空结果不发 `/jobs`；否则按 `/jobs` 返回的 `total` 判断何时停（后端 M21d 起返回），`total` 缺失时才翻到游标结束；`MAX_PAGES=50` 仅为防游标异常的安全上限。总览页传 `expected`，其他页面调用不传时行为不变（仍翻到游标结束，不再固定 5 页）。
- 验证：`npm run build` 通过；分页逻辑无独立单测（依赖真实游标），以真实 `/jobs` 响应手工核对：当前 20 条、1 页结束。

### 坏数据兜底（总控补充）
- 账号名：空/null/整串问号/连续问号/U+FFFD/Latin-1 乱码 → 显示「未知账号（已删除或归档）」，关联得上账号时用平台名；原始串不再直接甩给用户。
- 异常摘要：不可读时按类型给通用文案（AUTH_REQUIRED = 「授权失效，需要重新登录」），原始文本只放 `title` 供排查。
- R2 结论口径（按总控复核）：`ææå¤±æ` 是 PowerShell 以 Latin-1 解码 UTF-8 的**终端显示假象**，库里中文是好的；R1 的 `??-WorkBuddy-1` 才是真脏数据（入库丢字）。兜底保留为「客户端解码 + 脏数据」双保险，报告不再表述为「库里乱码」。
- 验证：`readableText / incidentSummaryText / incidentLabelText` 共 5 个用例（正常中文/英文、Latin-1、`?`、类型兜底、标题兜底）。

### 关于 `counts.by_state`
总控已要求「不要自己 add 总值」：页面本就不使用 `summary.counts`（定稿字段里也没有 `inactive`），已加代码注释固定这个决定；等后端2 把 `by_state` 与 `executed` 改成自洽口径后，若需要再直接读后端字段，不在前端求和。

## 十一、删除后端字段兼容回退（后端字段稳定后）

后端 `summary.checkin / accounts / generated_at` 已在 05:12 上线、05:26 重启后实测稳定，本次把两套算法并存的回退全部清掉，字段缺失一律按缺失处理（显示 — 或隐藏该行），不再本地估算：

- 删除 `todayProgress()`：原「已签 x/y」的本地分子/分母算法（`AccountBuckets.checkinable` + 今日任务状态）。首页不再用它算分母，函数与 3 个单测一并删除。
- 删除 `accountSubline()`：原账号卡副标题的本地汇总（停用/未接入/仅人工/待登录）。首页只读 `summary.accounts`；函数与单测删除。
- 删除 `readCheckinProgress()`：替换为严格版 `readCheckin()` —— 只认 `expected/signed/need_login`，不再兼容旧字段名 `checked`、不再补 `pending/by_state`，字段不全返回 `null`。
- 删除 `readAccountCounts()`：替换为严格版 `readAccounts()` —— 只认 `total/archived/disabled/enabled`，不再用 `active - enabled` 推停用数、不再回退 `/accounts` 汇总，字段不全返回 `null`。
- 删除 View 内 `updatedAt` ref 与「本地收到响应时刻」回退：顶部「更新于」只显示 `summary.generated_at`，缺失则整行不显示。
- `readGeneratedAt()` 保留但只做合法性校验（非法串返回 null），没有本地时钟兜底。

保留项说明：`stores/today.ts` 里 `/jobs` 的 `total` 缺失时仍翻到游标结束——那是分页停止条件，不影响任何展示口径；`platformObservedAt` 缺失时退回 `/balances` 的 `observed_at` 也保留（`observed_at` 是旧字段，不属于本次清理的 M21d 新字段）。
