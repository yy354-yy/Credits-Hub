<script setup lang="ts">
import { authStatusMeta } from '@/utils/status'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import PageHeader from '@/components/chronicle/PageHeader.vue'
import ErrorState from '@/components/ErrorState.vue'
import SkeletonBlock from '@/components/SkeletonBlock.vue'
import { getCheckinConfig, putCheckinConfig } from '@/api/endpoints'
import type { CheckinConfig, CheckinConfigAccount } from '@/api/types'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'
import { describeError } from '@/utils/status'
import { TIMEZONES, type ScheduleFieldErrors } from '@/utils/schedule'
import { formatDateTime } from '@/utils/format'

const session = useSessionStore()
const ui = useUiStore()

const config = ref<CheckinConfig | null>(null)
const selected = ref<string[]>([])
const loading = ref(false)
const saving = ref(false)
const error = ref<string | null>(null)
const form = reactive({
  timezone: 'Asia/Shanghai',
  local_time: '08:00',
  fallback_time: '09:00',
})
const fieldErrors = reactive<ScheduleFieldErrors>({})

const groups = computed(() => {
  const map = new Map<string, CheckinConfigAccount[]>()
  for (const account of config.value?.accounts ?? []) {
    const list = map.get(account.platform_name) ?? []
    list.push(account)
    map.set(account.platform_name, list)
  }
  return [...map.entries()].map(([name, accounts]) => ({ name, accounts }))
})

const selectedCount = computed(() => selected.value.length)
const dirty = computed(() => {
  const current = config.value
  if (!current) return false
  const sameSet =
    current.account_ids.length === selected.value.length &&
    current.account_ids.every((id) => selected.value.includes(id))
  return (
    !sameSet ||
    current.timezone !== form.timezone ||
    current.local_time !== form.local_time ||
    (current.fallback_time ?? '') !== form.fallback_time
  )
})

function toggle(id: string) {
  const index = selected.value.indexOf(id)
  if (index >= 0) selected.value.splice(index, 1)
  else selected.value.push(id)
}

function selectAll() {
  selected.value = (config.value?.accounts ?? []).map((account) => account.id)
}

function clearAll() {
  selected.value = []
}

function apply(next: CheckinConfig) {
  config.value = next
  selected.value = [...next.account_ids]
  form.timezone = next.timezone
  form.local_time = next.local_time
  form.fallback_time = next.fallback_time ?? ''
  delete fieldErrors.timezone
  delete fieldErrors.local_time
  delete fieldErrors.fallback_time
}

async function load() {
  if (loading.value) return
  loading.value = true
  error.value = null
  try {
    apply(await getCheckinConfig())
  } catch (err) {
    error.value = describeError(err)
  } finally {
    loading.value = false
  }
}

async function save() {
  if (saving.value || !config.value) return
  delete fieldErrors.local_time
  delete fieldErrors.fallback_time
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(form.local_time)) {
    fieldErrors.local_time = '格式需为 HH:MM（24 小时制）'
    return
  }
  if (form.fallback_time && !/^([01]\d|2[0-3]):[0-5]\d$/.test(form.fallback_time)) {
    fieldErrors.fallback_time = '格式需为 HH:MM 或留空'
    return
  }
  if (form.fallback_time && form.fallback_time < form.local_time) {
    fieldErrors.fallback_time = '兜底时间不得早于主时间'
    return
  }
  saving.value = true
  try {
    const next = await putCheckinConfig({
      timezone: form.timezone,
      local_time: form.local_time,
      fallback_time: form.fallback_time || null,
      window_start: config.value.window_start,
      window_end: config.value.window_end,
      account_ids: [...selected.value],
    })
    apply(next)
    ui.notify(
      'success',
      selected.value.length > 0
        ? `已保存：${selected.value.length} 个账号每天 ${form.local_time} 自动签到`
        : '已保存：当前没有账号参与自动签到',
    )
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    saving.value = false
  }
}

function discard() {
  if (!config.value) return
  apply(config.value)
}

watch(
  () => ui.refreshTick,
  () => void load(),
)

onMounted(async () => {
  if (!session.checked) await session.ensureSession()
  await load()
})
</script>

<template>
  <div class="page">
    <PageHeader
      title="签到配置"
      eyebrow="自动签到"
    >
      <template #actions>
        <button class="btn btn--sm" type="button" :disabled="loading" @click="load">
          <AppIcon name="refresh" :size="15" :class="{ spin: loading }" />
          刷新
        </button>
      </template>
    </PageHeader>

    <ErrorState v-if="error && !config" :message="error" title="签到配置加载失败" @retry="load" />

    <div v-else-if="loading && !config" class="card">
      <SkeletonBlock :rows="5" />
    </div>

    <div v-else-if="config" class="schedule-board">
      <section class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">时间</h2>
            <p class="card-hint">失败后在兜底时间重试一次。</p>
          </div>
        </div>
        <div class="field-row">
          <div class="field">
            <label class="field-label" for="checkin-time">每天签到时间</label>
            <input id="checkin-time" v-model="form.local_time" class="input" type="time" />
            <span v-if="fieldErrors.local_time" class="field-error">{{ fieldErrors.local_time }}</span>
          </div>
          <div class="field">
            <label class="field-label" for="checkin-fallback">兜底时间（可留空）</label>
            <input id="checkin-fallback" v-model="form.fallback_time" class="input" type="time" />
            <span v-if="fieldErrors.fallback_time" class="field-error">{{ fieldErrors.fallback_time }}</span>
          </div>
          <div class="field">
            <label class="field-label" for="checkin-tz">时区</label>
            <select id="checkin-tz" v-model="form.timezone" class="select">
              <option v-for="tz in TIMEZONES" :key="tz" :value="tz">{{ tz }}</option>
            </select>
          </div>
        </div>
        <p class="field-hint">
          可选时段 {{ config.window_start }}–{{ config.window_end }}，不可跨日。
        </p>
      </section>

      <section class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">自动签到账号</h2>
            <p class="card-hint">
              已选 {{ selectedCount }} / {{ config.accounts.length }} 个账号，取消勾选即停用。
            </p>
          </div>
          <div class="row-actions">
            <button class="btn btn--sm btn--ghost" type="button" @click="selectAll">全选</button>
            <button class="btn btn--sm btn--ghost" type="button" @click="clearAll">全不选</button>
          </div>
        </div>

        <p v-if="config.accounts.length === 0" class="empty-hint">
          还没有支持签到的账号。先去「供应商」里绑定 WorkBuddy / MiniMax / TRAE / Qoder 的账号。
        </p>

        <div v-else class="groups">
          <div v-for="group in groups" :key="group.name" class="group">
            <p class="group__title small muted">{{ group.name }}</p>
            <label v-for="account in group.accounts" :key="account.id" class="account-row">
              <input
                type="checkbox"
                :checked="selected.includes(account.id)"
                @change="toggle(account.id)"
              />
              <span class="account-row__main">
                <span class="account-row__label">{{ account.label }}</span>
                <span class="small muted">
                  {{ authStatusMeta(account.auth_status).label }}
                  <template v-if="account.local_time"> · 当前 {{ account.local_time }}</template>
                  <template v-if="account.next_run_at"> · 下次 {{ formatDateTime(account.next_run_at, form.timezone) }}</template>
                </span>
                <span v-if="account.note" class="small text--warning">{{ account.note }}</span>
              </span>
            </label>
          </div>
        </div>
      </section>

      <footer class="config-savebar" role="region" aria-label="保存签到配置">
        <span class="small muted">
          {{ dirty ? '有未保存的改动' : '配置已保存' }}
          <template v-if="config"> · 已选 {{ selectedCount }} / {{ config.accounts.length }} 个账号</template>
        </span>
        <span class="spacer"></span>
        <button class="btn btn--sm" type="button" :disabled="!dirty || saving" @click="discard">撤销改动</button>
        <button class="btn btn--primary btn--sm" type="button" :disabled="saving || !dirty" @click="save">
          <AppIcon :name="saving ? 'spinner' : 'check'" :size="15" :class="{ spin: saving }" />
          {{ saving ? '保存中…' : '保存配置' }}
        </button>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.groups {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.group {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
  padding: 10px 12px;
}

.group__title {
  margin: 0 0 6px;
  font-weight: 600;
}

.account-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 8px 0;
  border-top: 1px dashed var(--border);
  cursor: pointer;
}

.account-row:first-of-type {
  border-top: none;
}

.account-row input {
  margin-top: 3px;
}

.account-row__main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.account-row__label {
  font-size: 13px;
  font-weight: 600;
}

.text--warning {
  color: var(--warning);
}

@media (max-width: 767px) {
  .field-row {
    grid-template-columns: 1fr;
  }
}
/* F2：分组卡片 + 底部固定操作条 */
.config-savebar {
  position: sticky;
  bottom: 12px;
  z-index: 5;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--surface) 92%, transparent);
  backdrop-filter: blur(8px);
  box-shadow: var(--shadow-float);
}

.config-savebar .spacer {
  flex: 1 1 auto;
}

.group {
  padding: 12px 14px;
}

@media (max-width: 767px) {
  .config-savebar {
    bottom: 8px;
    align-items: stretch;
  }

  .config-savebar .spacer {
    display: none;
  }

  .config-savebar .btn {
    flex: 1 1 auto;
    min-height: 40px;
  }
}

</style>
