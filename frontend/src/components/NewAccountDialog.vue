<script setup lang="ts">
import { ref, watch } from 'vue'
import AppModal from './AppModal.vue'
import AppIcon from './AppIcon.vue'
import { useAccountsStore } from '@/stores/accounts'
import { useUiStore } from '@/stores/ui'
import { describeError } from '@/utils/status'
import type { Account, Platform } from '@/api/types'

const props = defineProps<{
  open: boolean
  platforms: Platform[]
  defaultPlatform?: string | null
}>()

const emit = defineEmits<{ close: []; created: [account: Account] }>()

const accounts = useAccountsStore()
const ui = useUiStore()

const platformId = ref('')
const label = ref('')
const submitting = ref(false)
const error = ref<string | null>(null)

function reset() {
  platformId.value = props.defaultPlatform ?? ''
  label.value = ''
  error.value = null
  submitting.value = false
}

async function submit() {
  error.value = null
  if (!platformId.value) {
    error.value = '请选择平台'
    return
  }
  const trimmed = label.value.trim()
  if (trimmed.length < 1 || trimmed.length > 40) {
    error.value = '账号名称需为 1–40 字符'
    return
  }
  submitting.value = true
  try {
    const account = await accounts.add(platformId.value, trimmed)
    ui.notify('info', '账号已创建：未登录，点该行「登录」打开官方登录会话')
    emit('created', account)
    emit('close')
  } catch (err) {
    error.value = describeError(err)
  } finally {
    submitting.value = false
  }
}

watch(
  () => props.open,
  (open) => {
    if (open) reset()
  },
)
</script>

<template>
  <AppModal :open="open" title="新建账号" width="480px" @close="emit('close')">
    <form class="new-account" novalidate @submit.prevent="submit">
      <p class="small muted">
        仅用于你自己的合法账号；系统不收集账号密码、Cookie 或客户端凭据。新建后默认停用、未登录：
        创建成功后先点亮该行「启用」开关，再点「登录」打开官方登录会话。
      </p>

      <div class="field">
        <label class="field-label" for="new-account-platform">平台</label>
        <select id="new-account-platform" v-model="platformId" class="select" :disabled="submitting">
          <option disabled value="">请选择平台</option>
          <option v-for="platform in platforms" :key="platform.platform_id" :value="platform.platform_id">
            {{ platform.display_name }}
          </option>
        </select>
        <span class="field-hint">人工平台（千问/CodeArts/豆包）不在此列，仅做提醒。</span>
      </div>

      <div class="field">
        <label class="field-label" for="new-account-label">账号名称</label>
        <input
          id="new-account-label"
          v-model="label"
          class="input"
          type="text"
          maxlength="40"
          autocomplete="off"
          placeholder="例如 MiniMax Code 3"
          :disabled="submitting"
        />
        <span class="field-hint">{{ label.trim().length }} / 40</span>
      </div>

      <div v-if="error" class="alert alert--danger" role="alert">
        <AppIcon name="alert-circle" :size="16" />
        <div class="alert__body">{{ error }}</div>
      </div>

      <div class="new-account__actions">
        <button class="btn" type="button" :disabled="submitting" @click="emit('close')">取消</button>
        <button class="btn btn--primary" type="submit" :disabled="submitting">
          {{ submitting ? '创建中…' : '创建账号' }}
        </button>
      </div>
    </form>
  </AppModal>
</template>

<style scoped>
.new-account {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.new-account__actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
