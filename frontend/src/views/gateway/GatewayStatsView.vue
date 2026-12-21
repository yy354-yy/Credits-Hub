<script setup lang="ts">
import GatewayNav from '@/components/GatewayNav.vue'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import ErrorState from '@/components/ErrorState.vue'
import SkeletonBlock from '@/components/SkeletonBlock.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import UiCard from '@/components/ui/UiCard.vue'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiTable from '@/components/ui/UiTable.vue'
import StatCard from '@/components/ui/StatCard.vue'
import { getGatewayStats } from '@/api/endpoints'
import type { GatewayStats, GatewayStatsPeriod, GatewayStatPoints } from '@/api/types'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'
import { describeError } from '@/utils/status'
import { formatCount } from '@/utils/format'

const session = useSessionStore()
const ui = useUiStore()

const PERIODS: { key: GatewayStatsPeriod; label: string; hint: string }[] = [
  { key: 'today', label: '本日', hint: '按小时看当天调用' },
  { key: 'week', label: '本周', hint: '周一起 7 天' },
  { key: 'month', label: '本月', hint: '当月 1 日起' },
  { key: 'custom', label: '自定义', hint: '选一个区间' },
]

const period = ref<GatewayStatsPeriod>('today')
const anchorDate = ref('')
const fromDate = ref('')
const toDate = ref('')
const scope = ref<'mine' | 'all'>('mine')
const scopeUserId = computed<number | null>(() =>
  scope.value === 'all' && session.isAdmin ? null : (session.userId ?? null),
)

const data = ref<GatewayStats | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)

let abort: AbortController | null = null

const channelColumns = [
  { key: 'channel', label: '通道' },
  { key: 'calls', label: '调用', align: 'right' as const },
  { key: 'errors', label: '失败', align: 'right' as const },
  { key: 'rate', label: '成功率', align: 'right' as const },
  { key: 'tokens', label: 'Token', align: 'right' as const },
]

const modelColumns = [
  { key: 'model', label: '模型' },
  { key: 'calls', label: '调用', align: 'right' as const },
  { key: 'tokens', label: 'Token', align: 'right' as const },
]

async function load() {
  abort?.abort()
  const controller = new AbortController()
  abort = controller
  if (period.value === 'custom' && !fromDate.value) {
    data.value = null
    return
  }
  loading.value = true
  error.value = null
  try {
    const res = await getGatewayStats({
      period: period.value,
      date: period.value === 'custom' ? null : anchorDate.value || null,
      from: period.value === 'custom' ? fromDate.value : null,
      to: period.value === 'custom' ? toDate.value || fromDate.value : null,
      userId: scopeUserId.value,
      signal: controller.signal,
    })
    if (controller.signal.aborted) return
    data.value = res
  } catch (err) {
    if (controller.signal.aborted) return
    error.value = describeError(err)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

function pick(p: GatewayStatsPeriod) {
  period.value = p
  if (p === 'custom' && !fromDate.value) {
    fromDate.value = anchorDate.value || new Date().toISOString().slice(0, 10)
    toDate.value = fromDate.value
  }
  void load()
}

const successRateText = computed(() => {
  const rate = data.value?.success_rate
  if (rate === null || rate === undefined) return '—'
  return `${(rate * 100).toFixed(1)}%`
})

const successTone = computed<'success' | 'warning' | 'danger' | 'default'>(() => {
  const rate = data.value?.success_rate
  if (rate === null || rate === undefined) return 'default'
  if (rate >= 0.99) return 'success'
  if (rate >= 0.95) return 'warning'
  return 'danger'
})

function bucketLabel(slot: number): string {
  const iso = new Date(slot * 1000).toISOString()
  return data.value?.bucket === 'hour' ? iso.slice(11, 16) : iso.slice(5, 10)
}

const chart = computed(() => {
  const series = data.value?.series ?? []
  const width = 720
  const height = 190
  const padX = 8
  const padY = 14
  if (series.length === 0) {
    return { empty: true, width, height, callsLine: '', errorLine: '', grid: [], labels: [] as { x: number; text: string }[] }
  }
  const maxCalls = Math.max(1, ...series.map((b) => b.calls))
  const stepX = series.length > 1 ? (width - padX * 2) / (series.length - 1) : 0
  const y = (value: number) => height - padY - (value / maxCalls) * (height - padY * 2)
  const x = (index: number) => padX + stepX * index
  const callsLine = series.map((b, i) => `${x(i).toFixed(1)},${y(b.calls).toFixed(1)}`).join(' ')
  const errorLine = series
    .map((b, i) => `${x(i).toFixed(1)},${y(Math.min(b.errors, maxCalls)).toFixed(1)}`)
    .join(' ')
  const grid = [0, 0.5, 1].map((ratio) => ({
    y: (padY + ratio * (height - padY * 2)).toFixed(1),
    value: Math.round(maxCalls * (1 - ratio)),
  }))
  const every = series.length > 12 ? Math.ceil(series.length / 8) : 1
  const labels = series
    .map((b, i) => ({ x: x(i), text: bucketLabel(b.slot), index: i }))
    .filter((item) => item.index % every === 0)
    .map((item) => ({ x: item.x, text: item.text }))
  return { empty: false, width, height, callsLine, errorLine, grid, labels }
})

function channelAlias(channel: string): string {
  if (channel === 'workbuddy') return 'wb'
  if (channel === 'minimax') return 'mm'
  if (channel === 'zhima') return 'zm'
  return channel || '—'
}

function pointValue(value: number | null): string {
  if (value === null) return '暂无快照'
  return formatCount(Math.round(value * 100) / 100)
}

function pointTone(entry: GatewayStatPoints): 'success' | 'neutral' {
  return entry.remaining === null ? 'neutral' : 'success'
}

watch([anchorDate, fromDate, toDate, scope], () => {
  void load()
})

watch(
  () => ui.refreshTick,
  () => void load(),
)

onMounted(async () => {
  if (!session.checked) await session.ensureSession()
  await load()
})

onBeforeUnmount(() => abort?.abort())
</script>

<template>
  <div class="page stats-page">
    <PageHeader
      title="调用统计"
    >
      <template #actions>
        <label v-if="session.isAdmin" class="scope-switch">
          <span class="small muted">范围</span>
          <select v-model="scope" class="select select--sm" aria-label="数据范围">
            <option value="mine">我的</option>
            <option value="all">全部用户</option>
          </select>
        </label>
        <button class="btn" type="button" :disabled="loading" @click="load">
          <AppIcon name="refresh" :size="15" :class="{ spin: loading }" />
          刷新
        </button>
      </template>
    </PageHeader>
    <GatewayNav />


    <UiCard>
      <div class="range">
        <div class="ui-chips" role="group" aria-label="统计区间">
          <button
            v-for="item in PERIODS"
            :key="item.key"
            class="ui-chip"
            :class="{ 'is-active': period === item.key }"
            type="button"
            :title="item.hint"
            @click="pick(item.key)"
          >
            {{ item.label }}
          </button>
        </div>

        <div v-if="period !== 'custom'" class="range__date">
          <label class="small muted" for="stats-anchor">日期</label>
          <input
            id="stats-anchor"
            v-model="anchorDate"
            class="input input--sm"
            type="date"
            :title="period === 'today' ? '看某一天的调用' : '以这一天为基准（本周/本月）'"
          />
          <button class="btn btn--sm btn--ghost" type="button" @click="anchorDate = ''">
            回到当前
          </button>
        </div>

        <div v-else class="range__date">
          <label class="small muted" for="stats-from">从</label>
          <input id="stats-from" v-model="fromDate" class="input input--sm" type="date" />
          <label class="small muted" for="stats-to">到</label>
          <input id="stats-to" v-model="toDate" class="input input--sm" type="date" />
        </div>
      </div>
      <p v-if="data" class="range__hint">
        {{ data.label }} · 分桶按 {{ data.bucket === 'hour' ? '小时' : '天' }}
      </p>
    </UiCard>

    <ErrorState v-if="error && !data" :message="error" title="统计加载失败" @retry="load" />

    <div v-else-if="loading && !data" class="card">
      <SkeletonBlock :rows="5" />
    </div>

    <template v-else-if="data">
      <section class="stat-strip" aria-label="区间总量">
        <StatCard label="调用次数" :value="formatCount(data.calls)" :hint="data.label" />
        <StatCard
          label="成功率"
          :value="successRateText"
          :hint="`失败 ${formatCount(data.errors)} 次`"
          :tone="successTone"
        />
        <StatCard
          label="Token（入/出）"
          :value="`${formatCount(data.tokens_in)} / ${formatCount(data.tokens_out)}`"
          hint="输入 / 输出"
        />
        <StatCard label="平均耗时" :value="data.avg_ms ? `${data.avg_ms} ms` : '—'" hint="按区间平均" />
      </section>

      <UiCard title="调用趋势">
        <template #actions>
          <UiBadge tone="neutral">{{ data.bucket === 'hour' ? '按小时' : '按天' }}</UiBadge>
        </template>
        <p class="chart-note small muted">
          蓝线是调用次数，虚线是其中失败次数；总共 {{ formatCount(data.calls) }} 次，失败
          {{ formatCount(data.errors) }} 次。</p>

        <p v-if="chart.empty" class="empty-hint">这个区间还没有调用。</p>

        <div v-else class="chart">
          <svg
            :viewBox="`0 0 ${chart.width} ${chart.height}`"
            class="chart__svg"
            role="img"
            aria-label="调用趋势折线图"
            preserveAspectRatio="none"
          >
            <line
              v-for="line in chart.grid"
              :key="line.y"
              :x1="0"
              :x2="chart.width"
              :y1="line.y"
              :y2="line.y"
              class="chart__grid"
            />
            <polyline :points="chart.callsLine" class="chart__line" />
            <polyline :points="chart.errorLine" class="chart__line chart__line--error" />
          </svg>
          <div class="chart__axis">
            <span v-for="label in chart.labels" :key="label.text + label.x" class="chart__tick small muted">
              {{ label.text }}
            </span>
          </div>
          <div class="chart__legend small muted">
            <span class="chart__key"><i class="dot dot--calls" /> 调用</span>
            <span class="chart__key"><i class="dot dot--error" /> 失败</span>
            <span v-if="chart.grid.length > 0">峰值 {{ chart.grid[0].value }} 次/{{ data.bucket === 'hour' ? '小时' : '天' }}</span>
          </div>
        </div>
      </UiCard>

      <div class="stats-two">
        <UiCard title="按通道" bare>
          <UiTable
            :columns="channelColumns"
            :empty="data.channels.length === 0"
            empty-title="区间内没有调用"
            dense
          >
            <tr v-for="row in data.channels" :key="row.channel">
              <td><code class="mono">{{ channelAlias(row.channel) }}</code></td>
              <td class="is-right tnum">{{ formatCount(row.calls) }}</td>
              <td class="is-right tnum">{{ formatCount(row.errors) }}</td>
              <td class="is-right tnum">
                {{ row.success_rate === null ? '—' : `${(row.success_rate * 100).toFixed(1)}%` }}
              </td>
              <td class="is-right tnum">{{ formatCount(row.tokens) }}</td>
            </tr>
          </UiTable>
        </UiCard>

        <UiCard title="按模型" description="调用量前 12 名" bare>
          <UiTable
            :columns="modelColumns"
            :empty="data.models.length === 0"
            empty-title="区间内没有调用"
            dense
          >
            <tr v-for="row in data.models" :key="`${row.channel}/${row.model}`">
              <td class="mono small">{{ channelAlias(row.channel) }}/{{ row.model || '—' }}</td>
              <td class="is-right tnum">{{ formatCount(row.calls) }}</td>
              <td class="is-right tnum">{{ formatCount(row.tokens) }}</td>
            </tr>
          </UiTable>
        </UiCard>
      </div>

      <UiCard title="积分">
        <p class="chart-note small muted">
          剩余积分取账号最近一次真实余额快照；消耗是本次区间内「期初 − 期末」的差，没有快照就显示暂无。</p>
        <p v-if="data.points.length === 0" class="empty-hint">还没有可统计的通道。</p>
        <div v-else class="points">
          <article v-for="entry in data.points" :key="entry.channel" class="point-card">
            <header class="point-card__head">
              <code class="mono">{{ channelAlias(entry.channel) }}</code>
              <UiBadge :tone="pointTone(entry)" dot>
                {{ entry.remaining === null ? '无快照' : '有快照' }}
              </UiBadge>
            </header>
            <dl class="point-card__grid">
              <div>
                <dt class="small muted">剩余积分</dt>
                <dd class="tnum">{{ pointValue(entry.remaining) }}</dd>
              </div>
              <div>
                <dt class="small muted">区间消耗</dt>
                <dd class="tnum">{{ pointValue(entry.consumed) }}</dd>
              </div>
              <div>
                <dt class="small muted">账号数</dt>
                <dd class="tnum">{{ entry.accounts }}</dd>
              </div>
            </dl>
            <p class="small muted">
              单位 {{ entry.unit ?? '—' }}
              <template v-if="entry.observed_at"> · 观测于 {{ entry.observed_at }}</template>
            </p>
          </article>
        </div>
      </UiCard>
    </template>
  </div>
</template>

<style scoped>
.stats-page {
  display: flex;
  flex-direction: column;
  gap: var(--gap-4);
}

.scope-switch {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.range {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.range__date {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.range__hint {
  margin: 10px 0 0;
  color: var(--muted);
  font-size: 12px;
}

.input--sm,
.select--sm {
  height: 32px;
}

.stat-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.chart-note {
  margin: 0 0 12px;
  line-height: 18px;
  max-width: 78ch;
}

.chart {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.chart__svg {
  width: 100%;
  height: 200px;
  display: block;
}

.chart__grid {
  stroke: var(--border);
  stroke-width: 1;
  stroke-dasharray: 3 4;
}

.chart__line {
  fill: none;
  stroke: var(--accent);
  stroke-width: 2;
  vector-effect: non-scaling-stroke;
}

.chart__line--error {
  stroke: var(--danger, #d9534f);
  stroke-dasharray: 4 4;
}

.chart__axis {
  display: flex;
  justify-content: space-between;
  gap: 4px;
  overflow: hidden;
}

.chart__tick {
  white-space: nowrap;
  font-size: 11px;
}

.chart__legend {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  align-items: center;
}

.chart__key {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
}

.dot--calls {
  background: var(--accent);
}

.dot--error {
  background: var(--danger, #d9534f);
}

.stats-two {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--gap-4);
  align-items: start;
}

.points {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
}

.point-card {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 12px;
  background: var(--surface-raised);
}

.point-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.point-card__grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin: 0 0 6px;
}

.point-card__grid dd {
  margin: 2px 0 0;
  font-size: 16px;
  font-weight: 600;
}

@media (max-width: 1100px) {
  .stats-two {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 1023px) {
  .stat-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
