<script setup lang="ts">
import { authorizeRouter } from '@/utils/openrouter'
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import QRCode from 'qrcode'
import AppIcon from '@/components/AppIcon.vue'
import CopyButton from '@/components/CopyButton.vue'
import DeviceCodeBox from '@/components/accounts/DeviceCodeBox.vue'
import PatInput from '@/components/accounts/PatInput.vue'
import ImportInput from '@/components/accounts/ImportInput.vue'
import SmsCodeInput from '@/components/accounts/SmsCodeInput.vue'
import ZhimaPassword from '@/components/accounts/ZhimaPassword.vue'
import { useAccountsStore } from '@/stores/accounts'
import { usePlatformsStore } from '@/stores/platforms'
import { useUiStore } from '@/stores/ui'
import {
  cancelAuthSession,
  createAuthSession,
  getAuthSession,
  loginAccount as loginAccountSession,
  loginZhimaToken,
  patchAccount,
  sendSmsCode,
} from '@/api/endpoints'
import {
  describeAuthSessionError,
  formatCountdown,
  isSessionExpired,
  isSessionUnsupported,
  pollDelay,
  remainingSeconds,
  safeAuthUrl,
  sessionRegion,
  sessionSafeReason,
  terminalSessionView,
} from '@/utils/authSession'
import {
  LOGIN_METHOD_META,
  SMS_PHONE_PATTERN,
  buildLoginPayload,
  canLoginPlatform,
  defaultLoginMethod,
  loginMethodRestartLabel,
  loginMethodSubmitLabel,
  needsCredentialInput,
  supportedLoginMethods,
} from '@/utils/loginMethods'
import { describeError } from '@/utils/status'
import { importCopyFor } from '@/utils/importCopy'
import { TRAE_WEB_TOKEN_SNIPPET } from '@/utils/traeWebSnippet'
import { patGuideFor } from '@/utils/patGuide'
import type { Account, AuthSession, AuthSessionStart, AuthSessionState, LoginMethod, Platform } from '@/api/types'

type Step = 'form' | 'authorize'
type AuthPhase = 'idle' | 'starting' | 'pending' | 'active' | 'expired' | 'failed' | 'canceled' | 'unsupported'

export interface LoginAccountTarget {
  id: string
  label: string
  platformId: string
  region?: string
}

const props = withDefaults(
  defineProps<{
    open: boolean
    platforms: Platform[]
    fixedPlatformId?: string | null
    defaultPlatformId?: string | null
    loginAccount?: LoginAccountTarget | null
  }>(),
  { fixedPlatformId: null, defaultPlatformId: null, loginAccount: null },
)

const emit = defineEmits<{
  close: []
  created: [account: Account]
  authorized: [accountId: string]
}>()

const accounts = useAccountsStore()
const platformsStore = usePlatformsStore()
const ui = useUiStore()

const panel = ref<HTMLElement | null>(null)
const platformId = ref('')
const label = ref('')
// 昵称框先只读，获得焦点后才可编辑：避免浏览器把工作台登录用户名自动填进来。
const labelEditable = ref(false)
const method = ref<LoginMethod | ''>('')
const patToken = ref('')
const traeModes = { web: '网页登录', file: '客户端文件登录' }
const traeMode = ref<keyof typeof traeModes>('web')
watch(traeMode, () => {
  importText.value = ''
  importFileName.value = ''
  importFileError.value = null
  error.value = null
}, { flush: 'sync' })
const importText = ref('')
const importFileName = ref('')
const importFileError = ref<string | null>(null)
// SMS 登录（芝麻）：手机号 + 验证码，验证码由后端发、后端校验。
const smsPhone = ref('')
const smsCode = ref('')
const smsCaptchaId = ref<string | null>(null)
const smsSending = ref(false)
const smsSent = ref(false)
const smsSentTo = ref('')
const smsCooldown = ref(0)
const step = ref<Step>('form')
const creating = ref(false)
const submittingAuth = ref(false)
const error = ref<string | null>(null)
const createdAccount = ref<Account | null>(null)
const authPhase = ref<AuthPhase>('idle')
const authMessage = ref<string | null>(null)
const authError = ref<string | null>(null)
const closePrompt = ref(false)
const canceling = ref(false)
const session = ref<AuthSession | null>(null)
const sessionId = ref('')
const authUrl = ref('')
const userCode = ref('')
const verifyUrl = ref('')
const expiresAt = ref('')
const pollAfter = ref(2000)
const countdownSeconds = ref<number | null>(null)
let controller: AbortController | null = null
let pollTimer: number | null = null
let expiryTimer: number | null = null
let countdownTimer: number | null = null
let smsTimer: number | null = null
let closeTimer: number | null = null
let previousFocus: HTMLElement | null = null
let previousOverflow = ''

const loginTarget = computed<LoginAccountTarget | null>(() => props.loginAccount)
const loginMode = computed(() => Boolean(loginTarget.value))
const platform = computed<Platform | null>(
  () => props.platforms.find((item) => item.platform_id === platformId.value) ?? null,
)
const fixed = computed(() => Boolean(props.fixedPlatformId || loginMode.value))
const trimmed = computed(() => label.value.trim())
const labelTooLong = computed(() => trimmed.value.length > 40)
const labelValid = computed(() => trimmed.value.length >= 1 && trimmed.value.length <= 40)

function visibleMethods(item: Platform | null | undefined) {
  const methods = supportedLoginMethods(item)
  return methods.filter(m => m !== 'IMPORT' || !['qoder_cn','qoder_intl','minimax_cn','minimax_intl'].includes(item?.platform_id ?? ''))
}
const methodOptions = computed<LoginMethod[]>(() => visibleMethods(platform.value))
const apiKeyMode = computed(() => ['xfyun', 'sensenova', 'deepseek'].includes(platformId.value))
const routerMode = computed(() => platformId.value === 'openrouter')
function importName(id: string) {
  if (id === 'openrouter') return '官网授权'
  if (id === 'trae_cn') return '网页登录 · 客户端文件'
  if (['xfyun','sensenova','deepseek'].includes(id)) return 'API Key'
  return LOGIN_METHOD_META.IMPORT.label
}
let authorization: AbortController | undefined
const waiting = ref(false)
function stopAuthorization() {
  authorization?.abort()
  authorization = undefined
  waiting.value = false
}
watch([platformId, () => props.open], stopAuthorization)
onBeforeUnmount(stopAuthorization)
const effectiveMethod = computed<LoginMethod | null>(() => {
  if (method.value && methodOptions.value.includes(method.value)) return method.value
  return methodOptions.value[0] ?? null
})
const methodMeta = computed(() => (effectiveMethod.value ? LOGIN_METHOD_META[effectiveMethod.value] : null))
/** IMPORT 文案跟平台走（明细在 utils/importCopy.ts，可单测）。 */
const importCopy = computed(() => importCopyFor(platform.value?.platform_id))
const importFieldLabel = computed(() => importCopy.value.label)
const importFieldPlaceholder = computed(() => importCopy.value.placeholder)
const importFieldHint = computed(() => importCopy.value.hint)
/** PAT 类平台的「去哪拿令牌」向导（Qoder 走账号后台的服务集成页）。 */
const patGuide = computed(() => patGuideFor(platform.value?.platform_id))
const patGuideLink = computed(() => {
  const url = patGuide.value?.url
  if (!url) return null
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'https:' ? parsed.toString() : null
  } catch {
    return null
  }
})
const requiresCredential = computed(() => needsCredentialInput(effectiveMethod.value))
const region = computed(() => sessionRegion(platform.value?.region ?? loginTarget.value?.region))
const effectiveLabel = computed(
  () => createdAccount.value?.label || loginTarget.value?.label || trimmed.value || (authPhase.value === 'failed' ? '未创建账号' : '待创建账号'),
)
const authUrlSafe = computed(() => safeAuthUrl(authUrl.value))
/** DEVICE_CODE 按 M21g 契约用 auth_url，兼容旧的 verify_url。 */
const deviceCodeUrlSafe = computed(() => safeAuthUrl(authUrl.value) ?? safeAuthUrl(verifyUrl.value))
const currentAuthUrl = computed(() =>
  effectiveMethod.value === 'DEVICE_CODE' ? deviceCodeUrlSafe.value : authUrlSafe.value,
)
const openAuthLabel = computed(() =>
  effectiveMethod.value === 'DEVICE_CODE'
    ? `打开${platform.value ? ` ${platform.value.display_name} ` : '官方'}授权页`
    : '打开授权页',
)
const countdownLabelText = computed(() => {
  if (countdownSeconds.value === null) return null
  return countdownSeconds.value > 0 ? `剩余 ${formatCountdown(countdownSeconds.value)}` : '已过期'
})
const expiredNote = computed(() =>
  effectiveMethod.value === 'DEVICE_CODE' ? '验证码已过期，请重新获取。' : '登录超时，请重试。',
)

/** 失败时的说明；SMS 是同步校验，失败后回到表单直接改正验证码。 */
const authFailedNote = computed(() => {
  if (routerMode.value) return '授权未完成，请重新发起官网授权。'
  if (requiresCredential.value) return '校验未通过，输入已保留，可以直接修正后重试。'
  if (effectiveMethod.value === 'SMS') return '验证码校验未通过，手机号已保留，改正验证码或重新发码后再试。'
  return '官方登录未完成，可以重新发起。'
})

const canCreate = computed(
  () =>
    Boolean(platform.value) &&
    canLoginPlatform(platform.value) &&
    methodOptions.value.length > 0 &&
    !labelTooLong.value,
)
const canCreateLater = computed(() => canCreate.value && labelValid.value)
const canSubmit = computed(() => {
  if (!canCreate.value || submittingAuth.value || creating.value) return false
  const current = effectiveMethod.value
  if (!current) return false
  if (current === 'PAT') return Boolean(patToken.value.trim())
  if (current === 'IMPORT') return routerMode.value ? !waiting.value : Boolean(importText.value.trim())
  if (current === 'SMS') {
    return SMS_PHONE_PATTERN.test(smsPhone.value.trim()) && smsCode.value.trim().length >= 4
  }
  return true
})

const qrDataUrl = ref('')
const qrState = ref<'idle' | 'loading' | 'ready' | 'failed'>('idle')
let qrSeq = 0

watch(
  authUrlSafe,
  async (url) => {
    if (effectiveMethod.value !== 'QR') {
      qrSeq += 1
      qrDataUrl.value = ''
      qrState.value = 'idle'
      return
    }
    const seq = ++qrSeq
    qrDataUrl.value = ''
    qrState.value = url ? 'loading' : 'idle'
    if (!url) return
    try {
      const data = await QRCode.toDataURL(url, {
        errorCorrectionLevel: 'M',
        margin: 1,
        width: 220,
        color: { dark: '#111111', light: '#ffffff' },
      })
      if (seq !== qrSeq) return
      qrDataUrl.value = data
      qrState.value = 'ready'
    } catch {
      if (seq === qrSeq) qrState.value = 'failed'
    }
  },
  { immediate: true },
)

const authHost = computed(() => {
  if (!authUrlSafe.value) return ''
  try {
    return new URL(authUrlSafe.value).host
  } catch {
    return ''
  }
})
const title = computed(() => {
  if (loginMode.value) return `登录 ${loginTarget.value?.label ?? '账号'}`
  if (step.value === 'authorize') return '登录授权'
  return platform.value ? `添加 ${platform.value.display_name} 账号` : '添加账号'
})
const terminalView = computed(() => {
  const map: Partial<Record<AuthPhase, AuthSessionState>> = {
    active: 'AUTHORIZED',
    failed: 'FAILED',
    expired: 'EXPIRED',
    canceled: 'CANCELED',
  }
  const state = map[authPhase.value]
  return state ? terminalSessionView(state, authError.value, effectiveMethod.value) : null
})
const authLabel = computed(() => {
  if (authPhase.value === 'active') return '已登录'
  if (authPhase.value === 'pending') {
    return effectiveMethod.value === 'DEVICE_CODE' ? '等待授权确认' : '等待官方登录'
  }
  if (authPhase.value === 'starting') {
    return requiresCredential.value ? '正在校验凭据' : '正在创建登录会话'
  }
  if (terminalView.value) return terminalView.value.label
  if (authPhase.value === 'unsupported') return '登录服务未就绪'
  return '待开始'
})
const authTone = computed(() => {
  if (authPhase.value === 'active') return 'success'
  if (authPhase.value === 'pending' || authPhase.value === 'starting') return 'info'
  if (terminalView.value) return terminalView.value.tone
  return 'muted'
})
const authIcon = computed(() => {
  if (authPhase.value === 'active') return 'check'
  if (terminalView.value?.tone === 'danger') return 'alert-circle'
  if (terminalView.value) return 'clock'
  if (authPhase.value === 'pending' || authPhase.value === 'starting') return 'spinner'
  if (authPhase.value === 'unsupported') return 'alert-circle'
  return 'key'
})
const balanceSupported = computed(() => platform.value?.capabilities.includes('BALANCE_READ') === true)

const zhimaMode = ref<'sms' | 'password'>('sms')
const passwordMode = computed(() => platformId.value === 'zhima_cn' && effectiveMethod.value === 'SMS' && zhimaMode.value === 'password')
watch(zhimaMode, () => { error.value = null; authError.value = null })
async function passwordSuccess(id: string, label: string, reminder: boolean) {
  step.value = 'authorize'
  if (reminder) ui.notify('success', '芝麻登录成功，请到芝麻官网查看账号提醒。')
  await finishAuthorized({ account: { id, label, masked_uid: null } })
}

let providerRevision = 0
function clearProviderInputs() {
  traeMode.value = 'web'
  providerRevision++
  zhimaMode.value = 'sms'
  error.value = null
  patToken.value = ''
  importText.value = ''
  importFileName.value = ''
  importFileError.value = null
  smsPhone.value = ''
  smsCode.value = ''
  smsCaptchaId.value = null
  smsSending.value = false
  smsSent.value = false
  smsSentTo.value = ''
  smsCooldown.value = 0
  clearSmsCooldown()
}

watch(platformId, () => {
  clearProviderInputs()
  method.value = defaultLoginMethod(platform.value) ?? ''
})

function reset() {
  stopPolling()
  if (closeTimer) window.clearTimeout(closeTimer)
  closeTimer = null
  platformId.value = props.loginAccount?.platformId ?? props.fixedPlatformId ?? props.defaultPlatformId ?? ''
  label.value = props.loginAccount?.label ?? ''
  labelEditable.value = false
  const initialPlatform = props.platforms.find((item) => item.platform_id === platformId.value) ?? null
  method.value = defaultLoginMethod(initialPlatform) ?? ''
  clearProviderInputs()
  step.value = 'form'
  creating.value = false
  submittingAuth.value = false
  error.value = null
  createdAccount.value = null
  authPhase.value = 'idle'
  authMessage.value = null
  authError.value = null
  closePrompt.value = false
  canceling.value = false
  session.value = null
  sessionId.value = ''
  authUrl.value = ''
  userCode.value = ''
  verifyUrl.value = ''
  expiresAt.value = ''
  pollAfter.value = 2000
  countdownSeconds.value = null
}

function clearExpiryTimer() {
  if (expiryTimer) window.clearTimeout(expiryTimer)
  expiryTimer = null
}

function clearCountdown() {
  if (countdownTimer) window.clearInterval(countdownTimer)
  countdownTimer = null
}

function clearSmsCooldown() {
  if (smsTimer) window.clearInterval(smsTimer)
  smsTimer = null
}

/** 发送短信验证码；后端返回 captchaId（上游给的话）随验证码一起提交。 */
async function sendSmsCodeNow() {
  if (smsSending.value || smsCooldown.value > 0) return
  error.value = null
  const phone = smsPhone.value.trim()
  if (!SMS_PHONE_PATTERN.test(phone)) {
    error.value = '请填写 11 位中国大陆手机号'
    return
  }
  const target = platformId.value || platform.value?.platform_id || ''
  if (!target) {
    error.value = '请选择供应商'
    return
  }
  const revision = providerRevision
  smsSending.value = true
  try {
    const result = await sendSmsCode(target, phone)
    if (revision !== providerRevision) return
    smsCaptchaId.value = result.captcha_id ?? null
    smsSent.value = true
    smsSentTo.value = result.phone || phone
    smsCooldown.value = 60
    clearSmsCooldown()
    smsTimer = window.setInterval(() => {
      smsCooldown.value = Math.max(0, smsCooldown.value - 1)
      if (smsCooldown.value === 0) clearSmsCooldown()
    }, 1000)
    ui.notify('success', `验证码已发送到 ${smsSentTo.value}`)
  } catch (err) {
    if (revision === providerRevision) error.value = describeError(err)
  } finally {
    if (revision === providerRevision) smsSending.value = false
  }
}

function markExpired(message = expiredNote.value) {
  if (authPhase.value !== 'starting' && authPhase.value !== 'pending') return
  authPhase.value = 'expired'
  authMessage.value = message
  authError.value = null
  stopPolling()
}

/** 芝麻浏览器 Token 登录：短信被风控收不到时的替代入口。 */
const tokenLoginOpen = ref(false)
const zhimaToken = ref('')
const zhimaRefreshToken = ref('')
const tokenSubmitting = ref(false)

function toggleTokenLogin() {
  tokenLoginOpen.value = !tokenLoginOpen.value
}

async function submitZhimaToken() {
  const token = zhimaToken.value.trim()
  if (!token || tokenSubmitting.value) return
  tokenSubmitting.value = true
  error.value = null
  authError.value = null
  try {
    const result = await loginZhimaToken(token, zhimaRefreshToken.value.trim() || null)
    stopPolling()
    authPhase.value = 'active'
    authMessage.value = `Token 有效（${result.models} 个模型），账号 ${result.label} 已就绪。`
    await accounts.load(true)
    await accounts.loadStatuses(true)
    await platformsStore.load(true)
    ui.notify('success', `登录成功：${result.label}`)
    emit('authorized', result.account_id)
    if (closeTimer) window.clearTimeout(closeTimer)
    closeTimer = window.setTimeout(() => emit('close'), 1500)
  } catch (err) {
    error.value = describeError(err)
  } finally {
    tokenSubmitting.value = false
  }
}

function scheduleExpiry() {
  clearExpiryTimer()
  const deadline = Date.parse(expiresAt.value)
  if (!Number.isFinite(deadline)) return
  const remaining = deadline - Date.now()
  if (remaining <= 0) {
    markExpired()
    return
  }
  expiryTimer = window.setTimeout(() => markExpired(), Math.min(remaining, 2_147_483_647))
}

function startCountdown() {
  clearCountdown()
  const tick = () => {
    const remaining = remainingSeconds(expiresAt.value)
    countdownSeconds.value = remaining
    if (remaining !== null && remaining <= 0) {
      clearCountdown()
      markExpired()
    }
  }
  tick()
  if (authPhase.value === 'pending') {
    countdownTimer = window.setInterval(tick, 1000)
  }
}

function stopPolling() {
  controller?.abort()
  controller = null
  if (pollTimer) window.clearTimeout(pollTimer)
  pollTimer = null
  clearExpiryTimer()
  clearCountdown()
}

function focusable(): HTMLElement[] {
  const root = closePrompt.value ? panel.value?.querySelector<HTMLElement>('.drawer__prompt') : panel.value
  if (!root) return []
  return [...root.querySelectorAll<HTMLElement>(
    'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [href], [tabindex]:not([tabindex="-1"])',
  )].filter((element) => element.offsetParent !== null)
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    requestClose()
    return
  }
  if (event.key !== 'Tab') return
  const list = focusable()
  if (list.length === 0) return
  const first = list[0]
  const last = list[list.length - 1]
  const active = document.activeElement as HTMLElement | null
  if (event.shiftKey && active === first) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && active === last) {
    event.preventDefault()
    first.focus()
  }
}

async function activate() {
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  previousOverflow = document.body.style.overflow
  document.body.style.overflow = 'hidden'
  document.addEventListener('keydown', onKeydown, true)
  reset()
  await nextTick()
  if (loginMode.value) {
    // 已有账号重新登录：二维码/设备码直接发起；PAT/IMPORT 需要先填凭据。
    if (effectiveMethod.value === 'QR' || effectiveMethod.value === 'DEVICE_CODE') {
      step.value = 'authorize'
      void startSession()
    }
  }
  panel.value?.querySelector<HTMLElement>('select:not(:disabled), input:not(:disabled):not([readonly]), textarea:not(:disabled)')?.focus()
}

function deactivate() {
  clearProviderInputs()
  stopPolling()
  clearSmsCooldown()
  if (closeTimer) window.clearTimeout(closeTimer)
  closeTimer = null
  // 关闭抽屉即放弃尚未完成的会话；AUTHORIZED 后不再 DELETE。
  if (sessionId.value && (authPhase.value === 'starting' || authPhase.value === 'pending')) {
    void cancelAuthSession(sessionId.value).catch(() => undefined)
  }
  document.body.style.overflow = previousOverflow
  document.removeEventListener('keydown', onKeydown, true)
  previousFocus?.focus?.()
  previousFocus = null
}

watch(
  () => props.open,
  (open) => {
    if (open) void activate()
    else deactivate()
  },
)

watch(
  () => [platformId.value, methodOptions.value] as const,
  () => {
    if (!method.value || !methodOptions.value.includes(method.value)) {
      method.value = methodOptions.value[0] ?? ''
    }
  },
)

watch(
  () => props.loginAccount,
  () => {
    if (props.open) void activate()
  },
)

onBeforeUnmount(() => {
  if (props.open) deactivate()
})

watch(authPhase, phase => {
  if (phase !== 'pending' && phase !== 'starting') closePrompt.value = false
})
watch(closePrompt, async visible => {
  if (!visible) return
  await nextTick()
  panel.value?.querySelector<HTMLButtonElement>('.drawer__prompt button')?.focus()
})

function requestClose() {
  if (canceling.value) return
  if (closePrompt.value) {
    keepWaiting()
    return
  }
  // PAT/IMPORT 的校验请求一旦发出，后端可能已经创建账号；不允许用“取消”制造歧义。
  if (submittingAuth.value) {
    authError.value = requiresCredential.value
      ? '正在等待后端校验凭据，请收到结果后再关闭；此时关闭不会取消已发出的请求。'
      : '正在创建登录会话，请稍候再关闭。'
    return
  }
  if (sessionId.value && authPhase.value !== 'active') {
    if (authPhase.value === 'starting' || authPhase.value === 'pending') {
      closePrompt.value = true
      return
    }
    void cancelAndClose()
    return
  }
  emit('close')
}

function keepWaiting() {
  closePrompt.value = false
  panel.value?.querySelector<HTMLButtonElement>('.drawer__head button')?.focus()
}

async function cancelAndClose() {
  canceling.value = true
  closePrompt.value = false
  stopPolling()
  const id = sessionId.value
  sessionId.value = ''
  try {
    if (id) await cancelAuthSession(id)
  } catch {
    /* 取消失败不阻塞关闭；未完成会话会由后端过期清理 */
  } finally {
    canceling.value = false
  }
  authPhase.value = 'canceled'
  ui.notify('info', '已取消本次官方登录，不会创建账号')
  emit('close')
}

/** PENDING 时的显式取消：DELETE 204 或 409 都按已取消处理，不关闭抽屉。 */
async function cancelPending() {
  if (canceling.value || submittingAuth.value || authPhase.value !== 'pending') return
  canceling.value = true
  stopPolling()
  const id = sessionId.value
  let failed: string | null = null
  try {
    if (id) await cancelAuthSession(id)
  } catch (err) {
    const status = (err as { status?: number } | null)?.status
    if (status !== 409) failed = describeAuthSessionError(err)
  } finally {
    canceling.value = false
  }
  if (failed) {
    authError.value = failed
    return
  }
  sessionId.value = ''
  userCode.value = ''
  authUrl.value = ''
  verifyUrl.value = ''
  expiresAt.value = ''
  countdownSeconds.value = null
  authError.value = null
  authPhase.value = 'canceled'
  authMessage.value = '已取消本次登录，不会创建账号；可以重新获取授权码。'
}

async function create(andLogin: boolean) {
  error.value = null
  if (!platform.value) {
    error.value = '请选择供应商'
    return
  }
  if (!canLoginPlatform(platform.value)) {
    error.value = '该平台尚未接入真实接口'
    return
  }
  if (labelTooLong.value) {
    error.value = '账号昵称需为 1–40 字符（首尾空格会被去掉）'
    return
  }
  if (creating.value) return
  if (andLogin) {
    await submitLogin()
    return
  }
  if (!labelValid.value) {
    error.value = '账号昵称需为 1–40 字符（首尾空格会被去掉）'
    return
  }
  creating.value = true
  try {
    const account = await accounts.add(platformId.value, trimmed.value)
    createdAccount.value = account
    emit('created', account)
    await accounts.loadStatuses(true, [account.id])
    ui.notify('info', '账号已创建（未授权、默认停用），登录并启用后才会参与任务')
    emit('close')
  } catch (err) {
    error.value = describeError(err)
  } finally {
    creating.value = false
  }
}

function applySession(next: AuthSession | AuthSessionStart) {
  session.value = next as AuthSession
  if (next.auth_url) authUrl.value = next.auth_url
  if (next.user_code) userCode.value = next.user_code
  if (next.verify_url) verifyUrl.value = next.verify_url
  if (next.expires_at) expiresAt.value = next.expires_at
  if (next.poll_after_ms) pollAfter.value = pollDelay(next.poll_after_ms)
  scheduleExpiry()
}

function authPendingMessage(): string {
  if (effectiveMethod.value === 'DEVICE_CODE') {
    return '在打开的页面确认授权后，这里会自动完成，不需要回来粘贴任何东西。'
  }
  if (effectiveMethod.value === 'QR') {
    return '请扫码或打开官方页面，授权后本页会自动更新。'
  }
  return '正在确认登录状态…'
}

async function submitLogin() {
  if (!routerMode.value) return submitCredentials()
  if (waiting.value) return
  const controller = new AbortController()
  authorization = controller
  waiting.value = true
  error.value = null
  try {
    const payload = await authorizeRouter(controller.signal)
    if (controller.signal.aborted) return
    importText.value = payload
    await submitCredentials()
  } catch (err) {
    if (!controller.signal.aborted) error.value = describeError(err)
  } finally {
    if (authorization === controller) {
      importText.value = ''
      stopAuthorization()
    }
  }
}

async function submitCredentials() {
  error.value = null
  importFileError.value = null
  if (!platform.value) {
    error.value = '请选择供应商'
    return
  }
  const current = effectiveMethod.value
  if (!current) {
    error.value = '后端没有为该平台提供登录方式'
    return
  }
  if (labelTooLong.value) {
    error.value = '账号昵称需为 1–40 字符（首尾空格会被去掉）'
    return
  }
  const built = buildLoginPayload(current, {
    pat: patToken.value,
    importText: importText.value,
    phone: smsPhone.value,
    smsCode: smsCode.value,
    captchaId: smsCaptchaId.value,
  })
  if (!built.ok) {
    error.value = built.error
    return
  }
  step.value = 'authorize'
  await startSession(current, built.payload)
}

async function startSession(
  methodToUse: LoginMethod | null = effectiveMethod.value,
  payload: Record<string, string> = {},
) {
  if (submittingAuth.value || authPhase.value === 'pending' || authPhase.value === 'active') return
  if (!platform.value || !methodToUse) {
    authPhase.value = 'failed'
    authError.value = '该平台没有可用的登录方式'
    return
  }
  if (!canLoginPlatform(platform.value)) {
    authPhase.value = 'failed'
    authError.value = '该平台没有可用的登录方式'
    return
  }
  if (!payload || Object.keys(payload).length === 0) {
    const built = buildLoginPayload(methodToUse, {
      pat: patToken.value,
      importText: importText.value,
      phone: smsPhone.value,
      smsCode: smsCode.value,
      captchaId: smsCaptchaId.value,
    })
    if (!built.ok) {
      error.value = built.error
      return
    }
    payload = built.payload
  }
  stopPolling()
  const previous = sessionId.value
  if (previous) void cancelAuthSession(previous).catch(() => undefined)
  session.value = null
  sessionId.value = ''
  authUrl.value = ''
  userCode.value = ''
  verifyUrl.value = ''
  expiresAt.value = ''
  countdownSeconds.value = null
  authError.value = null
  authPhase.value = 'starting'
  submittingAuth.value = true
  authMessage.value =
    methodToUse === 'PAT' || methodToUse === 'IMPORT'
      ? '正在把凭据交给后端校验，不会在浏览器解析或保存…'
      : methodToUse === 'SMS'
        ? '正在把手机号和验证码交给后端校验…'
        : '正在创建官方登录会话…'
  controller = new AbortController()
  try {
    const started =
      loginMode.value && methodToUse === 'QR'
        ? await loginAccountSession(loginTarget.value!.id)
        : await createAuthSession(
            platformId.value,
            region.value,
            methodToUse,
            payload,
            loginMode.value ? loginTarget.value?.id : undefined,
          )
    applySession(started)
    sessionId.value = started.id
    if (!props.open) {
      sessionId.value = ''
      void cancelAuthSession(started.id)
      return
    }
    if (String(authPhase.value) === 'expired') return
    if (started.state === 'AUTHORIZED') {
      submittingAuth.value = false
      await finishAuthorized(started)
      return
    }
    if (started.state === 'FAILED') {
      authPhase.value = 'failed'
      authMessage.value = authFailedNote.value
      authError.value = sessionSafeReason('FAILED', started.safe_reason)
      if (methodToUse === 'SMS') {
        // 同步校验：退回表单，输入都还在，改正验证码就能直接重试。
        sessionId.value = ''
        step.value = 'form'
        error.value = sessionSafeReason('FAILED', started.safe_reason)
      }
      return
    }
    if (started.state === 'EXPIRED') {
      authPhase.value = 'expired'
      authMessage.value = sessionSafeReason('EXPIRED', started.safe_reason) || expiredNote.value
      authError.value = null
      return
    }
    if (started.state === 'CANCELED') {
      authPhase.value = 'canceled'
      authMessage.value = '本次登录已取消，可以重新发起。'
      return
    }
    authPhase.value = 'pending'
    authMessage.value = authPendingMessage()
    startCountdown()
    if (countdownSeconds.value === null) scheduleExpiry()
    // 会话创建完成后，等待用户扫码或输入设备码时允许取消。
    if (methodToUse === 'QR' || methodToUse === 'DEVICE_CODE') submittingAuth.value = false
    await pollSession(started.id, controller.signal)
  } catch (err) {
    if (controller?.signal.aborted) return
    if (isSessionUnsupported(err)) {
      authPhase.value = 'unsupported'
      authError.value = describeAuthSessionError(err)
      authMessage.value = '登录服务暂不可用。'
      return
    }
    authPhase.value = 'failed'
    authError.value = describeAuthSessionError(err)
    authMessage.value = '登录会话创建失败，请重试。'
  } finally {
    submittingAuth.value = false
  }
}

function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = window.setTimeout(() => {
      if (pollTimer === timer) pollTimer = null
      signal.removeEventListener('abort', onAbort)
      resolve()
    }, ms)
    pollTimer = timer
    function onAbort() {
      window.clearTimeout(timer)
      if (pollTimer === timer) pollTimer = null
      resolve()
    }
    signal.addEventListener('abort', onAbort, { once: true })
  })
}

async function pollSession(id: string, signal: AbortSignal) {
  const hardDeadline = Date.now() + 15 * 60_000
  let failures = 0
  while (!signal.aborted) {
    if (isSessionExpired(expiresAt.value) || Date.now() > hardDeadline) {
      authPhase.value = 'expired'
      authMessage.value = expiredNote.value
      authError.value = null
      clearCountdown()
      return
    }
    await wait(pollAfter.value, signal)
    if (signal.aborted) return
    try {
      const next = await getAuthSession(id, signal)
      applySession(next)
      failures = 0
      if (String(authPhase.value) === 'expired') return
      if (next.state !== 'PENDING') {
        clearExpiryTimer()
        clearCountdown()
        countdownSeconds.value = null
      }
      if (next.state === 'AUTHORIZED') {
        await finishAuthorized(next)
        return
      }
      if (next.state === 'EXPIRED') {
        authPhase.value = 'expired'
        authMessage.value = sessionSafeReason('EXPIRED', next.safe_reason) || expiredNote.value
        authError.value = null
        return
      }
      if (next.state === 'FAILED') {
        authPhase.value = 'failed'
        authMessage.value = next.safe_reason ? '' : authFailedNote.value
        authError.value = sessionSafeReason('FAILED', next.safe_reason)
        return
      }
      if (next.state === 'CANCELED') {
        authPhase.value = 'canceled'
        authMessage.value = '本次登录已取消，可以重新发起。'
        return
      }
      authPhase.value = 'pending'
      authMessage.value = authPendingMessage()
    } catch (err) {
      if (signal.aborted) return
      if (isSessionUnsupported(err)) {
        authPhase.value = 'unsupported'
        authError.value = describeAuthSessionError(err)
        return
      }
      failures += 1
      authError.value = describeAuthSessionError(err)
      if (failures >= 3) {
        authPhase.value = 'failed'
        authMessage.value = '连续多次无法读取登录会话状态，请重试。'
        return
      }
    }
  }
}

async function finishAuthorized(next: Pick<AuthSessionStart, 'account'>) {
  clearExpiryTimer()
  clearCountdown()
  countdownSeconds.value = null
  submittingAuth.value = false
  authPhase.value = 'active'
  authError.value = null
  const account = next.account ?? null
  authMessage.value = loginMode.value ? '账号已重新授权。' : '账号已添加。'
  // 新建流程中昵称由前端表单填写，后端会话只返回账号；授权后按需补一次改名。
  if (!loginMode.value && account && trimmed.value && account.label !== trimmed.value) {
    try {
      await patchAccount(account.id, { label: trimmed.value })
    } catch {
      /* 改名失败不影响已确认的登录 */
    }
  }
  await accounts.load(true)
  await accounts.loadStatuses(true)
  await platformsStore.load(true)
  ui.notify('success', account ? `登录成功：${account.label}` : '登录成功')
  emit('authorized', account?.id ?? loginTarget.value?.id ?? '')
  if (closeTimer) window.clearTimeout(closeTimer)
  closeTimer = window.setTimeout(() => emit('close'), 1500)
}

function restartSession() {
  if (submittingAuth.value) return
  const previous = sessionId.value
  if (previous) void cancelAuthSession(previous).catch(() => undefined)
  sessionId.value = ''
  session.value = null
  authUrl.value = ''
  userCode.value = ''
  verifyUrl.value = ''
  expiresAt.value = ''
  countdownSeconds.value = null
  authError.value = null
  error.value = null
  if (requiresCredential.value) {
    step.value = 'form'
    authPhase.value = 'idle'
    if (routerMode.value) void submitLogin()
    return
  }
  void startSession()
}

function addImportFile(payload: { name: string; text: string }) {
  importFileName.value = payload.name
  importText.value = payload.text
  importFileError.value = null
}

function onImportFileError(message: string) {
  importFileName.value = ''
  importText.value = '' 
  importFileError.value = message
}

function openAuthUrl() {
  const url = currentAuthUrl.value
  if (!url) {
    authError.value = '后端没有返回可用的 https 官方授权地址，请重试'
    return
  }
  window.open(url, '_blank', 'noopener,noreferrer')
}

async function copyAuthUrl() {
  const url = authUrlSafe.value
  if (!url) {
    authError.value = '后端没有返回可用的 https 官方授权地址，请重试'
    return
  }
  try {
    await navigator.clipboard.writeText(url)
    ui.notify('success', '官方授权链接已复制')
  } catch {
    authError.value = '复制失败，请手动打开官方授权页'
  }
}
</script>

<template>
  <Teleport to="body">
    <Transition name="drawer">
      <div v-if="open" class="drawer">
        <aside
          ref="panel"
          class="drawer__panel"
          role="dialog"
          aria-modal="true"
          :aria-label="title"
          tabindex="-1"
        >
          <header class="drawer__head">
            <div class="drawer__title-wrap">
              <h2 class="drawer__title">{{ title }}</h2>
              <p class="drawer__subtitle">
                {{ platform ? `${platform.display_name} · ${platform.region}` : '选择供应商后创建账号' }}
              </p>
            </div>
            <button
              class="btn btn--icon btn--ghost"
              type="button"
              aria-label="关闭抽屉"
              :disabled="submittingAuth"
              @click="requestClose"
            >
              <AppIcon name="x" :size="17" />
            </button>
          </header>

          <div class="drawer__body" :inert="closePrompt">
            <template v-if="step === 'form'">
              <div class="field">
                <label class="field-label" for="create-drawer-platform">供应商</label>
                <select
                  id="create-drawer-platform"
                  v-model="platformId"
                  class="select"
                  :disabled="fixed || creating || submittingAuth"
                >
                  <option value="" disabled>选择供应商</option>
                  <option
                    v-for="item in platforms"
                    :key="item.platform_id"
                    :value="item.platform_id"
                    :disabled="!canLoginPlatform(item)"
                  >
                    {{ item.display_name }}（{{ item.region }}）{{ canLoginPlatform(item) ? '' : ' · 尚未接入' }}
                  </option>
                </select>
              </div>

              <div v-if="!platform" class="provider-picker">
                <span class="field-label">可添加的平台</span>
                <button v-for="item in platforms.filter(canLoginPlatform)" :key="item.platform_id"
                  type="button" class="picker-option" @click="platformId = item.platform_id">
                  <span class="picker-avatar" aria-hidden="true">{{ item.display_name.slice(0, 1) }}</span>
                  <span>{{ item.display_name }} <small>{{ item.region }}</small>
                    <span class="picker-methods">{{ visibleMethods(item).map(m => m === 'IMPORT' ? importName(item.platform_id) : LOGIN_METHOD_META[m].short).join(' · ') }}</span>
                  </span>
                  <AppIcon name="chevron-right" :size="16" />
                </button>
                <p v-if="!platforms.some(canLoginPlatform)" class="small muted">暂无可添加的供应商</p>
              </div>
              <div v-else class="field">
                <label class="field-label" for="create-drawer-label">账号昵称 <span class="small muted">选填</span></label>
                <input
                  id="create-drawer-label"
                  v-model="label"
                  class="input"
                  type="text"
                  name="account-nickname"
                  maxlength="40"
                  autocomplete="off"
                  :readonly="!labelEditable"
                  :disabled="creating || submittingAuth"
                  @focus="labelEditable = true"
                />
                <span class="field-hint">
                  {{ trimmed.length }} / 40 <template v-if="!trimmed && !requiresCredential && !loginMode"> · 稍后登录需填写昵称</template>
                </span>
              </div>

              <fieldset v-if="platform" class="auth-method">
                <legend class="field-label">登录方式</legend>
                <template v-if="platformId === 'trae_cn' && effectiveMethod === 'IMPORT'">
                  <label v-for="(label, mode) in traeModes" :key="mode"
                    class="auth-method__option" :class="{ 'is-selected': traeMode === mode }">
                    <input v-model="traeMode" type="radio" name="trae-login-mode" :value="mode" :disabled="submittingAuth" />
                    <span><strong>{{ label }}</strong></span>
                  </label>
                </template>
                <template v-else-if="platformId === 'zhima_cn' && effectiveMethod === 'SMS'">
                  <label v-for="(title, mode) in { sms: '短信验证码', password: '账号密码' }" :key="mode"
                    class="auth-method__option" :class="{ 'is-selected': zhimaMode === mode }">
                    <input v-model="zhimaMode" type="radio" name="zhima-method" :value="mode" :disabled="submittingAuth || smsSending || tokenSubmitting" />
                    <span><strong>{{ title }}</strong></span>
                  </label>
                </template>
                <template v-else-if="platform && methodOptions.length > 0">
                  <label
                    v-for="item in methodOptions"
                    :key="item"
                    class="auth-method__option"
                    :class="{ 'is-selected': effectiveMethod === item }"
                  >
                    <input v-model="method" type="radio" name="login-method" :value="item" :disabled="submittingAuth" />
                    <span>
                      <strong>{{ item === 'IMPORT' ? importName(platformId) : LOGIN_METHOD_META[item].label }}</strong>

                    </span>
                  </label>
                </template>
                <p v-else class="small muted">
                  当前平台暂无可用登录方式。
                </p>
                <p v-if="platformId === 'workbuddy_intl'" class="small muted method-hint">扫码或打开 workbuddy.ai，用国际站账号授权。绑定后可签到和查询余额。</p>
                <p v-else-if="routerMode" class="small muted method-hint">前往 OpenRouter 授权创建密钥。这里只查询密钥限额，未设限额时不显示数字。</p>
                <p v-else-if="methodMeta && !passwordMode && !apiKeyMode && platformId !== 'trae_cn'" class="small muted method-hint">{{ methodMeta.hint }}</p>
              </fieldset>

              <PatInput
                v-if="platform && effectiveMethod === 'PAT'"
                v-model="patToken"
                :disabled="submittingAuth"
              />

              <template v-if="platform && effectiveMethod === 'IMPORT'">
                <div v-if="platformId === 'trae_cn'" class="trae-guide">
                  <template v-if="traeMode === 'web'">
                    <a class="btn btn--sm" href="https://www.trae.cn/agent" target="_blank" rel="noopener noreferrer">打开 TRAE 网页版 ↗</a>
                    <p>{{ importFieldHint }}</p>
                    <div class="trae-snippet">
                      <div class="trae-snippet__head">
                        <span class="trae-snippet__title">在浏览器控制台（Console）中运行</span>
                        <CopyButton :text="TRAE_WEB_TOKEN_SNIPPET" label="复制代码" small />
                      </div>
                      <pre class="trae-snippet__body"><code>{{ TRAE_WEB_TOKEN_SNIPPET }}</code></pre>
                      <p class="trae-snippet__tip">先在上面打开 TRAE 网页版并完成登录，按 F12 打开开发者工具切到「控制台」（Console），复制这串代码粘贴进去回车运行；把跑出来的结果整段复制到下方输入框即可。</p>
                    </div>
                    <label class="field">
                      <span class="field-label">{{ importFieldLabel }}</span>
                      <textarea class="input trae-token-input" rows="3" name="trae-token" autocomplete="off"
                        autocapitalize="off" spellcheck="false" v-model="importText" :disabled="submittingAuth"
                      ></textarea>
                    </label>
                  </template>
                  <template v-else>
                    <ImportInput file-only v-model="importText" :file-name="importFileName"
                      :disabled="submittingAuth" label="TRAE 国内版客户端登录文件"
                      hint="先登录桌面客户端，再从登录的电脑上选择 storage.json。"
                      @file="addImportFile" @error="onImportFileError" />
                    <div class="trae-paths">
                      <strong>Windows</strong><code>%APPDATA%\Trae CN\User\globalStorage\storage.json</code>
                      <strong>macOS</strong><code>~/Library/Application Support/Trae CN/User/globalStorage/storage.json</code>
                      <strong>Linux</strong><code>~/.config/Trae CN/User/globalStorage/storage.json</code>
                    </div>
                  </template>
                  <p class="small">绑定时会将登录资料提交给此 Hub，请仅在可信服务器上操作。</p>
                </div>
                <label v-else-if="apiKeyMode" class="field">
                  <span class="field-label">{{ platformId === 'sensenova' ? 'API Key 或 AK:SK' : 'API Key' }}</span>
                  <input class="input" type="password" autocomplete="off" v-model="importText" :disabled="submittingAuth" placeholder="输入供应商密钥" />
                </label>
                <ImportInput v-else-if="!routerMode"
                  :key="platformId"
                  v-model="importText"
                  :file-name="importFileName"
                  :disabled="submittingAuth"
                  :label="importFieldLabel"
                  :placeholder="importFieldPlaceholder"
                  :hint="importFieldHint"
                  @file="addImportFile"
                  @error="onImportFileError"
                />
                <p v-if="importFileError" class="alert alert--danger" role="alert">
                  <AppIcon name="alert-circle" :size="16" />
                  <span>{{ importFileError }}</span>
                </p>
              </template>

              <div
                v-if="patGuide && (effectiveMethod === 'PAT' || effectiveMethod === 'IMPORT')"
                class="pat-guide"
              >
                <p class="pat-guide__title">
                  <AppIcon name="info" :size="14" />
                  <span>令牌这样拿</span>
                </p>
                <ol class="pat-guide__steps">
                  <li v-for="(step, index) in patGuide.steps" :key="index">{{ step }}</li>
                </ol>
                <a
                  v-if="patGuideLink"
                  class="btn btn--ghost btn--sm pat-guide__link"
                  :href="patGuideLink"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <AppIcon name="external" :size="14" />
                  {{ patGuide.openLabel || '打开官方令牌页面' }}
                </a>
              </div>



              <ZhimaPassword v-if="passwordMode && props.open" :account-id="loginTarget?.id" @success="passwordSuccess" />
              <SmsCodeInput
                v-else-if="platform && effectiveMethod === 'SMS'"
                v-model:phone="smsPhone"
                v-model:code="smsCode"
                :disabled="submittingAuth"
                :sending="smsSending"
                :sent="smsSent"
                :sent-to="smsSentTo"
                :cooldown="smsCooldown"
                @send="sendSmsCodeNow"
              />

              <div
                v-if="platform && effectiveMethod === 'SMS' && platformId === 'zhima_cn' && !passwordMode"
                class="field"
              >
                <button
                  type="button"
                  class="btn btn--ghost btn--sm"
                  :disabled="submittingAuth"
                  @click="toggleTokenLogin"
                >
                  <AppIcon :name="tokenLoginOpen ? 'chevron-up' : 'chevron-down'" :size="14" />
                  {{ tokenLoginOpen ? '收起浏览器 Token 登录' : '验证码收不到？改用浏览器 Token 登录' }}
                </button>
                <template v-if="tokenLoginOpen">
                  <label class="field-label" for="zhima-browser-token">浏览器 access token</label>
                  <textarea
                    id="zhima-browser-token"
                    v-model="zhimaToken"
                    class="input"
                    rows="4"
                    autocomplete="off"
                    spellcheck="false"
                    placeholder="粘贴 Authorization: Bearer 后面的那串内容"
                  ></textarea>
                  <label class="field-label" for="zhima-browser-refresh">refresh token（可选）</label>
                  <input
                    id="zhima-browser-refresh"
                    v-model="zhimaRefreshToken"
                    class="input"
                    type="text"
                    autocomplete="off"
                    spellcheck="false"
                    placeholder="可留空；没有它过期后需要重新复制"
                  />
                  <button
                    type="button"
                    class="btn btn--sm"
                    :disabled="tokenSubmitting || !zhimaToken.trim()"
                    @click="submitZhimaToken"
                  >
                    {{ tokenSubmitting ? '正在向上游校验…' : '校验并创建账号' }}
                  </button>
                  <span class="field-hint">
                    浏览器登录芝麻网页版后按 F12 →「网络」，随便发一条消息，点开任意请求，
                    复制请求头 Authorization: Bearer 后面的内容粘贴到上面。填了 refresh
                    token 过期后可自动续期；没有则到期后需要重新复制。token 只提交给本站后端加密保存。
                  </span>
                </template>
              </div>



              <p v-if="!loginMode && platform && canLoginPlatform(platform)" class="small muted drawer__note">
                新账号默认停用，不会自动签到或查询余额。
              </p>

              <p v-if="error" class="alert alert--danger" role="alert">
                <AppIcon name="alert-circle" :size="16" />
                <span>{{ error }}</span>
              </p>
            </template>

            <template v-else>
              <div class="auth-status" :class="`auth-status--${authTone}`">
                <div class="auth-status__head">
                  <span class="badge" :class="`badge--${authTone}`">
                    <AppIcon :name="authIcon" :size="13" />
                    {{ authLabel }}
                  </span>
                  <span v-if="countdownLabelText && authPhase === 'pending'" class="badge badge--muted">
                    {{ countdownLabelText }}
                  </span>
                  <span class="small muted">{{ effectiveLabel }}</span>
                </div>
                <p v-if="authMessage && !(effectiveMethod === 'DEVICE_CODE' && authPhase === 'pending' && userCode)" class="auth-status__message">{{ authMessage }}</p>
                <p v-if="authError" class="auth-status__error" role="alert">{{ authError }}</p>
              </div>

              <div class="drawer__summary">
                <div>
                  <span class="drawer__summary-label">供应商</span>
                  <span>{{ platform?.display_name ?? '—' }}</span>
                </div>
                <div>
                  <span class="drawer__summary-label">登录方式</span>
                  <span>{{ platformId === 'trae_cn' ? traeModes[traeMode] : effectiveMethod === 'IMPORT' ? importName(platformId) : methodMeta?.label ?? '—' }}</span>
                </div>
                <div>
                  <span class="drawer__summary-label">账号状态</span>
                  <span>{{ loginMode ? '已存在账号，重新登录' : authPhase === 'active' ? '已登录，默认停用' : '等待确认' }}</span>
                </div>
              </div>

              <div
                v-if="effectiveMethod === 'QR' && authUrlSafe && authPhase === 'pending'"
                class="auth-link"
              >
                <div class="auth-link__qr">
                  <img v-if="qrDataUrl" :src="qrDataUrl" alt="官方登录二维码" width="188" height="188" />
                  <div v-else-if="qrState === 'loading'" class="auth-link__qr-placeholder small muted">正在生成二维码…</div>
                  <div v-else class="auth-link__qr-placeholder small muted">
                    二维码生成失败，请复制链接在浏览器打开。
                  </div>
                  <p class="small muted">手机扫码，或在浏览器打开下方链接</p>
                </div>

                <p class="field-label">官方授权地址</p>
                <code class="auth-link__url">{{ authUrlSafe }}</code>
                <div class="auth-link__actions">
                  <a class="btn btn--primary" :href="authUrlSafe" target="_blank" rel="noopener noreferrer">
                    <AppIcon name="external" :size="15" />
                    在浏览器打开
                  </a>
                  <button class="btn btn--sm" type="button" @click="copyAuthUrl">复制链接</button>
                </div>
                <p class="auth-link__host small muted">官方域名：{{ authHost }}</p>
                <p class="small muted">
                  页面提示无法访问 127.0.0.1 是正常的：请按官方页面完成登录，然后回到本页等待自动确认。
                </p>
              </div>

              <DeviceCodeBox
                v-if="effectiveMethod === 'DEVICE_CODE' && userCode && (authPhase === 'pending' || authPhase === 'expired' || authPhase === 'failed')"
                :user-code="userCode"
                :auth-url="deviceCodeUrlSafe"
                :platform-name="platform?.display_name ?? null"
                :expires-label="authPhase === 'pending' ? countdownLabelText : authLabel"
                :show-refresh="authPhase !== 'pending'"
                :can-cancel="authPhase === 'pending'"
                :busy="submittingAuth || canceling"
                @refresh="restartSession"
                @cancel="cancelPending"
              />

              <p
                v-if="effectiveMethod === 'DEVICE_CODE' && authPhase === 'starting'"
                class="small muted drawer__note"
              >
                正在向官方申请验证码…
              </p>

              <p
                v-if="requiresCredential && (authPhase === 'starting' || authPhase === 'pending')"
                class="small muted drawer__note"
              >
                凭据已提交给后端校验；前端不解析、不保存令牌原文，页面不会显示凭据内容。
              </p>

              <p v-if="authPhase === 'active'" class="small muted drawer__note">
                <template v-if="!loginMode">新账号默认停用，自动签到需单独开启。</template>
                <template v-if="balanceSupported">可在账号页手动查询余额。</template>
                <template v-else>当前平台不支持余额查询。</template>
              </p>
              <p v-else-if="authPhase === 'expired'" class="small muted drawer__note">
                <template v-if="effectiveMethod === 'DEVICE_CODE'">验证码已过期，点「重新获取验证码」会向官方申请新的验证码。</template>
                <template v-else>登录会话已过期，请重新发起。</template>
              </p>
              <p v-else-if="authPhase === 'unsupported'" class="small muted drawer__note">
                登录服务未就绪：后端尚未提供登录会话接口（404/405）。不会读取本机 CLI 登录态，也不会伪造登录成功；请升级后端后再试。
              </p>
              <p v-else-if="authPhase === 'failed'" class="small muted drawer__note">
                登录失败时不会覆盖原凭据；可以重新发起，账号本身不受影响。
              </p>


            </template>
          </div>

          <footer v-if="closePrompt" class="drawer__foot">
              <div class="drawer__prompt" role="dialog" aria-label="登录尚未完成">
                <p class="drawer__prompt-title">登录尚未完成</p>
                <p class="small muted">
                  {{ loginMode ? '只会取消本次登录会话，不会影响已有账号。' : '取消后需重新发起授权。' }}
                </p>
                <div class="drawer__prompt-actions">
                  <button class="btn btn--sm" type="button" :disabled="canceling" @click="keepWaiting">
                    继续等待
                  </button>
                  <button class="btn btn--sm btn--danger" type="button" :disabled="canceling" @click="cancelAndClose">
                    {{ canceling ? '取消中…' : '取消登录' }}
                  </button>
                </div>
                <p v-if="authError" class="small text--danger">{{ authError }}</p>
              </div>
          </footer>
          <footer v-else-if="(platform && !passwordMode) || step !== 'form'" class="drawer__foot">
            <template v-if="step === 'form'">

              <div class="drawer__foot-actions">
                <button
                  v-if="!requiresCredential && !loginMode && platform"
                  class="btn"
                  type="button"
                  :disabled="!canCreateLater || creating || submittingAuth"
                  @click="create(false)"
                >
                  {{ creating ? '创建中…' : '稍后登录' }}
                </button>
                <button
                  class="btn btn--primary"
                  type="button"
                  :disabled="!canSubmit"
                  @click="submitLogin"
                >
                  {{ submittingAuth ? '处理中…' : waiting ? '等待官网授权…' : routerMode ? '前往 OpenRouter 授权' : apiKeyMode ? '验证密钥' : platformId === 'trae_cn' ? '验证并绑定' : loginMethodSubmitLabel(effectiveMethod) }}
                </button>
              </div>
            </template>
            <template v-else>

              <div class="drawer__foot-actions">
                <button class="btn" type="button" :disabled="canceling || submittingAuth" @click="requestClose">
                  {{ authPhase === 'active' || (authPhase === 'unsupported' && !sessionId) ? '关闭' : '取消登录' }}
                </button>
                <button
                  v-if="authPhase === 'active'"
                  class="btn btn--primary"
                  type="button"
                  @click="emit('close')"
                >
                  完成
                </button>
                <button
                  v-else-if="authPhase === 'pending'"
                  class="btn btn--primary"
                  type="button"
                  :disabled="!currentAuthUrl"
                  @click="openAuthUrl"
                >
                  {{ openAuthLabel }}
                </button>
                <button
                  v-else-if="authPhase === 'starting'"
                  class="btn btn--primary"
                  type="button"
                  disabled
                >
                  创建会话中…
                </button>
                <button
                  v-else
                  class="btn btn--primary"
                  type="button"
                  :disabled="!platform || authPhase === 'unsupported' || submittingAuth"
                  @click="restartSession"
                >
                  {{ authPhase === 'unsupported' ? '登录服务未就绪' : routerMode ? '重新授权' : requiresCredential ? '修改凭据' : loginMethodRestartLabel(effectiveMethod) }}
                </button>
              </div>
            </template>
          </footer>
        </aside>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.trae-guide { padding: 12px; border: 1px solid var(--border); border-radius: 12px; font-size: 13px; line-height: 1.6; }
.trae-guide p { margin: 7px 0; color: var(--muted); }
.trae-paths { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 8px 12px; margin-top: 10px; }
.trae-paths strong { font-size: 12px; }
.trae-guide code { overflow-wrap: anywhere; font-size: 12px; }
.trae-snippet { margin: 10px 0; border: 1px solid var(--border); border-radius: var(--radius-md); overflow: hidden; background: var(--surface-raised); }
.trae-snippet__head { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 12px; border-bottom: 1px solid var(--border); }
.trae-snippet__title { font-size: 12px; color: var(--text-secondary); }
.trae-snippet__body { margin: 0; padding: 12px; font-family: var(--font-mono); font-size: 12px; line-height: 1.6; white-space: pre-wrap; word-break: break-all; color: var(--text); }
.trae-snippet__tip { margin: 0; padding: 0 12px 10px; font-size: 12px; color: var(--muted); }
.trae-guide .trae-snippet__tip { margin: 0; }
.trae-token-input {
  display: block;
  width: 100%;
  height: auto;
  min-height: 76px;
  padding: 8px 12px;
  resize: vertical;
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 18px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.drawer {
  position: fixed;
  inset: 0;
  z-index: 75;
  display: flex;
  justify-content: flex-end;
  background: var(--overlay);
}

.drawer__panel {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  width: 520px;
  max-width: calc(100vw - 32px);
  height: 100dvh;
  background: var(--surface);
  border-left: 1px solid var(--border);
  box-shadow: var(--shadow-float);
  outline: none;
}

.drawer__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 16px 20px;
  border-bottom: 1px solid var(--border);
}

.drawer__title {
  font-size: 16px;
  line-height: 24px;
  font-weight: 600;
}

.drawer__subtitle {
  margin-top: 1px;
  color: var(--muted);
  font-size: 11px;
  line-height: 17px;
}

.drawer__body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 18px 20px 24px;
  overflow-y: auto;
  overscroll-behavior: contain;
}

.drawer__summary {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border: 1px dashed var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
  font-size: 12px;
  line-height: 18px;
}

.drawer__summary > div {
  display: flex;
  gap: 10px;
}

.drawer__summary-label {
  flex: none;
  width: 62px;
  color: var(--muted);
}

.drawer__note {
  padding: 9px 11px;
  border-radius: var(--radius-sm);
  background: var(--surface-subtle);
  line-height: 19px;
}

/* PAT 令牌向导：步骤 + 官方跳转，别让人自己猜路径 */
.pat-guide {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-subtle);
}

.pat-guide__title {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  font-size: 12px;
  font-weight: 600;
}

.pat-guide__steps {
  margin: 0;
  padding-left: 18px;
  color: var(--muted);
  font-size: 12px;
  line-height: 19px;
}

.pat-guide__link {
  align-self: flex-start;
}

.drawer__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 13px 20px calc(13px + env(safe-area-inset-bottom));
  border-top: 1px solid var(--border);
  background: var(--surface);
  flex-wrap: wrap;
}

.drawer__foot-hint {
  color: var(--muted);
  font-size: 11px;
}

.drawer__foot-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}

.auth-method {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  border: 0;
}

.auth-method__option {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 11px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
  cursor: pointer;
}

.auth-method__option.is-selected {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.auth-method__option > span {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  font-size: 13px;
}

.auth-method__option input {
  margin-top: 3px;
  accent-color: var(--action);
}

.auth-status {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 13px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-raised);
}

.auth-status--success {
  border-color: color-mix(in srgb, var(--success) 45%, var(--border));
}

.auth-status--danger {
  border-color: color-mix(in srgb, var(--danger) 45%, var(--border));
}

.auth-status__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.auth-status__message {
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 19px;
}

.auth-status__error {
  color: var(--danger);
  font-size: 12px;
  line-height: 19px;
  overflow-wrap: anywhere;
}

.auth-link {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 13px;
  border: 1px solid color-mix(in srgb, var(--action) 40%, var(--border));
  border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--action) 7%, var(--surface-raised));
}

.auth-link__qr {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  text-align: center;
}

.auth-link__qr img {
  display: block;
  width: 188px;
  height: 188px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: #fff;
}

.auth-link__qr-placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 188px;
  min-height: 188px;
  padding: 12px;
  border: 1px dashed var(--border);
  border-radius: 10px;
  background: var(--surface);
}

.auth-link__url {
  display: block;
  max-height: 76px;
  padding: 8px 10px;
  overflow: auto;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface);
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 11px;
  line-height: 17px;
  overflow-wrap: anywhere;
  word-break: break-all;
}

.auth-link__actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.auth-link__host {
  overflow-wrap: anywhere;
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
}

.drawer__prompt {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 12px;
  border: 1px solid var(--warning);
  border-radius: var(--radius-sm);
  background: var(--warning-soft);
}

.drawer__prompt-title {
  font-size: 13px;
  font-weight: 600;
}

.drawer__prompt-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.drawer-enter-active,
.drawer-leave-active {
  transition: opacity 160ms ease;
}

.drawer-enter-active .drawer__panel,
.drawer-leave-active .drawer__panel {
  transition: transform 180ms ease;
}

.drawer-enter-from,
.drawer-leave-to {
  opacity: 0;
}

.drawer-enter-from .drawer__panel,
.drawer-leave-to .drawer__panel {
  transform: translateX(24px);
}

.text--danger {
  color: var(--danger);
}

code {
  padding: 1px 4px;
  border-radius: 4px;
  background: var(--surface-raised);
  font-size: 11px;
}

@media (max-width: 767px) {
  .drawer__panel {
    width: 100%;
    max-width: 100%;
    border-left: 0;
  }

  .drawer__body {
    overflow-x: hidden;
  }

  .drawer__head,
  .drawer__body,
  .drawer__foot {
    padding-left: 16px;
    padding-right: 16px;
  }

  .drawer__foot {
    align-items: stretch;
  }

  .drawer__foot-actions {
    width: 100%;
  }

  .drawer__foot-actions .btn {
    flex: 1 1 auto;
    min-height: 42px;
  }
}

.drawer { backdrop-filter: blur(5px); }
.drawer__title { font-size: 19px; }
.drawer__body > * { flex-shrink: 0; min-width: 0; }
.drawer__body .field { gap: 7px; }
.drawer__body :is(.input,.select) { min-height: 40px; border-radius: 11px; }
.drawer__summary { background: var(--wash); border: none; border-radius: 14px; padding: 14px; }
.drawer__foot { justify-content: flex-end; padding-bottom: max(16px, env(safe-area-inset-bottom)); }
.drawer__prompt { width: 100%; border-radius: 14px; }
.drawer__prompt-actions { justify-content: flex-end; }
.auth-method { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); min-width: 0; }
.auth-method legend { margin-bottom: 9px; }
.auth-method__option { min-width: 0; align-items: center; background: var(--pane); border-radius: 12px; padding: 12px 10px; }
.auth-method__option input { margin: 0; flex: none; }
.auth-method__option:only-of-type, .auth-method p { grid-column: 1/-1; }
.method-hint { line-height: 1.6; }
@media (min-width: 768px) {
  .drawer { padding: 12px; }
  .drawer__panel { height: 100%; border-radius: 22px; overflow: hidden; }
  .drawer__head,.drawer__body,.drawer__foot { padding-inline: 24px; }
}
.provider-picker { display: grid; gap: 9px; }
.picker-option {
  display: grid; grid-template-columns: 36px minmax(0,1fr) 16px; gap: 12px;
  align-items: center; text-align: left; padding: 13px;
  border: 1px solid var(--edge); border-radius: 15px;
  background: var(--pane); color: var(--foreground); font-weight: 600;
  overflow-wrap: anywhere; cursor: pointer;
}
.picker-option:hover, .picker-option:focus-visible { border-color: var(--primary); }
.picker-avatar { display: grid; place-items: center; height: 36px; background: var(--accent-soft); color: var(--primary); border-radius: 12px; }
.picker-option small, .picker-methods { color: var(--muted); font-weight: 400; }
.picker-methods { display: block; font-size: 12px; margin-top: 4px; line-height: 1.5; }
</style>
