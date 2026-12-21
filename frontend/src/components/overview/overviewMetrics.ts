/**
 * 总览页的纯计算口径（M21c）。
 *
 * 把这些函数从 View 里拆出来，一是便于逐条写测试，二是让「分母是谁、合计含谁」
 * 变成可以单独审阅的规则，而不是散在模板里的临时表达式。
 *
 * 口径约定（与 REPORT-M21-Overview.md 一一对应）：
 * - 总账号数：读后端 summary.accounts（total/archived/disabled）；字段缺失时卡片隐藏计数，
 *   不再用 /accounts 自行汇总（两套算法会漂移）。
 * - 已签到 x/y：读后端 summary.checkin（G2 唯一来源）；字段缺失时显示 —，不再本地估算
 *   分母。已登录账号单列「待登录 N」。
 * - 余额合计：只合计「账号启用 + 平台已接入」且已取到数值的快照；过期快照单独计数
 *   并在页面标注（调度只跑签到、不跑余额，全天不再刷新时也得看得见数）。
 *   0 是合法数值，未取到是缺失，两者不混；unit 为空单独成组显示「单位未知」。
 */

import type { Account, BalanceView, Incident } from '@/api/types'
import { formatDate, formatTime, sumDecimals } from '@/utils/format'

/** 后端未返回 timezone 时的默认业务时区（CONTRACT §5）。 */
export const DEFAULT_TIMEZONE = 'Asia/Shanghai'

/** 与后端一致：超过 15 分钟的快照算过期（backend/app/services/balances.py:74）。 */
export const BALANCE_STALE_MS = 15 * 60 * 1000

/** `unit` 为空时的分组键，页面显示成「单位未知」，不会和真实单位相加。 */
const UNKNOWN_UNIT_KEY = '\u0000unknown-unit'

/** 「今日已签」只认这两个终态。 */
const CHECKIN_DONE_STATES: readonly string[] = ['SUCCESS', 'ALREADY']

/**
 * 当天已经试过、但不代表「签好了」的状态：允许「全部签到」再试一次。
 * NEEDS_HUMAN / DRIFT / 运行中的状态不在其中：那需要人先处理，不能盲目重发。
 */
const RETRYABLE_STATES: readonly string[] = ['FAILED', 'CANCELLED', 'EXPIRED']

export type LiveLookup = (account: Account) => boolean

export interface AccountClassifiers {
  /** 启用 + 已接入真实接口 + 非人工。 */
  isLive: LiveLookup
  /** 平台标注为仅人工（用于把「仅人工」和「未接入」分开说明）。 */
  isManualOnly?: (account: Account) => boolean
}

export interface AccountBuckets {
  /** 未归档账号总数（含停用）。 */
  total: number
  /** 已停用（enabled=false）。 */
  disabled: number
  /** 平台未接入真实接口（live_enabled=false）或当前不可写。 */
  notLive: number
  /** 平台仅人工。 */
  manualOnly: number
  /** 启用 + 已接入 + 非人工：可以做自动签到的那批。 */
  signable: Account[]
  /** signable 里还没登录的。 */
  needLogin: Account[]
  /** signable 里当前无资格/活动未开放的。 */
  ineligible: Account[]
  /** 今日真正可签到的账号（signable ∩ 已登录 ∩ 有资格）。 */
  checkinable: Account[]
}

export function bucketAccounts(accounts: Account[], classifiers: AccountClassifiers): AccountBuckets {
  const buckets: AccountBuckets = {
    total: accounts.length,
    disabled: 0,
    notLive: 0,
    manualOnly: 0,
    signable: [],
    needLogin: [],
    ineligible: [],
    checkinable: [],
  }
  for (const account of accounts) {
    if (!account.enabled) {
      buckets.disabled += 1
      continue
    }
    if (!classifiers.isLive(account)) {
      if (classifiers.isManualOnly?.(account)) buckets.manualOnly += 1
      else buckets.notLive += 1
      continue
    }
    buckets.signable.push(account)
    if (account.auth_status !== 'VALID') {
      buckets.needLogin.push(account)
      continue
    }
    if (account.eligibility === 'INELIGIBLE' || account.eligibility === 'INACTIVE') {
      buckets.ineligible.push(account)
      continue
    }
    buckets.checkinable.push(account)
  }
  return buckets
}

/** 「全部签到」要提交的账号：今天还没签、且没有正在跑/需要人工的任务。 */
export function claimableAccounts(
  buckets: AccountBuckets,
  checkinStateOf: (accountId: string) => string | null,
): Account[] {
  return buckets.checkinable.filter((account) => {
    const state = checkinStateOf(account.id)
    if (!state) return true
    if (CHECKIN_DONE_STATES.includes(state)) return false
    return RETRYABLE_STATES.includes(state)
  })
}

export interface UnitTotal {
  unit: string
  value: string
}

export interface BalanceTotals {
  /** 按单位分开的合计（含过期快照，过期数量见 staleCount）。 */
  totals: UnitTotal[]
  /** 其中新鲜的账号数。 */
  freshCount: number
  /** 快照过期、页面上已标注的账号数（同账号只算一次）。 */
  staleCount: number
  /** 账号已停用、未计入合计的数量。 */
  inactiveCount: number
  /** 从未取到额度（remaining 为空）的账号数。 */
  missingCount: number
  /** 最近一次观测时间。过期快照也参与取最大值，所以文案要写「最近一次读取（可能含过期快照）」。 */
  observedAt: string | null
}

export interface BalanceOptions {
  /** 允许计入合计的账号 ID（通常是启用的账号）；不传表示不按账号过滤。 */
  activeAccountIds?: ReadonlySet<string>
  /** 当前时间，用于判断快照是否已过期。 */
  now?: number
}

function isDecimal(value: string | null | undefined): value is string {
  return typeof value === 'string' && /^-?\d+(\.\d+)?$/.test(value.trim())
}

function isStale(item: BalanceView, now: number): boolean {
  if (item.stale) return true
  const observed = item.observed_at ? new Date(item.observed_at).getTime() : Number.NaN
  if (Number.isNaN(observed)) return false
  return now - observed > BALANCE_STALE_MS
}

export function summarizeBalances(items: BalanceView[], options: BalanceOptions = {}): BalanceTotals {
  const now = options.now ?? Date.now()
  const groups = new Map<string, string[]>()
  let freshCount = 0
  let staleCount = 0
  let inactiveCount = 0
  let missingCount = 0
  let observedTs = 0
  const staleSeen = new Set<string>()
  const inactiveSeen = new Set<string>()
  const missingSeen = new Set<string>()

  for (const item of items) {
    if (options.activeAccountIds && !options.activeAccountIds.has(item.account_id)) {
      if (!inactiveSeen.has(item.account_id)) {
        inactiveSeen.add(item.account_id)
        inactiveCount += 1
      }
      continue
    }
    if (!isDecimal(item.remaining)) {
      if (!missingSeen.has(item.account_id)) {
        missingSeen.add(item.account_id)
        missingCount += 1
      }
      continue
    }
    // 过期快照仍然计入（否则调度不刷新余额时，整张卡全天都是空的），
    // 但必须单独计数并在页面上标注，不能沉默地当成当前值。
    if (isStale(item, now)) {
      if (!staleSeen.has(item.account_id)) {
        staleSeen.add(item.account_id)
        staleCount += 1
      }
    } else {
      freshCount += 1
    }
    // unit 为空时单独成组（页面显示「单位未知」），绝不和真实单位混在一起加起来。
    const unit = item.unit || ''
    const groupKey = unit === '' ? UNKNOWN_UNIT_KEY : unit
    const list = groups.get(groupKey) ?? []
    list.push(item.remaining.trim())
    groups.set(groupKey, list)
    const observed = item.observed_at ? new Date(item.observed_at).getTime() : Number.NaN
    if (!Number.isNaN(observed) && observed > observedTs) observedTs = observed
  }

  const totals: UnitTotal[] = []
  for (const [groupKey, values] of groups) {
    const value = sumDecimals(values)
    // 内部用独立 key 分组，对外仍还原成空 unit，交给页面显示「单位未知」。
    if (value !== null) totals.push({ unit: groupKey === UNKNOWN_UNIT_KEY ? '' : groupKey, value })
  }
  totals.sort((a, b) => a.unit.localeCompare(b.unit))

  return {
    totals,
    freshCount,
    staleCount,
    inactiveCount,
    missingCount,
    observedAt: observedTs ? new Date(observedTs).toISOString() : null,
  }
}

export interface IncidentSplit {
  /** 还能定位到当前账号、需要处理的异常。 */
  actionable: Incident[]
  /** 来自已归档/已删除账号的历史异常：只提示，不计入待办与异常数。 */
  archived: Incident[]
}

export function splitIncidents(incidents: Incident[], accounts: Account[]): IncidentSplit {
  const ids = new Set(accounts.map((account) => account.id))
  const labels = new Set(accounts.map((account) => account.label))
  const actionable: Incident[] = []
  const archived: Incident[] = []
  for (const incident of incidents) {
    const matches = incident.account_id
      ? ids.has(incident.account_id)
      : incident.account_label
        ? labels.has(incident.account_label)
        : false
    if (matches) actionable.push(incident)
    else archived.push(incident)
  }
  return { actionable, archived }
}

export interface NextRunInfo {
  time: string
  date: string
  /** 相对提示，例如「约 4 小时后」。 */
  relative: string
  /** 后端给的调度时间已经过去（异常情况，需要提示而不是假装还有效）。 */
  overdue: boolean
}

export function describeNextRun(
  nextRunAt: string | null | undefined,
  timezone: string,
  now: number,
): NextRunInfo | null {
  if (!nextRunAt) return null
  const ts = new Date(nextRunAt).getTime()
  if (Number.isNaN(ts)) return null
  const diff = ts - now
  let relative: string
  let overdue = false
  if (diff <= 0) {
    overdue = true
    relative = '时间已过，等待重新调度'
  } else if (diff < 60_000) {
    relative = '不到 1 分钟后'
  } else if (diff < 3_600_000) {
    relative = `约 ${Math.ceil(diff / 60_000)} 分钟后`
  } else if (diff < 86_400_000) {
    relative = `约 ${Math.ceil(diff / 3_600_000)} 小时后`
  } else {
    relative = `约 ${Math.ceil(diff / 86_400_000)} 天后`
  }
  return {
    time: formatTime(nextRunAt, timezone),
    date: formatDate(nextRunAt, timezone),
    relative,
    overdue,
  }
}

/**
 * 历史数据里可能存着编码坏掉的文案：整串被当成 Latin-1 解码成了「ææå¤±æ」，
 * 或者原始字符在入库时就丢了变成「??-WorkBuddy-1」。这种串原样渲染既看不懂也不可信，
 * 判定为不可读，交给调用方给通用文案。
 *
 * 判据：出现连续 `?`（编码丢失的占位），或 Latin-1 补充区字符（U+0080–U+00FF）占比超过 30%
 * ——正常中文/英文文案几乎不含这一区；`café` 这类零星重音字符不会误判。
 */
export function readableText(value: string | null | undefined): string | null {
  if (!value) return null
  const text = value.trim()
  if (!text) return null
  // 整个串就是一个或几个问号（原始字符丢失后的占位），同样不可读。
  if (/^\?+\s*$/.test(text)) return null
  if (/\?{2,}/.test(text)) return null
  let suspicious = 0
  for (const char of text) {
    const code = char.codePointAt(0) ?? 0
    if (code === 0xfffd || (code >= 0x80 && code <= 0xff)) suspicious += 1
  }
  return suspicious / text.length > 0.3 ? null : text
}

const INCIDENT_FALLBACK_SUMMARY: Record<string, string> = {
  AUTH_REQUIRED: '授权失效，需要重新登录',
  NEEDS_HUMAN: '签到结果需要人工确认',
  DRIFT: '签到结果与实际账目对不上',
  EXPIRY: '额度数据已过期，需要重新获取',
}

/** 异常摘要的兜底：不可读（乱码/问号占位）时按异常类型给通用说明。 */
export function incidentSummaryText(kind: string, summary: string | null | undefined): string {
  return readableText(summary) ?? INCIDENT_FALLBACK_SUMMARY[kind] ?? '需要你处理，点开看详情'
}

/** 异常标题的兜底：账号名不可读时用平台名；连账号都关联不上就说明未知（已删除或归档）。 */
export function incidentLabelText(incident: Incident, platformName: string): string {
  const label = readableText(incident.account_label)
  if (label) return label
  return incident.account_id ? platformName : '未知账号（已删除或归档）'
}

/* ---------- 后端 summary 统计字段（schema 4 起稳定，字段缺失按缺失处理） ---------- */

/**
 * `summary.checkin` 是「已签 x/y」的唯一来源（审计裁定 G2）。字段已在 05:12 上线、
 * 05:26 重启后实测稳定；这里不再保留本地估算分支，字段缺失就返回 null（页面显示 —）。
 */
export interface SummaryCheckin {
  expected: number
  signed: number
  need_login: number
}

/** `summary.accounts`（M1）：卡片只展示总数、归档与停用。 */
export interface SummaryAccounts {
  total: number
  archived: number
  disabled: number
  enabled: number
}

function countOrNull(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null
}

function objectField(source: unknown, key: string): Record<string, unknown> | null {
  if (!source || typeof source !== 'object') return null
  const value = (source as Record<string, unknown>)[key]
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

/** 字段不全（或类型不对）一律返回 null，不再拿本地账号数据估一个数。 */
export function readCheckin(summary: unknown): SummaryCheckin | null {
  const raw = objectField(summary, 'checkin')
  if (!raw) return null
  const expected = countOrNull(raw.expected)
  const signed = countOrNull(raw.signed)
  if (expected === null || signed === null) return null
  return {
    expected,
    signed: Math.min(signed, expected),
    need_login: countOrNull(raw.need_login) ?? 0,
  }
}

/** 字段不全返回 null：卡片隐藏计数，不再回退 /accounts 自行汇总。 */
export function readAccounts(summary: unknown): SummaryAccounts | null {
  const raw = objectField(summary, 'accounts')
  if (!raw) return null
  const total = countOrNull(raw.total)
  const archived = countOrNull(raw.archived)
  const disabled = countOrNull(raw.disabled)
  if (total === null || archived === null || disabled === null) return null
  return {
    total,
    archived,
    disabled,
    enabled: countOrNull(raw.enabled) ?? total,
  }
}

/** `summary.generated_at`：缺失或非法返回 null，不退回本地收到响应的时刻。 */
export function readGeneratedAt(summary: unknown): string | null {
  if (!summary || typeof summary !== 'object') return null
  const value = (summary as Record<string, unknown>).generated_at
  if (typeof value !== 'string' || !value) return null
  const ts = Date.parse(value)
  return Number.isNaN(ts) ? null : new Date(ts).toISOString()
}

/** 账号卡副标题（后端计数版）：「共 X 个账号（另有 Y 个归档）」+ 停用说明。 */
export function accountCountsSubline(counts: SummaryAccounts): string {
  const archived = counts.archived > 0 ? `（另有 ${counts.archived} 个归档）` : ''
  const parts = [`共 ${counts.total} 个账号${archived}`]
  if (counts.disabled > 0) parts.push(`${counts.disabled} 个已停用`)
  return parts.join(' · ')
}
