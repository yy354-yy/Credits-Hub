<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import PageHeader from '@/components/chronicle/PageHeader.vue'
import StatCard from '@/components/chronicle/StatCard.vue'
import BalanceTrendChart from '@/components/overview/BalanceTrendChart.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import EmptyState from '@/components/EmptyState.vue'
import ErrorState from '@/components/ErrorState.vue'
import SkeletonBlock from '@/components/SkeletonBlock.vue'
import TaskDrawer from '@/components/TaskDrawer.vue'
import RunTable from '@/components/RunTable.vue'
import AccountCreateDrawer from '@/components/accounts/AccountCreateDrawer.vue'
import {
  DEFAULT_TIMEZONE,
  accountCountsSubline,
  bucketAccounts,
  claimableAccounts,
  describeNextRun,
  incidentLabelText,
  incidentSummaryText,
  readAccounts,
  readCheckin,
  readGeneratedAt,
  splitIncidents,
} from '@/components/overview/overviewMetrics'
import { useSummaryStore } from '@/stores/summary'
import { usePlatformsStore } from '@/stores/platforms'
import { useAccountsStore } from '@/stores/accounts'
import { useTodayStore } from '@/stores/today'
import { useBalancesStore } from '@/stores/balances'
import { useUiStore } from '@/stores/ui'
import { request } from '@/api/client'

import { getJob, postCheckin } from '@/api/endpoints'
import {
  authStatusMeta,
  describeError,
  describeSkipCode,
  explainJobError,
  isActiveState,
  isAttentionState,
  isSettledState,
  jobStateMeta,
  todayStatusMeta,
  type Tone,
} from '@/utils/status'
import { formatAmount, formatBalance, formatDateTime, formatRelative, sumDecimals, todayIsoIn, unitLabel } from '@/utils/format'
import { startPoller, type Poller } from '@/utils/polling'
import type { Account, Job, JobState } from '@/api/types'

const summary = useSummaryStore()
const platforms = usePlatformsStore()
const accounts = useAccountsStore()
const today = useTodayStore()
const balances = useBalancesStore()
const ui = useUiStore()

const selectedJobId = ref<string | null>(null)
const drawerOpen = ref(false)
const busyAccountId = ref<string | null>(null)
const rowFeedback = ref<Record<string, { tone: Tone; text: string }>>({})
const loginTarget = ref<Account | null>(null)
const drawerLoginAccount = computed(() => {
  const account = loginTarget.value
  if (!account) return null
  return {
    id: account.id,
    label: account.label,
    platformId: account.platform_id,
    region: platforms.byId.get(account.platform_id)?.region,
  }
})

interface BatchRow {
  jobId: string
  accountId: string
  label: string
  state: JobState | 'PENDING' | 'SKIPPED'
  note: string
}

const batchRows = ref<BatchRow[]>([])
const batchRunning = ref(false)

let poller: Poller | null = null
let clockTimer: number | null = null
/** 相对时间要自己走：只靠数据刷新的话，「更新于 1 分钟前」会一直停在原地。 */
const nowTick = ref(Date.now())

const timezone = computed(() => summary.data?.timezone ?? DEFAULT_TIMEZONE)
/** 业务日期以服务端为准；拿不到时按业务时区算今天，不能用 UTC 硬切。 */
const businessDate = computed(
  () => summary.data?.business_date ?? todayIsoIn(timezone.value),
)

/* ---------- 口径：账号分组、今日进度、可领合计、异常 ---------- */

function platformOf(account: Account) {
  return platforms.byId.get(account.platform_id)
}

/** 启用 + 平台已接入真实接口 + 当前可写 + 非仅人工。 */
function isLive(account: Account): boolean {
  const platform = platformOf(account)
  return Boolean(account.enabled && account.live_enabled !== false && platform?.live_enabled && !platform.manual_only)
}

function isManual(account: Account): boolean {
  return platformOf(account)?.manual_only === true
}

const selectedId = ref('')
const selected = computed(() => accounts.items.find(a => a.id === selectedId.value))
const inScope = (id: string | null) => !selectedId.value || id === selectedId.value
const scopedAccounts = computed(() => accounts.items.filter(a => inScope(a.id)))
const canClaim = (a: Account) => !!platformOf(a)?.capabilities.includes('CHECKIN_CLAIM')
const handled = ref<string[]>([])
const savingReminder = ref(false)
let reminderRevision = 0
watch(businessDate, () => { handled.value = [] })
async function markHandled(key?: string) {
  if (savingReminder.value) return
  const date = businessDate.value
  savingReminder.value = true
  try {
    const result = await request<{ handled: string[] }>('/summary/handled', {
      method: 'POST', body: { date, key: key ?? null },
    })
    reminderRevision++
    if (businessDate.value === date) handled.value = result.handled
    ui.notify('success', key ? '已处理，今日不再提醒' : '已恢复今日提醒')
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    savingReminder.value = false
  }
}
const pending = (key: string) => !handled.value.includes(key)

const buckets = computed(() =>
  bucketAccounts(scopedAccounts.value.filter(canClaim), {
    isLive,
    isManualOnly: isManual,
  }),
)

function platformName(platformId: string): string {
  return platforms.byId.get(platformId)?.display_name ?? platformId
}

function jobOf(accountId: string): Job | null {
  return today.checkinByAccount.get(accountId) ?? null
}

function checkinStateOf(accountId: string): string | null {
  return jobOf(accountId)?.state ?? null
}

const claimable = computed(() => claimableAccounts(buckets.value, checkinStateOf))

const accountsLoaded = computed(() => accounts.loaded)
const progressReady = computed(() => accounts.loaded && platforms.loaded && today.loaded)

/**
 * G2：后端 summary.checkin 是「已签 x/y」的唯一来源（expected/signed/need_login）。
 * 该字段自 schema 4 起稳定，不再保留本地估算回退；字段缺失时直接显示 —。
 */
const backendCheckin = computed(() => readCheckin(summary.data))
const backendAccounts = computed(() => readAccounts(summary.data))

const signedValue = computed(() => {
  if (selected.value) {
    if (!canClaim(selected.value)) return '不支持'
    if (!today.loaded || today.error) return '—'
    const job = jobOf(selectedId.value)
    return job ? jobStateMeta(job.state).label : '未签到'
  }
  const backend = backendCheckin.value
  if (!backend) return '—'
  return backend.expected > 0 ? `${backend.signed} / ${backend.expected}` : '—'
})
const signedNote = computed(() => {
  if (selected.value) return selected.value.enabled ? authStatusMeta(selected.value.auth_status).label : '账号已停用' 
  const backend = backendCheckin.value
  if (!backend) return ''
  if (backend.expected === 0) return '今天没有可签到的账号'
  const remaining = Math.max(backend.expected - backend.signed, 0)
  if (remaining > 0) return `${remaining} 个还没签`
  return '今天都签完了'
})
/** 已登录账号单列：只读后端 summary.checkin.need_login，不再用账号列表凑。 */
const needLoginCount = computed(() => selected.value ? 0 : backendCheckin.value?.need_login ?? 0)
/** 账号总数：只读后端 summary.accounts，字段缺失时隐藏这行。 */
const accountCountsText = computed(() =>
  !selected.value && backendAccounts.value ? accountCountsSubline(backendAccounts.value) : '',
)

const accountBalances = computed(() => {
  const snapshots = new Map(balances.items.map(item => [item.account_id, item]))
  return scopedAccounts.value.flatMap(account => {
    const snapshot = snapshots.get(account.id)
    if (!snapshot && !selectedId.value && !platformOf(account)?.capabilities.includes('BALANCE_READ')) return []
    const stale = !!snapshot && (snapshot.stale || nowTick.value - Date.parse(snapshot.observed_at) > 900000)
    const unlimited = account.platform_id === 'openrouter' && snapshot?.observed_at && snapshot.remaining == null
    return [{
      id: account.id,
      label: account.label,
      platform: platformName(account.platform_id),
      amount: unlimited ? '未设限额' : formatBalance(snapshot?.remaining),
      unit: snapshot?.remaining != null ? unitLabel(snapshot.unit) : '',
      status: !account.enabled ? '已停用' : !snapshot ? '暂无快照' : stale ? '快照过期' : '',
      observed: snapshot?.observed_at ? formatDateTime(snapshot.observed_at, timezone.value) : '',
    }]
  })
})

const incidentSplit = computed(() => splitIncidents((summary.data?.incidents ?? []).filter(i => inScope(i.account_id)
    && pending('incident:' + i.id)
    && !allTodos.value.some(t => t.job?.id === i.id || (i.kind === 'AUTH_REQUIRED' && t.action === 'login' && i.account_id === t.account.id))
    && !(i.kind === 'EXPIRY' && balances.items.some(b => b.account_id === i.account_id && b.buckets?.some(bucket => bucket.expires_at === i.created_at)))), scopedAccounts.value))
const incidents = computed(() => incidentSplit.value.actionable)
const incidentTotal = computed(() => incidents.value.length + todoItems.value.filter(t => t.action !== 'checkin').length)
const archivedIncidentCount = computed(() => incidentSplit.value.archived.length)

const nextRun = computed(() => describeNextRun(selectedId.value ? accounts.schedules[selectedId.value]?.next_run_at : summary.data?.next_run_at, timezone.value, nowTick.value))

/** 「更新于」只读后端 generated_at（数据生成时刻）；缺失时整行不显示。 */
const generatedAt = computed(() => readGeneratedAt(summary.data))
const updatedText = computed(() =>
  generatedAt.value ? formatRelative(generatedAt.value, nowTick.value) : '',
)

/* ---------- 加载 / 错误 / 空态 ---------- */

const refreshing = computed(
  () => summary.refreshing || accounts.loading || balances.loading || today.loading,
)
const firstLoading = computed(
  () => !summary.data && (summary.loading || accounts.loading || platforms.loading),
)
const fatalError = computed(() => Boolean(summary.error) && !summary.data && !firstLoading.value)
const noAccounts = computed(() => accountsLoaded.value && accounts.items.length === 0)

/** 部分接口失败时如实列出，不把空数组当「0 个账号」。 */
const warnings = computed(() => {
  const list: string[] = []
  if (summary.error) {
    list.push(summary.data ? `${summary.error}（当前显示上次成功读取的数据）` : summary.error)
  }
  if (accounts.error) list.push(`账号列表：${accounts.error}`)
  if (platforms.error) list.push(`平台列表：${platforms.error}`)
  if (balances.error) list.push(`额度：${balances.error}`)
  if (today.error) list.push(`今日任务：${today.error}`)
  return list
})

interface TodoItem {
  key: string
  account: Account
  tone: Tone
  icon: string
  label: string
  note: string
  action: 'login' | 'checkin' | 'view'
  job: Job | null
}

const allTodos = computed<TodoItem[]>(() => {
  const items: TodoItem[] = []
  for (const account of scopedAccounts.value) {
    if (!account.enabled || isManual(account)) continue
    if (!isLive(account) && !(account.auth_status !== 'VALID' && platformOf(account)?.login_methods?.length)) continue
    if (!canClaim(account) && account.auth_status === 'VALID') continue
    const job = jobOf(account.id)
    if (account.auth_status !== 'VALID') {
      const meta = authStatusMeta(account.auth_status)
      items.push({
        key: `auth:${account.id}`,
        account,
        tone: meta.tone,
        icon: meta.icon,
        label: meta.label,
        note: `${platformName(account.platform_id)} · 请重新授权`,
        action: 'login',
        job,
      })
      continue
    }
    if (!canClaim(account)) continue
    if (job && (job.state === 'SUCCESS' || job.state === 'ALREADY')) continue
    if (job && isAttentionState(job.state)) {
      const meta = jobStateMeta(job.state)
      items.push({
        key: `job:${job.id}:${job.state}`,
        account,
        tone: meta.tone,
        icon: meta.icon,
        label: meta.label,
        note: job.state === 'AUTH_REQUIRED'
          ? '当前账号已授权，上次签到未完成，请重新签到'
          : explainJobError(job) ?? meta.hint ?? `${platformName(account.platform_id)} · 点开看详情`,
        action: 'view',
        job,
      })
      continue
    }
    if (job && isActiveState(job.state)) continue
    if (account.eligibility === 'INELIGIBLE' || account.eligibility === 'INACTIVE') continue
    const meta = todayStatusMeta(null)
    items.push({
      key: `checkin:${account.id}`,
      account,
      tone: meta.tone,
      icon: meta.icon,
      label: meta.label,
      note: `${platformName(account.platform_id)} · 点一下签到`,
      action: 'checkin',
      job,
    })
  }
  const priority: Record<TodoItem['action'], number> = { login: 0, view: 1, checkin: 2 }
  return items.sort((a, b) => priority[a.action] - priority[b.action])
})

const batchDone = computed(() => batchRows.value.filter((row) => row.state !== 'PENDING').length)
const batchPercent = computed(() =>
  batchRows.value.length === 0 ? 0 : Math.round((batchDone.value / batchRows.value.length) * 100),
)

/* ---------- F2：额度趋势 + 最近任务 ---------- */

const jobRows = ref<Job[]>([])
const jobsLoading = ref(false)
const jobsError = ref<string | null>(null)
const trendRange = ref<7 | 30>(7)
const todoItems = computed(() => allTodos.value.filter(item => pending(item.key)))
const trendUnit = ref('')

interface CreditDay { date: string; reward?: { amount: string; unit: string } | null }
const activity = ref<CreditDay[]>([])
let activityRequest = 0
async function loadRecentJobs() {
  const id = ++activityRequest
  const revision = reminderRevision
  jobsLoading.value = true
  jobsError.value = null
  try {
    const query = selectedId.value ? '?account_id=' + encodeURIComponent(selectedId.value) : ''
    const data = await request<{ recent: Job[]; checkins: CreditDay[]; handled: string[] }>('/summary/credits' + query)
    if (id !== activityRequest) return
    jobRows.value = data.recent ?? []
    activity.value = data.checkins ?? []
    if (revision === reminderRevision) handled.value = data.handled ?? []
  } catch (err) {
    if (id === activityRequest) jobsError.value = describeError(err)
  } finally {
    if (id === activityRequest) jobsLoading.value = false
  }
}

watch(selectedId, () => {
  jobRows.value = []
  activity.value = []
  batchRows.value = []
  if (selected.value) void accounts.loadSchedules([selected.value], true)
  void loadRecentJobs()
})
watch(() => accounts.items, () => {
  if (selectedId.value && !selected.value) selectedId.value = ''
})

function dayAt(offset: number) {
  return new Date(Date.parse(businessDate.value) - offset * 86400000).toISOString().slice(0, 10)
}
const rewardedJobs = computed(() => activity.value.filter(day =>
  day.date >= dayAt(trendRange.value - 1) && day.reward?.unit && /^-?\d+(\.\d+)?$/.test(day.reward.amount),
))

const trendUnits = computed(() => {
  const counts = new Map<string, number>()
  for (const job of rewardedJobs.value) {
    const unit = job.reward?.unit ?? ''
    counts.set(unit, (counts.get(unit) ?? 0) + 1)
  }
  return [...counts.entries()].sort((a, b) => b[1] - a[1]).map(([unit]) => unit)
})

watch(
  trendUnits,
  (units) => {
    if (!units.includes(trendUnit.value)) trendUnit.value = units[0] ?? ''
  },
  { immediate: true },
)

const trendPoints = computed(() => {
  const unit = trendUnit.value
  if (!unit) return []
  const byDate = new Map<string, string[]>()
  for (const job of rewardedJobs.value) {
    if (job.reward?.unit !== unit || !job.reward.amount) continue
    const day = job.date
    if (day === '—') continue
    const list = byDate.get(day) ?? []
    list.push(job.reward.amount)
    byDate.set(day, list)
  }
  const points: { date: string; value: number }[] = []
  for (let offset = trendRange.value - 1; offset >= 0; offset -= 1) {
    const day = dayAt(offset)
    const values = byDate.get(day) ?? []
    const total = values.length > 0 ? Number(sumDecimals(values) ?? '0') : 0
    points.push({ date: day, value: Number.isFinite(total) ? total : 0 })
  }
  return points
})

const trendTotal = computed(() => {
  const values = rewardedJobs.value.flatMap(day => day.reward?.unit === trendUnit.value ? [day.reward.amount] : [])
  const total = sumDecimals(values)
  return total === null ? '—' : formatAmount(total)
})

/** 7 天内到期的额度包：数据来自既有 /balances，不新增指标来源。 */
const expiringBuckets = computed(() => {
  const now = nowTick.value
  const rows: { key: string; account: string; amount: string; unit: string; expiresAt: string; days: number }[] = []
  for (const balance of balances.items) {
    if (!inScope(balance.account_id)) continue
    for (const [index, bucket] of (balance.buckets ?? []).entries()) {
      if (!bucket.expires_at) continue
      const time = Date.parse(bucket.expires_at)
      if (Number.isNaN(time)) continue
      const days = Math.ceil((time - now) / 86_400_000)
      if (days < 0 || days > 7) continue
      rows.push({
        key: `${balance.account_id}:${bucket.expires_at}:${index}`,
        account: accounts.find(balance.account_id)?.label ?? balance.account_id,
        amount: formatBalance(bucket.remaining),
        unit: unitLabel(balance.unit),
        expiresAt: formatDateTime(bucket.expires_at, timezone.value),
        days,
      })
    }
  }
  return rows.filter(row => pending(row.key)).sort((a, b) => a.days - b.days)
})

/** 迷你趋势：统计卡右侧的 7 日签到成功走势（只投影，不新增口径）。 */
const checkinSpark = computed(() => Array.from({ length: 7 }, (_, i) =>
  activity.value.filter(row => row.date === dayAt(6 - i)).length,
))

const checkinSparkPath = computed(() => {
  const values = checkinSpark.value
  const max = Math.max(...values, 1)
  return values
    .map((value, index) => {
      const x = (index / Math.max(values.length - 1, 1)) * 100
      const y = 22 - (value / max) * 20
      return `${index === 0 ? 'M' : 'L'}${x.toFixed(1)} ${y.toFixed(1)}`
    })
    .join(' ')
})


/* ---------- 数据加载 ---------- */

async function loadAll(silent = false, force = false) {
  await Promise.all([
    summary.load(undefined, silent),
    platforms.load(force && !silent),
    accounts.load(force),
    balances.load(force),
  ])
  await Promise.all([
    today.load(businessDate.value, force),
    loadRecentJobs(),
    selected.value ? accounts.loadSchedules([selected.value], force) : Promise.resolve(),
  ])
}

function manualRefresh() {
  void loadAll(false, true)
}

/* ---------- 单账号签到 ---------- */

function openJob(job: Job | null) {
  if (!job) return
  selectedJobId.value = job.id
  drawerOpen.value = true
}

function todayTone(state: JobState | 'PENDING' | 'SKIPPED'): Tone {
  if (state === 'PENDING') return 'info'
  if (state === 'SKIPPED') return 'warning'
  return jobStateMeta(state).tone
}

function todayLabel(state: JobState | 'PENDING' | 'SKIPPED'): string {
  if (state === 'PENDING') return '确认中'
  if (state === 'SKIPPED') return '已跳过'
  return jobStateMeta(state).label
}

function feedbackForJob(job: Job | null): { tone: Tone; text: string } {
  if (!job) return { tone: 'warning', text: '已提交，但暂时没读到结果，请稍后刷新' }
  const meta = jobStateMeta(job.state)
  const reason = explainJobError(job)
  return {
    tone: meta.tone,
    text: reason ? `${meta.label}：${reason}` : meta.label,
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms))
}

/** 轮询到终态，最多等 45 秒；超时返回最后一次读到的任务，不假装成功。 */
async function waitForJob(jobId: string, timeoutMs = 45_000): Promise<Job | null> {
  const startedAt = Date.now()
  let last: Job | null = null
  while (Date.now() - startedAt < timeoutMs) {
    try {
      const detail = await getJob(jobId)
      last = detail.job
      if (isSettledState(detail.job.state)) return detail.job
    } catch {
      /* 单次读取失败就继续等，最终以最后一次为。 */
    }
    await sleep(700)
  }
  return last
}

async function refreshAfterWrite() {
  await loadAll(true, true)
}

async function checkinOne(account: Account) {
  if (!isLive(account)) {
    ui.notify('warning', '该平台尚未接入真实接口')
    return
  }
  if (busyAccountId.value || batchRunning.value) return
  busyAccountId.value = account.id
  delete rowFeedback.value[account.id]
  try {
    const result = await postCheckin([account.id])
    if (result.skipped.length > 0) {
      const text = describeSkipCode(result.skipped[0].code)
      rowFeedback.value[account.id] = { tone: 'warning', text }
      ui.notify('warning', text)
      return
    }
    if (result.job_ids.length === 0) {
      rowFeedback.value[account.id] = { tone: 'warning', text: '任务没有创建成功，请刷新后重试' }
      return
    }
    ui.notify('info', '已提交，正在确认结果…')
    const job = await waitForJob(result.job_ids[0])
    if (job) today.upsert(job)
    const feedback = feedbackForJob(job)
    rowFeedback.value[account.id] = feedback
    ui.notify(feedback.tone === 'danger' ? 'error' : feedback.tone === 'success' ? 'success' : 'warning', feedback.text)
    await refreshAfterWrite()
  } catch (err) {
    const text = describeError(err)
    rowFeedback.value[account.id] = { tone: 'danger', text }
    ui.notify('error', text)
  } finally {
    busyAccountId.value = null
  }
}

function loginOne(account: Account) {
  if (!platformOf(account)?.login_methods?.length) {
    ui.notify('warning', '该平台尚未接入真实接口')
    return
  }
  delete rowFeedback.value[account.id]
  loginTarget.value = account
}

async function onOverviewAuthorized() {
  loginTarget.value = null
  await accounts.load(true)
  await accounts.loadStatuses(true)
  await loadAll(true, true)
  ui.notify('success', '登录状态已刷新')
}

function runTodo(item: TodoItem) {
  if (item.action === 'login') loginOne(item.account)
  else if (item.action === 'view') openJob(item.job)
  else void checkinOne(item.account)
}

/* ---------- 全部签到 ---------- */

async function runAll() {
  if (batchRunning.value) return
  if (claimable.value.length === 0) {
    ui.notify('info', '今天没有可签的账号：要么已经签过，要么需要先处理登录/异常')
    return
  }
  batchRunning.value = true
  batchRows.value = []
  try {
    const result = await postCheckin(claimable.value.map((account) => account.id))
    for (const skip of result.skipped) {
      const account = accounts.items.find((item) => item.id === skip.account_id)
      batchRows.value.push({
        jobId: `skip:${skip.account_id}`,
        accountId: skip.account_id,
        label: account?.label ?? skip.account_id,
        state: 'SKIPPED',
        note: describeSkipCode(skip.code),
      })
    }
    if (result.job_ids.length === 0) {
      ui.notify('warning', '没有创建任何签到任务，请刷新后重试')
      return
    }
    const details = await Promise.all(result.job_ids.map((jobId) => getJob(jobId)))
    batchRows.value = [
      ...batchRows.value,
      ...details.map((detail) => ({
        jobId: detail.job.id,
        accountId: detail.job.account_id,
        label: detail.job.account_label,
        state: isSettledState(detail.job.state) ? detail.job.state : ('PENDING' as const),
        note: isSettledState(detail.job.state)
          ? (explainJobError(detail.job) ?? jobStateMeta(detail.job.state).label)
          : '已提交，正在确认结果…',
      })),
    ]
    await Promise.all(
      details.map(async (detail) => {
        const job = isSettledState(detail.job.state) ? detail.job : await waitForJob(detail.job.id)
        if (!job) return
        today.upsert(job)
        const index = batchRows.value.findIndex((row) => row.jobId === job.id)
        if (index >= 0) {
          batchRows.value[index] = {
            jobId: job.id,
            accountId: job.account_id,
            label: job.account_label,
            state: job.state,
            note: explainJobError(job) ?? jobStateMeta(job.state).label,
          }
        }
      }),
    )
    await refreshAfterWrite()
    const success = batchRows.value.filter((row) => row.state === 'SUCCESS' || row.state === 'ALREADY').length
    const attention = batchRows.value.filter(
      (row) => row.state !== 'PENDING' && row.state !== 'SKIPPED' && !['SUCCESS', 'ALREADY'].includes(row.state),
    ).length
    ui.notify(
      attention > 0 ? 'warning' : 'success',
      `签到完成：${success} 个已签${attention > 0 ? `，${attention} 个需要你处理` : ''}`,
    )
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    batchRunning.value = false
  }
}

/* ---------- 轮询与时钟 ---------- */

function startPolling() {
  poller?.stop()
  let skipFirst = true
  poller = startPoller({
    tick: async () => {
      // 挂载时已经完整读过一次；这里跳过立刻再发一轮，避免首屏重复请求和闪烁。
      if (skipFirst) {
        skipFirst = false
        return false
      }
      await loadAll(true, true)
      return false
    },
    intervalMs: 30_000,
    isHidden: () => document.visibilityState === 'hidden',
  })
}

function startClock() {
  stopClock()
  clockTimer = window.setInterval(() => {
    nowTick.value = Date.now()
  }, 30_000)
}

function stopClock() {
  if (clockTimer !== null) {
    window.clearInterval(clockTimer)
    clockTimer = null
  }
}

function onVisible() {
  if (document.visibilityState !== 'visible') return
  nowTick.value = Date.now()
  if (poller && !poller.stopped) poller.poke()
}

watch(
  () => ui.refreshTick,
  () => void loadAll(false, true),
)

onMounted(() => {
  void loadAll()
  startPolling()
  startClock()
  document.addEventListener('visibilitychange', onVisible)
})

onBeforeUnmount(() => {
  poller?.stop()
  stopClock()
  document.removeEventListener('visibilitychange', onVisible)
})
</script>

<template>
  <div class="page overview-page">
    <PageHeader
      title="额度总览"
      :eyebrow="`${businessDate} · ${timezone}${generatedAt ? ` · 更新于 ${updatedText}` : ''}`"

    >
      <template #actions>
        <select v-model="selectedId" class="select scope-account" aria-label="统计账号" :disabled="batchRunning">
          <option value="">全部可见账号</option>
          <option v-for="a in accounts.items" :key="a.id" :value="a.id">{{ platformName(a.platform_id) }} · {{ a.label }}</option>
        </select>
        <button
          class="btn btn--sm"
          type="button"
          :disabled="refreshing"
          aria-label="刷新总览数据"
          @click="manualRefresh"
        >
          <AppIcon :name="refreshing ? 'spinner' : 'refresh'" :size="14" :class="{ spin: refreshing }" />
          {{ refreshing ? '刷新中…' : '刷新' }}
        </button>
        <RouterLink class="btn btn--sm" to="/accounts">管理账号</RouterLink>
        <button
          class="btn btn--primary btn--sm"
          type="button"
          :disabled="batchRunning || !progressReady || claimable.length === 0"
          :title="claimable.length === 0 ? '今天没有可签的账号' : `提交 ${claimable.length} 个账号的签到`"
          @click="runAll"
        >
          <AppIcon :name="batchRunning ? 'spinner' : 'play'" :size="14" :class="{ spin: batchRunning }" />
          {{ batchRunning ? '签到中…' : selectedId ? '签到此账号' : `全部签到（${claimable.length}）` }}
        </button>
      </template>
    </PageHeader>
    <p class="small muted scope-description">
      {{ selectedId ? '仅统计所选账号，余额为最近快照。' : '已签比例按启用自动签到且符合条件的账号计算，余额按账号分别展示。' }}
      签到入账按业务日期、单位分开合计，每账号每天只计一次。
    </p>

    <ErrorState
      v-if="fatalError"
      :message="summary.error ?? '无法读取总览数据'"
      title="总览加载失败"
      @retry="manualRefresh"
    />

    <template v-else-if="firstLoading">
      <section class="stat-grid" aria-label="今日状态">
        <div v-for="n in 4" :key="n" class="card">
          <SkeletonBlock :rows="2" :height="12" label="正在读取总览" />
        </div>
      </section>
      <section class="card">
        <SkeletonBlock :rows="4" label="正在读取今天要处理的事" />
      </section>
      <section class="card">
        <SkeletonBlock :rows="3" label="正在读取最近异常" />
      </section>
    </template>

    <section v-else-if="noAccounts" class="card">
      <EmptyState
        icon="plus"
        title="还没有账号"
        text="先添加一个账号并完成登录，这里才会出现今天要签的清单和可领额度。"
      >
        <template #action>
          <RouterLink class="btn btn--primary btn--sm" to="/accounts">去添加账号</RouterLink>
        </template>
      </EmptyState>
    </section>

    <template v-else>
      <div v-if="warnings.length > 0" class="alert alert--warning" role="status">
        <AppIcon name="alert-triangle" :size="16" />
        <div class="alert__body">
          <p v-for="warning in warnings" :key="warning">{{ warning }}</p>
          <button class="btn btn--sm" type="button" @click="manualRefresh">重试</button>
        </div>
      </div>

      <div class="dashboard-grid">
        <section class="card overview-chart-card" aria-labelledby="trend-title">
          <div class="overview-chart-head">
            <div>
              <h2 id="trend-title" class="card-title"><AppIcon name="wallet" :size="17" /> 签到入账</h2>
              <p class="card-hint">
                近 {{ trendRange }} 天合计
              </p>
              <div v-if="trendPoints.length" class="income-total tnum">{{ trendTotal }} <small>{{ unitLabel(trendUnit) || trendUnit }}</small></div>
            </div>
            <div class="overview-chart-controls">
              <label v-if="trendUnits.length > 1" class="chart-unit">
                <span class="sr-only">额度单位</span>
                <select v-model="trendUnit" class="select select--sm">
                  <option v-for="unit in trendUnits" :key="unit" :value="unit">{{ unitLabel(unit) || unit }}</option>
                </select>
              </label>
              <span class="segmented" role="group" aria-label="图表时间范围">
                <button
                  class="segmented__btn"
                  :class="{ 'is-active': trendRange === 7 }"
                  type="button"
                  :aria-pressed="trendRange === 7"
                  @click="trendRange = 7"
                >
                  7 天
                </button>
                <button
                  class="segmented__btn"
                  :class="{ 'is-active': trendRange === 30 }"
                  type="button"
                  :aria-pressed="trendRange === 30"
                  @click="trendRange = 30"
                >
                  30 天
                </button>
              </span>
            </div>
          </div>

          <p v-if="jobsError" class="small muted">任务数据读取失败：{{ jobsError }}</p>

          <SkeletonBlock v-if="jobsLoading && jobRows.length === 0" :rows="4" label="正在读取额度趋势" />

          <EmptyState
            v-else-if="trendPoints.length === 0 || !trendUnit"
            icon="activity"
            :title="selected && !canClaim(selected) ? '该账号不支持签到领取' : '还没有签到入账记录'"
            :text="selected && !canClaim(selected) ? '可在当前余额卡片查看最近一次查询结果。' : '签到奖励将按天汇总。'"
          />

          <BalanceTrendChart
            v-else
            :points="trendPoints"
            :unit="unitLabel(trendUnit) || trendUnit"
            :value-suffix="unitLabel(trendUnit) || trendUnit"
          />

          <div v-if="trendPoints.length && trendUnit" class="overview-chart-foot">
            <span class="small muted">
              仅统计已确认的签到奖励
              <template v-if="trendUnit"> {{ unitLabel(trendUnit) || trendUnit }}</template>
            </span>
            <span class="small muted">{{ dayAt(trendRange - 1) }} 至 {{ businessDate }}</span>
          </div>
        </section>

        <section class="stat-grid" aria-label="今日状态">
          <StatCard :label="selectedId ? '今日签到' : '今日已签'">
            <template #icon>
              <span class="stat-icon stat-icon--success"><AppIcon name="check" :size="15" /></span>
            </template>
            <template #value>
              <span :class="{ 'stat-value--unknown': signedValue === '—' }">{{ signedValue }}</span>
            </template>
            <template #note>
              <p v-if="signedNote">{{ signedNote }}</p>
              <p v-if="needLoginCount > 0">待登录 {{ needLoginCount }} 个</p>
              <p v-if="accountCountsText">{{ accountCountsText }}</p>
            </template>
            <template v-if="checkinSpark.some(value => value > 0)" #trend>
              <svg class="spark" viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden="true">
                <path :d="checkinSparkPath" fill="none" stroke="var(--accent)" stroke-width="1.6" />
              </svg>
            </template>
          </StatCard>

          <StatCard label="当前余额">
            <template #icon>
              <span class="stat-icon"><AppIcon name="wallet" :size="15" /></span>
            </template>
            <template #value>
              <span v-if="!accountBalances.length" class="stat-value--unknown">—</span>
              <span v-else class="balance-list" tabindex="0" aria-label="各账号余额">
                <span v-for="row in accountBalances" :key="row.id" class="balance-row" :title="[row.label, row.platform, row.observed].filter(Boolean).join(' · ')">
                  <span class="balance-account">{{ row.label }}</span>
                  <span class="tnum">{{ row.amount }}</span>
                  <small>{{ row.platform }}<span v-if="row.status" class="note--warn"> · {{ row.status }}</span></small>
                  <small>{{ row.unit }}</small>
                </span>
              </span>
            </template>
          </StatCard>

          <StatCard label="异常事件" :tone="incidentTotal > 0 ? 'warning' : 'default'">
            <template #icon>
              <span class="stat-icon" :class="incidentTotal > 0 ? 'stat-icon--warning' : ''">
                <AppIcon name="alert-triangle" :size="15" />
              </span>
            </template>
            <template #value>{{ incidentTotal }}</template>
            <template #note>
              <p>待办 {{ todoItems.length }} 项</p>
              <p v-if="archivedIncidentCount > 0">另有 {{ archivedIncidentCount }} 条历史异常不计入</p>
            </template>
          </StatCard>

          <StatCard
            label="下次自动执行"
            :tone="nextRun?.overdue ? 'warning' : 'default'"
          >
            <template #icon>
              <span class="stat-icon"><AppIcon name="clock" :size="15" /></span>
            </template>
            <template #value>
              <span class="stat-time" :class="{ 'stat-value--unknown': !nextRun }">{{ nextRun ? nextRun.time : '—' }}</span>
            </template>
            <template #note>
              <p>{{ nextRun ? `${nextRun.date} · ${nextRun.relative}` : '没有启用的调度' }}</p>
              <p v-if="nextRun?.overdue" class="note--warn">请到设置页确认调度时间</p>
            </template>
          </StatCard>
        </section>

      </div>
      <section class="card" aria-labelledby="attention-title">
        <div class="card-head">
          <div>
            <h2 id="attention-title" class="card-title"><AppIcon name="alert-circle" :size="17" /> 需要关注</h2>
          </div>
          <button v-if="handled.length" class="btn btn--sm" type="button" :disabled="savingReminder" @click="markHandled()">恢复全部账号今日提醒（{{ handled.length }}）</button>
          <RouterLink class="small" to="/accounts">全部账号</RouterLink>
        </div>

        <EmptyState
          v-if="todoItems.length === 0 && expiringBuckets.length === 0 && incidents.length === 0"
          :icon="progressReady && !platforms.error ? 'check' : 'info'"
          :title="progressReady && !platforms.error ? '暂无待处理事项' : '暂时读不到待办'"
          :text="
            progressReady && !platforms.error
              ? '已处理的提醒今天不再显示，不改变任务结果。'
              : '账号或平台数据没有读全，点上方刷新；这时的「没有待办」不代表真的没有。'
          "
        />

        <template v-else>
          <div v-if="todoItems.length > 0" class="attention-group">
            <p class="attention-group__title">待处理 · {{ todoItems.length }}</p>
            <ul class="attention-list">
              <li v-for="item in todoItems" :key="item.key" class="attention-row">
                <span class="attention-row__icon" :class="`tone-${item.tone}`">
                  <AppIcon :name="item.icon" :size="14" />
                </span>
                <span class="attention-row__body">
                  <span class="attention-row__title" :title="item.account.label">
                    {{ item.account.label }}
                    <span class="badge badge--sm" :class="`badge--${item.tone}`">{{ item.label }}</span>
                  </span>
                  <span class="attention-row__note" :title="item.note">{{ item.note }}</span>
                  <span
                    v-if="rowFeedback[item.account.id]"
                    class="attention-row__note"
                    :class="`tone-${rowFeedback[item.account.id].tone}`"
                  >
                    {{ rowFeedback[item.account.id].text }}
                  </span>
                </span>
                <button
                  v-if="item.action === 'login'"
                  class="btn btn--sm btn--primary"
                  type="button"
                  :disabled="busyAccountId === item.account.id"
                  @click="runTodo(item)"
                >
                  <AppIcon :name="busyAccountId === item.account.id ? 'spinner' : 'key'" :size="13" :class="{ spin: busyAccountId === item.account.id }" />
                  {{ busyAccountId === item.account.id ? '登录中…' : '登录' }}
                </button>
                <button v-else-if="item.action === 'view'" class="btn btn--sm" type="button" @click="runTodo(item)">
                  看详情
                </button>
                <button
                  v-else
                  class="btn btn--sm"
                  type="button"
                  :disabled="busyAccountId === item.account.id || batchRunning"
                  @click="runTodo(item)"
                >
                  <AppIcon :name="busyAccountId === item.account.id ? 'spinner' : 'play'" :size="13" :class="{ spin: busyAccountId === item.account.id }" />
                  {{ busyAccountId === item.account.id ? '签到中…' : '签到' }}
                </button>
                <button v-if="item.action === 'view' && item.job && !isActiveState(item.job.state)"
                  class="btn btn--sm btn--primary" :disabled="!!busyAccountId || batchRunning" @click="checkinOne(item.account)">重新签到</button>
                <button class="btn btn--sm" title="今天不再提醒，不会更改任务结果" :disabled="savingReminder" @click="markHandled(item.key)">已处理</button>
              </li>
            </ul>
          </div>

          <div v-if="expiringBuckets.length > 0" class="attention-group">
            <p class="attention-group__title">即将到期 · {{ expiringBuckets.length }}</p>
            <ul class="attention-list">
              <li v-for="bucket in expiringBuckets" :key="bucket.key" class="attention-row">
                <span class="attention-row__icon tone-warning"><AppIcon name="clock" :size="14" /></span>
                <span class="attention-row__body">
                  <span class="attention-row__title">
                    {{ bucket.account }}
                    <span class="badge badge--sm badge--warning">{{ bucket.days === 0 ? '今天到期' : `${bucket.days} 天后到期` }}</span>
                  </span>
                  <span class="attention-row__note">
                    {{ bucket.amount }} {{ bucket.unit }} · {{ bucket.expiresAt }} 到期
                  </span>
                </span>
                <RouterLink class="btn btn--sm" :to="{ path: '/runs', query: { tab: 'balances' } }">看额度</RouterLink>
                <button class="btn btn--sm" :disabled="savingReminder" @click="markHandled(bucket.key)">已处理</button>
              </li>
            </ul>
          </div>

          <div v-if="incidents.length > 0" class="attention-group">
            <p class="attention-group__title">最近异常 · {{ incidents.length }}</p>
            <ul class="attention-list">
              <li v-for="incident in incidents" :key="incident.id" class="attention-row">
                <span class="attention-row__icon tone-danger"><AppIcon name="alert-circle" :size="14" /></span>
                <span class="attention-row__body">
                  <span class="attention-row__title">
                    {{ incidentLabelText(incident, platformName(incident.platform_id)) }}
                    <StatusBadge :value="incident.kind" kind="incident" size="sm" />
                  </span>
                  <span class="attention-row__note" :title="incident.summary">
                    {{ incidentSummaryText(incident.kind, incident.summary) }} ·
                    {{ formatRelative(incident.created_at, nowTick) }}
                  </span>
                </span>
                <button v-if="incident.kind === 'AUTH_REQUIRED' && incident.account_id && accounts.find(incident.account_id)" class="btn btn--sm btn--primary" @click="loginOne(accounts.find(incident.account_id!)!)">重新授权</button>
                <RouterLink v-else
                  class="btn btn--sm"
                  :to="incident.kind === 'EXPIRY' ? { path: '/runs', query: { tab: 'balances' } } : { path: '/runs' }"
                >
                  {{ incident.kind === 'EXPIRY' ? '看额度' : '查看记录' }}
                </RouterLink>
                <button class="btn btn--sm" :disabled="savingReminder" @click="markHandled('incident:' + incident.id)">已处理</button>
              </li>
            </ul>
          </div>
        </template>

        <p v-if="archivedIncidentCount > 0" class="small muted attention-archived">
          另有 {{ archivedIncidentCount }} 条历史异常来自已归档账号，未计入上方数字。
        </p>
      </section>

      <section v-if="batchRows.length > 0 || batchRunning" class="card" aria-labelledby="batch-title">
        <div class="card-head">
          <h2 id="batch-title" class="card-title">签到结果</h2>
          <span class="small muted" aria-live="polite">{{ batchDone }} / {{ batchRows.length }} 已确认</span>
        </div>
        <div class="progress" role="progressbar" :aria-valuenow="batchPercent" aria-valuemin="0" aria-valuemax="100">
          <span class="progress__bar" :style="{ width: `${batchPercent}%` }"></span>
        </div>
        <ul class="batch-list">
          <li v-for="row in batchRows" :key="row.jobId" class="batch-row">
            <span class="batch-row__label" :title="row.label">{{ row.label }}</span>
            <span class="batch-row__state">
              <span class="badge" :class="`badge--${todayTone(row.state)}`">
                <AppIcon :name="row.state === 'PENDING' ? 'spinner' : todayTone(row.state) === 'success' ? 'check' : 'info'" :size="12" :class="{ spin: row.state === 'PENDING' }" />
                {{ todayLabel(row.state) }}
              </span>
            </span>
            <span class="batch-row__note small muted" :title="row.note">{{ row.note }}</span>
          </li>
        </ul>
      </section>

      <section class="card" aria-labelledby="recent-title">
        <div class="card-head">
          <div>
            <h2 id="recent-title" class="card-title"><AppIcon name="clock" :size="17" /> 最近任务</h2>
          </div>
          <RouterLink class="small" to="/runs">全部记录</RouterLink>
        </div>
        <RunTable
          :jobs="jobRows.slice(0, 8)"
          :loading="jobsLoading && jobRows.length === 0"
          empty-title="今天还没有任务"
          empty-text="签到或查余额后会显示在这里，结果以任务终态为准。"
          @select="openJob"
        />
      </section>
    </template>

    <AccountCreateDrawer
      :open="Boolean(loginTarget)"
      :platforms="platforms.items"
      :login-account="drawerLoginAccount"
      @close="loginTarget = null"
      @authorized="onOverviewAuthorized"
    />

    <TaskDrawer :open="drawerOpen" :job-id="selectedJobId" @close="drawerOpen = false" />
  </div>
</template>

<style scoped>
.overview-page {
  gap: 18px;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.stat-icon {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface-raised);
  color: var(--muted);
}

.stat-icon--success {
  color: var(--success);
  border-color: color-mix(in srgb, var(--success) 30%, var(--border));
  background: var(--success-soft);
}

.stat-icon--warning {
  color: var(--warning);
  border-color: color-mix(in srgb, var(--warning) 30%, var(--border));
  background: var(--warning-soft);
}

.stat-value--unknown {
  color: var(--muted);
}

.stat-time {
  font-size: 24px;
  font-weight: 650;
  letter-spacing: -0.01em;
}

.balance-list {
  display: block;
  width: 100%;
  max-height: 148px;
  overflow-y: auto;
  scrollbar-width: thin;
  letter-spacing: normal;
}
.balance-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, auto);
  align-items: baseline;
  gap: 2px 8px;
  padding: 6px 0;
  font-size: 14px;
  line-height: 1.3;
  text-align: left;
  white-space: normal;
  overflow-wrap: anywhere;
}
.balance-row + .balance-row { border-top: 1px solid var(--border); }
.balance-row > :nth-child(even) { text-align: right; }
.balance-row small { font-size: 11px; font-weight: 400; color: var(--muted); }
.balance-account { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.spark {
  width: 100%;
  height: 24px;
  opacity: 0.7;
}

.note--warn {
  color: var(--warning);
}

.overview-chart-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.overview-chart-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.overview-chart-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.chart-unit .select {
  min-width: 132px;
}

.segmented {
  display: inline-flex;
  padding: 2px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-subtle);
}

.segmented__btn {
  height: 26px;
  padding: 0 10px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--muted);
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
}

.segmented__btn:hover {
  color: var(--text);
}

.segmented__btn.is-active {
  background: var(--surface);
  color: var(--text);
  box-shadow: var(--shadow-card);
  font-weight: 600;
}

.overview-chart-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 2px;
}

.overview-chart-foot strong {
  color: var(--text);
}

.attention-group + .attention-group {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}

.attention-group__title {
  margin-bottom: 4px;
  color: var(--muted);
  font-size: 11px;
  line-height: 16px;
  letter-spacing: 0.06em;
}

.attention-list {
  display: flex;
  flex-direction: column;
}

.attention-row {
  display: flex;
  gap: 10px;
  align-items: center;
  min-height: 52px;
  padding: 7px 0;
  border-bottom: 1px solid var(--border);
}

.attention-row:last-child {
  border-bottom: 0;
}

.attention-row__icon {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: var(--surface-raised);
}

.attention-row__body {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}

.attention-row__title {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  font-size: 13px;
  font-weight: 600;
  min-width: 0;
}

.attention-row__note {
  color: var(--muted);
  font-size: 12px;
  line-height: 18px;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.attention-archived {
  margin-top: 10px;
}

.progress {
  height: 6px;
  border-radius: 999px;
  background: var(--surface-raised);
  overflow: hidden;
  margin-bottom: 12px;
}

.progress__bar {
  display: block;
  height: 100%;
  background: var(--accent);
  transition: width 240ms ease;
}

.batch-list {
  display: flex;
  flex-direction: column;
}

.batch-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1.4fr);
  gap: 10px;
  align-items: center;
  min-height: 40px;
  padding: 6px 0;
  border-bottom: 1px solid var(--border);
}

.batch-row:last-child {
  border-bottom: 0;
}

.batch-row__label {
  font-size: 13px;
  font-weight: 500;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.batch-row__note {
  min-width: 0;
}

.tone-success {
  color: var(--success);
}

.tone-warning {
  color: var(--warning);
}

.tone-danger {
  color: var(--danger);
}

.tone-info {
  color: var(--muted);
}

.alert__body p {
  margin: 0;
}

.alert__body p + p {
  margin-top: 4px;
}

.alert__body .btn {
  margin-top: 8px;
}

@media (max-width: 1100px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 767px) {
  .stat-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .attention-row {
    grid-template-columns: auto minmax(0, 1fr);
    grid-template-areas:
      'icon body'
      'action action';
    row-gap: 6px;
    align-items: start;
  }

  .attention-row__icon {
    grid-area: icon;
  }

  .attention-row__body {
    grid-area: body;
  }

  .attention-row > .btn {
    grid-area: action;
    justify-self: end;
  }

  .attention-row__note {
    white-space: normal;
  }

  .batch-row {
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-areas:
      'label state'
      'note note';
  }

  .batch-row__label {
    grid-area: label;
  }

  .batch-row__state {
    grid-area: state;
    justify-self: end;
  }

  .batch-row__note {
    grid-area: note;
  }

  .overview-chart-controls {
    width: 100%;
    justify-content: space-between;
  }
}

.dashboard-grid {
  display: grid;
  gap: 16px;
  grid-template-columns: minmax(0, 1fr);
}
#trend-title { display: flex; align-items: center; gap: 9px; }
#trend-title :deep(svg) { color: var(--primary); }
.income-total { font-size: 30px; font-weight: 600; letter-spacing: -.035em; overflow-wrap: anywhere; }
.income-total small { color: var(--muted); font-size: 13px; font-weight: 500; }
.overview-chart-card :deep(.trend) { margin-block: auto; }
@media (min-width: 1200px) {
  .dashboard-grid { grid-template-columns: minmax(0, 1.6fr) minmax(380px, 1fr); }
  .dashboard-grid .stat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
  .stat-grid :deep(.chronicle-stat) { justify-content: center; gap: 12px; overflow-wrap: anywhere; }
}
.scope-account { width:auto; max-width:min(100%,260px); }
.scope-description { line-height:1.7; }
@media(max-width:767px){
  .overview-page .attention-row { display:flex; flex-wrap:wrap; gap:8px; }
  .attention-row .attention-row__body { flex:1 0 calc(100% - 44px); }
  .scope-account { width:100%; max-width:100%; }
}
</style>
