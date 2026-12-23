import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  createAnnouncement,
  createAuthSession,
  createGatewayKey,
  createNotificationChannel,
  deleteAnnouncement,
  deleteNotificationChannel,
  getAccounts,
  getActiveAnnouncements,
  getAnnouncements,
  getGatewayKeyAccounts,
  getNotificationChannels,
  offlineAnnouncement,
  postBalance,
  postCheckin,
  publishAnnouncement,
  testNotificationChannel,
  updateAnnouncement,
  updateGatewayKey,
  updateNotificationChannel,
} from '@/api/endpoints'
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

  it('账号列表可按供应商分组请求 group_by=platform', async () => {
    await getAccounts({ platform: 'trae_cn', groupBy: 'platform', limit: 20 })
    const [url] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/accounts?platform=trae_cn&limit=20&group_by=platform')
  })

  it('公告接口路径与动作符合契约', async () => {
    await getActiveAnnouncements()
    await getAnnouncements({ status: 'draft', page: 2, page_size: 20 })
    await createAnnouncement({ title: '维护', body: '正文' })
    await updateAnnouncement('a-1', { pinned: true })
    await publishAnnouncement('a-1')
    await offlineAnnouncement('a-1')
    await deleteAnnouncement('a-1')
    const calls = fetchMock.mock.calls as [string, RequestInit][]
    expect(calls.map(([url]) => url)).toEqual([
      '/api/v1/announcements/active',
      '/api/v1/announcements?status=draft&page=2&page_size=20',
      '/api/v1/announcements',
      '/api/v1/announcements/a-1',
      '/api/v1/announcements/a-1/publish',
      '/api/v1/announcements/a-1/offline',
      '/api/v1/announcements/a-1',
    ])
    expect(calls.map(([, init]) => init.method)).toEqual([
      'GET',
      'GET',
      'POST',
      'PUT',
      'POST',
      'POST',
      'DELETE',
    ])
  })

  it('通知渠道接口路径与动作符合契约', async () => {
    await getNotificationChannels()
    await createNotificationChannel({
      channel: 'feishu',
      name: '运维群',
      config: { webhook_url: 'https://open.feishu.cn/hook/x' },
      events: ['checkin.failed'],
    })
    await updateNotificationChannel(7, { enabled: false })
    await testNotificationChannel(7)
    await deleteNotificationChannel(7)
    const calls = fetchMock.mock.calls as [string, RequestInit][]
    expect(calls.map(([url]) => url)).toEqual([
      '/api/v1/notifications/channels',
      '/api/v1/notifications/channels',
      '/api/v1/notifications/channels/7',
      '/api/v1/notifications/channels/7/test',
      '/api/v1/notifications/channels/7',
    ])
    expect(calls.map(([, init]) => init.method)).toEqual(['GET', 'POST', 'PUT', 'POST', 'DELETE'])
  })

  it('网关 Key 创建/编辑提交 account_ids，可选账号按渠道过滤', async () => {
    await createGatewayKey({
      name: 'Claude Code',
      channels: ['minimax', 'traecode'],
      account_ids: ['acct-1', 'acct-2'],
      rpm_limit: 10,
      daily_limit: 100,
    })
    const [createUrl, createInit] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(createUrl).toBe('/api/v1/gateway/keys')
    expect(createInit.method).toBe('POST')
    expect(createInit.body).toBe(
      '{"name":"Claude Code","channels":["minimax","traecode"],"account_ids":["acct-1","acct-2"],"rpm_limit":10,"daily_limit":100}',
    )

    await updateGatewayKey(7, {
      name: 'Cursor',
      channels: ['zhima'],
      account_ids: [],
      rpm_limit: 0,
      daily_limit: 0,
    })
    const [updateUrl, updateInit] = fetchMock.mock.calls[1] as [string, RequestInit]
    expect(updateUrl).toBe('/api/v1/gateway/keys/7')
    expect(updateInit.method).toBe('PATCH')
    expect(updateInit.body).toBe(
      '{"name":"Cursor","channels":["zhima"],"account_ids":[],"rpm_limit":0,"daily_limit":0}',
    )

    fetchMock.mockImplementationOnce(async () =>
      jsonResponse({
        accounts: [{ id: 'acct-1', label: '主账号', platform_id: 'minimax_cn', channel: 'minimax' }],
      }),
    )
    const res = await getGatewayKeyAccounts(['minimax', 'traecode'])
    const [accountsUrl] = fetchMock.mock.calls[2] as [string, RequestInit]
    expect(accountsUrl).toBe('/api/v1/gateway/key-accounts?channels=minimax,traecode')
    expect(res.accounts).toHaveLength(1)

    fetchMock.mockImplementationOnce(async () => jsonResponse({ accounts: [] }))
    await getGatewayKeyAccounts([])
    const [emptyUrl] = fetchMock.mock.calls[3] as [string, RequestInit]
    expect(emptyUrl).toBe('/api/v1/gateway/key-accounts')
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
