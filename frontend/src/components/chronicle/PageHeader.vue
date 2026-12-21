<script setup lang="ts">
/**
 * F2 页面页头（Chronicle 版式）：标题 + 一行描述 + 右侧主操作。
 * 只负责版式，不接管任何业务逻辑；额度前端2 的 PageHeader 落地后可整体替换。
 */
withDefaults(
  defineProps<{
    title: string
    description?: string
    /** 标题上方的小字（路径 / 日期 / 业务说明）。 */
    eyebrow?: string
  }>(),
  { description: '', eyebrow: '' },
)
</script>

<template>
  <header class="chronicle-page-header">
    <div class="chronicle-page-header__text">
      <span v-if="eyebrow" class="chronicle-page-header__eyebrow">{{ eyebrow }}</span>
      <h1 class="chronicle-page-header__title">{{ title }}</h1>
      <p v-if="description" class="chronicle-page-header__desc">{{ description }}</p>
      <slot name="meta" />
    </div>
    <div v-if="$slots.actions" class="chronicle-page-header__actions">
      <slot name="actions" />
    </div>
  </header>
</template>

<style scoped>
.chronicle-page-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.chronicle-page-header__text {
  min-width: 0;
  max-width: 760px;
}

.chronicle-page-header__eyebrow {
  display: block;
  margin-bottom: 4px;
  color: var(--muted);
  font-size: 12px;
  line-height: 18px;
  letter-spacing: 0.06em;
}

.chronicle-page-header__title {
  color: var(--text);
  font-size: 24px;
  line-height: 32px;
  font-weight: 650;
  letter-spacing: -0.01em;
}

.chronicle-page-header__desc {
  margin-top: 4px;
  color: var(--muted);
  font-size: 13px;
  line-height: 20px;
}

.chronicle-page-header__actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

@media (max-width: 767px) {
  .chronicle-page-header__title {
    font-size: 20px;
    line-height: 28px;
  }

  .chronicle-page-header__actions {
    width: 100%;
  }

  .chronicle-page-header__actions :deep(.btn) {
    flex: 1 1 auto;
    min-height: 40px;
  }
}
</style>
