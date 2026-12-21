<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import SkeletonBlock from './SkeletonBlock.vue'
import { getSchedule, putSchedule } from '@/api/endpoints'
import { useUiStore } from '@/stores/ui'
import { describeError } from '@/utils/status'
import { formatDateTime, formatTime } from '@/utils/format'
import { SCHEDULE_FIELDS, TIMEZONES, validateSchedule } from '@/utils/schedule'
import type { Schedule } from '@/api/types'

const props = defineProps<{ accountId: string }>()

const emit = defineEmits<{ saved: [schedule: Schedule] }>()

const ui = useUiStore()

const form = reactive({
  timezone: 'Asia/Shanghai',
  local_time: '10:20',
  fallback_time: '13:40' as string | null,
  window_start: '08:00',
  window_end: '23:00',
  enabled: true,
})

const schedule = ref<Schedule | null>(null)
const loading = ref(false)
const saving = ref(false)
const error = ref<string | null>(null)
const savedAt = ref<string | null>(null)
const fieldErrors = reactive<Record<string, string>>({})

const nextRun = computed(() => schedule.value?.next_run_at ?? null)
const nextRunTimezone = computed(() => schedule.value?.timezone ?? form.timezone)

function applySchedule(next: Schedule) {
  schedule.value = next
  form.timezone = next.timezone
  form.local_time = next.local_time
  form.fallback_time = next.fallback_time
  form.window_start = next.window_start
  form.window_end = next.window_end
  form.enabled = next.enabled
}

function clearErrors() {
  error.value = null
  for (const key of SCHEDULE_FIELDS) delete fieldErrors[key]
}

function validate(): boolean {
  clearErrors()
  Object.assign(fieldErrors, validateSchedule(form))
  return Object.keys(fieldErrors).length === 0
}

async function load() {
  if (!props.accountId) return
  loading.value = true
  clearErrors()
  try {
    const data = await getSchedule(props.accountId)
    applySchedule(data)
    savedAt.value = null
  } catch (err) {
    error.value = describeError(err)
  } finally {
    loading.value = false
  }
}

async function save() {
  if (!validate()) return
  saving.value = true
  error.value = null
  try {
    const next = await putSchedule(props.accountId, {
      timezone: form.timezone.trim(),
      local_time: form.local_time,
      fallback_time: form.fallback_time || null,
      window_start: form.window_start,
      window_end: form.window_end,
      enabled: form.enabled,
    })
    applySchedule(next)
    savedAt.value = new Date().toISOString()
    emit('saved', next)
    ui.notify('success', `调度已保存，下次执行：${next.next_run_at ? formatDateTime(next.next_run_at, next.timezone) : '未启用'}`)
  } catch (err) {
    const message = describeError(err)
    error.value = message
    // 服务端 422 的错误文案含字段名时就地标注
    for (const key of SCHEDULE_FIELDS) {
      if (message.includes(key)) fieldErrors[key] = message
    }
  } finally {
    saving.value = false
  }
}

watch(
  () => props.accountId,
  () => void load(),
  { immediate: true },
)
</script>

<template>
  <section class="card schedule-editor">
    <div class="card-head">
      <div>
        <h2 class="card-title">账号时间窗</h2>
        <p class="card-hint">仅当天重试，不跨天补签。</p>
      </div>
      <label class="switch" :class="{ 'is-disabled': loading || saving }">
        <input v-model="form.enabled" type="checkbox" :disabled="loading || saving" />
        <span class="switch__track" aria-hidden="true"></span>
        <span class="small">启用调度</span>
      </label>
    </div>

    <SkeletonBlock v-if="loading" :rows="4" />

    <template v-else>
      <div v-if="error" class="alert alert--danger" role="alert">
        <AppIcon name="alert-circle" :size="16" />
        <div class="alert__body">{{ error }}</div>
      </div>

      <form class="schedule-editor__form" novalidate @submit.prevent="save">
        <div class="field">
          <label class="field-label" for="schedule-timezone">时区</label>
          <input
            id="schedule-timezone"
            v-model="form.timezone"
            class="input"
            type="text"
            list="schedule-timezones"
            autocomplete="off"
            spellcheck="false"
            :aria-invalid="Boolean(fieldErrors.timezone)"
            :disabled="saving"
          />
          <datalist id="schedule-timezones">
            <option v-for="zone in TIMEZONES" :key="zone" :value="zone" />
          </datalist>
          <span v-if="fieldErrors.timezone" class="field-error">
            <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.timezone }}
          </span>
          <span v-else class="field-hint">使用 IANA 时区，例如 Asia/Shanghai。</span>
        </div>

        <div class="field-row">
          <div class="field">
            <label class="field-label" for="schedule-local">主时间</label>
            <input
              id="schedule-local"
              v-model="form.local_time"
              class="input"
              type="time"
              :aria-invalid="Boolean(fieldErrors.local_time)"
              :disabled="saving"
            />
            <span v-if="fieldErrors.local_time" class="field-error">
              <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.local_time }}
            </span>
          </div>

          <div class="field">
            <label class="field-label" for="schedule-fallback">兜底时间（可空）</label>
            <input
              id="schedule-fallback"
              v-model="form.fallback_time"
              class="input"
              type="time"
              :aria-invalid="Boolean(fieldErrors.fallback_time)"
              :disabled="saving"
            />
            <span v-if="fieldErrors.fallback_time" class="field-error">
              <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.fallback_time }}
            </span>
          </div>
        </div>

        <div class="field-row">
          <div class="field">
            <label class="field-label" for="schedule-window-start">时间窗开始</label>
            <input
              id="schedule-window-start"
              v-model="form.window_start"
              class="input"
              type="time"
              :aria-invalid="Boolean(fieldErrors.window_start)"
              :disabled="saving"
            />
            <span v-if="fieldErrors.window_start" class="field-error">
              <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.window_start }}
            </span>
          </div>
          <div class="field">
            <label class="field-label" for="schedule-window-end">时间窗结束</label>
            <input
              id="schedule-window-end"
              v-model="form.window_end"
              class="input"
              type="time"
              :aria-invalid="Boolean(fieldErrors.window_end)"
              :disabled="saving"
            />
            <span v-if="fieldErrors.window_end" class="field-error">
              <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.window_end }}
            </span>
          </div>
        </div>

        <div class="schedule-editor__preview">
          <div class="schedule-editor__preview-row">
            <span class="small muted">下次执行预览</span>
            <span class="schedule-editor__preview-value tnum">
              {{ nextRun ? `${formatDateTime(nextRun, nextRunTimezone)}（${nextRunTimezone}）` : '未启用或无可用时间' }}
            </span>
          </div>
          <p class="small muted">保存后更新下次执行时间。</p>
          <p v-if="savedAt" class="small muted">已在 {{ formatTime(savedAt) }} 保存</p>
        </div>

        <div class="schedule-editor__actions">
          <button class="btn btn--primary" type="submit" :disabled="saving">
            <AppIcon name="check" :size="15" />
            {{ saving ? '保存中…' : '保存调度' }}
          </button>
          <span v-if="!form.enabled" class="small muted">保存后将停止自动执行。</span>
        </div>
      </form>
    </template>
  </section>
</template>

<style scoped>
.schedule-editor__form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.schedule-editor__preview {
  padding: 12px 14px;
  border: 1px dashed var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.schedule-editor__preview-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.schedule-editor__preview-value {
  font-size: 16px;
  font-weight: 600;
}

.schedule-editor__actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.schedule-editor .switch { flex-shrink: 0; white-space: nowrap; }
@media (max-width: 520px) {
  .schedule-editor .card-head { flex-wrap: wrap; }
  .schedule-editor .field-row { grid-template-columns: repeat(2,minmax(0,1fr)); }
  .schedule-editor .field { min-width: 0; }
}
</style>
