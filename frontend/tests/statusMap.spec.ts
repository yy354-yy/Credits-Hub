import { describe, expect, it } from 'vitest'
import {
  bindingState,
  buildProviderCard,
  isForwardablePlatform,
  providerAvailability,
  providerAvailabilityMeta,
  providerInitial,
  regionLabel,
  supportsBalance,
  supportsCheckin,
  supportsCheckinClaim,
} from '@/utils/statusMap'
import type { Account, AuthorizationStatus, Capability, Job, Platform } from '@/api/types'

function platform(overrides: Partial<Platform> = {}): Platform {
  return {
    platform_id: 'test_cn',
    display_name: '测试平台',
    region: 'CN',
    unit: '积分',
    contract_version: '1.0',
    evidence: 'SYNTHETIC',
    approval_ref: null,
    capabilities: ['CHECKIN_STATUS', 'CHECKIN_CLAIM', 'BALANCE_READ'] as Capability[],
    live_enabled: true,
    manual_only: false,
    account_count: 0,
    disabled_reason: null,
    ...overrides,
  }
}

function account(overrides: Partial<Account> = {}): Account {
  return {
    id: 'acc-1',
    platform_id: 'test_cn',
    label: '测试账号',
    auth_status: 'VALID',
    eligibility: 'ELIGIBLE',
    enabled: true,
    live_enabled: true,
    capabilities: ['CHECKIN_CLAIM', 'BALANCE_READ'] as Capability[],
    masked_subject: 'de***01',
    last_checked_at: null,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

function job(overrides: Partial<Job> = {}): Job {
  return {
    id: 'job-1',
    platform_id: 'test_cn',
    account_id: 'acc-1',
    account_label: '测试账号',
    operation: 'CHECKIN',
    mode: 'LIVE',
    state: 'SUCCESS',
    source: 'MANUAL',
    scheduled_for: null,
    created_at: '2026-12-17T00:00:00Z',
    started_at: null,
    finished_at: null,
    result: null,
    error: null,
    ...overrides,
  } as Job
}

describe('isForwardablePlatform', () => {
  it('以后端 forwardable / category 为准', () => {
    expect(isForwardablePlatform(platform({ forwardable: true }))).toBe(true)
    expect(isForwardablePlatform(platform({ forwardable: false, category: 'forwardable' }))).toBe(false)
    expect(isForwardablePlatform(platform({ category: 'forwardable' }))).toBe(true)
    expect(isForwardablePlatform(platform({ category: 'checkin_only' }))).toBe(false)
    expect(isForwardablePlatform(platform())).toBe(false)
  })
})

describe('providerAvailability', () => {
  it('仅人工平台视为尚未接入', () => {
    const value = platform({ capabilities: ['MANUAL_ONLY'], manual_only: true })
    expect(providerAvailability(value)).toBe('NOT_IMPLEMENTED')
    expect(providerAvailabilityMeta(value).label).toBe('尚未接入')
    expect(supportsCheckin(value)).toBe(false)
    expect(supportsCheckinClaim(value)).toBe(false)
    expect(supportsBalance(value)).toBe(false)
  })

  it('manual_only 平台即使声明了自动能力也仍是尚未接入', () => {
    const value = platform({ capabilities: ['BALANCE_READ'], manual_only: true })
    expect(providerAvailability(value)).toBe('NOT_IMPLEMENTED')
    expect(supportsBalance(value)).toBe(false)
  })

  it('live_enabled=false 的平台一律显示尚未接入且不可触发', () => {
    const value = platform({ live_enabled: false })
    expect(providerAvailability(value)).toBe('NOT_IMPLEMENTED')
    expect(providerAvailabilityMeta(value).label).toBe('尚未接入')
    expect(supportsCheckin(value)).toBe(false)
    expect(supportsCheckinClaim(value)).toBe(false)
    expect(supportsBalance(value)).toBe(false)
  })

  it('live_enabled=true 且非人工时才是已接入', () => {
    expect(providerAvailability(platform({ live_enabled: true }))).toBe('AVAILABLE')
  })

  it('capabilities=[] 一律视为尚未接入，即使 live_enabled 误置为真', () => {
    const value = platform({ live_enabled: true, capabilities: [] })
    expect(providerAvailability(value)).toBe('NOT_IMPLEMENTED')
    expect(providerAvailabilityMeta(value).label).toBe('尚未接入')
    expect(supportsCheckin(value)).toBe(false)
    expect(supportsCheckinClaim(value)).toBe(false)
    expect(supportsBalance(value)).toBe(false)
  })
})

describe('bindingState', () => {
  it('没有账号是待绑定', () => {
    expect(bindingState([])).toBe('NO_ACCOUNTS')
  })

  it('授权过期或撤销视为需处理', () => {
    expect(bindingState([account({ auth_status: 'EXPIRED' })])).toBe('NEEDS_ATTENTION')
    expect(bindingState([account({ auth_status: 'REVOKED' })])).toBe('NEEDS_ATTENTION')
  })

  it('只有正常账号才是已绑定', () => {
    expect(bindingState([account(), account({ id: 'acc-2' })])).toBe('HAS_ACCOUNTS')
  })
})

describe('buildProviderCard', () => {
  it('卡片上「仅人工记账」与「尚未接入」分开，依据 manual_only / MANUAL_ONLY', () => {
    const manual = buildProviderCard(
      platform({ capabilities: ['MANUAL_ONLY'], manual_only: true, live_enabled: false }),
      [],
      new Map(),
      {},
    )
    expect(manual.primaryState.label).toBe('仅人工记账')
    // 只靠 capabilities 里的 MANUAL_ONLY 也能识别，不写死平台 id。
    const manualByCapability = buildProviderCard(
      platform({ platform_id: 'qwen_cn', capabilities: ['MANUAL_ONLY'], manual_only: false, live_enabled: false }),
      [],
      new Map(),
      {},
    )
    expect(manualByCapability.primaryState.label).toBe('仅人工记账')
    const notIntegrated = buildProviderCard(
      platform({ capabilities: [], live_enabled: false }),
      [],
      new Map(),
      {},
    )
    expect(notIntegrated.primaryState.label).toBe('尚未接入')
    // 详情页用的 availabilityMeta 文案保持「尚未接入」。
    expect(manual.availabilityMeta.label).toBe('尚未接入')
  })

  it('账号总数用后端数量，今日签到只认 SUCCESS/ALREADY', () => {
    const checkin = new Map<string, Job>([
      ['acc-1', job({ state: 'SUCCESS' })],
      ['acc-2', job({ id: 'job-2', account_id: 'acc-2', account_label: '二号', state: 'FAILED' })],
    ])
    const card = buildProviderCard(
      platform({ account_count: 5 }),
      [account(), account({ id: 'acc-2', label: '二号' })],
      checkin,
      {},
    )
    expect(card.accountCount).toBe(5)
    expect(card.signedToday).toBe(1)
    expect(card.attentionCount).toBe(1)
    expect(card.primaryState.label).toBe('已绑定')
  })

  it('没有授权数据时不编造授权方式', () => {
    const statuses: Record<string, AuthorizationStatus> = {}
    const card = buildProviderCard(platform(), [account()], new Map(), statuses)
    expect(card.authModes).toEqual([])
  })

  it('未知授权方式不编造展示文案', () => {
    const statuses: Record<string, AuthorizationStatus> = {
      'acc-1': {
        account_id: 'acc-1',
        mode: 'LEGACY_TOKEN',
        authorized: true,
        expires_at: null,
        last_validated_at: null,
        detail: null,
      } as unknown as AuthorizationStatus,
    }
    expect(buildProviderCard(platform(), [account()], new Map(), statuses).authModes).toEqual([])
  })
})

describe('展示辅助', () => {
  it('首字母/区域在缺失时给中性值', () => {
    expect(providerInitial('Trae CN')).toBe('T')
    expect(providerInitial('   ')).toBe('?')
    expect(regionLabel(null)).toBe('区域未知')
    expect(regionLabel('CN')).toBe('国内版')
    expect(regionLabel('GLOBAL')).toBe('国际版')
    expect(regionLabel('APAC')).toBe('APAC')
  })
})
