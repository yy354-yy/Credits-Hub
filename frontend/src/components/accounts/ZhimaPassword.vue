<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { ApiError } from '@/api/client'
import { zhimaCaptcha, zhimaPasswordLogin, zhimaResetSms, zhimaResetPassword } from '@/api/endpoints'

const props = defineProps<{ accountId?: string }>()
const emit = defineEmits<{ success: [id: string, label: string, reminder: boolean] }>()
const reset = ref(false), busy = ref(false), error = ref(''), note = ref('')
const name = ref(''), password = ref(''), confirm = ref(''), code = ref('')
const image = ref(''), codeId = ref(''), phone = ref(''), smsId = ref(''), seconds = ref(0)
let timer: number | undefined
let closed = false
onBeforeUnmount(() => { closed = true; window.clearInterval(timer) })
watch(phone, () => { smsId.value = ''; code.value = '' })
function message(err: unknown) {
  return err instanceof ApiError ? err.message : '连接失败，请稍后再试。'
}
async function refresh() {
  busy.value = true
  image.value = code.value = codeId.value = ''
  try {
    const data = await zhimaCaptcha()
    image.value = data.image
    codeId.value = data.code_id
  } catch (err) { error.value = message(err) }
  finally { busy.value = false }
}
onMounted(() => { void refresh() })
function changeMode(toReset: boolean) {
  reset.value = toReset
  error.value = note.value = password.value = confirm.value = code.value = ''
  if (toReset && /^1\d{10}$/.test(name.value)) phone.value = name.value
  if (!toReset) return refresh()
}
async function send() {
  if (busy.value || seconds.value) return
  busy.value = true
  error.value = note.value = code.value = smsId.value = ''
  try {
    const data = await zhimaResetSms(phone.value)
    if (closed) return
    smsId.value = data.sms_id
    note.value = '重置验证码已发送，请查看手机短信。'
    seconds.value = 60
    timer = window.setInterval(() => { if (--seconds.value <= 0) window.clearInterval(timer) }, 1000)
  } catch (err) { error.value = message(err) }
  finally { busy.value = false }
}
async function submit() {
  if (busy.value) return
  error.value = note.value = ''
  if (reset.value && password.value !== confirm.value) { error.value = '两次输入的新密码不一致。'; return }
  busy.value = true
  try {
    if (reset.value) {
      await zhimaResetPassword({ phone: phone.value, sms_id: smsId.value, sms_code: code.value, password: password.value })
      if (closed) return
      name.value = phone.value
      smsId.value = ''
      await changeMode(false)
      note.value = '密码已重置，请用新密码登录。'
      return
    }
    const result = await zhimaPasswordLogin({ name: name.value, password: password.value, code: code.value,
      code_id: codeId.value, account_id: props.accountId })
    password.value = ''
    if (!closed) emit('success', result.account_id, result.label, result.reminder)
  } catch (err) {
    if (closed) return
    if (err instanceof ApiError && err.code === 'ZHIMA_RESET_REQUIRED') changeMode(true)
    error.value = message(err)
    if (!reset.value) await refresh()
  } finally { busy.value = false }
}
</script>

<template>
  <form class="zm-password" @submit.prevent="submit">
    <template v-if="reset">
      <strong>短信重置芝麻密码</strong>
      <label>绑定手机号<input v-model.trim="phone" class="input" type="tel" autocomplete="tel" required maxlength="11" :disabled="busy" /></label>
      <div class="row">
        <label>短信验证码<input v-model.trim="code" class="input" inputmode="numeric" autocomplete="one-time-code" required maxlength="12" :disabled="busy" /></label>
        <button type="button" class="btn btn--sm" :disabled="busy || seconds > 0 || !/^1\d{10}$/.test(phone)" @click="send">{{ seconds ? `${seconds} 秒后重发` : '获取重置短信' }}</button>
      </div>
      <label>新密码（6–24 位）<input v-model="password" class="input" type="password" autocomplete="new-password" minlength="6" maxlength="24" required :disabled="busy" /></label>
      <label>确认新密码<input v-model="confirm" class="input" type="password" autocomplete="new-password" required maxlength="24" :disabled="busy" /></label>
    </template>
    <template v-else>
      <label>芝麻账号或手机号<input v-model.trim="name" class="input" autocomplete="username" maxlength="128" required :disabled="busy" /></label>
      <label>芝麻密码<input v-model="password" class="input" type="password" autocomplete="current-password" maxlength="128" required :disabled="busy" /></label>
      <div class="row">
        <label>图形验证码<input v-model.trim="code" class="input" autocomplete="off" maxlength="16" required :disabled="busy" /></label>
        <button class="captcha" type="button" :disabled="busy" @click="error = ''; refresh()">
          <img v-if="image" :src="image" alt="芝麻图形验证码" />{{ busy && !image ? '加载中…' : '换一张' }}
        </button>
      </div>
      <small class="muted">Hub 只保存加密登录凭据，不保存芝麻密码。</small>
    </template>
    <p v-if="note" role="status" class="small">{{ note }}</p>
    <p v-if="error" role="alert" class="small text--danger">{{ error }}</p>
    <button class="btn btn--primary" type="submit" :disabled="busy || !(reset ? smsId : codeId)">{{ busy ? '处理中…' : reset ? '确认重置密码' : '登录并绑定' }}</button>
    <button class="btn btn--ghost btn--sm" type="button" :disabled="busy" @click="changeMode(!reset)">{{ reset ? '返回密码登录' : '不知道初始密码？用短信重置' }}</button>
  </form>
</template>

<style scoped>
.zm-password, label { display: grid; gap: 12px; min-width: 0; }
label { gap: 6px; font-size: 14px; flex: 1; }
.row { display: flex; align-items: end; gap: 12px; }
.captcha { color: inherit; cursor: pointer; background: transparent; border: 0; font-size: 12px; }
.captcha img { display: block; width: min(35vw, 150px); border-radius: 6px; }
</style>
