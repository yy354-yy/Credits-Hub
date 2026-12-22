<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import EmptyState from '@/components/EmptyState.vue'
import PageHeader from '@/components/chronicle/PageHeader.vue'
import ErrorState from '@/components/ErrorState.vue'
import ProviderCard from '@/components/providers/ProviderCard.vue'
import ProviderFilterBar from '@/components/providers/ProviderFilterBar.vue'
import { usePlatformsStore } from '@/stores/platforms'
import { useAccountsStore } from '@/stores/accounts'
import { useTodayStore } from '@/stores/today'
import { useSettingsStore } from '@/stores/settings'
import { useUiStore } from '@/stores/ui'
import { todayIsoIn } from '@/utils/format'
import { appScrollTop, scrollAppTo } from '@/utils/appScroll'
import { buildProviderCard, regionLabel } from '@/utils/statusMap'

const SCROLL_KEY = 'hub.providers.scroll'
const BINDING_QUERY: Record<string, 'NO_ACCOUNTS' | 'HAS_ACCOUNTS' | 'NEEDS_ATTENTION' | undefined> = {
  has: 'HAS_ACCOUNTS',
  none: 'NO_ACCOUNTS',
  attention: 'NEEDS_ATTENTION',
}

const route = useRoute()
const router = useRouter()
const platforms = usePlatformsStore()
const accounts = useAccountsStore()
const today = useTodayStore()
const settings = useSettingsStore()
const ui = useUiStore()

function queryText(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

const searchInput = ref(queryText(route.query.q))
const q = ref(queryText(route.query.q).trim())
const binding = ref(queryText(route.query.binding) || 'all')
const region = ref(queryText(route.query.region) || 'all')
const forwardable = ref(queryText(route.query.forwardable) === '1' ? 'only' : 'all')
const statsReady = ref(false)
let searchTimer: number | undefined
let syncingFromRoute = false

const loading = computed(() => platforms.loading || !platforms.loaded)
const error = computed(() => platforms.error)

const regions = computed(() => {
  const seen = new Map<string, string>()
  for (const platform of platforms.items) {
    if (!platform.region || seen.has(platform.region)) continue
    seen.set(platform.region, regionLabel(platform.region))
  }
  return [...seen.entries()].map(([value, label]) => ({ value, label }))
})

const cards = computed(() =>
  platforms.items.map((platform) =>
    buildProviderCard(platform, accounts.items, today.checkinByAccount, accounts.statuses),
  ),
)

const filteredCards = computed(() => {
  const needle = q.value.trim().toLowerCase()
  const wanted = BINDING_QUERY[binding.value]
  return cards.value.filter((card) => {
    if (needle) {
      const haystack = `${card.name} ${card.id}`.toLowerCase()
      if (!haystack.includes(needle)) return false
    }
    if (wanted && card.binding !== wanted) return false
    if (region.value !== 'all' && card.region !== region.value) return false
    if (forwardable.value === 'only' && !card.forwardable) return false
    return true
  })
})

const groups = computed(() => {
  const matches = filteredCards.value
  const connected = matches.filter(card => card.availability === 'AVAILABLE' && !card.manualOnly)
  const priority = (card: typeof connected[number]) =>
    card.id === 'trae_cn' ? 0 : card.checkinClaimSupported ? 1 : 2
  return [
    { name: '已接入', items: connected.sort((a, b) => priority(a) - priority(b)) },
    { name: '人工记账', items: matches.filter(card => card.manualOnly) },
    { name: '待接入', items: matches.filter(card => !card.manualOnly && card.availability !== 'AVAILABLE') },
  ].filter(group => group.items.length)
})

const totalPlatforms = computed(() => platforms.items.length)
const configuredPlatforms = computed(
  () => platforms.items.filter((platform) => platform.account_count > 0).length,
)
const boundAccounts = computed(() =>
  platforms.items.reduce((total, platform) => total + platform.account_count, 0),
)

function normalizeQuery() {
  const next: Record<string, string> = {}
  if (q.value.trim()) next.q = q.value.trim()
  if (binding.value !== 'all') next.binding = binding.value
  if (region.value !== 'all') next.region = region.value
  if (forwardable.value === 'only') next.forwardable = '1'
  const current: Record<string, string> = {}
  for (const key of ['q', 'binding', 'region', 'forwardable']) {
    const value = queryText(route.query[key])
    if (value) current[key] = value
  }
  if (JSON.stringify(next) === JSON.stringify(current)) return
  void router.replace({ query: next })
}

function applyRouteQuery() {
  const nextQ = queryText(route.query.q).trim()
  const nextBinding = queryText(route.query.binding) || 'all'
  const nextRegion = queryText(route.query.region) || 'all'
  const nextForwardable = queryText(route.query.forwardable) === '1' ? 'only' : 'all'
  syncingFromRoute = true
  if (nextQ !== q.value) {
    q.value = nextQ
    searchInput.value = nextQ
  }
  binding.value = nextBinding
  region.value = nextRegion
  forwardable.value = nextForwardable
  void nextTick(() => {
    syncingFromRoute = false
  })
}

function clearFilters() {
  searchInput.value = ''
  q.value = ''
  binding.value = 'all'
  region.value = 'all'
  forwardable.value = 'all'
  void router.replace({ query: {} })
}

watch(searchInput, (value) => {
  window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => {
    q.value = value.trim()
  }, 300)
})

watch([q, binding, region, forwardable], () => {
  if (syncingFromRoute) return
  normalizeQuery()
})

watch(
  () => route.query,
  () => applyRouteQuery(),
)

async function refresh(force = false) {
  await Promise.all([
    platforms.load(force),
    accounts.load(force),
    settings.load(force),
  ])
  const date = today.date ?? todayIsoIn(settings.data?.timezone)
  await Promise.all([today.load(date, force), accounts.loadStatuses(force)])
  statsReady.value = today.loaded && !today.loading
}

watch(
  () => ui.refreshTick,
  () => void refresh(true),
)

onMounted(async () => {
  await refresh()
  const saved = Number(window.sessionStorage.getItem(SCROLL_KEY) ?? '')
  if (Number.isFinite(saved) && saved > 0) {
    window.sessionStorage.removeItem(SCROLL_KEY)
    await nextTick()
    scrollAppTo(saved)
  }
})

onBeforeRouteLeave((to) => {
  if (to.name === 'provider-detail') {
    try {
      window.sessionStorage.setItem(SCROLL_KEY, String(appScrollTop()))
    } catch {
      /* 隐私模式忽略 */
    }
  }
})

onBeforeUnmount(() => {
  window.clearTimeout(searchTimer)
})
</script>

<template>
  <div class="page catalog-page">
    <PageHeader
      title="供应商"
    />

    <section class="catalog-stats" aria-label="供应商摘要">
      <div class="catalog-stat">
        <span class="metric-symbol" aria-hidden="true"><AppIcon name="layers" :size="18" /></span>
        <span class="catalog-stat__label">平台总数</span>
        <span class="catalog-stat__value">{{ totalPlatforms }}</span>
      </div>
      <div class="catalog-stat">
        <span class="metric-symbol" aria-hidden="true"><AppIcon name="check" :size="18" /></span>
        <span class="catalog-stat__label">已配置</span>
        <span class="catalog-stat__value">{{ configuredPlatforms }}</span>
      </div>
      <div class="catalog-stat">
        <span class="metric-symbol" aria-hidden="true"><AppIcon name="accounts" :size="18" /></span>
        <span class="catalog-stat__label">绑定账号</span>
        <span class="catalog-stat__value">{{ boundAccounts }}</span>
      </div>
    </section>

    <ProviderFilterBar
      :q="searchInput"
      :binding="binding"
      :region="region"
      :forwardable="forwardable"
      :regions="regions"
      :total="totalPlatforms"
      :result-count="filteredCards.length"
      @update:q="searchInput = $event"
      @update:binding="binding = $event"
      @update:region="region = $event"
      @update:forwardable="forwardable = $event"
      @clear="clearFilters"
    />

    <ErrorState v-if="error && !loading" :message="error" @retry="refresh(true)" />

    <div v-else-if="loading" class="provider-grid" aria-busy="true" aria-label="正在加载供应商">
      <div v-for="row in 8" :key="row" class="provider-skeleton">
        <div class="skeleton skeleton--line" style="width: 38%"></div>
        <div class="skeleton skeleton--line" style="width: 62%"></div>
        <div class="skeleton skeleton--line" style="width: 80%"></div>
      </div>
    </div>

    <EmptyState
      v-else-if="totalPlatforms === 0"
      icon="layers"
      title="尚无平台数据"
      text="后端还没有返回任何平台；请确认服务状态后重试。"
    >
      <template #action>
        <button class="btn btn--sm" type="button" @click="refresh(true)">重试</button>
      </template>
    </EmptyState>

    <EmptyState
      v-else-if="filteredCards.length === 0"
      icon="search"
      title="没有符合条件的供应商"
      text="试试更短的关键词，或清除绑定状态与区域筛选。"
    >
      <template #action>
        <button class="btn btn--sm" type="button" @click="clearFilters">清除筛选</button>
      </template>
    </EmptyState>

    <template v-else>
      <details v-for="group in groups" :key="group.name" class="catalog-group"
        :open="group.name === '已接入' || !!q || binding !== 'all' || region !== 'all'">
        <summary>{{ group.name }} <span class="badge badge--muted">{{ group.items.length }}</span></summary>
        <div class="provider-grid">
          <ProviderCard v-for="card in group.items" :key="card.id" :provider="card" :stats-ready="statsReady" />
        </div>
      </details>
    </template>
  </div>
</template>

<style scoped>
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.page-sub {
  margin-top: 4px;
  color: var(--muted);
  font-size: 13px;
  line-height: 20px;
}

.catalog-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 1px;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--border);
}

.catalog-stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 14px 18px;
  background: var(--surface);
}

.catalog-stat__label {
  color: var(--muted);
  font-size: 12px;
  line-height: 18px;
}

.catalog-stat__value {
  color: var(--text);
  font-size: 24px;
  line-height: 30px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}

.provider-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
}

.provider-skeleton {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-height: 188px;
  padding: 18px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}

/* 卡片列数：<540 1 列 / 540–819 2 列 / 820–1199 3 列 / ≥1200 4 列（视口断点） */
@media (min-width: 540px) {
  .provider-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (min-width: 820px) {
  .provider-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (min-width: 1200px) {
  .provider-grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}

.catalog-note {
  margin: 0;
}

@media (max-width: 767px) {
  .catalog-stat {
    padding: 12px 14px;
  }

  .catalog-stat__value {
    font-size: 21px;
    line-height: 28px;
  }
}
.catalog-group summary { cursor:pointer; font-size:15px; font-weight:600; padding-block:10px; }
.catalog-group summary .badge { margin-left:6px; }
.catalog-group:not([open]) { border-top:1px solid var(--border); }
</style>
