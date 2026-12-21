import { describe, expect, it } from 'vitest'
import { ApiError } from '../src/api/client'
import {
  countdownLabel,
  describeAuthSessionError,
  formatCountdown,
  isSessionExpired,
  isSessionUnsupported,
  pollDelay,
  remainingSeconds,
  safeAuthUrl,
  sessionRegion,
  sessionSafeReason,
  sessionStateMeta,
  terminalSessionView,
  tokenRefreshMessage,
} from '../src/utils/authSession'

describe('auth session helpers', () => {
  it('maps only CN/GLOBAL regions and defaults others to CN', () => {
    expect(sessionRegion('GLOBAL')).toBe('GLOBAL')
    expect(sessionRegion('global')).toBe('GLOBAL')
    expect(sessionRegion('CN')).toBe('CN')
    expect(sessionRegion('')).toBe('CN')
  })

  it('accepts only absolute https auth URLs', () => {
    expect(safeAuthUrl('https://auth.example.com/start?x=1')).toBe('https://auth.example.com/start?x=1')
    expect(safeAuthUrl('http://auth.example.com/start')).toBeNull()
    expect(safeAuthUrl('javascript:alert(1)')).toBeNull()
    expect(safeAuthUrl('/relative')).toBeNull()
    expect(safeAuthUrl('')).toBeNull()
  })

  it('clamps poll_after_ms into a 1–10 second window', () => {
    expect(pollDelay(undefined)).toBe(2000)
    expect(pollDelay(0)).toBe(2000)
    expect(pollDelay(300)).toBe(1000)
    expect(pollDelay(4500)).toBe(4500)
    expect(pollDelay(60_000)).toBe(10_000)
  })

  it('recognizes expiry and local deadline', () => {
    const now = Date.parse('2026-12-17T10:00:00Z')
    expect(isSessionExpired('2026-12-17T09:59:59Z', now)).toBe(true)
    expect(isSessionExpired('2026-12-17T10:05:00Z', now)).toBe(false)
    expect(isSessionExpired(null, now)).toBe(false)
  })

  it('treats 404 and 405 as an older backend, not a login failure', () => {
    expect(isSessionUnsupported(new ApiError(404, 'NOT_FOUND', '', null))).toBe(true)
    expect(isSessionUnsupported(new ApiError(405, 'HTTP_405', '', null))).toBe(true)
    expect(isSessionUnsupported(new ApiError(500, 'INTERNAL', '', null))).toBe(false)
    expect(describeAuthSessionError(new ApiError(404, 'NOT_FOUND', '', null))).toContain('登录服务未就绪')
  })

  it('maps AUTH_REQUIRED to re-login and keeps safe backend reasons', () => {
    expect(describeAuthSessionError(new ApiError(409, 'AUTH_REQUIRED', '', null))).toContain('重新登录')
    expect(describeAuthSessionError(new ApiError(400, 'VALIDATION_ERROR', '区域不合法', null))).toBe('区域不合法')
  })

  it('409 登录方式不支持（TRAE 设备码）给中文明确提示，不静默降级', () => {
    expect(
      describeAuthSessionError(
        new ApiError(409, 'LOGIN_METHOD_UNSUPPORTED', '该平台仅支持 IMPORT 登录方式', null),
      ),
    ).toBe('该平台仅支持 IMPORT 登录方式')
    expect(describeAuthSessionError(new ApiError(409, 'LOGIN_METHOD_UNSUPPORTED', '', null))).toContain(
      '不支持这种登录方式',
    )
    expect(describeAuthSessionError(new ApiError(409, 'CONTRACT_NOT_VERIFIED', '', null))).toContain(
      '不支持这种登录方式',
    )
  })

  it('英文框架错误不直接展示给用户', () => {
    expect(describeAuthSessionError(new ApiError(400, 'BAD_REQUEST', 'invalid payload', null))).toBe(
      '登录请求失败，请稍后重试',
    )
    expect(describeAuthSessionError(new Error('TypeError: fetch failed'))).toBe('网络请求失败，请检查网络后重试')
  })

  it('exposes state labels without inventing success', () => {
    expect(sessionStateMeta('PENDING').label).toBe('等待官方登录')
    expect(sessionStateMeta('AUTHORIZED').label).toBe('已登录')
    expect(sessionStateMeta('EXPIRED').label).toBe('登录超时')
    expect(sessionStateMeta('UNKNOWN').label).toBe('等待后端确认')
  })

  it('formats refresh expiry only from the backend value', () => {
    expect(tokenRefreshMessage('2026-12-20T00:00:00Z')).toContain('2026-12-20T00:00:00Z')
    expect(tokenRefreshMessage(null)).toBe('登录状态已续期')
  })

  it('倒计时只来自后端 expires_at，不伪造剩余时间', () => {
    const now = Date.parse('2026-12-17T10:00:00Z')
    expect(remainingSeconds('2026-12-17T10:04:32Z', now)).toBe(272)
    expect(remainingSeconds('2026-12-17T09:59:00Z', now)).toBe(0)
    expect(remainingSeconds(null, now)).toBeNull()
    expect(remainingSeconds('not-a-date', now)).toBeNull()
    expect(formatCountdown(272)).toBe('04:32')
    expect(formatCountdown(3725)).toBe('1:02:05')
    expect(formatCountdown(-5)).toBe('00:00')
    expect(countdownLabel('2026-12-17T10:04:32Z', now)).toBe('剩余 04:32')
    expect(countdownLabel('2026-12-17T09:59:00Z', now)).toBe('已过期')
    expect(countdownLabel(null, now)).toBeNull()
  })

  it('失败文案优先使用后端 safe_reason，缺省时给中文兜底', () => {
    expect(sessionSafeReason('FAILED', '令牌无效或已过期，请在 Qoder 重新生成')).toBe(
      '令牌无效或已过期，请在 Qoder 重新生成',
    )
    expect(sessionSafeReason('EXPIRED', null)).toContain('过期')
    expect(sessionSafeReason('FAILED', '  ')).toContain('重试')
    expect(sessionSafeReason('CANCELED', null)).toContain('取消')
    expect(sessionSafeReason('PENDING', null)).toBe('')
  })

  it('DEVICE_CODE 四种会话状态：PENDING/AUTHORIZED/FAILED/取消，过期与取消为中性提示', () => {
    const pending = terminalSessionView('PENDING', null, 'DEVICE_CODE')
    expect(pending).toMatchObject({ label: '等待授权确认', tone: 'info', canRetry: false })

    const authorized = terminalSessionView('AUTHORIZED', null, 'DEVICE_CODE')
    expect(authorized).toMatchObject({ label: '已登录', tone: 'success', canRetry: false })

    const failed = terminalSessionView('FAILED', '授权码已被拒绝', 'DEVICE_CODE')
    expect(failed).toMatchObject({ label: '未完成', tone: 'danger', canRetry: true })
    expect(failed.message).toBe('授权码已被拒绝')

    const canceled = terminalSessionView('CANCELED', null, 'DEVICE_CODE')
    expect(canceled).toMatchObject({ label: '已取消', tone: 'muted', canRetry: true })

    const expired = terminalSessionView('EXPIRED', null, 'DEVICE_CODE')
    expect(expired).toMatchObject({ label: '验证码已过期', tone: 'muted', canRetry: true })
    expect(expired.message).toContain('过期')
  })
})
