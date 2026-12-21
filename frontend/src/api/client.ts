import type { Problem } from './types'

/**
 * 统一原生 fetch 封装：
 * - credentials: "include"（会话只在 HttpOnly Cookie）
 * - 非 GET 自动带 X-CSRF-Token
 * - 401 清 CSRF 并通知外层跳登录
 * - 429/5xx 不自动重试
 * - 支持 AbortController signal（调用方取消过期请求）
 */

const API_BASE = '/api/v1'

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly traceId: string | null

  constructor(status: number, code: string, message: string, traceId: string | null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.traceId = traceId
  }
}

let fetchImpl: typeof fetch | null = null
let csrfToken: string | null = null
let unauthorizedHandler: (() => void) | null = null

/** 仅用于单元测试注入 fetch 实现；产品运行态始终用浏览器原生 fetch。 */
export function setFetchImpl(impl: typeof fetch | null): void {
  fetchImpl = impl
}

export function setCsrfToken(token: string | null): void {
  csrfToken = token
}

export function getCsrfToken(): string | null {
  return csrfToken
}

export function onUnauthorized(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  signal?: AbortSignal
  /** 登录请求不带 CSRF */
  skipCsrf?: boolean
  /** 完整 URL（如 /health/ready），不拼 /api/v1 */
  absolute?: boolean
}

const METHOD_WITHOUT_CSRF = new Set(['GET', 'HEAD'])

function httpFallbackCode(status: number): string {
  if (status === 401) return 'AUTH_REQUIRED'
  if (status === 403) return 'FORBIDDEN'
  if (status === 404) return 'NOT_FOUND'
  if (status === 409) return 'CONFLICT'
  if (status === 422) return 'VALIDATION_ERROR'
  if (status === 429) return 'RATE_LIMITED'
  return `HTTP_${status}`
}

async function parseBody(response: Response): Promise<unknown> {
  const text = await response.text()
  if (!text) return null
  try {
    return JSON.parse(text) as unknown
  } catch {
    return null
  }
}

export async function requestUrl<T>(url: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? 'GET'
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (!METHOD_WITHOUT_CSRF.has(method) && !options.skipCsrf && csrfToken) {
    headers['X-CSRF-Token'] = csrfToken
  }

  const doFetch = fetchImpl ?? globalThis.fetch
  const response = await doFetch(url, {
    method,
    headers,
    credentials: 'include',
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal,
  })

  const headerTrace = response.headers.get('X-Trace-Id')

  if (response.status === 204) {
    return undefined as T
  }

  const payload = await parseBody(response)

  if (!response.ok) {
    const problem = (payload ?? {}) as Partial<Problem>
    const error = new ApiError(
      response.status,
      problem.code ?? httpFallbackCode(response.status),
      problem.message ?? '',
      problem.trace_id ?? headerTrace,
    )
    if (response.status === 401) {
      csrfToken = null
      unauthorizedHandler?.()
    }
    throw error
  }

  return payload as T
}

export function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return requestUrl<T>(`${API_BASE}${path}`, options)
}
