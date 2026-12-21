import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createAuthSession, postBalance, postCheckin } from '@/api/endpoints'
import { setCsrfToken, setFetchImpl } from '@/api/client'

type FetchMock = ReturnType<typeof vi.fn>

let fetchMock: FetchMock

function jsonResponse(body: unknown) {
  return new Response(JSON.stringify(body), {
    status: 202,
    headers: { 'Content-Type': 'application/json' },
  })
}

beforeEach(() => {
  setCsrfToken('csrf-token-1')
  fetchMock = vi.fn().mockImplementation(async () => jsonResponse({ job_ids: [] }))
  setFetchImpl(fetchMock as unknown as typeof fetch)
})

afterEach(() => {
  setFetchImpl(null)
})

describe('真实任务请求', () => {
  it('签到请求固定 mode=LIVE，不接受调用方模式参数', async () => {
    await postCheckin(['acct-1'])
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/jobs/checkin')
    expect(init.method).toBe('POST')
    expect(init.body).toBe('{"account_ids":["acct-1"],"mode":"LIVE"}')
  })

  it('余额请求固定 mode=LIVE，不接受调用方模式参数', async () => {
    await postBalance(['acct-1', 'acct-2'])
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/jobs/balance')
    expect(init.method).toBe('POST')
    expect(init.body).toBe('{"account_ids":["acct-1","acct-2"],"mode":"LIVE"}')
  })

  it('登录会话按 M21 形状提交 method，DEVICE_CODE 不带空 payload', async () => {
    await createAuthSession('trae_cn', 'CN', 'DEVICE_CODE')
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/auth/sessions')
    expect(init.method).toBe('POST')
    expect(init.body).toBe('{"platform_id":"trae_cn","region":"CN","method":"DEVICE_CODE"}')

    await createAuthSession('minimax_cn', 'CN', 'DEVICE_CODE')
    const [, device] = fetchMock.mock.calls[1] as [string, RequestInit]
    expect(device.body).toBe('{"platform_id":"minimax_cn","region":"CN","method":"DEVICE_CODE"}')

    await createAuthSession('qoder_cn', 'CN', 'PAT', { pat: 'pat-1' })
    const [, second] = fetchMock.mock.calls[2] as [string, RequestInit]
    expect(second.body).toBe(
      '{"platform_id":"qoder_cn","region":"CN","method":"PAT","payload":{"pat":"pat-1"}}',
    )
  })

  it('已有账号重登录带 account_id，新建账号不带', async () => {
    await createAuthSession(
      'trae_cn',
      'CN',
      'IMPORT',
      { auth_json: '{"token":"x"}' },
      'acct-9',
    )
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/auth/sessions')
    expect(init.body).toBe(
      '{"platform_id":"trae_cn","region":"CN","account_id":"acct-9","method":"IMPORT","payload":{"auth_json":"{\\"token\\":\\"x\\"}"}}',
    )

    await createAuthSession('minimax_cn', 'CN', 'IMPORT', { auth_json: 'raw' })
    const [, second] = fetchMock.mock.calls[1] as [string, RequestInit]
    expect(second.body).not.toContain('account_id')
  })
})
