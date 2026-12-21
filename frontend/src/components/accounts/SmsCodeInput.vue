<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import { SMS_PHONE_PATTERN } from '@/utils/loginMethods'

const props = withDefaults(
  defineProps<{
    phone: string
    code: string
    disabled?: boolean
    sending?: boolean
    /** 已经发过一次验证码（按钮文案变成「重新发送」）。 */
    sent?: boolean
    /** 后端脱敏后的手机号，用于发送成功提示。 */
    sentTo?: string
    /** 冷却剩余秒数，0 表示可以再发。 */
    cooldown?: number
  }>(),
  { disabled: false, sending: false, sent: false, sentTo: '', cooldown: 0 },
)

const emit = defineEmits<{
  'update:phone': [value: string]
  'update:code': [value: string]
  send: []
}>()

const phoneValid = computed(() => SMS_PHONE_PATTERN.test(props.phone.trim()))
const canSend = computed(
  () => phoneValid.value && !props.disabled && !props.sending && props.cooldown <= 0,
)
const sendLabel = computed(() => {
  if (props.sending) return '发送中…'
  if (props.cooldown > 0) return `${props.cooldown} 秒后可重发`
  return props.sent ? '重新发送验证码' : '发送验证码'
})

function onPhone(event: Event) {
  const value = (event.target as HTMLInputElement).value.replace(/\D/g, '').slice(0, 11)
  emit('update:phone', value)
}

function onCode(event: Event) {
  const value = (event.target as HTMLInputElement).value.replace(/\D/g, '').slice(0, 8)
  emit('update:code', value)
}
</script>

<template>
  <div class="field">
    <label class="field-label" for="sms-phone">手机号</label>
    <div class="sms-input">
      <input
        id="sms-phone"
        class="input"
        type="tel"
        inputmode="numeric"
        autocomplete="tel"
        maxlength="11"
        placeholder="11 位中国大陆手机号"
        :value="phone"
        :disabled="disabled"
        @input="onPhone"
      />
      <button
        class="btn btn--sm sms-input__send"
        type="button"
        :disabled="!canSend"
        @click="emit('send')"
      >
        <AppIcon name="arrow-right" :size="14" />
        {{ sendLabel }}
      </button>
    </div>
    <span class="field-hint">
      验证码由后端向官方短信接口申请；手机号与验证码只提交给本站后端，前端不保存。
    </span>
  </div>

  <div class="field">
    <label class="field-label" for="sms-code">短信验证码</label>
    <input
      id="sms-code"
      class="input"
      type="text"
      inputmode="numeric"
      autocomplete="one-time-code"
      maxlength="8"
      placeholder="收到的验证码"
      :value="code"
      :disabled="disabled"
      @input="onCode"
    />
    <span v-if="sent && sentTo" class="field-hint">验证码已发送到 {{ sentTo }}，请查看短信。</span>
  </div>
</template>

<style scoped>
.sms-input {
  display: flex;
  gap: var(--space-2, 8px);
  align-items: stretch;
}

.sms-input .input {
  flex: 1 1 auto;
  min-width: 0;
}

.sms-input__send {
  flex: 0 0 auto;
  white-space: nowrap;
}
</style>
