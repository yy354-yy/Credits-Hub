import type {
  AuthStatus,
  AuthorizationMode,
  Capability,
  Completeness,
  Eligibility,
  IncidentKind,
  Job,
  JobSource,
  JobState,
  Operation,
} from '@/api/types'
import { formatDateTime } from './format'

/** 状态永远“图标 + 文字 + 颜色”三重表达，不单靠颜色。 */
export type Tone = 'success' | 'warning' | 'danger' | 'info' | 'muted' | 'accent'

export interface StatusMeta {
  label: string
  tone: Tone
  icon: string
  hint?: string
}

export const JOB_STATE_ORDER: JobState[] = [
  'QUEUED',
  'RUNNING',
  'RECONCILE',
  'RETRY_WAIT',
  'WAIT_WINDOW',
  'SUCCESS',
  'ALREADY',
  'NEEDS_HUMAN',
  'AUTH_REQUIRED',
  'DRIFT',
  'FAILED',
  'INELIGIBLE',
  'INACTIVE',
  'EXPIRED',
  'CANCELLED',
]

/**
 * M11 文案：全部说人话，不再把枚举名、trace_id、safe_code 甩给普通操作者。
 * 状态本身仍按契约枚举判定，文案只是展示层。
 */
export const JOB_STATE_META: Record<JobState, StatusMeta> = {
  SUCCESS: { label: '已签到', tone: 'success', icon: 'check' },
  ALREADY: { label: '今天已签', tone: 'success', icon: 'check' },
  INELIGIBLE: { label: '无资格', tone: 'warning', icon: 'minus', hint: '这个账号当前不满足活动资格' },
  INACTIVE: { label: '活动未开放', tone: 'warning', icon: 'pause', hint: '活动还没开始或已经结束' },
  AUTH_REQUIRED: { label: '登录已过期', tone: 'danger', icon: 'key', hint: '重新登录后再试，不会重复提交' },
  WAIT_WINDOW: { label: '还没到时间', tone: 'info', icon: 'clock', hint: '到了账号的签到时间才会执行' },
  NEEDS_HUMAN: { label: '需要你处理', tone: 'danger', icon: 'user', hint: '需要你到官方界面确认一下' },
  RECONCILE: { label: '核对中', tone: 'warning', icon: 'search', hint: '先核对结果，确认前不会重复签到' },
  RETRY_WAIT: { label: '稍后重试', tone: 'warning', icon: 'refresh', hint: '过一会儿自动重试，不会盲目重发' },
  DRIFT: { label: '结果对不上', tone: 'danger', icon: 'alert-triangle', hint: '平台返回的字段变了，需要维护者更新' },
  FAILED: { label: '失败', tone: 'danger', icon: 'x', hint: '这次没有成功，可以稍后再试' },
  EXPIRED: { label: '已过期', tone: 'muted', icon: 'clock' },
  CANCELLED: { label: '已取消', tone: 'muted', icon: 'x' },
  QUEUED: { label: '排队中', tone: 'info', icon: 'clock' },
  RUNNING: { label: '进行中', tone: 'accent', icon: 'spinner' },
}

export const TERMINAL_STATES: readonly JobState[] = [
  'SUCCESS',
  'ALREADY',
  'INELIGIBLE',
  'INACTIVE',
  'AUTH_REQUIRED',
  'EXPIRED',
  'CANCELLED',
  'DRIFT',
  'FAILED',
  'NEEDS_HUMAN',
]

export const ACTIVE_STATES: readonly JobState[] = [
  'QUEUED',
  'RUNNING',
  'RECONCILE',
  'RETRY_WAIT',
  'WAIT_WINDOW',
]

/** “需要关注”的运行结果：记录页默认只看这些，也可切换全部。 */
export const ATTENTION_STATES: readonly JobState[] = [
  'NEEDS_HUMAN',
  'DRIFT',
  'AUTH_REQUIRED',
  'FAILED',
  'RECONCILE',
]

export function isAttentionState(state: string | null | undefined): boolean {
  return !!state && (ATTENTION_STATES as readonly string[]).includes(state)
}

export function jobStateMeta(state: string | null | undefined): StatusMeta {
  if (state && Object.prototype.hasOwnProperty.call(JOB_STATE_META, state)) {
    return JOB_STATE_META[state as JobState]
  }
  return { label: state || '未知状态', tone: 'muted', icon: 'help' }
}

export function isTerminalState(state: string | null | undefined): boolean {
  return !!state && (TERMINAL_STATES as readonly string[]).includes(state)
}

export function isActiveState(state: string | null | undefined): boolean {
  return !!state && (ACTIVE_STATES as readonly string[]).includes(state)
}

/**
 * 界面轮询可以停下的状态：终态，加上「这一轮已经给出结论、近期不会自己再变」的等待态。
 * WAIT_WINDOW（还没到时间）与 RETRY_WAIT（稍后重试）不会在几十秒内变化，
 * 继续转圈只会让人以为卡住了；页面自己的定时刷新仍会在状态变化后更新。
 */
export const SETTLED_STATES: readonly JobState[] = [...TERMINAL_STATES, 'WAIT_WINDOW', 'RETRY_WAIT']

export function isSettledState(state: string | null | undefined): boolean {
  return !!state && (SETTLED_STATES as readonly string[]).includes(state)
}

/** 账号行“今日状态”：没有任务时显示“今天还没签”，不做假成功。 */
export function todayStatusMeta(state: string | null | undefined): StatusMeta {
  if (!state) return { label: '今天还没签', tone: 'muted', icon: 'minus' }
  return jobStateMeta(state)
}

export const AUTH_STATUS_META: Record<AuthStatus, StatusMeta> = {
  UNCONFIGURED: { label: '未登录', tone: 'muted', icon: 'help' },
  VALID: { label: '已登录', tone: 'success', icon: 'shield' },
  EXPIRED: { label: '登录已过期', tone: 'danger', icon: 'clock' },
  REVOKED: { label: '未授权', tone: 'danger', icon: 'x' },
  REVIEW: { label: '待校验', tone: 'warning', icon: 'refresh' },
}

export function authStatusMeta(status: string | null | undefined): StatusMeta {
  if (status && Object.prototype.hasOwnProperty.call(AUTH_STATUS_META, status)) {
    return AUTH_STATUS_META[status as AuthStatus]
  }
  return { label: status || '未知', tone: 'muted', icon: 'help' }
}

export const ELIGIBILITY_META: Record<Eligibility, StatusMeta> = {
  UNKNOWN: { label: '资格未知', tone: 'muted', icon: 'help' },
  ELIGIBLE: { label: '有资格', tone: 'success', icon: 'check' },
  INELIGIBLE: { label: '无资格', tone: 'warning', icon: 'minus' },
  INACTIVE: { label: '活动未开放', tone: 'muted', icon: 'pause' },
}

export function eligibilityMeta(value: string | null | undefined): StatusMeta {
  if (value && Object.prototype.hasOwnProperty.call(ELIGIBILITY_META, value)) {
    return ELIGIBILITY_META[value as Eligibility]
  }
  return { label: '资格未知', tone: 'muted', icon: 'help' }
}

export const COMPLETENESS_META: Record<Completeness, StatusMeta> = {
  EXACT: { label: '完整', tone: 'success', icon: 'check' },
  PARTIAL: { label: '部分', tone: 'warning', icon: 'alert-circle' },
  UNKNOWN: { label: '未知', tone: 'muted', icon: 'help' },
}

export function completenessMeta(value: string | null | undefined): StatusMeta {
  if (value && Object.prototype.hasOwnProperty.call(COMPLETENESS_META, value)) {
    return COMPLETENESS_META[value as Completeness]
  }
  return COMPLETENESS_META.UNKNOWN
}

export const OPERATION_LABEL: Record<Operation, string> = {
  CHECKIN: '签到',
  BALANCE: '查余额',
  VALIDATE: '校验登录',
}

export function operationLabel(value: string | null | undefined): string {
  if (value && Object.prototype.hasOwnProperty.call(OPERATION_LABEL, value)) {
    return OPERATION_LABEL[value as Operation]
  }
  return value || '—'
}

export const SOURCE_LABEL: Record<JobSource, string> = {
  SCHEDULE: '自动',
  MANUAL: '手动',
  RECOVERY: '恢复',
}

export function sourceLabel(value: string | null | undefined): string {
  if (value && Object.prototype.hasOwnProperty.call(SOURCE_LABEL, value)) {
    return SOURCE_LABEL[value as JobSource]
  }
  return value || '—'
}

export const CAPABILITY_LABEL: Record<Capability, string> = {
  BALANCE_READ: '余额查询',
  CHECKIN_STATUS: '签到状态',
  CHECKIN_CLAIM: '签到领取',
  VALIDATE: '登录校验',
  MANUAL_ONLY: '仅人工',
}

export function capabilityLabel(value: string): string {
  return Object.prototype.hasOwnProperty.call(CAPABILITY_LABEL, value)
    ? CAPABILITY_LABEL[value as Capability]
    : value
}

export const AUTHORIZATION_MODE_LABEL: Record<AuthorizationMode, string> = {
  SESSION_JSON: '浏览器会话',
  CLI_AUTH: 'CLI 登录态',
}

/** 未知 mode 一律不渲染（契约外字段不进界面）。 */
export function authorizationModeLabel(value: string | null | undefined): string | null {
  if (!value) return null
  return Object.prototype.hasOwnProperty.call(AUTHORIZATION_MODE_LABEL, value)
    ? AUTHORIZATION_MODE_LABEL[value as AuthorizationMode]
    : null
}

/** 账号行展示的“凭据来源”：CLI 登录态 / 浏览器会话；旧通道不再展示。 */
export function authorizationModeDisplay(value: string | null | undefined): string | null {
  return authorizationModeLabel(value)
}

export interface ExpiryHint {
  tone: 'muted' | 'warning' | 'danger'
  text: string
}

const EXPIRY_WARNING_MS = 72 * 3_600_000

/**
 * expires_at 的展示文案：过期/临近过期/有效期中。只用于已授权通道。
 * 当后端确认凭据健康且会自动续期时，展示自动续期状态而不是持续催促人工登录；
 * 真正过期或自动续期失败（调用方传入 autoRefresh=false）时仍保留过期/异常提示。
 */
export function authorizationExpiry(
  expiresAt: string | null | undefined,
  now: number = Date.now(),
  autoRefresh = false,
): ExpiryHint | null {
  if (!expiresAt) {
    return autoRefresh ? { tone: 'muted', text: '登录态自动续期' } : null
  }
  const time = new Date(expiresAt).getTime()
  if (Number.isNaN(time)) return null
  const at = formatDateTime(expiresAt)
  const diff = time - now
  if (diff <= 0) {
    return { tone: 'danger', text: `登录态已过期（${at}），请重新登录` }
  }
  if (autoRefresh) {
    return { tone: 'muted', text: `登录态自动续期（当前有效期至 ${at}）` }
  }
  if (diff <= EXPIRY_WARNING_MS) {
    const hours = Math.max(1, Math.ceil(diff / 3_600_000))
    return { tone: 'warning', text: `登录态将在约 ${hours} 小时后过期（${at}）` }
  }
  return { tone: 'muted', text: `登录态有效期至 ${at}` }
}

/**
 * CLI 登录错误的专用解释：404 表示后端还没上该端点，必须如实说明，
 * 不能套用“对象不存在”之类的通用文案。
 */
export function describeCliAuthError(error: unknown): string {
  if (!error) return '登录失败，请重试'
  const err = error as ErrorLike
  if (err.status === 404) {
    return '当前后端尚未提供登录端点（404）：请先升级后端；本次未读取任何凭据，也未做修改。'
  }
  switch (err.code) {
    case 'CLI_AUTH_MISSING':
      return '服务器上还没登录过 CodeBuddy CLI，先在服务器终端执行 codebuddy 登录，再回来重试。'
    case 'CLI_AUTH_INVALID':
      return '服务器上的 CLI 登录态无效或已损坏：请在终端重新执行 codebuddy 登录后再试。'
    case 'CLI_AUTH_REJECTED':
      return '官方接口拒绝了这个登录态（401）：请重新登录或确认账号状态，本次没有做任何签到。'
    case 'AUTH_MODE_UNSUPPORTED':
      return '该平台暂不支持读取本机 CLI 登录态（目前仅 WorkBuddy CN 可用）。'
    default:
      return describeError(error)
  }
}

export const INCIDENT_META: Record<IncidentKind, StatusMeta> = {
  DRIFT: { label: '结果对不上', tone: 'danger', icon: 'alert-triangle' },
  AUTH_REQUIRED: { label: '登录已过期', tone: 'danger', icon: 'key' },
  NEEDS_HUMAN: { label: '需要你处理', tone: 'warning', icon: 'user' },
  EXPIRY: { label: '额度将到期', tone: 'warning', icon: 'clock' },
}

export function incidentMeta(kind: string): StatusMeta {
  if (kind && Object.prototype.hasOwnProperty.call(INCIDENT_META, kind)) {
    return INCIDENT_META[kind as IncidentKind]
  }
  return { label: kind || '提醒', tone: 'warning', icon: 'alert-circle' }
}

const ERROR_MESSAGES: Record<string, string> = {
  AUTH_REQUIRED: '登录已过期，请重新登录',
  CSRF_INVALID: '会话校验失败，请刷新页面后重试',
  FORBIDDEN: '没有权限执行该操作',
  NOT_FOUND: '对象不存在或已被归档',
  ACCOUNT_DISABLED: '账号已停用，请先启用',
  LIVE_NOT_APPROVED: '该平台未获真实写入许可，本次只读取数据',
  CONTRACT_NOT_VERIFIED: '该平台暂不支持自动执行，仅人工提醒',
  ACCOUNT_NOT_ELIGIBLE: '账号当前无资格，未执行',
  AUTH_MODE_UNSUPPORTED: '该平台暂不支持读取本机 CLI 登录态（仅 WorkBuddy CN）',
  JOB_ALREADY_SENT: '任务已发出或已执行，无法取消',
  ALREADY_QUEUED: '该账号今天已有排队中的任务',
  NOT_CONFIGURED: '通知未配置',
  VALIDATION_ERROR: '输入校验未通过',
  RATE_LIMITED: '尝试过于频繁，请稍后再试',
  ACCOUNT_NOT_FOUND: '账号不存在或已归档',
  MANUAL_ONLY: '人工平台不支持自动任务',
  NOT_ELIGIBLE: '账号当前无资格',
  CACHED: '使用 300 秒内的余额快照，未新建任务',
  CLI_AUTH_MISSING: '服务器上还没登录过 CodeBuddy CLI，先在服务器终端执行 codebuddy 登录',
  CLI_AUTH_INVALID: '服务器上的 CLI 登录态无效或已损坏',
  CLI_AUTH_REJECTED: '官方接口拒绝了这个登录态',
}

export interface ErrorLike {
  status?: number
  code?: string
  message?: string
}

/** 堆栈、trace、纯枚举名不属于给人看的文案。 */
function looksTechnical(message: string): boolean {
  return /(^|\n)\s*at\s+\S+:\d+|traceback|stack trace|^\s*error:\s|HTTP \d{3}$|^[A-Z][A-Z0-9_]{3,}$/i.test(
    message.trim(),
  )
}

function hasChinese(message: string): boolean {
  return /[\u4e00-\u9fff]/.test(message)
}

/** 校验类错误允许保留字段名（如 fallback_time），但仍挡住堆栈与枚举 code。 */
function cleanValidationMessage(message: string | undefined): string | null {
  if (!message) return null
  const trimmed = message.trim()
  if (!trimmed || looksTechnical(trimmed)) return null
  return trimmed
}

/** 只保留能直接给操作者看的中文说明；英文框架错误、code、堆栈一律不直接外抛。 */
export function humanErrorMessage(message: string | undefined): string | null {
  if (!message) return null
  const trimmed = message.trim()
  if (!trimmed || looksTechnical(trimmed) || !hasChinese(trimmed)) return null
  return trimmed
}

/** 把 problem+json 统一解释成中文；返回可直接展示的一句话。 */
export function describeError(error: unknown): string {
  if (!error) return '操作失败，请重试'
  const err = error as ErrorLike
  const code = typeof err.code === 'string' ? err.code : ''
  if (code === 'VALIDATION_ERROR') {
    const detail = cleanValidationMessage(err.message)
    return detail ? `输入校验未通过：${detail}` : '输入校验未通过，请检查必填项与格式'
  }
  if (code === 'UPSTREAM' && err.status === 502 && typeof err.message === 'string' &&
      err.message.startsWith('发送验证码失败：RemoteProtocolError') &&
      err.message.includes('Server disconnected without sending a response')) {
    return '芝麻连接中断，未确认验证码是否发送。请先检查短信，避免重复发送。'
  }
  if (code && ERROR_MESSAGES[code]) return ERROR_MESSAGES[code]
  if (err.status === 422) {
    const detail = cleanValidationMessage(err.message)
    return detail ? `输入校验未通过：${detail}` : '输入校验未通过，请检查必填项与格式'
  }
  if (err.status === 429) return ERROR_MESSAGES.RATE_LIMITED
  if (err.status === 401) return '登录已失效，请重新登录'
  if (err.status === 403) return '没有权限执行该操作'
  if (err.status === 404) return '对象不存在或已被归档'
  if (err.status === 400) return '输入有误，请检查后重试'
  if (err.status !== undefined && err.status >= 500) return '服务暂时不可用，请稍后重试'
  return humanErrorMessage(err.message) ?? '操作失败，请重试'
}

export function describeSkipCode(code: string): string {
  return ERROR_MESSAGES[code] ?? '已跳过，原因未识别；可在任务详情里查看'
}

/** 任务错误的安全解释：优先 result.safe_reason，其次 error_code 映射。 */
export function explainJobError(job: Job | null): string | null {
  if (!job) return null
  if (job.result?.safe_reason) return job.result.safe_reason
  if (job.error_code) return describeError({ code: job.error_code })
  const meta = jobStateMeta(job.state)
  if (job.state === 'SUCCESS' || job.state === 'ALREADY') return null
  return meta.hint ?? null
}
