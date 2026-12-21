import { describe, expect, it } from 'vitest'
import type { LoginMethod, Platform } from '../src/api/types'
import {
  LOGIN_METHOD_META,
  buildLoginPayload,
  canLoginPlatform,
  defaultLoginMethod,
  loginMethodRestartLabel,
  loginMethodSubmitLabel,
  needsCredentialInput,
  supportedLoginMethods,
} from '../src/utils/loginMethods'

function platform(overrides: Partial<Platform> = {}): Platform {
  return {
    platform_id: 'trae_cn',
    display_name: 'TRAE CN',
    region: 'CN',
    unit: 'tokens',
    contract_version: '3.0',
    evidence: 'test',
    approval_ref: null,
    capabilities: ['BALANCE_READ', 'CHECKIN_CLAIM', 'VALIDATE'],
    live_enabled: true,
    manual_only: false,
    account_count: 0,
    disabled_reason: null,
    ...overrides,
  }
}

describe('supportedLoginMethods', () => {
  it('按后端 login_methods 顺序渲染，DEVICE_CODE 可排第一（MiniMax）', () => {
    expect(supportedLoginMethods(platform({ login_methods: ['DEVICE_CODE'] }))).toEqual(['DEVICE_CODE'])
    expect(
      supportedLoginMethods(platform({ platform_id: 'minimax_cn', login_methods: ['DEVICE_CODE', 'IMPORT'] })),
    ).toEqual(['DEVICE_CODE', 'IMPORT'])
    expect(
      defaultLoginMethod(platform({ platform_id: 'minimax_cn', login_methods: ['DEVICE_CODE', 'IMPORT'] })),
    ).toBe('DEVICE_CODE')
    expect(supportedLoginMethods(platform({ platform_id: 'qoder_cn', login_methods: ['PAT'] }))).toEqual(['PAT'])
    expect(supportedLoginMethods(platform({ platform_id: 'minimax_cn', login_methods: ['IMPORT'] }))).toEqual(['IMPORT'])
  })

  it('去重并过滤未知值', () => {
    const raw = ['PAT', 'PAT', 'UNKNOWN_METHOD', 'IMPORT'] as unknown as LoginMethod[]
    expect(supportedLoginMethods(platform({ login_methods: raw }))).toEqual(['PAT', 'IMPORT'])
  })

  it('显式空数组表示没有登录方式，不猜二维码', () => {
    expect(supportedLoginMethods(platform({ login_methods: [] }))).toEqual([])
    expect(defaultLoginMethod(platform({ login_methods: [] }))).toBeNull()
  })

  it('字段缺失（后端早于 M21）时兼容既有二维码，不回退 WorkBuddy', () => {
    expect(supportedLoginMethods(platform({ platform_id: 'workbuddy_cn' }))).toEqual(['QR'])
  })

  it('尚未接入/仅人工平台不提供登录入口', () => {
    // live_enabled 是写操作门槛（签到/余额），不是登录门槛：只做转发的通道
    // （芝麻 zhima_cn：capabilities=["VALIDATE"]、live_enabled=false）照样要能添加账号。
    expect(supportedLoginMethods(platform({ live_enabled: false, login_methods: ['IMPORT'] }))).toEqual([
      'IMPORT',
    ])
    expect(supportedLoginMethods(platform({ live_enabled: false, login_methods: ['SMS'] }))).toEqual(['SMS'])
    expect(supportedLoginMethods(platform({ manual_only: true, login_methods: ['QR'] }))).toEqual([])
    expect(
      supportedLoginMethods(platform({ capabilities: [], login_methods: ['PAT'] })),
    ).toEqual([])
  })

  it('canLoginPlatform 只认真实能力 + 登录方式', () => {
    expect(canLoginPlatform(platform({ live_enabled: false, login_methods: ['SMS'] }))).toBe(true)
    expect(canLoginPlatform(platform({ login_methods: ['QR'] }))).toBe(true)
    expect(canLoginPlatform(platform({ login_methods: [] }))).toBe(false)
    expect(canLoginPlatform(platform({ manual_only: true, login_methods: ['QR'] }))).toBe(false)
    expect(canLoginPlatform(platform({ capabilities: [], login_methods: ['SMS'] }))).toBe(false)
    expect(canLoginPlatform(null)).toBe(false)
  })
})

describe('buildLoginPayload', () => {
  it('QR/DEVICE_CODE 提交空 payload', () => {
    expect(buildLoginPayload('QR', { pat: '', importText: '' })).toEqual({ ok: true, payload: {} })
    expect(buildLoginPayload('DEVICE_CODE', { pat: '', importText: '' })).toEqual({
      ok: true,
      payload: {},
    })
  })

  it('PAT 去首尾空白后原样提交，空值在前端拦截', () => {
    expect(buildLoginPayload('PAT', { pat: '  pat-abc-123  ', importText: '' })).toEqual({
      ok: true,
      payload: { pat: 'pat-abc-123' },
    })
    const empty = buildLoginPayload('PAT', { pat: '   ', importText: '' })
    expect(empty.ok).toBe(false)
    if (!empty.ok) expect(empty.error).toContain('PAT')
  })

  it('IMPORT 不解析 JSON，整段原文提交；空内容拦截', () => {
    const raw = '{ "access_token": "a", "nested": { "x": 1 } }\n'
    expect(buildLoginPayload('IMPORT', { pat: '', importText: raw })).toEqual({
      ok: true,
      payload: { auth_json: raw },
    })
    const invalidJson = buildLoginPayload('IMPORT', { pat: '', importText: 'not-json-but-nonempty' })
    expect(invalidJson.ok).toBe(true)
    const empty = buildLoginPayload('IMPORT', { pat: '', importText: '  \n ' })
    expect(empty.ok).toBe(false)
    if (!empty.ok) expect(empty.error).toContain('MiniMax')
  })
})

describe('登录方式文案', () => {
  it('每种方式有独立标签和主按钮文案', () => {
    expect(LOGIN_METHOD_META.DEVICE_CODE.label).toBe('设备码授权')
    expect(LOGIN_METHOD_META.DEVICE_CODE.actionLabel).toBe('获取授权码并登录')
    expect(LOGIN_METHOD_META.PAT.actionLabel).toBe('校验并添加')
    expect(LOGIN_METHOD_META.IMPORT.actionLabel).toBe('导入并添加')
    expect(loginMethodSubmitLabel('QR')).toBe('创建并登录')
    expect(loginMethodRestartLabel('DEVICE_CODE')).toBe('重新获取授权码')
  })

  it('只有 PAT/IMPORT 需要用户输入凭据', () => {
    expect(needsCredentialInput('PAT')).toBe(true)
    expect(needsCredentialInput('IMPORT')).toBe(true)
    expect(needsCredentialInput('QR')).toBe(false)
    expect(needsCredentialInput('DEVICE_CODE')).toBe(false)
    expect(needsCredentialInput(null)).toBe(false)
  })
})
