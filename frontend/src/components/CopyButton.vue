<script setup lang="ts">
import { ref } from 'vue'
import { useUiStore } from '@/stores/ui'
import AppIcon from './AppIcon.vue'

const props = withDefaults(
  defineProps<{
    text: string
    label?: string
    small?: boolean
  }>(),
  { label: '', small: false },
)


const copied = ref(false)
let timer: number | undefined

async function fallbackCopy(): Promise<void> {
  const area = document.createElement('textarea')
  area.value = props.text
  area.setAttribute('readonly', '')
  area.style.position = 'fixed'
  area.style.opacity = '0'
  document.body.appendChild(area)
  area.select()
  try {
    if (!document.execCommand('copy')) throw new Error('copy failed')
  } finally {
    document.body.removeChild(area)
  }
}

async function copy() {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(props.text)
    } else {
      await fallbackCopy()
    }
    copied.value = true
    window.clearTimeout(timer)
    timer = window.setTimeout(() => {
      copied.value = false
    }, 1800)
  } catch {
    useUiStore().notify('error', '复制失败，请手动复制')
    copied.value = false
  }
}
</script>

<template>
  <button
    class="btn copy-btn"
    :class="[small ? 'btn--sm' : '', copied ? 'copy-btn--done' : '']"
    type="button"
    :title="copied ? '已复制' : '复制'"
    :aria-label="copied ? '已复制' : `复制 ${label}`"
    @click="copy"
  >
    <AppIcon :name="copied ? 'check' : 'copy'" :size="small ? 13 : 15" />
    <span v-if="label">{{ copied ? '已复制' : label }}</span>
    <span v-else class="sr-only">{{ copied ? '已复制' : '复制' }}</span>
  </button>
</template>

<style scoped>
.copy-btn--done {
  color: var(--success);
}
</style>
