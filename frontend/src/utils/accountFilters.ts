/**
 * 全局账号页的筛选/分页状态（M12-B）。
 *
 * 真实后端只支持 platform、status、cursor、limit 四个查询参数：
 * - 供应商 → platform
 * - 认证状态 → status
 * - 任务状态、昵称、启停：后端暂无参数，只能对“已加载的当前页”客户端筛选，
 *   页面上必须写明作用范围，不能把本页结果说成全量结果。
 */
import type { AccountVM } from './accountVm'

export type EnabledFilter = 'all' | 'on' | 'off'
export type TaskFilter = 'all' | 'signed' | 'pending' | 'attention' | 'unchecked'

export interface AccountQueryState {
  platform: string
  auth: string
  task: TaskFilter
  q: string
  enabled: EnabledFilter
  limit: 20 | 50
  cursor: string
}

export const AUTH_FILTER_OPTIONS = [
  { value: '', label: '全部授权状态' },
  { value: 'VALID', label: '已授权' },
  { value: 'UNCONFIGURED', label: '未授权' },
  { value: 'EXPIRED', label: '登录已过期' },
  { value: 'REVOKED', label: '已解除授权' },
  { value: 'REVIEW', label: '待校验' },
] as const

export const TASK_FILTER_OPTIONS: { value: TaskFilter; label: string }[] = [
  { value: 'all', label: '全部任务状态' },
  { value: 'signed', label: '今日已签' },
  { value: 'pending', label: '今日进行中' },
  { value: 'attention', label: '需要处理' },
  { value: 'unchecked', label: '今日未执行' },
]

export const ENABLED_FILTER_OPTIONS: { value: EnabledFilter; label: string }[] = [
  { value: 'all', label: '启用状态不限' },
  { value: 'on', label: '已启用' },
  { value: 'off', label: '已停用' },
]

const TASK_VALUES: readonly TaskFilter[] = ['all', 'signed', 'pending', 'attention', 'unchecked']
const ENABLED_VALUES: readonly EnabledFilter[] = ['all', 'on', 'off']
const AUTH_VALUES = ['', 'VALID', 'UNCONFIGURED', 'EXPIRED', 'REVOKED', 'REVIEW']
const PENDING_STATES = ['QUEUED', 'RUNNING', 'RECONCILE', 'RETRY_WAIT', 'WAIT_WINDOW']
const ATTENTION_STATES = ['NEEDS_HUMAN', 'DRIFT', 'AUTH_REQUIRED', 'FAILED', 'RECONCILE', 'EXPIRED']

function text(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

export function normalizeLimit(value: unknown): 20 | 50 {
  return value === 50 || value === '50' ? 50 : 20
}

export function readAccountQuery(query: Record<string, unknown>): AccountQueryState {
  const task = text(query.task) as TaskFilter
  const enabled = text(query.enabled) as EnabledFilter
  const auth = text(query.auth)
  return {
    platform: text(query.platform),
    auth: (AUTH_VALUES as readonly string[]).includes(auth) ? auth : '',
    task: TASK_VALUES.includes(task) ? task : 'all',
    q: text(query.q).trim(),
    enabled: ENABLED_VALUES.includes(enabled) ? enabled : 'all',
    limit: normalizeLimit(query.limit),
    cursor: text(query.cursor),
  }
}

/** 只写非默认值，保持 URL 可读；cursor 由分页单独处理。 */
export function buildAccountQuery(state: AccountQueryState): Record<string, string> {
  const query: Record<string, string> = {}
  if (state.platform) query.platform = state.platform
  if (state.auth) query.auth = state.auth
  if (state.task !== 'all') query.task = state.task
  if (state.q.trim()) query.q = state.q.trim()
  if (state.enabled !== 'all') query.enabled = state.enabled
  if (state.limit === 50) query.limit = '50'
  if (state.cursor) query.cursor = state.cursor
  return query
}

/** 认证筛选是服务端参数；其余返回 undefined 表示不传给后端。 */
export function authFilterToStatus(auth: string): string | undefined {
  return auth || undefined
}

/** 这些筛选无法交给后端，只能作用于已加载的当前页。 */
export function hasClientOnlyFilter(state: AccountQueryState): boolean {
  return state.task !== 'all' || state.enabled !== 'all' || Boolean(state.q.trim())
}

function matchesTask(account: AccountVM, task: TaskFilter): boolean {
  const state = account.checkinJobState
  switch (task) {
    case 'signed':
      return state === 'SUCCESS' || state === 'ALREADY'
    case 'pending':
      return Boolean(state) && (PENDING_STATES as string[]).includes(state as string)
    case 'attention':
      return (
        account.authState === 'REAUTH_REQUIRED' ||
        account.authState === 'VERIFYING' ||
        account.authState === 'USER_ACTION_REQUIRED' ||
        (Boolean(state) && (ATTENTION_STATES as string[]).includes(state as string))
      )
    case 'unchecked':
      return !state
    default:
      return true
  }
}

export function accountMatches(account: AccountVM, state: AccountQueryState): boolean {
  if (state.enabled === 'on' && !account.enabled) return false
  if (state.enabled === 'off' && account.enabled) return false
  if (!matchesTask(account, state.task)) return false
  const needle = state.q.trim().toLowerCase()
  if (!needle) return true
  const haystack = [
    account.label,
    account.identity ?? '',
    account.platformName,
    account.platformId,
    account.authLabel,
  ]
    .join(' ')
    .toLowerCase()
  return haystack.includes(needle)
}

/** 批量操作前的可执行/跳过清单：只针对明确勾选的账号。 */
export function planBatch(
  accounts: AccountVM[],
  kind: 'balance' | 'checkin',
): { ready: AccountVM[]; skipped: { account: AccountVM; reason: string }[] } {
  const ready: AccountVM[] = []
  const skipped: { account: AccountVM; reason: string }[] = []
  for (const account of accounts) {
    const reason = kind === 'balance' ? account.balanceReason : account.checkinReason
    if (reason) skipped.push({ account, reason })
    else ready.push(account)
  }
  return { ready, skipped }
}
