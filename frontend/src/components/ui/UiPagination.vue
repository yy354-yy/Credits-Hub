<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from '@/components/AppIcon.vue'

const props = withDefaults(
  defineProps<{
    page: number
    pages: number
    total?: number
    /** 显示格式，例如「共 123 条」 */
    totalLabel?: string
    disabled?: boolean
  }>(),
  { total: 0, disabled: false },
)

const emit = defineEmits<{ (event: 'change', page: number): void }>()

const items = computed<(number | '…')[]>(() => {
  const pages = Math.max(1, props.pages)
  const page = Math.min(Math.max(1, props.page), pages)
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i + 1)
  const result: (number | '…')[] = [1]
  if (page > 3) result.push('…')
  for (let i = Math.max(2, page - 1); i <= Math.min(pages - 1, page + 1); i += 1) result.push(i)
  if (page < pages - 2) result.push('…')
  result.push(pages)
  return result
})

const summary = computed(() => {
  if (props.totalLabel) return props.totalLabel
  return props.total > 0 ? `共 ${props.total} 条` : ''
})

function go(next: number) {
  if (props.disabled) return
  if (next < 1 || next > props.pages || next === props.page) return
  emit('change', next)
}
</script>

<template>
  <nav class="ui-pager" aria-label="分页">
    <p class="ui-pager__summary">
      <slot name="summary">{{ summary }}</slot>
    </p>
    <div class="ui-pager__controls">
      <button class="ui-pager__btn" type="button" :disabled="disabled || page <= 1" aria-label="上一页" @click="go(page - 1)">
        <AppIcon name="chevron-left" :size="14" />
      </button>
      <button
        v-for="(item, index) in items"
        :key="`${item}-${index}`"
        class="ui-pager__btn"
        :class="{ 'is-active': item === page, 'is-gap': item === '…' }"
        type="button"
        :disabled="disabled || item === '…'"
        :aria-current="item === page ? 'page' : undefined"
        :aria-label="item === '…' ? '更多页码' : `第 ${item} 页`"
        @click="typeof item === 'number' && go(item)"
      >
        {{ item }}
      </button>
      <button class="ui-pager__btn" type="button" :disabled="disabled || page >= pages" aria-label="下一页" @click="go(page + 1)">
        <AppIcon name="chevron-right" :size="14" />
      </button>
    </div>
    <p class="ui-pager__page">第 {{ page }} / {{ pages }} 页</p>
  </nav>
</template>

<style scoped>
.ui-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 2px 2px;
}

.ui-pager__summary,
.ui-pager__page {
  color: var(--muted);
  font-size: 12px;
  line-height: 18px;
  margin: 0;
}

.ui-pager__controls {
  display: flex;
  align-items: center;
  gap: 3px;
  flex-wrap: wrap;
}

.ui-pager__btn {
  display: inline-grid;
  place-items: center;
  min-width: 28px;
  height: 28px;
  padding: 0 6px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  transition:
    background-color var(--motion-fast) var(--motion-ease),
    color var(--motion-fast) var(--motion-ease),
    border-color var(--motion-fast) var(--motion-ease);
}

.ui-pager__btn:hover:not(:disabled) {
  background: var(--secondary);
  color: var(--text);
}

.ui-pager__btn:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}

.ui-pager__btn.is-active {
  background: var(--accent-soft);
  border-color: color-mix(in oklch, var(--primary) 35%, var(--border));
  color: var(--accent);
  font-weight: 600;
}

.ui-pager__btn.is-gap {
  cursor: default;
  color: var(--muted);
}

.ui-pager__btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
</style>
