# F2 业务页面 Chronicle 重构

日期：2026-12-17 · 范围：仅 `frontend/` 内本 bot 负责的页面与 `src/components/` 下自有目录
设计依据：`dispatch/DESIGN-chronicle-frontend.md`（冻结版）

## 结论

总览、账号、记录、供应商、签到配置、接入指南六个业务页面已按 Chronicle 语言重构：统一页头、卡片化、数据表范式、右侧 Sheet、底部固定操作条。未新增依赖、未引入模拟数据、未改后端与接口契约；所有原有操作入口与表单逻辑保留。

**验证**（实际执行）：
- `npx vitest run`：**17 个测试文件 / 164 条用例全部通过**。
- `npx vue-tsc --noEmit -p tsconfig.app.json`：本 bot 改动文件 **0 错误**；仍报 4 条错误，全部来自并行进行的 `额度前端2` 文件（`AppShell.vue` 找不到 `./CommandPalette.vue`、`ui/StatCard.vue`、`ui/UiInput.vue`、`stores/ui.ts`）。
- `npx vite build`：**失败**，唯一原因 `AppShell.vue` 引用的 `CommandPalette.vue` 不存在（属 `额度前端2` 正在改动范围）。生产构建因此未完成。
- 未做浏览器视觉验证（无 Playwright/CDP 截图）。

## 页面与改动

### 1. 总览 `views/OverviewView.vue` + `components/overview/*`
- 新增共享 `components/chronicle/PageHeader.vue`（标题 / eyebrow / 描述 / 右侧操作 / meta 插槽，移动端堆叠）与 `components/chronicle/StatCard.vue`（标签、30px 等宽数字、注释、趋势插槽）。
- 顶部：页头（业务日期 · 时区 · 更新时间）+ 刷新 / 管理账号 / 全部签到。
- 4 张统计卡沿用 `overviewMetrics.ts` 既有指标，不新增指标来源。
- 主图表卡：新增 `components/overview/BalanceTrendChart.vue`，纯 SVG 折线 + 网格 + 悬停十字线与数值读注，7/30 天切换、单位下拉；数据来自最近 100 条任务中 SUCCESS/ALREADY 且 `result.reward` 有效的奖励汇总，按日补齐 0；卡片明确标注「签到入账 / 基于最近 N 条任务 / 不同单位不合并」。
- 「需要关注」卡：失败/异常任务（前 5）、7 天内到期额度桶（前 4）、后端 incidents（前 3）；沿用原 `runTodo`、`rowFeedback`、跳转等处理。
- 最近任务：复用 `RunTable`，显示前 8 条，点击打开原任务抽屉。
- 保留原批量签到进度卡、错误/骨架/空态、所有既有抽屉与轮询逻辑。

### 2. 账号 `views/AccountsView.vue` + `components/accounts/*` + `AccountTable.vue`
- 页头：标题 / eyebrow（业务日期 · 供应商数）/ 刷新 / 导出 CSV / 添加账号。
- 工具栏：搜索、平台、登录状态 chips（来自 `AUTH_FILTER_OPTIONS`）、更多筛选（任务状态 / 启用状态 / 清除）、列显示菜单、全选、卡片/表格切换、每页 20/50、分页说明。
- `AccountTable`：新增 `columns?: string[]` 控制列可见性；表头 11px / 0.08em 字距、38px 高；数据行 44px、悬停背景；状态 Badge、额度、签到、排程、同步列保留；≤900px 折叠为卡片。
- 行操作：保留原有快捷按钮（余额、签到、登录/重授权）并全部并入「⋯」菜单；`AccountMoreMenu` 新增「登录/重新授权」「立即查询额度」「立即签到」，原有改名、任务配置、续期、额度明细、日志、启停、解除授权、删除全部保留。
- CSV 导出：导出当前页筛选后的账号（UTF-8 BOM，文件名 `accounts-page-N.csv`），通过 `ui.notify` 提示。
- 分页/筛选语义未改：服务端仅平台/状态/cursor/limit；任务/名称/启用筛选仍是当前页客户端过滤，界面已注明。

### 3. 记录 `views/RecordsView.vue` + `RunTable.vue` + `TaskDrawer.vue`
- 页头 + 工具栏：账号/任务 ID/平台搜索、日期、平台、范围 chips（只看需要关注 / 全部）、每页 20/50、刷新。
- 运行记录表：`RunTable` 表头改为 11px / 0.08em 字距，行高 44px；页面内分页（上一页/下一页/第 N 页与条数）；空态按范围区分。
- 额度历史 Tab 保留原 SVG 图表与查询逻辑。
- `TaskDrawer`：改为右侧 Sheet，宽度 760px，两栏（主体：状态/说明/结果/阶段时间线；右栏：基本信息与 trace_id 元信息卡），移动端单列；保留焦点陷阱、Esc 关闭、2 秒轮询、任务取消与 409 失败提示。
- 修复 `TaskDrawer.vue` 缺失的 `ErrorState` 导入（原模板已使用但未引入）。

### 4. 供应商 `views/providers/*`
- 目录页：改用共享页头；保留三格摘要、筛选栏与 1/2/3/4 列卡片网格。
- `ProviderCard`：状态徽标 + 能力标签（签到/领取/余额/仅人工/能力未声明）+ 三列元信息（账号数、签到、最近同步）；`statusMap.ts` 的 `ProviderCardVM` 新增 `lastSyncAt`（取该平台账号 `last_checked_at` 最大值），不新增接口。
- 详情页：保留页头、摘要统计、四个 Tab；信息 Tab 为两栏卡片；新增独立红框「危险操作」区，说明删除/解除授权需在账号「⋯」中二次确认（操作本身仍走原确认弹窗，不新增逻辑）。

### 5. 签到配置 `views/CheckinConfigView.vue`
- 共享页头；时间卡与账号分组卡保留，说明文案保留；新增底部粘性操作条（未保存提示、已选数量、撤销改动、保存），移动端按钮拉通；校验与时区/兜底逻辑未改。

### 6. 接入指南 `views/AgentSetupView.vue`
- 共享页头（含 Base URL meta）；原有 8 个卡片分区保留；新增底部粘性「复制 Base URL / 复制模型列表」操作条；片段与 FAQ 逻辑未改。

## 原有操作入口保留清单

| 页面 | 入口 | 状态 |
| --- | --- | --- |
| 总览 | 刷新、管理账号、全部签到、单条待办执行、任务详情、批量进度 | 保留 |
| 账号 | 添加账号、刷新、导出 CSV、搜索、平台/状态/任务/启用筛选、列显示、全选、卡片/表格、每页与分页 | 保留/新增 |
| 账号行 | 余额查询、签到、登录/重授权、改名、任务配置、续期（WorkBuddy）、额度明细、日志、启停、解除授权、删除 | 快捷按钮 + ⋯ 菜单双入口 |
| 记录 | 刷新、搜索、日期/平台/范围筛选、分页、任务详情、额度历史、查询余额 | 保留 |
| 任务抽屉 | 刷新、关闭、Esc、取消任务（QUEUED）、阶段时间线、trace_id 复制 | 保留 |
| 供应商目录 | 搜索、绑定状态/区域筛选、清除、进入详情、滚动位置恢复 | 保留 |
| 供应商详情 | 刷新余额、添加账号、Tab 切换、账号筛选、卡片/表格、单账号全部操作与确认弹窗 | 保留 |
| 签到配置 | 刷新、时间/兜底/时区、全选/全不选、分组勾选、保存、撤销 | 保留/新增撤销 |
| 接入指南 | 刷新模型、全部复制片段、模型列表、FAQ | 保留/新增底部复制 |

## 缺口与风险

1. **生产构建被并行改动阻塞**：`src/components/AppShell.vue` 引用不存在的 `./CommandPalette.vue`，`ui/StatCard.vue`、`ui/UiInput.vue`、`stores/ui.ts` 还有 4 条 TS 错误，均属 `额度前端2` 的 in-flight 改动，本 bot 未触碰。其完成后需重新跑 `npm run build`。
2. **总览图表数据源**：后端无聚合额度历史接口，`getBalanceHistory` 仅按账号；当前用最近 100 条任务的奖励按日汇总，样本有限，卡片已明示口径，未伪造数据。
3. **未做浏览器视觉验证**：仅类型检查 + 单测；交互态（悬停、Sheet、列菜单、粘性条）需人工过一遍。
4. **共享组件重复**：`额度前端2` 的 `components/ui/StatCard.vue` 若最终稳定，可替换本 bot 的 `chronicle/StatCard.vue`；当前其自身仍报 TS 错误，暂不依赖。
5. **未改全局样式**：`src/styles/**` 仍为珍珠黑 v2 深色 token，本 bot 仅用现有变量，Chronicle 的浅色调需等 `额度前端2` 落 tokens 后复核对比度。
6. 记录页分页为前端分页（后端一次最多 100 条）；如需全量服务端分页需后端提供 jobs cursor + total。
