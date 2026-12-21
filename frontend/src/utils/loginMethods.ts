/**
 * M21 §1/§5：平台登录方式的唯一入口。
 *
 * 前端不按平台名硬编码入口：一律读取 GET /platforms 的 login_methods。
 * 后端早于 M21（字段缺失）时按既有二维码流程兼容；显式空数组代表没有可用登录方式。
 */
import type { LoginMethod, Platform } from '@/api/types'
import { hasIntegratedCapabilities, hasRealLogin } from './statusMap'

export interface LoginMethodMeta {
  label: string
  short: string
  hint: string
  /** 表单主按钮文案，由登录方式决定。 */
  actionLabel: string
}

export const LOGIN_METHOD_META: Record<LoginMethod, LoginMethodMeta> = {
  QR: {
    label: '扫码登录',
    short: '二维码',
    hint: '用手机扫码，或打开官方授权页登录。',
    actionLabel: '创建并登录',
  },
  DEVICE_CODE: {
    label: '设备码授权',
    short: '设备码',
    hint: '获取设备码，在官方页面输入并确认授权。',
    actionLabel: '获取授权码并登录',
  },
  PAT: {
    label: '访问令牌（PAT）',
    short: 'PAT',
    hint: '使用平台生成的访问令牌，浏览器不会保存令牌。',
    actionLabel: '校验并添加',
  },
  IMPORT: {
    label: '导入登录态',
    short: '导入',
    hint: '粘贴或上传平台提供的登录凭据。',
    actionLabel: '导入并添加',
  },
  SMS: {
    label: '手机号 + 短信验证码',
    short: '短信',
    hint: '输入手机号，获取短信验证码后登录。',
    actionLabel: '验证并添加',
  },
}

const KNOWN_METHODS: LoginMethod[] = ['QR', 'DEVICE_CODE', 'PAT', 'IMPORT', 'SMS']

export function isLoginMethod(value: unknown): value is LoginMethod {
  return typeof value === 'string' && (KNOWN_METHODS as string[]).includes(value)
}

function dedupe(values: LoginMethod[]): LoginMethod[] {
  const seen = new Set<LoginMethod>()
  const result: LoginMethod[] = []
  for (const value of values) {
    if (seen.has(value)) continue
    seen.add(value)
    result.push(value)
  }
  return result
}

/**
 * 平台可发起账号登录：已接入真实能力、非人工，且后端声明了登录方式。
 *
 * 和 isLivePlatform 的差别只在 live_enabled：live_enabled 的门槛是「允许真实写操作」
 * （目前只有签到类平台为真），而登录本身不是写操作 —— 只做文本转发的通道（芝麻）
 * 同样需要在账号页添加账号。登录方式清单由后端 manifest 决定，是权威依据。
 */
export function canLoginPlatform(platform: Platform | null | undefined): boolean {
  if (!hasRealLogin(platform)) return false
  return supportedLoginMethods(platform).length > 0
}

/**
 * 平台可用的登录方式（保持后端顺序）。
 * - 未接入 / 仅人工 / 没有自动能力 → []（不渲染任何登录入口）。
 * - login_methods 字段缺失（后端早于 M21）→ ['QR']，保证既有 WorkBuddy 扫码不回退。
 * - 显式 [] → []（后端明确表示尚未接入）。
 */
export function supportedLoginMethods(platform: Platform | null | undefined): LoginMethod[] {
  if (!platform || platform.manual_only || !hasIntegratedCapabilities(platform)) return []
  const raw = platform.login_methods
  if (raw === undefined || raw === null) return ['QR']
  if (!Array.isArray(raw)) return []
  return dedupe(raw.filter(isLoginMethod))
}

export function defaultLoginMethod(platform: Platform | null | undefined): LoginMethod | null {
  return supportedLoginMethods(platform)[0] ?? null
}

export function loginMethodMeta(method: LoginMethod | null | undefined): LoginMethodMeta | null {
  return method ? LOGIN_METHOD_META[method] ?? null : null
}

/** PAT/IMPORT 需要用户在表单里提供凭据；QR/DEVICE_CODE 由后端生成。 */
export function needsCredentialInput(method: LoginMethod | null | undefined): boolean {
  return method === 'PAT' || method === 'IMPORT'
}

/** SMS 需要手机号 + 验证码（验证码由用户现收现填，不在本地保存）。 */
export function needsSmsInput(method: LoginMethod | null | undefined): boolean {
  return method === 'SMS'
}

export const SMS_PHONE_PATTERN = /^1\d{10}$/

export interface LoginCredentialInput {
  pat: string
  importText: string
  phone?: string
  smsCode?: string
  captchaId?: string | null
}

export type LoginPayloadResult =
  | { ok: true; payload: Record<string, string> }
  | { ok: false; error: string }

/**
 * M21 §2 请求体 payload。前端只做空值校验，不解析令牌/JSON：
 * - PAT：去掉首尾空白后原样提交，不写日志、不回显。
 * - IMPORT：整段原文提交（只用于判断是否为空），绝不 JSON.parse。
 * - SMS：手机号 + 验证码（+ 上游 captchaId）原样提交，后端校验后才落库。
 */
export function buildLoginPayload(
  method: LoginMethod,
  input: LoginCredentialInput,
): LoginPayloadResult {
  if (method === 'PAT') {
    const pat = input.pat.trim()
    if (!pat) return { ok: false, error: '请先粘贴 Qoder 访问令牌（PAT）' }
    return { ok: true, payload: { pat } }
  }
  if (method === 'IMPORT') {
    const text = input.importText
    if (!text.trim()) return { ok: false, error: '请粘贴 MiniMax 登录态 JSON，或选择 JSON 文件' }
    return { ok: true, payload: { auth_json: text } }
  }
  if (method === 'SMS') {
    const phone = (input.phone ?? '').trim()
    const code = (input.smsCode ?? '').trim()
    if (!SMS_PHONE_PATTERN.test(phone)) return { ok: false, error: '请填写 11 位中国大陆手机号' }
    if (!code) return { ok: false, error: '请填写手机收到的短信验证码' }
    const payload: Record<string, string> = { phone, code }
    if (input.captchaId) payload.captcha_id = input.captchaId
    return { ok: true, payload }
  }
  return { ok: true, payload: {} }
}

export function loginMethodSubmitLabel(method: LoginMethod | null | undefined): string {
  return loginMethodMeta(method)?.actionLabel ?? '登录'
}

/** 失败/过期后的重试文案。 */
export function loginMethodRestartLabel(method: LoginMethod | null | undefined): string {
  if (method === 'DEVICE_CODE') return '重新获取授权码'
  if (method === 'PAT') return '重新校验'
  if (method === 'IMPORT') return '重新导入'
  if (method === 'SMS') return '重新填写并验证'
  return '重新发起'
}
