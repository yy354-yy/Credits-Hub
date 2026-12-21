<script setup lang="ts">
import UiSkeleton from './UiSkeleton.vue'
import EmptyState from './EmptyState.vue'

export interface TableColumn {
  key: string
  label: string
  align?: 'left' | 'right' | 'center'
  width?: string
  class?: string
}

const props = withDefaults(
  defineProps<{
    columns?: TableColumn[]
    loading?: boolean
    empty?: boolean
    emptyTitle?: string
    emptyDescription?: string
    skeletonRows?: number
    dense?: boolean
    caption?: string
  }>(),
  {
    columns: () => [],
    loading: false,
    empty: false,
    emptyTitle: '暂无数据',
    skeletonRows: 5,
    dense: false,
  },
)

const colspan = () => Math.max(1, props.columns.length)
</script>

<template>
  <div class="ui-table">
    <div class="ui-table__scroll">
      <table>
        <caption v-if="caption" class="sr-only">{{ caption }}</caption>
        <thead>
          <tr>
            <slot name="head">
              <th
                v-for="column in columns"
                :key="column.key"
                :class="[`is-${column.align ?? 'left'}`, column.class]"
                :style="{ width: column.width }"
                scope="col"
              >
                {{ column.label }}
              </th>
            </slot>
          </tr>
        </thead>
        <tbody>
          <slot />
          <template v-if="loading && empty">
            <slot name="skeleton">
              <tr v-for="row in skeletonRows" :key="`sk-${row}`" class="is-skeleton">
                <td :colspan="colspan()">
                  <UiSkeleton :rows="1" height="12px" width="100%" />
                </td>
              </tr>
            </slot>
          </template>
        </tbody>
      </table>

      <div v-if="!loading && empty" class="ui-table__empty">
        <slot name="empty">
          <EmptyState :title="emptyTitle" :description="emptyDescription" icon="search" />
        </slot>
      </div>
    </div>
    <div v-if="$slots.footer" class="ui-table__foot">
      <slot name="footer" />
    </div>
  </div>
</template>

<style scoped>
.ui-table {
  width: 100%;
  min-width: 0;
}

.ui-table__scroll {
  width: 100%;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}

.ui-table table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  line-height: 20px;
}

.ui-table :deep(th) {
  padding: 8px 12px;
  text-align: left;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--muted);
  white-space: nowrap;
  border-bottom: 1px solid var(--border);
  background: color-mix(in oklch, var(--secondary) 55%, var(--card));
  position: sticky;
  top: 0;
  z-index: 1;
}

.ui-table :deep(td) {
  height: 44px;
  padding: 10px 12px;
  border-bottom: 1px solid color-mix(in oklch, var(--border) 70%, transparent);
  vertical-align: middle;
}

.ui-table :deep(tbody tr:last-child td) {
  border-bottom: 0;
}

.ui-table :deep(tbody tr) {
  transition: background-color var(--motion-fast) var(--motion-ease);
}

.ui-table :deep(tbody tr:hover) {
  background: color-mix(in oklch, var(--secondary) 45%, transparent);
}

.ui-table :deep(.is-right) {
  text-align: right;
}

.ui-table :deep(.is-center) {
  text-align: center;
}

.ui-table :deep(.is-skeleton td) {
  height: 40px;
  padding: 12px;
}

.ui-table__empty {
  border-top: 1px solid transparent;
}

.ui-table__foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  padding: 10px 12px 0;
}

@media (max-width: 767px) {
  .ui-table table {
    min-width: 640px;
  }
}
</style>
