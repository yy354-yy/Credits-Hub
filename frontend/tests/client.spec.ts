import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  getCsrfToken,
  onUnauthorized,
  request,
  setCsrfToken,
  setFetchImpl,
} from '@/api/client'

type FetchMock = ReturnType<typeof vi.fn>

let fetchMock: FetchMock

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}) {
  return new Response(body === null ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

function headersOf(init: RequestInit | undefined): Record<string, string> {
  return (init?.headers ?? {}) as Record<string, string>
}

beforeEach(() => {
  setCsrfToken(null)
  onUnauthorized(null)
  fetchMock = vi.fn()
  setFetchImpl(fetchMock as unknown as typeof fetch)
})

afterEach(() => {
  setFetchImpl(null)
})

describe('CSRF 与请求约定', () => {
  it('写请求自动带 X-CSRF-Token，GET 不带', async () => {
    setCsrfToken('csrf-token-1')
    fetchMock.mockImplementation(async () => jsonResponse({ ok: true }))

    await request('/settings', { method: 'PUT', body: { paused: true } })
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/settings')
    expect(init.method).toBe('PUT')
    expect(init.credentials).toBe('include')
    expect(headersOf(init)['X-CSRF-Token']).toBe('csrf-token-1')
    expect(headersOf(init)['Content-Type']).toBe('application/json')
    expect(init.body).toBe('{"paused":true}')

    fetchMock.mockClear()
    await request('/summary')
    const [, getInit] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(headersOf(getInit)['X-CSRF-Token']).toBeUndefined()
  })

  it('登录请求跳过 CSRF', async () => {
    setCsrfToken('csrf-token-1')
    fetchMock.mockResolvedValue(jsonResponse({ username: 'admin' }))
    await request('/auth/login', { method: 'POST', body: { username: 'a', password: 'b' }, skipCsrf: true })
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(headersOf(init)['X-CSRF-Token']).toBeUndefined()
  })

  it('204 返回 undefined', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }))
    await expect(request<void>('/auth/logout', { method: 'POST' })).resolves.toBeUndefined()
  })
})

describe('401 与错误处理', () => {
  it('401 清 CSRF 并触发跳登录回调，不自动重试', async () => {
    setCsrfToken('csrf-token-1')
    const handler = vi.fn()
    onUnauthorized(handler)
    fetchMock.mockResolvedValue(
      jsonResponse({ code: 'AUTH_REQUIRED', message: '需要登录', trace_id: 'trace-1' }, 401),
    )

    await expect(request('/summary')).rejects.toMatchObject({
      status: 401,
      code: 'AUTH_REQUIRED',
      traceId: 'trace-1',
    })
    expect(handler).toHaveBeenCalledTimes(1)
    expect(getCsrfToken()).toBeNull()
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('403 CSRF_INVALID 解析为 problem 错误，不触发 401 回调', async () => {
    const handler = vi.fn()
    onUnauthorized(handler)
    fetchMock.mockResolvedValue(jsonResponse({ code: 'CSRF_INVALID', message: 'CSRF 校验失败' }, 403))

    const error = await request('/settings', { method: 'PUT', body: {} }).catch((err: unknown) => err)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).code).toBe('CSRF_INVALID')
    expect(handler).not.toHaveBeenCalled()
  })

  it('429 不重试', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ code: 'RATE_LIMITED', message: 'too many' }, 429))
    await expect(request('/auth/login', { method: 'POST', skipCsrf: true, body: {} })).rejects.toMatchObject({
      status: 429,
      code: 'RATE_LIMITED',
    })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('缺少 problem body 时按 HTTP 状态兜底，并读取 X-Trace-Id', async () => {
    fetchMock.mockResolvedValue(
      new Response('not json', { status: 502, headers: { 'X-Trace-Id': 'header-trace' } }),
    )
    const error = await request('/summary').catch((err: unknown) => err)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).status).toBe(502)
    expect((error as ApiError).traceId).toBe('header-trace')
  })

  it('AbortSignal 透传给 fetch', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ items: [] }))
    const controller = new AbortController()
    await request('/jobs', { signal: controller.signal })
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(init.signal).toBe(controller.signal)
  })
})
