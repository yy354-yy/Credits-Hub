<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import CopyButton from '@/components/CopyButton.vue'
import { safeAuthUrl } from '@/utils/authSession'

const props = withDefaults(
  defineProps<{
    userCode: string
    /** 后端返回的 https 官方授权地址；非 https 或非法地址不渲染按钮。 */
    authUrl: string | null
    platformName?: string | null
    expiresLabel?: string | null
    showRefresh?: boolean
    canCancel?: boolean
    busy?: boolean
  }>(),
  { platformName: null, expiresLabel: null, showRefresh: false, canCancel: false, busy: false },
)

const emit = defineEmits<{ refresh: []; cancel: [] }>()

const safeUrl = computed(() => safeAuthUrl(props.authUrl))
</script>

<template>
  <div class="device-code">
    <p class="field-label">设备码</p>
    <div class="device-code__row">
      <code class="device-code__value" aria-live="polite">{{ userCode }}</code>
      <CopyButton :text="userCode" label="复制设备码" small />
    </div>
    <p class="small muted">
      在打开的页面确认授权后，这里会自动完成，不需要回来粘贴任何东西。
    </p>
    <div class="device-code__actions">
      <a
        v-if="safeUrl"
        class="btn btn--primary btn--sm"
        :href="safeUrl"
        target="_blank"
        rel="noopener noreferrer"
      >
        <AppIcon name="external" :size="14" />
        打开{{ platformName ? ` ${platformName} ` : '官方' }}授权页
      </a>
      <span v-else class="small muted">后端没有返回可用的 https 授权地址</span>
      <button
        v-if="canCancel"
        class="btn btn--sm"
        type="button"
        :disabled="busy"
        @click="emit('cancel')"
      >
        取消登录
      </button>
      <button
        v-if="showRefresh"
        class="btn btn--sm"
        type="button"
        :disabled="busy"
        @click="emit('refresh')"
      >
        <AppIcon :name="busy ? 'spinner' : 'refresh'" :size="14" />
        {{ busy ? '重新获取中…' : '重新获取授权码' }}
      </button>
    </div>
    <p v-if="expiresLabel" class="small muted device-code__expiry">{{ expiresLabel }}</p>
  </div>
</template>

<style scoped>
.device-code {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 13px;
  border: 1px solid color-mix(in srgb, var(--action) 40%, var(--border));
  border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--action) 7%, var(--surface-raised));
}

.device-code__row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.device-code__value {
  padding: 8px 12px;
  border: 1px dashed var(--border);
  border-radius: 8px;
  background: var(--surface);
  color: var(--text);
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 26px;
  font-weight: 650;
  letter-spacing: 0.16em;
  line-height: 34px;
  overflow-wrap: anywhere;
}

.device-code__actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.device-code__expiry {
  font-variant-numeric: tabular-nums;
}

@media (max-width: 479px) {
  .device-code__value {
    font-size: 21px;
    letter-spacing: 0.1em;
  }
}
</style>
