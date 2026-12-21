# M12-A 前端重构 v2.0 · 阶段一报告

> 范围：仅 `frontend/**`。`backend/`、`tests/`、`qa/`、`docs/`、`CONTRACT.md`、`PROGRESS.md`、`README.md`、`dispatch/` 均未修改。
> 依据：`C:/Users/Administrator/Desktop/11.md`（只读需求），本轮只做 P0-1～P0-3，M12-B/M12-C 留到后续阶段。
> 验收环境：真实后端 `http://127.0.0.1:8080`，Vite 代理开发服务器 `http://localhost:5174`，Chromium headless（CDP 9222）。
> 业务日期：2026-12-17。

## 1. P0-1 源码、路由、状态与真实 API 盘点

### 1.1 技术栈与入口

| 项 | 现状 |
|---|---|
| 框架 | Vue 3.5 + TypeScript + Vite 6，无第二套 UI 库 |
| 状态 | Pinia 2.3（session / platforms / accounts / balances / jobs / settings / summary / today / ui） |
| 路由 | Vue Router 4.5，history 模式 |
| HTTP | 原生 `fetch` 封装 `src/api/client.ts`：`credentials:'include'`、CSRF 头、401 处理、`AbortSignal` |
| 样式 | `src/styles/tokens.css` 珍珠黑主题 token；`data-theme="dark|light"` |
| 持久化 | 仅 localStorage：主题 `hub.theme`、侧栏折叠 `hub.sidebar-collapsed`；不存账号秘密 |
| 测试 | Vitest 2.1，纯 TS；8 个测试文件 / 71 条用例 |

### 1.2 组件清单

| 文件 | 职责 | M12-A 动作 |
|---|---|---|
| `src/App.vue` | 根组件、Toast、全局错误提示 | 保留 |
| `src/components/AppShell.vue` | 应用骨架 | 重写：双层 Grid、`100dvh`、单一滚动容器、移动抽屉 |
| `src/components/AppSidebar.vue` | 主导航、分组、折叠 | 重写：232/68px、三组、移动抽屉、焦点管理；移除只读/版本说明 |
| `src/components/AppTopbar.vue` | 顶栏、面包屑、主题、用户菜单、刷新 | 重写：64px、面包屑、移动汉堡；演示角标仅 env 开关时出现 |
| `src/components/AppModal.vue` | 通用弹窗 | 保留 |
| `src/components/AppIcon.vue` | 本地 SVG 图标 | 保留 |
| `src/components/ConfirmDialog.vue` | 二次确认 | 保留 |
| `src/components/CopyButton.vue` | 复制 | 保留 |
| `src/components/EmptyState.vue` / `ErrorState.vue` / `SkeletonBlock.vue` | 空/错/骨架状态 | 保留并复用于供应商页 |
| `src/components/StatusBadge.vue` | 状态徽标 | 保留 |
| `src/components/ToastHost.vue` | 轻提示 | 保留 |
| `src/components/RunTable.vue` | 任务记录表 | 保留；详情页复用并加账号筛选 |
| `src/components/TaskDrawer.vue` | 任务详情抽屉 | 保留；详情页复用 |
| `src/components/ScheduleEditor.vue` | 签到时间编辑 | 保留 |
| `src/components/NewAccountDialog.vue` | 新建账号 | 保留；详情页复用 |
| `src/components/AuthTokenDialog.vue` | 测试令牌录入 | 保留，仅在 `VITE_ENABLE_SIM=1` 的旧账号页出现；新供应商页不使用 |
| `src/components/providers/ProviderCard.vue` | 供应商卡片 | 新增 |
| `src/components/providers/ProviderFilterBar.vue` | 搜索/绑定/区域筛选 | 新增 |
| `src/components/icons/paths.ts` | 图标路径 | 补充所需图标 |

### 1.3 视图与路由

| 路径 | 视图 | 说明 |
|---|---|---|
| `/login` | `views/LoginView.vue` | 保留；真实后端登录 |
| `/` | `views/OverviewView.vue` | 保留总览；内部链接改到 `/runs`、`/runs?tab=balances` |
| `/providers` | `views/providers/ProviderCatalogView.vue` | 新增供应商目录（P0-3） |
| `/providers/:providerId` | `views/providers/ProviderDetailView.vue` | 新增平台详情（P0-3） |
| `/accounts` | `views/AccountsView.vue` | 保留账号管理 |
| `/schedule` | `views/ScheduleView.vue` | 保留签到任务 |
| `/runs` | `views/RecordsView.vue` | 执行记录（原 `/records` 的新地址） |
| `/settings` | `views/SettingsView.vue` | 保留设置；新增「关于」分组与版本 |
| `/records` | 重定向 `/runs` | 保留 query/hash |
| `/balances` | 重定向 `/runs?tab=balances` | 保留旧书签 |
| `/logs` | 重定向 `/runs` | 保留旧书签 |
| `/tasks` | 重定向 `/schedule` | 保留旧书签 |
| 其他 | 重定向 `/` | 兜底 |

路由 meta 统一为 `public/title/breadcrumb`；面包屑分组：工作台、任务管理、系统。导航顺序：总览、供应商、账号管理 / 签到任务、执行记录 / 系统设置。

### 1.4 Store 与数据流

| Store | 作用 | 与供应商页关系 |
|---|---|---|
| `session` | 登录、`/auth/session`、CSRF、退出 | 全局 |
| `platforms` | `/platforms` 平台清单 | 目录卡片和详情头部 |
| `accounts` | `/accounts` 分页查询、增删改、授权、校验 | 平台账号、详情账号列表 |
| `balances` | `/balances`、余额刷新任务 | 详情额度摘要、额度明细 |
| `jobs` | `/jobs` 记录、任务详情、取消 | 今日签到状态、详情记录 |
| `settings` | `/settings`、调度状态 | 顶栏调度状态、设置页 |
| `summary` | `/summary` 总览聚合 | 目录三摘要和总览 |
| `today` | 当日任务索引 | 卡片「今日已签」 |
| `ui` | 主题、侧栏、移动抽屉、刷新 tick、Toast | 全局骨架 |

账号实体仍以 `accounts` store 为单一事实来源；供应商页只缓存平台 ID、筛选条件和当前页，不复制账号状态。

### 1.5 真实 API 映射（对照 11.md §11.1）

实际前缀均为 `/api/v1`；下表「现状」来自本机真实后端与 OpenAPI/路由实测。

| 11.md 建议 | 实际端点 | 前端使用 | 差异 / 现状 |
|---|---|---|---|
| `GET /platforms` | `GET /api/v1/platforms` → `{items: Platform[]}` | 目录、详情、账号页 | 有 `platform_id/display_name/region/unit/capabilities/live_enabled/manual_only/account_count/disabled_reason`；**无 `availability`、`allowed_auth_modes`、品牌色/Logo** |
| `GET /accounts?platform=` | `GET /api/v1/accounts?platform=&status=&cursor=&limit=` | 详情账号列表按平台锁定 | 有 `next_cursor`；**无 `GET /accounts/{id}`（实测 404）**，详情不按 ID 拉单账号 |
| `POST /accounts` | `POST /api/v1/accounts` `{platform_id,label}` | 详情「添加账号」 | 仅自动能力平台可创建；仅人工平台按钮禁用 |
| `PATCH /accounts/{id}` | `PATCH /api/v1/accounts/{id}` | 账号启用/停用、改名 | 成功返回账号 |
| `DELETE /accounts/{id}` | `DELETE /api/v1/accounts/{id}` | 删除账号 | 现有业务语义 |
| `POST /accounts/{id}/authorization/start` 或 `/auth/sessions` | 代码保留 `/authorization/start`、`/authorization/token` 封装，但真实后端未实现通用会话；仅 `POST /accounts/{id}/authorization/cli` 可用（WorkBuddy CN） | 详情「登录」只调用 CLI 入口 | **不做双发**；非 WorkBuddy 显示「待接入」，不伪造登录方式 |
| `GET /auth/sessions/{id}` | 无 | 不调用 | 详情用 `GET /accounts/{id}/authorization/status` |
| `DELETE /accounts/{id}/authorization` | `DELETE /api/v1/accounts/{id}/authorization` | 解除授权 | 成功返回 204 |
| `POST /accounts/{id}/validate` | `POST /api/v1/accounts/{id}/validate` | 校验账号 | 返回 `job_id`，再轮询任务 |
| `POST /jobs/balance` | `POST /api/v1/jobs/balance` `{account_ids,mode}` | 刷新余额、单账号余额查询 | 返回 202 + `job_ids/skipped/cached` |
| `POST /jobs/checkin` | `POST /api/v1/jobs/checkin` `{account_ids,mode}` | 签到（详情页） | 返回 202 + `job_id` |
| `GET /jobs/{id}` | `GET /api/v1/jobs/{id}` | 任务轮询、抽屉详情 | 有阶段/结果/错误 |
| `GET /balances?account_id=` | `GET /api/v1/balances[?account_id=]`；另有 `GET /api/v1/balances/history?account_id=&from=&to=` | 详情额度摘要、额度明细 | 支持单账号查询；**不支持按平台过滤**，详情按平台在前端分组 |
| `GET/PUT /accounts/{id}/schedule` | `GET/PUT /api/v1/accounts/{id}/schedule` | 编辑签到时间 | 保留调度器语义 |
| `GET /summary` | `GET /api/v1/summary?date=` | 全局/供应商摘要 | 有业务日与平台汇总 |
| `GET /jobs` | `GET /api/v1/jobs?date=&platform_id=&state=&cursor=&limit=` | 执行记录、详情记录 | **无 `account_id` 参数**；详情页「账号筛选」只能对已加载页做客户端筛选并明示 |
| （11.md 未列） | `GET/PUT /api/v1/settings`、`POST /notifications/test`、`GET /health/ready` | 设置、通知、健康状态 | 保留 |
| （11.md 未列） | `POST /auth/login`、`GET /auth/session`、`POST /auth/logout` | 登录/会话/退出 | Cookie 会话 + CSRF |

### 1.6 真实后端事实（2026-12-17 实测）

- 平台 8 个：`minimax_cn`(0 账号)、`workbuddy_cn`(1)、`lobsterai`(2)、`trae_cn`(2)、`qoder_cn`(2)、`qwen_office`(0，仅人工)、`codearts_doer`(0，仅人工)、`doubao_work`(0，仅人工)。
- 5 个自动能力平台全部 `live_enabled=false`，`evidence=SYNTHETIC`，因此目录显示「部分可用」，**没有任何平台显示「已接入」**。
- 3 个仅人工平台显示「未接入」，添加账号禁用，不显示自动签到/余额能力。
- 账号总数 7，状态均为 `VALID`；授权方式为 `MOCK_TOKEN`，默认真实构建下不显示（`VITE_ENABLE_SIM=1` 才显示），卡片显示「授权方式 —」。
- 当日 summary：执行 9、成功 4、已领 1、待处理 1；平台额度 lobsterai 450、trae 620、qoder 500；异常 7。
- 余额 6 条，含不同单位；`/balances` 无平台过滤参数。

### 1.7 待接入 / 契约缺口

1. **平台授权方式**：无 `allowed_auth_modes`。当前只从账号 `auth_status` + `authorization/status.mode` 推导；不能凭空列出 OAuth/CLI/Token。
2. **通用授权会话**：无 `/auth/sessions`；只有 WorkBuddy CN 的 CLI 读取。其他平台的「登录」入口列为后续接入，不伪造。
3. **账号详情**：`GET /accounts/{id}` 实测 404，详情页只使用列表数据与本页操作返回。
4. **按账号过滤任务**：`/jobs` 无 `account_id`，详情「执行记录」的账号筛选仅在当前已加载页内生效，并显示提示。
5. **平台级余额/账号聚合**：无 provider 聚合端点；目录账号总数用 `platform.account_count`，今日已签由当日任务推导；没有 `eligibleToday`，不补 0。
6. **品牌资源**：无 Logo/品牌色字段，卡片用名称首字母 monogram。
7. **真实写入**：全部平台 `live_enabled=false`，无法验证真实 OAuth、真实签到/余额写入和 `AVAILABLE` 分支。
8. 余额趋势/历史对比接口存在雏形，但 M12-C 才做，本轮不接。

## 2. P0-2 应用骨架与导航

### 2.1 布局

- `AppShell` 改为双层 Grid：外层 `grid-template-columns: var(--sidebar-width) minmax(0,1fr)`，内层 `grid-template-rows: var(--topbar-h) minmax(0,1fr)`。
- `height: 100dvh; overflow: hidden`；仅 `.app-scroll` 滚动，页面本身不再出现第二条滚动条。
- 桌面侧栏 232px，折叠 68px；顶栏 64px；移动顶栏 56px。
- 内容区 padding 24/28/32（移动 16/20），`min-width: 0`，长内容可换行，避免把 Grid 撑破。
- 路由切换重置 `.app-scroll` 到顶部；目录→详情会保存列表滚动位置并在返回时恢复（实测 200px 恢复）。

### 2.2 侧栏

- 分组：工作台（总览、供应商、账号管理）、任务管理（签到任务、执行记录）、系统（系统设置）。
- 44px 行高，2px 左侧 active 指示条，图标 + 文本。
- 折叠按钮持久化到 `localStorage['hub.sidebar-collapsed']`；刷新后保持 68px（实测）。
- 移除底部的「只读说明」和版本号；版本移到设置「关于」。
- <768px：固定抽屉 280px（`max-width: calc(100vw - 48px)`），遮罩，打开时锁定背景滚动，Escape 关闭，关闭后焦点回到汉堡按钮；抽屉内 Tab 焦点限制在侧栏。

### 2.3 顶栏

- 左侧面包屑由 `route.meta.breadcrumb` 生成（工作台 / 供应商 / 平台详情）。
- 调度状态、刷新、主题切换、用户菜单保留。
- 主题按钮 aria-label 随当前主题变化（「切换到浅色主题」/「切换到深色主题」）。
- 演示 chip 仅在 `VITE_ENABLE_SIM==='1' || VITE_API_MOCK==='1'` 时出现；真实构建常量不存在。
- 移动端显示汉堡按钮「打开导航」。

### 2.4 主题与动效

- `tokens.css` 重写为 v2 深/浅两套：背景、表面、边框、文字、强调、状态色、阴影、圆角、字号、间距。
- 过渡 160–200ms（`--motion` / `--motion-fast`），使用 `cubic-bezier`；`prefers-reduced-motion: reduce` 下关闭位移/过渡（实测卡片 `transition-property: none`）。
- 除 token 文件外无散落硬编码十六进制色值；深色/浅色均通过 CSS 变量切换，不重载页面。
- 侧栏/卡片/按钮均保留 `:focus-visible` 轮廓。

## 3. P0-3 供应商目录与平台详情

### 3.1 `/providers` 目录

- 顶部三摘要：平台总数、已配置平台（`account_count>0`）、绑定账号总数（来自 `platforms + accounts`，不是当前页计数）。
- 搜索 300ms 防抖；按名称、`platform_id`、区域、单位匹配。
- 绑定筛选：全部 / 已绑定 / 待绑定；区域筛选来自真实 `region`。
- 筛选写入路由 query（`q/binding/region`），支持直接打开带筛选地址恢复；「清除筛选」同时清空 query 和输入。
- 网格：≥1200 4 列、≥820 3 列、≥540 2 列、否则 1 列（按视口宽度，CSS media query）。实测 1440/1280=4、1024=3、390=1。
- 整张卡片是一个 `RouterLink` 覆盖层，Tab 可达，Enter 进入详情；hover/focus 显示箭头。
- 状态双轴：主状态（未接入/部分可用/已绑定/需处理）+ 能力状态（可签到 / 仅查询），未知显示「—」；仅人工平台显示「仅人工 / 未接入」，不显示自动签到。
- 不出现常驻「模拟数据」角标；后端 `disabled_reason` 原文只在详情作为限制说明展示。
- 加载骨架 8 张；空平台、加载失败、筛选无结果三种状态都有标题、说明和可执行按钮。
- 添加平台/新增平台入口不存在，未实现的「添加平台」不放置可点击假按钮。

### 3.2 `/providers/:providerId` 详情

- 头部：返回、monogram、平台名、区域/单位、主状态、授权方式、`disabled_reason`、刷新余额、添加账号。
- 四个摘要：账号总数、已授权、今日签到（已确认 / 账号数）、待处理（登录失效或异常任务）；未知不补 0。
- 四个页签：账号列表、额度明细、执行记录、平台接入说明；页签写入 `?tab=`，直接刷新/直达按 query 恢复（实测）。
- 平台切换：`watch(providerId)` 中止所有在途请求、清空旧平台页/账号/余额/记录，重新拉取；AbortController 防止旧响应回写。
- 非法 ID：显示「找不到这个平台」、解释与「返回供应商列表」，不白屏。
- 账号列表：游标分页（每页 12），`next_cursor` 存在时显示加载更多；真实数据每平台 ≤2 个账号，因此本轮没有触发下一页（见未测项）。
- 账号卡片：余额/单位、今日领取、历史快照、签到计划、到期、状态、最后同步；操作有查余额、签到/查询、登录（仅 CLI 平台）、启用/停用、解除授权、删除、更多菜单。写操作都经确认，失败展示服务端错误。
- 任务按钮只在支持对应能力时出现；仅人工平台只显示「仅查询」说明，不提供假签到。
- 记录页签复用 `RunTable` + `TaskDrawer`；账号筛选是客户端筛选并明确标注数据范围。
- 账号卡片 >900px 两列，否则一列（实测 1280/1024=2、390=1）。
- 所有第三方文本按文本渲染，无 `v-html`；无外链/脚本注入。

### 3.3 状态映射集中化

`src/utils/statusMap.ts` 是唯一映射入口：

- `providerAvailability(platform)`：`manual_only` → `NOT_IMPLEMENTED`；无自动能力 → `NOT_IMPLEMENTED`；`live_enabled` → `AVAILABLE`；否则 `PARTIAL`。
- `bindingState(accounts)`：无账号 / 已绑定 / 需处理（EXPIRED/REVOKED/REVIEW）。
- `capabilityState(platform, capability)`：仅人工 → `MANUAL_ONLY`；无能力 → `DENIED`；`live_enabled` → `VERIFIED_ALLOWED`；否则 `UNKNOWN`。
- `providerAuthModes` 只汇总真实账号的授权方式；无数据返回空数组，不编造。
- `providerInitial`、`regionLabel`、`accountNeedsAttention`、`buildProviderCard` 等 ViewModel 均不补默认业务值。

## 4. 变更文件

修改：

- `src/router/index.ts`
- `src/components/AppShell.vue`
- `src/components/AppSidebar.vue`
- `src/components/AppTopbar.vue`
- `src/styles/tokens.css`
- `src/views/OverviewView.vue`（旧链接改 `/runs`）
- `src/views/SettingsView.vue`（版本/运行环境/数据源移入「关于」，默认展开）
- `dist/**`（重建）

新增：

- `src/components/providers/ProviderCard.vue`
- `src/components/providers/ProviderFilterBar.vue`
- `src/views/providers/ProviderCatalogView.vue`
- `src/views/providers/ProviderDetailView.vue`
- `src/utils/statusMap.ts`
- `src/utils/appScroll.ts`
- `tests/statusMap.spec.ts`
- `verification/m12a/**`
- `REPORT-M12A.md`

未改：`src/api/**`、`src/stores/**`、`src/mock/**`、`src/views/AccountsView.vue`、`src/views/ScheduleView.vue`、`src/views/RecordsView.vue` 等既有业务逻辑（只通过新页复用）。已删除临时文件 `src/components/AppSidebar.vue.bak-m12a`。

## 5. 验证结果

### 5.1 构建与单测

```text
cd frontend
npm run build   # vue-tsc --noEmit -p tsconfig.app.json && vite build
# ✓ 128 modules transformed，dist 重建成功

npm run test    # vitest run
# Test Files  8 passed (8)
# Tests       71 passed (71)
```

`statusMap.spec.ts` 11 条覆盖：仅人工/部分可用/可用分支、manual_only 与自动能力并存、绑定状态、卡片计数、授权方式不编造、区域/首字母降级等。

### 5.2 真实后端浏览器验收

脚本：`%TEMP%\m12a-cdp.mjs`、`%TEMP%\m12a-extra.mjs`（临时文件，不在交付目录）。结果 JSON：

- `verification/m12a/cdp-m12a.json`：61 项，61 PASS。
- `verification/m12a/cdp-m12a-extra.json`：10 项，10 PASS。

覆盖：

- 真实登录表单（`admin`）→ 进入控制台；页面无 mock 提示。
- 1440/1280/1024/390：无横向溢出、单一滚动容器、侧栏 232/顶栏 64、4/4/3/1 列。
- 目录三摘要、无「模拟」常驻标记。
- 筛选 URL 恢复、清除、300ms 防抖、整卡键盘 Enter。
- 详情 query 页签恢复、非法 ID、仅人工平台、四摘要、2/1 列、面包屑。
- 移动抽屉滑入、遮罩、Escape 关闭并焦点回到汉堡；reduced-motion；深/浅主题。
- 侧栏折叠 68px、刷新持久化；列表→详情→返回滚动恢复；版本只在设置-关于。
- 旧路由 `/records?...`→`/runs?...`、`/balances`→`/runs?tab=balances`。
- 既有 `/`、`/accounts`、`/schedule`、`/runs`、`/settings` 1440 可打开且无溢出。
- 登录后无控制台异常/错误；登录前 `/auth/session` 的 401 是预期。

截图（`frontend/verification/m12a/`）：

| 文件 | 内容 |
|---|---|
| `catalog-1440.png` / `catalog-1280.png` / `catalog-1024.png` / `catalog-390.png` | 目录四档宽度 |
| `catalog-filter-1440.png` | 搜索+绑定+区域筛选 |
| `catalog-light-1440.png` | 浅色主题 |
| `catalog-mobile-drawer-390.png` | 移动抽屉打开 |
| `detail-accounts-1440.png` / `-1280.png` / `-1024.png` / `-390.png` | 详情账号页四档宽度 |
| `detail-balances-1440.png` | 额度明细页签 |
| `detail-invalid-1440.png` | 非法平台 ID |
| `detail-manual-1440.png` | 仅人工平台（添加账号禁用） |
| `overview-1440.png` / `accounts-1440.png` / `schedule-1440.png` / `runs-1440.png` / `settings-1440.png` | 既有页面回归 |

### 5.3 宽度结论

| 视口 | 目录列数 | 详情账号列数 | 溢出 | 滚动 |
|---|---|---|---|---|
| 1440×900 | 4 | 2 | 无 | 仅内容区滚动 |
| 1280×800 | 4 | 2 | 无 | 仅内容区滚动 |
| 1024×768 | 3 | 2 | 无 | 仅内容区滚动 |
| 390×844 | 1 | 1 | 无 | 仅内容区滚动；抽屉为覆盖层 |

## 6. 未测试 / 无法验证

1. 账号游标分页「加载更多」：真实后端每平台最多 2 个账号，未产生 `next_cursor`，代码路径已实现但未用真实数据触发。
2. 添加账号、签到、刷新余额、登录 CLI、解除授权、启用/停用、删除：未对真实库执行写操作，避免改变演示数据；UI 禁用态/确认框已验证，服务端成功路径未实跑。
3. 非 WorkBuddy 的真实 OAuth/Token 登录：后端没有通用授权会话，无法验证。
4. `AVAILABLE` 与 `DISABLED` 分支：所有平台 `live_enabled=false`，且 Platform 无独立停用字段，真实环境不可达；仅单测覆盖推导规则。
5. 平台快速切换的 Abort 竞态：逻辑已接入 AbortController + providerId 重置，但没有用两个持续慢请求做压力复现。
6. 账号筛选执行记录：`/jobs` 无 `account_id`，只验证了当前页客户端筛选，未验证跨页过滤。
7. Safari/Firefox、真实触摸设备、屏幕阅读器仅限 Chromium + 键盘模拟；Tab 焦点陷阱只做了 Escape/焦点返回与基础键盘路径。
8. 1200/820/540 精确边界、1024 以下详情页极端长文本未逐像素截图；仅按四档常用宽度验收。

## 7. 回滚

本项目根目录当前没有 `.git`，不能直接 `git checkout`。回滚步骤：

1. 备份/恢复上一版 `frontend/`（M11 交付归档或发布包）。
2. 若只回滚本轮新增页面：
   - 删除 `src/views/providers/`、`src/components/providers/`、`src/utils/statusMap.ts`、`src/utils/appScroll.ts`、`tests/statusMap.spec.ts`、`verification/m12a/`、`REPORT-M12A.md`。
   - 恢复 `src/router/index.ts`、`src/components/AppShell.vue`、`AppSidebar.vue`、`AppTopbar.vue`、`src/styles/tokens.css`、`src/views/OverviewView.vue`、`src/views/SettingsView.vue` 的 M11 版本。
3. `cd frontend && npm run build` 重建 `dist`；`npm run test` 确认回到 M11 的用例数。
4. 若已部署，用上一版 `dist` 覆盖静态资源并刷新缓存；后端、数据库、调度器无需回滚（本轮未改）。

## 8. 结论

P0-1～P0-3 已完成并只在 `frontend/**` 内交付：骨架/导航/主题/响应式、供应商目录、平台详情均接真实后端；构建、71 条单测、61+10 项真实浏览器验收全部通过，`dist` 已重建。剩余阻塞集中在后端契约缺口（授权方式、通用授权会话、按账号过滤任务、账号详情、平台聚合），已在 §1.7 与 §6 列明，未用假数据或假接口填充。
