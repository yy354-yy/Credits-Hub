import { afterEach, describe, expect, it, vi } from 'vitest'
import { buildAccountVM, authStateOf, type AccountVmContext } from '../src/utils/accountVm'
import type { Account, AuthorizationStatus, BalanceView, Job, Platform, Schedule } from '../src/api/types'

const NOW = '2026-12-17T10:00:00Z'

function platform(overrides: Partial<Platform> = {}): Platform {
  return {
    platform_id: 'workbuddy_cn',
    display_name: 'WorkBuddy CN',
    region: 'CN',
    unit: 'workbuddy_credits',
    contract_version: 'v1',
    evidence: 'test',
    approval_ref: null,
    capabilities: ['BALANCE_READ', 'CHECKIN_STATUS', 'CHECKIN_CLAIM', 'VALIDATE'],
    live_enabled: true,
    manual_only: false,
    account_count: 1,
    disabled_reason: null,
    ...overrides,
  }
}

function account(overrides: Partial<Account> = {}): Account {
  return {
    id: 'acct-1',
    platform_id: 'workbuddy_cn',
    label: '个人账号',
    auth_status: 'VALID',
    eligibility: 'UNKNOWN',
    enabled: true,
    live_enabled: true,
    capabilities: ['BALANCE_READ', 'CHECKIN_CLAIM'],
    masked_subject: 'user-***a9b2',
    last_checked_at: NOW,
    created_at: NOW,
    updated_at: NOW,
    ...overrides,
  }
}

function balance(overrides: Partial<BalanceView> = {}): BalanceView {
  return {
    account_id: 'acct-1',
    platform_id: 'workbuddy_cn',
    unit: 'workbuddy_credits',
    remaining: '209',
    total: null,
    observed_at: NOW,
    completeness: 'EXACT',
    source: 'api',
    stale: false,
    buckets: [],
    ...overrides,
  }
}

function status(overrides: Partial<AuthorizationStatus> = {}): AuthorizationStatus {
  return {
    account_id: 'acct-1',
    auth_status: 'VALID',
    mode: 'CLI_AUTH',
    external_account: { masked_uid: '***a9b2', nickname: '小林' },
    expires_at: null,
    ...overrides,
  }
}

function schedule(overrides: Partial<Schedule> = {}): Schedule {
  return {
    account_id: 'acct-1',
    timezone: 'Asia/Shanghai',
    local_time: '09:00',
    fallback_time: null,
    window_start: '09:00',
    window_end: '11:00',
    enabled: true,
    next_run_at: '2026-12-18T01:00:00Z',
    ...overrides,
  }
}

function job(overrides: Partial<Job> = {}): Job {
  return {
    id: 'job-1',
    account_id: 'acct-1',
    platform_id: 'workbuddy_cn',
    account_label: '个人账号',
    operation: 'CHECKIN',
    business_date: '2026-12-17',
    mode: 'LIVE',
    source: 'MANUAL',
    state: 'SUCCESS',
    attempts: 1,
    due_at: NOW,
    deadline_at: NOW,
    created_at: NOW,
    updated_at: NOW,
    completed_at: NOW,
    error_code: null,
    trace_id: null,
    result: null,
    ...overrides,
  }
}

function context(overrides: Partial<AccountVmContext> = {}): AccountVmContext {
  return {
    platform: platform(),
    balances: [balance()],
    status: status(),
    job: null,
    schedule: schedule(),
    ...overrides,
  }
}

describe('authStateOf', () => {
  it('maps the five backend statuses without inventing states', () => {
    expect(authStateOf({ auth_status: 'VALID' })).toBe('ACTIVE')
    expect(authStateOf({ auth_status: 'UNCONFIGURED' })).toBe('UNBOUND')
    expect(authStateOf({ auth_status: 'REVIEW' })).toBe('VERIFYING')
    expect(authStateOf({ auth_status: 'EXPIRED' })).toBe('REAUTH_REQUIRED')
    expect(authStateOf({ auth_status: 'REVOKED' })).toBe('REAUTH_REQUIRED')
  })
})

describe('buildAccountVM', () => {
  it('keeps a real zero balance and exposes available actions', () => {
    const vm = buildAccountVM(account(), context({ balances: [balance({ remaining: '0' })] }))
    expect(vm.balances).toHaveLength(1)
    expect(vm.balances[0].amount).toBe('0')
    expect(vm.balances[0].unit).toBe('WorkBuddy credits')
    expect(vm.historical).toBe(false)
    expect(vm.canQueryBalance).toBe(true)
    expect(vm.canCheckin).toBe(true)
    expect(vm.canAuthorize).toBe(true)
    expect(vm.authLabel).toBe('已授权')
    expect(vm.authMode).toBe('CLI 登录态')
    expect(vm.identity).toBe('小林（***a9b2）')
  })

  it('shows the total when balances have no buckets', () => {
    const vm = buildAccountVM(
      account(),
      context({ balances: [balance({ remaining: '2200', total: '2200', source: 'LIVE', buckets: [] })] }),
    )
    expect(vm.balances).toHaveLength(1)
    expect(vm.balances[0].amount).toBe('2,200')
    expect(vm.balances[0].unit).toBe('WorkBuddy credits')
  })

  it('shows — rather than 0 when the backend has no snapshot', () => {
    const vm = buildAccountVM(account(), context({ balances: [] }))
    expect(vm.balances).toHaveLength(0)
    expect(vm.balanceObservedAt).toBeNull()
    expect(vm.historical).toBe(false)
  })

  it('marks an unbound account with historical balance and blocks writes', () => {
    const vm = buildAccountVM(
      account({ auth_status: 'UNCONFIGURED', masked_subject: null }),
      context({ status: null }),
    )
    expect(vm.authState).toBe('UNBOUND')
    expect(vm.authLabel).toBe('未授权，请登录')
    expect(vm.historical).toBe(true)
    expect(vm.canQueryBalance).toBe(false)
    expect(vm.balanceReason).toBe('未授权，无法查询余额')
    expect(vm.canCheckin).toBe(false)
    expect(vm.checkinReason).toBe('未授权，不会发起签到')
    expect(vm.authActionLabel).toBe('登录授权')
    expect(vm.identity).toBeNull()
  })

  it('turns expired credentials into re-authorization with attention', () => {
    const vm = buildAccountVM(
      account({ auth_status: 'EXPIRED' }),
      context({ status: status({ auth_status: 'EXPIRED' }) }),
    )
    expect(vm.authState).toBe('REAUTH_REQUIRED')
    expect(vm.authLabel).toBe('需重新授权')
    expect(vm.attention).toBe(true)
    expect(vm.authActionLabel).toBe('登录授权')
  })

  it('shows paused accounts without pretending they are active', () => {
    const vm = buildAccountVM(account({ enabled: false }), context())
    expect(vm.statusText).toBe('已停用')
    expect(vm.checkinLabel).toBe('已停用')
    expect(vm.canQueryBalance).toBe(false)
    expect(vm.balanceReason).toBe('账号已停用')
    expect(vm.canCheckin).toBe(false)
    expect(vm.checkinReason).toBe('账号已停用')
    expect(vm.scheduleLabel).toBe('已停用')
  })

  it('does not offer actions for platforms that are not live yet', () => {
    const other = platform({
      platform_id: 'minimax_cn',
      display_name: 'MiniMax Code CN',
      live_enabled: false,
      // 后端明确没有登录方式 → 登录入口也关掉；写操作仍按 live_enabled 关闭。
      login_methods: [],
    })
    const vm = buildAccountVM(
      account({ platform_id: 'minimax_cn', auth_status: 'UNCONFIGURED', masked_subject: null }),
      context({ platform: other, status: null }),
    )
    expect(vm.canAuthorize).toBe(false)
    expect(vm.authReason).toBe('该平台没有可用的登录方式')
    expect(vm.canCheckin).toBe(false)
    expect(vm.canQueryBalance).toBe(false)
  })

  it('does not offer authorization for manual-only platforms', () => {
    const manual = platform({ platform_id: 'manual_platform', manual_only: true, capabilities: ['MANUAL_ONLY'] })
    const vm = buildAccountVM(
      account({ platform_id: 'manual_platform' }),
      context({ platform: manual, status: null }),
    )
    expect(vm.manualOnly).toBe(true)
    expect(vm.canAuthorize).toBe(false)
    expect(vm.authReason).toBe('该平台仅人工，不提供授权会话')
    expect(vm.checkinLabel).toBe('不参与')
  })

  it('keeps different units separate and reports the earliest bucket expiry', () => {
    const vm = buildAccountVM(
      account(),
      context({
        balances: [
          balance({ unit: 'credits', remaining: '10' }),
          balance({ unit: 'usd', remaining: '2.5' }),
        ],
      }),
    )
    expect(vm.balances).toHaveLength(2)
    expect(vm.balances.map((line) => line.unit)).toEqual(['credits', 'usd'])
  })

  it('only reports a reward when the job result carries one', () => {
    const noReward = buildAccountVM(account(), context({ job: job() }))
    expect(noReward.rewardAmount).toBeNull()

    const withReward = buildAccountVM(
      account(),
      context({
        job: job({ result: { ...job().result!, reward: { amount: '15', unit: 'workbuddy_credits' } } }),
      }),
    )
    expect(withReward.rewardAmount).toBe('15')
    expect(withReward.rewardUnit).toBe('WorkBuddy credits')
  })

  it('keeps unknown schedule data as — instead of enabled', () => {
    const vm = buildAccountVM(account(), context({ schedule: null }))
    expect(vm.scheduleKnown).toBe(false)
    expect(vm.scheduleLabel).toBe('—')
    expect(vm.nextRunAt).toBeNull()
  })

  it('按平台能力显示/隐藏余额与签到，不靠账号个人字段', () => {
    const withBalance = buildAccountVM(account(), context())
    expect(withBalance.showBalance).toBe(true)
    expect(withBalance.showCheckin).toBe(true)

    const trae = buildAccountVM(
      account({ platform_id: 'trae_cn', capabilities: ['CHECKIN_CLAIM'] }),
      context({
        platform: platform({
          platform_id: 'trae_cn',
          capabilities: ['CHECKIN_STATUS', 'CHECKIN_CLAIM', 'VALIDATE'],
        }),
      }),
    )
    expect(trae.showBalance).toBe(false)
    expect(trae.showCheckin).toBe(true)
    expect(trae.canQueryBalance).toBe(false)

    const noCheckin = buildAccountVM(
      account(),
      context({
        platform: platform({ capabilities: ['BALANCE_READ', 'VALIDATE'] }),
      }),
    )
    expect(noCheckin.showCheckin).toBe(false)
    expect(noCheckin.showBalance).toBe(true)
  })

  describe('授权到期提示与自动续期', () => {
    afterEach(() => {
      vi.useRealTimers()
    })

    const zhimaPlatform = () =>
      platform({ platform_id: 'zhima_cn', display_name: '芝麻 Copilot', capabilities: ['VALIDATE'] })
    const zhimaAccount = (overrides: Partial<Account> = {}) =>
      account({ platform_id: 'zhima_cn', capabilities: ['VALIDATE'], ...overrides })

    it('短有效期但可自动续期：显示自动续期而不是人工登录告警', () => {
      vi.useFakeTimers()
      vi.setSystemTime(new Date('2026-12-22T10:00:00Z'))
      const vm = buildAccountVM(
        zhimaAccount(),
        context({
          platform: zhimaPlatform(),
          status: status({
            auto_refresh: true,
            expires_at: '2026-12-23T09:40:00Z',
          }),
        }),
      )
      expect(vm.authState).toBe('ACTIVE')
      expect(vm.authExpiry).toContain('自动续期')
      expect(vm.authExpiryTone).toBe('muted')
      expect(vm.attention).toBe(false)
    })

    it('刷新失败/凭据失效：保留需重新授权与异常提示', () => {
      vi.useFakeTimers()
      vi.setSystemTime(new Date('2026-12-22T10:00:00Z'))
      const vm = buildAccountVM(
        zhimaAccount({ auth_status: 'EXPIRED' }),
        context({
          platform: zhimaPlatform(),
          status: status({
            auth_status: 'EXPIRED',
            auto_refresh: false,
            expires_at: '2026-12-23T09:40:00Z',
            last_probe_result: {
              outcome: 'AUTH_REQUIRED',
              http_status: 401,
              safe_reason: '芝麻登录态续期失败，请重新用手机号登录',
            },
          }),
        }),
      )
      expect(vm.authState).toBe('REAUTH_REQUIRED')
      expect(vm.authLabel).toBe('需重新授权')
      expect(vm.attention).toBe(true)
      expect(vm.authExpiryTone).toBe('danger')
      expect(vm.authExpiry).toContain('失效')
      expect(vm.authHint).toContain('手机号')
    })

    it('不可自动续期：过期后必须重新登录', () => {
      vi.useFakeTimers()
      vi.setSystemTime(new Date('2026-12-22T10:00:00Z'))
      const vm = buildAccountVM(
        zhimaAccount({ auth_status: 'EXPIRED' }),
        context({
          platform: zhimaPlatform(),
          status: status({
            auth_status: 'EXPIRED',
            auto_refresh: false,
            expires_at: '2026-12-22T09:00:00Z',
          }),
        }),
      )
      expect(vm.authState).toBe('REAUTH_REQUIRED')
      expect(vm.attention).toBe(true)
      expect(vm.authExpiryTone).toBe('danger')
      expect(vm.authExpiry).toContain('请重新登录')
    })

    it('其他渠道未标记自动续期时保持原有临期警告', () => {
      vi.useFakeTimers()
      vi.setSystemTime(new Date('2026-12-22T10:00:00Z'))
      const vm = buildAccountVM(
        account({ platform_id: 'workbuddy_cn' }),
        context({
          platform: platform({ platform_id: 'workbuddy_cn' }),
          status: status({
            auto_refresh: false,
            expires_at: '2026-12-22T12:00:00Z',
          }),
        }),
      )
      expect(vm.authState).toBe('ACTIVE')
      expect(vm.authExpiryTone).toBe('warning')
      expect(vm.authExpiry).toContain('登录态将在约 2 小时后过期')
    })
  })
})
