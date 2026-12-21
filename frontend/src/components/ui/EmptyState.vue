<script setup lang="ts">
import AppIcon from '@/components/AppIcon.vue'

withDefaults(
  defineProps<{
    title: string
    description?: string
    icon?: string
    tone?: 'neutral' | 'danger'
  }>(),
  { icon: 'info', tone: 'neutral' },
)
</script>

<template>
  <div class="ui-empty" :class="`ui-empty--${tone}`">
    <span class="ui-empty__icon" aria-hidden="true">
      <AppIcon :name="icon" :size="20" />
    </span>
    <p class="ui-empty__title">{{ title }}</p>
    <p v-if="description" class="ui-empty__desc">{{ description }}</p>
    <div v-if="$slots.default" class="ui-empty__actions">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.ui-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 34px 20px;
  text-align: center;
  color: var(--muted);
}

.ui-empty__icon {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  margin-bottom: 4px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--secondary);
  color: var(--muted);
}

.ui-empty--danger .ui-empty__icon {
  color: var(--danger);
  border-color: color-mix(in oklch, var(--danger) 35%, var(--border));
  background: var(--tone-danger-bg);
}

.ui-empty__title {
  color: var(--text);
  font-size: 14px;
  font-weight: 600;
}

.ui-empty__desc {
  max-width: 46ch;
  font-size: 12.5px;
  line-height: 19px;
}

.ui-empty__actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
}
</style>
