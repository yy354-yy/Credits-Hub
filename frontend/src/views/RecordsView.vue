<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import PageHeader from '@/components/chronicle/PageHeader.vue'
import RunTable from '@/components/RunTable.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import EmptyState from '@/components/EmptyState.vue'
import ErrorState from '@/components/ErrorState.vue'
import SkeletonBlock from '@/components/SkeletonBlock.vue'
import TaskDrawer from '@/components/TaskDrawer.vue'
import { useAccountsStore } from '@/stores/accounts'
import { usePlatformsStore } from '@/stores/platforms'
import { useBalancesStore } from '@/stores/balances'
import { useSettingsStore } from '@/stores/settings'
import { useUiStore } from '@/stores/ui'
import { getBalanceHistory, getJob, getJobs, postBalance } from '@/api/endpoints'
import { describeError, isAttentionState, isSettledState } from '@/utils/status'
import { formatBalance, formatDateTime, formatRelative, unitLabel } from '@/utils/format'
import { startPoller, type Poller } from '@/utils/polling'
import type { BalanceHistory, Job } from '@/api/types'

const route = useRoute()
const router = useRouter()
const accounts = useAccountsStore()
const platforms = usePlatformsStore()
const balances = useBalancesStore()
const settings = useSettingsStore()
const ui = useUiStore()

type TabKey = 'runs' | 'balances'

const tab = ref<TabKey>(route.query.tab === 'balances' ? 'balances' : 'runs')
const attentionOnly = ref(route.query.scope !== 'all')
const filters = reactive({
  date: typeof route.query.date === 'string' ? route.query.date : '',
  platform_id: typeof route.query.platform_id === 'string' ? route.query.platform_id : '',
})

const jobs = ref<Job[]>([])
const jobsLoading = ref(false)
const jobsError = ref<string | null>(null)
const selectedJobId = ref<string | null>(null)
const drawerOpen = ref(false)

const history = ref<BalanceHistory | null>(null)
const historyAccountId = ref('')
const historyLoading = ref(false)
const historyError = ref<string | null>(null)
const balanceBusy = ref<string | null>(null)

let poller: Poller | null = null

const timezone = computed(() => settings.data?.timezone ?? 'Asia/Shanghai')

const visibleJobs = computed(() => {
  const needle = jobQuery.value.trim().toLowerCase()
  return jobs.value
    .filter((job) => (attentionOnly.value ? isAttentionState(job.state) : true))
    .filter((job) => {
      if (!needle) return true
      return `${job.account_label} ${job.id} ${job.platform_id}`.toLowerCase().includes(needle)
    })
})

/* F2 任务表分页：后端先给最近 100 条，再在页面内分页。 */
const PAGE_SIZES = [20, 50] as const
const jobQuery = ref('')
const pageSize = ref<20 | 50>(20)
const jobPage = ref(1)
const pageCount = computed(() => Math.max(1, Math.ceil(visibleJobs.value.length / pageSize.value)))
const pagedJobs = computed(() =>
  visibleJobs.value.slice((jobPage.value - 1) * pageSize.value, jobPage.value * pageSize.value),
)
const pageLabel = computed(() => {
  if (visibleJobs.value.length === 0) return '没有记录'
  const from = (jobPage.value - 1) * pageSize.value + 1
  const to = Math.min(jobPage.value * pageSize.value, visibleJobs.value.length)
  return `第 ${jobPage.value} / ${pageCount.value} 页 · ${from}–${to} / 共 ${visibleJobs.value.length} 条`
})

watch(pageCount, () => {
  if (jobPage.value > pageCount.value) jobPage.value = pageCount.value
})

watch([() => filters.date, () => filters.platform_id, attentionOnly, jobQuery, pageSize], () => {
  jobPage.value = 1
})

const accountsWithBalance = computed(() =>
  balances.items
    .map((balance) => ({
      balance,
      account: accounts.items.find((item) => item.id === balance.account_id) ?? null,
    }))
    .filter((entry) => entry.account !== null),
)

function accountLabel(accountId: string): string {
  return accounts.items.find((item) => item.id === accountId)?.label ?? accountId
}

function platformName(platformId: string): string {
  return platforms.byId.get(platformId)?.display_name ?? platformId
}

const expiryRows = computed(() =>
  balances.items
    .flatMap((balance) =>
      balance.buckets
        .filter((bucket) => Boolean(bucket.expires_at))
        .map((bucket) => ({
          key: `${balance.account_id}:${bucket.label}`,
          account: accountLabel(balance.account_id),
          unit: balance.unit,
          bucket,
        })),
    )
    .sort((a, b) => new Date(a.bucket.expires_at ?? 0).getTime() - new Date(b.bucket.expires_at ?? 0).getTime()),
)

const chart = computed(() => {
  const points = history.value?.points ?? []
  const usable: Array<{ x: number; y: number }> = []
  for (const point of points) {
    const y = point.remaining === null ? Number.NaN : Number(point.remaining)
    const x = Date.parse(point.observed_at)
    if (Number.isFinite(y) && Number.isFinite(x)) usable.push({ x, y })
  }
  if (usable.length < 2) return null
  const width = 640
  const height = 120
  const padX = 10
  const padY = 12
  const xs = usable.map((point) => point.x)
  const ys = usable.map((point) => point.y)
  const minX = Math.min(...xs)
  const maxX = Math.max(...xs)
  const minY = Math.min(...ys)
  const maxY = Math.max(...ys)
  const spanX = maxX - minX || 1
  const spanY = maxY - minY || 1
  const coords = usable.map((point) => ({
    x: padX + ((point.x - minX) / spanX) * (width - padX * 2),
    y: height - padY - ((point.y - minY) / spanY) * (height - padY * 2),
  }))
  const path = coords
    .map((point, index) => `${index === 0 ? 'M' : 'L'}${point.x.toFixed(1)} ${point.y.toFixed(1)}`)
    .join(' ')
  return { path, coords, minY, maxY, width, height }
})

async function loadJobs(silent = false) {
  if (!silent) jobsLoading.value = true
  jobsError.value = null
  try {
    const data = await getJobs({
      date: filters.date || undefined,
      platform_id: filters.platform_id || undefined,
      limit: 100,
    })
    jobs.value = data.items
  } catch (err) {
    jobsError.value = describeError(err)
  } finally {
    jobsLoading.value = false
  }
}

async function loadHistory(accountId: string) {
  if (!accountId) {
    history.value = null
    return
  }
  historyLoading.value = true
  historyError.value = null
  try {
    history.value = await getBalanceHistory(accountId)
  } catch (err) {
    historyError.value = describeError(err)
    history.value = null
  } finally {
    historyLoading.value = false
  }
}

async function loadBalanceTab(force = false) {
  await Promise.all([accounts.load(force), platforms.load(force), balances.load(force), settings.load()])
  if (!historyAccountId.value || !balances.byAccount.has(historyAccountId.value)) {
    historyAccountId.value = balances.items[0]?.account_id ?? ''
  }
  if (historyAccountId.value) await loadHistory(historyAccountId.value)
}

function waitForJob(jobId: string, timeoutMs = 30_000): Promise<Job | null> {
  return new Promise((resolve) => {
    const startedAt = Date.now()
    const tick = async () => {
      try {
        const detail = await getJob(jobId)
        if (isSettledState(detail.job.state) || Date.now() - startedAt > timeoutMs) {
          resolve(detail.job)
          return
        }
      } catch {
        if (Date.now() - startedAt > timeoutMs) {
          resolve(null)
          return
        }
      }
      window.setTimeout(() => void tick(), 700)
    }
    void tick()
  })
}

async function queryBalance(accountId: string) {
  if (balanceBusy.value) return
  balanceBusy.value = accountId
  try {
    const result = await postBalance([accountId])
    if (result.skipped.length > 0) {
      ui.notify('warning', '账号当前不能查余额，请先启用或处理登录')
      return
    }
    if (result.cached.length > 0) {
      ui.notify('info', '使用 300 秒内快照，没有新建任务')
      await balances.load(true)
      return
    }
    if (result.job_ids.length > 0) {
      ui.notify('info', '查余额任务已提交，正在确认…')
      const job = await waitForJob(result.job_ids[0])
      await balances.load(true)
      if (historyAccountId.value === accountId) await loadHistory(accountId)
      ui.notify(job?.state === 'SUCCESS' ? 'success' : 'warning', job?.state === 'SUCCESS' ? '余额已更新' : '这次没有查到新余额')
    }
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    balanceBusy.value = null
  }
}

function openJob(job: Job) {
  selectedJobId.value = job.id
  drawerOpen.value = true
}

function switchTab(next: TabKey) {
  tab.value = next
  if (next === 'balances') void loadBalanceTab()
}

function syncQuery() {
  void router.replace({
    query: {
      tab: tab.value,
      ...(filters.date ? { date: filters.date } : {}),
      ...(filters.platform_id ? { platform_id: filters.platform_id } : {}),
      ...(attentionOnly.value ? {} : { scope: 'all' }),
    },
  })
}

function onVisible() {
  if (document.visibilityState === 'visible' && poller && !poller.stopped) poller.poke()
}

watch([tab, () => filters.date, () => filters.platform_id, attentionOnly], syncQuery)

watch(historyAccountId, (value) => {
  if (value) void loadHistory(value)
})

watch(
  () => ui.refreshTick,
  () => {
    if (tab.value === 'runs') void loadJobs(true)
    else void loadBalanceTab(true)
  },
)

onMounted(async () => {
  await Promise.all([platforms.load(), accounts.load(), settings.load()])
  if (tab.value === 'balances') {
    await loadBalanceTab()
  } else {
    await loadJobs()
  }
  poller = startPoller({
    tick: async () => {
      if (tab.value === 'runs') await loadJobs(true)
      return false
    },
    intervalMs: 30_000,
    isHidden: () => document.visibilityState === 'hidden',
  })
  document.addEventListener('visibilitychange', onVisible)
})

onBeforeUnmount(() => {
  poller?.stop()
  document.removeEventListener('visibilitychange', onVisible)
})
</script>

<template>
  <div class="page">
    <PageHeader
      title="记录"
      eyebrow="任务执行与额度历史"
    >
      <template #actions>
        <button
          class="btn btn--sm"
          type="button"
          :disabled="tab === 'runs' ? jobsLoading : historyLoading"
          @click="tab === 'runs' ? loadJobs() : loadBalanceTab(true)"
        >
          <AppIcon :name="(tab === 'runs' ? jobsLoading : historyLoading) ? 'spinner' : 'refresh'" :size="15" :class="{ spin: tab === 'runs' ? jobsLoading : historyLoading }" />
          刷新
        </button>
      </template>
    </PageHeader>

    <div class="segmented" role="tablist" aria-label="记录类型">
      <button
        class="segmented__item"
        :class="{ 'is-active': tab === 'runs' }"
        type="button"
        role="tab"
        :aria-selected="tab === 'runs'"
        @click="switchTab('runs')"
      >
        <AppIcon name="runs" :size="14" />
        运行记录
      </button>
      <button
        class="segmented__item"
        :class="{ 'is-active': tab === 'balances' }"
        type="button"
        role="tab"
        :aria-selected="tab === 'balances'"
        @click="switchTab('balances')"
      >
        <AppIcon name="wallet" :size="14" />
        额度历史
      </button>
    </div>

    <template v-if="tab === 'runs'">
      <section class="card records-toolbar" aria-label="筛选条件">
        <label class="records-search">
          <AppIcon name="search" :size="15" />
          <span class="sr-only">搜索账号或任务 ID</span>
          <input
            v-model="jobQuery"
            class="input records-search__input"
            type="search"
            placeholder="搜索账号 / 任务 ID / 平台"
            autocomplete="off"
          />
        </label>

        <label class="field field--inline">
          <span class="field-label">日期</span>
          <input id="filter-date" v-model="filters.date" class="input input--sm" type="date" @change="loadJobs()" />
        </label>

        <label class="field field--inline">
          <span class="field-label">平台</span>
          <select id="filter-platform" v-model="filters.platform_id" class="select select--sm" @change="loadJobs()">
            <option value="">全部平台</option>
            <option v-for="platform in platforms.items" :key="platform.platform_id" :value="platform.platform_id">
              {{ platform.display_name }}
            </option>
          </select>
        </label>

        <div class="segmented segmented--compact" role="group" aria-label="记录范围">
          <button
            class="segmented__item"
            :class="{ 'is-active': attentionOnly }"
            type="button"
            @click="attentionOnly = true"
          >
            只看需要关注
          </button>
          <button
            class="segmented__item"
            :class="{ 'is-active': !attentionOnly }"
            type="button"
            @click="attentionOnly = false"
          >
            全部
          </button>
        </div>

        <label class="field field--inline records-limit">
          <span class="field-label">每页</span>
          <select v-model.number="pageSize" class="select select--sm">
            <option v-for="size in PAGE_SIZES" :key="size" :value="size">{{ size }}</option>
          </select>
        </label>
      </section>

      <section class="card" aria-labelledby="runs-title">
        <div class="card-head">
          <h2 id="runs-title" class="card-title">
            运行记录
            <span class="muted small">（{{ visibleJobs.length }}）</span>
          </h2>
          <span class="small muted">{{ attentionOnly ? '只显示需要关注的失败/异常' : '最近 100 条' }}</span>
        </div>

        <ErrorState
          v-if="jobsError && jobs.length === 0"
          :message="jobsError"
          title="运行记录加载失败"
          @retry="loadJobs()"
        />

        <template v-else>
          <div v-if="jobsError && jobs.length > 0" class="alert alert--warning">
            <AppIcon name="alert-triangle" :size="16" />
            <div class="alert__body">{{ jobsError }}（显示上次成功读取的数据）</div>
          </div>

          <RunTable
            :jobs="pagedJobs"
            :loading="jobsLoading"
            :empty-title="attentionOnly ? '没有需要关注的异常' : '暂无执行记录'"
            :empty-text="attentionOnly ? '失败、登录过期、结果对不上等会出现在这里；可切换“全部”看完整记录。' : '签到或查余额后会在这里显示。'"
            @select="openJob"
          />

          <nav class="pager" aria-label="任务分页">
            <button class="btn btn--sm" type="button" :disabled="jobPage === 1" @click="jobPage -= 1">
              <AppIcon name="chevron-left" :size="14" />
              上一页
            </button>
            <span class="small muted" aria-live="polite">{{ pageLabel }}</span>
            <button class="btn btn--sm" type="button" :disabled="jobPage >= pageCount" @click="jobPage += 1">
              下一页
              <AppIcon name="chevron-right" :size="14" />
            </button>
          </nav>
        </template>
      </section>
    </template>

    <template v-else>
      <section class="card" aria-labelledby="balance-list-title">
        <div class="card-head">
          <h2 id="balance-list-title" class="card-title">账号余额</h2>
          <span class="small muted">不同单位分开显示，未知显示 —</span>
        </div>

        <ErrorState
          v-if="balances.error && balances.items.length === 0"
          :message="balances.error"
          title="余额加载失败"
          @retry="balances.load(true)"
        />

        <EmptyState
          v-else-if="accountsWithBalance.length === 0"
          icon="wallet"
          title="还没有余额快照"
          text="到账号页对需要关注的账号点「更多 → 查余额」，结果会写入这里。"
        >
          <template #action>
            <RouterLink class="btn btn--sm" to="/accounts">去账号页</RouterLink>
          </template>
        </EmptyState>

        <ul v-else class="balance-list">
          <li v-for="entry in accountsWithBalance" :key="entry.balance.account_id" class="balance-row">
            <span class="balance-row__who">
              <span class="balance-row__account">{{ entry.account?.label }}</span>
              <span class="small muted">{{ platformName(entry.balance.platform_id) }}</span>
            </span>
            <span class="balance-row__amount">
              <span class="tnum">{{ formatBalance(entry.balance.remaining) }}</span>
              <span class="unit">{{ unitLabel(entry.balance.unit) }}</span>
            </span>
            <span class="balance-row__meta small muted">
              {{ formatRelative(entry.balance.observed_at) }} · 单位 {{ unitLabel(entry.balance.unit) }}
            </span>
            <span class="balance-row__badges">
              <StatusBadge :value="entry.balance.completeness" kind="completeness" size="sm" />
              <span v-if="entry.balance.stale" class="tag-quiet">过期快照</span>
            </span>
            <button
              class="btn btn--sm"
              type="button"
              :disabled="balanceBusy === entry.balance.account_id"
              @click="queryBalance(entry.balance.account_id)"
            >
              <AppIcon :name="balanceBusy === entry.balance.account_id ? 'spinner' : 'refresh'" :size="13" :class="{ spin: balanceBusy === entry.balance.account_id }" />
              {{ balanceBusy === entry.balance.account_id ? '查询中…' : '查余额' }}
            </button>
          </li>
        </ul>
      </section>

      <section class="card" aria-labelledby="history-title">
        <div class="card-head">
          <h2 id="history-title" class="card-title">额度历史</h2>
          <label class="sr-only" for="history-account">选择账号</label>
          <select id="history-account" v-model="historyAccountId" class="select select--sm history-select">
            <option v-if="accountsWithBalance.length === 0" value="">暂无已查询账号</option>
            <option v-for="entry in accountsWithBalance" :key="entry.balance.account_id" :value="entry.balance.account_id">
              {{ entry.account?.label }}
            </option>
          </select>
        </div>

        <p v-if="history" class="small muted history-unit">
          单位：{{ unitLabel(history.unit) }} · 只在同一单位内看趋势，缺失日期不回填 0
        </p>

        <SkeletonBlock v-if="historyLoading" :rows="3" />

        <ErrorState
          v-else-if="historyError"
          :message="historyError"
          title="历史加载失败"
          @retry="loadHistory(historyAccountId)"
        />

        <EmptyState
          v-else-if="!history || history.points.length === 0"
          icon="activity"
          title="暂无历史快照"
          text="只有真实观测点会进入趋势，不会用 0 填充缺失日期"
        />

        <template v-else>
          <figure v-if="chart" class="history-chart">
            <svg
              :viewBox="`0 0 ${chart.width} ${chart.height}`"
              role="img"
              aria-label="余额历史趋势（同一单位）"
              preserveAspectRatio="none"
            >
              <path :d="chart.path" fill="none" stroke="var(--accent)" stroke-width="2" />
              <circle
                v-for="(point, index) in chart.coords"
                :key="index"
                :cx="point.x"
                :cy="point.y"
                r="3"
                fill="var(--accent)"
              />
            </svg>
            <figcaption class="small muted">
              区间最低 {{ formatBalance(String(chart.minY)) }} · 最高 {{ formatBalance(String(chart.maxY)) }} ·
              · {{ chart.coords.length }} 个观测点
            </figcaption>
          </figure>
          <p v-else class="small muted">观测点不足 2 个，暂不绘制趋势；下方列表保留真实快照。</p>

          <ul class="history-list">
            <li v-for="point in history.points.slice().reverse()" :key="point.observed_at" class="history-row">
              <span class="small">{{ formatDateTime(point.observed_at, timezone) }}</span>
              <span class="history-row__amount">
                <span class="tnum">{{ formatBalance(point.remaining) }}</span>
                <span v-if="point.total !== null" class="small muted"> / 总额 {{ formatBalance(point.total) }}</span>
              </span>
              <StatusBadge :value="point.completeness" kind="completeness" size="sm" />
            </li>
          </ul>

          <p v-if="history.gaps.length > 0" class="small muted history-gaps">
            缺失 {{ history.gaps.length }} 天观测（{{ history.gaps.slice(-3).join('、') }} 等）；缺失日期不回填 0。           </p>
        </template>
      </section>

      <section v-if="expiryRows.length > 0" class="card" aria-labelledby="expiry-title">
        <div class="card-head">
          <h2 id="expiry-title" class="card-title">额度包到期</h2>
          <span class="small muted">按真实到期时间排序</span>
        </div>
        <ul class="expiry-list">
          <li v-for="row in expiryRows" :key="row.key" class="expiry-row">
            <span class="expiry-row__who">{{ row.account }}</span>
            <span class="expiry-row__amount tnum">
              {{ formatBalance(row.bucket.remaining) }} <span class="unit">{{ unitLabel(row.unit) }}</span>
            </span>
            <span class="small" :class="new Date(row.bucket.expires_at ?? 0).getTime() - Date.now() < 3 * 86_400_000 ? 'tone-warning' : 'muted'">
              {{ formatDateTime(row.bucket.expires_at) }} 到期
            </span>
          </li>
        </ul>
      </section>
    </template>

    <TaskDrawer :open="drawerOpen" :job-id="selectedJobId" @close="drawerOpen = false" />
  </div>
</template>

<style scoped>
.segmented {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface);
  align-self: flex-start;
  flex-wrap: wrap;
}

.segmented__item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 32px;
  padding: 0 12px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--muted);
  font-size: 13px;
  cursor: pointer;
}

.segmented__item:hover {
  background: var(--surface-raised);
  color: var(--text);
}

.segmented__item.is-active {
  background: var(--accent-bg);
  color: var(--accent);
  font-weight: 600;
}

.segmented--compact {
  padding: 2px;
}

.segmented--compact .segmented__item {
  height: 28px;
  font-size: 12px;
}

.filters__grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.4fr);
  gap: 12px;
  align-items: end;
}

.balance-list,
.history-list,
.expiry-list {
  display: flex;
  flex-direction: column;
}

.balance-row {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr) minmax(0, 1.2fr) auto auto;
  gap: 12px;
  align-items: center;
  min-height: 56px;
  padding: 8px 0;
  border-bottom: 1px solid var(--border);
}

.balance-row:last-child {
  border-bottom: 0;
}

.balance-row__who {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}

.balance-row__account {
  font-size: 13px;
  font-weight: 500;
}

.balance-row__amount {
  display: flex;
  align-items: baseline;
  gap: 5px;
  font-size: 16px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.balance-row__amount .unit {
  font-size: 11px;
}

.balance-row__badges {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.tag-quiet {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 6px;
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--muted);
  font-size: 11px;
  line-height: 1;
  white-space: nowrap;
}

.history-select {
  width: 180px;
}

.history-unit {
  margin-bottom: 8px;
}

.history-chart {
  margin: 0 0 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
  padding: 10px;
}

.history-chart svg {
  width: 100%;
  height: 120px;
  display: block;
}

.history-chart figcaption {
  margin-top: 6px;
}

.history-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto;
  gap: 12px;
  align-items: center;
  min-height: 40px;
  padding: 6px 0;
  border-bottom: 1px solid var(--border);
}

.history-row:last-child {
  border-bottom: 0;
}

.history-row__amount {
  font-variant-numeric: tabular-nums;
}

.history-gaps {
  margin-top: 10px;
}

.expiry-row {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr) auto;
  gap: 12px;
  align-items: center;
  min-height: 44px;
  padding: 6px 0;
  border-bottom: 1px solid var(--border);
}

.expiry-row:last-child {
  border-bottom: 0;
}

.expiry-row__who {
  font-size: 13px;
  font-weight: 500;
}

.expiry-row__amount {
  font-variant-numeric: tabular-nums;
}

.tone-warning {
  color: var(--warning);
}

.tone-success {
  color: var(--success);
}

.tone-danger {
  color: var(--danger);
}

@media (max-width: 1023px) {
  .filters__grid {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  }
}

@media (max-width: 767px) {
  .filters__grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .history-select {
    width: 100%;
  }

  .balance-row {
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-areas:
      'who amount'
      'meta badges'
      'action action';
    gap: 4px 10px;
    padding: 12px 0;
  }

  .balance-row__who {
    grid-area: who;
  }

  .balance-row__amount {
    grid-area: amount;
    justify-self: end;
  }

  .balance-row__meta {
    grid-area: meta;
  }

  .balance-row__badges {
    grid-area: badges;
    justify-self: end;
  }

  .balance-row > .btn {
    grid-area: action;
    width: 100%;
    min-height: 40px;
  }

  .history-row {
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-areas:
      'time badges'
      'amount amount';
    gap: 4px 10px;
    padding: 10px 0;
  }

  .history-row > .small:first-child {
    grid-area: time;
  }

  .history-row__amount {
    grid-area: amount;
  }

  .history-row > .badge {
    grid-area: badges;
    justify-self: end;
  }

  .expiry-row {
    grid-template-columns: minmax(0, 1fr);
    gap: 2px;
    padding: 10px 0;
  }
}
/* F2 工具栏 + 分页 */
.records-toolbar {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px;
}

.records-search {
  position: relative;
  display: flex;
  align-items: center;
  flex: 1 1 240px;
  min-width: 190px;
  color: var(--muted);
}

.records-search .icon {
  position: absolute;
  left: 10px;
  pointer-events: none;
}

.records-search__input {
  width: 100%;
  padding-left: 32px;
}

.field--inline {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.field--inline .field-label {
  color: var(--muted);
  font-size: 11px;
  line-height: 16px;
}

.records-limit {
  flex: none;
}

.pager {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}

@media (max-width: 767px) {
  .records-search,
  .field--inline {
    flex: 1 1 100%;
  }

  .field--inline .input,
  .field--inline .select {
    width: 100%;
  }

  .records-limit {
    flex: 0 0 auto;
  }
}

</style>

