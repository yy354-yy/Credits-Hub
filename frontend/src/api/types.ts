/**
 * 与 CONTRACT.md（冻结 v1）一一对应的类型。
 * 只声明契约中出现的字段；未知字段一律不渲染。
 */

export type AuthStatus = 'UNCONFIGURED' | 'VALID' | 'EXPIRED' | 'REVOKED' | 'REVIEW'

export type Eligibility = 'UNKNOWN' | 'ELIGIBLE' | 'INELIGIBLE' | 'INACTIVE'

export type JobState =
  | 'QUEUED'
  | 'RUNNING'
  | 'RECONCILE'
  | 'RETRY_WAIT'
  | 'SUCCESS'
  | 'ALREADY'
  | 'INELIGIBLE'
  | 'INACTIVE'
  | 'AUTH_REQUIRED'
  | 'WAIT_WINDOW'
  | 'NEEDS_HUMAN'
  | 'DRIFT'
  | 'FAILED'
  | 'EXPIRED'
  | 'CANCELLED'

export type Operation = 'CHECKIN' | 'BALANCE' | 'VALIDATE'

export type JobMode = 'LIVE'

export type JobSource = 'SCHEDULE' | 'MANUAL' | 'RECOVERY'

export type Completeness = 'EXACT' | 'PARTIAL' | 'UNKNOWN'

export type Capability =
  | 'BALANCE_READ'
  | 'CHECKIN_STATUS'
  | 'CHECKIN_CLAIM'
  | 'VALIDATE'
  | 'MANUAL_ONLY'

/** 实际生效的授权通道（CONTRACT §11.2）。未知值不渲染。 */
export type AuthorizationMode = 'SESSION_JSON' | 'CLI_AUTH'

export interface ExternalAccount {
  masked_uid: string | null
  nickname: string | null
}

export type NotificationMode = 'none' | 'webhook' | 'email'

export interface Page<T> {
  items: T[]
  next_cursor: string | null
}

export type UserRole = 'admin' | 'user'

export interface SessionInfo {
  username: string
  csrf_token: string
  expires_at: string
  role?: UserRole
  user_id?: number | null
}

/** CONTRACT §12 / M21：官方登录会话状态；token 不在浏览器出现。 */
export type AuthSessionState = 'PENDING' | 'AUTHORIZED' | 'EXPIRED' | 'FAILED' | 'CANCELED'
export type AuthSessionRegion = 'CN' | 'GLOBAL'

/** M21 §1：平台声明的登录方式，前端按此渲染入口，不硬编码平台。 */
export type LoginMethod = 'QR' | 'DEVICE_CODE' | 'PAT' | 'IMPORT' | 'SMS'

export interface AuthSessionAccount {
  id: string
  label: string
  masked_uid: string | null
}

export interface AuthSessionStart {
  id: string
  state: AuthSessionState
  account?: AuthSessionAccount | null
  auth_url?: string | null
  /** M21 §2.1：DEVICE_CODE 会话返回的验证码与官方授权页地址。 */
  user_code?: string | null
  verify_url?: string | null
  expires_at: string
  poll_after_ms?: number | null
  safe_reason?: string | null
}

export interface AuthSession {
  id: string
  state: AuthSessionState
  account: AuthSessionAccount | null
  auth_url?: string | null
  user_code?: string | null
  verify_url?: string | null
  expires_at: string
  poll_after_ms?: number | null
  safe_reason?: string | null
}

export interface TokenRefreshResponse {
  refreshed: boolean
  expires_at: string | null
}

export interface Problem {
  code: string
  message: string
  trace_id?: string | null
}

export interface Platform {
  platform_id: string
  display_name: string
  region: string
  unit: string
  contract_version: string
  evidence: string
  approval_ref: string | null
  capabilities: Capability[]
  /** M21 §1：缺失表示后端早于 M21；显式空数组表示没有可用登录方式。 */
  login_methods?: LoginMethod[]
  live_enabled: boolean
  manual_only: boolean
  account_count: number
  disabled_reason: string | null
  /** 可转发分类：可签到且 API 网关可代理。 */
  forwardable?: boolean
  /** 供应商分类：可转发 / 仅签到 / 仅人工 / 其他。 */
  category?: 'forwardable' | 'checkin_only' | 'manual_only' | 'other' | string
}

export interface Account {
  id: string
  platform_id: string
  label: string
  auth_status: AuthStatus
  eligibility: Eligibility
  enabled: boolean
  live_enabled: boolean
  capabilities: Capability[]
  masked_subject: string | null
  last_checked_at: string | null
  created_at: string
  updated_at: string
}

export interface Schedule {
  account_id: string
  timezone: string
  local_time: string
  fallback_time: string | null
  window_start: string
  window_end: string
  enabled: boolean
  next_run_at: string | null
}

export interface JobResult {
  outcome: string
  eligibility: Eligibility | null
  unit: string | null
  reward: { amount: string; unit: string } | null
  balance: { remaining: string | null; total: string | null; completeness: Completeness } | null
  observed_at: string | null
  evidence: string | null
  remote_activity_id: string | null
  remote_receipt_id: string | null
  live: boolean
  contract_version: string | null
  safe_reason: string | null
}

export interface Job {
  id: string
  account_id: string
  platform_id: string
  account_label: string
  operation: Operation
  business_date: string
  mode: JobMode
  source: JobSource
  state: JobState
  attempts: number
  due_at: string | null
  deadline_at: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
  error_code: string | null
  trace_id: string | null
  result: JobResult | null
}

export interface JobPhase {
  attempt_no: number
  phase: string
  state: string
  started_at: string | null
  finished_at: string | null
  http_status: number | null
  safe_code: string | null
  safe_message: string | null
}

export interface JobDetail {
  job: Job
  phases: JobPhase[]
}

export interface SkippedJob {
  account_id: string
  code: string
}

export interface CheckinResponse {
  job_ids: string[]
  skipped: SkippedJob[]
}

export interface CachedBalance {
  account_id: string
  observed_at: string
}

export interface BalanceJobResponse {
  job_ids: string[]
  skipped: SkippedJob[]
  cached: CachedBalance[]
}

export interface BalanceBucket {
  label: string
  remaining: string | null
  total: string | null
  expires_at: string | null
}

export interface BalanceView {
  account_id: string
  platform_id: string
  unit: string
  remaining: string | null
  total: string | null
  observed_at: string
  completeness: Completeness
  source: string
  stale: boolean
  buckets: BalanceBucket[]
}

export interface BalanceHistoryPoint {
  observed_at: string
  remaining: string | null
  total: string | null
  completeness: Completeness
}

export interface BalanceHistory {
  account_id: string
  unit: string
  points: BalanceHistoryPoint[]
  gaps: string[]
}

export interface SummaryCounts {
  executed: number
  success: number
  already: number
  need_human: number
  pending: number
  by_state: Partial<Record<JobState, number>>
}

export interface PlatformTotal {
  platform_id: string
  unit: string
  remaining: string | null
  observed_at: string | null
  completeness: Completeness
  stale: boolean
  accounts: number
}

export type IncidentKind = 'DRIFT' | 'AUTH_REQUIRED' | 'NEEDS_HUMAN' | 'EXPIRY'

export interface Incident {
  id: string
  kind: IncidentKind
  platform_id: string
  account_id: string | null
  account_label: string | null
  summary: string
  created_at: string
}

export interface Summary {
  business_date: string
  timezone: string
  counts: SummaryCounts
  next_run_at: string | null
  platform_totals: PlatformTotal[]
  incidents: Incident[]
}

export interface NotificationSettings {
  mode: NotificationMode
  configured: boolean
  webhook_host_allowlist: string[]
  webhook_url?: string | null
  email_masked?: string | null
}

export interface PlatformPolicy {
  platform_id: string
  live_allowed: boolean
  manual_only: boolean
  reason: string
}

export interface Settings {
  timezone: string
  paused: boolean
  live_enabled_global: boolean
  retention_days: number
  notification: NotificationSettings
  platform_policy: PlatformPolicy[]
  version: string
}

export interface SettingsUpdate {
  timezone?: string
  paused?: boolean
  retention_days?: number
  notification?: {
    mode: NotificationMode
    webhook_url?: string
  }
}

export interface TestNotificationResponse {
  outbox_id: string
}

/* --------------------------------------------------------------------------- */
/* 系统公告（/announcements）与外部通知渠道（/notifications/channels）             */
/* --------------------------------------------------------------------------- */

export type AnnouncementLevel = 'info' | 'warning' | 'critical'
export type AnnouncementStatus = 'draft' | 'published' | 'offline'

export interface Announcement {
  id: number | string
  title: string
  body: string
  level: AnnouncementLevel
  pinned: boolean
  status: AnnouncementStatus
  published_at: string | null
  expires_at: string | null
  created_at: string | null
  updated_at: string | null
}

export interface AnnouncementPayload {
  title: string
  body: string
  level?: AnnouncementLevel
  pinned?: boolean
  expires_at?: string | null
  /** 可选定时发布时间（ISO 时间）；到期后才进入 /announcements/active。 */
  publish_at?: string | null
}

export type NotificationChannelType = 'feishu' | 'wechat' | 'email' | 'webhook'

export type NotificationEvent =
  | 'announcement.published'
  | 'checkin.failed'
  | 'balance.low'
  | 'auth.expired'
  | 'test'

export interface NotificationChannelConfig {
  webhook_url?: string
  has_webhook_url?: boolean
  smtp_host?: string
  smtp_port?: number
  smtp_username?: string
  smtp_password?: string
  has_smtp_password?: boolean
  from_addr?: string
  to_addrs?: string[]
  use_tls?: boolean
  [key: string]: unknown
}

export interface NotificationChannel {
  id: number | string
  channel: NotificationChannelType
  name: string
  enabled: boolean
  events: string[]
  config: NotificationChannelConfig
  created_at?: string | number
  updated_at?: string | number
}

export interface NotificationChannelsResponse {
  items: NotificationChannel[]
  events: string[]
}

export interface NotificationChannelPayload {
  channel: NotificationChannelType
  name: string
  enabled?: boolean
  config: NotificationChannelConfig
  events?: string[]
}

export interface HealthReady {
  status: 'ready' | 'degraded'
  schema_version?: number
  queue_heartbeat_at?: string
  live_enabled?: boolean
}

export interface ProbeResult {
  outcome: string | null
  http_status: number | null
  safe_reason: string | null
}

/** GET /accounts/{id}/authorization/status —— 永不含凭据值。 */
export interface AuthorizationStatus {
  account_id: string
  auth_status?: AuthStatus
  mode?: AuthorizationMode | null
  external_account?: ExternalAccount | null
  expires_at?: string | null
  /** 后端确认该凭据健康且可由调度器自动续期（目前仅芝麻通道）。 */
  auto_refresh?: boolean
  last_probe_result?: ProbeResult | null
  last_probe_at?: string | null
  /** v1 旧字段：后端未升级时仍可能返回，仅作兼容，不用于推断 mode。 */
  format?: string | null
  captured_at?: string | null
  expires_hint?: string | null
}

export interface CancelResponse {
  id: string
  state: 'CANCELLED'
}

export interface ScheduleUpdate {
  timezone: string
  local_time: string
  fallback_time: string | null
  window_start: string
  window_end: string
  enabled: boolean
}

export interface AccountFilters {
  platform?: string
  status?: string
  cursor?: string
  limit?: number
  /** 传入 platform 时后端额外返回 groups 分组。 */
  groupBy?: 'platform'
}

export interface AccountGroup {
  platform_id: string
  display_name: string
  count: number
  items: Account[]
  /** 后端兼容字段，可按需使用。 */
  region?: string
  unit?: string
  forwardable?: boolean
  account_count?: number
  accounts?: Account[]
}

export interface JobFilters {
  date?: string
  platform_id?: string
  state?: string
  cursor?: string
  limit?: number
}

export interface ApiMessageResponse {
  message?: string
}

/* --------------------------------------------------------------------------- */
/* 网关（/api/v1/gateway/*）与用户管理（/api/v1/users）                          */
/* 时间戳为 Unix 秒；密钥原文只在创建响应里出现一次。                            */
/* --------------------------------------------------------------------------- */

export interface HubUser {
  id: number
  username: string
  role: UserRole
  enabled: number
  created_at: number
  updated_at: number
}

export interface GatewayKey {
  id: number
  user_id: number
  username: string | null
  name: string
  prefix: string
  /** 逗号分隔的通道白名单；空串表示全部通道 */
  channels: string
  /**
   * 允许消费的账号 id 列表；空数组表示全部账号（默认）。
   * 旧版后端可能不返回该字段，前端按空数组处理。
   */
  account_ids?: string[]
  rpm_limit: number
  daily_limit: number
  enabled: number
  created_at: number
  last_used_at: number | null
  /** 服务端留有可解密的完整 Key 才能「复制」；旧 Key 为 false。 */
  has_secret?: boolean
}

export interface GatewayKeyCreated {
  key: string
  note: string
  prefix: string
}

/** GET /gateway/keys/{id}/secret */
export interface GatewayKeySecret {
  key: string
  prefix: string
}

/** GET /gateway/key-accounts 返回的可选消费账号。 */
export interface GatewayKeyAccount {
  id: string
  label: string
  platform_id: string
  channel: string
  owner_user_id?: number | null
  shared?: boolean
  enabled?: boolean | number
  auth_status?: string | null
}

/** 通道池里的一个账号：calls/tokens 由网关流水累计，last_used 是时间戳（秒）。 */
export interface GatewayPoolAccount {
  id: string
  label: string
  calls: number
  tokens: number
  last_used: number | null
}

export type GatewayModelsStatus = 'upstream' | 'cached' | 'static' | 'unavailable'

/**
 * GET /gateway/channels 的通道项。
 * 后端已只返回「可代理且当前可用」的通道；不再返回账号池明细。
 */
export interface GatewayChannel {
  channel: string
  title: string
  platform_id: string
  available?: boolean
  models: string[]
  models_status?: GatewayModelsStatus | string
  models_error?: string | null
}

export interface GatewayUsageRow {
  id: number
  user_id: number | null
  username: string | null
  key_id: number | null
  channel: string
  model: string
  endpoint: string
  status: number
  tokens_in: number
  tokens_out: number
  ms: number
  stream: number
  created_at: number
}

export interface GatewayTotals {
  calls: number
  tokens: number
  errors: number
  today_calls: number
}

/** GET /gateway/usage：一页调用记录（默认 10 条）。 */
export interface GatewayUsageRowMeta {
  key_name: string | null
  account_id: string | null
}

export interface GatewayUsageRowFull extends GatewayUsageRow, GatewayUsageRowMeta {}

export interface GatewayUsagePage {
  items: GatewayUsageRowFull[]
  total: number
  page: number
  page_size: number
  pages: number
  totals: GatewayTotals
}

export type GatewayStatsPeriod = 'today' | 'week' | 'month' | 'custom'

export interface GatewayStatBucket {
  slot: number
  calls: number
  errors: number
  tokens: number
}

export interface GatewayStatChannel {
  channel: string
  calls: number
  errors: number
  tokens: number
  success_rate: number | null
}

export interface GatewayStatModel {
  channel: string
  model: string
  calls: number
  tokens: number
}

/** 积分通道：remaining/consumed 为 null 表示没有真实余额快照，不猜。 */
export interface GatewayStatPoints {
  channel: string
  platform_id: string
  unit: string | null
  remaining: number | null
  consumed: number | null
  accounts: number
  observed_at: string | null
}

export interface GatewayStats {
  period: GatewayStatsPeriod
  label: string
  from: string
  to: string
  bucket: 'hour' | 'day'
  calls: number
  ok_calls: number
  errors: number
  success_rate: number | null
  tokens_in: number
  tokens_out: number
  tokens: number
  avg_ms: number
  streams: number
  series: GatewayStatBucket[]
  channels: GatewayStatChannel[]
  models: GatewayStatModel[]
  points: GatewayStatPoints[]
}

/** ZM（芝麻）调用统计：旧芝麻网关「网关监控」的口径，按手机号聚合。 */
export interface ZmStatRow {
  account_id: string | null
  phone: string
  alias: string | null
  cnt: number
  today_cnt: number
  tokens: number
  succ: number
  last: string
  last_at: number | null
}

export interface ZmStats {
  phone: string | null
  accounts: number
  active_today: number
  today_requests: number
  today_tokens: number
  week_requests: number
  week_tokens: number
  month_requests: number
  month_tokens: number
  total_requests: number
  total_tokens: number
  detail: ZmStatRow[]
  generated_at: string
}

/** GET /api/v1/checkin/config：只列支持签到的平台账号（芝麻不出现）。 */
export interface CheckinConfigAccount {
  id: string
  label: string
  platform_id: string
  platform_name: string
  account_enabled: boolean
  auth_status: string
  selected: boolean
  local_time: string | null
  next_run_at: string | null
  note: string | null
}

export interface CheckinConfig {
  timezone: string
  local_time: string
  fallback_time: string | null
  window_start: string
  window_end: string
  account_ids: string[]
  accounts: CheckinConfigAccount[]
  platforms: string[]
}

export interface CheckinConfigUpdate {
  timezone: string
  local_time: string
  fallback_time: string | null
  window_start: string
  window_end: string
  account_ids: string[]
}

/** 芝麻通道：手机号 + 短信验证码登录（凭据只存服务端）。 */
export interface ZhimaSmsResult {
  sent: boolean
  phone: string
  captcha_id: string | null
}

export interface ZhimaLoginResult {
  account_id: string
  label: string
  auth_status: string
}

/** 芝麻浏览器 Token 登录结果（POST /zhima/token）。 */
export interface ZhimaTokenLoginResult {
  account_id: string
  label: string
  auth_status: string
  expires_at: number | null
  models: number
  has_refresh_token: boolean
}

/** 通用短信验证码结果（POST /auth/sms/code），手机号已脱敏。 */
export interface SmsCodeResult {
  sent: boolean
  phone: string
  captcha_id: string | null
}
