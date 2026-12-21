<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import ErrorState from '@/components/ErrorState.vue'
import SkeletonBlock from '@/components/SkeletonBlock.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import UiCard from '@/components/ui/UiCard.vue'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import { useSettingsStore } from '@/stores/settings'
import { usePlatformsStore } from '@/stores/platforms'
import { useSessionStore } from '@/stores/session'
import { useUiStore, type ThemeMode, type Density } from '@/stores/ui'
import { getReady } from '@/api/endpoints'
import { changePassword } from '@/api/endpoints'
import { ApiError } from '@/api/client'
import { describeError } from '@/utils/status'
import { formatDateTime } from '@/utils/format'
import { startPoller, type Poller } from '@/utils/polling'
import type { HealthReady, NotificationMode } from '@/api/types'

const settings = useSettingsStore()
const platforms = usePlatformsStore()
const session = useSessionStore()
const ui = useUiStore()
const router = useRouter()

const appVersion = '2.0 · M12-A'

type SectionKey =
  | 'appearance'
  | 'runtime'
  | 'notifications'
  | 'platforms'
  | 'security'
  | 'team'
  | 'about'
  | 'danger'

const section = ref<SectionKey>('appearance')

const sections = computed<{ key: SectionKey; label: string; hint: string; icon: string; adminOnly?: boolean }[]>(() => [
  { key: 'appearance', label: '外观', hint: '主题与密度', icon: 'sun' },
  { key: 'runtime', label: '运行', hint: '时区、暂停、保留', icon: 'clock', adminOnly: true },
  { key: 'notifications', label: '通知', hint: 'Webhook / 邮件', icon: 'bell', adminOnly: true },
  { key: 'platforms', label: '平台与连接', hint: '真实写入许可', icon: 'layers', adminOnly: true },
  { key: 'security', label: '账号安全', hint: '密码与会话', icon: 'lock' },
  { key: 'team', label: '团队', hint: '用户与角色', icon: 'user', adminOnly: true },
  { key: 'about', label: '关于', hint: '版本与数据源', icon: 'info' },
  { key: 'danger', label: '危险操作', hint: '重置与退出', icon: 'alert-triangle' },
])

const visibleSections = computed(() => sections.value.filter((item) => !item.adminOnly || session.isAdmin))

const form = reactive({
  timezone: 'Asia/Shanghai',
  paused: false,
  retention_days: 180,
  mode: 'none' as NotificationMode,
  webhookUrl: '',
})

const formError = ref<string | null>(null)
const fieldErrors = reactive<Record<string, string>>({})
const saving = ref(false)

const noticeError = ref<string | null>(null)
const noticeMessage = ref<string | null>(null)
const testing = ref(false)

const health = ref<HealthReady | null>(null)
const healthError = ref<string | null>(null)
const healthLoading = ref(false)

const resetOpen = ref(false)
const logoutOpen = ref(false)
const logoutLoading = ref(false)

/** 账号安全：改自己的密码（走 Hub 会话，不需要管理员） */
const pwForm = reactive({ old: '', next: '', confirm: '' })
const pwError = ref<string | null>(null)
const pwSaving = ref(false)

const THEME_CHOICES: { value: ThemeMode; label: string; hint: string; icon: string }[] = [
  { value: 'light', label: '浅色', hint: '冷灰 canvas + 近白卡片', icon: 'sun' },
  { value: 'dark', label: '深色', hint: '卡片比背景亮一档', icon: 'moon' },
  { value: 'system', label: '跟随系统', hint: '随系统明暗自动切换', icon: 'sliders' },
]

const DENSITY_CHOICES: { value: Density; label: string; hint: string }[] = [
  { value: 'comfortable', label: '舒适', hint: '默认间距，适合日常浏览' },
  { value: 'compact', label: '紧凑', hint: '收紧块间距，适合大屏密集查看' },
]

async function submitPassword() {
  if (pwSaving.value) return
  pwError.value = null
  if (pwForm.next.length < 8) {
    pwError.value = '新密码至少 8 个字符'
    return
  }
  if (pwForm.next !== pwForm.confirm) {
    pwError.value = '两次输入的新密码不一致'
    return
  }
  pwSaving.value = true
  try {
    await changePassword(pwForm.old, pwForm.next)
    pwForm.old = ''
    pwForm.next = ''
    pwForm.confirm = ''
    ui.notify('success', '密码已更新')
  } catch (err) {
    pwError.value = describeError(err)
  } finally {
    pwSaving.value = false
  }
}

let poller: Poller | null = null

const TIMEZONES = [
  'Asia/Shanghai',
  'Asia/Tokyo',
  'Asia/Singapore',
  'Asia/Kolkata',
  'UTC',
  'Europe/Berlin',
  'Europe/London',
  'America/New_York',
  'America/Los_Angeles',
]

function hasEdits(data: typeof settings.data) {
  if (!data) return false
  if (form.timezone.trim() !== data.timezone) return true
  if (form.paused !== data.paused) return true
  if (Number(form.retention_days) !== data.retention_days) return true
  if (form.mode !== data.notification.mode) return true
  if (form.mode === 'webhook' && form.webhookUrl.trim() !== (data.notification.webhook_url ?? '')) return true
  return false
}

const dirty = computed(() => hasEdits(settings.data))
const notificationConfigured = computed(() => settings.data?.notification.configured ?? false)
const allowlist = computed(() => settings.data?.notification.webhook_host_allowlist ?? [])

const healthLabel = computed(() => {
  if (healthError.value) return healthError.value
  if (!health.value) return '检测中…'
  return health.value.status === 'ready' ? '就绪' : '降级'
})

const healthTone = computed<'success' | 'warning' | 'danger' | 'neutral'>(() => {
  if (healthError.value) return 'danger'
  if (!health.value) return 'neutral'
  return health.value.status === 'ready' ? 'success' : 'warning'
})

function syncForm() {
  const data = settings.data
  if (!data) return
  form.timezone = data.timezone
  form.paused = data.paused
  form.retention_days = data.retention_days
  form.mode = data.notification.mode
  form.webhookUrl = data.notification.webhook_url ?? ''
}

function clearErrors() {
  formError.value = null
  delete fieldErrors.timezone
  delete fieldErrors.retention_days
  delete fieldErrors.webhook_url
  delete fieldErrors.notification
}

function validate(): boolean {
  clearErrors()
  if (!form.timezone.trim()) fieldErrors.timezone = '时区不能为空'
  const retention = Number(form.retention_days)
  if (!Number.isInteger(retention) || retention < 30 || retention > 3650) {
    fieldErrors.retention_days = '保留天数需为 30–3650 的整数'
  }
  if (form.mode === 'webhook' && !form.webhookUrl.trim()) {
    fieldErrors.webhook_url = 'Webhook 地址不能为空'
  }
  return Object.keys(fieldErrors).length === 0
}

async function save() {
  if (!validate() || saving.value) return
  saving.value = true
  try {
    await settings.save({
      timezone: form.timezone.trim(),
      paused: form.paused,
      retention_days: Number(form.retention_days),
      notification:
        form.mode === 'webhook'
          ? { mode: form.mode, webhook_url: form.webhookUrl.trim() }
          : { mode: form.mode },
    })
    syncForm()
    ui.notify('success', '设置已保存')
  } catch (err) {
    const message = describeError(err)
    formError.value = message
    if (message.includes('timezone')) fieldErrors.timezone = message
    if (message.includes('retention')) fieldErrors.retention_days = message
    if (message.includes('Webhook') || message.includes('webhook')) fieldErrors.webhook_url = message
  } finally {
    saving.value = false
  }
}

async function sendTest() {
  if (testing.value) return
  noticeError.value = null
  noticeMessage.value = null
  testing.value = true
  try {
    const result = await settings.test()
    noticeMessage.value = `测试通知已排队（outbox ${result.outbox_id}），正文不含用户数据`
    ui.notify('success', '测试通知已排队')
  } catch (err) {
    if (err instanceof ApiError && err.code === 'NOT_CONFIGURED') {
      noticeError.value = '通知未配置：请先保存有效的通知配置；Webhook 域名还需服务端允许'
    } else {
      noticeError.value = describeError(err)
    }
    ui.notify('error', noticeError.value)
  } finally {
    testing.value = false
  }
}

async function loadHealth() {
  if (healthLoading.value) return
  healthLoading.value = true
  try {
    health.value = await getReady()
    healthError.value = null
  } catch (err) {
    health.value = null
    if (err instanceof ApiError && err.status === 503) {
      healthError.value = '服务降级：迁移失败或队列心跳超过 180 秒'
    } else {
      healthError.value = describeError(err)
    }
  } finally {
    healthLoading.value = false
  }
}

async function logout() {
  logoutLoading.value = true
  try {
    await session.logout()
    ui.notify('info', '已退出登录')
    await router.push({ name: 'login' })
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    logoutLoading.value = false
    logoutOpen.value = false
  }
}

function resetLocalPreferences() {
  try {
    localStorage.removeItem('hub.theme')
    localStorage.removeItem('hub.theme-mode')
    localStorage.removeItem('hub.density')
    localStorage.removeItem('hub.sidebar-collapsed')
  } catch {
    /* 隐私模式忽略 */
  }
  ui.setThemeMode('system')
  ui.sidebarCollapsed = false
  ui.setDensity('comfortable')
  resetOpen.value = false
  ui.notify('success', '已重置主题与侧栏偏好，不影响任何账号或记录')
}

function onVisible() {
  if (document.visibilityState === 'visible' && poller && !poller.stopped) poller.poke()
}

watch(
  () => settings.data,
  (_, previous) => {
    if (!previous || !hasEdits(previous)) syncForm()
  },
  { immediate: true },
)

watch(
  () => ui.refreshTick,
  () => {
    void settings.load(true)
    void loadHealth()
  },
)

onMounted(() => {
  void settings.load()
  void platforms.load()
  void loadHealth()
  poller = startPoller({
    tick: async () => {
      await loadHealth()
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
  <div class="page settings-page">
    <PageHeader
      title="设置"
    >
      <template #actions>
        <button class="btn" type="button" @click="logoutOpen = true">
          <AppIcon name="logout" :size="15" />
          退出登录
        </button>
        <button
          v-if="session.isAdmin"
          class="btn btn--primary"
          type="button"
          :disabled="saving || !settings.data || !dirty"
          :aria-busy="saving"
          @click="save"
        >
          <AppIcon :name="saving ? 'spinner' : 'check'" :size="15" :class="{ spin: saving }" />
          {{ saving ? '保存中…' : '保存设置' }}
        </button>
      </template>
      <template #meta>
        <span v-if="dirty" class="settings-dirty">
          <span class="settings-dirty__dot" aria-hidden="true" />
          有未保存的运行/通知改动
        </span>
      </template>
    </PageHeader>

    <ErrorState
      v-if="settings.error && !settings.data"
      :message="settings.error"
      title="设置加载失败"
      @retry="settings.load(true)"
    />

    <div v-else-if="settings.loading && !settings.data" class="settings-layout">
      <div class="card"><SkeletonBlock :rows="7" /></div>
      <div class="card"><SkeletonBlock :rows="5" /></div>
    </div>

    <div v-else-if="settings.data" class="settings-layout">
      <nav class="settings-nav" aria-label="设置分类">
        <p class="settings-nav__title">设置</p>
        <button
          v-for="item in visibleSections"
          :key="item.key"
          class="settings-nav__item"
          :title="item.hint"
          :class="{ 'is-active': section === item.key }"
          type="button"
          :aria-current="section === item.key ? 'page' : undefined"
          @click="section = item.key"
        >
          <AppIcon :name="item.icon" :size="15" />
          <span class="settings-nav__text">
            <span class="settings-nav__label">{{ item.label }}</span>
            
          </span>
          <span v-if="item.key === 'runtime' && dirty" class="settings-nav__dot" aria-hidden="true" />
        </button>
        <p class="settings-nav__foot">当前身份 {{ session.username ?? '—' }}</p>
      </nav>

      <div class="settings-content">
        <div v-if="formError" class="alert alert--danger" role="alert">
          <AppIcon name="alert-circle" :size="16" />
          <div class="alert__body">{{ formError }}</div>
        </div>

        <!-- 外观：即时生效，不进保存表单 -->
        <UiCard v-if="section === 'appearance'" title="外观" description="主题与密度即时生效，只保存在本机浏览器。">
          <div class="settings-stack">
            <div>
              <p class="ui-label">主题</p>
              <div class="theme-grid" role="radiogroup" aria-label="主题">
                <button
                  v-for="choice in THEME_CHOICES"
                  :key="choice.value"
                  class="theme-choice"
                  :class="{ 'is-active': ui.themeMode === choice.value }"
                  type="button"
                  role="radio"
                  :aria-checked="ui.themeMode === choice.value"
                  @click="ui.setThemeMode(choice.value)"
                >
                  <span class="theme-choice__swatch" :class="`theme-choice__swatch--${choice.value}`" aria-hidden="true" />
                  <span class="theme-choice__text">
                    <span class="theme-choice__label">
                      <AppIcon :name="choice.icon" :size="13" />
                      {{ choice.label }}
                    </span>
                    <span class="theme-choice__hint">{{ choice.hint }}</span>
                  </span>
                  <AppIcon v-if="ui.themeMode === choice.value" name="check" :size="15" class="theme-choice__check" />
                </button>
              </div>
              <p class="ui-hint">默认跟随系统；顶栏的主题按钮按 明 → 暗 → 系统 循环。</p>
            </div>

            <hr class="ui-divider" />

            <div>
              <p class="ui-label">界面密度</p>
              <div class="density-row" role="radiogroup" aria-label="界面密度">
                <button
                  v-for="choice in DENSITY_CHOICES"
                  :key="choice.value"
                  class="density-choice"
                  :class="{ 'is-active': ui.density === choice.value }"
                  type="button"
                  role="radio"
                  :aria-checked="ui.density === choice.value"
                  @click="ui.setDensity(choice.value)"
                >
                  <span class="density-choice__preview" :class="`is-${choice.value}`" aria-hidden="true">
                    <i /><i /><i />
                  </span>
                  <span>
                    <strong>{{ choice.label }}</strong>
                    <em>{{ choice.hint }}</em>
                  </span>
                </button>
              </div>
            </div>

            <hr class="ui-divider" />

            <div class="settings-row">
              <div>
                <span class="field-label">侧栏折叠</span>
                <p class="field-hint">折叠为 60px 图标栏，悬停显示名称。</p>
              </div>
              <UiSwitch
                :model-value="ui.sidebarCollapsed"
                label="折叠侧栏"
                @update:model-value="ui.toggleSidebar()"
              />
            </div>

            <div class="settings-row">
              <div>
                <span class="field-label">活动主题</span>
                <p class="field-hint">
                  <UiBadge tone="accent">{{ ui.theme === 'dark' ? '深色' : '浅色' }}</UiBadge>
                  偏好：{{ ui.themeMode === 'system' ? '跟随系统' : ui.themeMode === 'dark' ? '深色' : '浅色' }}
                </p>
              </div>
              <button class="btn btn--sm" type="button" @click="resetOpen = true">重置本地偏好</button>
            </div>
          </div>
        </UiCard>

        <!-- 运行 / 通知 / 平台共用保存表单 -->
        <form
          v-if="session.isAdmin && ['runtime', 'notifications', 'platforms'].includes(section)"
          id="settings-form"
          class="settings-form"
          novalidate
          @submit.prevent="save"
        >
          <UiCard
            v-if="section === 'runtime'"
            title="全局运行"
            description="账号签到时间请在「签到配置」中修改。"
          >
            <template #actions>
              <UiBadge v-if="dirty" tone="warning">未保存</UiBadge>
            </template>
            <div class="settings-stack">
              <div class="ui-form-grid">
                <div class="field">
                  <label class="field-label" for="settings-timezone">全局时区</label>
                  <input
                    id="settings-timezone"
                    v-model="form.timezone"
                    class="input"
                    type="text"
                    list="settings-timezones"
                    autocomplete="off"
                    spellcheck="false"
                    :aria-invalid="Boolean(fieldErrors.timezone)"
                    :disabled="saving"
                  />
                  <datalist id="settings-timezones">
                    <option v-for="zone in TIMEZONES" :key="zone" :value="zone" />
                  </datalist>
                  <span v-if="fieldErrors.timezone" class="field-error">
                    <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.timezone }}
                  </span>
                  <span v-else class="field-hint">用于业务日期与今日统计；每个账号的签到时间与时区在「签到配置」页里改</span>
                </div>

                <div class="field">
                  <label class="field-label" for="settings-retention">记录保留天数</label>
                  <input
                    id="settings-retention"
                    v-model.number="form.retention_days"
                    class="input"
                    type="number"
                    min="30"
                    max="3650"
                    step="1"
                    :aria-invalid="Boolean(fieldErrors.retention_days)"
                    :disabled="saving"
                  />
                  <span v-if="fieldErrors.retention_days" class="field-error">
                    <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.retention_days }}
                  </span>
                  <span v-else class="field-hint">30–3650 天，超期清理历史快照与日志</span>
                </div>
              </div>

              <hr class="ui-divider" />

              <div class="settings-row">
                <div>
                  <span class="field-label">全局暂停</span>
                  <p class="field-hint">暂停后不再取新任务；已经发出的请求仍会确认结果。</p>
                </div>
                <UiSwitch v-model="form.paused" :disabled="saving" :label="form.paused ? '已暂停' : '运行中'" />
              </div>

              <div class="settings-row">
                <div>
                  <span class="field-label">服务状态</span>
                  <p class="field-hint">
                    <UiBadge :tone="healthTone">{{ healthLabel }}</UiBadge>
                    <template v-if="health?.queue_heartbeat_at"> · 队列心跳 {{ formatDateTime(health.queue_heartbeat_at) }}</template>
                  </p>
                </div>
                <button class="btn btn--sm" type="button" :disabled="healthLoading" @click="loadHealth">
                  <AppIcon :name="healthLoading ? 'spinner' : 'refresh'" :size="13" :class="{ spin: healthLoading }" />
                  检测
                </button>
              </div>
            </div>
          </UiCard>

          <UiCard
            v-else-if="section === 'notifications'"
            title="通知"
            description="签到失败或余额异常时的提醒方式。通知正文固定，不含账号或令牌数据。"
          >
            <template #actions>
              <UiBadge :tone="notificationConfigured ? 'success' : 'neutral'">
                {{ notificationConfigured ? '已配置' : '未配置' }}
              </UiBadge>
            </template>
            <div class="settings-stack">
              <fieldset class="notify-modes">
                <legend class="ui-label">通知方式</legend>
                <label class="notify-mode">
                  <input v-model="form.mode" type="radio" value="none" :disabled="saving" />
                  <span>不通知</span>
                </label>
                <label class="notify-mode">
                  <input v-model="form.mode" type="radio" value="webhook" :disabled="saving" />
                  <span>Webhook</span>
                </label>
                <label class="notify-mode">
                  <input v-model="form.mode" type="radio" value="email" :disabled="saving" />
                  <span>邮件</span>
                </label>
              </fieldset>

              <div v-if="form.mode === 'webhook'" class="field">
                <label class="field-label" for="settings-webhook">Webhook 地址（仅 https）</label>
                <input
                  id="settings-webhook"
                  v-model="form.webhookUrl"
                  class="input"
                  type="url"
                  inputmode="url"
                  autocomplete="off"
                  spellcheck="false"
                  placeholder="https://..."
                  :aria-invalid="Boolean(fieldErrors.webhook_url)"
                  :disabled="saving"
                />
                <span v-if="fieldErrors.webhook_url" class="field-error">
                  <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.webhook_url }}
                </span>
                <span v-else class="field-hint">域名必须命中服务端允许清单；通知正文固定，不含账号或令牌数据。</span>
                <span class="field-hint">
                  允许清单：{{ allowlist.length > 0 ? allowlist.join('、') : '空（当前无法配置真实 Webhook）' }}
                </span>
              </div>

              <p v-if="form.mode === 'email'" class="field-hint">
                本轮不收集邮箱地址，邮件通知保持未配置状态；只保留模式选项。
              </p>

              <div class="notice-test">
                <button class="btn btn--sm" type="button" :disabled="testing" @click="sendTest">
                  <AppIcon :name="testing ? 'spinner' : 'bell'" :size="14" :class="{ spin: testing }" />
                  {{ testing ? '发送中…' : '发送测试通知' }}
                </button>
                <span class="small muted">未配置时服务端返回 409，界面显示“未配置”而不是成功</span>
              </div>

              <div v-if="noticeError" class="alert alert--warning" role="alert">
                <AppIcon name="alert-triangle" :size="16" />
                <div class="alert__body">{{ noticeError }}</div>
              </div>
              <div v-if="noticeMessage" class="alert alert--success">
                <AppIcon name="check" :size="16" />
                <div class="alert__body">{{ noticeMessage }}</div>
              </div>
            </div>
          </UiCard>

          <UiCard
            v-else
            title="平台与连接"
            description="仅供查看。未授权的写入会被拒绝。"
          >
            <div class="settings-stack">
              <div class="settings-row">
                <div>
                  <span class="field-label">真实写入开关（全局，只读）</span>
                  <p class="field-hint">由服务端配置，界面不可改。</p>
                </div>
                <UiSwitch
                  :model-value="settings.data.live_enabled_global"
                  disabled
                  label="真实写入（只读）"
                  aria-label="真实写入开关（只读）"
                />
              </div>

              <ul class="policy-list">
                <li v-for="policy in settings.data.platform_policy" :key="policy.platform_id" class="policy-row">
                  <span class="policy-row__name">
                    {{ platforms.byId.get(policy.platform_id)?.display_name ?? policy.platform_id }}
                  </span>
                  <span class="policy-row__badges">
                    <UiBadge :tone="policy.live_allowed ? 'success' : 'neutral'">
                      {{ policy.live_allowed ? '已许可' : '仅查询' }}
                    </UiBadge>
                    <span v-if="policy.manual_only" class="tag-quiet">仅人工</span>
                  </span>
                  <span class="policy-row__reason small muted">{{ policy.reason }}</span>
                </li>
              </ul>
            </div>
          </UiCard>
        </form>

        <!-- 账号安全 -->
        <UiCard
          v-if="section === 'security'"
          title="账号安全"
          description="修改密码后，当前会话仍有效。"
        >
          <template #actions>
            <UiBadge tone="accent">{{ session.isAdmin ? '管理员' : '普通用户' }}</UiBadge>
          </template>
          <div class="settings-stack">
            <div class="pw-form">
              <div class="ui-form-grid">
                <div class="field">
                  <label class="field-label" for="pw-old">当前密码</label>
                  <input
                    id="pw-old"
                    v-model="pwForm.old"
                    class="input"
                    type="password"
                    autocomplete="current-password"
                    maxlength="512"
                  />
                </div>
                <div class="field">
                  <label class="field-label" for="pw-new">新密码</label>
                  <input
                    id="pw-new"
                    v-model="pwForm.next"
                    class="input"
                    type="password"
                    autocomplete="new-password"
                    maxlength="512"
                  />
                  <span class="field-hint">至少 8 个字符。</span>
                </div>
                <div class="field">
                  <label class="field-label" for="pw-confirm">再输一次新密码</label>
                  <input
                    id="pw-confirm"
                    v-model="pwForm.confirm"
                    class="input"
                    type="password"
                    autocomplete="new-password"
                    maxlength="512"
                  />
                </div>
              </div>

              <div v-if="pwError" class="alert alert--danger" role="alert">
                <AppIcon name="alert-circle" :size="16" />
                <div class="alert__body">{{ pwError }}</div>
              </div>

              <div class="settings-row">
                <p class="field-hint">忘记密码只能由管理员在「用户管理」里重置。</p>
                <button class="btn btn--primary btn--sm" type="button" :disabled="pwSaving" @click="submitPassword">
                  <AppIcon :name="pwSaving ? 'spinner' : 'check'" :size="14" :class="{ spin: pwSaving }" />
                  {{ pwSaving ? '提交中…' : '修改密码' }}
                </button>
              </div>
            </div>

            <hr class="ui-divider" />

            <div class="settings-row">
              <div>
                <span class="field-label">当前会话</span>
                <p class="field-hint">
                  {{ session.username ?? '—' }} · 过期
                  {{ session.expiresAt ? formatDateTime(session.expiresAt) : '—' }}
                </p>
              </div>
              <button class="btn btn--sm btn--danger" type="button" @click="logoutOpen = true">退出登录</button>
            </div>
          </div>
        </UiCard>

        <!-- 团队（仅管理员） -->
        <UiCard
          v-if="section === 'team' && session.isAdmin"
          title="团队"
          description="Hub 用户、角色与停用；只有管理员能看到本页与「用户管理」。"
        >
          <div class="settings-stack">
            <div class="settings-row">
              <div>
                <span class="field-label">用户管理</span>
                <p class="field-hint">创建用户、调整角色、重置密码或删除账号。</p>
              </div>
              <RouterLink class="btn btn--primary btn--sm" to="/users">
                <AppIcon name="user" :size="14" />
                打开用户管理
              </RouterLink>
            </div>
            <div class="settings-row">
              <div>
                <span class="field-label">当前身份</span>
                <p class="field-hint">{{ session.username ?? '—' }} · 管理员</p>
              </div>
              <UiBadge tone="success">管理员</UiBadge>
            </div>
          </div>
        </UiCard>

        <!-- 关于 -->
        <UiCard v-if="section === 'about'" title="关于" description="界面版本、契约版本与数据源。">
          <div class="settings-stack">
            <div class="settings-row">
              <div>
                <span class="field-label">AI Credits Hub</span>
                <p class="field-hint">多平台 AI 额度与签到控制台，仅内部使用。</p>
              </div>
              <span class="mono small">界面 {{ appVersion }}</span>
            </div>
            <div class="settings-row">
              <div>
                <span class="field-label">契约版本</span>
                <p class="field-hint">与后端 CONTRACT.md 对齐的接口版本。</p>
              </div>
              <span class="mono small">{{ settings.data.version }}</span>
            </div>
            <div class="settings-row">
              <div>
                <span class="field-label">数据源</span>
                <p class="field-hint">只请求同源真实后端 /api/v1。</p>
              </div>
              <span class="mono small">后端 /api/v1</span>
            </div>
            <p class="field-hint">
              界面不展示平台官方 Logo，不保存第三方凭据原文；真实写入状态以平台详情为准。
            </p>
          </div>
        </UiCard>

        <!-- 危险操作 -->
        <UiCard v-if="section === 'danger'" title="危险操作" description="只影响本机界面偏好或当前会话，不改账号与记录。">
          <div class="settings-stack">
            <div class="ui-danger-zone">
              <p class="ui-danger-zone__title">重置本地偏好</p>
              <div class="settings-row">
                <p class="field-hint">清除主题、密度与侧栏折叠，回到默认外观。</p>
                <button class="btn btn--sm btn--danger" type="button" @click="resetOpen = true">重置</button>
              </div>
            </div>
            <div class="ui-danger-zone">
              <p class="ui-danger-zone__title">退出当前会话</p>
              <div class="settings-row">
                <p class="field-hint">退出后需要重新登录才能查看账号与记录。</p>
                <button class="btn btn--sm btn--danger" type="button" @click="logoutOpen = true">退出登录</button>
              </div>
            </div>
          </div>
        </UiCard>

        <p class="settings-foot small muted">
          当前身份 {{ session.username ?? '—' }} · 会话过期
          {{ session.expiresAt ? formatDateTime(session.expiresAt) : '—' }}
        </p>
      </div>
    </div>

    <ConfirmDialog
      :open="resetOpen"
      title="重置本地界面偏好"
      message="确认清除主题、密度与侧栏折叠？账号、额度、任务与记录都不会被改动。"
      confirm-label="重置"
      danger
      @close="resetOpen = false"
      @confirm="resetLocalPreferences"
    />

    <ConfirmDialog
      :open="logoutOpen"
      title="退出登录"
      message="确认退出当前会话？退出后需要重新登录才能查看额度与运行记录。"
      confirm-label="退出登录"
      danger
      :loading="logoutLoading"
      @close="logoutOpen = false"
      @confirm="logout"
    />
  </div>
</template>

<style scoped>
.settings-page {
  display: flex;
  flex-direction: column;
  gap: var(--gap-4);
}

.settings-dirty {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--warning);
  font-size: 12px;
}

.settings-dirty__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.settings-layout {
  display: grid;
  grid-template-columns: 208px minmax(0, 1fr);
  gap: var(--gap-4);
  align-items: start;
}

.settings-nav {
  position: sticky;
  top: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: 8px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--card);
  box-shadow: var(--surface-shadow);
}

.settings-nav__title {
  padding: 4px 8px 7px;
  color: var(--muted);
  font-size: 10.5px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.settings-nav__item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
  text-align: left;
  cursor: pointer;
  transition:
    background-color var(--motion-fast) var(--motion-ease),
    color var(--motion-fast) var(--motion-ease);
}

.settings-nav__item:hover {
  background: var(--secondary);
  color: var(--text);
}

.settings-nav__item:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}

.settings-nav__item.is-active {
  background: var(--accent-soft);
  color: var(--accent);
}

.settings-nav__item.is-active::before {
  content: '';
  position: absolute;
  left: 0;
  top: 7px;
  bottom: 7px;
  width: 3px;
  border-radius: 2px;
  background: var(--primary);
}

.settings-nav__text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
  line-height: 1.25;
}

.settings-nav__label {
  font-size: 12.5px;
  font-weight: 500;
}

.settings-nav__hint {
  color: var(--muted);
  font-size: 10.5px;
}

.settings-nav__item.is-active .settings-nav__hint {
  color: color-mix(in oklch, var(--accent) 65%, var(--muted));
}

.settings-nav__dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: var(--warning);
}

.settings-nav__foot {
  margin-top: 6px;
  padding: 8px 8px 2px;
  border-top: 1px solid var(--border);
  color: var(--muted);
  font-size: 10.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.settings-content {
  display: flex;
  flex-direction: column;
  gap: var(--gap-3);
  min-width: 0;
}

.settings-form {
  display: flex;
  flex-direction: column;
  gap: var(--gap-3);
}

.settings-stack {
  display: flex;
  flex-direction: column;
  gap: var(--gap-3);
}

.settings-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--gap-3);
  flex-wrap: wrap;
}

.settings-row > div {
  min-width: 0;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.field-label {
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 500;
}

.field-hint {
  color: var(--muted);
  font-size: 12px;
  line-height: 18px;
  margin: 0;
}

.field-error {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--danger);
  font-size: 12px;
}

.theme-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  gap: 10px;
  margin-top: 8px;
}

.theme-choice {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--card);
  color: var(--text);
  text-align: left;
  cursor: pointer;
  transition:
    border-color var(--motion-fast) var(--motion-ease),
    box-shadow var(--motion-fast) var(--motion-ease);
}

.theme-choice:hover {
  border-color: var(--border-hover);
}

.theme-choice:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}

.theme-choice.is-active {
  border-color: color-mix(in oklch, var(--primary) 55%, var(--border));
  box-shadow: 0 0 0 3px color-mix(in oklch, var(--ring) 14%, transparent);
}

.theme-choice__swatch {
  width: 40px;
  height: 34px;
  flex: none;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: linear-gradient(160deg, oklch(0.97 0.005 255) 0 55%, oklch(0.9 0.01 258) 55%);
}

.theme-choice__swatch--dark {
  background: linear-gradient(160deg, oklch(0.22 0.02 264) 0 55%, oklch(0.16 0.016 264) 55%);
}

.theme-choice__swatch--system {
  background: linear-gradient(160deg, oklch(0.97 0.005 255) 0 50%, oklch(0.18 0.017 264) 50%);
}

.theme-choice__text {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  flex: 1;
}

.theme-choice__label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12.5px;
  font-weight: 600;
}

.theme-choice__hint {
  color: var(--muted);
  font-size: 11px;
  line-height: 16px;
}

.theme-choice__check {
  color: var(--accent);
  flex: none;
}

.density-row {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 8px;
}

.density-choice {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 13px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--card);
  color: var(--text);
  text-align: left;
  cursor: pointer;
}

.density-choice:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}

.density-choice.is-active {
  border-color: color-mix(in oklch, var(--primary) 55%, var(--border));
  background: var(--accent-soft);
}

.density-choice strong {
  display: block;
  font-size: 12.5px;
  font-weight: 600;
}

.density-choice em {
  display: block;
  color: var(--muted);
  font-style: normal;
  font-size: 11px;
}

.density-choice__preview {
  display: flex;
  flex-direction: column;
  gap: 3px;
  width: 34px;
  padding: 5px;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: var(--card);
}

.density-choice__preview i {
  display: block;
  height: 2px;
  background: var(--muted);
  border-radius: 2px;
}

.density-choice__preview.is-comfortable {
  gap: 5px;
}

.density-choice__preview.is-compact {
  gap: 2px;
}

.notify-modes {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin: 0;
  padding: 0;
  border: 0;
}

.notify-modes legend {
  width: 100%;
  margin-bottom: 2px;
}

.notify-mode {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-full);
  background: var(--card);
  color: var(--text-secondary);
  font-size: 12.5px;
  cursor: pointer;
}

.notify-mode:has(input:checked) {
  border-color: color-mix(in oklch, var(--primary) 45%, var(--border));
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.notify-mode input {
  accent-color: var(--primary);
}

.notice-test {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-top: 4px;
}

.policy-list {
  display: flex;
  flex-direction: column;
  border-top: 1px solid var(--border);
}

.policy-row {
  display: grid;
  grid-template-columns: minmax(120px, 180px) auto minmax(0, 1fr);
  align-items: center;
  gap: 10px;
  padding: 10px 0;
  border-bottom: 1px solid var(--border);
}

.policy-row:last-child {
  border-bottom: 0;
}

.policy-row__name {
  font-size: 12.5px;
  font-weight: 500;
}

.policy-row__badges {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.policy-row__reason {
  min-width: 0;
}

.tag-quiet {
  padding: 1px 7px;
  border: 1px solid var(--border);
  border-radius: var(--radius-full);
  color: var(--muted);
  font-size: 10.5px;
}

.pw-form {
  display: flex;
  flex-direction: column;
  gap: var(--gap-3);
}

.settings-foot {
  padding: 2px 2px 0;
}

.mono {
  font-family: var(--font-mono);
  font-size: 11.5px;
}

@media (max-width: 1023px) {
  .settings-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .settings-nav {
    position: static;
    flex-direction: row;
    overflow-x: auto;
    scrollbar-width: none;
    padding: 6px;
  }

  .settings-nav__title,
  .settings-nav__foot,
  .settings-nav__hint {
    display: none;
  }

  .settings-nav__item {
    flex: none;
  }

  .settings-nav__item.is-active::before {
    display: none;
  }
}

@media (max-width: 767px) {
  .settings-row {
    align-items: flex-start;
  }

  .policy-row {
    grid-template-columns: minmax(0, 1fr);
    gap: 4px;
  }
}
</style>
