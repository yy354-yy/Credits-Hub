<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import PageHeader from '@/components/chronicle/PageHeader.vue'
import EmptyState from '@/components/EmptyState.vue'
import ErrorState from '@/components/ErrorState.vue'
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
import { getAccounts } from '@/api/endpoints'
import { describeError } from '@/utils/status'
import { todayIsoIn } from '@/utils/format'
import { buildAccountVM, type AccountVM } from '@/utils/accountVm'
import { groupAccountsByProvider, sortAccountsByProvider } from '@/utils/accountGroups'
import {
  AUTH_FILTER_OPTIONS,
  ENABLED_FILTER_OPTIONS,
  TASK_FILTER_OPTIONS,
  accountMatches,
  authFilterToStatus,
  buildAccountQuery,
  hasClientOnlyFilter,
  planBatch,
  readAccountQuery,
  type AccountQueryState,
} from '@/utils/accountFilters'
import { useAccountActions } from '@/composables/useAccountActions'
import type { Account } from '@/api/types'

const LIST_SIZE = [20, 50] as const

const route = useRoute()
const router = useRouter()
const platforms = usePlatformsStore()
const accounts = useAccountsStore()
const balances = useBalancesStore()
const today = useTodayStore()
const settings = useSettingsStore()
const ui = useUiStore()
const actions = useAccountActions()

const initial = readAccountQuery(route.query as Record<string, unknown>)
const filters = reactive<AccountQueryState>({ ...initial, cursor: '' })

const pageIds = ref<string[]>([])
const nextCursor = ref<string | null>(null)
const currentCursor = ref('')
const cursorStack = ref<string[]>([])
const pageLoading = ref(false)
const pageError = ref<string | null>(null)
const pageLoaded = ref(false)
const selectedIds = ref<string[]>([])

const newOpen = ref(false)
const loginTarget = ref<AccountVM | null>(null)
const createDrawerOpen = computed(() => newOpen.value || Boolean(loginTarget.value))
const drawerLoginAccount = computed(() =>
  loginTarget.value
    ? {
        id: loginTarget.value.id,
        label: loginTarget.value.label,
        platformId: loginTarget.value.platformId,
        region: platforms.find(loginTarget.value.platformId)?.region ?? loginTarget.value.platformRegion,
      }
    : null,
)
const renameTarget = ref<AccountVM | null>(null)
const renameError = ref<string | null>(null)
const scheduleAccountId = ref<string | null>(null)
const checkinTarget = ref<AccountVM | null>(null)
const confirmState = ref<{ kind: 'delete' | 'revoke'; account: AccountVM } | null>(null)
const batchKind = ref<'balance' | 'checkin' | null>(null)
const selectedJobId = ref<string | null>(null)
const drawerOpen = ref(false)

/* ---------- F2 数据表工具栏：列显隐 + CSV 导出 ---------- */

const COLUMN_OPTIONS = [
  { key: 'provider', label: '供应商' },
  { key: 'account', label: '账号' },
  { key: 'auth', label: '认证' },
  { key: 'balance', label: '余额' },
  { key: 'checkin', label: '今日签到' },
  { key: 'schedule', label: '自动签到' },
  { key: 'sync', label: '最近同步' },
] as const

const visibleColumns = ref<string[]>(COLUMN_OPTIONS.map((item) => item.key))

function toggleColumn(key: string, checked: boolean) {
  const next = new Set(visibleColumns.value)
  if (checked) next.add(key)
  else next.delete(key)
  // 至少保留账号列，否则表格没有主体。
  if (!next.has('account')) next.add('account')
  visibleColumns.value = COLUMN_OPTIONS.map((item) => item.key).filter((item) => next.has(item))
}

function csvCell(value: string | number | null | undefined): string {
  const text = value === null || value === undefined ? '' : String(value)
  return `"${text.replace(/"/g, '""')}"`
}

/** 导出当前页（含客户端筛选）的可见列，不偷偷扩大到全部结果。 */
function exportCsv() {
  if (visibleVms.value.length === 0) {
    ui.notify('warning', '当前页没有可导出的账号')
    return
  }
  const columns: { key: string; label: string; get: (account: AccountVM) => string }[] = [
    { key: 'provider', label: '供应商', get: (account) => `${account.platformName} / ${account.platformRegion}` },
    { key: 'account', label: '账号', get: (account) => account.label },
    { key: 'identity', label: '脱敏标识', get: (account) => account.identity ?? '' },
    { key: 'auth', label: '认证状态', get: (account) => account.authLabel },
    { key: 'enabled', label: '启用', get: (account) => (account.enabled ? '启用' : '停用') },
    { key: 'balance', label: '余额', get: (account) => account.balances.map((line) => `${line.amount} ${line.unit}`).join('; ') },
    { key: 'checkin', label: '今日签到', get: (account) => account.checkinLabel },
    { key: 'schedule', label: '自动签到', get: (account) => account.scheduleLabel },
    { key: 'sync', label: '最近同步', get: (account) => account.lastSyncAt ?? '' },
  ]
  const picked = columns.filter(
    (column) =>
      visibleColumns.value.includes(column.key) ||
      column.key === 'identity' ||
      column.key === 'enabled',
  )
  const lines = [
    picked.map((column) => csvCell(column.label)).join(','),
    ...visibleVms.value.map((account) => picked.map((column) => csvCell(column.get(account))).join(',')),
  ]
  const blob = new Blob([`\uFEFF${lines.join('\r\n')}`], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `accounts-page-${pageNumber.value}-${new Date().toISOString().slice(0, 10)}.csv`
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
  ui.notify('success', `已导出当前页 ${visibleVms.value.length} 个账号`)
}


let listAbort: AbortController | null = null

const businessDate = computed(() => today.date ?? todayIsoIn(settings.data?.timezone))
const pageItems = computed(() =>
  pageIds.value
    .map((id) => accounts.find(id))
    .filter((account): account is Account => Boolean(account)),
)
const pageVms = computed(() => pageItems.value.map(vmOf))
const clientOnly = computed(() => hasClientOnlyFilter(filters))
const visibleVms = computed(() =>
  clientOnly.value ? pageVms.value.filter((account) => accountMatches(account, filters)) : pageVms.value,
)
/** 后端 group_by=platform 的稳定组序；前端仍按当前页可见账号分组，避免筛选后出现空组。 */
const serverGroupOrder = ref<string[]>([])
const orderedGroups = computed(() => {
  const groups = groupAccountsByProvider(visibleVms.value)
  if (serverGroupOrder.value.length === 0) return groups
  const rank = new Map(serverGroupOrder.value.map((id, index) => [id, index]))
  return [...groups].sort(
    (a, b) => (rank.get(a.platformId) ?? Number.MAX_SAFE_INTEGER) - (rank.get(b.platformId) ?? Number.MAX_SAFE_INTEGER),
  )
})
/** 卡片视图按供应商分组展示；表格视图按供应商聚拢排序。 */
const cardGroups = computed(() => orderedGroups.value)
const tableVms = computed(() => sortAccountsByProvider(visibleVms.value))
const selectedVms = computed(() => pageVms.value.filter((account) => selectedIds.value.includes(account.id)))
const allPageSelected = computed(
  () => pageVms.value.length > 0 && pageVms.value.every((account) => selectedIds.value.includes(account.id)),
)
/** 窄屏由 AccountTable 自己折叠为字段卡片，不再偷偷把“表格”切回卡片视图。 */
const showTable = computed(() => ui.accountsView === 'table')
const pageNumber = computed(() => cursorStack.value.length + 1)
const filteredSummary = computed(() => {
  if (!clientOnly.value) return ''
  const skipped = pageVms.value.length - visibleVms.value.length
  return `当前页 ${pageVms.value.length} 个账号中，${visibleVms.value.length} 个符合客户端筛选${skipped > 0 ? `，${skipped} 个被隐藏` : ''}`
})
const batchPlan = computed(() => planBatch(selectedVms.value, batchKind.value ?? 'balance'))
const batchMessage = computed(() => {
  if (!batchKind.value) return ''
  const label = batchKind.value === 'balance' ? '查询余额' : '提交签到'
  const ready = batchPlan.value.ready.length
  const skipped = batchPlan.value.skipped
  const skippedText =
    skipped.length === 0
      ? '没有需要跳过的账号。'
      : `跳过 ${skipped.length} 个：${skipped
          .slice(0, 5)
          .map((item) => `${item.account.label}（${item.reason}）`)
          .join('；')}${skipped.length > 5 ? ' 等' : ''}`
  return `将对已选的 ${selectedVms.value.length} 个账号${label}：可执行 ${ready} 个；${skippedText} 只影响本次明确勾选的账号，不会扩大到全部结果。`
})
const confirmLoading = computed(() =>
  Boolean(confirmState.value && actions.busy[confirmState.value.account.id]),
)
const paginationLabel = computed(() => {
  if (pageNumber.value === 1 && !nextCursor.value && pageLoaded.value) {
    return pageIds.value.length === 0 ? '没有记录' : `共 ${pageIds.value.length} 个（单页）`
  }
  return `第 ${pageNumber.value} 页 · 每页 ${filters.limit} 个`
})
const clientScopeHint = computed(() => {
  if (!clientOnly.value) return ''
  return '任务状态、昵称与启停筛选只作用于当前页已加载账号；跨页匹配需要继续翻页，后端没有这些查询参数。'
})
const filterActive = computed(
  () =>
    Boolean(filters.platform || filters.auth) ||
    filters.task !== 'all' ||
    filters.enabled !== 'all' ||
    Boolean(filters.q.trim()),
)

function vmOf(account: Account): AccountVM {  return buildAccountVM(account, {
    platform: platforms.byId.get(account.platform_id) ?? null,
    balances: balances.items.filter((item) => item.account_id === account.id),
    status: accounts.statuses[account.id] ?? null,
    job: today.checkinByAccount.get(account.id) ?? null,
    schedule: accounts.schedules[account.id] ?? null,
  })
}

function syncQuery() {
  const query = buildAccountQuery({ ...filters, cursor: '' })
  const current = route.query as Record<string, unknown>
  const same =
    Object.keys(query).length === Object.keys(current).length &&
    Object.entries(query).every(([key, value]) => current[key] === value)
  if (same) return
  void router.replace({ query })
}

function resetPagination() {
  cursorStack.value = []
  currentCursor.value = ''
  nextCursor.value = null
  pageIds.value = []
  selectedIds.value = []
}

async function loadPage(reset: boolean, cursor?: string) {
  listAbort?.abort()
  const ctrl = new AbortController()
  listAbort = ctrl
  if (reset) {
    pageIds.value = []
    pageLoaded.value = false
    selectedIds.value = []
  }
  pageLoading.value = true
  pageError.value = null
  try {
    const data = await getAccounts(
      {
        platform: filters.platform || undefined,
        status: authFilterToStatus(filters.auth),
        limit: filters.limit,
        cursor,
        groupBy: 'platform',
      },
      ctrl.signal,
    )
    if (ctrl.signal.aborted) return
    accounts.merge(data.items)
    serverGroupOrder.value = data.groups?.map((group) => group.platform_id) ?? []
    const ids = data.items.map((account) => account.id)
    pageIds.value = reset ? ids : [...pageIds.value, ...ids]
    nextCursor.value = data.next_cursor
    pageLoaded.value = true
    if (reset) currentCursor.value = cursor ?? ''
    await accounts.loadSchedules(pageItems.value)
  } catch (err) {
    if (ctrl.signal.aborted) return
    pageError.value = describeError(err)
  } finally {
    if (!ctrl.signal.aborted) pageLoading.value = false
  }
}

async function ensureBase(force = false) {
  await Promise.all([platforms.load(force), accounts.load(force), settings.load(force)])
  await Promise.all([accounts.loadStatuses(force), balances.load(force)])
  await today.load(businessDate.value, force)
}

async function reloadCurrentPage() {
  await accounts.load(true)
  await accounts.loadStatuses(true)
  await balances.load(true)
  await today.load(businessDate.value, true)
  await loadPage(true, currentCursor.value || undefined)
}

async function refreshAll(force = false) {
  await ensureBase(force)
  await loadPage(true, currentCursor.value || undefined)
}

function applyFilters() {
  resetPagination()
  syncQuery()
  void loadPage(true)
}

function resetFilters() {
  filters.platform = ''
  filters.auth = ''
  filters.task = 'all'
  filters.q = ''
  filters.enabled = 'all'
  filters.limit = 20
  applyFilters()
}

function goNext() {
  if (!nextCursor.value) return
  cursorStack.value.push(currentCursor.value)
  const cursor = nextCursor.value
  nextCursor.value = null
  void loadPage(true, cursor)
}

function goPrevious() {
  if (cursorStack.value.length === 0) return
  const previous = cursorStack.value.pop() ?? ''
  void loadPage(true, previous || undefined)
}

function checked(event: Event): boolean {
  return (event.target as HTMLInputElement).checked
}

function toggleSelect(id: string, checked: boolean) {
  const next = new Set(selectedIds.value)
  if (checked) next.add(id)
  else next.delete(id)
  selectedIds.value = [...next]
}

function toggleSelectAll(checked: boolean) {
  selectedIds.value = checked ? pageVms.value.map((account) => account.id) : []
}

function clearSelection() {
  selectedIds.value = []
}

function openProvider(account: AccountVM) {
  void router.push({ name: 'provider-detail', params: { providerId: account.platformId } })
}

function openAccount(account: AccountVM) {
  void router.push({
    name: 'provider-detail',
    params: { providerId: account.platformId },
    query: { account: account.id },
  })
}

function openJobById(jobId: string) {
  selectedJobId.value = jobId
  drawerOpen.value = true
}

function onQueryBalance(account: AccountVM) {
  void actions.queryBalance(account)
}

function onCheckin(account: AccountVM) {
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

async function onDrawerAuthorized(_accountId: string) {
  loginTarget.value = null
  await onAuthorized()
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
  if (ok) {
    renameTarget.value = null
    await reloadCurrentPage()
  } else {
    renameError.value = '改名失败，请查看页面提示'
  }
}

function openSchedule(account: AccountVM) {
  scheduleAccountId.value = account.id
}

function goBalance(account: AccountVM) {
  void router.push({
    name: 'provider-detail',
    params: { providerId: account.platformId },
    query: { tab: 'balances' },
  })
}

function goRuns(account: AccountVM) {
  void router.push({
    name: 'provider-detail',
    params: { providerId: account.platformId },
    query: { tab: 'runs' },
  })
}

function requestConfirm(kind: 'delete' | 'revoke', account: AccountVM) {
  confirmState.value = { kind, account }
}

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

async function runConfirm() {
  const state = confirmState.value
  if (!state) return
  const ok = state.kind === 'delete' ? await actions.remove(state.account) : await actions.revoke(state.account)
  if (ok) {
    confirmState.value = null
    await reloadCurrentPage()
  }
}

function startBatch(kind: 'balance' | 'checkin') {
  if (selectedIds.value.length === 0) {
    ui.notify('warning', '先勾选当前页的账号')
    return
  }
  const plan = planBatch(selectedVms.value, kind)
  if (plan.ready.length === 0) {
    ui.notify('warning', plan.skipped[0]?.reason ?? '所选账号都不可执行')
    return
  }
  batchKind.value = kind
}

async function confirmBatch() {
  const kind = batchKind.value
  if (!kind) return
  batchKind.value = null
  const ok = await actions.batch(kind, selectedVms.value)
  if (ok) {
    selectedIds.value = []
    await reloadCurrentPage()
  }
}

function openNew() {
  newOpen.value = true
}

async function onCreated() {
  await reloadCurrentPage()
}

async function onAuthorized() {
  await reloadCurrentPage()
}

onMounted(async () => {
  if (route.query.cursor) {
    const query = { ...route.query }
    delete query.cursor
    await router.replace({ query })
  }
  await ensureBase(false)
  await loadPage(true)
})

onBeforeUnmount(() => {
  listAbort?.abort()
  actions.abortAll()
})

watch(
  () => [filters.platform, filters.auth, filters.limit] as const,
  () => {
    resetPagination()
    syncQuery()
    void loadPage(true)
  },
)

watch(
  () => [filters.task, filters.q, filters.enabled] as const,
  () => syncQuery(),
)

watch(
  () => ui.refreshTick,
  () => void refreshAll(true),
)

watch(
  () => route.query,
  (query) => {
    const next = readAccountQuery(query as Record<string, unknown>)
    const changed =
      next.platform !== filters.platform ||
      next.auth !== filters.auth ||
      next.task !== filters.task ||
      next.q !== filters.q ||
      next.enabled !== filters.enabled ||
      next.limit !== filters.limit
    if (!changed) return
    filters.platform = next.platform
    filters.auth = next.auth
    filters.task = next.task
    filters.q = next.q
    filters.enabled = next.enabled
    filters.limit = next.limit
  },
)
</script>

<template>
  <div class="page accounts-page">
    <PageHeader
      title="账号管理"
      :eyebrow="`${businessDate} · 共 ${platforms.items.length} 个供应商`"
    >
      <template #actions>
        <button class="btn btn--sm" type="button" :disabled="pageLoading" @click="refreshAll(true)">
          <AppIcon :name="pageLoading ? 'spinner' : 'refresh'" :size="15" :class="{ spin: pageLoading }" />
          刷新
        </button>
        <button class="btn btn--sm" type="button" @click="exportCsv">
          <AppIcon name="download" :size="15" />
          导出 CSV
        </button>
        <button class="btn btn--primary btn--sm" type="button" @click="openNew">
          <AppIcon name="plus" :size="15" />
          添加账号
        </button>
      </template>
    </PageHeader>

    <section class="accounts-filters" aria-label="账号筛选">
      <label class="accounts-search">
        <AppIcon name="search" :size="15" />
        <span class="sr-only">搜索昵称或脱敏标识</span>
        <input
          v-model="filters.q"
          class="input accounts-search__input"
          type="search"
          placeholder="搜索当前页昵称 / 脱敏标识"
          title="仅作用于当前页已加载账号"
          autocomplete="off"
        />
      </label>

      <label class="filter-field filter-field--platform">
        <span class="sr-only">供应商</span>
        <select v-model="filters.platform" class="select">
          <option value="">全部供应商</option>
          <option v-for="item in platforms.items" :key="item.platform_id" :value="item.platform_id">
            {{ item.display_name }}
          </option>
        </select>
      </label>

      <div class="chips" role="group" aria-label="授权状态">
        <button
          v-for="item in AUTH_FILTER_OPTIONS"
          :key="item.value || 'all'"
          class="chip"
          :class="{ 'is-active': filters.auth === item.value }"
          type="button"
          :aria-pressed="filters.auth === item.value"
          @click="filters.auth = item.value"
        >
          {{ item.value === '' ? '全部' : item.label.replace('登录', '').replace('已解除授权', '已解除') }}
        </button>
      </div>

      <details class="more-filters">
        <summary class="btn btn--sm more-filters__trigger">
          <AppIcon name="sliders" :size="14" />
          更多筛选
        </summary>
        <div class="more-filters__panel">
          <label class="filter-field">
            <span class="filter-field__label">任务状态</span>
            <select v-model="filters.task" class="select" title="仅作用于当前页已加载账号">
              <option v-for="item in TASK_FILTER_OPTIONS" :key="item.value" :value="item.value">{{ item.label }}</option>
            </select>
          </label>
          <label class="filter-field">
            <span class="filter-field__label">启用状态</span>
            <select v-model="filters.enabled" class="select" title="仅作用于当前页已加载账号">
              <option v-for="item in ENABLED_FILTER_OPTIONS" :key="item.value" :value="item.value">{{ item.label }}</option>
            </select>
          </label>
          <button class="btn btn--sm" type="button" :disabled="!filterActive" @click="resetFilters">清除全部筛选</button>
        </div>
      </details>

      <button v-if="filterActive" class="btn btn--sm btn--ghost accounts-filters__reset" type="button" @click="resetFilters">
        清除筛选
      </button>
    </section>

    <p v-if="clientScopeHint" class="accounts-scope small muted">{{ clientScopeHint }}</p>

    <section class="accounts-panel" aria-label="账号列表">
      <div class="accounts-toolbar">
        <div class="accounts-toolbar__left">
          <span class="small muted">
            {{ paginationLabel }}
            <template v-if="filteredSummary"> · {{ filteredSummary }}</template>
          </span>
          <button
            v-if="pageVms.length > 0 && !allPageSelected"
            class="btn btn--sm btn--ghost"
            type="button"
            @click="toggleSelectAll(true)"
          >
            全选本页
          </button>
        </div>
        <div class="accounts-toolbar__right">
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
          <details v-if="showTable" class="column-menu">
            <summary class="btn btn--sm column-menu__trigger">
              <AppIcon name="sliders" :size="14" />
              列
            </summary>
            <div class="column-menu__panel" role="group" aria-label="显示列">
              <label v-for="column in COLUMN_OPTIONS" :key="column.key" class="column-menu__item">
                <input
                  type="checkbox"
                  :checked="visibleColumns.includes(column.key)"
                  :disabled="column.key === 'account'"
                  @change="toggleColumn(column.key, checked($event))"
                />
                {{ column.label }}
              </label>
            </div>
          </details>
          <label class="limit-field">
            <span class="small muted">每页</span>
            <select v-model.number="filters.limit" class="select select--sm">
              <option v-for="size in LIST_SIZE" :key="size" :value="size">{{ size }}</option>
            </select>
          </label>
        </div>
      </div>

      <div v-if="selectedIds.length > 0" class="batch-bar" role="region" aria-label="批量操作">
        <span class="batch-bar__count">已选 {{ selectedIds.length }} / 本页 {{ pageVms.length }}</span>
        <button class="btn btn--sm" type="button" :disabled="actions.batchBusy.value" @click="startBatch('balance')">
          <AppIcon name="refresh" :size="13" />
          批量查询余额
        </button>
        <button class="btn btn--sm" type="button" :disabled="actions.batchBusy.value" @click="startBatch('checkin')">
          <AppIcon name="check" :size="13" />
          批量签到
        </button>
        <button class="btn btn--sm btn--ghost" type="button" @click="clearSelection">取消选择</button>
        <span class="small muted batch-bar__hint">仅操作本页已选账号。</span>
      </div>

      <div v-if="pageLoading && !pageLoaded" class="accounts-cards" aria-busy="true" aria-label="正在加载账号">
        <div v-for="row in 3" :key="row" class="account-skeleton">
          <div class="skeleton skeleton--line" style="width: 42%"></div>
          <div class="skeleton skeleton--line" style="width: 76%"></div>
          <div class="skeleton skeleton--line" style="width: 94%"></div>
        </div>
      </div>

      <ErrorState v-else-if="pageError" :message="pageError" @retry="loadPage(true, currentCursor || undefined)" />

      <template v-else>
        <EmptyState
          v-if="pageVms.length === 0"
          :icon="filterActive ? 'search' : 'accounts'"
          :title="filterActive ? '没有符合筛选的账号' : '还没有账号'"
          :text="
            filterActive
              ? '可清除筛选后重试；供应商与授权状态由后端筛选。'
              : '先添加账号，再通过后端生成的官方登录链接完成授权；授权成功不会自动签到。'
          "
        >
          <template #action>
            <button v-if="filterActive" class="btn btn--sm" type="button" @click="resetFilters">清除筛选</button>
            <button v-else class="btn btn--sm" type="button" @click="openNew">添加账号</button>
          </template>
        </EmptyState>

        <EmptyState
          v-else-if="visibleVms.length === 0"
          icon="search"
          title="当前页没有匹配账号"
          :text="`客户端筛选只作用于当前页已加载的 ${pageVms.length} 个账号。${
            nextCursor ? '可以继续加载下一页再找。' : '已到最后一页，可清除筛选后重试。'
          }`"
        >
          <template #action>
            <button class="btn btn--sm" type="button" @click="resetFilters">清除筛选</button>
          </template>
        </EmptyState>

        <AccountTable
          v-else-if="showTable"
          :accounts="tableVms"
          :busy="actions.busy"
          :feedback="actions.feedback"
          selectable
          show-provider
          :selected-ids="selectedIds"
          :highlight-id="null"
          :columns="visibleColumns"
          @select="toggleSelect"
          @select-all="toggleSelectAll"
          @open="openAccount"
          @open-job="openJobById"
          @provider="openProvider"
          @query-balance="onQueryBalance"
          @checkin="onCheckin"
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

        <div v-else class="account-groups">
          <section
            v-for="group in cardGroups"
            :key="group.platformId"
            class="account-group"
            :aria-label="`${group.platformName} 账号分组`"
          >
            <header class="account-group__head">
              <div class="account-group__title">
                <h2 class="account-group__name">{{ group.platformName }}</h2>
                <span class="account-group__region small muted">{{ group.platformRegion }}</span>
                <span class="badge badge--muted">{{ group.items.length }} 个账号</span>
              </div>
              <RouterLink
                class="btn btn--sm btn--ghost"
                :to="{ name: 'provider-detail', params: { providerId: group.platformId } }"
              >
                查看供应商
                <AppIcon name="arrow-right" :size="13" />
              </RouterLink>
            </header>
            <div class="accounts-cards">
              <div v-for="account in group.items" :id="`account-${account.id}`" :key="account.id" class="accounts-cards__item">
                <label class="accounts-cards__select">
                  <input
                    type="checkbox"
                    :checked="selectedIds.includes(account.id)"
                    :aria-label="`选择 ${account.label}`"
                    @change="toggleSelect(account.id, checked($event))"
                  />
                </label>
                <AccountCard
                  :account="account"
                  :busy-action="actions.busy[account.id] ?? null"
                  :feedback="actions.feedback[account.id] ?? null"
                  clickable
                  @open="openAccount"
                  @provider="openProvider"
                  @open-job="openJobById"
                  @query-balance="onQueryBalance"
                  @checkin="onCheckin"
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
          </section>
        </div>
      </template>

      <nav class="pager" aria-label="账号分页">
        <button class="btn btn--sm" type="button" :disabled="pageNumber === 1 || pageLoading" @click="goPrevious">
          <AppIcon name="chevron-left" :size="14" />
          上一页
        </button>
        <span class="small muted">{{ paginationLabel }}</span>
        <button class="btn btn--sm" type="button" :disabled="!nextCursor || pageLoading" @click="goNext">
          下一页
          <AppIcon name="chevron-right" :size="14" />
        </button>
      </nav>

      <p class="small muted accounts-toolbar__note">统计仅含当前页账号</p>
    </section>

    <AccountCreateDrawer
      :open="createDrawerOpen"
      :platforms="platforms.items"

      :login-account="drawerLoginAccount"
      @close="closeCreateDrawer"
      @created="onCreated"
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
      :confirm-label="'确认真实签到'"
      @confirm="confirmCheckin"
      @close="checkinTarget = null"
    />

    <ConfirmDialog
      :open="Boolean(batchKind)"
      :title="batchKind === 'balance' ? '确认批量查询余额' : '确认批量签到'"
      :message="batchMessage"
      :danger="batchKind === 'checkin'"
      :confirm-label="batchKind === 'balance' ? '开始查询' : '确认提交'"
      @confirm="confirmBatch"
      @close="batchKind = null"
    />

    <ConfirmDialog
      :open="Boolean(confirmState)"
      :title="confirmTitle"
      :message="confirmMessage"
      :danger="true"
      :loading="confirmLoading"
      :confirm-label="confirmState?.kind === 'delete' ? '删除账号' : '解除授权'"
      @confirm="runConfirm"
      @close="confirmState = null"
    />

    <TaskDrawer :open="drawerOpen" :job-id="selectedJobId" @close="drawerOpen = false" />
  </div>
</template>

<style scoped>
.accounts-page {
  gap: 16px;
}

.accounts-scope {
  margin: -4px 0 0;
}

/* ---------- 工具栏 ---------- */

.accounts-filters {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}

.accounts-search {
  position: relative;
  display: flex;
  align-items: center;
  flex: 1 1 240px;
  min-width: 190px;
  color: var(--muted);
}

.accounts-search .icon {
  position: absolute;
  left: 10px;
  pointer-events: none;
}

.accounts-search__input {
  width: 100%;
  padding-left: 32px;
}

.filter-field--platform .select {
  min-width: 150px;
}

.chips {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}

.chip {
  height: 28px;
  padding: 0 10px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
  transition:
    background-color 120ms ease-out,
    border-color 120ms ease-out,
    color 120ms ease-out;
}

.chip:hover {
  border-color: var(--border-hover);
  color: var(--text);
}

.chip.is-active {
  border-color: color-mix(in srgb, var(--accent) 45%, var(--border));
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.more-filters {
  position: relative;
  flex: none;
}

.more-filters__trigger {
  list-style: none;
  cursor: pointer;
}

.more-filters__trigger::-webkit-details-marker {
  display: none;
}

.more-filters[open] > .more-filters__trigger {
  border-color: var(--border-hover);
}

.more-filters__panel {
  position: absolute;
  right: 0;
  z-index: 20;
  display: flex;
  flex-direction: column;
  gap: 10px;
  width: 230px;
  margin-top: 6px;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
  box-shadow: var(--shadow-float);
}

.filter-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.filter-field__label {
  color: var(--muted);
  font-size: 11px;
  line-height: 16px;
}

.accounts-filters__reset {
  flex: none;
}

.accounts-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.accounts-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.accounts-toolbar__left,
.accounts-toolbar__right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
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
  height: 26px;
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
  font-weight: 600;
}

.column-menu {
  position: relative;
}

.column-menu__trigger {
  list-style: none;
  cursor: pointer;
}

.column-menu__trigger::-webkit-details-marker {
  display: none;
}

.column-menu__panel {
  position: absolute;
  right: 0;
  z-index: 20;
  display: flex;
  flex-direction: column;
  gap: 2px;
  width: 168px;
  margin-top: 6px;
  padding: 6px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface);
  box-shadow: var(--shadow-float);
}

.column-menu__item {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;
  padding: 0 8px;
  border-radius: 5px;
  color: var(--text-secondary);
  font-size: 13px;
  cursor: pointer;
}

.column-menu__item:hover {
  background: var(--surface-raised);
  color: var(--text);
}

.column-menu__item input {
  width: 14px;
  height: 14px;
  accent-color: var(--action);
}

.limit-field {
  display: flex;
  align-items: center;
  gap: 6px;
}

.batch-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 10px;
  border: 1px solid color-mix(in srgb, var(--accent) 35%, var(--border));
  border-radius: var(--radius-sm);
  background: var(--accent-soft);
}

.batch-bar__count {
  font-size: 12px;
  font-weight: 600;
}

.batch-bar__hint {
  flex: 1 1 100%;
}

.account-groups {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.account-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}

.account-group__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 0 2px 6px;
  border-bottom: 1px solid var(--border);
}

.account-group__title {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
  min-width: 0;
}

.account-group__name {
  margin: 0;
  color: var(--text);
  font-size: 14px;
  font-weight: 650;
  line-height: 22px;
}

.accounts-cards {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 10px;
}

.accounts-cards__item {
  position: relative;
  min-width: 0;
}

.accounts-cards__select {
  position: absolute;
  top: 14px;
  left: 10px;
  z-index: 2;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 7px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--surface);
  color: var(--muted);
  font-size: 11px;
  cursor: pointer;
}

.account-skeleton {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}

.pager {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-top: 2px;
}

.accounts-toolbar__note {
  margin: 0;
}

@media (min-width: 960px) {
  .accounts-cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 767px) {
  .accounts-search,
  .filter-field--platform {
    flex: 1 1 100%;
  }

  .filter-field--platform .select {
    width: 100%;
  }

  .chips {
    flex-wrap: nowrap;
    width: 100%;
    overflow-x: auto;
    padding-bottom: 2px;
  }

  .more-filters {
    width: 100%;
  }

  .more-filters__trigger {
    width: 100%;
  }

  .more-filters__panel {
    left: 0;
    right: auto;
    width: 100%;
  }

  .accounts-filters__reset {
    width: 100%;
    min-height: 36px;
  }

  .accounts-toolbar__right {
    width: 100%;
    justify-content: space-between;
  }

  .batch-bar .btn {
    flex: 1 1 auto;
    min-height: 36px;
  }
}
</style>
