import { request, requestUrl } from './client'
import type {
  Account,
  AccountFilters,
  AccountGroup,
  Announcement,
  AnnouncementPayload,
  AnnouncementStatus,
  AuthorizationStatus,
  AuthSession,
  AuthSessionRegion,
  AuthSessionStart,
  BalanceHistory,
  BalanceJobResponse,
  BalanceView,
  CancelResponse,
  CheckinConfig,
  CheckinConfigUpdate,
  CheckinResponse,
  GatewayChannel,
  GatewayKey,
  GatewayKeyAccount,
  GatewayKeyCreated,
  GatewayKeySecret,
  GatewayStats,
  GatewayStatsPeriod,
  GatewayTotals,
  GatewayUsagePage,
  GatewayUsageRow,
  HealthReady,
  HubUser,
  JobDetail,
  JobFilters,
  LoginMethod,
  NotificationChannel,
  NotificationChannelPayload,
  NotificationChannelsResponse,
  Page,
  Job,
  Platform,
  Schedule,
  ScheduleUpdate,
  SessionInfo,
  Settings,
  SettingsUpdate,
  SmsCodeResult,
  Summary,
  TestNotificationResponse,
  TokenRefreshResponse,
  UserRole,
  ZhimaLoginResult,
  ZhimaSmsResult,
  ZhimaTokenLoginResult,
  ZmStats,
} from './types'

export type LoginResponse = SessionInfo

/** 认证 */
export const login = (username: string, password: string, signal?: AbortSignal) =>
  request<LoginResponse>('/auth/login', {
    method: 'POST',
    body: { username, password },
    skipCsrf: true,
    signal,
  })

export const getSession = (signal?: AbortSignal) =>
  request<SessionInfo>('/auth/session', { signal })

export const logout = () => request<void>('/auth/logout', { method: 'POST' })

/** 平台与账号 */
export const getPlatforms = (signal?: AbortSignal) =>
  request<{ items: Platform[] }>('/platforms', { signal })

export const getAccounts = (filters: AccountFilters = {}, signal?: AbortSignal) => {
  const query = new URLSearchParams()
  if (filters.platform) query.set('platform', filters.platform)
  if (filters.status) query.set('status', filters.status)
  if (filters.cursor) query.set('cursor', filters.cursor)
  if (filters.limit) query.set('limit', String(filters.limit))
  if (filters.groupBy) query.set('group_by', filters.groupBy)
  const suffix = query.toString() ? `?${query.toString()}` : ''
  return request<Page<Account> & { groups?: AccountGroup[] }>(`/accounts${suffix}`, { signal })
}

export const createAccount = (platformId: string, label: string) =>
  request<Account>('/accounts', { method: 'POST', body: { platform_id: platformId, label } })

export const patchAccount = (
  id: string,
  patch: Partial<Pick<Account, 'label' | 'enabled' | 'live_enabled'>>,
) => request<Account>(`/accounts/${encodeURIComponent(id)}`, { method: 'PATCH', body: patch })

export const deleteAccount = (id: string) =>
  request<void>(`/accounts/${encodeURIComponent(id)}`, { method: 'DELETE' })

export const getAuthorizationStatus = (id: string, signal?: AbortSignal) =>
  request<AuthorizationStatus>(`/accounts/${encodeURIComponent(id)}/authorization/status`, { signal })

export const revokeAuthorization = (id: string) =>
  request<void>(`/accounts/${encodeURIComponent(id)}/authorization`, { method: 'DELETE' })

export const validateAccount = (id: string) =>
  request<{ job_id: string }>(`/accounts/${encodeURIComponent(id)}/validate`, { method: 'POST' })

/**
 * CONTRACT §12 / M21 §2：官方登录会话；浏览器只接触会话状态、验证码与官方授权地址。
 * method 缺省时由后端按平台的 login_methods[0] 决定；PAT/IMPORT 的 payload 原样提交。
 * 带 accountId 表示给已有账号重新登录，后端更新该账号凭据而不是新建（M21 §2）。
 */
export const createAuthSession = (
  platformId: string,
  region: AuthSessionRegion,
  method?: LoginMethod,
  payload: Record<string, string> = {},
  accountId?: string | null,
) =>
  request<AuthSessionStart>('/auth/sessions', {
    method: 'POST',
    body: {
      platform_id: platformId,
      region,
      ...(accountId ? { account_id: accountId } : {}),
      ...(method ? { method } : {}),
      ...(Object.keys(payload).length > 0 ? { payload } : {}),
    },
  })

export const getAuthSession = (sessionId: string, signal?: AbortSignal) =>
  request<AuthSession>(`/auth/sessions/${encodeURIComponent(sessionId)}`, { signal })

export const cancelAuthSession = (sessionId: string) =>
  request<void>(`/auth/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' })

/** 为已有账号创建同一种登录会话（重新登录）。 */
export const loginAccount = (accountId: string) =>
  request<AuthSessionStart>(`/accounts/${encodeURIComponent(accountId)}/login`, { method: 'POST' })

/** 手动续期；自动续期仍由后端 keepalive 负责。 */
export const refreshAccountToken = (accountId: string) =>
  request<TokenRefreshResponse>(`/accounts/${encodeURIComponent(accountId)}/token/refresh`, { method: 'POST' })

/** 调度 */
export const getSchedule = (accountId: string, signal?: AbortSignal) =>
  request<Schedule>(`/accounts/${encodeURIComponent(accountId)}/schedule`, { signal })

export const putSchedule = (accountId: string, update: ScheduleUpdate) =>
  request<Schedule>(`/accounts/${encodeURIComponent(accountId)}/schedule`, {
    method: 'PUT',
    body: update,
  })

/** 任务 */
export const postCheckin = (accountIds: string[]) =>
  request<CheckinResponse>('/jobs/checkin', {
    method: 'POST',
    body: { account_ids: accountIds, mode: 'LIVE' },
  })

export const postBalance = (accountIds: string[]) =>
  request<BalanceJobResponse>('/jobs/balance', {
    method: 'POST',
    body: { account_ids: accountIds, mode: 'LIVE' },
  })

export const getJobs = (filters: JobFilters = {}, signal?: AbortSignal) => {
  const query = new URLSearchParams()
  if (filters.date) query.set('date', filters.date)
  if (filters.platform_id) query.set('platform_id', filters.platform_id)
  if (filters.state) query.set('state', filters.state)
  if (filters.cursor) query.set('cursor', filters.cursor)
  if (filters.limit) query.set('limit', String(filters.limit))
  const suffix = query.toString() ? `?${query.toString()}` : ''
  return request<Page<Job>>(`/jobs${suffix}`, { signal })
}

export const getJob = (id: string, signal?: AbortSignal) =>
  request<JobDetail>(`/jobs/${encodeURIComponent(id)}`, { signal })

export const cancelJob = (id: string) =>
  request<CancelResponse>(`/jobs/${encodeURIComponent(id)}/cancel`, { method: 'POST' })

/** 额度 */
export const getBalances = (accountId?: string, signal?: AbortSignal) => {
  const suffix = accountId ? `?account_id=${encodeURIComponent(accountId)}` : ''
  return request<{ items: BalanceView[] }>(`/balances${suffix}`, { signal })
}

export const getBalanceHistory = (
  accountId: string,
  from?: string,
  to?: string,
  signal?: AbortSignal,
) => {
  const query = new URLSearchParams({ account_id: accountId })
  if (from) query.set('from', from)
  if (to) query.set('to', to)
  return request<BalanceHistory>(`/balances/history?${query.toString()}`, { signal })
}

/** 汇总与设置 */
export const getSummary = (date?: string, signal?: AbortSignal) => {
  const suffix = date ? `?date=${encodeURIComponent(date)}` : ''
  return request<Summary>(`/summary${suffix}`, { signal })
}

export const getSettings = (signal?: AbortSignal) => request<Settings>('/settings', { signal })

export const putSettings = (update: SettingsUpdate) =>
  request<Settings>('/settings', { method: 'PUT', body: update })

export const testNotification = () =>
  request<TestNotificationResponse>('/notifications/test', { method: 'POST' })

/* ---------- 系统公告 ---------- */

export const getActiveAnnouncements = (signal?: AbortSignal) =>
  request<{ items: Announcement[] }>('/announcements/active', { signal })

export const getAnnouncements = (
  params: { status?: AnnouncementStatus | ''; page?: number; page_size?: number } = {},
  signal?: AbortSignal,
) => {
  const query = new URLSearchParams()
  if (params.status) query.set('status', params.status)
  if (params.page) query.set('page', String(params.page))
  if (params.page_size) query.set('page_size', String(params.page_size))
  const suffix = query.toString() ? `?${query.toString()}` : ''
  return request<{ items: Announcement[]; total: number }>(`/announcements${suffix}`, { signal })
}

export const createAnnouncement = (body: AnnouncementPayload) =>
  request<Announcement>('/announcements', { method: 'POST', body })

export const updateAnnouncement = (id: number | string, body: Partial<AnnouncementPayload>) =>
  request<Announcement>(`/announcements/${encodeURIComponent(String(id))}`, { method: 'PUT', body })

export const publishAnnouncement = (id: number | string) =>
  request<Announcement>(`/announcements/${encodeURIComponent(String(id))}/publish`, { method: 'POST' })

export const offlineAnnouncement = (id: number | string) =>
  request<Announcement>(`/announcements/${encodeURIComponent(String(id))}/offline`, { method: 'POST' })

export const deleteAnnouncement = (id: number | string) =>
  request<void>(`/announcements/${encodeURIComponent(String(id))}`, { method: 'DELETE' })

/* ---------- 外部通知渠道 ---------- */

export const getNotificationChannels = (signal?: AbortSignal) =>
  request<NotificationChannelsResponse>('/notifications/channels', { signal })

export const createNotificationChannel = (body: NotificationChannelPayload) =>
  request<NotificationChannel>('/notifications/channels', { method: 'POST', body })

export const updateNotificationChannel = (
  id: number | string,
  body: Partial<NotificationChannelPayload>,
) =>
  request<NotificationChannel>(`/notifications/channels/${encodeURIComponent(String(id))}`, {
    method: 'PUT',
    body,
  })

export const deleteNotificationChannel = (id: number | string) =>
  request<void>(`/notifications/channels/${encodeURIComponent(String(id))}`, { method: 'DELETE' })

export const testNotificationChannel = (id: number | string) =>
  request<TestNotificationResponse>(`/notifications/channels/${encodeURIComponent(String(id))}/test`, {
    method: 'POST',
  })

export const getReady = (signal?: AbortSignal) =>
  requestUrl<HealthReady>('/health/ready', { signal })

export const getLive = (signal?: AbortSignal) =>
  requestUrl<{ status: string }>('/health/live', { signal })

/* --------------------------------------------------------------------------- */
/* 网关：Key 绑账号/通道，调用记录与通道可用性                                    */
/* --------------------------------------------------------------------------- */

function userScope(userId?: number | null): string {
  return userId ? `?user_id=${userId}` : ''
}

export const getGatewayKeys = (userId?: number | null, signal?: AbortSignal) =>
  request<{ keys: GatewayKey[] }>(`/gateway/keys${userScope(userId)}`, { signal })

export interface GatewayKeyConfigBody {
  name: string
  channels: string[]
  /** 空数组 = 全部账号；非空 = 只允许消费这些账号。 */
  account_ids: string[]
  rpm_limit?: number
  daily_limit?: number
}

export const createGatewayKey = (body: GatewayKeyConfigBody) =>
  request<GatewayKeyCreated>('/gateway/keys', { method: 'POST', body })

/** 编辑 Key 的名称/通道/账号池/限速。 */
export const updateGatewayKey = (id: number, body: Partial<GatewayKeyConfigBody>) =>
  request<{ ok: boolean }>(`/gateway/keys/${id}`, { method: 'PATCH', body })

/**
 * 当前用户可选（自己 + 共享；管理员为全部）且属于所选渠道的消费账号。
 * 渠道按逗号分隔：?channels=minimax,traecode...
 */
export const getGatewayKeyAccounts = (channels: string[], signal?: AbortSignal) => {
  const list = channels.map((channel) => channel.trim()).filter(Boolean)
  const query = list.length ? `?channels=${list.map((channel) => encodeURIComponent(channel)).join(',')}` : ''
  return request<{ accounts: GatewayKeyAccount[] }>(`/gateway/key-accounts${query}`, { signal })
}

export const setGatewayKeyEnabled = (id: number, enabled: boolean) =>
  request<{ ok: boolean }>(`/gateway/keys/${id}?enabled=${enabled ? 'true' : 'false'}`, {
    method: 'PATCH',
  })

export const deleteGatewayKey = (id: number) =>
  request<void>(`/gateway/keys/${id}`, { method: 'DELETE' })

export const getGatewayUsage = (
  userId?: number | null,
  limit = 50,
  signal?: AbortSignal,
) => {
  const query = new URLSearchParams({ limit: String(limit) })
  if (userId) query.set('user_id', String(userId))
  return request<{ usage: GatewayUsageRow[]; totals: GatewayTotals }>(
    `/gateway/usage?${query.toString()}`,
    { signal },
  )
}

/** 调用记录（分页，默认一页 10 条）。 */
export const getGatewayUsagePage = (params: {
  page?: number
  pageSize?: number
  channel?: string | null
  ok?: 'all' | 'ok' | 'error'
  date?: string | null
  userId?: number | null
  signal?: AbortSignal
}) => {
  const query = new URLSearchParams({
    page: String(params.page ?? 1),
    page_size: String(params.pageSize ?? 10),
  })
  if (params.channel) query.set('channel', params.channel)
  if (params.ok && params.ok !== 'all') query.set('ok', params.ok)
  if (params.date) query.set('date', params.date)
  if (params.userId) query.set('user_id', String(params.userId))
  return request<GatewayUsagePage>(`/gateway/usage?${query.toString()}`, {
    signal: params.signal,
  })
}

/** 调用统计：本日 / 本周 / 本月 / 自定义区间。 */
export const getGatewayStats = (params: {
  period: GatewayStatsPeriod
  date?: string | null
  from?: string | null
  to?: string | null
  userId?: number | null
  signal?: AbortSignal
}) => {
  const query = new URLSearchParams({ period: params.period })
  if (params.date) query.set('date', params.date)
  if (params.from) query.set('start', params.from)
  if (params.to) query.set('end', params.to)
  if (params.userId) query.set('user_id', String(params.userId))
  return request<GatewayStats>(`/gateway/stats?${query.toString()}`, { signal: params.signal })
}

/** 取回完整 Key（属主或管理员）；旧 Key 会 409。 */
export const getGatewayKeySecret = (id: number) =>
  request<GatewayKeySecret>(`/gateway/keys/${id}/secret`)

/** 重建一把 Key 的值（旧值立即失效）；旧版本只存哈希的 Key 靠它变成可复制。 */
export const rotateGatewayKey = (id: number) =>
  request<GatewayKeySecret>(`/gateway/keys/${id}/rotate`, { method: 'POST' })

/** ZM（芝麻）调用统计：旧芝麻网关「网关监控」的口径，按手机号聚合。 */
export const getZmStats = (phone?: string | null, signal?: AbortSignal) => {
  const query = phone && phone.trim() ? `?phone=${encodeURIComponent(phone.trim())}` : ''
  return request<ZmStats>(`/gateway/zm-stats${query}`, { signal })
}

export const getGatewayChannels = (userId?: number | null, signal?: AbortSignal) =>
  request<{ channels: GatewayChannel[] }>(`/gateway/channels${userScope(userId)}`, { signal })

/* --------------------------------------------------------------------------- */
/* 签到配置：勾选参与自动签到的账号（芝麻等无签到能力的平台不出现）                 */
/* --------------------------------------------------------------------------- */

export const getCheckinConfig = (signal?: AbortSignal) =>
  request<CheckinConfig>('/checkin/config', { signal })

export const putCheckinConfig = (body: CheckinConfigUpdate) =>
  request<CheckinConfig>('/checkin/config', { method: 'PUT', body })

/* --------------------------------------------------------------------------- */
/* 芝麻通道：手机号 + 短信验证码                                                   */
/* --------------------------------------------------------------------------- */

const passwordPost = <T>(path: string, body: object = {}) =>
  request<T>(`/zhima/password/${path}`, { method: 'POST', body })

export const zhimaCaptcha = () => passwordPost<{ image: string; code_id: string }>('captcha')
export const zhimaPasswordLogin = (body: {
  name: string; password: string; code: string; code_id: string; account_id?: string
}) => passwordPost<ZhimaLoginResult & { reminder: boolean }>('login', body)
export const zhimaResetSms = (phone: string) => passwordPost<{ sms_id: string }>('reset/sms', { phone })
export const zhimaResetPassword = (body: {
  phone: string; password: string; sms_code: string; sms_id: string
}) => passwordPost<{ reset: boolean }>('reset', body)

export const sendZhimaSms = (phone: string) =>
  request<ZhimaSmsResult>('/zhima/sms', { method: 'POST', body: { phone } })

/**
 * 通用短信验证码入口（POST /auth/sms/code）：登录方式为 SMS 的平台（目前芝麻）
 * 在「添加账号」抽屉里直接用它发码，不需要先建账号。
 */
export const sendSmsCode = (platformId: string, phone: string) =>
  request<SmsCodeResult>('/auth/sms/code', {
    method: 'POST',
    body: { platform_id: platformId, phone },
  })

export const loginZhima = (phone: string, code: string, captchaId?: string | null) =>
  request<ZhimaLoginResult>('/zhima/login', {
    method: 'POST',
    body: { phone, code, ...(captchaId ? { captcha_id: captchaId } : {}) },
  })

/**
 * 浏览器 Token 登录（POST /zhima/token）：短信被风控收不到时，
 * 用芝麻网页版登录后从开发者工具复制的 access token 直接建号。
 */
export const loginZhimaToken = (token: string, refreshToken?: string | null) =>
  request<ZhimaTokenLoginResult>('/zhima/token', {
    method: 'POST',
    body: { token, ...(refreshToken ? { refresh_token: refreshToken } : {}) },
  })

export const refreshZhima = (accountId: string) =>
  request<{ ok: boolean; expires_at: number | null }>(
    `/zhima/accounts/${encodeURIComponent(accountId)}/refresh`,
    { method: 'POST' },
  )

/* --------------------------------------------------------------------------- */
/* 用户：管理员管理所有人，普通用户只看自己                                       */
/* --------------------------------------------------------------------------- */

export const getUsers = (signal?: AbortSignal) =>
  request<{ users: HubUser[] }>('/users', { signal })

export const createUser = (username: string, password: string, role: UserRole) =>
  request<{ id: number }>('/users', { method: 'POST', body: { username, password, role } })

export const patchUser = (
  id: number,
  patch: { password?: string; role?: UserRole; enabled?: boolean },
) => request<{ ok: boolean }>(`/users/${id}`, { method: 'PATCH', body: patch })

export const deleteUser = (id: number) => request<void>(`/users/${id}`, { method: 'DELETE' })

export const changePassword = (oldPassword: string, newPassword: string) =>
  request<{ ok: boolean }>('/users/me/password', {
    method: 'POST',
    body: { old_password: oldPassword, new_password: newPassword },
  })
