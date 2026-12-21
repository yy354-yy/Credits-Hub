<script setup lang="ts">
withDefaults(
  defineProps<{
    rows?: number
    height?: number
    label?: string
  }>(),
  { rows: 3, height: 14, label: '正在加载' },
)
</script>

<template>
  <div class="skeleton-stack" role="status" :aria-label="label">
    <div
      v-for="row in rows"
      :key="row"
      class="skeleton skeleton--line"
      :style="{ height: `${height}px`, width: `${Math.max(35, 100 - row * 12)}%` }"
    ></div>
    <span class="sr-only">{{ label }}</span>
  </div>
</template>

<style scoped>
.skeleton-stack {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 4px 0;
}
</style>
