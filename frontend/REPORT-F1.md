# REPORT-F1 · Chronicle 设计系统重构

- 任务：Chronicle 设计令牌与 `src/components/ui/` 原语，重做外壳、登录、设置、用户管理、网关四页。
- 范围：仅 `frontend/`；未改 `src/api/**`、`src/router/**`、其他 stores、`tests/**`、其他页面、根文档与后端。
- 环境：Vue 3.5 + Vite 6 + TypeScript + Pinia；未新增 npm 依赖，未引入 mock / 模拟模式。
- 结论：**完成并通过自检**；未做浏览器视觉验证。

## 自检结果（真实执行）

```
cd D:\AI-Credits-Hub\frontend
npm run build   → 通过（vue-tsc --noEmit + vite build，✓ built in 1.27s）
npx vitest run  → Test Files 17 passed (17)，Tests 164 passed (164)
```

说明：派单预估测试数为 95，实际仓库当前为 **164**；以上为实际输出。Vitest 覆盖工具函数、store 与账号面板，不覆盖本次重写的页面/外壳，因此测试数不变属预期。

## 改动文件

### 令牌与全局
- `src/styles/tokens.css`：替换为 Chronicle 双主题令牌。旧变量名全部保留为别名，值指向新体系；新增 shadcn 语义令牌、`--chart-1..5`、`--chart-lead`、`--font-mono`、`--sidebar-collapsed-width`、`--surface-shadow(-raised)`、`--page`、`--sidebar-*`、`--info-soft` 等。`.page` / `.page-content` 最大宽度统一为 1400px。新增 `[data-density='compact']` 间距覆盖。文件后半原有工具类（`.btn` `.card` `.table` `.pill` 等）保留不动。
- `src/styles/chronicle.css`（新增）：跨页共享类——`.ui-toolbar`、`.ui-chips/.ui-chip`、`.ui-subnav`、`.ui-form-grid`、`.ui-field/.ui-label/.ui-hint/.ui-error`、`.ui-section-title`、`.ui-divider`、`.ui-detail-grid`、`.ui-danger-zone`、`.ui-stack/.ui-row` 等，以及页面入场动画与响应式规则。
- `src/main.ts`：引入 `chronicle.css`。
- `index.html`：首屏内联主题引导（按 `hub.theme-mode` / 旧 `hub.theme` 设 `<html data-theme>` 与 `color-scheme`，按 `hub.density` 设密度），避免刷新闪烁；同时删除描述里「仅模拟，未获真实平台许可」的过期表述。

### 状态
- `src/stores/ui.ts`：新增 `themeMode: 'light' | 'dark' | 'system'`（`hub.theme-mode`，旧 `hub.theme` 兼容读取，监听系统主题变化）、`density`（`hub.density`）、`commandOpen` 与 `setThemeMode / cycleThemeMode / setDensity / openCommand / closeCommand / toggleCommand`。原有字段与方法（`theme`、`toggleTheme`、`applyTheme`、`sidebarCollapsed`、`accountsView`、`refreshTick`、`notify` 等）语义未变。

### 外壳
- `src/components/AppShell.vue`：保留滚动容器、settings/platforms 预取、路由切换复位、跳转主内容链；新增全局 Ctrl/⌘K 与 Esc 处理，挂载 `CommandPalette`；`app-canvas` 最大宽度 1400；折叠态用 `--sidebar-collapsed-width`。
- `src/components/AppSidebar.vue`：品牌区 + 工作区/平台切换（平台来自 platforms store，链到 `/providers`）、分组导航、活动项左侧 3px 主色条、60px 折叠态图标与悬停提示、底部用户卡（首字母、角色、退出）、移动抽屉（焦点陷阱 / Esc）、折叠开关。
- `src/components/AppTopbar.vue`：面包屑、调度状态、Ctrl/⌘K 搜索入口、三态主题菜单（浅色 / 深色 / 跟随系统）、刷新、用户菜单（设置 / 用户管理 / 退出）、移动端汉堡与折叠按钮；保留原有面包屑与调度状态来源。
- `src/components/CommandPalette.vue`（新增）：⌘K 面板，页面跳转 + 账号搜索（读 `accounts` / `platforms` store），↑↓ 选择、Enter 打开、Esc/遮罩关闭、焦点还原、`role="dialog"/"listbox"`。

### UI 原语（`src/components/ui/`，20 个 SFC + barrel + README）
`UiButton` `UiCard` `UiBadge` `UiInput` `UiTextarea` `UiSelect` `UiSwitch` `UiCheckbox` `UiTabs` `UiDialog` `UiSheet` `UiDropdown` `UiTable` `UiPagination` `UiTooltip` `UiKbd` `UiSkeleton` `PageHeader` `StatCard` `UiEmptyState`（文件 `EmptyState.vue`，避免与既有 `components/EmptyState.vue` 重名），统一从 `@/components/ui` 导出。

用法示例：

```vue
import { UiButton, UiCard, UiBadge, UiTable, PageHeader, StatCard } from '@/components/ui'

<PageHeader title="调用记录" description="每一次 /v1/* 调用都在这里。">
  <template #actions><UiButton variant="secondary" icon="refresh">刷新</UiButton></template>
</PageHeader>

<StatCard label="今日调用" :value="formatCount(totals.today_calls)" hint="按全局时区" />

<UiCard bare>
  <UiTable :columns="columns" :empty="rows.length === 0" empty-title="没有符合条件的调用">
    <tr v-for="row in rows" :key="row.id"><td>{{ row.status }}</td></tr>
  </UiTable>
</UiCard>

<UiBadge tone="success" dot>启用</UiBadge>
```

组件要点：
- `UiButton`：primary / secondary / ghost / outline / destructive，sm / md / lg，loading、icon-only、block、`to`（渲染 RouterLink）。
- `UiDialog` / `UiSheet`：Teleport + Transition，Esc、焦点陷阱（复用 `utils/focusTrap`）、初始焦点与焦点还原；Sheet 为右侧抽屉。
- `UiTable`：列定义、loading / empty / skeleton slots、`dense`、粘性表头、44px 行高；表头/单元格样式用 `:deep` 以覆盖插槽内容。
- `UiDropdown`：外点/Esc 关闭、↑↓ 导航、`compact` 图标触发器、danger 项样式。
- `StatCard`：label / value / hint / icon / trend / spark / tone / loading。

### 页面
- `src/views/LoginView.vue`：左品牌叙事 + 右登录卡分栏；保留原全部逻辑（用户名/密码、重定向、401/429 文案、`session.login`、错误映射），新增三态主题入口与 Enter 提示。
- `src/views/SettingsView.vue`：左侧二级导航（外观 / 运行 / 通知 / 平台与连接 / 账号安全 / 团队〔仅管理员〕/ 关于 / 危险操作），右侧卡片；保留全部原有功能（时区、暂停、保留天数、通知模式与 Webhook、测试通知、健康检查轮询、改密、平台策略只读、重置、退出、版本）。外观页新增主题三选与密度两选，即时生效、只存本机。
- `src/views/UsersView.vue`：PageHeader + 工具条（搜索、角色/状态 chips）+ `UiTable` + 行内 `UiDropdown` 菜单（改角色、重置密码、停用/启用、删除），保留创建用户与全部原操作；当前登录用户不可停用/降级/删除。
- `src/views/GatewayView.vue`：PageHeader + 网关子导航 + 概览指标（可用通道/密钥/绑定账号）+ 通道卡片 + 密钥表（搜索、状态筛选、行菜单复制/重建/停用/删除），保留范围切换、创建密钥、完整 Key 弹窗与剪贴板兜底。
- `src/views/gateway/GatewayLogsView.vue`：PageHeader + 子导航 + 4 个 StatCard + 筛选工具条（通道/结果/日期/清空）+ `UiTable` + `UiPagination`（仍每页 10 条，保留 AbortController 与分页回退逻辑）。
- `src/views/gateway/GatewayStatsView.vue`：PageHeader + 子导航 + 区间切换（本日/本周/本月/自定义）+ 4 个 StatCard + 趋势 SVG + 按通道/按模型 `UiTable` + 积分卡片；保留原请求参数、桶标签与成功率口径。
- `src/views/gateway/ZmStatsView.vue`：PageHeader + 子导航 + 手机号筛选 + 8 个 StatCard + 今日排行（进度条）+ 明细 `UiTable` + 双 `UiPagination`；保留 tokens 缩写与成功率阈值口径。

## 令牌映射表（旧 → 新）

| 旧变量（保留为别名） | 新令牌 / 语义 |
| --- | --- |
| `--bg` | `--background`（页面 canvas） |
| `--surface` / `--surface-raised` | `--card` / `--popover` |
| `--surface-hover` / `--surface-subtle` | `--secondary` / `--accent-soft` 语境 |
| `--border` / `--border-hover` | `--border` / `--input` |
| `--text` / `--text-secondary` | `--foreground` / `--muted-foreground` |
| `--muted` | `--muted-foreground`（旧语义是次要文字） |
| `--accent` | `--primary`（品牌前景色，旧语义保持不变） |
| `--accent-soft` | `--accent-soft`（shadcn accent 表面色由它承担，避免与 `--accent` 冲突） |
| `--action` / `--action-hover` | `--primary` / 主色 hover |
| `--success` `--warning` `--danger` `--info` | 同名语义令牌 + `-soft` / `-foreground` |
| `--radius-sm/md/lg` | 由 `--radius` 派生 |
| `--sidebar` / `--topbar` | `--sidebar` / 顶栏半透明背景 |
| `--shadow-card` / `--shadow-float` | `--surface-shadow` / `--surface-shadow-raised` |
| `--font` / `--motion*` | 保留同名，值更新为 Inter/system-ui/Noto Sans SC 与 120–180ms ease-out |

要点：`--accent` 在旧代码里是「品牌前景色」，因此新 shadcn 的 accent 表面色改由 `--accent-soft` 承载；旧页面无需改一行也能保持主色正确。

## 明暗差异

- 亮色：canvas `oklch(0.974 0.006 255)` 冷灰，卡片近白 `oklch(0.997 …)`；边框 `oklch(0.88 …)` 细线，阴影极轻。
- 暗色：canvas 深石板，卡片比 canvas **亮一档**（层次靠亮度而非重阴影），边框透明度降低，主色提亮以保持对比度。
- 两套都通过 `[data-theme]` 切换，`color-scheme` 同步；系统模式监听 `prefers-color-scheme` 并即时重解析。
- 图表 `--chart-1..5` 为同色相梯度，`--chart-lead = --primary`；暗色下整体提亮。
- 密度 `compact` 只收紧块间距/行高，不改字号。

## 交互与可访问性

- 全局 `:focus-visible` 2px `--ring` 焦点环；`prefers-reduced-motion` 关闭入场动画。
- 弹窗/抽屉：Esc 关闭、Tab 焦点陷阱、打开时聚焦首个可交互项、关闭后焦点还原；遮罩点击关闭。
- 命令面板与下拉支持方向键、Home/End（Tabs）、Enter；`aria-expanded`、`aria-current`、`role="tablist"/"menu"/"dialog"/"listbox"` 等按需标注。
- 保留跳转主内容链接、移动抽屉焦点归还、面包屑 `aria-current="page"`。

## 未完成 / 风险

1. **未做浏览器视觉验证**：只跑了类型检查、构建与单测；像素级与真实交互（滚动、抽屉、命令面板）需在浏览器里再看一遍。
2. 设置页的「保存」只覆盖运行/通知字段；外观与安全是即时/独立提交，符合原逻辑，但用户可能预期一个总保存按钮——已在页面描述与按钮禁用态上做了区分。
3. 通知的「邮件」模式仍是占位（后端本轮未收集邮箱），界面如实显示未配置，不伪造成功。
4. 网关子导航在四个页面内联重复（未新增共享文件，避免超出派单允许的文件清单）；后续可抽成组件。
5. 设置/用户/网关的创建、重置、确认仍使用既有 `AppModal` / `ConfirmDialog`（未替换为 `UiDialog`），以保证原有焦点与提交逻辑零回归；`UiDialog` / `UiSheet` 已就绪，可在后续统一。
6. 旧变量名与旧工具类全部保留，供并行前端继续构建；若并行分支新增了未列出的旧变量，需要再补别名。
7. 未引入新依赖、未使用 Tailwind / Recharts / lucide；图标仍走现有 `AppIcon`（未改 `paths.ts`）。
