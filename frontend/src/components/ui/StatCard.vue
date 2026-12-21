<script setup lang="ts">
import AppIcon from '@/components/AppIcon.vue'

withDefaults(
  defineProps<{
    label: string
    value: string | number
    hint?: string
    icon?: string
    /** 环比：正数向上、负数向下；null 不显示 */
    trend?: number | null
    trendLabel?: string
    tone?: 'default' | 'success' | 'warning' | 'danger'
    /** 迷你趋势图（0–1 归一化数值），可选 */
    spark?: number[]
    loading?: boolean
  }>(),
  { tone: 'default', trend: null },
)
</script>

<template>
  <article class="ui-stat" :class="[`ui-stat--${tone}`, { 'is-loading': loading }]">
    <header class="ui-stat__head">
      <span class="ui-stat__label">
        <AppIcon v-if="icon" :name="icon" :size="13" />
        {{ label }}
      </span>
      <span
        v-if="trend !== null && trend !== undefined"
        class="ui-stat__trend"
        :class="trend >= 0 ? 'is-up' : 'is-down'"
      >
        {{ trend >= 0 ? '↑' : '↓' }} {{ Math.abs(trend).toFixed(1) }}%
        <span v-if="trendLabel" class="ui-stat__trend-label">{{ trendLabel }}</span>
      </span>
    </header>

    <p class="ui-stat__value tnum">
      <span v-if="loading" class="ui-stat__skeleton" aria-hidden="true" />
      <template v-else>{{ value }}</template>
    </p>

    <p v-if="hint" class="ui-stat__hint">{{ hint }}</p>

    <svg v-if="spark && spark.length > 1" class="ui-stat__spark" viewBox="0 0 100 28" preserveAspectRatio="none" aria-hidden="true">
      <polyline
        :points="(spark ?? []).map((n, i) => `${(i / ((spark ?? []).length - 1)) * 100},${28 - Math.max(0, Math.min(1, n)) * 24 - 2}`).join(' ')"
        fill="none"
        stroke="currentColor"
        stroke-width="1.6"
        vector-effect="non-scaling-stroke"
      />
    </svg>

    <slot />
  </article>
</template>

<style scoped>
.ui-stat {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  padding: 15px 17px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--card);
  box-shadow: var(--surface-shadow);
  color: var(--chart-lead);
  overflow: hidden;
}

.ui-stat__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.ui-stat__label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--muted);
  font-size: 12px;
  line-height: 18px;
}

.ui-stat__trend {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 11px;
  line-height: 16px;
  padding: 1px 6px;
  border-radius: var(--radius-full);
  white-space: nowrap;
}

.ui-stat__trend.is-up {
  color: var(--success);
  background: var(--tone-success-bg);
}

.ui-stat__trend.is-down {
  color: var(--danger);
  background: var(--tone-danger-bg);
}

.ui-stat__trend-label {
  color: var(--muted);
  font-weight: 400;
}

.ui-stat__value {
  color: var(--text);
  font-size: 27px;
  line-height: 34px;
  font-weight: 600;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
  min-height: 34px;
}

.ui-stat__skeleton {
  display: inline-block;
  width: 68px;
  height: 22px;
  border-radius: 6px;
  background: var(--secondary);
}

.ui-stat__hint {
  color: var(--muted);
  font-size: 11.5px;
  line-height: 17px;
}

.ui-stat__spark {
  width: 100%;
  height: 28px;
  margin-top: 6px;
  color: var(--chart-lead);
  opacity: 0.85;
}

.ui-stat--success .ui-stat__value {
  color: var(--success);
}

.ui-stat--warning .ui-stat__value {
  color: var(--warning);
}

.ui-stat--danger .ui-stat__value {
  color: var(--danger);
}
</style>
