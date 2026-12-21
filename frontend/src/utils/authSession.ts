import { ApiError } from '@/api/client'
import { humanErrorMessage } from './status'
import type { AuthSessionState, AuthSessionRegion, LoginMethod } from '@/api/types'

/**
 * 官方登录会话（CONTRACT §12）的前端纯函数。
 * 只处理会话状态与 auth_url；token 永不出现在浏览器。
 */

export const SESSION_STATE_META: Record<AuthSessionState, { label: string; tone: 'info' | 'success' | 'danger' | 'muted' }> = {
  PENDING: { label: '等待官方登录', tone: 'info' },
  AUTHORIZED: { label: '已登录', tone: 'success' },
  EXPIRED: { label: '登录超时', tone: 'danger' },
  FAILED: { label: '登录失败', tone: 'danger' },
  CANCELED: { label: '已取消', tone: 'muted' },
}

export function sessionStateMeta(state: AuthSessionState | string | null | undefined) {
  if (state && state in SESSION_STATE_META) return SESSION_STATE_META[state as AuthSessionState]
  return { label: '等待后端确认', tone: 'info' as const }
}

/** 平台区域只有 CN/GLOBAL 可提交；其他值按 CN 处理。 */
export function sessionRegion(region: string | null | undefined): AuthSessionRegion {
  return String(region ?? '').toUpperCase() === 'GLOBAL' ? 'GLOBAL' : 'CN'
}

/** 后端给的是官方域名；只允许 https，非法 URL 不渲染按钮。 */
export function safeAuthUrl(raw: string | null | undefined): string | null {
  const value = String(raw ?? '').trim()
  if (!value) return null
  try {
    const url = new URL(value)
    if (url.protocol !== 'https:') return null
    return url.toString()
  } catch {
    return null
  }
}

/** 轮询间隔用后端给的 poll_after_ms，限制在 1–10 秒，避免 0 或长时间不刷新。 */
export function pollDelay(value: number | null | undefined): number {
  const ms = Number(value)
  if (!Number.isFinite(ms) || ms <= 0) return 2000
  return Math.min(10_000, Math.max(1000, Math.round(ms)))
}

export function isSessionExpired(expiresAt: string | null | undefined, now = Date.now()): boolean {
  if (!expiresAt) return false
  const time = Date.parse(expiresAt)
  return Number.isFinite(time) && time <= now
}

/** 剩余秒数；无法解析的到期时间返回 null（不伪造倒计时）。 */
export function remainingSeconds(
  expiresAt: string | null | undefined,
  now = Date.now(),
): number | null {
  const raw = String(expiresAt ?? '').trim()
  if (!raw) return null
  const time = Date.parse(raw)
  if (!Number.isFinite(time)) return null
  return Math.max(0, Math.ceil((time - now) / 1000))
}

/** mm:ss；小时以上按 h:mm:ss，负数按 0 处理。 */
export function formatCountdown(seconds: number | null | undefined): string {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  const mmss = `${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
  return hours > 0 ? `${hours}:${mmss}` : mmss
}

export function countdownLabel(
  expiresAt: string | null | undefined,
  now = Date.now(),
): string | null {
  const seconds = remainingSeconds(expiresAt, now)
  if (seconds === null) return null
  return seconds > 0 ? `剩余 ${formatCountdown(seconds)}` : '已过期'
}

/** 失败态优先用后端 safe_reason；没有时给按状态的中文兜底，不显示英文码。 */
export function sessionSafeReason(
  state: AuthSessionState | string | null | undefined,
  safeReason: string | null | undefined,
): string {
  const reason = String(safeReason ?? '').trim()
  if (reason) return reason
  if (state === 'EXPIRED') return '验证码或登录会话已过期，请重新获取'
  if (state === 'FAILED') return '登录未完成，请重试'
  if (state === 'CANCELED') return '登录已取消'
  return ''
}

/** 终态视图：DEVICE_CODE 面板与二维码流程共用，EXPIRED/CANCELED 为中性提示。 */
export type SessionTone = 'info' | 'success' | 'danger' | 'muted'

export interface TerminalSessionView {
  label: string
  tone: SessionTone
  message: string
  canRetry: boolean
}

export function terminalSessionView(
  state: AuthSessionState,
  safeReason?: string | null,
  method?: LoginMethod | null,
): TerminalSessionView {
  const message = sessionSafeReason(state, safeReason)
  if (state === 'PENDING') {
    return { label: '等待授权确认', tone: 'info', message, canRetry: false }
  }
  if (state === 'AUTHORIZED') return { label: '已登录', tone: 'success', message, canRetry: false }
  if (state === 'FAILED') return { label: '未完成', tone: 'danger', message, canRetry: true }
  if (state === 'EXPIRED') {
    return {
      label: method === 'DEVICE_CODE' ? '验证码已过期' : '登录超时',
      tone: 'muted',
      message,
      canRetry: true,
    }
  }
  return { label: '已取消', tone: 'muted', message, canRetry: true }
}

export function isSessionUnsupported(err: unknown): boolean {
  if (!(err instanceof ApiError)) return false
  return err.status === 404 || err.status === 405 || err.code === 'NOT_FOUND' || err.code === 'HTTP_405'
}

export function describeAuthSessionError(err: unknown): string {
  if (err instanceof ApiError) {
    if (isSessionUnsupported(err)) {
      return '登录服务未就绪：后端尚未提供登录会话接口（404/405）'
    }
    if (err.status === 409 && err.code === 'AUTH_REQUIRED') {
      return '登录已失效，请重新登录后重试'
    }
    if (err.status === 409 && (err.code === 'LOGIN_METHOD_UNSUPPORTED' || err.code === 'CONTRACT_NOT_VERIFIED')) {
      return humanErrorMessage(err.message) ?? '该平台不支持这种登录方式，请选择平台列出的其他方式'
    }
    if (err.status === 429) return '操作过于频繁，请稍后再试'
    if (err.status === 401) return '登录已失效，请重新登录'
    return humanErrorMessage(err.message) ?? '登录请求失败，请稍后重试'
  }
  if (err instanceof DOMException && err.name === 'AbortError') return '请求已取消'
  if (err instanceof Error) return humanErrorMessage(err.message) ?? '网络请求失败，请检查网络后重试'
  return '网络请求失败'
}

export function tokenRefreshMessage(expiresAt: string | null | undefined): string {
  return expiresAt ? `登录状态已续期，到期时间 ${expiresAt}` : '登录状态已续期'
}
