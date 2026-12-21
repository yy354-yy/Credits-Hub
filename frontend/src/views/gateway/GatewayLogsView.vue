<script setup lang="ts">
import GatewayNav from '@/components/GatewayNav.vue'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import ErrorState from '@/components/ErrorState.vue'
import SkeletonBlock from '@/components/SkeletonBlock.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import UiCard from '@/components/ui/UiCard.vue'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiTable from '@/components/ui/UiTable.vue'
import UiPagination from '@/components/ui/UiPagination.vue'
import StatCard from '@/components/ui/StatCard.vue'
import { getGatewayChannels, getGatewayUsagePage } from '@/api/endpoints'
import type { GatewayChannel, GatewayTotals, GatewayUsageRowFull } from '@/api/types'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'
import { describeError } from '@/utils/status'
import { formatCount, formatTimestamp } from '@/utils/format'

/** 一页固定 10 条（业主指定）。 */
const PAGE_SIZE = 10

const session = useSessionStore()
const ui = useUiStore()
const route = useRoute()

const scope = ref<'mine' | 'all'>('mine')
const scopeUserId = computed<number | null>(() =>
  scope.value === 'all' && session.isAdmin ? null : (session.userId ?? null),
)

const channels = ref<GatewayChannel[]>([])
const rows = ref<GatewayUsageRowFull[]>([])
const totals = ref<GatewayTotals>({ calls: 0, tokens: 0, errors: 0, today_calls: 0 })
const total = ref(0)
const page = ref(1)
const pages = ref(1)

const loading = ref(false)
const error = ref<string | null>(null)
const channelFilter = ref('')
const resultFilter = ref<'all' | 'ok' | 'error'>('all')
const dateFilter = ref('')

let abort: AbortController | null = null

const pageLabel = computed(() => `第 ${page.value} / ${pages.value} 页`)

const errorRate = computed(() => {
  if (totals.value.calls === 0) return '—'
  return `${((totals.value.errors / totals.value.calls) * 100).toFixed(1)}%`
})

const columns = computed(() => {
  const cols = [
    { key: 'time', label: '时间' },
    ...(scope.value === 'all' ? [{ key: 'user', label: '用户' }] : []),
    { key: 'channel', label: '通道' },
    { key: 'model', label: '模型' },
    { key: 'endpoint', label: '接口' },
    { key: 'status', label: '状态' },
    { key: 'tokens', label: 'Token（入/出）', align: 'right' as const },
    { key: 'ms', label: '耗时', align: 'right' as const },
    { key: 'stream', label: '流式' },
  ]
  return cols
})

function channelAlias(channel: string): string {
  if (channel === 'workbuddy') return 'wb'
  if (channel === 'minimax') return 'mm'
  if (channel === 'zhima') return 'zm'
  return channel || '—'
}

function statusTone(status: number): 'success' | 'warning' | 'danger' {
  if (status >= 500) return 'danger'
  if (status >= 400) return 'warning'
  return 'success'
}

async function load() {
  abort?.abort()
  const controller = new AbortController()
  abort = controller
  loading.value = true
  error.value = null
  try {
    const res = await getGatewayUsagePage({
      page: page.value,
      pageSize: PAGE_SIZE,
      channel: channelFilter.value || null,
      ok: resultFilter.value,
      date: dateFilter.value || null,
      userId: scopeUserId.value,
      signal: controller.signal,
    })
    if (controller.signal.aborted) return
    rows.value = res.items
    total.value = res.total
    pages.value = res.pages
    totals.value = res.totals
    if (page.value > res.pages) {
      page.value = res.pages
      await load()
    }
  } catch (err) {
    if (controller.signal.aborted) return
    error.value = describeError(err)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

async function loadChannels() {
  try {
    const res = await getGatewayChannels(scopeUserId.value)
    channels.value = res.channels
  } catch {
    channels.value = []
  }
}

function goPage(next: number) {
  if (next === page.value) return
  page.value = Math.min(Math.max(1, next), pages.value)
  void load()
}

function resetAndLoad() {
  page.value = 1
  void load()
}

function clearFilters() {
  channelFilter.value = ''
  resultFilter.value = 'all'
  dateFilter.value = ''
  resetAndLoad()
}

function reloadAll() {
  void loadChannels()
  void load()
}

watch([channelFilter, resultFilter, dateFilter, scope], () => {
  resetAndLoad()
})

watch(
  () => ui.refreshTick,
  () => reloadAll(),
)

onMounted(async () => {
  if (!session.checked) await session.ensureSession()
  if (session.isAdmin && route.query.scope === 'all') scope.value = 'all'
  await Promise.all([loadChannels(), load()])
})

onBeforeUnmount(() => abort?.abort())
</script>

<template>
  <div class="page logs-page">
    <PageHeader
      title="调用记录"
    >
      <template #actions>
        <label v-if="session.isAdmin" class="scope-switch">
          <span class="small muted">范围</span>
          <select v-model="scope" class="select select--sm" aria-label="数据范围">
            <option value="mine">我的</option>
            <option value="all">全部用户</option>
          </select>
        </label>
        <button class="btn" type="button" :disabled="loading" @click="reloadAll">
          <AppIcon name="refresh" :size="15" :class="{ spin: loading }" />
          刷新
        </button>
      </template>
    </PageHeader>
    <GatewayNav />


    <section class="stat-strip" aria-label="调用统计">
      <StatCard label="总调用" :value="formatCount(totals.calls)" hint="全部历史" />
      <StatCard label="今日调用" :value="formatCount(totals.today_calls)" hint="按全局时区" />
      <StatCard label="Token 合计" :value="formatCount(totals.tokens)" hint="入 + 出" />
      <StatCard
        label="失败调用"
        :value="formatCount(totals.errors)"
        :hint="`失败率 ${errorRate}`"
        :tone="totals.errors > 0 ? 'danger' : 'success'"
      />
    </section>

    <UiCard bare>
      <div class="logs-toolbar">
        <div class="logs-toolbar__filters">
          <label class="logs-field">
            <span class="field-label">通道</span>
            <select v-model="channelFilter" class="select select--sm">
              <option value="">全部</option>
              <option v-for="item in channels" :key="item.channel" :value="item.channel">
                {{ item.channel }}
              </option>
            </select>
          </label>
          <label class="logs-field">
            <span class="field-label">结果</span>
            <select v-model="resultFilter" class="select select--sm">
              <option value="all">全部</option>
              <option value="ok">成功</option>
              <option value="error">失败</option>
            </select>
          </label>
          <label class="logs-field">
            <span class="field-label">日期</span>
            <input v-model="dateFilter" class="input input--sm" type="date" />
          </label>
          <button class="btn btn--sm btn--ghost logs-clear" type="button" @click="clearFilters">
            <AppIcon name="filter" :size="13" />
            清空条件
          </button>
        </div>
        <div class="logs-toolbar__meta">
          <UiBadge tone="neutral">共 {{ formatCount(total) }} 条</UiBadge>
          <span class="small muted">{{ pageLabel }}</span>
        </div>
      </div>

      <ErrorState v-if="error && rows.length === 0" :message="error" title="调用记录加载失败" @retry="load" />

      <div v-else-if="loading && rows.length === 0" class="logs-loading">
        <SkeletonBlock :rows="6" />
      </div>

      <template v-else>
        <UiTable
          :columns="columns"
          :empty="rows.length === 0"
          :loading="loading"
          empty-title="没有符合条件的调用"
          empty-description="先在「API 网关」页拿一把 Key 发一个请求，再回来看。"
        >
          <tr v-for="row in rows" :key="row.id">
            <td class="small nowrap">{{ formatTimestamp(row.created_at) }}</td>
            <td v-if="scope === 'all'" class="small">{{ row.username ?? '—' }}</td>
            <td><code class="mono">{{ channelAlias(row.channel) }}</code></td>
            <td class="mono small">{{ row.model || '—' }}</td>
            <td class="small">{{ row.endpoint }}</td>
            <td>
              <UiBadge :tone="statusTone(row.status)" dot>{{ row.status }}</UiBadge>
            </td>
            <td class="is-right tnum">
              {{ formatCount(row.tokens_in) }} / {{ formatCount(row.tokens_out) }}
            </td>
            <td class="is-right tnum">{{ row.ms }} ms</td>
            <td class="small">{{ row.stream ? '是' : '否' }}</td>
          </tr>
        </UiTable>

        <div class="logs-pager">
          <span class="small muted">每页 {{ PAGE_SIZE }} 条 · 共 {{ formatCount(total) }} 条</span>
          <UiPagination :page="page" :pages="pages" :total="total" @change="goPage" />
        </div>
      </template>
    </UiCard>
  </div>
</template>

<style scoped>
.logs-page {
  display: flex;
  flex-direction: column;
  gap: var(--gap-4);
}

.stat-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.logs-toolbar {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border);
}

.logs-toolbar__filters {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  flex-wrap: wrap;
}

.logs-toolbar__meta {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.logs-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 132px;
}

.logs-field .field-label {
  font-size: 11px;
  color: var(--muted);
}

.select--sm,
.input--sm {
  height: 32px;
}

.logs-clear {
  height: 32px;
}

.logs-loading {
  padding: 16px;
}

.logs-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border-top: 1px solid var(--border);
}

.scope-switch {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

@media (max-width: 1023px) {
  .stat-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 767px) {
  .logs-field {
    flex: 1 1 140px;
  }

  .logs-clear {
    width: 100%;
  }
}
</style>
