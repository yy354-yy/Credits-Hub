# 派单 F1（GLM bot：额度前端2）设计系统 + 外壳 + 登录/设置/用户/网关页

- 模型：glm-5.3-flash（已设置）
- 项目根：`D:\AI-Credits-Hub`（只在 `frontend\` 内写）
- 必读（先读，后动手）：
  1. `D:\AI-Credits-Hub\dispatch\DESIGN-chronicle-frontend.md`（冻结设计约定）
  2. `D:\AI-Credits-Hub\frontend\src\styles\tokens.css`、`src\components\{AppShell,AppSidebar,AppTopbar}.vue`、`src\stores\ui.ts`、`src\main.ts`
  3. 参考模板：按 DESIGN 文档第 0 节 clone 到 `%TEMP%\ref-chronicle`，读 globals.css / kit/shell / components/ui / app/(auth)/sign-in-3
- 当前状态：Vue 3.5 + Vite 6 + TS + Pinia，珍珠黑深色控制台，`npm run build`（vue-tsc + vite build）与 `npx vitest run`（95 例）当前应为绿，先自己跑一遍留基线。

## 你负责的文件（只有这些可写）

1. `frontend/src/styles/tokens.css`：整体改成 Chronicle 令牌（明/暗两套 + 旧名别名），可新增 `frontend/src/styles/chronicle.css` 放通用类与动效。
2. `frontend/src/components/ui/`（新建目录）：最小可复用原语，每个一个 SFC + 导出说明：
   `UiButton.vue`(variant: primary/secondary/ghost/outline/destructive, size sm/md/lg, loading, icon-only)
   `UiCard.vue`(标题/描述/操作插槽)、`UiBadge.vue`(tone: success/warning/danger/info/neutral)、`UiInput.vue`、`UiTextarea.vue`、`UiSelect.vue`、`UiSwitch.vue`、`UiCheckbox.vue`、`UiTabs.vue`、`UiDialog.vue`、`UiSheet.vue`（右滑抽屉）、`UiDropdown.vue`、`UiTable.vue`（+ 表头/空态/骨架插槽）、`UiPagination.vue`、`UiTooltip.vue`、`UiKbd.vue`、`UiSkeleton.vue`、`PageHeader.vue`、`StatCard.vue`、`EmptyState.vue`（与现有 components/EmptyState.vue 共存，后者保留）。
   全部用 scoped CSS + 令牌，无新依赖，支持键盘可达与 aria。
3. `frontend/src/components/AppShell.vue`、`AppSidebar.vue`、`AppTopbar.vue`：按 DESIGN 第 3 节重做外观与折叠/抽屉/面包屑/用户菜单/主题切换（保留现有行为与 store 接口）。
4. 新建 `frontend/src/components/CommandPalette.vue`（⌘K：页面跳转 + 账号按名称搜索，调用现有 stores，无新数据源）。
5. `frontend/src/stores/ui.ts`：新增 `themeMode: 'light'|'dark'|'system'`（localStorage 持久化，作用到 `<html data-theme>`）、`commandOpen`；不要改既有字段语义。`index.html` 可加首屏主题引导脚本。
6. `frontend/src/views/LoginView.vue`：左右分栏版式，保留全部登录方式与逻辑不动。
7. `frontend/src/views/SettingsView.vue`、`UsersView.vue`、`GatewayView` 三页（`src/views/gateway/*` 的 GatewayStatsView、GatewayLogsView、ZmStatsView）：按 DESIGN 第 4 节页面模式重做（PageHeader、二级导航、卡片、表格、筛选、分页、行菜单）。

## 不可触碰

`src/api/**`、`src/router/**`、`src/stores/{accounts,jobs,platforms,session,settings,summary,today,balances}.ts`、`tests/**`、`src/views/` 下其他页面（总览/供应商/账号/记录/签到配置/代理设置属于额度前端）、`docs/01-10.md`、`CONTRACT.md`、后端任何文件。需要改这些就在 REPORT 里写清楚原因，等我处理。

## 并行注意

额度前端（DeepSeek）同时在改总览/供应商/账号/记录等页面，会调用你新加的令牌与 ui 原语。所以：
- 令牌改造**必须保留旧变量名**，让它的页面在过渡期仍能构建；
- 你的 `ui/` 原语先落地、后在 REPORT 里列出组件名+props 清单，便于它跟进采用；
- 构建报错若来自它负责的文件，记录后继续，不要改它的文件。

## 交付

- 改完自查：`cd D:\AI-Credits-Hub\frontend; npm run build`（必须过）、`npx vitest run`（全绿）。
- 写 `D:\AI-Credits-Hub\frontend\REPORT-F1.md`：改了哪些文件、组件清单与用法示例、令牌映射表、明/暗主题差异、未做到的部分、风险。
- 回信给"额度总控"：一段中文结论 + REPORT 路径 + 真实 build/test 输出摘要（通过数 / 失败数），不要贴整段日志。

## 口径

- 只声明跑过的命令与真实输出；未跑浏览器就说"未做浏览器视觉验证"。
- 90 分钟内出第一版；卡住超过 20 分钟立刻回信说明卡在哪，不要静默。
