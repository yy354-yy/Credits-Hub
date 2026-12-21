<script setup lang="ts">
import AppModal from './AppModal.vue'

withDefaults(
  defineProps<{
    open: boolean
    title: string
    message: string
    confirmLabel?: string
    cancelLabel?: string
    danger?: boolean
    loading?: boolean
  }>(),
  { confirmLabel: '确认', cancelLabel: '取消', danger: false, loading: false },
)

const emit = defineEmits<{ confirm: []; close: [] }>()
</script>

<template>
  <AppModal
    :open="open"
    :title="title"
    width="440px"
    :close-on-escape="!loading"
    :closable="!loading"
    @close="emit('close')"
  >
    <p class="confirm-text">{{ message }}</p>
    <slot />
    <template #footer>
      <button class="btn" type="button" :disabled="loading" @click="emit('close')">
        {{ cancelLabel }}
      </button>
      <button
        class="btn"
        :class="danger ? 'btn--danger' : 'btn--primary'"
        type="button"
        :disabled="loading"
        @click="emit('confirm')"
      >
        {{ loading ? '处理中…' : confirmLabel }}
      </button>
    </template>
  </AppModal>
</template>

<style scoped>
.confirm-text {
  font-size: 13px;
  line-height: 21px;
  color: var(--text);
  margin-bottom: 4px;
}
</style>
