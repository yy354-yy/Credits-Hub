<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from './AppIcon.vue'
import {
  authStatusMeta,
  completenessMeta,
  eligibilityMeta,
  incidentMeta,
  jobStateMeta,
  type StatusMeta,
} from '@/utils/status'

const props = withDefaults(
  defineProps<{
    value: string
    kind?: 'job' | 'auth' | 'eligibility' | 'completeness' | 'incident'
    size?: 'sm' | 'md'
  }>(),
  { kind: 'job', size: 'md' },
)

const meta = computed<StatusMeta>(() => {
  switch (props.kind) {
    case 'auth':
      return authStatusMeta(props.value)
    case 'eligibility':
      return eligibilityMeta(props.value)
    case 'completeness':
      return completenessMeta(props.value)
    case 'incident':
      return incidentMeta(props.value)
    default:
      return jobStateMeta(props.value)
  }
})
</script>

<template>
  <span class="badge" :class="[`badge--${meta.tone}`, { 'badge--sm': size === 'sm' }]" :title="meta.hint">
    <AppIcon :name="meta.icon" :size="size === 'sm' ? 12 : 13" />
    <span>{{ meta.label }}</span>
  </span>
</template>

<style scoped>
.badge--sm {
  height: 20px;
  padding: 0 6px;
  font-size: 11px;
  gap: 4px;
}
</style>
