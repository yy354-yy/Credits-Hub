import { describe, expect, it } from 'vitest'
import {
  accountMatches,
  authFilterToStatus,
  buildAccountQuery,
  hasClientOnlyFilter,
  normalizeLimit,
  planBatch,
  readAccountQuery,
  type AccountQueryState,
} from '../src/utils/accountFilters'
import type { AccountVM } from '../src/utils/accountVm'

function state(overrides: Partial<AccountQueryState> = {}): AccountQueryState {
  return {
    platform: '',
    auth: '',
    task: 'all',
    q: '',
    enabled: 'all',
    limit: 20,
    cursor: '',
    ...overrides,
  }
}

function vm(overrides: Partial<AccountVM> = {}): AccountVM {
  return {
    id: 'acct-1',
    platformId: 'workbuddy_cn',
    platformName: 'WorkBuddy CN',
    platformRegion: '中国区',
    platformUnit: 'WorkBuddy credits',
    label: '个人账号',
    identity: '小林（***a9b2）',
    authState: 'ACTIVE',
    authLabel: '已授权',
    authTone: 'success',
    authIcon: 'shield',
    authHint: null,
    authMode: 'CLI 登录态',
    authExpiry: null,
    authExpiryTone: 'muted',
    enabled: true,
    liveEnabled: false,
    manualOnly: false,
    statusText: null,
    balances: [],
    balanceObservedAt: null,
    balanceStale: false,
    historical: false,
    checkinLabel: '未执行',
    checkinTone: 'muted',
    checkinIcon: 'clock',
    checkinHint: null,
    checkinJobId: null,
    checkinJobState: null,
    rewardAmount: null,
    rewardUnit: null,
    scheduleKnown: true,
    scheduleEnabled: true,
    scheduleLabel: '开启',
    nextRunAt: null,
    lastSyncAt: null,
    earliestExpiry: null,
    canQueryBalance: true,
    balanceReason: '',
    canCheckin: true,
    checkinReason: '',
    canAuthorize: true,
    authReason: '',
    authActionLabel: '重新授权',
    attention: false,
    ...overrides,
  }
}

describe('readAccountQuery', () => {
  it('uses documented defaults and ignores unknown filter values', () => {
    expect(readAccountQuery({})).toEqual(state())
    expect(
      readAccountQuery({ platform: 'workbuddy_cn', auth: 'NOPE', task: 'bad', enabled: 'bad', limit: '99' }),
    ).toEqual(state({ platform: 'workbuddy_cn' }))
  })

  it('keeps valid filters and trims the search text', () => {
    expect(
      readAccountQuery({
        platform: 'workbuddy_cn',
        auth: 'VALID',
        task: 'attention',
        enabled: 'off',
        q: '  小林 ',
        limit: 50,
        cursor: 'abc',
      }),
    ).toEqual(
      state({
        platform: 'workbuddy_cn',
        auth: 'VALID',
        task: 'attention',
        enabled: 'off',
        q: '小林',
        limit: 50,
        cursor: 'abc',
      }),
    )
  })

  it('normalizes page size to the two backend-supported values', () => {
    expect(normalizeLimit(50)).toBe(50)
    expect(normalizeLimit('50')).toBe(50)
    expect(normalizeLimit(100)).toBe(20)
    expect(normalizeLimit(undefined)).toBe(20)
  })
})

describe('buildAccountQuery', () => {
  it('writes only non-default values', () => {
    expect(buildAccountQuery(state())).toEqual({})
    expect(
      buildAccountQuery(
        state({ platform: 'workbuddy_cn', auth: 'VALID', task: 'signed', q: '小林', enabled: 'on', limit: 50 }),
      ),
    ).toEqual({
      platform: 'workbuddy_cn',
      auth: 'VALID',
      task: 'signed',
      q: '小林',
      enabled: 'on',
      limit: '50',
    })
  })
})

describe('server/client filter boundaries', () => {
  it('maps only the authorization filter to a backend status parameter', () => {
    expect(authFilterToStatus('')).toBeUndefined()
    expect(authFilterToStatus('VALID')).toBe('VALID')
  })

  it('flags task, enabled and search as client-only', () => {
    expect(hasClientOnlyFilter(state())).toBe(false)
    expect(hasClientOnlyFilter(state({ task: 'signed' }))).toBe(true)
    expect(hasClientOnlyFilter(state({ enabled: 'off' }))).toBe(true)
    expect(hasClientOnlyFilter(state({ q: '小林' }))).toBe(true)
  })
})

describe('accountMatches', () => {
  it('matches nickname and masked identity case-insensitively', () => {
    expect(accountMatches(vm(), state({ q: '个人' }))).toBe(true)
    expect(accountMatches(vm(), state({ q: '***A9B2' }))).toBe(true)
    expect(accountMatches(vm(), state({ q: 'nothing' }))).toBe(false)
  })

  it('filters by enabled state', () => {
    expect(accountMatches(vm({ enabled: false }), state({ enabled: 'off' }))).toBe(true)
    expect(accountMatches(vm({ enabled: false }), state({ enabled: 'on' }))).toBe(false)
    expect(accountMatches(vm(), state({ enabled: 'on' }))).toBe(true)
  })

  it('maps task filters to the confirmed check-in job state', () => {
    expect(accountMatches(vm({ checkinJobState: 'SUCCESS' }), state({ task: 'signed' }))).toBe(true)
    expect(accountMatches(vm({ checkinJobState: 'ALREADY' }), state({ task: 'signed' }))).toBe(true)
    expect(accountMatches(vm({ checkinJobState: 'RUNNING' }), state({ task: 'pending' }))).toBe(true)
    expect(accountMatches(vm({ checkinJobState: null }), state({ task: 'unchecked' }))).toBe(true)
  })

  it('treats re-auth and hard job failures as needing attention', () => {
    expect(accountMatches(vm({ authState: 'REAUTH_REQUIRED' }), state({ task: 'attention' }))).toBe(true)
    expect(accountMatches(vm({ checkinJobState: 'NEEDS_HUMAN' }), state({ task: 'attention' }))).toBe(true)
    expect(accountMatches(vm({ checkinJobState: 'FAILED' }), state({ task: 'attention' }))).toBe(true)
    expect(accountMatches(vm(), state({ task: 'attention' }))).toBe(false)
  })
})

describe('planBatch', () => {
  it('separates executable accounts from skipped ones with backend reasons', () => {
    const ready = vm({ id: 'ready' })
    const disabled = vm({ id: 'disabled', canQueryBalance: false, balanceReason: '账号已停用' })
    const unbound = vm({ id: 'unbound', canCheckin: false, checkinReason: '未授权，不会发起签到' })

    const balancePlan = planBatch([ready, disabled], 'balance')
    expect(balancePlan.ready.map((item) => item.id)).toEqual(['ready'])
    expect(balancePlan.skipped).toEqual([{ account: disabled, reason: '账号已停用' }])

    const checkinPlan = planBatch([ready, unbound], 'checkin')
    expect(checkinPlan.ready.map((item) => item.id)).toEqual(['ready'])
    expect(checkinPlan.skipped).toEqual([{ account: unbound, reason: '未授权，不会发起签到' }])
  })
})
