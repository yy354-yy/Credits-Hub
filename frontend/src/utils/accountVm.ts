/**
 * 账号 ViewModel 适配层（M12-B）。
 *
 * 组件只吃 AccountVM，不发请求；原始 Account/Balance/Job/Schedule 的合并规则
 * 集中在这里，供应商详情页与全局账号页共用同一套展示与禁用原因。
 *
 * 字段缺失一律 null / “—”，不用 0 冒充未知；余额 0 只在后端真实返回 "0" 时显示。
 */
import type {
  Account,
  AuthorizationStatus,
  BalanceView,
  Job,
  Platform,
  Schedule,
} from '@/api/types'
import {
  authorizationExpiry,
  authorizationModeDisplay,
  jobStateMeta,
  todayStatusMeta,
  type Tone,
} from './status'
import { formatAmount, formatBalance, formatDateTime, formatRelative, unitLabel } from './format'
import { regionLabel, isLivePlatform, supportsBalance, supportsCheckin, supportsCheckinClaim } from './statusMap'
import { supportedLoginMethods } from './loginMethods'

/** 11.md §11 的授权状态；后端的 5 个枚举映射到这里，未知值不猜。 */
export type AuthState =
  | 'UNBOUND'
  | 'AUTH_PENDING'
  | 'USER_ACTION_REQUIRED'
  | 'VERIFYING'
  | 'ACTIVE'
  | 'REAUTH_REQUIRED'
  | 'FORBIDDEN'
  | 'CANCELLED'
  | 'TIMEOUT'
  | 'FAILED'
  | 'UNKNOWN'

export interface AuthStateMeta {
  label: string
  tone: Tone
  icon: string
  hint?: string
}

export const AUTH_STATE_META: Record<AuthState, AuthStateMeta> = {
  UNBOUND: { label: '未授权，请登录', tone: 'muted', icon: 'key', hint: '还没有可用的登录凭据，请完成登录授权' },
  AUTH_PENDING: { label: '等待授权', tone: 'info', icon: 'clock' },
  USER_ACTION_REQUIRED: { label: '需要你确认', tone: 'warning', icon: 'user' },
  VERIFYING: { label: '校验中', tone: 'warning', icon: 'refresh' },
  ACTIVE: { label: '已授权', tone: 'success', icon: 'shield' },
  REAUTH_REQUIRED: { label: '需重新授权', tone: 'danger', icon: 'key', hint: '登录态失效或被解除，需要重新授权' },
  FORBIDDEN: { label: '无权限', tone: 'danger', icon: 'lock' },
  CANCELLED: { label: '已取消', tone: 'muted', icon: 'x' },
  TIMEOUT: { label: '授权超时', tone: 'warning', icon: 'clock' },
  FAILED: { label: '授权失败', tone: 'danger', icon: 'alert-circle' },
  UNKNOWN: { label: '状态未知', tone: 'muted', icon: 'help' },
}

/**
 * 后端 auth_status → 统一 AuthState。
 * REVOKED 在接口语义上是「本站凭据被解除」，展示为需重新授权，不写“已注销第三方登录”。
 */
export function authStateOf(account: Pick<Account, 'auth_status'>): AuthState {
  switch (account.auth_status) {
    case 'VALID':
      return 'ACTIVE'
    case 'UNCONFIGURED':
      return 'UNBOUND'
    case 'REVIEW':
      return 'VERIFYING'
    case 'EXPIRED':
    case 'REVOKED':
      return 'REAUTH_REQUIRED'
    default:
      return 'UNKNOWN'
  }
}

export function authStateMeta(state: AuthState): AuthStateMeta {
  return AUTH_STATE_META[state] ?? AUTH_STATE_META.UNKNOWN
}

export interface BalanceLine {
  key: string
  amount: string
  rawRemaining: string | null
  unit: string
  observedAt: string | null
  stale: boolean
}

export interface AccountVM {
  id: string
  platformId: string
  platformName: string
  platformRegion: string
  platformUnit: string
  label: string
  identity: string | null
  authState: AuthState
  authLabel: string
  authTone: Tone
  authIcon: string
  authHint: string | null
  authMode: string | null
  authExpiry: string | null
  authExpiryTone: Tone
  enabled: boolean
  liveEnabled: boolean
  manualOnly: boolean
  statusText: string | null
  balances: BalanceLine[]
  balanceObservedAt: string | null
  balanceStale: boolean
  historical: boolean
  checkinLabel: string
  checkinTone: Tone
  checkinIcon: string
  checkinHint: string | null
  checkinJobId: string | null
  checkinJobState: string | null
  rewardAmount: string | null
  rewardUnit: string | null
  scheduleKnown: boolean
  scheduleEnabled: boolean
  scheduleLabel: string
  nextRunAt: string | null
  lastSyncAt: string | null
  earliestExpiry: string | null
  /** 平台能力（M21 §5）：没有 BALANCE_READ / 签到能力时直接隐藏，而不是显示禁用按钮。 */
  showBalance: boolean
  showCheckin: boolean
  canQueryBalance: boolean
  balanceReason: string
  canCheckin: boolean
  checkinReason: string
  canAuthorize: boolean
  authReason: string
  authActionLabel: string
  attention: boolean
}

export interface AccountVmContext {
  platform: Platform | null
  balances: BalanceView[]
  status: AuthorizationStatus | null
  job: Job | null
  schedule: Schedule | null
}

function identityOf(account: Account, status: AuthorizationStatus | null): string | null {
  const external = status?.external_account
  const nickname = external?.nickname?.trim() || ''
  const uid = external?.masked_uid?.trim() || ''
  if (nickname && uid) return `${nickname}（${uid}）`
  if (nickname) return nickname
  if (uid) return uid
  const subject = account.masked_subject?.trim()
  return subject || null
}

function balanceLinesOf(balances: BalanceView[]): BalanceLine[] {
  return balances.map((balance, index) => ({
    key: `${balance.unit || 'unknown'}-${index}`,
    amount: formatBalance(balance.remaining),
    rawRemaining: balance.remaining,
    unit: unitLabel(balance.unit),
    observedAt: balance.observed_at || null,
    stale: balance.stale,
  }))
}

function latestIso(values: Array<string | null | undefined>): string | null {
  let best: string | null = null
  let bestTime = Number.NEGATIVE_INFINITY
  for (const value of values) {
    if (!value) continue
    const time = new Date(value).getTime()
    if (Number.isNaN(time) || time <= bestTime) continue
    best = value
    bestTime = time
  }
  return best
}

function earliestExpiryOf(balances: BalanceView[]): string | null {
  let best: string | null = null
  let bestTime = Number.POSITIVE_INFINITY
  for (const balance of balances) {
    for (const bucket of balance.buckets ?? []) {
      if (!bucket.expires_at) continue
      const time = new Date(bucket.expires_at).getTime()
      if (Number.isNaN(time) || time >= bestTime) continue
      best = bucket.expires_at
      bestTime = time
    }
  }
  return best
}

function checkinOf(
  account: Account,
  platform: Platform | null,
  job: Job | null,
  authState: AuthState,
): {
  label: string
  tone: Tone
  icon: string
  hint: string | null
  jobId: string | null
  jobState: string | null
} {
  if (!platform) {
    return { label: '—', tone: 'muted', icon: 'help', hint: null, jobId: null, jobState: null }
  }
  if (!supportsCheckin(platform)) {
    return { label: '不参与', tone: 'muted', icon: 'minus', hint: '该平台未提供签到能力', jobId: null, jobState: null }
  }
  if (authState !== 'ACTIVE') {
    return { label: '未授权', tone: 'muted', icon: 'key', hint: '未授权账号不会自动签到', jobId: job?.id ?? null, jobState: job?.state ?? null }
  }
  if (!account.enabled) {
    return { label: '已停用', tone: 'muted', icon: 'pause', hint: '停用账号不参与自动任务', jobId: job?.id ?? null, jobState: job?.state ?? null }
  }
  const meta = job ? jobStateMeta(job.state) : todayStatusMeta(null)
  return {
    label: meta.label,
    tone: meta.tone,
    icon: meta.icon,
    hint: meta.hint ?? null,
    jobId: job?.id ?? null,
    jobState: job?.state ?? null,
  }
}

export function buildAccountVM(account: Account, ctx: AccountVmContext): AccountVM {
  const { platform, status, job, schedule } = ctx
  const authState = authStateOf(account)
  const authMeta = authStateMeta(authState)
  const balances = ctx.balances ?? []
  const lines = balanceLinesOf(balances)
  const balanceObservedAt = latestIso(balances.map((item) => item.observed_at))
  const balanceStale = balances.some((item) => item.stale)
  const historical = authState !== 'ACTIVE' && lines.length > 0
  const checkin = checkinOf(account, platform, job, authState)
  const scheduleKnown = Boolean(schedule)
  const scheduleEnabled = schedule?.enabled ?? false
  const manualOnly = platform?.manual_only === true
  const platformId = account.platform_id
  // 只有后端明确标记健康可自动续期、账号仍是已授权状态、且没有待处理的
  // AUTH_REQUIRED 探针结果时，才把临期文案降级为“自动续期”。
  const autoRefresh =
    status?.auto_refresh === true &&
    authState === 'ACTIVE' &&
    status?.last_probe_result?.outcome !== 'AUTH_REQUIRED'
  const baseExpiry = authorizationExpiry(status?.expires_at, Date.now(), autoRefresh)
  // 凭据已被后端判为失效/需重新授权时，即使旧 expires_at 还在未来，
  // 也不能继续展示“将在 N 小时后过期”的温和提醒。
  const expiry =
    authState === 'REAUTH_REQUIRED'
      ? {
          tone: 'danger' as const,
          text:
            baseExpiry?.tone === 'danger'
              ? baseExpiry.text
              : '登录态已失效，请重新登录',
        }
      : baseExpiry
  const probeReason = status?.last_probe_result?.safe_reason
  const authHint =
    authState === 'REAUTH_REQUIRED' && probeReason ? probeReason : authMeta.hint ?? null
  const authMode = authorizationModeDisplay(status?.mode ?? status?.format ?? null)
  const reward = job?.result?.reward ?? null

  let balanceReason = ''
  if (manualOnly) balanceReason = '该平台仅人工，没有余额查询'
  else if (!platform) balanceReason = '平台信息未加载'
  else if (!isLivePlatform(platform)) balanceReason = '该平台尚未接入真实接口'
  else if (!supportsBalance(platform)) balanceReason = '该平台未提供余额查询'
  else if (authState !== 'ACTIVE') balanceReason = '未授权，无法查询余额'
  else if (!account.enabled) balanceReason = '账号已停用'

  let checkinReason = ''
  if (manualOnly) checkinReason = '该平台仅人工，不支持自动签到'
  else if (!platform) checkinReason = '平台信息未加载'
  else if (!isLivePlatform(platform)) checkinReason = '该平台尚未接入真实接口'
  else if (!supportsCheckinClaim(platform)) checkinReason = '该平台不支持签到领取'
  else if (authState !== 'ACTIVE') checkinReason = '未授权，不会发起签到'
  else if (!account.enabled) checkinReason = '账号已停用'

  let authReason = ''
  if (manualOnly) authReason = '该平台仅人工，不提供授权会话'
  else if (!platform) authReason = '平台信息未加载'
  // 登录方式由后端 login_methods 决定；没有登录方式的平台才禁用登录入口。
  else if (supportedLoginMethods(platform).length === 0) authReason = '该平台没有可用的登录方式'

  const lastSyncAt = latestIso([balanceObservedAt, account.last_checked_at])
  const nextRunAt = scheduleKnown && scheduleEnabled ? schedule?.next_run_at ?? null : null
  const attention =
    authState === 'REAUTH_REQUIRED' ||
    authState === 'VERIFYING' ||
    authState === 'USER_ACTION_REQUIRED' ||
    authState === 'FAILED' ||
    (checkin.jobState
      ? ['NEEDS_HUMAN', 'DRIFT', 'AUTH_REQUIRED', 'FAILED', 'RECONCILE'].includes(checkin.jobState)
      : false)

  return {
    id: account.id,
    platformId,
    platformName: platform?.display_name ?? platformId,
    platformRegion: regionLabel(platform?.region),
    platformUnit: unitLabel(platform?.unit),
    label: account.label,
    identity: identityOf(account, status),
    authState,
    authLabel: authMeta.label,
    authTone: authMeta.tone,
    authIcon: authMeta.icon,
    authHint,
    authMode,
    authExpiry: expiry?.text ?? null,
    authExpiryTone: expiry?.tone ?? 'muted',
    enabled: account.enabled,
    liveEnabled: account.live_enabled,
    manualOnly,
    statusText: account.enabled ? null : '已停用',
    balances: lines,
    balanceObservedAt,
    balanceStale,
    historical,
    checkinLabel: checkin.label,
    checkinTone: checkin.tone,
    checkinIcon: checkin.icon,
    checkinHint: checkin.hint,
    checkinJobId: checkin.jobId,
    checkinJobState: checkin.jobState,
    rewardAmount: reward ? formatAmount(reward.amount) : null,
    rewardUnit: reward ? unitLabel(reward.unit) || reward.unit : null,
    scheduleKnown,
    scheduleEnabled,
    scheduleLabel: !scheduleKnown ? '—' : !account.enabled ? '已停用' : scheduleEnabled ? '开启' : '关闭',
    nextRunAt,
    lastSyncAt: lastSyncAt ? formatRelative(lastSyncAt) : null,
    earliestExpiry: (() => {
      const value = earliestExpiryOf(balances)
      return value ? formatDateTime(value) : null
    })(),
    showBalance: platform ? supportsBalance(platform) : false,
    showCheckin: platform ? supportsCheckin(platform) : false,
    canQueryBalance: !balanceReason,
    balanceReason,
    canCheckin: !checkinReason,
    checkinReason,
    canAuthorize: !authReason,
    authReason,
    authActionLabel: authState === 'ACTIVE' ? '重新授权' : '登录授权',
    attention,
  }
}
