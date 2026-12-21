<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import EmptyState from '@/components/EmptyState.vue'
import ErrorState from '@/components/ErrorState.vue'
import RunTable from '@/components/RunTable.vue'
import TaskDrawer from '@/components/TaskDrawer.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import AppModal from '@/components/AppModal.vue'
import ScheduleEditor from '@/components/ScheduleEditor.vue'
import AccountCard from '@/components/accounts/AccountCard.vue'
import AccountTable from '@/components/accounts/AccountTable.vue'
import AccountCreateDrawer from '@/components/accounts/AccountCreateDrawer.vue'
import RenameAccountDialog from '@/components/accounts/RenameAccountDialog.vue'
import { usePlatformsStore } from '@/stores/platforms'
import { useAccountsStore } from '@/stores/accounts'
import { useBalancesStore } from '@/stores/balances'
import { useTodayStore } from '@/stores/today'
import { useSettingsStore } from '@/stores/settings'
import { useUiStore } from '@/stores/ui'
import { getAccounts, getJobs } from '@/api/endpoints'
import {
  accountNeedsAttention,
  providerAuthModes,
  providerAvailabilityMeta,
  providerInitial,
  regionLabel,
  supportsBalance,
  supportsCheckin,
  type CapabilityState,
} from '@/utils/statusMap'
import { LOGIN_METHOD_META, canLoginPlatform, supportedLoginMethods } from '@/utils/loginMethods'
import { describeError, type Tone } from '@/utils/status'
import { formatBalance, formatDateTime, todayIsoIn, unitLabel } from '@/utils/format'
import { buildAccountVM, type AccountVM } from '@/utils/accountVm'
import { useAccountActions } from '@/composables/useAccountActions'
import type { Account, Job, Platform } from '@/api/types'

type TabKey = 'accounts' | 'balances' | 'runs' | 'info'

const ALL_TABS: { key: TabKey; label: string }[] = [
  { key: 'accounts', label: '账号列表' },
  { key: 'balances', label: '额度明细' },
  { key: 'runs', label: '执行记录' },
  { key: 'info', label: '平台接入说明' },
]

const PAGE_SIZE = 12

const CAPABILITY_LABEL: Record<string, string> = {
  BALANCE_READ: '余额查询',
  CHECKIN_STATUS: '签到状态',
  CHECKIN_CLAIM: '签到领取',
  VALIDATE: '登录校验',
  MANUAL_ONLY: '仅人工',
}

const AUTH_FILTERS = [
  { value: '', label: '全部登录状态' },
  { value: 'VALID', label: '已登录' },
  { value: 'UNCONFIGURED', label: '未登录' },
  { value: 'EXPIRED', label: '登录已过期' },
  { value: 'REVOKED', label: '已解除授权' },
  { value: 'REVIEW', label: '待校验' },
]

const route = useRoute()
const router = useRouter()
const platforms = usePlatformsStore()
const accounts = useAccountsStore()
const balances = useBalancesStore()
const today = useTodayStore()
const settings = useSettingsStore()
const ui = useUiStore()
const actions = useAccountActions()

function queryText(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function normalizeTab(value: unknown): TabKey {
  const text = queryText(value)
  return ALL_TABS.some((item) => item.key === text) ? (text as TabKey) : 'accounts'
}

const providerId = computed(() => String(route.params.providerId ?? ''))
const platform = computed<Platform | null>(() => platforms.byId.get(providerId.value) ?? null)
const platformAccounts = computed(() =>
  accounts.items.filter((account) => account.platform_id === providerId.value),
)

const availabilityMeta = computed(() =>
  platform.value ? providerAvailabilityMeta(platform.value) : null,
)
const authModes = computed(() =>
  platform.value ? providerAuthModes(platformAccounts.value, accounts.statuses) : [],
)
const authModeText = computed(() => (authModes.value.length > 0 ? authModes.value.join(' / ') : '—'))

const businessDate = computed(() => today.date ?? todayIsoIn(settings.data?.timezone))
const statsReady = computed(() => accounts.loaded && today.loaded)

const authorizedCount = computed(
  () => platformAccounts.value.filter((account) => account.auth_status === 'VALID').length,
)
const signedCount = computed(
  () =>
    platformAccounts.value.filter((account) => {
      const state = today.checkinByAccount.get(account.id)?.state
      return state === 'SUCCESS' || state === 'ALREADY'
    }).length,
)
const attentionCount = computed(
  () =>
    platformAccounts.value.filter((account) =>
      accountNeedsAttention(account, today.checkinByAccount.get(account.id) ?? null),
    ).length,
)

const canCheckin = computed(() => (platform.value ? supportsCheckin(platform.value) : false))
const canBalance = computed(() => (platform.value ? supportsBalance(platform.value) : false))
const tabs = computed(() => ALL_TABS.filter((item) => item.key !== 'balances' || canBalance.value))
const loginMethods = computed(() =>
  platform.value ? supportedLoginMethods(platform.value) : [],
)
const loginMethodText = computed(() =>
  loginMethods.value.length > 0
    ? loginMethods.value.map((item) => LOGIN_METHOD_META[item].label).join(' / ')
    : '尚未接入',
)

const addDisabledReason = computed(() => {
  if (!platform.value) return '平台不存在'
  if (platform.value.manual_only) return '该平台仅人工，系统不创建自动账号'
  if (!platform.value.capabilities.some((capability) => capability !== 'MANUAL_ONLY')) {
    return '该平台尚未接入自动能力'
  }
  // 登录不是写操作：只要后端给了登录方式就能在这里添加账号（芝麻这类
  // 只做转发的通道 live_enabled=false，但一样要绑定手机号账号）。
  if (!canLoginPlatform(platform.value)) return '该平台没有可用的登录方式'
  return ''
})

const tab = ref<TabKey>(normalizeTab(route.query.tab))
watch(
  canBalance,
  (value) => {
    if (!value && tab.value === 'balances') tab.value = 'accounts'
  },
  { immediate: true },
)
const authFilter = ref('')
const pageIds = ref<string[]>([])
const nextCursor = ref<string | null>(null)
const pageLoading = ref(false)
const pageError = ref<string | null>(null)
const pageLoaded = ref(false)
const highlightedId = ref<string | null>(null)

const jobs = ref<Job[]>([])
const jobsCursor = ref<string | null>(null)
const jobsLoading = ref(false)
const jobsError = ref<string | null>(null)
const jobsLoaded = ref(false)
const runAccountFilter = ref('')
const selectedJobId = ref<string | null>(null)
const drawerOpen = ref(false)

const balanceAccountFilter = ref('')

const newOpen = ref(false)
const loginTarget = ref<AccountVM | null>(null)
const createDrawerOpen = computed(() => newOpen.value || Boolean(loginTarget.value))
const drawerLoginAccount = computed(() =>
  loginTarget.value
    ? {
        id: loginTarget.value.id,
        label: loginTarget.value.label,
        platformId: loginTarget.value.platformId,
        region: platform.value?.region ?? loginTarget.value.platformRegion,
      }
    : null,
)
const renameTarget = ref<AccountVM | null>(null)
const renameError = ref<string | null>(null)
const scheduleAccountId = ref<string | null>(null)
const checkinTarget = ref<AccountVM | null>(null)
const confirmState = ref<{ kind: 'delete' | 'revoke'; account: AccountVM } | null>(null)

let listAbort: AbortController | null = null
let jobsAbort: AbortController | null = null

const initialLoading = computed(
  () => !platforms.loaded || !accounts.loaded || !today.loaded || platforms.loading,
)

function abortAll() {
  listAbort?.abort()
  jobsAbort?.abort()
  actions.abortAll()
}

const pageItems = computed(() =>
  pageIds.value
    .map((id) => accounts.find(id))
    .filter((account): account is Account => Boolean(account)),
)

function vmOf(account: Account): AccountVM {
  return buildAccountVM(account, {
    platform: platform.value,
    balances: balances.items.filter((item) => item.account_id === account.id),
    status: accounts.statuses[account.id] ?? null,
    job: today.checkinByAccount.get(account.id) ?? null,
    schedule: accounts.schedules[account.id] ?? null,
  })
}

const pageVms = computed(() => pageItems.value.map(vmOf))
const allVms = computed(() => platformAccounts.value.map(vmOf))

const balanceDisabledReason = computed(() => {
  if (!platform.value?.live_enabled) return '该平台尚未接入真实接口'
  if (!canBalance.value) return '该平台未提供余额查询'
  if (authorizedCount.value === 0) return '没有已授权账号'
  return ''
})

const checkinLabel = '确认真实签到'

const confirmTitle = computed(() =>
  confirmState.value?.kind === 'delete' ? '删除账号' : '解除本站授权',
)
const confirmMessage = computed(() => {
  const account = confirmState.value?.account
  if (!account) return ''
  if (confirmState.value?.kind === 'delete') {
    return `将删除「${account.label}」（${account.platformName}）：先停止调度，再清理本站保存的授权凭据；账号不再出现在列表中。不会注销第三方官方登录，脱敏历史记录按后端保留。`
  }
  return `将解除「${account.label}」（${account.platformName}）在本站的绑定并清理本站保存的凭据，之后不会自动签到。不会注销第三方官方登录。`
})

function setHighlight(id: string | null) {
  highlightedId.value = id
}

function scrollToAccount(id: string) {
  const element =
    document.getElementById(`account-${id}`) ?? document.getElementById(`account-row-${id}`)
  element?.scrollIntoView({ block: 'center', behavior: 'smooth' })
}

async function loadPage(reset = false) {
  if (!providerId.value) return
  listAbort?.abort()
  const ctrl = new AbortController()
  listAbort = ctrl
  if (reset) {
    pageIds.value = []
    nextCursor.value = null
    pageLoaded.value = false
  }
  pageLoading.value = true
  pageError.value = null
  try {
    const data = await getAccounts(
      {
        platform: providerId.value,
        status: authFilter.value || undefined,
        limit: PAGE_SIZE,
        cursor: reset ? undefined : nextCursor.value ?? undefined,
      },
      ctrl.signal,
    )
    if (ctrl.signal.aborted) return
    accounts.merge(data.items)
    const ids = data.items.map((account) => account.id)
    pageIds.value = reset ? ids : [...pageIds.value, ...ids]
    nextCursor.value = data.next_cursor
    pageLoaded.value = true
    await accounts.loadSchedules(pageItems.value)
  } catch (err) {
    if (ctrl.signal.aborted) return
    pageError.value = describeError(err)
  } finally {
    if (!ctrl.signal.aborted) pageLoading.value = false
  }
}

async function loadJobs(reset = false) {
  if (!providerId.value) return
  jobsAbort?.abort()
  const ctrl = new AbortController()
  jobsAbort = ctrl
  if (reset) {
    jobs.value = []
    jobsCursor.value = null
    jobsLoaded.value = false
  }
  jobsLoading.value = true
  jobsError.value = null
  try {
    const data = await getJobs(
      {
        platform_id: providerId.value,
        limit: 20,
        cursor: reset ? undefined : jobsCursor.value ?? undefined,
      },
      ctrl.signal,
    )
    if (ctrl.signal.aborted) return
    jobs.value = reset ? data.items : [...jobs.value, ...data.items]
    jobsCursor.value = data.next_cursor
    jobsLoaded.value = true
  } catch (err) {
    if (ctrl.signal.aborted) return
    jobsError.value = describeError(err)
  } finally {
    if (!ctrl.signal.aborted) jobsLoading.value = false
  }
}

async function ensureBase(force = false) {
  await Promise.all([platforms.load(force), accounts.load(force), settings.load(force)])
  await Promise.all([accounts.loadStatuses(force), balances.load(force)])
  await today.load(businessDate.value, force)
}

async function reloadAfterWrite() {
  await accounts.load(true)
  await accounts.loadStatuses(true)
  await balances.load(true)
  await today.load(businessDate.value, true)
  await loadPage(true)
}

async function refreshAll(force = false) {
  await ensureBase(force)
  if (!platform.value) return
  await loadPage(true)
  if (tab.value === 'runs') await loadJobs(true)
}

/** 从全局账号页跳来：跨页定位目标账号并高亮；找不到时如实提示。 */
async function locateFromQuery() {
  const target = queryText(route.query.account)
  if (!target) {
    highlightedId.value = null
    return
  }
  if (authFilter.value) authFilter.value = ''
  await loadPage(true)
  let guard = 0
  while (!pageIds.value.includes(target) && nextCursor.value && guard < 30) {
    await loadPage(false)
    guard += 1
  }
  if (!pageIds.value.includes(target)) {
    ui.notify('warning', '目标账号不在当前平台列表，可能已归档或链接有误')
    highlightedId.value = null
    return
  }
  highlightedId.value = target
  await nextTick()
  scrollToAccount(target)
}

watch(
  () => ui.refreshTick,
  () => void refreshAll(true),
)

watch(
  providerId,
  async () => {
    abortAll()
    pageIds.value = []
    nextCursor.value = null
    pageLoaded.value = false
    pageError.value = null
    jobs.value = []
    jobsCursor.value = null
    jobsLoaded.value = false
    selectedJobId.value = null
    drawerOpen.value = false
    confirmState.value = null
    newOpen.value = false
    renameTarget.value = null
    scheduleAccountId.value = null
    checkinTarget.value = null
    highlightedId.value = null
    tab.value = normalizeTab(route.query.tab)

    await ensureBase(false)
    if (!platform.value) return
    await loadPage(true)
    if (tab.value === 'runs') await loadJobs(true)
    await locateFromQuery()
  },
  { immediate: true },
)

watch(authFilter, () => void loadPage(true))

watch(
  () => route.query.account,
  (value) => {
    if (value) void locateFromQuery()
  },
)

function syncTabQuery() {
  const current = queryText(route.query.tab) || 'accounts'
  if (current === tab.value) return
  const query = { ...route.query }
  if (tab.value === 'accounts') delete query.tab
  else query.tab = tab.value
  void router.replace({ query })
}

watch(tab, (next) => {
  syncTabQuery()
  if (!platform.value) return
  if (next === 'runs' && !jobsLoaded.value) void loadJobs(true)
})

watch(
  () => route.query.tab,
  (value) => {
    const next = normalizeTab(value)
    if (next !== tab.value) tab.value = next
  },
)

function selectTab(next: TabKey) {
  tab.value = next
}

function onTabKey(event: KeyboardEvent, index: number) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  let next = index
  if (event.key === 'ArrowLeft') next = (index - 1 + tabs.value.length) % tabs.value.length
  if (event.key === 'ArrowRight') next = (index + 1) % tabs.value.length
  if (event.key === 'Home') next = 0
  if (event.key === 'End') next = tabs.value.length - 1
  tab.value = tabs.value[next].key
  void nextTick(() => document.getElementById(`provider-tab-${tabs.value[next].key}`)?.focus())
}

function openJob(job: Job) {
  selectedJobId.value = job.id
  drawerOpen.value = true
}

function openJobById(jobId: string) {
  selectedJobId.value = jobId
  drawerOpen.value = true
}

function onQueryBalance(account: AccountVM) {
  void actions.queryBalance(account)
}

function requestCheckin(account: AccountVM) {
  if (!account.canCheckin) {
    ui.notify('warning', account.checkinReason)
    return
  }
  checkinTarget.value = account
}

async function confirmCheckin() {
  const target = checkinTarget.value
  checkinTarget.value = null
  if (target) await actions.checkin(target)
}

function onLogin(account: AccountVM) {
  newOpen.value = false
  loginTarget.value = account
}

function closeCreateDrawer() {
  newOpen.value = false
  loginTarget.value = null
}

async function onDrawerAuthorized(accountId: string) {
  loginTarget.value = null
  await onAuthorized(accountId)
}

function onRefresh(account: AccountVM) {
  void actions.refreshToken(account)
}

function onToggle(account: AccountVM) {
  void actions.toggle(account)
}

function onRename(account: AccountVM) {
  renameError.value = null
  renameTarget.value = account
}

async function saveRename(label: string) {
  const target = renameTarget.value
  if (!target) return
  renameError.value = null
  const ok = await actions.rename(target, label)
  if (ok) renameTarget.value = null
  else renameError.value = '改名失败，请查看页面提示'
}

function openSchedule(account: AccountVM) {
  scheduleAccountId.value = account.id
}

function goBalance(account: AccountVM) {
  balanceAccountFilter.value = account.id
  tab.value = 'balances'
}

function goRuns(account: AccountVM) {
  runAccountFilter.value = account.id
  tab.value = 'runs'
}

function requestConfirm(kind: 'delete' | 'revoke', account: AccountVM) {
  confirmState.value = { kind, account }
}

async function runConfirm() {
  const state = confirmState.value
  if (!state) return
  const ok = state.kind === 'delete' ? await actions.remove(state.account) : await actions.revoke(state.account)
  if (ok) {
    confirmState.value = null
    highlightedId.value = null
    await reloadAfterWrite()
  }
}

async function refreshBalances() {
  if (actions.batchBusy.value) return
  if (balanceDisabledReason.value) {
    ui.notify('warning', balanceDisabledReason.value)
    return
  }
  const ready = allVms.value.filter((account) => account.canQueryBalance)
  if (ready.length === 0) {
    ui.notify('warning', '没有可查询余额的账号')
    return
  }
  const skipped = allVms.value.length - ready.length
  if (skipped > 0) ui.notify('info', `将查询 ${ready.length} 个账号，跳过 ${skipped} 个不符合条件的账号`)
  await actions.batch('balance', allVms.value)
  await loadPage(true)
}

function openNewAccount() {
  if (addDisabledReason.value) {
    ui.notify('warning', addDisabledReason.value)
    return
  }
  newOpen.value = true
}

async function onAccountCreated(account: Account) {
  await reloadAfterWrite()
  tab.value = 'accounts'
  highlightedId.value = account.id
  await nextTick()
  scrollToAccount(account.id)
}

async function onAuthorized(accountId: string) {
  await reloadAfterWrite()
  setHighlight(accountId)
  await nextTick()
  scrollToAccount(accountId)
}

const accountOptions = computed(() => platformAccounts.value)

const visibleBalanceRows = computed(() =>
  balances.items.filter(
    (item) =>
      item.platform_id === providerId.value &&
      (!balanceAccountFilter.value || item.account_id === balanceAccountFilter.value),
  ),
)

const visibleJobs = computed(() =>
  runAccountFilter.value
    ? jobs.value.filter((job) => job.account_id === runAccountFilter.value)
    : jobs.value,
)

function capLabel(capability: string): string {
  return CAPABILITY_LABEL[capability] ?? capability
}

function capabilityStateLabel(state: CapabilityState): string {
  if (state === 'VERIFIED_ALLOWED') return '已允许'
  if (state === 'MANUAL_ONLY') return '仅人工'
  if (state === 'DENIED') return '不支持'
  return '能力未验证'
}

function capabilityTone(state: CapabilityState): Tone {
  if (state === 'VERIFIED_ALLOWED') return 'success'
  if (state === 'UNKNOWN') return 'warning'
  return 'muted'
}

function capabilityStateOf(capability: string): CapabilityState {
  if (!platform.value) return 'DENIED'
  if (platform.value.manual_only) {
    return platform.value.capabilities.includes('MANUAL_ONLY') ? 'MANUAL_ONLY' : 'DENIED'
  }
  if (!(platform.value.capabilities as string[]).includes(capability)) return 'DENIED'
  return platform.value.live_enabled ? 'VERIFIED_ALLOWED' : 'UNKNOWN'
}

onBeforeUnmount(() => {
  abortAll()
})
</script>

<template>
  <div class="page provider-detail">
    <div v-if="initialLoading" class="provider-loading" aria-busy="true" aria-label="正在加载平台">
      <div class="skeleton skeleton--line" style="width: 28%; height: 26px"></div>
      <div class="skeleton skeleton--line" style="width: 64%"></div>
      <div class="skeleton skeleton--line" style="width: 100%; height: 88px"></div>
    </div>

    <ErrorState
      v-else-if="platforms.error"
      :message="platforms.error"
      title="平台列表加载失败"
      @retry="refreshAll(true)"
    />

    <div v-else-if="!platform" class="empty-state" role="alert">
      <span class="empty-state__icon" aria-hidden="true">
        <AppIcon name="alert-circle" :size="20" />
      </span>
      <p class="empty-state__title">找不到这个平台</p>
      <p class="empty-state__text">
        链接中的平台标识「{{ providerId }}」不在后端返回的平台列表中。它可能已停用，或地址有误。
      </p>
      <RouterLink class="btn btn--sm" to="/providers">
        <AppIcon name="arrow-left" :size="14" />
        返回供应商列表
      </RouterLink>
    </div>

    <template v-else>
      <RouterLink class="back-link" to="/providers">
        <AppIcon name="arrow-left" :size="14" />
        供应商
      </RouterLink>

      <header class="provider-header">
        <div class="provider-header__identity">
          <span class="provider-header__mark" aria-hidden="true">{{ providerInitial(platform.display_name) }}</span>
          <div class="provider-header__names">
            <div class="provider-header__title-row">
              <h1 class="page-title">{{ platform.display_name }}</h1>
              <span v-if="availabilityMeta" class="badge" :class="`badge--${availabilityMeta.tone}`">
                <AppIcon :name="availabilityMeta.icon" :size="12" />
                {{ availabilityMeta.label }}
              </span>
            </div>
            <p class="provider-header__meta">
              {{ regionLabel(platform.region) }} · {{ unitLabel(platform.unit) }} · 登录方式 {{ loginMethodText }}
            </p>
            <p v-if="addDisabledReason" class="provider-header__reason">
              {{ addDisabledReason }}
            </p>
          </div>
        </div>

        <div class="provider-header__actions">
          <button
            v-if="canBalance"
            class="btn"
            type="button"
            :disabled="actions.batchBusy.value || Boolean(balanceDisabledReason)"
            :title="balanceDisabledReason || '为符合条件账号刷新余额'"
            @click="refreshBalances"
          >
            <AppIcon :name="actions.batchBusy.value ? 'spinner' : 'refresh'" :size="15" />
            {{ actions.batchBusy.value ? '刷新中…' : '刷新余额' }}
          </button>
          <button
            class="btn btn--primary"
            type="button"
            :disabled="Boolean(addDisabledReason)"
            :title="addDisabledReason || '在当前平台创建账号'"
            @click="openNewAccount"
          >
            <AppIcon name="plus" :size="15" />
            添加账号
          </button>
        </div>
      </header>

      <section class="provider-stats" aria-label="平台摘要">
        <div class="provider-stat">
          <span class="provider-stat__label">账号总数</span>
          <span class="provider-stat__value">{{ platform.account_count }}</span>
        </div>
        <div class="provider-stat">
          <span class="provider-stat__label">已授权</span>
          <span class="provider-stat__value">{{ statsReady ? authorizedCount : '—' }}</span>
          <span class="provider-stat__hint">共 {{ platform.account_count }} 个账号</span>
        </div>
        <div class="provider-stat">
          <span class="provider-stat__label">今日签到</span>
          <span class="provider-stat__value">
            {{ canCheckin && statsReady ? `${signedCount} / ${platformAccounts.length}` : '—' }}
          </span>
          <span class="provider-stat__hint">{{ canCheckin ? '已确认签到 / 账号数' : '该平台不支持签到' }}</span>
        </div>
        <div class="provider-stat">
          <span class="provider-stat__label">待处理</span>
          <span class="provider-stat__value" :class="{ 'is-warning': attentionCount > 0 }">
            {{ statsReady ? attentionCount : '—' }}
          </span>
          <span class="provider-stat__hint">登录失效或异常任务</span>
        </div>
      </section>

      <div class="provider-tabs" role="tablist" aria-label="平台详情">
        <button
          v-for="(item, index) in tabs"
          :id="`provider-tab-${item.key}`"
          :key="item.key"
          class="provider-tab"
          :class="{ 'is-active': tab === item.key }"
          type="button"
          role="tab"
          :aria-selected="tab === item.key"
          :aria-controls="`provider-panel-${item.key}`"
          :tabindex="tab === item.key ? 0 : -1"
          @click="selectTab(item.key)"
          @keydown="onTabKey($event, index)"
        >
          {{ item.label }}
        </button>
      </div>

      <section
        v-show="tab === 'accounts'"
        id="provider-panel-accounts"
        class="provider-panel"
        role="tabpanel"
        aria-labelledby="provider-tab-accounts"
      >
        <div class="panel-toolbar">
          <div class="panel-toolbar__filters">
            <label class="panel-filter">
              <span class="sr-only">按登录状态筛选</span>
              <select v-model="authFilter" class="select">
                <option v-for="item in AUTH_FILTERS" :key="item.value" :value="item.value">{{ item.label }}</option>
              </select>
            </label>
            <span class="view-toggle" role="group" aria-label="账号视图">
              <button
                class="view-toggle__btn"
                :class="{ 'is-active': ui.accountsView === 'card' }"
                type="button"
                :aria-pressed="ui.accountsView === 'card'"
                @click="ui.setAccountsView('card')"
              >
                <AppIcon name="grid" :size="13" />
                卡片
              </button>
              <button
                class="view-toggle__btn"
                :class="{ 'is-active': ui.accountsView === 'table' }"
                type="button"
                :aria-pressed="ui.accountsView === 'table'"
                @click="ui.setAccountsView('table')"
              >
                <AppIcon name="list" :size="13" />
                表格
              </button>
            </span>
          </div>
          <p class="small muted">
            已加载 {{ pageItems.length }} / {{ platform.account_count }} 个账号
            <template v-if="nextCursor"> · 还有更多</template>
          </p>
        </div>

        <div v-if="pageLoading && !pageLoaded" class="account-grid" aria-busy="true" aria-label="正在加载账号">
          <div v-for="row in 4" :key="row" class="account-skeleton">
            <div class="skeleton skeleton--line" style="width: 46%"></div>
            <div class="skeleton skeleton--line" style="width: 78%"></div>
            <div class="skeleton skeleton--line" style="width: 92%"></div>
          </div>
        </div>

        <ErrorState v-else-if="pageError" :message="pageError" @retry="loadPage(true)" />

        <EmptyState
          v-else-if="pageItems.length === 0"
          icon="accounts"
          title="这个平台还没有账号"
          :text="addDisabledReason || '添加账号后，登录并启用它，才会参与自动签到。'"
        >
          <template #action>
            <button
              class="btn btn--sm"
              type="button"
              :disabled="Boolean(addDisabledReason)"
              @click="openNewAccount"
            >
              添加账号
            </button>
          </template>
        </EmptyState>

        <template v-else>
          <AccountTable
            v-if="ui.accountsView === 'table'"
            :accounts="pageVms"
            :busy="actions.busy"
            :feedback="actions.feedback"
            :highlight-id="highlightedId"
            @open="() => undefined"
            @open-job="openJobById"
            @query-balance="onQueryBalance"
            @checkin="requestCheckin"
            @login="onLogin"
            @rename="onRename"
            @schedule="openSchedule"
            @refresh="onRefresh"
            @balances="goBalance"
            @logs="goRuns"
            @toggle="onToggle"
            @revoke="requestConfirm('revoke', $event)"
            @delete="requestConfirm('delete', $event)"
          />

          <div v-else class="account-grid">
            <div
              v-for="account in pageVms"
              :id="`account-${account.id}`"
              :key="account.id"
              class="account-grid__cell"
            >
              <AccountCard
                :account="account"
                :busy-action="actions.busy[account.id] ?? null"
                :feedback="actions.feedback[account.id] ?? null"
                :highlight="highlightedId === account.id"
                @open-job="openJobById"
                @query-balance="onQueryBalance"
                @checkin="requestCheckin"
                @login="onLogin"
                @rename="onRename"
                @schedule="openSchedule"
                @refresh="onRefresh"
                @balances="goBalance"
                @logs="goRuns"
                @toggle="onToggle"
                @revoke="requestConfirm('revoke', $event)"
                @delete="requestConfirm('delete', $event)"
              />
            </div>
          </div>

          <div class="panel-more">
            <button
              v-if="nextCursor"
              class="btn"
              type="button"
              :disabled="pageLoading"
              @click="loadPage(false)"
            >
              <AppIcon :name="pageLoading ? 'spinner' : 'chevron-down'" :size="14" />
              {{ pageLoading ? '加载中…' : '加载更多账号' }}
            </button>
            <span v-else class="small muted">已加载该平台全部账号</span>
          </div>
        </template>
      </section>

      <section
        v-show="tab === 'balances'"
        id="provider-panel-balances"
        class="provider-panel"
        role="tabpanel"
        aria-labelledby="provider-tab-balances"
      >
        <div class="panel-toolbar">
          <label class="panel-filter">
            <span class="sr-only">按账号筛选额度</span>
            <select v-model="balanceAccountFilter" class="select">
              <option value="">全部账号</option>
              <option v-for="account in accountOptions" :key="account.id" :value="account.id">
                {{ account.label }}
              </option>
            </select>
          </label>
          <p class="small muted">按账号展示，未知显示 —；不同单位的额度不合并。</p>
        </div>

        <ErrorState v-if="balances.error" :message="balances.error" @retry="balances.load(true)" />

        <EmptyState
          v-else-if="visibleBalanceRows.length === 0"
          icon="wallet"
          title="还没有额度快照"
          :text="canBalance ? '点「查询余额」后会在这里显示；快照时间与完整性来自后端。' : '该平台未提供余额查询能力。'"
        />

        <div v-else class="balance-grid">
          <article v-for="balance in visibleBalanceRows" :key="balance.account_id" class="balance-card">
            <header class="balance-card__head">
              <div>
                <h2 class="balance-card__name">
                  {{ platformAccounts.find((item) => item.id === balance.account_id)?.label ?? balance.account_id }}
                </h2>
                <p class="small muted">{{ unitLabel(balance.unit) }}</p>
              </div>
              <span v-if="balance.stale" class="badge badge--muted">历史快照</span>
            </header>
            <div class="balance-card__amount">
              <span class="balance-card__value">{{ formatBalance(balance.remaining) }}</span>
              <span v-if="balance.total" class="small muted">/ {{ formatBalance(balance.total) }}</span>
            </div>
            <p class="small muted">
              观测 {{ formatDateTime(balance.observed_at) }} · 完整性 {{ balance.completeness }}
            </p>
            <ul v-if="balance.buckets.length > 0" class="balance-buckets">
              <li v-for="(bucket, index) in balance.buckets" :key="index" class="balance-bucket">
                <span>{{ bucket.label }}</span>
                <span class="mono">{{ formatBalance(bucket.remaining) }}</span>
                <span class="small muted">{{ bucket.expires_at ? `到期 ${formatDateTime(bucket.expires_at)}` : '到期未知' }}</span>
              </li>
            </ul>
          </article>
        </div>
      </section>

      <section
        v-show="tab === 'runs'"
        id="provider-panel-runs"
        class="provider-panel"
        role="tabpanel"
        aria-labelledby="provider-tab-runs"
      >
        <div class="panel-toolbar">
          <label class="panel-filter">
            <span class="sr-only">按账号筛选执行记录</span>
            <select v-model="runAccountFilter" class="select">
              <option value="">全部账号</option>
              <option v-for="account in accountOptions" :key="account.id" :value="account.id">
                {{ account.label }}
              </option>
            </select>
          </label>
          <p class="small muted">
            按账号筛选仅限已加载记录。
          </p>
        </div>

        <ErrorState v-if="jobsError" :message="jobsError" @retry="loadJobs(true)" />

        <template v-else>
          <RunTable
            :jobs="visibleJobs"
            :loading="jobsLoading && !jobsLoaded"
            empty-title="这个平台还没有执行记录"
            empty-text="签到或查余额后会显示在这里，结果以任务终态为准。"
            @select="openJob"
          />
          <div class="panel-more">
            <button
              v-if="jobsCursor"
              class="btn"
              type="button"
              :disabled="jobsLoading"
              @click="loadJobs(false)"
            >
              <AppIcon :name="jobsLoading ? 'spinner' : 'chevron-down'" :size="14" />
              {{ jobsLoading ? '加载中…' : '加载更多记录' }}
            </button>
            <span v-else-if="jobsLoaded" class="small muted">已加载全部记录</span>
          </div>
        </template>
      </section>

      <section
        v-show="tab === 'info'"
        id="provider-panel-info"
        class="provider-panel"
        role="tabpanel"
        aria-labelledby="provider-tab-info"
      >
        <div class="info-grid">
          <article class="info-card">
            <h2 class="card-title">平台信息</h2>
            <dl class="info-list">
              <div>
                <dt>平台标识</dt>
                <dd class="mono">{{ platform.platform_id }}</dd>
              </div>
              <div>
                <dt>区域 / 单位</dt>
                <dd>{{ regionLabel(platform.region) }} / {{ unitLabel(platform.unit) }}</dd>
              </div>
              <div>
                <dt>合同版本</dt>
                <dd class="mono">{{ platform.contract_version }}</dd>
              </div>
              <div>
                <dt>证据来源</dt>
                <dd class="mono">{{ platform.evidence }}</dd>
              </div>
              <div>
                <dt>系统接入</dt>
                <dd>{{ availabilityMeta?.label }} · {{ availabilityMeta?.hint }}</dd>
              </div>
              <div>
                <dt>真实写入</dt>
                <dd>{{ platform.live_enabled ? '已开启' : '未开启；真实平台写入尚未启用' }}</dd>
              </div>
              <div>
                <dt>自动化</dt>
                <dd>
                  {{
                    platform.manual_only
                      ? '仅人工，系统不自动执行'
                      : platform.live_enabled
                        ? '支持自动执行（受授权与能力约束）'
                        : '尚未接入真实接口，不执行'
                  }}
                </dd>
              </div>
              <div>
                <dt>登录方式</dt>
                <dd>{{ loginMethodText }}</dd>
              </div>
              <div>
                <dt>已确认登录</dt>
                <dd>{{ authModes.length > 0 ? authModeText : '—（尚无已登录账号）' }}</dd>
              </div>
              <div v-if="addDisabledReason">
                <dt>接入状态</dt>
                <dd>尚未接入，系统不会自动执行，登录/任务按钮均已禁用</dd>
              </div>
            </dl>
          </article>

          <article class="info-card">
            <h2 class="card-title">支持的功能</h2>
            <ul class="capability-list">
              <li v-for="capability in platform.capabilities" :key="capability" class="capability-row">
                <span>{{ capLabel(capability) }}</span>
                <span class="badge" :class="`badge--${capabilityTone(capabilityStateOf(capability))}`">
                  {{ capabilityStateLabel(capabilityStateOf(capability)) }}
                </span>
              </li>
              <li v-if="platform.capabilities.length === 0" class="capability-row">
                <span>尚未接入：支持的功能清单为空</span>
                <span class="badge badge--muted">尚未接入</span>
              </li>
            </ul>
            <p class="info-note small muted">
              自动签到需要账号已登录且具备签到权限。
            </p>
          </article>

          <article class="info-card">
            <h2 class="card-title">账号授权</h2>
            <p class="info-note">仅通过官方授权地址登录。解除绑定后，第三方平台仍会保留登录状态。</p>
          </article>

          <article class="info-card danger-zone">
            <h2 class="card-title">危险操作</h2>
            <p class="info-note">
              删除账号、解除本站授权会清理本站保存的凭据并停止调度，均需在账号行的「⋯」菜单里二次确认；
              不会注销第三方官方登录。
            </p>
            <RouterLink class="btn btn--danger btn--sm" to="/accounts">去账号页处理</RouterLink>
          </article>
        </div>
      </section>

      <AccountCreateDrawer
        :open="createDrawerOpen"
        :platforms="platform ? [platform] : []"
        :fixed-platform-id="providerId"
        :login-account="drawerLoginAccount"
        @close="closeCreateDrawer"
        @created="onAccountCreated"
        @authorized="onDrawerAuthorized"
      />

      <RenameAccountDialog
        :open="Boolean(renameTarget)"
        :account-label="renameTarget?.label ?? ''"
        :loading="Boolean(renameTarget && actions.busy[renameTarget.id])"
        :error="renameError"
        @close="renameTarget = null"
        @save="saveRename"
      />

      <AppModal
        :open="Boolean(scheduleAccountId)"
        title="账号任务配置"
        width="720px"
        @close="scheduleAccountId = null"
      >
        <ScheduleEditor
          v-if="scheduleAccountId"
          :account-id="scheduleAccountId"
          @saved="accounts.setSchedule"
        />
      </AppModal>

      <ConfirmDialog
        :open="Boolean(checkinTarget)"
        title="确认提交签到"
        :message="`将对「${checkinTarget?.label ?? ''}」提交签到任务（真实执行）。后端判定资格与许可；202 只表示排队，结果以任务终态为准。`"
        :danger="true"
        :confirm-label="checkinLabel"
        @confirm="confirmCheckin"
        @close="checkinTarget = null"
      />

      <ConfirmDialog
        :open="Boolean(confirmState)"
        :title="confirmTitle"
        :message="confirmMessage"
        :danger="true"
        :loading="Boolean(confirmState && actions.busy[confirmState.account.id])"
        :confirm-label="confirmState?.kind === 'delete' ? '删除账号' : '解除授权'"
        @confirm="runConfirm"
        @close="confirmState = null"
      />

      <TaskDrawer :open="drawerOpen" :job-id="selectedJobId" @close="drawerOpen = false" />
    </template>
  </div>
</template>

<style scoped>
.provider-detail {
  gap: 18px;
}

.provider-loading {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 8px 0;
}

.back-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  width: fit-content;
  color: var(--muted);
  font-size: 13px;
}

.back-link:hover {
  color: var(--text-secondary);
  text-decoration: none;
}

.provider-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 18px;
  flex-wrap: wrap;
}

.provider-header__identity {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  min-width: 0;
}

.provider-header__mark {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  flex: none;
  border: 1px solid var(--border);
  border-radius: 11px;
  background: var(--surface-subtle);
  color: var(--accent);
  font-size: 18px;
  font-weight: 650;
}

.provider-header__names {
  min-width: 0;
}

.provider-header__title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.provider-header__meta {
  margin-top: 3px;
  color: var(--muted);
  font-size: 13px;
  line-height: 20px;
}

.provider-header__reason {
  margin-top: 5px;
  max-width: 760px;
  color: var(--warning);
  font-size: 12px;
  line-height: 18px;
}

.provider-header__actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.provider-stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 1px;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--border);
}

.provider-stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  padding: 13px 16px;
  background: var(--surface);
}

.provider-stat__label {
  color: var(--muted);
  font-size: 12px;
  line-height: 18px;
}

.provider-stat__value {
  color: var(--text);
  font-size: 22px;
  line-height: 28px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}

.provider-stat__value.is-warning {
  color: var(--danger);
}

.provider-stat__hint {
  color: var(--muted);
  font-size: 11px;
  line-height: 16px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.provider-tabs {
  display: flex;
  align-items: center;
  gap: 2px;
  overflow-x: auto;
  border-bottom: 1px solid var(--border);
}

.provider-tab {
  position: relative;
  height: 40px;
  padding: 0 14px;
  border: 0;
  background: transparent;
  color: var(--muted);
  font-size: 13px;
  white-space: nowrap;
  cursor: pointer;
  transition: color var(--motion-fast) var(--motion-ease);
}

.provider-tab:hover {
  color: var(--text);
}

.provider-tab.is-active {
  color: var(--accent);
  font-weight: 600;
}

.provider-tab.is-active::after {
  content: '';
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: -1px;
  height: 2px;
  border-radius: 2px;
  background: var(--accent);
}

.provider-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}

.panel-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.panel-toolbar__filters {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.panel-toolbar .small {
  margin: 0;
}

.panel-filter .select {
  min-width: 168px;
  height: 34px;
}

.view-toggle {
  display: inline-flex;
  padding: 2px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-subtle);
}

.view-toggle__btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 9px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--muted);
  font-size: 12px;
  cursor: pointer;
}

.view-toggle__btn.is-active {
  background: var(--surface);
  color: var(--text);
  box-shadow: var(--shadow-card);
}

.account-grid,
.balance-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
}

.account-grid__cell {
  min-width: 0;
}

.account-skeleton {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 200px;
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}

.panel-more {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  min-height: 36px;
}

.balance-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 15px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}

.balance-card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}

.balance-card__name {
  font-size: 14px;
  line-height: 20px;
  font-weight: 600;
}

.balance-card__amount {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.balance-card__value {
  font-size: 24px;
  line-height: 30px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}

.balance-buckets {
  display: flex;
  flex-direction: column;
  gap: 1px;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
}

.balance-bucket {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  gap: 10px;
  padding: 7px 10px;
  background: var(--surface-raised);
  font-size: 12px;
}

.balance-bucket span:last-child {
  text-align: right;
}

.info-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.info-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}

.info-list {
  display: flex;
  flex-direction: column;
  gap: 7px;
  margin: 0;
}

.info-list > div {
  display: grid;
  grid-template-columns: 112px minmax(0, 1fr);
  gap: 10px;
  font-size: 12px;
  line-height: 19px;
}

.info-list dt {
  color: var(--muted);
}

.info-list dd {
  margin: 0;
  overflow-wrap: anywhere;
}

.capability-list,
.pending-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.capability-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 9px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
  font-size: 12px;
}

.pending-list li {
  position: relative;
  padding-left: 14px;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 19px;
}

.pending-list li::before {
  content: '';
  position: absolute;
  left: 2px;
  top: 8px;
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: var(--warning);
}

.info-note {
  line-height: 19px;
}

@media (max-width: 1023px) {
  .info-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (min-width: 901px) {
  .account-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 767px) {
  .provider-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .provider-header__actions {
    width: 100%;
  }

  .provider-header__actions .btn {
    flex: 1 1 auto;
  }

  .balance-bucket {
    grid-template-columns: minmax(0, 1fr);
  }

  .balance-bucket span:last-child {
    text-align: left;
  }
}

@media (prefers-reduced-motion: reduce) {
  .provider-tab {
    transition: none;
  }
}
/* F2：危险操作独立红区 */
.danger-zone {
  border-color: color-mix(in srgb, var(--danger) 42%, var(--border));
  background: color-mix(in srgb, var(--danger-soft) 55%, var(--surface));
}

.danger-zone .card-title {
  color: var(--danger);
}

.danger-zone .btn {
  margin-top: 10px;
}

</style>
