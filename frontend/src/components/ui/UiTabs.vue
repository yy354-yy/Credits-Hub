<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'

export interface TabItem {
  value: string
  label: string
  hint?: string
  disabled?: boolean
}

const props = withDefaults(
  defineProps<{
    modelValue: string
    items: TabItem[]
    ariaLabel?: string
    /** 路由式标签：只发出 click 事件，由调用方导航 */
    links?: boolean
  }>(),
  { links: false },
)

const emit = defineEmits<{
  (event: 'update:modelValue', value: string): void
  (event: 'pick', value: string): void
}>()

const tabRefs = ref<HTMLButtonElement[]>([])

function pick(item: TabItem) {
  if (item.disabled) return
  emit('update:modelValue', item.value)
  emit('pick', item.value)
}

function onKeydown(event: KeyboardEvent, index: number) {
  if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft' && event.key !== 'Home' && event.key !== 'End') return
  event.preventDefault()
  const enabled = props.items.map((item, i) => ({ item, i })).filter(({ item }) => !item.disabled)
  if (enabled.length === 0) return
  let pos = enabled.findIndex(({ i }) => i === index)
  if (event.key === 'Home') pos = 0
  else if (event.key === 'End') pos = enabled.length - 1
  else if (event.key === 'ArrowRight') pos = (pos + 1) % enabled.length
  else pos = (pos - 1 + enabled.length) % enabled.length
  const target = enabled[pos]
  pick(target.item)
  void nextTick(() => tabRefs.value[target.i]?.focus())
}

watch(
  () => props.modelValue,
  () => {
    /* 选中变化后保持焦点在标签上；无操作，占位以明确响应式意图 */
  },
)
</script>

<template>
  <div class="ui-tabs" role="tablist" :aria-label="ariaLabel">
    <button
      v-for="(item, index) in items"
      :key="item.value"
      ref="tabRefs"
      class="ui-tabs__tab"
      :class="{ 'is-active': item.value === modelValue }"
      type="button"
      role="tab"
      :aria-selected="item.value === modelValue"
      :aria-disabled="item.disabled ? 'true' : undefined"
      :tabindex="item.value === modelValue ? 0 : -1"
      :title="item.hint"
      :disabled="item.disabled"
      @click="pick(item)"
      @keydown="onKeydown($event, index)"
    >
      {{ item.label }}
      <span v-if="item.hint && !links" class="ui-tabs__hint">{{ item.hint }}</span>
    </button>
  </div>
</template>

<style scoped>
.ui-tabs {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--secondary);
  max-width: 100%;
  overflow-x: auto;
  scrollbar-width: none;
}

.ui-tabs__tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 12px;
  border: 0;
  border-radius: calc(var(--radius-sm) - 2px);
  background: transparent;
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition:
    background-color var(--motion-fast) var(--motion-ease),
    color var(--motion-fast) var(--motion-ease),
    box-shadow var(--motion-fast) var(--motion-ease);
}

.ui-tabs__tab:hover:not(:disabled) {
  color: var(--text);
  background: color-mix(in oklch, var(--card) 65%, transparent);
}

.ui-tabs__tab.is-active {
  background: var(--card);
  color: var(--text);
  box-shadow: var(--surface-shadow);
}

.ui-tabs__tab:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}

.ui-tabs__tab:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.ui-tabs__hint {
  color: var(--muted);
  font-size: 11px;
  font-weight: 400;
}
</style>
