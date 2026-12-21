# M21G 前端交互优化收口报告

日期：2026-12-17
范围：`frontend/**`。未改 `OverviewView.vue` 与 `components/overview/**`，未改后端、qa、根目录文档；未新增运行时依赖。

## 1. 结论

- 六个重点页（账号、供应商目录、供应商详情、调度、记录、设置）复核了加载 / 空 / 错三类状态：原本已有 `ErrorState`（人话 + 重试）、`EmptyState`（说明为什么空 + 下一步按钮）、`SkeletonBlock` / 骨架行（不白屏），本轮补齐了状态之间的衔接和窄屏表现。
- 写操作按钮均有请求中禁用与进行中文案，失败后 `finally` 恢复；新增“请求中不允许 Esc 误关确认弹窗”。
- 抽屉/弹窗补齐 Tab 焦点陷阱、Esc 关闭、关闭后焦点归还触发按钮；全局 `:focus-visible` 样式保留，输入框用边框 + 阴影替代 outline。
- 375/768 下账号表格不再横向滚动，整行折叠为带字段名的卡片；卡片/表格切换按钮与实际视图一致。
- 错误文案统一过滤英文框架错误、堆栈、枚举 code；未知跳过码不再把 code 甩给用户。
- 成功文案改为带数量或对象的具体结果，例如“已签到 1 个账号”“余额已更新：N 个账号返回结果”。

## 2. 改了什么、为什么

### 2.1 键盘可达与焦点管理

新增 `src/utils/focusTrap.ts`（无依赖）：

- `FOCUSABLE_SELECTOR` 覆盖链接、按钮、输入、选择、文本域、可编辑区和自定义 tabindex。
- `focusableElements()` 过滤 `aria-hidden`、`inert`、`hidden`、`display:none`、`visibility:hidden`。
- `trapTabKey()` 处理 Tab / Shift+Tab 首尾循环，并尊重 Ctrl/Alt/Meta 组合键。

接入：

- `AppModal.vue`：Tab 焦点留在弹窗内；新增 `closeOnEscape` 属性；Esc 仍可关闭（默认）。
- `TaskDrawer.vue`：任务抽屉同样限制 Tab 焦点。
- `ConfirmDialog.vue` / `RenameAccountDialog.vue`：请求进行中同时关闭 Esc、背景点击与右上角关闭按钮（`:closable="!loading"`），避免保存/删除请求未完成时关掉弹窗、看不到结果。
- 账号新增/重登抽屉原有焦点陷阱保留（关闭后归还触发按钮）。

原因：此前只有账号抽屉做了 Tab 循环，确认弹窗和任务抽屉可以用 Tab 跑出弹层；写入中按 Esc 还会直接关闭，用户看不到失败原因。

### 2.2 错误与成功文案

`src/utils/status.ts`：

- 新增 `humanErrorMessage()`：只放行含中文、且不含堆栈 / `Error:` / `HTTP 5xx` / 纯枚举的说明。
- `describeError()`：401/403/404/400 给固定中文；`VALIDATION_ERROR` 与 422 保留字段级信息但过滤堆栈；其他英文异常统一“操作失败，请重试”。
- `describeSkipCode()` 未知码改为“已跳过，原因未识别；可在任务详情里查看”，不再输出 `UNKNOWN_CODE`。

`src/utils/authSession.ts`：登录会话错误复用同一过滤，404/405 仍明确提示“登录服务未就绪”。

`src/composables/useAccountActions.ts`：

- 单账号签到成功显示“已签到：账号名”，已签显示“账号名 今天已签过”。
- 批量余额显示“余额已更新：N 个账号返回结果”；批量签到显示“已签到 X 个账号，另有 Y 个需要关注”。

原因：错误信息是给操作者看的，不是给开发者看的；笼统的“完成/成功”无法判断结果。

### 2.3 写操作防连点

复核并保持既有实现：`busy[accountId]`、`batchBusy`、`savingId`、`saving`、`submittingAuth`、`creating`、`testing`、`logoutLoading` 等状态都在 `try/finally` 中复位，按钮 `:disabled` 与“查询中 / 提交中 / 保存中 / 处理中”文案成对出现。本轮只补了确认弹窗“写入中不可 Esc 关闭”，未改请求层。

### 2.4 窄屏与长文本

`src/components/accounts/AccountTable.vue`：

- 每个 `td` 增加 `data-label`，≤900px 时 `thead` 视觉隐藏、`table/tr/td` 改为 `display:block/grid`，每行成为一张卡片，字段名在左、值在右，不再整表横向滚动。
- 操作按钮允许换行；空态与反馈行单独还原为块级。

`src/views/AccountsView.vue`：

- 删除“≤900px 时偷偷把表格切回卡片”的 `isMobile` 分支。此前按钮已显示“表格”为选中，实际仍渲染卡片；现在表格视图在窄屏由表格自己折叠，按钮与内容一致。

`RunTable.vue` / `ProviderCard.vue`：省略显示的账号名、平台名、供应商名补 `title`，长文本悬停可看全称。

### 2.5 Enter 提交

`SettingsView.vue`：设置组包进 `#settings-form`，右上角保存按钮改为 `type="submit" form="settings-form"`，输入框内按 Enter 即可保存；保存中禁用并显示“保存中…”。其余登录、改名、新增账号、调度表单原本已是原生 `form + @submit.prevent`，复核无需改。

### 2.6 模拟字样

`grep -rE "模拟|mock|Mock|MOCK|演示" src` 为空；“操作成功 / 成功！”类空话为空。

## 3. 怎么验

### 3.1 构建与测试

```text
npm run build      # vue-tsc --noEmit + vite build，通过
npx vitest run     # 15 个测试文件、151 条全部通过
```

本模块新增 7 条用例：

- `tests/focusTrap.spec.ts`（4）：Tab 尾→首、Shift+Tab 首→尾、容器焦点、Ctrl+Tab 不拦截、隐藏元素排除。
- `tests/status.spec.ts`（+2）：英文异常/堆栈/HTTP code 不直出；中文 safe_reason 保留；未知跳过码不含枚举名。
- `tests/authSession.spec.ts`（+1）：英文登录异常不直出。

### 3.2 浏览器证据（CDP，无新增依赖）

脚本：`frontend/evidence/M21G/cdp_m21g.mjs`（本机 Chromium，只访问 127.0.0.1:5173）。
结果：`frontend/evidence/M21G/evidence.json`。

| 检查 | 375 | 768 |
| --- | --- | --- |
| 账号（卡片） | 无横向溢出 | 无横向溢出 |
| 账号（表格折叠） | `table/tr display=block`，18 个 `data-label`，无溢出 | 同左 |
| 供应商目录 | 通过 | 通过 |
| 供应商详情 | 通过（表头视觉隐藏，页面无溢出） | 通过 |
| 调度 | 通过 | 通过 |
| 记录 | 通过 | 通过 |
| 设置 | 通过 | 通过 |
| 抽屉键盘 | — | Tab 循环、焦点在弹层内、Esc 关闭、焦点回到“添加账号” |

截图（375/768 各一套）：

- `375-accounts.png` / `768-accounts.png`
- `375-accounts-table.png` / `768-accounts-table.png`
- `375-providers.png` / `768-providers.png`
- `375-provider-detail.png` / `768-provider-detail.png`
- `375-schedule.png` / `768-schedule.png`
- `375-records.png` / `768-records.png`
- `375-settings.png` / `768-settings.png`

说明：控制台仅 3 条登录前 `/auth/session` 401（未登录时正常探测），无脚本异常。

## 4. 边界与遗留

- `OverviewView.vue`、`components/overview/**` 未改动。核验期间 M21d 并发写入曾让 `overviewMetrics` 类型/用例短暂不一致，前端2 收口后最终构建通过、151 条全绿。
- 未新增运行时依赖；CDP 脚本使用 Node 内置 `WebSocket` 与系统 Chromium。
- 本轮未接真实三平台登录联调（M21b 的 §6 待后端 M21a 上线后另做），本报告只覆盖交互收口。

## 卡片文案区分「人工记账」与「未接入」（审计补充）

审计指出 LobsterAI（未接入）和千问/CodeArts/豆包（人工记账）在供应商目录卡片上同样显示「尚未接入」，两类差异只体现在详情页。现按后端字段区分，不写死平台 id：

- `utils/statusMap.ts` 新增 `isManualOnlyPlatform()`（`platform.manual_only === true` 或 `capabilities` 含 `MANUAL_ONLY`）与卡片专用 `MANUAL_ONLY_AVAILABILITY_META`（label「仅人工记账」）。
- `primaryProviderState()` 在平台不可自动执行时：人工记账平台返回「仅人工记账」，其余仍返回「尚未接入」；`ProviderCard` 无需改动。
- 详情页继续用 `PROVIDER_AVAILABILITY_META` / 原有说明文字，没有变化。
- `ProviderCatalogView` 底部说明补一句两类文案的来源。
- 单测：`tests/statusMap.spec.ts` 新增「卡片上『仅人工记账』与『尚未接入』分开，依据 manual_only / MANUAL_ONLY」，覆盖 manual_only、仅 capabilities 标记、真未接入三种，并断言详情页 `availabilityMeta` 仍是「尚未接入」。
