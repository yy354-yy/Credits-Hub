<script setup lang="ts">
import GatewayNav from '@/components/GatewayNav.vue'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import AppModal from '@/components/AppModal.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import CopyButton from '@/components/CopyButton.vue'
import ErrorState from '@/components/ErrorState.vue'
import EmptyState from '@/components/EmptyState.vue'
import SkeletonBlock from '@/components/SkeletonBlock.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import UiCard from '@/components/ui/UiCard.vue'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiTable from '@/components/ui/UiTable.vue'
import UiDropdown from '@/components/ui/UiDropdown.vue'
import UiInput from '@/components/ui/UiInput.vue'
import KeyAccountPicker from '@/components/gateway/KeyAccountPicker.vue'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'
import {
  createGatewayKey,
  deleteGatewayKey,
  getGatewayChannels,
  getGatewayKeyAccounts,
  getGatewayKeySecret,
  getGatewayKeys,
  rotateGatewayKey,
  setGatewayKeyEnabled,
  updateGatewayKey,
} from '@/api/endpoints'
import type { GatewayChannel, GatewayKey, GatewayKeyAccount } from '@/api/types'
import { describeError } from '@/utils/status'
import { formatTimestampRelative } from '@/utils/format'
import {
  channelModelsFallback,
  channelModelsSourceLabel,
  channelModelsState,
  GATEWAY_CHANNEL_NAMES as channelNames,
  gatewayChannelLabel,
  visibleGatewayChannels,
} from '@/utils/gatewayChannels'
import {
  dedupeIds,
  invalidSelectedAccountIds,
  keyAccountIds,
  parseGatewayKeyChannels,
  resolveKeyAccounts,
} from '@/utils/gatewayKeyAccounts'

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

/** 新建与编辑共用同一个表单；editingKey 为空表示新建。 */
const keyFormOpen = ref(false)
const editingKey = ref<GatewayKey | null>(null)
const submitting = ref(false)
const formError = ref<string | null>(null)
const form = reactive({
  name: '',
  allChannels: false,
  channels: [] as string[],
  account_ids: [] as string[],
  rpm_limit: '' as number | '',
  daily_limit: '' as number | '',
})

/** 弹窗内当前所选渠道下可选账号（每次打开/切换渠道重新拉取）。 */
const modalAccounts = ref<GatewayKeyAccount[]>([])
const modalAccountsLoading = ref(false)
const modalAccountsError = ref<string | null>(null)
let modalAccountsSeq = 0

/** 列表展示账号 label 用的目录：合并已经拉取到的账号，未查到按失效提示。 */
const accountDirectory = ref<Record<string, GatewayKeyAccount>>({})
const directoryReady = ref(false)
let directorySeq = 0

const issuedKey = ref<string | null>(null)

const deleteTarget = ref<GatewayKey | null>(null)
const deleting = ref(false)

/** 通道状态只展示可用且可转发的通道；workbuddy 等不可代理通道不再出现。 */
const visibleChannels = computed(() => visibleGatewayChannels(channels.value))
const enabledKeys = computed(() => keys.value.filter((key) => key.enabled === 1))
const totalModels = computed(() =>
  visibleChannels.value.reduce((sum, channel) => sum + channel.models.length, 0),
)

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
    { key: 'accounts', label: '允许账号' },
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
function toggleModels(id: string) {
  expandedChannels.value = expandedChannels.value.includes(id)
    ? expandedChannels.value.filter(value => value !== id)
    : [...expandedChannels.value, id]
}

function keyChannels(key: GatewayKey): string[] {
  return parseGatewayKeyChannels(key.channels)
}

/** 表单里可勾选的通道：可用通道 + 当前 Key 已选但暂时不可用的通道（编辑时保留）。 */
const formChannelChoices = computed(() => {
  const choices = visibleChannels.value.map((channel) => ({
    channel: channel.channel,
    label: channelNames[channel.channel] ?? channel.title,
    available: true,
  }))
  for (const channel of form.channels) {
    if (!choices.some((choice) => choice.channel === channel)) {
      choices.push({
        channel,
        label: `${gatewayChannelLabel(channel)}（当前不可用）`,
        available: false,
      })
    }
  }
  return choices
})

/** 表单当前选中的渠道：勾了「全部通道」时等于全部可选通道。 */
const formSelectedChannels = computed(() =>
  form.allChannels ? formChannelChoices.value.map((choice) => choice.channel) : [...form.channels],
)

const invalidAccountIds = computed(() => {
  if (!keyFormOpen.value || modalAccountsLoading.value || modalAccountsError.value) return []
  return invalidSelectedAccountIds(form.account_ids, modalAccounts.value)
})

function mergeAccountDirectory(accounts: GatewayKeyAccount[]) {
  if (!accounts.length) return
  const next = { ...accountDirectory.value }
  for (const account of accounts) {
    if (account?.id) next[account.id] = account
  }
  accountDirectory.value = next
}

/** 列表里 Key 选的账号需要 label；按所有已知渠道一次拉回可选账号目录。 */
async function refreshAccountDirectory() {
  if (!keys.value.some((key) => keyAccountIds(key).length > 0)) return
  const channelSet = new Set<string>()
  for (const channel of channels.value) channelSet.add(channel.channel)
  for (const key of keys.value) for (const channel of keyChannels(key)) channelSet.add(channel)
  const list = [...channelSet].filter(Boolean)
  if (!list.length) return
  const seq = ++directorySeq
  try {
    const res = await getGatewayKeyAccounts(list)
    if (seq !== directorySeq) return
    mergeAccountDirectory(res.accounts)
    directoryReady.value = true
  } catch {
    // 账号目录只用于展示 label，失败不阻塞 Key 列表；未查到的 id 以「账号 id」兜底。
  }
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
    void refreshAccountDirectory()
  } catch (err) {
    error.value = describeError(err)
  } finally {
    loading.value = false
  }
}

async function reloadModalAccounts() {
  const list = formSelectedChannels.value.slice()
  const seq = ++modalAccountsSeq
  modalAccountsError.value = null
  if (!list.length) {
    modalAccounts.value = []
    modalAccountsLoading.value = false
    return
  }
  modalAccountsLoading.value = true
  modalAccounts.value = []
  try {
    const res = await getGatewayKeyAccounts(list)
    if (seq !== modalAccountsSeq) return
    modalAccounts.value = res.accounts
    mergeAccountDirectory(res.accounts)
  } catch (err) {
    if (seq !== modalAccountsSeq) return
    modalAccounts.value = []
    modalAccountsError.value = describeError(err)
  } finally {
    if (seq === modalAccountsSeq) modalAccountsLoading.value = false
  }
}

function resetForm() {
  form.name = ''
  form.channels = []
  form.allChannels = false
  form.account_ids = []
  form.rpm_limit = ''
  form.daily_limit = ''
  formError.value = null
  modalAccounts.value = []
  modalAccountsError.value = null
  modalAccountsLoading.value = false
}

function openCreate() {
  editingKey.value = null
  resetForm()
  keyFormOpen.value = true
}

function openEdit(key: GatewayKey) {
  editingKey.value = key
  const channels = keyChannels(key)
  form.name = key.name
  form.allChannels = channels.length === 0
  form.channels = [...channels]
  form.account_ids = keyAccountIds(key)
  form.rpm_limit = key.rpm_limit || ''
  form.daily_limit = key.daily_limit || ''
  formError.value = null
  modalAccounts.value = []
  modalAccountsError.value = null
  keyFormOpen.value = true
}

function closeKeyForm() {
  if (submitting.value) return
  keyFormOpen.value = false
}

function toggleChannel(channel: string) {
  if (form.allChannels) return
  const index = form.channels.indexOf(channel)
  if (index >= 0) form.channels.splice(index, 1)
  else form.channels.push(channel)
}

async function submitKeyForm() {
  if (submitting.value) return
  formError.value = null
  if (!form.name.trim()) {
    formError.value = '请给密钥起个名字'
    return
  }
  if (!form.allChannels && !form.channels.length) {
    formError.value = '请选择可用通道'
    return
  }
  if (modalAccountsLoading.value) {
    formError.value = '可选账号还在加载，请稍候再保存'
    return
  }
  if (invalidAccountIds.value.length > 0) {
    formError.value = `有 ${invalidAccountIds.value.length} 个已选账号已失效或不在所选渠道下，请先移除后再保存`
    return
  }
  submitting.value = true
  try {
    const payload = {
      name: form.name.trim(),
      channels: form.allChannels ? [] : [...form.channels],
      account_ids: dedupeIds(form.account_ids),
      rpm_limit: Number(form.rpm_limit) || 0,
      daily_limit: Number(form.daily_limit) || 0,
    }
    if (editingKey.value) {
      await updateGatewayKey(editingKey.value.id, payload)
      keyFormOpen.value = false
      ui.notify('success', '密钥已更新')
      await load()
    } else {
      const created = await createGatewayKey(payload)
      issuedKey.value = created.key
      keyFormOpen.value = false
      ui.notify('success', '密钥已生成，之后也能在列表里点「复制」取回')
      await load()
    }
  } catch (err) {
    formError.value = describeError(err)
  } finally {
    submitting.value = false
  }
}

/** 列表展示：解析 Key 选中的账号 label；空 = 全部账号。 */
function keyAccountInfo(key: GatewayKey) {
  return resolveKeyAccounts(keyAccountIds(key), accountDirectory.value)
}

function keyAccountLabel(entry: { id: string; label: string | null; missing?: boolean }): string {
  if (entry.label) return entry.label
  return directoryReady.value ? `已失效(${entry.id})` : `账号 ${entry.id}`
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
  directoryReady.value = false
  void load()
})

watch(
  () => ui.refreshTick,
  () => void load(),
)

watch(
  () => (keyFormOpen.value ? formSelectedChannels.value.join(',') : null),
  () => {
    if (!keyFormOpen.value) return
    void reloadModalAccounts()
  },
  { immediate: true },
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
          <strong class="gateway-metric__value tnum">{{ visibleChannels.length }}<span class="gateway-metric__unit"> / {{ channels.length }}</span></strong>
          <span class="gateway-metric__hint">可转发的可用通道</span>
        </div>
        <div class="gateway-metric">
          <span class="metric-symbol" aria-hidden="true"><AppIcon name="key" :size="18" /></span>
        <span class="gateway-metric__label">网关密钥</span>
          <strong class="gateway-metric__value tnum">{{ keys.length }}</strong>
          <span class="gateway-metric__hint">{{ enabledKeys.length }} 个启用 · {{ keys.length - enabledKeys.length }} 个停用</span>
        </div>
        <div class="gateway-metric">
          <span class="metric-symbol" aria-hidden="true"><AppIcon name="layers" :size="18" /></span>
        <span class="gateway-metric__label">可用模型</span>
          <strong class="gateway-metric__value tnum">{{ totalModels }}</strong>
          <span class="gateway-metric__hint">来自 {{ visibleChannels.length }} 个可用通道</span>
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

      <UiCard title="通道状态" description="仅展示可用通道。点击模型名复制；同名模型按密钥允许的通道顺序路由。">
        <EmptyState
          v-if="visibleChannels.length === 0"
          icon="server"
          title="暂无可用通道"
          text="还没有可转发的可用通道；添加账号并确认供应商支持 API 网关代理后，这里会自动出现。"
        />
        <div v-else class="lane-grid">
          <article
            v-for="channel in visibleChannels"
            :key="channel.channel"
            class="lane"
          >
            <div class="lane__head">
              <strong>{{ channelNames[channel.channel] ?? channel.title }}</strong>
              <UiBadge tone="success" dot>可用</UiBadge>
            </div>
            <div v-if="channelModelsState(channel) === 'ok'" class="lane__models">
              <span v-if="channelModelsSourceLabel(channel)" class="lane__source small muted">
                {{ channelModelsSourceLabel(channel) }}
              </span>
              <CopyButton v-for="model in channel.models.slice(0, expandedChannels.includes(channel.channel) ? undefined : 3)"
                :key="model" :text="channel.platform_id === 'trae_cn' ? channel.channel + '/' + model : model" :label="model" small />
              <button v-if="channel.models.length > 3" class="btn btn--sm btn--ghost" type="button"
                :aria-expanded="expandedChannels.includes(channel.channel)" @click="toggleModels(channel.channel)">
                {{ expandedChannels.includes(channel.channel) ? '收起' : `其余 ${channel.models.length - 3} 个` }}
              </button>
            </div>
            <p v-else class="lane__fallback small muted" :title="channel.models_error ?? undefined">
              {{ channelModelsFallback(channel) }}
            </p>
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
            <td>
              <template v-if="keyAccountInfo(key).all">
                <span class="small muted">全部账号</span>
              </template>
              <template v-else>
                <span
                  v-for="entry in keyAccountInfo(key).entries"
                  :key="entry.id"
                  class="tag mono account-chip"
                  :class="{ 'account-chip--missing': entry.missing }"
                  :title="entry.missing ? `账号 ${entry.id} 已失效或不可见` : `${entry.label}（${entry.id}）`"
                >
                  {{ keyAccountLabel(entry) }}
                </span>
              </template>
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
                  @click="openEdit(key)"
                >
                  <AppIcon name="edit" :size="14" />
                  编辑密钥
                </button>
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

    <!-- 新建 / 编辑密钥 -->
    <AppModal
      :open="keyFormOpen"
      :title="editingKey ? '编辑网关密钥' : '新建网关密钥'"
      width="580px"
      @close="closeKeyForm"
    >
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
          <label v-for="choice in formChannelChoices" :key="choice.channel" class="channel-pick">
            <input
              type="checkbox"
              :checked="form.channels.includes(choice.channel)"
              :disabled="form.allChannels"
              @change="toggleChannel(choice.channel)"
            />
            <span>
              <span>{{ choice.label }}</span>
            </span>
          </label>
        </div>
        <span class="field-hint">请选择至少一个通道。</span>
      </div>

      <KeyAccountPicker
        v-model:selected-ids="form.account_ids"
        :accounts="modalAccounts"
        :channels="formSelectedChannels"
        :loading="modalAccountsLoading"
        :error="modalAccountsError"
        @retry="reloadModalAccounts"
      />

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

      <div v-if="formError" class="alert alert--danger" role="alert">
        <AppIcon name="alert-circle" :size="16" />
        <div class="alert__body">{{ formError }}</div>
      </div>

      <template #footer>
        <button class="btn" type="button" :disabled="submitting" @click="closeKeyForm">取消</button>
        <button class="btn btn--primary" type="button" :disabled="submitting" @click="submitKeyForm">
          <AppIcon :name="submitting ? 'spinner' : 'key'" :size="15" :class="{ spin: submitting }" />
          <template v-if="submitting">{{ editingKey ? '保存中…' : '生成中…' }}</template>
          <template v-else>{{ editingKey ? '保存修改' : '生成密钥' }}</template>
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

.lane__fallback {
  margin: 0;
  line-height: 1.5;
}

.lane__source {
  display: inline-flex;
  align-items: center;
  height: 24px;
  padding: 0 6px;
  border: 1px dashed var(--border);
  border-radius: 999px;
  font-size: 11px;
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

.account-chip {
  margin: 2px 4px 2px 0;
}

.account-chip--missing {
  opacity: 0.65;
  border-style: dashed;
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
