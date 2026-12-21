<script setup lang="ts">
withDefaults(
  defineProps<{
    tone?: 'success' | 'warning' | 'danger' | 'info' | 'neutral' | 'accent'
    dot?: boolean
    /** 极窄的辅助标签 */
    quiet?: boolean
  }>(),
  { tone: 'neutral', dot: false, quiet: false },
)
</script>

<template>
  <span class="ui-badge" :class="[`ui-badge--${tone}`, { 'is-quiet': quiet }]">
    <i v-if="dot" class="ui-badge__dot" aria-hidden="true" />
    <slot />
  </span>
</template>

<style scoped>
.ui-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 22px;
  padding: 0 8px;
  border: 1px solid transparent;
  border-radius: var(--radius-full);
  background: var(--tone-muted-bg);
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1;
  font-weight: 500;
  white-space: nowrap;
}

.ui-badge.is-quiet {
  background: transparent;
  border-color: var(--border);
}

.ui-badge__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  flex: none;
}

.ui-badge--success {
  color: var(--success);
  background: var(--tone-success-bg);
}

.ui-badge--warning {
  color: var(--warning);
  background: var(--tone-warning-bg);
}

.ui-badge--danger {
  color: var(--danger);
  background: var(--tone-danger-bg);
}

.ui-badge--info {
  color: var(--info);
  background: var(--tone-info-bg);
}

.ui-badge--accent {
  color: var(--accent);
  background: var(--tone-accent-bg);
}

.ui-badge--neutral {
  color: var(--muted);
  background: var(--tone-muted-bg);
}
</style>
