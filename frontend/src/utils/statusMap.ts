/**
 * 供应商 / 平台状态映射的唯一入口。
 *
 * 后端没有 availability 字段，也没有 allowed_auth_modes；这里只做「有依据的推导」：
 * - 只注册了 adapter 不等于已接入；
 * - live_enabled / manual_only / capabilities / disabled_reason 一起决定系统能力；
 * - 任何未知或缺失都落到中性值，绝不补 0、补「已绑定」或补授权方式。
 */
import type {
  Account,
  AuthStatus,
  AuthorizationStatus,
  Capability,
  Job,
  Platform,
} from '@/api/types'
import { authorizationModeDisplay } from './status'
import type { Tone } from './status'

export type ProviderAvailability = 'AVAILABLE' | 'NOT_IMPLEMENTED'
export type BindingState = 'NO_ACCOUNTS' | 'HAS_ACCOUNTS' | 'NEEDS_ATTENTION'
export type CapabilityState = 'UNKNOWN' | 'VERIFIED_ALLOWED' | 'DENIED' | 'MANUAL_ONLY'

export interface StateMeta {
  label: string
  tone: Tone
  icon: string
  hint?: string
}

export const PROVIDER_AVAILABILITY_META: Record<ProviderAvailability, StateMeta> = {
  AVAILABLE: { label: '已接入', tone: 'success', icon: 'check', hint: '后端已开启真实接口' },
  NOT_IMPLEMENTED: {
    label: '尚未接入',
    tone: 'muted',
    icon: 'minus',
    hint: '尚未接入真实接口，系统不会自动执行',
  },
}

/**
 * 目录卡片上「仅人工记账」的独立文案：依据 platform.manual_only 或 capabilities 里的
 * MANUAL_ONLY，和真正的「尚未接入」分开，不写死平台 id。详情页仍用
 * PROVIDER_AVAILABILITY_META，说明文字不变。
 */
export const MANUAL_ONLY_AVAILABILITY_META: StateMeta = {
  label: '仅人工记账',
  tone: 'muted',
  icon: 'user',
  hint: '平台只支持人工记账，系统不会自动执行',
}

export function isManualOnlyPlatform(platform: Platform | null | undefined): boolean {
  return Boolean(platform && (platform.manual_only || hasCapability(platform, 'MANUAL_ONLY')))
}

export const BINDING_STATE_META: Record<BindingState, StateMeta> = {
  NO_ACCOUNTS: { label: '待绑定', tone: 'muted', icon: 'minus', hint: '还没有绑定账号' },
  HAS_ACCOUNTS: { label: '已绑定', tone: 'success', icon: 'check', hint: '已有可用账号' },
  NEEDS_ATTENTION: { label: '需处理', tone: 'danger', icon: 'alert-triangle', hint: '有账号登录失效' },
}

export const CAPABILITY_STATE_META: Record<CapabilityState, StateMeta> = {
  UNKNOWN: { label: '能力未验证', tone: 'muted', icon: 'help' },
  VERIFIED_ALLOWED: { label: '已允许', tone: 'success', icon: 'check' },
  DENIED: { label: '不支持', tone: 'muted', icon: 'minus' },
  MANUAL_ONLY: { label: '仅人工', tone: 'muted', icon: 'user' },
}

/** 后端没有 availability；只有 live_enabled 为真且非人工的平台才是真实已接入。 */
export function providerAvailability(platform: Platform): ProviderAvailability {
  return isLivePlatform(platform) || hasRealLogin(platform) ? 'AVAILABLE' : 'NOT_IMPLEMENTED'
}

/**
 * 真实接口可执行标记；前端所有写操作都以它为准。
 * M21 起 capabilities 也参与判断：没有自动能力（[] 或只有 MANUAL_ONLY）即尚未接入，
 * 这样后端即使误置 live_enabled=true，前端也不会点出 422。
 */
export function hasIntegratedCapabilities(platform: Platform | null | undefined): boolean {
  return Boolean(
    platform?.capabilities?.some((capability) => capability !== 'MANUAL_ONLY'),
  )
}

export function isLivePlatform(platform: Platform | null | undefined): boolean {
  return Boolean(
    platform?.live_enabled && !platform.manual_only && hasIntegratedCapabilities(platform),
  )
}

/**
 * 只做转发的通道（芝麻）live_enabled=false：它没有签到/余额这类写操作，但登录和
 * 转发都是真实接口。这里用「后端声明了登录方式」作为已接入的补充依据，
 * 写操作仍然只认 isLivePlatform / capabilities，不放宽任何执行门槛。
 */
export function hasRealLogin(platform: Platform | null | undefined): boolean {
  if (!platform || platform.manual_only) return false
  if (!hasIntegratedCapabilities(platform)) return false
  return (platform.login_methods?.length ?? 0) > 0
}

export function providerAvailabilityMeta(platform: Platform): StateMeta {
  return PROVIDER_AVAILABILITY_META[providerAvailability(platform)]
}

export function bindingState(accounts: Account[]): BindingState {
  if (accounts.length === 0) return 'NO_ACCOUNTS'
  const needsAttention = accounts.some((account) => isAuthAttention(account.auth_status))
  return needsAttention ? 'NEEDS_ATTENTION' : 'HAS_ACCOUNTS'
}

export function isAuthAttention(status: AuthStatus | string | null | undefined): boolean {
  return status === 'EXPIRED' || status === 'REVOKED' || status === 'REVIEW'
}

export function bindingStateMeta(accounts: Account[]): StateMeta {
  return BINDING_STATE_META[bindingState(accounts)]
}

/**
 * 卡片主状态：未接入/停用优先，其次授权异常，最后才是绑定状态。
 * 这样不会因为「注册了 adapter + 建了一个账号」就把未接入平台显示成绿色。
 */
export function primaryProviderState(platform: Platform, accounts: Account[]): StateMeta {
  const availability = providerAvailability(platform)
  if (availability === 'NOT_IMPLEMENTED') {
    return isManualOnlyPlatform(platform)
      ? MANUAL_ONLY_AVAILABILITY_META
      : PROVIDER_AVAILABILITY_META.NOT_IMPLEMENTED
  }
  const binding = bindingState(accounts)
  if (binding === 'NEEDS_ATTENTION') return BINDING_STATE_META.NEEDS_ATTENTION
  if (binding === 'HAS_ACCOUNTS') return BINDING_STATE_META.HAS_ACCOUNTS
  return PROVIDER_AVAILABILITY_META[availability]
}

export function hasCapability(platform: Platform, capability: Capability): boolean {
  return (platform.capabilities ?? []).includes(capability)
}

export const CHECKIN_CAPABILITIES: Capability[] = ['CHECKIN_CLAIM', 'CHECKIN_STATUS']

/** BALANCE_READ 才代表后端明确提供余额查询；且平台必须已接入真实接口。 */
export function supportsCheckin(platform: Platform): boolean {
  if (!isLivePlatform(platform)) return false
  return hasCapability(platform, 'CHECKIN_CLAIM') || hasCapability(platform, 'CHECKIN_STATUS')
}

export function supportsCheckinClaim(platform: Platform): boolean {
  if (!isLivePlatform(platform)) return false
  return hasCapability(platform, 'CHECKIN_CLAIM')
}

export function supportsBalance(platform: Platform): boolean {
  if (!isLivePlatform(platform)) return false
  return hasCapability(platform, 'BALANCE_READ')
}

/**
 * 「可转发」分类：可签到且 API 网关能代理。
 * 最终契约由后端在 /platforms 返回 forwardable / category，前端直接采用。
 */
export function isForwardablePlatform(platform: Platform): boolean {
  if (typeof platform.forwardable === 'boolean') return platform.forwardable
  return platform.category === 'forwardable'
}

export function capabilityState(platform: Platform, capability: Capability): CapabilityState {
  if (platform.manual_only || hasCapability(platform, 'MANUAL_ONLY')) {
    return hasCapability(platform, 'MANUAL_ONLY') ? 'MANUAL_ONLY' : 'DENIED'
  }
  if (!hasCapability(platform, capability)) return 'DENIED'
  return platform.live_enabled ? 'VERIFIED_ALLOWED' : 'UNKNOWN'
}

/** 用真实账号状态汇总授权方式；没有数据就返回空数组，由页面显示「—/待接入」。 */
export function providerAuthModes(
  accounts: Account[],
  statuses: Record<string, AuthorizationStatus>,
): string[] {
  const modes = new Set<string>()
  for (const account of accounts) {
    if (account.auth_status === 'UNCONFIGURED') continue
    const mode = authorizationModeDisplay(statuses[account.id]?.mode)
    if (mode) modes.add(mode)
  }
  return [...modes]
}

export interface ProviderCardVM {
  id: string
  name: string
  initial: string
  region: string
  unit: string
  availability: ProviderAvailability
  availabilityMeta: StateMeta
  binding: BindingState
  primaryState: StateMeta
  accountCount: number
  authorizedCount: number
  signedToday: number
  checkinSupported: boolean
  checkinClaimSupported: boolean
  balanceSupported: boolean
  manualOnly: boolean
  /** 可转发分类：可签到且 API 网关可代理。 */
  forwardable: boolean
  disabledReason: string | null
  authModes: string[]
  attentionCount: number
  /** F2 目录卡片：该平台账号最近一次校验时间（max last_checked_at）。 */
  lastSyncAt: string | null
}

export function providerInitial(name: string): string {
  const trimmed = name.trim()
  if (!trimmed) return '?'
  const first = trimmed[0]
  return /[a-z]/i.test(first) ? first.toUpperCase() : first
}

/**
 * 目录卡片 ViewModel。账号数使用后端 platform.account_count（真实总数），
 * 其余从同一份账号/今日任务数据推导；没有业务日任务数据时 signedToday 为 0，页面显示—。
 */
export function buildProviderCard(
  platform: Platform,
  accounts: Account[],
  checkinByAccount: Map<string, Job>,
  statuses: Record<string, AuthorizationStatus>,
): ProviderCardVM {
  const own = accounts.filter((account) => account.platform_id === platform.platform_id)
  const signedToday = own.filter((account) => {
    const state = checkinByAccount.get(account.id)?.state
    return state === 'SUCCESS' || state === 'ALREADY'
  }).length
  const authorizedCount = own.filter((account) => account.auth_status === 'VALID').length
  const attentionCount = own.filter((account) => {
    if (isAuthAttention(account.auth_status)) return true
    const state = checkinByAccount.get(account.id)?.state
    return state === 'AUTH_REQUIRED' || state === 'NEEDS_HUMAN' || state === 'DRIFT' || state === 'FAILED'
  }).length
  return {
    id: platform.platform_id,
    name: platform.display_name,
    initial: providerInitial(platform.display_name),
    region: platform.region,
    unit: platform.unit,
    availability: providerAvailability(platform),
    availabilityMeta: PROVIDER_AVAILABILITY_META[providerAvailability(platform)],
    binding: bindingState(own),
    primaryState: primaryProviderState(platform, own),
    accountCount: platform.account_count,
    authorizedCount,
    signedToday,
    checkinSupported: supportsCheckin(platform),
    checkinClaimSupported: supportsCheckinClaim(platform),
    balanceSupported: supportsBalance(platform),
    manualOnly: platform.manual_only,
    forwardable: isForwardablePlatform(platform),
    disabledReason: platform.disabled_reason,
    authModes: providerAuthModes(own, statuses),
    attentionCount,
    lastSyncAt:
      own
        .map((account) => account.last_checked_at)
        .filter((value): value is string => Boolean(value))
        .sort((a, b) => Date.parse(b) - Date.parse(a))[0] ?? null,
  }
}

/** 账号卡片的「待处理」：登录失效优先，其次需要人工/异常任务。 */
export function accountNeedsAttention(account: Account, job: Job | null | undefined): boolean {
  if (isAuthAttention(account.auth_status)) return true
  if (!job) return false
  return (
    job.state === 'NEEDS_HUMAN' ||
    job.state === 'DRIFT' ||
    job.state === 'AUTH_REQUIRED' ||
    job.state === 'FAILED' ||
    job.state === 'RECONCILE'
  )
}

export function regionLabel(region: string | null | undefined): string {
  if (!region) return '区域未知'
  if (region === 'CN') return '国内版'
  if (region === 'GLOBAL' || region === 'INTL') return '国际版'
  return region
}
