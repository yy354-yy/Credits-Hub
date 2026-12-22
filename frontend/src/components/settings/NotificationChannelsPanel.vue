<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import AppModal from '@/components/AppModal.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import {
  createNotificationChannel,
  deleteNotificationChannel,
  getNotificationChannels,
  testNotificationChannel,
  updateNotificationChannel,
} from '@/api/endpoints'
import { ApiError } from '@/api/client'
import type {
  NotificationChannel,
  NotificationChannelPayload,
  NotificationChannelType,
} from '@/api/types'
import { describeError } from '@/utils/status'
import { formatDateTime } from '@/utils/format'
import { useUiStore } from '@/stores/ui'

const ui = useUiStore()

type ChannelConfig = NotificationChannel['config']

interface ChannelTypeMeta {
  label: string
  icon: string
  hint: string
  urlPlaceholder?: string
  emptyHint: string
}

const TYPE_OPTIONS: { value: NotificationChannelType; label: string }[] = [
  { value: 'feishu', label: '飞书机器人' },
  { value: 'wechat', label: '企业微信群机器人' },
  { value: 'email', label: '邮件（SMTP）' },
  { value: 'webhook', label: '通用 Webhook' },
]

const TYPE_META: Record<NotificationChannelType, ChannelTypeMeta> = {
  feishu: {
    label: '飞书',
    icon: 'bell',
    hint: '在飞书群中添加「自定义机器人」，复制 Webhook 地址。',
    urlPlaceholder: 'https://open.feishu.cn/open-apis/bot/v2/hook/…',
    emptyHint: '尚未配置飞书机器人地址',
  },
  wechat: {
    label: '企业微信',
    icon: 'bell',
    hint: '在企业微信群中添加「群机器人」，复制 Webhook 地址。',
    urlPlaceholder: 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=…',
    emptyHint: '尚未配置企业微信机器人地址',
  },
  email: {
    label: '邮件',
    icon: 'bell',
    hint: '通过 SMTP 服务器发送邮件通知；密码仅保存在服务端且不回显。',
    emptyHint: '尚未配置 SMTP 邮箱',
  },
  webhook: {
    label: 'Webhook',
    icon: 'server',
    hint: '向任意 https Webhook 地址 POST 通知 JSON；正文不含账号或令牌数据。',
    urlPlaceholder: 'https://example.com/hooks/credits-hub',
    emptyHint: '尚未配置 Webhook 地址',
  },
}

const EVENT_LABELS: Record<string, string> = {
  'announcement.published': '公告发布',
  'checkin.failed': '签到失败',
  'balance.low': '余额不足',
  'auth.expired': '授权过期',
  test: '测试通知',
}

function eventLabel(event: string): string {
  return EVENT_LABELS[event] ?? event
}

function typeMeta(type: string): ChannelTypeMeta {
  return TYPE_META[type as NotificationChannelType] ?? {
    label: type,
    icon: 'bell',
    hint: '',
    emptyHint: '尚未配置',
  }
}

function isMasked(value: unknown): boolean {
  return value === '***' || value === null || value === undefined
}

const loading = ref(false)
const error = ref<string | null>(null)
const channels = ref<NotificationChannel[]>([])
const availableEvents = ref<string[]>([])
const busyId = ref<string | null>(null)
const testingId = ref<string | null>(null)

const modalOpen = ref(false)
const editing = ref<NotificationChannel | null>(null)
const saving = ref(false)
const formError = ref<string | null>(null)
const fieldErrors = reactive<Record<string, string>>({})

const deleteTarget = ref<NotificationChannel | null>(null)
const deleting = ref(false)

const hasStoredSecret = ref(false)

const form = reactive({
  channel: 'feishu' as NotificationChannelType,
  name: '',
  enabled: true,
  events: [] as string[],
  webhook_url: '',
  smtp_host: '',
  smtp_port: 465 as number | '',
  smtp_username: '',
  smtp_password: '',
  from_addr: '',
  to_addrs: '',
  use_tls: true,
})

const dialogEvents = computed(() => {
  const list = [...availableEvents.value]
  for (const event of form.events) {
    if (!list.includes(event)) list.push(event)
  }
  return list
})

function hasStoredFlag(config: ChannelConfig | undefined, flag: string, value: unknown): boolean {
  const raw = config?.[flag]
  if (typeof raw === 'boolean') return raw
  return isMasked(value)
}

const isPasswordMasked = computed(() =>
  hasStoredFlag(editing.value?.config, 'has_smtp_password', editing.value?.config?.smtp_password),
)

const webhookPlaceholder = computed(() => {
  const meta = typeMeta(form.channel)
  if (editing.value && hasStoredSecret.value) return '留空表示沿用已保存地址'
  return meta.urlPlaceholder ?? 'https://…'
})

const channelCount = computed(() => channels.value.length)
const enabledCount = computed(() => channels.value.filter((item) => item.enabled).length)

function summary(item: NotificationChannel): string {
  const config = item.config ?? {}
  if (item.channel === 'email') {
    const from = typeof config.from_addr === 'string' && !isMasked(config.from_addr) ? config.from_addr : '邮箱'
    const to = Array.isArray(config.to_addrs)
      ? config.to_addrs.join('、')
      : typeof config.to_addrs === 'string'
        ? config.to_addrs
        : ''
    if (!to) return TYPE_META.email.emptyHint
    return `${from} → ${to}`
  }
  const url = config.webhook_url
  if (isMasked(url) || !url) {
    return `${typeMeta(item.channel).emptyHint}${url === '***' ? '（已脱敏保存）' : ''}`
  }
  return String(url)
}

function clearErrors() {
  formError.value = null
  for (const key of Object.keys(fieldErrors)) delete fieldErrors[key]
}

async function load() {
  loading.value = true
  error.value = null
  try {
    const data = await getNotificationChannels()
    channels.value = data.items
    availableEvents.value = data.events ?? []
  } catch (err) {
    error.value = describeError(err)
  } finally {
    loading.value = false
  }
}

function defaultName(type: NotificationChannelType): string {
  return `${typeMeta(type).label}通知`
}

function resetForm() {
  form.channel = 'feishu'
  form.name = defaultName('feishu')
  form.enabled = true
  form.events = [...(availableEvents.value.length ? availableEvents.value : Object.keys(EVENT_LABELS))]
  form.webhook_url = ''
  form.smtp_host = ''
  form.smtp_port = 465
  form.smtp_username = ''
  form.smtp_password = ''
  form.from_addr = ''
  form.to_addrs = ''
  form.use_tls = true
  hasStoredSecret.value = false
}

function openCreate() {
  editing.value = null
  resetForm()
  clearErrors()
  modalOpen.value = true
}

function openEdit(item: NotificationChannel) {
  editing.value = item
  const config = item.config ?? {}
  form.channel = item.channel
  form.name = item.name
  form.enabled = item.enabled
  form.events = [...(item.events ?? [])]
  form.webhook_url = typeof config.webhook_url === 'string' && !isMasked(config.webhook_url)
    ? config.webhook_url
    : ''
  form.smtp_host = typeof config.smtp_host === 'string' ? config.smtp_host : ''
  form.smtp_port = typeof config.smtp_port === 'number' ? config.smtp_port : 465
  form.smtp_username = typeof config.smtp_username === 'string' ? config.smtp_username : ''
  form.smtp_password = ''
  form.from_addr = typeof config.from_addr === 'string' ? config.from_addr : ''
  form.to_addrs = Array.isArray(config.to_addrs)
    ? config.to_addrs.join(', ')
    : typeof config.to_addrs === 'string'
      ? config.to_addrs
      : ''
  form.use_tls = config.use_tls !== false
  hasStoredSecret.value = item.channel === 'email'
    ? hasStoredFlag(config, 'has_smtp_password', config.smtp_password)
    : hasStoredFlag(config, 'has_webhook_url', config.webhook_url)
  clearErrors()
  modalOpen.value = true
}

function changeType(type: NotificationChannelType) {
  const previousDefault = defaultName(form.channel)
  form.channel = type
  if (!editing.value && (!form.name.trim() || form.name === previousDefault)) {
    form.name = defaultName(type)
  }
  clearErrors()
}

function toggleEvent(event: string, checked: boolean) {
  const set = new Set(form.events)
  if (checked) set.add(event)
  else set.delete(event)
  form.events = dialogEvents.value.filter((item) => set.has(item))
}

function parseRecipients(value: string): string[] {
  return value
    .split(/[,，;；\s]+/)
    .map((item) => item.trim())
    .filter(Boolean)
}

function validateForm(): boolean {
  clearErrors()
  if (!form.name.trim()) fieldErrors.name = '请输入渠道名称'
  else if (form.name.trim().length > 64) fieldErrors.name = '名称最多 64 个字'
  if (form.events.length === 0) fieldErrors.events = '至少订阅一个事件'

  if (form.channel === 'email') {
    if (!form.smtp_host.trim()) fieldErrors.smtp_host = '请输入 SMTP 服务器地址'
    const port = Number(form.smtp_port)
    if (!Number.isInteger(port) || port < 1 || port > 65535) {
      fieldErrors.smtp_port = '端口需为 1–65535 的整数'
    }
    if (!form.from_addr.trim()) fieldErrors.from_addr = '请输入发件人地址'
    if (!editing.value && !form.smtp_password.trim()) {
      fieldErrors.smtp_password = '请输入 SMTP 密码或授权码'
    }
    if (parseRecipients(form.to_addrs).length === 0) fieldErrors.to_addrs = '至少填写一个收件人'
  } else {
    const url = form.webhook_url.trim()
    const keepStored = Boolean(editing.value && hasStoredSecret.value)
    if (!url && !keepStored) fieldErrors.webhook_url = '请输入 Webhook 地址'
    else if (url && !/^https:\/\/\S+$/i.test(url)) {
      fieldErrors.webhook_url = 'Webhook 地址必须为 https:// 开头'
    }
  }
  return Object.keys(fieldErrors).length === 0
}

function buildConfig(): ChannelConfig {
  if (form.channel === 'email') {
    const config: ChannelConfig = {
      smtp_host: form.smtp_host.trim(),
      smtp_port: Number(form.smtp_port),
      smtp_username: form.smtp_username.trim(),
      from_addr: form.from_addr.trim(),
      to_addrs: parseRecipients(form.to_addrs),
      use_tls: form.use_tls,
    }
    if (form.smtp_password.trim()) config.smtp_password = form.smtp_password.trim()
    return config
  }
  const config: ChannelConfig = {}
  if (form.webhook_url.trim()) config.webhook_url = form.webhook_url.trim()
  // 编辑时留空表示沿用旧地址；更新接口对缺失的 config 字段做合并。
  return config
}

async function save() {
  if (!validateForm() || saving.value) return
  saving.value = true
  const payload: NotificationChannelPayload = {
    channel: form.channel,
    name: form.name.trim(),
    enabled: form.enabled,
    events: form.events,
    config: buildConfig(),
  }
  try {
    if (editing.value) {
      await updateNotificationChannel(editing.value.id, payload)
      ui.notify('success', '通知渠道已更新')
    } else {
      await createNotificationChannel(payload)
      ui.notify('success', '通知渠道已创建')
    }
    modalOpen.value = false
    await load()
  } catch (err) {
    const message = describeError(err)
    formError.value = message
    if (err instanceof ApiError) {
      if (message.toLowerCase().includes('webhook')) fieldErrors.webhook_url = message
      if (message.toLowerCase().includes('smtp')) fieldErrors.smtp_host = message
      if (message.toLowerCase().includes('email') || message.includes('邮箱')) fieldErrors.to_addrs = message
    }
  } finally {
    saving.value = false
  }
}

async function toggleEnabled(item: NotificationChannel) {
  if (busyId.value || testingId.value) return
  busyId.value = String(item.id)
  try {
    await updateNotificationChannel(item.id, { enabled: !item.enabled })
    item.enabled = !item.enabled
    ui.notify('success', item.enabled ? `已启用「${item.name}」` : `已停用「${item.name}」`)
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    busyId.value = null
  }
}

async function sendTest(item: NotificationChannel) {
  if (testingId.value || busyId.value) return
  testingId.value = String(item.id)
  try {
    const result = await testNotificationChannel(item.id)
    ui.notify('success', `测试通知已排队（outbox ${result.outbox_id}）`)
  } catch (err) {
    if (err instanceof ApiError && err.code === 'NOT_CONFIGURED') {
      ui.notify('error', '该渠道尚未配置完成，请先补全配置')
    } else {
      ui.notify('error', describeError(err))
    }
  } finally {
    testingId.value = null
  }
}

async function confirmDelete() {
  const target = deleteTarget.value
  if (!target || deleting.value) return
  deleting.value = true
  try {
    await deleteNotificationChannel(target.id)
    deleteTarget.value = null
    ui.notify('success', `已删除渠道「${target.name}」`)
    await load()
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    deleting.value = false
  }
}

onMounted(() => void load())
</script>

<template>
  <div class="notification-panel">
    <div class="notification-panel__head">
      <div>
        <h3 class="notification-panel__title">通知渠道</h3>
        <p class="notification-panel__desc">
          支持飞书、企业微信、邮件与通用 Webhook；通知正文固定，不含账号或令牌等敏感数据。
        </p>
      </div>
      <button class="btn btn--primary btn--sm" type="button" @click="openCreate">
        <AppIcon name="plus" :size="14" />
        新建渠道
      </button>
    </div>

    <div class="notification-panel__summary small muted">
      共 {{ channelCount }} 个渠道，{{ enabledCount }} 个已启用
      <button class="btn btn--sm btn--ghost" type="button" :disabled="loading" @click="load">
        <AppIcon :name="loading ? 'spinner' : 'refresh'" :size="13" :class="{ spin: loading }" />
        刷新
      </button>
    </div>

    <div v-if="error" class="alert alert--warning" role="alert">
      <AppIcon name="alert-triangle" :size="16" />
      <div class="alert__body">{{ error }}</div>
    </div>

    <div v-else-if="loading && channels.length === 0" class="notification-panel__loading small muted">
      加载通知渠道…
    </div>

    <EmptyState
      v-else-if="channels.length === 0"
      icon="bell"
      title="还没有通知渠道"
      text="新建飞书、企业微信、邮件或 Webhook 渠道，签到失败、余额不足等事件会按订阅推送。"
    />

    <ul v-else class="channel-list">
      <li v-for="item in channels" :key="item.id" class="channel-card" :class="{ 'is-disabled': !item.enabled }">
        <div class="channel-card__main">
          <div class="channel-card__head">
            <span class="channel-card__icon" aria-hidden="true">
              <AppIcon :name="typeMeta(item.channel).icon" :size="15" />
            </span>
            <strong class="channel-card__name">{{ item.name }}</strong>
            <span class="badge badge--muted">{{ typeMeta(item.channel).label }}</span>
            <span class="badge" :class="item.enabled ? 'badge--success' : 'badge--muted'" dot>
              {{ item.enabled ? '已启用' : '已停用' }}
            </span>
          </div>
          <p class="channel-card__target small muted" :title="summary(item)">{{ summary(item) }}</p>
          <div class="channel-card__events" aria-label="订阅事件">
            <span v-for="event in item.events" :key="event" class="cap">
              {{ eventLabel(event) }}
            </span>
            <span v-if="item.events.length === 0" class="small muted">未订阅事件</span>
          </div>
          <p v-if="item.updated_at" class="channel-card__meta small muted">
            最近更新 {{ typeof item.updated_at === 'number' ? formatDateTime(new Date(item.updated_at * 1000).toISOString()) : formatDateTime(String(item.updated_at)) }}
          </p>
        </div>
        <div class="channel-card__side">
          <UiSwitch
            :model-value="item.enabled"
            :disabled="busyId === String(item.id) || testingId === String(item.id)"
            :label="item.enabled ? '启用' : '停用'"
            :aria-label="`${item.enabled ? '停用' : '启用'}渠道 ${item.name}`"
            @update:model-value="toggleEnabled(item)"
          />
          <div class="channel-card__actions">
            <button
              class="btn btn--sm"
              type="button"
              :disabled="testingId === String(item.id) || busyId === String(item.id)"
              @click="sendTest(item)"
            >
              <AppIcon :name="testingId === String(item.id) ? 'spinner' : 'bell'" :size="13" :class="{ spin: testingId === String(item.id) }" />
              {{ testingId === String(item.id) ? '发送中…' : '测试发送' }}
            </button>
            <button class="btn btn--sm" type="button" @click="openEdit(item)">
              <AppIcon name="edit" :size="13" />
              编辑
            </button>
            <button class="btn btn--sm btn--danger" type="button" @click="deleteTarget = item">
              <AppIcon name="trash" :size="13" />
              删除
            </button>
          </div>
        </div>
      </li>
    </ul>

    <AppModal
      :open="modalOpen"
      :title="editing ? '编辑通知渠道' : '新建通知渠道'"
      width="600px"
      :closable="!saving"
      :close-on-escape="!saving"
      @close="modalOpen = false"
    >
      <form id="notification-channel-form" class="channel-form" novalidate @submit.prevent="save">
        <div class="channel-form__row">
          <div class="field">
            <label class="field-label" for="channel-type">渠道类型</label>
            <select
              id="channel-type"
              class="select"
              :value="form.channel"
              :disabled="saving || Boolean(editing)"
              @change="changeType(($event.target as HTMLSelectElement).value as NotificationChannelType)"
            >
              <option v-for="option in TYPE_OPTIONS" :key="option.value" :value="option.value">
                {{ option.label }}
              </option>
            </select>
            <span class="field-hint">{{ typeMeta(form.channel).hint }}</span>
          </div>
          <div class="field">
            <label class="field-label" for="channel-name">渠道名称</label>
            <input
              id="channel-name"
              v-model="form.name"
              class="input"
              type="text"
              maxlength="64"
              placeholder="例如：飞书运维群"
              :disabled="saving"
              :aria-invalid="Boolean(fieldErrors.name)"
            />
            <span v-if="fieldErrors.name" class="field-error">
              <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.name }}
            </span>
          </div>
        </div>

        <div v-if="form.channel !== 'email'" class="field">
          <label class="field-label" for="channel-webhook">Webhook 地址（仅 https）</label>
          <input
            id="channel-webhook"
            v-model="form.webhook_url"
            class="input"
            type="url"
            inputmode="url"
            autocomplete="off"
            spellcheck="false"
            :placeholder="webhookPlaceholder"
            :disabled="saving"
            :aria-invalid="Boolean(fieldErrors.webhook_url)"
          />
          <span v-if="fieldErrors.webhook_url" class="field-error">
            <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.webhook_url }}
          </span>
          <span v-else class="field-hint">
            {{ editing && hasStoredSecret ? '已保存的地址仅脱敏显示；留空表示沿用旧地址。' : '地址仅保存在服务端，界面只做脱敏展示。' }}
          </span>
        </div>

        <template v-else>
          <div class="channel-form__row">
            <div class="field">
              <label class="field-label" for="channel-smtp-host">SMTP 服务器</label>
              <input
                id="channel-smtp-host"
                v-model="form.smtp_host"
                class="input"
                type="text"
                autocomplete="off"
                spellcheck="false"
                placeholder="smtp.example.com"
                :disabled="saving"
                :aria-invalid="Boolean(fieldErrors.smtp_host)"
              />
              <span v-if="fieldErrors.smtp_host" class="field-error">
                <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.smtp_host }}
              </span>
            </div>
            <div class="field">
              <label class="field-label" for="channel-smtp-port">端口</label>
              <input
                id="channel-smtp-port"
                v-model.number="form.smtp_port"
                class="input"
                type="number"
                min="1"
                max="65535"
                step="1"
                :disabled="saving"
                :aria-invalid="Boolean(fieldErrors.smtp_port)"
              />
              <span v-if="fieldErrors.smtp_port" class="field-error">
                <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.smtp_port }}
              </span>
            </div>
          </div>

          <div class="channel-form__row">
            <div class="field">
              <label class="field-label" for="channel-smtp-username">SMTP 用户名</label>
              <input
                id="channel-smtp-username"
                v-model="form.smtp_username"
                class="input"
                type="text"
                autocomplete="off"
                spellcheck="false"
                placeholder="通常是完整邮箱地址"
                :disabled="saving"
              />
            </div>
            <div class="field">
              <label class="field-label" for="channel-smtp-password">SMTP 密码 / 授权码</label>
              <input
                id="channel-smtp-password"
                v-model="form.smtp_password"
                class="input"
                type="password"
                autocomplete="new-password"
                :placeholder="editing && isPasswordMasked ? '已保存（留空沿用）' : '输入密码或授权码'"
                :disabled="saving"
                :aria-invalid="Boolean(fieldErrors.smtp_password)"
              />
              <span v-if="fieldErrors.smtp_password" class="field-error">
                <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.smtp_password }}
              </span>
              <span v-else class="field-hint">密码不会回显；编辑时留空表示沿用已保存密码。</span>
            </div>
          </div>

          <div class="channel-form__row">
            <div class="field">
              <label class="field-label" for="channel-from">发件人地址</label>
              <input
                id="channel-from"
                v-model="form.from_addr"
                class="input"
                type="email"
                autocomplete="off"
                spellcheck="false"
                placeholder="credits-hub@example.com"
                :disabled="saving"
                :aria-invalid="Boolean(fieldErrors.from_addr)"
              />
              <span v-if="fieldErrors.from_addr" class="field-error">
                <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.from_addr }}
              </span>
            </div>
            <div class="field">
              <label class="field-label" for="channel-to">收件人</label>
              <input
                id="channel-to"
                v-model="form.to_addrs"
                class="input"
                type="text"
                autocomplete="off"
                spellcheck="false"
                placeholder="多个地址用逗号分隔"
                :disabled="saving"
                :aria-invalid="Boolean(fieldErrors.to_addrs)"
              />
              <span v-if="fieldErrors.to_addrs" class="field-error">
                <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.to_addrs }}
              </span>
            </div>
          </div>

          <div class="channel-form__switch">
            <div>
              <span class="field-label">使用 TLS 加密连接</span>
              <p class="field-hint">常见 SMTP 465 端口请开启；按邮箱服务商要求选择。</p>
            </div>
            <UiSwitch v-model="form.use_tls" :disabled="saving" :label="form.use_tls ? 'TLS' : '明文'" />
          </div>
        </template>

        <div class="field">
          <span class="field-label">订阅事件</span>
          <div class="event-grid" role="group" aria-label="订阅事件">
            <label v-for="event in dialogEvents" :key="event" class="event-check">
              <input
                type="checkbox"
                :checked="form.events.includes(event)"
                :disabled="saving"
                @change="toggleEvent(event, ($event.target as HTMLInputElement).checked)"
              />
              <span>{{ eventLabel(event) }}</span>
            </label>
          </div>
          <span v-if="fieldErrors.events" class="field-error">
            <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.events }}
          </span>
          <span v-else class="field-hint">只有勾选的事件会推送到该渠道；测试发送不受订阅事件限制。</span>
        </div>

        <div class="channel-form__switch">
          <div>
            <span class="field-label">启用渠道</span>
            <p class="field-hint">停用后保留配置，但不会接收任何通知。</p>
          </div>
          <UiSwitch v-model="form.enabled" :disabled="saving" :label="form.enabled ? '已启用' : '已停用'" />
        </div>

        <p v-if="formError" class="alert alert--danger" role="alert">{{ formError }}</p>
      </form>
      <template #footer>
        <button class="btn" type="button" :disabled="saving" @click="modalOpen = false">取消</button>
        <button class="btn btn--primary" type="submit" form="notification-channel-form" :disabled="saving">
          {{ saving ? '保存中…' : editing ? '保存修改' : '创建渠道' }}
        </button>
      </template>
    </AppModal>

    <ConfirmDialog
      :open="Boolean(deleteTarget)"
      title="删除通知渠道"
      :message="deleteTarget ? `将永久删除通知渠道「${deleteTarget.name}」，之后不再向该渠道推送通知。` : ''"
      confirm-label="删除"
      danger
      :loading="deleting"
      @close="deleteTarget = null"
      @confirm="confirmDelete"
    />
  </div>
</template>

<style scoped>
.notification-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.notification-panel__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.notification-panel__title {
  margin: 0;
  color: var(--text);
  font-size: 14px;
  font-weight: 650;
  line-height: 22px;
}

.notification-panel__desc {
  margin: 4px 0 0;
  max-width: 70ch;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 20px;
}

.notification-panel__summary {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.notification-panel__loading {
  padding: 18px 0;
}

.channel-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.channel-card {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}

.channel-card.is-disabled {
  opacity: 0.72;
}

.channel-card__main {
  min-width: 0;
  flex: 1 1 auto;
}

.channel-card__head {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.channel-card__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 7px;
  background: var(--accent-soft);
  color: var(--accent);
  flex: none;
}

.channel-card__name {
  color: var(--text);
  font-size: 13.5px;
  font-weight: 650;
  line-height: 20px;
  overflow-wrap: anywhere;
}

.channel-card__target {
  margin: 6px 0 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}

.channel-card__events {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 8px;
}

.channel-card__events .cap {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 7px;
  border: 1px solid var(--border);
  border-radius: 999px;
  color: var(--text-secondary);
  font-size: 11.5px;
}

.channel-card__meta {
  margin: 6px 0 0;
}

.channel-card__side {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 8px;
  flex: none;
}

.channel-card__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 6px;
}

.channel-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.channel-form__row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.channel-form__switch {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
}

.channel-form__switch .field-hint {
  margin: 2px 0 0;
}

.event-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 14px;
  margin-top: 4px;
}

.event-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--text-secondary);
  font-size: 13px;
  cursor: pointer;
}

.event-check input {
  width: 14px;
  height: 14px;
  accent-color: var(--action);
}

@media (max-width: 767px) {
  .channel-card {
    flex-direction: column;
  }

  .channel-card__side {
    align-items: flex-start;
    width: 100%;
  }

  .channel-card__actions {
    justify-content: flex-start;
  }

  .channel-form__row {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
