<script setup lang="ts">
import GatewayNav from '@/components/GatewayNav.vue'
/**
 * ZM 调用统计 —— 把旧芝麻网关「网关监控」页原样搬过来：
 * 8 个总览数字、账户调用排行（今日）、账户调用明细、手机号筛选，都是按手机号聚合。 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import ErrorState from '@/components/ErrorState.vue'
import SkeletonBlock from '@/components/SkeletonBlock.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import UiCard from '@/components/ui/UiCard.vue'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiTable from '@/components/ui/UiTable.vue'
import UiPagination from '@/components/ui/UiPagination.vue'
import StatCard from '@/components/ui/StatCard.vue'
import { getZmStats } from '@/api/endpoints'
import type { ZmStats } from '@/api/types'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'
import { describeError } from '@/utils/status'

const session = useSessionStore()
const ui = useUiStore()

const PAGE_SIZE = 10

const data = ref<ZmStats | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)
const phoneInput = ref('')
const appliedPhone = ref('')

const rankPage = ref(1)
const detailPage = ref(1)

let abort: AbortController | null = null

const detailColumns = [
  { key: 'phone', label: '手机号/备注' },
  { key: 'cnt', label: '请求次数', align: 'right' as const },
  { key: 'today', label: '今日', align: 'right' as const },
  { key: 'tokens', label: 'Token 用量', align: 'right' as const },
  { key: 'succ', label: '成功率' },
  { key: 'last', label: '最后调用' },
]

/** tokens 用旧页面的写法：1000 以下原样，K / M 两位内。 */
function tokensText(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (!Number.isFinite(n) || n <= 0) return '0'
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(0)}K`
  return String(n)
}

function tokensShort(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (!Number.isFinite(n) || n <= 0) return '0'
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`
  return String(n)
}

const detail = computed(() => data.value?.detail ?? [])
const rankRows = computed(() => detail.value)
const maxCount = computed(() => Math.max(1, ...detail.value.map((d) => d.cnt)))

const rankTotalPages = computed(() => Math.max(1, Math.ceil(rankRows.value.length / PAGE_SIZE)))
const detailTotalPages = computed(() => Math.max(1, Math.ceil(detail.value.length / PAGE_SIZE)))

const rankSlice = computed(() =>
  rankRows.value.slice((rankPage.value - 1) * PAGE_SIZE, rankPage.value * PAGE_SIZE),
)
const detailSlice = computed(() =>
  detail.value.slice((detailPage.value - 1) * PAGE_SIZE, detailPage.value * PAGE_SIZE),
)

const stats = computed(() => {
  const d = data.value
  return [
    { label: '累计账户', value: String(d?.accounts ?? '—'), icon: 'accounts' },
    { label: '今日活跃', value: String(d?.active_today ?? '—'), icon: 'activity' },
    { label: '今日请求', value: String(d?.today_requests ?? '—'), icon: 'server' },
    { label: '今日 Tokens', value: d ? tokensShort(d.today_tokens) : '-', icon: 'wallet' },
    { label: '本周请求', value: String(d?.week_requests ?? '—'), icon: 'calendar' },
    { label: '本月请求', value: String(d?.month_requests ?? '—'), icon: 'calendar' },
    { label: '总调用量', value: String(d?.total_requests ?? '—'), icon: 'runs' },
    { label: '总 Tokens', value: d ? tokensText(d.total_tokens) : '-', icon: 'wallet' },
  ]
})

async function load() {
  abort?.abort()
  const controller = new AbortController()
  abort = controller
  loading.value = true
  error.value = null
  try {
    const res = await getZmStats(appliedPhone.value || null, controller.signal)
    if (controller.signal.aborted) return
    data.value = res
    rankPage.value = 1
    detailPage.value = 1
  } catch (err) {
    if (controller.signal.aborted) return
    error.value = describeError(err)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

function applyFilter() {
  appliedPhone.value = phoneInput.value.trim()
  void load()
}

function clearFilter() {
  phoneInput.value = ''
  appliedPhone.value = ''
  void load()
}

function goRankPage(page: number) {
  if (page < 1 || page > rankTotalPages.value) return
  rankPage.value = page
}

function goDetailPage(page: number) {
  if (page < 1 || page > detailTotalPages.value) return
  detailPage.value = page
}

/* 分页越界时回退一页（筛选后条目变少） */
watch(rankRows, () => {
  if (rankPage.value > rankTotalPages.value) rankPage.value = rankTotalPages.value
})
watch(detail, () => {
  if (detailPage.value > detailTotalPages.value) detailPage.value = detailTotalPages.value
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
  <div class="page zm-page">
    <PageHeader
      title="ZM 调用统计"
    >
      <template #actions>
        <button class="btn" type="button" :disabled="loading" @click="load">
          <AppIcon name="refresh" :size="15" :class="{ spin: loading }" />
          刷新
        </button>
      </template>
    </PageHeader>
    <GatewayNav />


    <UiCard>
      <div class="zm-filter">
        <label class="field-label" for="zm-phone">按手机号筛选调用情况</label>
        <div class="zm-filter__row">
          <input
            id="zm-phone"
            v-model="phoneInput"
            class="input"
            type="tel"
            maxlength="20"
            placeholder="留空 = 显示全部账户；可填完整号或 133****0630"
            @keyup.enter="applyFilter"
          />
          <button class="btn btn--primary btn--sm" type="button" :disabled="loading" @click="applyFilter">
            应用筛选</button>
          <button class="btn btn--ghost btn--sm" type="button" :disabled="loading" @click="clearFilter">
            清除
          </button>
        </div>
        <p v-if="appliedPhone" class="field-hint">
          当前筛选：<code class="mono">{{ data?.phone ?? appliedPhone }}</code>
        </p>
      </div>
    </UiCard>

    <ErrorState v-if="error && !data" :message="error" title="ZM 调用统计加载失败" @retry="load" />

    <template v-else-if="loading && !data">
      <div class="stat-grid"><SkeletonBlock v-for="i in 8" :key="i" :rows="2" /></div>
      <div class="card"><SkeletonBlock :rows="6" /></div>
    </template>

    <template v-else>
      <div class="stat-grid">
        <StatCard
          v-for="item in stats"
          :key="item.label"
          :label="item.label"
          :value="item.value"
          :icon="item.icon"
        />
      </div>

      <UiCard title="账户调用排行（今日）" description="同一手机号合并统计">
        <template #actions>
          <UiBadge tone="neutral">{{ detail.length }} 个账户</UiBadge>
        </template>

        <p v-if="detail.length === 0" class="empty-hint">今日暂无调用</p>

        <template v-else>
          <ol class="rank">
            <li v-for="(row, index) in rankSlice" :key="row.account_id ?? index" class="rank__row">
              <span class="rank__no tnum">
                {{ (rankPage - 1) * PAGE_SIZE + index < 3 ? ['🥇', '🥈', '🥉'][(rankPage - 1) * PAGE_SIZE + index] : (rankPage - 1) * PAGE_SIZE + index + 1 }}
              </span>
              <span class="rank__phone mono">
                {{ row.phone }}
                <b v-if="row.alias" class="rank__alias">{{ row.alias }}</b>
              </span>
              <span class="rank__bar">
                <i :style="{ width: `${Math.round((100 * row.cnt) / maxCount)}%` }" />
              </span>
              <span class="rank__count tnum">{{ row.cnt }} 次</span>
            </li>
          </ol>

          <div class="zm-pager">
            <span class="small muted">共 {{ detail.length }} 条</span>
            <UiPagination :page="rankPage" :pages="rankTotalPages" :total="detail.length" @change="goRankPage" />
          </div>
        </template>
      </UiCard>

      <UiCard title="账户调用明细" description="请求次数与 Tokens 是累计值，成功率按全部调用算。" bare>
        <template #actions>
          <UiBadge tone="neutral">{{ detail.length }} 行</UiBadge>
        </template>

        <UiTable
          :columns="detailColumns"
          :empty="detail.length === 0"
          empty-title="暂无数据"
          dense
        >
          <tr v-for="(row, index) in detailSlice" :key="row.account_id ?? index">
            <td class="mono">
              {{ row.phone }}
              <span v-if="row.alias" class="alias">{{ row.alias }}</span>
            </td>
            <td class="is-right tnum">{{ row.cnt }}</td>
            <td class="is-right tnum">{{ row.today_cnt }}</td>
            <td class="is-right tnum">{{ tokensText(row.tokens) }}</td>
            <td>
              <UiBadge :tone="row.succ >= 95 ? 'success' : 'danger'">{{ row.succ }}%</UiBadge>
            </td>
            <td class="small nowrap">{{ row.last }}</td>
          </tr>
        </UiTable>

        <div class="zm-pager">
          <span class="small muted">共 {{ detail.length }} 条 / {{ detailTotalPages }} 页</span>
          <UiPagination :page="detailPage" :pages="detailTotalPages" :total="detail.length" @change="goDetailPage" />
        </div>
      </UiCard>

      <p v-if="data" class="small muted">统计时间：{{ data.generated_at }}（Asia/Shanghai）</p>
    </template>
  </div>
</template>

<style scoped>
.zm-page {
  display: flex;
  flex-direction: column;
  gap: var(--gap-4);
}

.zm-filter {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.zm-filter__row {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}

.zm-filter__row .input {
  flex: 1 1 280px;
  min-width: 0;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.rank {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.rank__row {
  display: grid;
  grid-template-columns: 28px minmax(96px, 140px) minmax(60px, 1fr) 72px;
  align-items: center;
  gap: 10px;
}

.rank__no {
  text-align: center;
  font-weight: 600;
  color: var(--muted);
}

.rank__phone {
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rank__alias {
  font-size: 12px;
  color: var(--accent);
}

.rank__bar {
  height: 8px;
  border-radius: 999px;
  background: var(--secondary);
  overflow: hidden;
}

.rank__bar i {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, var(--primary), var(--chart-2));
}

.rank__count {
  text-align: right;
  font-size: 12px;
  color: var(--muted);
}

.alias {
  margin-left: 6px;
  font-size: 12px;
  color: var(--accent);
}

.zm-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--border);
}

@media (max-width: 1023px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .rank__row {
    grid-template-columns: 24px 1fr 64px;
  }

  .rank__bar {
    display: none;
  }
}
</style>
