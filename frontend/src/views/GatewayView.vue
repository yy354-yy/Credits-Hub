<script setup lang="ts">
import GatewayNav from '@/components/GatewayNav.vue'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import AppModal from '@/components/AppModal.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import CopyButton from '@/components/CopyButton.vue'
import ErrorState from '@/components/ErrorState.vue'
import SkeletonBlock from '@/components/SkeletonBlock.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import UiCard from '@/components/ui/UiCard.vue'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiTable from '@/components/ui/UiTable.vue'
import UiDropdown from '@/components/ui/UiDropdown.vue'
import UiInput from '@/components/ui/UiInput.vue'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'
import {
  createGatewayKey,
  deleteGatewayKey,
  getGatewayChannels,
  getGatewayKeySecret,
  getGatewayKeys,
  rotateGatewayKey,
  setGatewayKeyEnabled,
} from '@/api/endpoints'
import type { GatewayChannel, GatewayKey } from '@/api/types'
import { describeError } from '@/utils/status'
import { formatTimestampRelative } from '@/utils/format'

const session = useSessionStore()
const ui = useUiStore()
const route = useRoute()

/** 管理员可以切「我的 / 全部」；普通用户永远只看自己。 */
const scope = ref<'mine' | 'all'>('mine')
const scopeUserId = computed<number | null>(() =>
  scope.value === 'all' && session.isAdmin ? null : (session.userId ?? null),
)

const loading = ref(false)
const error = ref<string | null>(null)

const keys = ref<GatewayKey[]>([])
const channels = ref<GatewayChannel[]>([])
const busyKeyId = ref<number | null>(null)
const copyingId = ref<number | null>(null)
const rotatingId = ref<number | null>(null)

const search = ref('')
const statusFilter = ref<'all' | 'enabled' | 'disabled'>('all')

const createOpen = ref(false)
const creating = ref(false)
const createError = ref<string | null>(null)
const form = reactive({
  name: '',
  allChannels: false,
  channels: [] as string[],
  rpm_limit: '' as number | '',
  daily_limit: '' as number | '',
})

const issuedKey = ref<string | null>(null)

const deleteTarget = ref<GatewayKey | null>(null)
const deleting = ref(false)

function channelAvailable(channel: GatewayChannel) {
  return channel.available ?? (channel.accounts > 0)
}

const availableChannels = computed(() => channels.value.filter(channelAvailable))
const enabledKeys = computed(() => keys.value.filter((key) => key.enabled === 1))
const totalAccounts = computed(() => {
  const pools = new Map(channels.value.map(c => [c.platform_id, c.accounts]))
  return [...pools.values()].reduce((sum, count) => sum + count, 0)
})

const filteredKeys = computed(() => {
  const query = search.value.trim().toLowerCase()
  return keys.value.filter((key) => {
    if (statusFilter.value === 'enabled' && key.enabled === 0) return false
    if (statusFilter.value === 'disabled' && key.enabled === 1) return false
    if (!query) return true
    return (
      key.name.toLowerCase().includes(query) ||
      key.prefix.toLowerCase().includes(query) ||
      (key.username ?? '').toLowerCase().includes(query)
    )
  })
})

const columns = computed(() => {
  const cols = [
    { key: 'name', label: '名称' },
    { key: 'prefix', label: 'Key' },
    ...(scope.value === 'all' ? [{ key: 'owner', label: '归属' }] : []),
    { key: 'channels', label: '通道' },
    { key: 'limits', label: '限速 / 每日' },
    { key: 'used', label: '最近使用' },
    { key: 'status', label: '状态' },
    { key: 'actions', label: '操作', align: 'right' as const, width: '64px' },
  ]
  return cols
})

const quickLinks = [
  { to: '/gateway/logs', label: '调用记录', hint: '逐条明细，一页 10 条', icon: 'runs' },
  { to: '/gateway/stats', label: '调用统计', hint: '本日 / 本周 / 本月 / 指定日', icon: 'activity' },
  { to: '/gateway/guide', label: '接入指南', hint: 'Claude Code、Cursor、SDK 怎么填', icon: 'help' },
]

const expandedChannels = ref<string[]>([])
const channelNames: Record<string,string> = { workbuddy: 'WorkBuddy 国内版', workbuddy_intl: 'WorkBuddy 国际版', minimax: 'MiniMax', zhima: '芝麻', traecode: 'TRAE 代码版', traework: 'TRAE 工作版' }
function toggleModels(id: string) {
  expandedChannels.value = expandedChannels.value.includes(id)
    ? expandedChannels.value.filter(value => value !== id)
    : [...expandedChannels.value, id]
}

function compactTokens(tokens: number): string {
  if (!tokens) return '0 tok'
  if (tokens < 1000) return `${tokens} tok`
  if (tokens < 1_000_000) return `${(tokens / 1000).toFixed(1)}k tok`
  return `${(tokens / 1_000_000).toFixed(2)}M tok`
}

function keyChannels(key: GatewayKey): string[] {
  return key.channels
    .split(',')
    .map((c) => c.trim())
    .filter(Boolean)
}

async function load() {
  if (loading.value) return
  loading.value = true
  error.value = null
  try {
    const [keyRes, channelRes] = await Promise.all([
      getGatewayKeys(scopeUserId.value),
      getGatewayChannels(scopeUserId.value),
    ])
    keys.value = keyRes.keys
    channels.value = channelRes.channels
  } catch (err) {
    error.value = describeError(err)
  } finally {
    loading.value = false
  }
}

function openCreate() {
  form.name = ''
  form.channels = []
  form.allChannels = false
  form.rpm_limit = ''
  form.daily_limit = ''
  createError.value = null
  createOpen.value = true
}

function toggleChannel(channel: string) {
  const index = form.channels.indexOf(channel)
  if (index >= 0) form.channels.splice(index, 1)
  else form.channels.push(channel)
}

async function submitCreate() {
  if (creating.value) return
  createError.value = null
  if (!form.name.trim()) {
    createError.value = '请给密钥起个名字'
    return
  }
  if (!form.allChannels && !form.channels.length) {
    createError.value = '请选择可用通道'
    return
  }
  creating.value = true
  try {
    const created = await createGatewayKey({
      name: form.name.trim(),
      channels: form.allChannels ? [] : form.channels,
      rpm_limit: Number(form.rpm_limit) || 0,
      daily_limit: Number(form.daily_limit) || 0,
    })
    issuedKey.value = created.key
    createOpen.value = false
    ui.notify('success', '密钥已生成，之后也能在列表里点「复制」取回')
    await load()
  } catch (err) {
    createError.value = describeError(err)
  } finally {
    creating.value = false
  }
}

async function toggleEnabled(key: GatewayKey) {
  if (busyKeyId.value !== null) return
  busyKeyId.value = key.id
  try {
    await setGatewayKeyEnabled(key.id, key.enabled === 0)
    await load()
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    busyKeyId.value = null
  }
}

async function copyKey(key: GatewayKey) {
  if (copyingId.value !== null) return
  copyingId.value = key.id
  try {
    const res = await getGatewayKeySecret(key.id)
    try {
      await navigator.clipboard.writeText(res.key)
      ui.notify('success', `已复制完整 Key（${res.prefix}…）`)
    } catch {
      ui.notify('error', '浏览器拒绝了剪贴板写入，请手动复制下面的内容')
      issuedKey.value = res.key
    }
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    copyingId.value = null
  }
}

async function rotateKey(key: GatewayKey) {
  if (rotatingId.value !== null) return
  rotatingId.value = key.id
  try {
    const res = await rotateGatewayKey(key.id)
    issuedKey.value = res.key
    ui.notify('success', `已重建密钥（${res.prefix}…），旧值立即失效`)
    await load()
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    rotatingId.value = null
  }
}

async function confirmDelete() {
  const target = deleteTarget.value
  if (!target || deleting.value) return
  deleting.value = true
  try {
    await deleteGatewayKey(target.id)
    deleteTarget.value = null
    ui.notify('success', '密钥已删除')
    await load()
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    deleting.value = false
  }
}

function dismissIssued() {
  issuedKey.value = null
}

watch(scope, () => {
  void load()
})

watch(
  () => ui.refreshTick,
  () => void load(),
)

onMounted(async () => {
  if (!session.checked) await session.ensureSession()
  if (session.isAdmin && route.query.scope === 'all') scope.value = 'all'
  await load()
})
</script>

<template>
  <div class="page gateway-page">
    <PageHeader
      title="API 网关"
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
        <button class="btn btn--primary" type="button" @click="openCreate">
          <AppIcon name="plus" :size="15" />
          新建密钥
        </button>
      </template>
    </PageHeader>
    <GatewayNav />


    <ErrorState v-if="error && keys.length === 0" :message="error" title="网关数据加载失败" @retry="load" />

    <template v-else-if="loading && keys.length === 0 && channels.length === 0">
      <div class="card"><SkeletonBlock :rows="3" /></div>
      <div class="card"><SkeletonBlock :rows="5" /></div>
    </template>

    <template v-else>
      <div class="gateway-metrics">
        <div class="gateway-metric">
          <span class="metric-symbol" aria-hidden="true"><AppIcon name="server" :size="18" /></span>
        <span class="gateway-metric__label">可用通道</span>
          <strong class="gateway-metric__value tnum">{{ availableChannels.length }}<span class="gateway-metric__unit"> / {{ channels.length }}</span></strong>
          <span class="gateway-metric__hint">已绑定账号的通道</span>
        </div>
        <div class="gateway-metric">
          <span class="metric-symbol" aria-hidden="true"><AppIcon name="key" :size="18" /></span>
        <span class="gateway-metric__label">网关密钥</span>
          <strong class="gateway-metric__value tnum">{{ keys.length }}</strong>
          <span class="gateway-metric__hint">{{ enabledKeys.length }} 个启用 · {{ keys.length - enabledKeys.length }} 个停用</span>
        </div>
        <div class="gateway-metric">
          <span class="metric-symbol" aria-hidden="true"><AppIcon name="accounts" :size="18" /></span>
        <span class="gateway-metric__label">绑定账号</span>
          <strong class="gateway-metric__value tnum">{{ totalAccounts }}</strong>
          <span class="gateway-metric__hint">跨 {{ channels.length }} 个通道</span>
        </div>
        <nav class="gateway-quick" aria-label="网关快捷入口">
          <RouterLink v-for="link in quickLinks" :key="link.to" class="gateway-quick__item" :to="link.to">
            <AppIcon :name="link.icon" :size="15" />
            <span class="gateway-quick__text">
              <strong>{{ link.label }}</strong>
              <small>{{ link.hint }}</small>
            </span>
            <AppIcon name="chevron-right" :size="14" class="gateway-quick__chevron" />
          </RouterLink>
        </nav>
      </div>

      <UiCard title="通道状态" description="点击模型名复制。同名模型按密钥允许的通道顺序路由。">
        <div class="lane-grid">
          <article
            v-for="channel in channels"
            :key="channel.channel"
            class="lane"
            :class="{ 'lane--off': !channelAvailable(channel) }"
          >
            <div class="lane__head">
              <strong>{{ channelNames[channel.channel] ?? channel.title }}</strong>
              <UiBadge :tone="channelAvailable(channel) ? 'success' : 'neutral'" dot>
                {{ channel.forwarding_blocked && channel.accounts ? '转发受阻' : channelAvailable(channel) ? '可用' : '无账号' }}
              </UiBadge>
              <RouterLink class="small" :to="`/providers/${channel.platform_id}`">
                {{ channelAvailable(channel) && !channel.accounts ? '共享通道' : `${channel.accounts} 个账号` }}
              </RouterLink>
            </div>
            <div v-if="channel.forwarding_blocked" class="lane__pending small">
              <span>支持签到和余额查询 · 暂无可调用模型</span>
              <details>
                <summary>查看转发测试结果</summary>
                <p>国际站拒绝了网关请求（HTTP 400 · 11128）。以下为测试记录，不能据此判断账号的模型权限。</p>
                <p>自动选择 · auto</p>
                <p>限时免费 · DeepSeek V4.1 Flash、Hy4 Flash</p>
                <p>消耗积分 · MiniMax M4</p>
                <p>Pro · GPT-6.3-Astra</p>
              </details>
            </div>
            <div v-else class="lane__models">
              <CopyButton v-for="model in channel.models.slice(0, expandedChannels.includes(channel.channel) ? undefined : 3)"
                :key="model" :text="channel.platform_id === 'trae_cn' ? channel.channel + '/' + model : model" :label="model" small />
              <button v-if="channel.models.length > 3" class="btn btn--sm btn--ghost" type="button"
                :aria-expanded="expandedChannels.includes(channel.channel)" @click="toggleModels(channel.channel)">
                {{ expandedChannels.includes(channel.channel) ? '收起' : `其余 ${channel.models.length - 3} 个` }}
              </button>
            </div>
            <details v-if="channel.pool && channel.pool.length > 1" class="small muted">
              <summary>轮转明细</summary>
              <ul class="lane__pool">
                <li v-for="member in channel.pool" :key="member.id" class="lane__pool-row">
                  <span class="lane__pool-label">{{ member.label }}</span>
                  <span>{{ member.calls }} 次 · {{ compactTokens(member.tokens) }}</span>
                </li>
              </ul>
            </details>
          </article>
        </div>
      </UiCard>

      <UiCard bare class="keys-panel">
        <div class="gateway-toolbar">
          <div>
            <h2 class="ui-section-title">我的密钥</h2>
            <p class="field-hint">
              完整 Key 已加密存在服务端，点「复制」随时取回；标着「仅前缀」的旧 Key 没有原文，点「重建」换一个新值。</p>
          </div>
          <div class="gateway-toolbar__filters">
            <UiInput v-model="search" icon="search" placeholder="搜索名称或前缀…" size="sm" aria-label="搜索密钥" />
            <div class="ui-chips" role="group" aria-label="密钥状态">
              <button
                v-for="choice in [
                  { value: 'all', label: '全部' },
                  { value: 'enabled', label: '启用' },
                  { value: 'disabled', label: '已停用' },
                ] as const"
                :key="choice.value"
                class="ui-chip"
                :class="{ 'is-active': statusFilter === choice.value }"
                type="button"
                @click="statusFilter = choice.value"
              >
                {{ choice.label }}
              </button>
            </div>
            <UiBadge tone="neutral">{{ filteredKeys.length }} / {{ keys.length }}</UiBadge>
          </div>
        </div>

        <UiTable
          :columns="columns"
          :empty="filteredKeys.length === 0"
          empty-title="还没有匹配的密钥"
          empty-description="新建密钥后即可调用已授权的通道。"
        >
          <tr v-for="key in filteredKeys" :key="key.id">
            <td>
              <span class="key-name">{{ key.name }}</span>
            </td>
            <td class="mono small">
              {{ key.prefix }}… <UiBadge v-if="key.has_secret" tone="success" class="key-flag">可复制</UiBadge>
              <UiBadge v-else tone="neutral" class="key-flag" title="旧 Key 只保存了哈希">仅前缀</UiBadge>
            </td>
            <td v-if="scope === 'all'" class="small">{{ key.username ?? '—' }}</td>
            <td>
              <template v-if="keyChannels(key).length > 0">
                <span v-for="channel in keyChannels(key)" :key="channel" class="tag mono">{{ channel }}</span>
              </template>
              <span v-else class="small muted">全部通道</span>
            </td>
            <td class="small tnum">
              {{ key.rpm_limit ? `${key.rpm_limit}/分` : '不限' }} ·
              {{ key.daily_limit ? `${key.daily_limit}/天` : '不限' }}
            </td>
            <td class="small">
              {{ key.last_used_at ? formatTimestampRelative(key.last_used_at) : '未使用' }}
            </td>
            <td>
              <UiBadge :tone="key.enabled ? 'success' : 'neutral'" dot>
                {{ key.enabled ? '启用' : '已停用' }}
              </UiBadge>
            </td>
            <td class="is-right">
              <UiDropdown compact label="密钥操作">
                <button
                  role="menuitem"
                  type="button"
                  :disabled="!key.has_secret || copyingId === key.id"
                  :title="key.has_secret ? '复制完整 Key' : '旧 Key 没有保存原文，请用「重建」'"
                  @click="copyKey(key)"
                >
                  <AppIcon :name="copyingId === key.id ? 'spinner' : 'copy'" :size="14" :class="{ spin: copyingId === key.id }" />
                  复制 Key
                </button>
                <button
                  role="menuitem"
                  type="button"
                  :disabled="rotatingId === key.id"
                  title="换一个新值（旧值立即失效）"
                  @click="rotateKey(key)"
                >
                  <AppIcon :name="rotatingId === key.id ? 'spinner' : 'refresh'" :size="14" :class="{ spin: rotatingId === key.id }" />
                  重建密钥
                </button>
                <button
                  role="menuitem"
                  type="button"
                  :disabled="busyKeyId === key.id"
                  @click="toggleEnabled(key)"
                >
                  <AppIcon :name="key.enabled ? 'pause' : 'play'" :size="14" />
                  {{ key.enabled ? '停用密钥' : '启用密钥' }}
                </button>
                <button class="is-danger" role="menuitem" type="button" @click="deleteTarget = key">
                  <AppIcon name="trash" :size="14" />
                  删除密钥
                </button>
              </UiDropdown>
            </td>
          </tr>
        </UiTable>
      </UiCard>
    </template>

    <!-- 新建密钥 -->
    <AppModal :open="createOpen" title="新建网关密钥" width="520px" @close="createOpen = false">
      <div class="field">
        <label class="field-label" for="key-name">名称</label>
        <input id="key-name" v-model="form.name" class="input" type="text" maxlength="60" autocomplete="off" />
        <span class="field-hint">例如 Claude Code 或 Cursor。</span>
      </div>

      <div class="field">
        <span class="field-label">可用通道</span>
        <div class="channel-picks">
          <label class="channel-pick">
            <input type="checkbox" v-model="form.allChannels" @change="form.channels = []" />
            <span>全部通道（含以后新增的通道）</span>
          </label>
          <label v-for="channel in channels" :key="channel.channel" class="channel-pick">
            <input
              type="checkbox"
              :checked="form.channels.includes(channel.channel)"
              :disabled="form.allChannels || !channelAvailable(channel)"
              @change="toggleChannel(channel.channel)"
            />
            <span>
              <span>{{ channelNames[channel.channel] ?? channel.title }}</span>
              <span v-if="!channelAvailable(channel)" class="small muted">{{ channel.forwarding_blocked ? '（暂不支持转发）' : '（无账号）' }}</span>
            </span>
          </label>
        </div>
        <span class="field-hint">请选择至少一个通道。</span>
      </div>

      <div class="field-row key-limits">
        <div class="field">
          <label class="field-label" for="key-rpm">每分钟上限</label>
          <input id="key-rpm" v-model.number="form.rpm_limit" class="input" type="number" min="0" step="1" />
          <span class="field-hint">留空或填 0 表示不限</span>
        </div>
        <div class="field">
          <label class="field-label" for="key-daily">每日上限</label>
          <input id="key-daily" v-model.number="form.daily_limit" class="input" type="number" min="0" step="1" />
          <span class="field-hint">留空或填 0 表示不限</span>
        </div>
      </div>

      <div v-if="createError" class="alert alert--danger" role="alert">
        <AppIcon name="alert-circle" :size="16" />
        <div class="alert__body">{{ createError }}</div>
      </div>

      <template #footer>
        <button class="btn" type="button" :disabled="creating" @click="createOpen = false">取消</button>
        <button class="btn btn--primary" type="button" :disabled="creating" @click="submitCreate">
          <AppIcon :name="creating ? 'spinner' : 'key'" :size="15" :class="{ spin: creating }" />
          {{ creating ? '生成中…' : '生成密钥' }}
        </button>
      </template>
    </AppModal>

    <!-- 完整 Key：新建后 / 剪贴板被拒时展示 -->
    <AppModal :open="issuedKey !== null" title="完整 Key" width="560px" @close="dismissIssued">
      <p class="field-hint">
        这串 Key 也会加密保存在服务端，之后在列表里点「复制」就能再取回；不要发到公开的地方。</p>

      <div class="issued">
        <code class="issued__value mono">{{ issuedKey }}</code>
        <CopyButton :text="issuedKey ?? ''" label="复制" />
      </div>

      <template #footer>
        <button class="btn btn--primary" type="button" @click="dismissIssued">我已保存</button>
      </template>
    </AppModal>

    <ConfirmDialog
      :open="deleteTarget !== null"
      title="删除密钥"
      :message="`删除后「${deleteTarget?.prefix ?? ''}…」立即失效，正在使用它的客户端会收到 401。`"
      confirm-label="删除"
      danger
      :loading="deleting"
      @confirm="confirmDelete"
      @close="deleteTarget = null"
    />
  </div>
</template>

<style scoped>
.gateway-page {
  display: flex;
  flex-direction: column;
  gap: var(--gap-4);
}

.gateway-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr)) minmax(240px, 1.5fr);
  gap: 10px;
}

.gateway-metric {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 13px 15px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--card);
  box-shadow: var(--surface-shadow);
}

.gateway-metric__label {
  color: var(--muted);
  font-size: 11.5px;
}

.gateway-metric__value {
  font-size: 22px;
  font-weight: 600;
  line-height: 30px;
  letter-spacing: -0.02em;
}

.gateway-metric__unit {
  color: var(--muted);
  font-size: 13px;
  font-weight: 500;
}

.gateway-metric__hint {
  color: var(--muted);
  font-size: 11px;
}

.gateway-quick {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 6px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--card);
  box-shadow: var(--surface-shadow);
}

.gateway-quick__item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 8px;
  border-radius: 6px;
  color: var(--text-secondary);
  text-decoration: none;
}

.gateway-quick__item:hover {
  background: var(--secondary);
  color: var(--text);
  text-decoration: none;
}

.gateway-quick__text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
  line-height: 1.25;
}

.gateway-quick__text strong {
  font-size: 12px;
  font-weight: 600;
}

.gateway-quick__text small {
  color: var(--muted);
  font-size: 10.5px;
}

.gateway-quick__chevron {
  color: var(--muted);
}

.lane-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 12px;
}

.lane {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 12px 14px;
  background: var(--surface-raised);
}

.lane--off {
  opacity: 0.72;
}

.lane__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.lane__title {
  font-size: 13px;
  font-weight: 600;
}

.lane__meta {
  margin: 4px 0 8px;
}

.lane__models {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.lane__pool {
  list-style: none;
  margin: 8px 0 0;
  padding: 8px 0 0;
  border-top: 1px dashed var(--border);
  display: grid;
  gap: 4px;
}

.lane__pool-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.lane__pool-label {
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.lane__pool-stat {
  font-size: 11px;
  color: var(--muted);
  flex: none;
}

.lane__foot {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--border);
  flex-wrap: wrap;
}

.gateway-toolbar {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 14px 16px;
  border-bottom: 1px solid var(--border);
}

.gateway-toolbar__filters {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.key-name {
  font-weight: 500;
}

.key-flag {
  margin-left: 6px;
}

.channel-picks {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
}

.channel-pick {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}

.issued {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 12px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
}

.issued__value {
  flex: 1;
  min-width: 0;
  font-size: 12px;
  word-break: break-all;
}

@media (max-width: 1200px) {
  .gateway-metrics {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  .gateway-quick {
    grid-column: 1 / -1;
    flex-direction: row;
    flex-wrap: wrap;
  }

  .gateway-quick__item {
    flex: 1 1 180px;
  }
}

@media (max-width: 767px) {
  .gateway-metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .gateway-metric:last-of-type {
    grid-column: 1 / -1;
  }

  .gateway-toolbar__filters {
    width: 100%;
  }
}

.gateway-page .lane-grid { grid-template-columns: minmax(0,1fr); }
.gateway-page .lane-grid .lane { display:grid; grid-template-columns: 225px minmax(0,1fr); align-items:center; gap:8px 16px; padding:9px 14px; }
.gateway-page .lane__head { justify-content:flex-start; flex-wrap:wrap; gap:9px; }
.gateway-page .lane__models { display:flex; flex-wrap:wrap; gap:6px; margin:0; }
.lane__models :deep(.copy-btn) { font:500 12px var(--font-mono,monospace); max-width:100%; white-space:normal; overflow-wrap:anywhere; height:auto; min-height:30px; }
.lane__pending { display:flex; flex-wrap:wrap; align-items:baseline; gap:6px 14px; min-width:0; }
.lane__pending details[open] { flex-basis:100%; }
.lane__pending summary { color:var(--accent); }
.lane__pending p { margin:5px 0; line-height:1.6; }
.lane details { grid-column:1/-1; }
.lane summary { cursor:pointer; }
.gateway-page .keys-panel { min-height:280px; }
.gateway-page .gateway-toolbar { padding:20px; }
@media(max-width:1150px) {
  .gateway-page .lane-grid .lane { grid-template-columns:minmax(0,1fr); }
}
</style>
