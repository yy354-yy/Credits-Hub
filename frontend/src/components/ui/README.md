# components/ui — Chronicle 原语

全部 SFC 使用 scoped CSS + `src/styles/tokens.css` 令牌，无第三方依赖，无全局副作用。
可整体从 `@/components/ui` 具名导入，也可按文件引入（体积更小）。

| 组件 | 关键 props | 说明 |
| --- | --- | --- |
| `UiButton` | `variant: primary\|secondary\|ghost\|outline\|destructive`、`size: sm\|md\|lg`、`loading`、`disabled`、`block`、`iconOnly`、`to`、`icon`、`ariaLabel` | 键盘可达；`to` 时渲染 RouterLink |
| `UiCard` | `title`、`description`、`flush`、`bare`；slots `header/actions/default/footer` | 卡片容器 |
| `UiBadge` | `tone: success\|warning\|danger\|info\|neutral\|accent`、`dot`、`quiet` | 状态徽标 |
| `UiInput` | `v-model`、`type`、`size: sm\|md`、`invalid`、`disabled`、`icon`、`ariaLabel`；slot `suffix` | 原生 input 透传 `v-bind="$attrs"` |
| `UiTextarea` | `v-model`、`rows`、`invalid`、`disabled` | 多行输入 |
| `UiSelect` | `v-model`、`options: { value,label,disabled? }[]`、`size`、`placeholder` | 原生 select，键盘可用 |
| `UiSwitch` | `v-model:boolean`、`label`、`disabled` | `role="switch"` |
| `UiCheckbox` | `v-model:boolean`、`label`、`disabled` | 可放默认插槽文案 |
| `UiTabs` | `v-model:string`、`items: { value,label,hint?,disabled? }[]`、`links` | `role="tablist"`，方向键/Home/End |
| `UiDialog` | `open`、`title`、`description`、`width`、`dismissible`；slots `default/footer` | Teleport + Esc + 焦点陷阱 |
| `UiSheet` | `open`、`title`、`side: right\|left`、`width`；slots `default/footer` | 右滑抽屉 |
| `UiDropdown` | `label`、`icon`、`align: left\|right`、`width`、`compact`；默认插槽放 `role="menuitem"` | 点击外部/Esc 关闭，方向键导航 |
| `UiTable` | `columns: { key,label,align?,width?,class? }[]`、`loading`、`empty`、`emptyTitle`、`skeletonRows`、`dense`；slots `head/default/empty/skeleton/footer` | 表头/空态/骨架插槽 |
| `UiPagination` | `page`、`pages`、`total`、`totalLabel`；`@change` | 省略号页码 |
| `UiTooltip` | `label`、`side`、`delay` | 纯 CSS 气泡，focus 可见 |
| `UiKbd` | `keys: string[]`、`size` | 快捷键提示 |
| `UiSkeleton` | `rows`、`width`、`height`、`circle`、`gap` | 加载占位 |
| `PageHeader` | `title`、`description`、`eyebrow`；slots `actions/meta/default` | 页面统一标题区 |
| `StatCard` | `label`、`value`、`hint`、`icon`、`trend`、`spark`、`tone`、`loading` | 统计卡（迷你 SVG 趋势） |
| `UiEmptyState` | `title`、`description`、`icon`、`tone` | 与旧 `components/EmptyState.vue` 并存 |

最小示例：

```vue
<script setup lang="ts">
import { UiButton, UiCard, UiTable } from '@/components/ui'
</script>

<template>
  <UiCard title="调用记录" description="最近 10 条">
    <template #actions><UiButton variant="primary" size="sm">刷新</UiButton></template>
    <UiTable :columns="[{ key: 'time', label: '时间' }]" :empty="rows.length === 0" :loading="loading">
      <tr v-for="row in rows" :key="row.id"><td>{{ row.time }}</td></tr>
    </UiTable>
  </UiCard>
</template>
```

约定：亮/暗色由 `<html data-theme>` 驱动；不要把颜色写死为 hex，优先用语义令牌；
新增交互请保留 `:focus-visible` 与 `prefers-reduced-motion` 分支。
