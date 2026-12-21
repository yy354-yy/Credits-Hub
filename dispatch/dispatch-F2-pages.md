# 派单 F2（DeepSeek bot：额度前端）业务页面按 Chronicle 重构

- 项目根：`D:\AI-Credits-Hub`（只在 `frontend\` 内写）
- 必读（先读，后动手）：
  1. `D:\AI-Credits-Hub\dispatch\DESIGN-chronicle-frontend.md`（冻结设计约定）
  2. 参考模板：按 DESIGN 第 0 节 clone 到 `%TEMP%\ref-chronicle`，读 `app/(shell)/*/page.tsx`、`kit/widgets/*`、`kit/data-table/*`、`app/(shell)/users/page.tsx`、`app/(shell)/page.tsx`
  3. 现状：`frontend/src/views/{OverviewView,AccountsView,RecordsView,CheckinConfigView,AgentSetupView}.vue`、`src/views/providers/*`、`src/components/{overview,accounts,providers}/*`、`AccountTable.vue`、`RunTable.vue`、`TaskDrawer.vue`、`NewAccountDialog.vue`
- 栈不变：Vue 3.5 + Vite 6 + TS + Pinia，不引新依赖，不写 mock，不碰后端。

## 你负责的页面与文件

1. `OverviewView.vue` + `src/components/overview/*`：4 个统计卡（沿用 `overviewMetrics.ts` 现有算口径，不新增指标来源）→ 主图表卡（近 7/30 天额度变化，**纯 SVG** 折线/柱 + 网格 + 悬停读数，无图表库）→「需要关注」列表卡（失败任务 / 即将过期账号，数据来自现有 store）→ 最近任务表。
2. `AccountsView.vue` + `src/components/accounts/*` + `AccountTable.vue` + `AccountCreateDrawer.vue` + `NewAccountDialog.vue`：改成数据表范式——工具栏（搜索、状态 chips 筛选、列显隐、刷新、导出 CSV）、表头 12px 大写字距、行高 44px、hover 行底、状态 Badge、行操作收进「⋯」、分页 20/50。**所有现有操作入口（登录/校验/改标签/归档/立即查询/签到）一个都不能丢**，抽屉/弹窗内表单逻辑保持。
3. `RecordsView.vue` + `RunTable.vue` + `TaskDrawer.vue`：任务/记录页同样改成工具栏 + 表格 + 分页；任务详情抽屉改右侧 Sheet 版式（两栏：主体 + 元信息卡）。
4. `src/views/providers/*`（ProviderCatalogView、ProviderDetailView）：目录页改卡片网格（状态徽标、能力标签、账号数、最近同步），详情页改「页头 + 标签页 + 两栏（主体/元信息卡）+ 危险操作独立红区」。
5. `CheckinConfigView.vue`、`AgentSetupView.vue`：表单卡片化（分组卡片 + 说明 + 底部固定操作条），逻辑与字段不变。

## 不可触碰

`src/styles/**`（额度前端2 拥有令牌）、`src/components/{AppShell,AppSidebar,AppTopbar,ui,CommandPalette}.vue`、`src/router/**`、`src/stores/ui.ts`、`LoginView.vue`、`SettingsView.vue`、`UsersView.vue`、`src/views/gateway/**`、`src/api/**`、其他 store 的导出签名、`tests/**`、`docs/01-10.md`、`CONTRACT.md`、后端文件。
需要新页面级组件时，放 `src/components/<你的目录>/` 下自建，不要动别人的。

## 并行注意

额度前端2（GLM）正在同时重写令牌（保留旧变量名）与 `src/components/ui/` 原语、外壳。因此：
- 过渡期直接用现有令牌变量名即可，**不要**改 `tokens.css`；
- 它落地 `PageHeader` / `StatCard` / `UiBadge` / `UiTable` / `UiButton` 等原语后，若已存在且 props 够用就直接复用；不存在就用你自建的局部件，别等；
- 构建报错若来自它负责的文件（styles/、AppShell 等）或它尚未完成的原语，记录后继续，不要改它的文件。

## 交付

- 自查：`cd D:\AI-Credits-Hub\frontend; npm run build`、`npx vitest run`（全绿）。构建被别人的在途改动打断时，至少 `npx vue-tsc --noEmit -p tsconfig.app.json` 通过你负责的文件。
- 写 `D:\AI-Credits-Hub\frontend\REPORT-F2.md`：页面 → 改动 → 保留的功能入口清单 → 未做到/风险。
- 回信"额度总控"：中文结论 + REPORT 路径 + 真实 build/test 摘要（通过/失败数），不贴整段日志。

## 口径

- 只声明跑过的命令与真实输出；没做浏览器验证就写"未做浏览器视觉验证"。
- 90 分钟内出第一版；卡住超过 20 分钟立刻回信说明。
