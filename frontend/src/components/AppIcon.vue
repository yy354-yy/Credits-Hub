<script setup lang="ts">
import { computed } from 'vue'
import { ICON_PATHS } from './icons/paths'

const props = withDefaults(
  defineProps<{
    name: string
    size?: number
    strokeWidth?: number
  }>(),
  { size: 16, strokeWidth: 1.7 },
)

const paths = computed(() => ICON_PATHS[props.name] ?? ICON_PATHS.help)
const spinning = computed(() => props.name === 'spinner')
</script>

<template>
  <svg
    class="icon"
    :class="{ 'icon--spin': spinning }"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="strokeWidth"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <path v-for="(d, index) in paths" :key="index" :d="d" />
  </svg>
</template>

<style scoped>
.icon {
  flex: none;
  display: inline-block;
  vertical-align: -0.125em;
}

.icon--spin {
  animation: spin 900ms linear infinite;
}

@media (prefers-reduced-motion: reduce) {
  .icon--spin {
    animation: none;
  }
}
</style>
