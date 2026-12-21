<script setup lang="ts">
withDefaults(
  defineProps<{
    rows?: number
    width?: string
    height?: string
    circle?: boolean
    /** 行骨架之间的间距 */
    gap?: string
  }>(),
  { rows: 1, width: '100%', height: '12px', circle: false, gap: '10px' },
)
</script>

<template>
  <div class="ui-skeleton" :style="{ gap }" aria-hidden="true">
    <span
      v-for="row in rows"
      :key="row"
      class="ui-skeleton__item"
      :class="{ 'is-circle': circle }"
      :style="{
        width: circle ? height : width,
        height,
        borderRadius: circle ? '50%' : undefined,
      }"
    />
  </div>
</template>

<style scoped>
.ui-skeleton {
  display: flex;
  flex-direction: column;
  width: 100%;
}

.ui-skeleton__item {
  display: block;
  border-radius: var(--radius-sm);
  background: linear-gradient(
    90deg,
    var(--secondary) 0%,
    color-mix(in oklch, var(--secondary) 55%, var(--card)) 50%,
    var(--secondary) 100%
  );
  background-size: 200% 100%;
  animation: ui-skeleton-shimmer 1.6s ease-in-out infinite;
}

@keyframes ui-skeleton-shimmer {
  from {
    background-position: 200% 0;
  }
  to {
    background-position: -200% 0;
  }
}

@media (prefers-reduced-motion: reduce) {
  .ui-skeleton__item {
    animation: none;
  }
}
</style>
