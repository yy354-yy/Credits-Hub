import { describe, expect, it } from 'vitest'
import {
  COMPLETENESS_META,
  JOB_STATE_META,
  JOB_STATE_ORDER,
  TERMINAL_STATES,
  authStatusMeta,
  authorizationExpiry,
  authorizationModeLabel,
  describeCliAuthError,
  describeError,
  describeSkipCode,
  eligibilityMeta,
  explainJobError,
  isActiveState,
  isAttentionState,
  isSettledState,
  isTerminalState,
  jobStateMeta,
  operationLabel,
  todayStatusMeta,
  authorizationModeDisplay,
} from '@/utils/status'
import type { Job } from '@/api/types'

describe('任务状态映射', () => {
  it('覆盖契约中的全部状态，且都有中文文案与图标', () => {
    expect(JOB_STATE_ORDER).toHaveLength(15)
    for (const state of JOB_STATE_ORDER) {
      const meta = JOB_STATE_META[state]
      expect(meta.label.length).toBeGreaterThan(0)
      expect(meta.label).not.toBe(state)
      expect(meta.icon.length).toBeGreaterThan(0)
      expect(['success', 'warning', 'danger', 'info', 'muted', 'accent']).toContain(meta.tone)
    }
  })

  it('终态与进行中互斥且覆盖全部状态', () => {
    for (const state of JOB_STATE_ORDER) {
      const terminal = isTerminalState(state)
      const active = isActiveState(state)
      expect(terminal || active).toBe(true)
      expect(terminal && active).toBe(false)
    }
    expect(TERMINAL_STATES).toContain('SUCCESS')
    expect(isTerminalState('WAIT_WINDOW')).toBe(false)
    expect(isTerminalState('RUNNING')).toBe(false)
    expect(isTerminalState(null)).toBe(false)
  })

  it('未知状态不冒充成功', () => {
    const meta = jobStateMeta('SOMETHING_NEW')
    expect(meta.label).toBe('SOMETHING_NEW')
    expect(meta.tone).toBe('muted')
    expect(isTerminalState('SOMETHING_NEW')).toBe(false)
  })

  it('中文文案符合契约 §9', () => {
    expect(jobStateMeta('SUCCESS').label).toBe('已签到')
    expect(jobStateMeta('ALREADY').label).toBe('今天已签')
    expect(jobStateMeta('INELIGIBLE').label).toBe('无资格')
    expect(jobStateMeta('AUTH_REQUIRED').label).toBe('登录已过期')
    expect(jobStateMeta('WAIT_WINDOW').label).toBe('还没到时间')
    expect(jobStateMeta('NEEDS_HUMAN').label).toBe('需要你处理')
    expect(jobStateMeta('RECONCILE').label).toBe('核对中')
    expect(jobStateMeta('DRIFT').label).toBe('结果对不上')
  })
})

describe('授权 / 资格 / 完整性映射', () => {
  it('授权状态为中文', () => {
    expect(authStatusMeta('UNCONFIGURED').label).toBe('未登录')
    expect(authStatusMeta('VALID').label).toBe('已登录')
    expect(authStatusMeta('REVOKED').tone).toBe('danger')
    expect(authStatusMeta('WHATEVER').label).toBe('WHATEVER')
  })

  it('资格未知不显示为有资格', () => {
    expect(eligibilityMeta('UNKNOWN').label).toBe('资格未知')
    expect(eligibilityMeta('INELIGIBLE').label).toBe('无资格')
    expect(eligibilityMeta(undefined).tone).toBe('muted')
  })

  it('完整性映射', () => {
    expect(COMPLETENESS_META.EXACT.label).toBe('完整')
    expect(COMPLETENESS_META.PARTIAL.label).toBe('部分')
    expect(COMPLETENESS_META.UNKNOWN.label).toBe('未知')
  })

  it('操作名称', () => {
    expect(operationLabel('CHECKIN')).toBe('签到')
    expect(operationLabel('BALANCE')).toBe('查余额')
    expect(operationLabel('VALIDATE')).toBe('校验登录')
  })
})

describe('错误解释', () => {
  it('LIVE 与未配置提示不允许假成功', () => {
    expect(describeError({ code: 'LIVE_NOT_APPROVED' })).toContain('未获')
    expect(describeError({ code: 'NOT_CONFIGURED' })).toBe('通知未配置')
    expect(describeError({ code: 'JOB_ALREADY_SENT' })).toContain('无法取消')
  })

  it('芝麻发码断连时提示结果未知，不回显异常', () => {
    const message = "发送验证码失败：RemoteProtocolError('Server disconnected without sending a response.')"
    const text = describeError({ code: 'UPSTREAM', status: 502, message })
    expect(text).toContain('未确认验证码是否发送')
    expect(text).not.toContain('RemoteProtocolError')
  })

  it('429/5xx 有独立提示', () => {
    expect(describeError({ status: 429 })).toContain('频繁')
    expect(describeError({ status: 500 })).toContain('服务暂时不可用')
  })

  it('422 保留服务端校验信息', () => {
    expect(describeError({ status: 422, message: 'fallback_time 不得早于 local_time' })).toContain('fallback_time')
    expect(
      describeError({ status: 422, code: 'VALIDATION_ERROR', message: 'timezone 无法解析' }),
    ).toContain('timezone')
  })

  it('跳过码可解释，未知码不把枚举名甩给用户', () => {
    expect(describeSkipCode('ACCOUNT_DISABLED')).toContain('停用')
    expect(describeSkipCode('CACHED')).toContain('快照')
    expect(describeSkipCode('UNKNOWN_CODE')).not.toContain('UNKNOWN_CODE')
    expect(describeSkipCode('UNKNOWN_CODE')).toContain('任务详情')
  })

  it('英文异常、堆栈与 HTTP code 不直接展示', () => {
    expect(describeError({ message: 'Internal Server Error' })).toBe('操作失败，请重试')
    expect(describeError({ message: 'Error: connect ECONNREFUSED 127.0.0.1:8080' })).not.toContain('ECONNREFUSED')
    expect(describeError({ message: ' at handler (server.js:12:3)' })).not.toContain('server.js')
    expect(describeError({ status: 401 })).toContain('重新登录')
    expect(describeError({ status: 403 })).toContain('没有权限')
    expect(describeError({ status: 404 })).toContain('不存在')
  })

  it('后端中文 safe_reason 仍原样保留', () => {
    expect(describeError({ code: 'CLI_AUTH_MISSING' })).toContain('codebuddy 登录')
    expect(describeError({ message: '这个账号需要你到官方页面确认' })).toBe('这个账号需要你到官方页面确认')
  })

  it('失败任务给出安全解释而不是成功', () => {
    const job = {
      state: 'NEEDS_HUMAN',
      error_code: null,
      result: { safe_reason: '需要人工在官方界面确认' },
    } as unknown as Job
    expect(explainJobError(job)).toBe('需要人工在官方界面确认')
    const noReason = { state: 'FAILED', error_code: 'FAILED', result: null } as unknown as Job
    expect(explainJobError(noReason)).not.toBeNull()
    const success = { state: 'SUCCESS', error_code: null, result: null } as unknown as Job
    expect(explainJobError(success)).toBeNull()
  })
})

describe('v2 CLI 授权展示', () => {
  it('授权方式为中文，未知 mode 不渲染', () => {
    expect(authorizationModeLabel('LEGACY_TOKEN')).toBeNull()
    expect(authorizationModeLabel('SESSION_JSON')).toBe('浏览器会话')
    expect(authorizationModeLabel('CLI_AUTH')).toBe('CLI 登录态')
    expect(authorizationModeLabel('SOMETHING_NEW')).toBeNull()
    expect(authorizationModeLabel(null)).toBeNull()
  })

  it('旧一次性令牌方式不再展示', () => {
    expect(authorizationModeDisplay('LEGACY_TOKEN')).toBeNull()
    expect(authorizationModeDisplay('CLI_AUTH')).toBe('CLI 登录态')
    expect(authorizationModeDisplay('SESSION_JSON')).toBe('浏览器会话')
  })

  it('今日状态没有任务时显示“今天还没签”', () => {
    expect(todayStatusMeta(null).label).toBe('今天还没签')
    expect(todayStatusMeta('SUCCESS').label).toBe('已签到')
    expect(todayStatusMeta('ALREADY').label).toBe('今天已签')
    expect(isAttentionState('DRIFT')).toBe(true)
    expect(isAttentionState('SUCCESS')).toBe(false)
  })

  it('expires_at 到期前分级提示，过期不假装有效', () => {
    const now = Date.parse('2026-12-16T12:00:00Z')
    expect(authorizationExpiry(null, now)).toBeNull()
    expect(authorizationExpiry('2026-12-15T12:00:00Z', now)?.tone).toBe('danger')
    expect(authorizationExpiry('2026-12-17T00:00:00Z', now)?.tone).toBe('warning')
    expect(authorizationExpiry('2027-01-01T00:00:00Z', now)?.tone).toBe('muted')
  })

  it('可自动续期的短有效期凭据显示自动续期，过期仍如实告警', () => {
    const now = Date.parse('2026-12-16T12:00:00Z')
    const auto = authorizationExpiry('2026-12-17T00:00:00Z', now, true)
    expect(auto?.tone).toBe('muted')
    expect(auto?.text).toContain('自动续期')
    expect(auto?.text).not.toContain('请重新登录')
    expect(authorizationExpiry(null, now, true)?.text).toContain('自动续期')
    // 即便可自动续期，真正过期后也不能假装正常。
    expect(authorizationExpiry('2026-12-15T12:00:00Z', now, true)?.tone).toBe('danger')
    expect(authorizationExpiry('2026-12-15T12:00:00Z', now, true)?.text).toContain('请重新登录')
  })

  it('不可自动续期的渠道保留原有临期/过期提示（不回归）', () => {
    const now = Date.parse('2026-12-16T12:00:00Z')
    const soon = authorizationExpiry('2026-12-17T00:00:00Z', now, false)
    expect(soon?.tone).toBe('warning')
    expect(soon?.text).toContain('登录态将在约 12 小时后过期')
    const expired = authorizationExpiry('2026-12-15T12:00:00Z', now, false)
    expect(expired?.tone).toBe('danger')
    expect(expired?.text).toContain('请重新登录')
  })

  it('CLI 错误如实解释：404 明确说明后端未就绪', () => {
    expect(describeCliAuthError({ status: 409, code: 'CLI_AUTH_MISSING' })).toContain('codebuddy')
    expect(describeCliAuthError({ status: 409, code: 'CLI_AUTH_INVALID' })).toContain('无效')
    expect(describeCliAuthError({ status: 409, code: 'CLI_AUTH_REJECTED' })).toContain('拒绝')
    expect(describeCliAuthError({ status: 404, code: 'NOT_FOUND' })).toContain('404')
    expect(describeCliAuthError({ status: 409, code: 'AUTH_MODE_UNSUPPORTED' })).toContain('WorkBuddy')
  })
})

