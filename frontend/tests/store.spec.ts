import { afterEach, describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { setFetchImpl } from '@/api/client'
import { useAccountsStore } from '@/stores/accounts'
import type { Account } from '@/api/types'

function account(overrides: Partial<Account> = {}): Account {
  return {
    id: 'acct-workbuddy-1',
    platform_id: 'workbuddy_cn',
    label: 'WorkBuddy 1',
    auth_status: 'VALID',
    eligibility: 'ELIGIBLE',
    enabled: true,
    live_enabled: false,
    capabilities: ['VALIDATE'],
    masked_subject: 'sub_wor…1c',
    last_checked_at: null,
    created_at: '2026-12-15T00:00:00Z',
    updated_at: '2026-12-15T00:00:00Z',
    ...overrides,
  }
}

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/problem+json' },
  })
}

afterEach(() => {
  setFetchImpl(null)
})

describe('账号 store 的授权状态降级', () => {
  it('状态端点 404 时静默降级，不写 error、不崩溃', async () => {
    setActivePinia(createPinia())
    const store = useAccountsStore()
    store.items = [account()]

    setFetchImpl(async (input) => {
      const url = String(input)
      if (url.endsWith('/accounts/acct-workbuddy-1/authorization/status')) {
        return jsonResponse(404, { code: 'NOT_FOUND', message: '未实现' })
      }
      return jsonResponse(200, {})
    })

    await store.loadStatuses(true)
    expect(store.statusesUnavailable).toBe(true)
    expect(store.statuses).toEqual({})
    expect(store.error).toBeNull()
  })

  it('状态端点可用时保存 mode/外部账号/到期，并忽略未知 mode', async () => {
    setActivePinia(createPinia())
    const store = useAccountsStore()
    store.items = [account()]

    setFetchImpl(async () =>
      jsonResponse(200, {
        account_id: 'acct-workbuddy-1',
        auth_status: 'VALID',
        mode: 'CLI_AUTH',
        external_account: { masked_uid: 'wb_…7c', nickname: '测试-Buddy' },
        expires_at: '2027-01-01T00:00:00Z',
      }),
    )

    await store.loadStatuses(true)
    expect(store.statusesUnavailable).toBe(false)
    expect(store.statuses['acct-workbuddy-1']?.mode).toBe('CLI_AUTH')
    expect(store.statuses['acct-workbuddy-1']?.external_account?.masked_uid).toBe('wb_…7c')
    expect(store.error).toBeNull()
  })
})
