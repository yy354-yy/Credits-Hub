<script setup lang="ts">
import AppIcon from './AppIcon.vue'

defineProps<{
  message: string
  title?: string
}>()

const emit = defineEmits<{ retry: [] }>()
</script>

<template>
  <div class="empty-state" role="alert">
    <span class="empty-state__icon empty-state__icon--danger" aria-hidden="true">
      <AppIcon name="alert-circle" :size="20" />
    </span>
    <p class="empty-state__title">{{ title ?? '加载失败' }}</p>
    <p class="empty-state__text">{{ message }}</p>
    <button class="btn btn--sm" type="button" @click="emit('retry')">
      <AppIcon name="refresh" :size="14" />
      重试
    </button>
  </div>
</template>

<style scoped>
.empty-state__icon--danger {
  color: var(--danger);
  border-color: var(--danger);
  background: var(--tone-danger-bg);
}
</style>
