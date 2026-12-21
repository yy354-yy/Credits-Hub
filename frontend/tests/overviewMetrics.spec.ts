import { describe, expect, it } from 'vitest'
import type { Account, BalanceView, Incident } from '@/api/types'
import {
  BALANCE_STALE_MS,
  accountCountsSubline,
  bucketAccounts,
  claimableAccounts,
  describeNextRun,
  incidentLabelText,
  incidentSummaryText,
  readableText,
  readAccounts,
  readCheckin,
  readGeneratedAt,
  splitIncidents,
  summarizeBalances,
} from '@/components/overview/overviewMetrics'

let seq = 0
function account(over: Partial<Account> = {}): Account {
  seq += 1
  return {
    id: over.id ?? `acct-${seq}`,
    platform_id: over.platform_id ?? 'workbuddy_cn',
    label: over.label ?? `账号-${seq}`,
    auth_status: over.auth_status ?? 'VALID',
    eligibility: over.eligibility ?? 'ELIGIBLE',
    enabled: over.enabled ?? true,
    live_enabled: over.live_enabled ?? true,
    capabilities: [],
    masked_subject: null,
    last_checked_at: null,
    created_at: '2026-12-16T00:00:00Z',
    updated_at: '2026-12-16T00:00:00Z',
  }
}

function balance(over: Partial<BalanceView> = {}): BalanceView {
  return {
    account_id: over.account_id ?? `acct-${seq}`,
    platform_id: over.platform_id ?? 'workbuddy_cn',
    unit: over.unit ?? 'workbuddy_credits',
    remaining: 'remaining' in over ? (over.remaining ?? null) : '100',
    total: over.total ?? '100',
    observed_at: over.observed_at ?? '2026-12-17T03:59:00Z',
    completeness: over.completeness ?? 'EXACT',
    source: over.source ?? 'LIVE',
    stale: over.stale ?? false,
    buckets: over.buckets ?? [],
  }
}

const alwaysLive = () => true

describe('账号分组：总账号数、停用、未接入、待登录', () => {
  it('停用账号计入总数但不算可签到', () => {
    const buckets = bucketAccounts(
      [account({ id: 'a', enabled: false }), account({ id: 'b' })],
      { isLive: alwaysLive },
    )
    expect(buckets.total).toBe(2)
    expect(buckets.disabled).toBe(1)
    expect(buckets.signable.map((item) => item.id)).toEqual(['b'])
    expect(buckets.checkinable.map((item) => item.id)).toEqual(['b'])
  })

  it('未登录 / 无资格 / 仅人工 / 未接入都不进分母', () => {
    const buckets = bucketAccounts(
      [
        account({ id: 'valid', label: '有效' }),
        account({ id: 'expired', auth_status: 'EXPIRED' }),
        account({ id: 'ineligible', eligibility: 'INELIGIBLE' }),
        account({ id: 'inactive', eligibility: 'INACTIVE' }),
        account({ id: 'manual', platform_id: 'manual_only' }),
        account({ id: 'offline', platform_id: 'offline' }),
      ],
      {
        isLive: (item) => item.platform_id !== 'manual_only' && item.platform_id !== 'offline',
        isManualOnly: (item) => item.platform_id === 'manual_only',
      },
    )
    expect(buckets.total).toBe(6)
    expect(buckets.manualOnly).toBe(1)
    expect(buckets.notLive).toBe(1)
    expect(buckets.needLogin.map((item) => item.id)).toEqual(['expired'])
    expect(buckets.ineligible.map((item) => item.id)).toEqual(['ineligible', 'inactive'])
    expect(buckets.checkinable.map((item) => item.id)).toEqual(['valid'])
  })
})

describe('全部签到：只提交今天还没签的', () => {
  const buckets = bucketAccounts(
    [
      account({ id: 'fresh' }),
      account({ id: 'done' }),
      account({ id: 'running' }),
      account({ id: 'wait' }),
      account({ id: 'failed' }),
      account({ id: 'cancelled' }),
      account({ id: 'human' }),
    ],
    { isLive: alwaysLive },
  )

  it('没有任务、失败、取消可以重试；成功、运行中、等窗口、需人工不重发', () => {
    const states: Record<string, string> = {
      done: 'SUCCESS',
      running: 'RUNNING',
      wait: 'WAIT_WINDOW',
      failed: 'FAILED',
      cancelled: 'CANCELLED',
      human: 'NEEDS_HUMAN',
    }
    const ids = claimableAccounts(buckets, (id) => states[id] ?? null).map((item) => item.id)
    expect(ids).toEqual(['fresh', 'failed', 'cancelled'])
  })
})

describe('余额合计口径', () => {
  const now = Date.parse('2026-12-17T04:00:00Z')

  it('同单位相加、不同单位分开，不跨单位求和', () => {
    const summary = summarizeBalances(
      [
        balance({ account_id: 'a', unit: 'workbuddy_credits', remaining: '2100' }),
        balance({ account_id: 'b', unit: 'workbuddy_credits', remaining: '2300' }),
        balance({ account_id: 'c', unit: 'trae_credits', remaining: '50' }),
      ],
      { now },
    )
    expect(summary.totals).toEqual([
      { unit: 'trae_credits', value: '50' },
      { unit: 'workbuddy_credits', value: '4400' },
    ])
    expect(summary.freshCount).toBe(3)
  })

  it('0 是合法余额，与「未获取」区分', () => {
    const summary = summarizeBalances(
      [
        balance({ account_id: 'zero', remaining: '0' }),
        balance({ account_id: 'missing', remaining: null }),
      ],
      { now },
    )
    expect(summary.totals).toEqual([{ unit: 'workbuddy_credits', value: '0' }])
    expect(summary.missingCount).toBe(1)
    expect(summary.freshCount).toBe(1)
  })

  it('过期快照仍计入合计，但必须单独计数标注', () => {
    const summary = summarizeBalances(
      [
        balance({ account_id: 'fresh', remaining: '100', observed_at: '2026-12-17T03:59:00Z' }),
        balance({ account_id: 'stale', remaining: '999', stale: true }),
      ],
      { now },
    )
    expect(summary.totals).toEqual([{ unit: 'workbuddy_credits', value: '1099' }])
    expect(summary.freshCount).toBe(1)
    expect(summary.staleCount).toBe(1)
  })

  it('服务端没标 stale 但已超过 15 分钟，也按过期计数', () => {
    const old = new Date(now - BALANCE_STALE_MS - 1000).toISOString()
    const summary = summarizeBalances(
      [balance({ account_id: 'old', remaining: '500', observed_at: old })],
      { now },
    )
    expect(summary.totals).toEqual([{ unit: 'workbuddy_credits', value: '500' }])
    expect(summary.freshCount).toBe(0)
    expect(summary.staleCount).toBe(1)
  })

  it('停用账号的余额不计入「可领」合计', () => {
    const summary = summarizeBalances(
      [
        balance({ account_id: 'active', remaining: '100' }),
        balance({ account_id: 'disabled', remaining: '900' }),
      ],
      { now, activeAccountIds: new Set(['active']) },
    )
    expect(summary.totals).toEqual([{ unit: 'workbuddy_credits', value: '100' }])
    expect(summary.inactiveCount).toBe(1)
  })

  it('没有余额数据时不返回 0', () => {
    const summary = summarizeBalances([], { now })
    expect(summary.totals).toEqual([])
    expect(summary.observedAt).toBeNull()
  })

  it('观测时间取最近一次（含过期快照）', () => {
    const summary = summarizeBalances(
      [
        balance({ account_id: 'a', observed_at: '2026-12-17T03:58:00Z' }),
        balance({ account_id: 'b', observed_at: '2026-12-17T03:59:30Z' }),
        balance({ account_id: 'c', observed_at: '2026-12-17T03:59:50Z', stale: true }),
      ],
      { now },
    )
    // 03:59:50 那条已过期，但仍参与取最大值；文案因此要写「可能含过期快照」。
    expect(summary.observedAt).toBe('2026-12-17T03:59:50.000Z')
    expect(summary.staleCount).toBe(1)
  })

  it('unit 为空的单独成组，不和真实单位相加', () => {
    const summary = summarizeBalances(
      [
        balance({ account_id: 'a', unit: 'workbuddy_credits', remaining: '100' }),
        balance({ account_id: 'b', unit: '', remaining: '7' }),
      ],
      { now },
    )
    expect(summary.totals).toEqual([
      { unit: '', value: '7' },
      { unit: 'workbuddy_credits', value: '100' },
    ])
  })
})

describe('最近异常：已归档账号的历史异常不算待办', () => {
  const accounts = [account({ id: 'acct-live', label: '在用账号' })]
  const base: Incident = {
    id: 'inc-1',
    kind: 'AUTH_REQUIRED',
    platform_id: 'workbuddy_cn',
    account_id: null,
    account_label: '在用账号',
    summary: '授权失效',
    created_at: new Date().toISOString(),
  }

  it('能按账号 ID 或账号名对上当前账号的才算待办', () => {
    const split = splitIncidents(
      [
        base,
        { ...base, id: 'inc-2', account_id: 'acct-live', account_label: null },
        { ...base, id: 'inc-3', account_label: '??-WorkBuddy-1' },
      ],
      accounts,
    )
    expect(split.actionable.map((item) => item.id)).toEqual(['inc-1', 'inc-2'])
    expect(split.archived.map((item) => item.id)).toEqual(['inc-3'])
  })
})

describe('下次自动执行', () => {
  const now = Date.parse('2026-12-16T20:00:00Z')

  it('按业务时区显示时间并给相对提示', () => {
    const info = describeNextRun('2026-12-17T00:00:00Z', 'Asia/Shanghai', now)
    expect(info).not.toBeNull()
    expect(info?.time).toBe('08:00')
    expect(info?.date).toBe('2026-12-17')
    expect(info?.relative).toBe('约 4 小时后')
    expect(info?.overdue).toBe(false)
  })

  it('分钟级与过期时间', () => {
    expect(describeNextRun('2026-12-16T20:10:00Z', 'Asia/Shanghai', now)?.relative).toBe('约 10 分钟后')
    const overdue = describeNextRun('2026-12-16T19:00:00Z', 'Asia/Shanghai', now)
    expect(overdue?.overdue).toBe(true)
    expect(overdue?.relative).toBe('时间已过，等待重新调度')
  })

  it('空值和非法值不渲染', () => {
    expect(describeNextRun(null, 'Asia/Shanghai', now)).toBeNull()
    expect(describeNextRun('not-a-date', 'Asia/Shanghai', now)).toBeNull()
  })
})

describe('后端统计字段（schema 4，字段缺失按缺失处理）', () => {

function incident(over: Partial<Incident> = {}): Incident {
  return {
    id: over.id ?? `inc-${seq}`,
    kind: over.kind ?? 'AUTH_REQUIRED',
    platform_id: over.platform_id ?? 'workbuddy_cn',
    account_id: over.account_id ?? null,
    account_label: over.account_label ?? null,
    summary: over.summary ?? '授权失效，需要重新授权',
    created_at: over.created_at ?? '2026-12-16T14:03:37Z',
  }
}

describe('历史坏文案兜底', () => {
  it('正常中文/英文原样返回', () => {
    expect(readableText('授权失效，需要重新授权')).toBe('授权失效，需要重新授权')
    expect(readableText('Café au lait')).toBe('Café au lait')
    expect(readableText('  ')).toBeNull()
    expect(readableText(null)).toBeNull()
  })

  it('Latin-1 乱码与问号占位判为不可读', () => {
    expect(readableText('ææå¤±æï¼éè¦éæ°ææ')).toBeNull()
    expect(readableText('??-WorkBuddy-1')).toBeNull()
    expect(readableText('?')).toBeNull()
    expect(readableText('??? ')).toBeNull()
  })

  it('异常摘要不可读时按类型给通用文案', () => {
    expect(incidentSummaryText('AUTH_REQUIRED', 'ææå¤±æï¼éè¦éæ°ææ')).toBe('授权失效，需要重新登录')
    expect(incidentSummaryText('DRIFT', null)).toBe('签到结果与实际账目对不上')
    expect(incidentSummaryText('AUTH_REQUIRED', '站点提示授权已过期')).toBe('站点提示授权已过期')
    expect(incidentSummaryText('SOMETHING_NEW', '??')).toBe('需要你处理，点开看详情')
  })

  it('异常标题不可读时退到平台名或「未知账号」', () => {
    const archived = incident({ account_label: '??-WorkBuddy-1', account_id: null })
    expect(incidentLabelText(archived, 'WorkBuddy')).toBe('未知账号（已删除或归档）')
    const blank = incident({ account_label: null, account_id: null })
    expect(incidentLabelText(blank, 'WorkBuddy')).toBe('未知账号（已删除或归档）')
    const live = incident({ account_label: 'ææå¤±æ', account_id: 'acct-1' })
    expect(incidentLabelText(live, 'WorkBuddy 中国')).toBe('WorkBuddy 中国')
    const normal = incident({ account_label: 'YY-微信账号' })
    expect(incidentLabelText(normal, 'WorkBuddy')).toBe('YY-微信账号')
  })
})

describe('后端统计字段（schema 4，字段缺失按缺失处理）', () => {
  it('checkin 字段不全时返回 null（页面显示 —），不再本地估算', () => {
    expect(readCheckin({})).toBeNull()
    expect(readCheckin({ checkin: { expected: 2 } })).toBeNull()
    expect(readCheckin(null)).toBeNull()
    // 旧字段名 checked 不再兼容。
    expect(readCheckin({ checkin: { expected: 5, checked: 2 } })).toBeNull()
  })

  it('读取 checkin 计数', () => {
    expect(readCheckin({ checkin: { expected: 5, signed: 2, need_login: 1 } })).toEqual({
      expected: 5,
      signed: 2,
      need_login: 1,
    })
    expect(readCheckin({ checkin: { expected: 5, signed: 9 } })?.signed).toBe(5)
    expect(readCheckin({ checkin: { expected: -1, signed: 0 } })).toBeNull()
  })

  it('generated_at 可读则用，坏值忽略', () => {
    expect(readGeneratedAt({ generated_at: '2026-12-17T04:00:30Z' })).toBe('2026-12-17T04:00:30.000Z')
    expect(readGeneratedAt({ generated_at: 'not-a-date' })).toBeNull()
    expect(readGeneratedAt({})).toBeNull()
    expect(readGeneratedAt(null)).toBeNull()
  })

  it('accounts 字段不全时返回 null，不再回退 /accounts 汇总', () => {
    expect(readAccounts({})).toBeNull()
    expect(readAccounts(null)).toBeNull()
    expect(readAccounts({ accounts: { total: 2, active: 3, archived: 16, enabled: 2 } })).toBeNull()
  })

  it('读取账号总数并显示归档数', () => {
    expect(
      readAccounts({
        accounts: { total: 2, enabled: 2, archived: 16, all: 18, live: 2, scheduled: 2, disabled: 0 },
      }),
    ).toEqual({ total: 2, archived: 16, disabled: 0, enabled: 2 })
    expect(accountCountsSubline({ total: 2, archived: 16, disabled: 1, enabled: 2 }))
      .toBe('共 2 个账号（另有 16 个归档） · 1 个已停用')
    expect(accountCountsSubline({ total: 2, archived: 16, disabled: 0, enabled: 2 }))
      .toBe('共 2 个账号（另有 16 个归档）')
  })
})})
