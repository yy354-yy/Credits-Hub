<script setup lang="ts">
/**
 * F2 统计卡（Chronicle 版式）：标签 + 主数值 + 说明 + 迷你趋势位。
 * tone 只影响主数值颜色；数据口径由页面自己算，组件不懂业务。
 */
withDefaults(
  defineProps<{
    label: string
    tone?: 'default' | 'accent' | 'success' | 'warning' | 'danger'
  }>(),
  { tone: 'default' },
)
</script>

<template>
  <article class="chronicle-stat" :class="`chronicle-stat--${tone}`">
    <div class="chronicle-stat__head">
      <span class="chronicle-stat__label">{{ label }}</span>
      <slot name="icon" />
    </div>
    <div class="chronicle-stat__value">
      <slot name="value" />
    </div>
    <div v-if="$slots.note" class="chronicle-stat__note">
      <slot name="note" />
    </div>
    <div v-if="$slots.trend" class="chronicle-stat__trend">
      <slot name="trend" />
    </div>
  </article>
</template>

<style scoped>
.chronicle-stat {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  padding: 16px 18px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
  box-shadow: var(--shadow-card);
}

.chronicle-stat__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 20px;
}

.chronicle-stat__label {
  color: var(--muted);
  font-size: 12px;
  line-height: 18px;
  letter-spacing: 0.04em;
}

.chronicle-stat__value {
  color: var(--text);
  font-size: 30px;
  line-height: 36px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.02em;
  overflow-wrap: anywhere;
}

.chronicle-stat__note {
  color: var(--muted);
  font-size: 12px;
  line-height: 18px;
  overflow-wrap: anywhere;
}

.chronicle-stat__trend {
  margin-top: 2px;
  min-height: 24px;
}

.chronicle-stat--accent .chronicle-stat__value {
  color: var(--accent);
}

.chronicle-stat--success .chronicle-stat__value {
  color: var(--success);
}

.chronicle-stat--warning .chronicle-stat__value {
  color: var(--warning);
}

.chronicle-stat--danger .chronicle-stat__value {
  color: var(--danger);
}
</style>
