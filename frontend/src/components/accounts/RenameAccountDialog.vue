<script setup lang="ts">
import { ref, watch } from 'vue'
import AppModal from '@/components/AppModal.vue'
import AppIcon from '@/components/AppIcon.vue'

const props = withDefaults(
  defineProps<{
    open: boolean
    accountLabel: string
    loading?: boolean
    error?: string | null
  }>(),
  { loading: false, error: null },
)

const emit = defineEmits<{ close: []; save: [label: string] }>()

const label = ref('')
const localError = ref<string | null>(null)

watch(
  () => props.open,
  (open) => {
    if (open) {
      label.value = props.accountLabel
      localError.value = null
    }
  },
)

function submit() {
  const trimmed = label.value.trim()
  if (trimmed.length < 1 || trimmed.length > 40) {
    localError.value = '账号名称需为 1–40 字符（首尾空格会被去掉）'
    return
  }
  localError.value = null
  emit('save', trimmed)
}
</script>

<template>
  <AppModal
    :open="open"
    title="修改账号昵称"
    width="440px"
    :close-on-escape="!loading"
    :closable="!loading"
    @close="emit('close')"
  >
    <form class="rename" novalidate @submit.prevent="submit">
      <div class="field">
        <label class="field-label" for="rename-account-label">昵称</label>
        <input
          id="rename-account-label"
          v-model="label"
          class="input"
          type="text"
          maxlength="40"
          autocomplete="off"
          :disabled="loading"
        />
        <span class="field-hint">{{ label.trim().length }} / 40</span>
      </div>
      <p v-if="localError || error" class="alert alert--danger" role="alert">
        <AppIcon name="alert-circle" :size="16" />
        <span>{{ localError || error }}</span>
      </p>
      <div class="rename__actions">
        <button class="btn" type="button" :disabled="loading" @click="emit('close')">取消</button>
        <button class="btn btn--primary" type="submit" :disabled="loading">
          {{ loading ? '保存中…' : '保存' }}
        </button>
      </div>
    </form>
  </AppModal>
</template>

<style scoped>
.rename {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.rename__actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
