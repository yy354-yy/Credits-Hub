/**
 * 调度表单的共享校验（调度页与账号行弹窗共用）。
 * 规则来自 CONTRACT：时区必须是 IANA 名称，时间一律 HH:MM（24 小时制），
 * 时间窗开始必须早于结束且不得跨日，兜底时间不得早于主时间。
 */

export interface ScheduleForm {
  timezone: string
  local_time: string
  fallback_time: string | null
  window_start: string
  window_end: string
  enabled: boolean
}

export type ScheduleField = 'timezone' | 'local_time' | 'fallback_time' | 'window_start' | 'window_end'

export type ScheduleFieldErrors = Partial<Record<ScheduleField, string>>

export const SCHEDULE_FIELDS: readonly ScheduleField[] = [
  'timezone',
  'local_time',
  'fallback_time',
  'window_start',
  'window_end',
]

export const TIMEZONES = [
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

const TIME_PATTERN = /^([01]\d|2[0-3]):[0-5]\d$/

export function isTimeValue(value: string): boolean {
  return TIME_PATTERN.test(value)
}

export function emptyScheduleForm(): ScheduleForm {
  return {
    timezone: 'Asia/Shanghai',
    local_time: '10:20',
    fallback_time: '13:40',
    window_start: '08:00',
    window_end: '23:00',
    enabled: true,
  }
}

export function validateSchedule(form: ScheduleForm): ScheduleFieldErrors {
  const errors: ScheduleFieldErrors = {}
  if (!form.timezone.trim()) errors.timezone = '时区不能为空'
  if (!TIME_PATTERN.test(form.local_time)) errors.local_time = '格式需为 HH:MM（24 小时制）'
  if (form.fallback_time && !TIME_PATTERN.test(form.fallback_time)) {
    errors.fallback_time = '格式需为 HH:MM 或留空'
  }
  if (!TIME_PATTERN.test(form.window_start)) errors.window_start = '格式需为 HH:MM'
  if (!TIME_PATTERN.test(form.window_end)) errors.window_end = '格式需为 HH:MM'
  if (!errors.window_start && !errors.window_end && form.window_start >= form.window_end) {
    errors.window_end = '时间窗开始必须早于结束，且不得跨日'
  }
  if (!errors.local_time && !errors.fallback_time && form.fallback_time && form.fallback_time < form.local_time) {
    errors.fallback_time = '兜底时间不得早于主时间'
  }
  return errors
}
