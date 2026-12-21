<script setup lang="ts">
withDefaults(
  defineProps<{
    title: string
    description?: string
    eyebrow?: string
    /** 标题右侧的主操作区是否换行 */
    stacked?: boolean
  }>(),
  { stacked: false },
)
</script>

<template>
  <header class="ui-page-header" :class="{ 'is-stacked': stacked }">
    <div class="ui-page-header__text">
      <p v-if="eyebrow" class="ui-page-header__eyebrow">{{ eyebrow }}</p>
      <h1 class="ui-page-header__title">{{ title }}</h1>
      <p v-if="description" class="ui-page-header__desc">{{ description }}</p>
      <slot name="meta" />
    </div>
    <div v-if="$slots.actions || $slots.default" class="ui-page-header__actions">
      <slot name="actions" />
      <slot />
    </div>
  </header>
</template>

<style scoped>
.ui-page-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--gap-4);
  flex-wrap: wrap;
  min-width: 0;
}

.ui-page-header__text {
  min-width: 0;
  max-width: 78ch;
}

.ui-page-header__eyebrow {
  margin-bottom: 5px;
  color: var(--muted);
  font-size: 11px;
  line-height: 16px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.ui-page-header__title {
  font-size: 24px;
  line-height: 32px;
  font-weight: 600;
  letter-spacing: -0.015em;
  color: var(--text);
}

.ui-page-header__desc {
  margin-top: 5px;
  color: var(--muted);
  font-size: 13px;
  line-height: 20px;
}

.ui-page-header__desc :deep(code) {
  color: var(--text-secondary);
}

.ui-page-header__actions {
  display: flex;
  align-items: center;
  gap: var(--gap-2);
  flex-wrap: wrap;
}

@media (max-width: 767px) {
  .ui-page-header__title {
    font-size: 20px;
    line-height: 28px;
  }

  .ui-page-header__actions {
    width: 100%;
  }
}
</style>
