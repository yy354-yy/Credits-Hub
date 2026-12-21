/** 展示层格式化：金额一律按十进制字符串处理，未知显示 —，绝不拿 0 冒充未知。 */

export function formatAmount(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—'
  const raw = typeof value === 'number' ? String(value) : value.trim()
  if (raw === '') return '—'
  const match = /^(-?)(\d+)(\.\d+)?$/.exec(raw)
  if (!match) return raw
  const grouped = match[2].replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return `${match[1]}${grouped}${match[3] ?? ''}`
}

/** 余额仅在展示时四舍五入，避免浮点转换丢失精度。 */
export function formatBalance(value: string | number | null | undefined): string {
  const match = /^(-?)(\d+)\.(\d{2})(\d)\d*$/.exec(String(value).trim())
  if (!match) return formatAmount(value)
  const cents = BigInt(match[2] + match[3]) + (match[4] >= '5' ? 1n : 0n)
  const sign = cents === 0n ? '' : match[1]
  return formatAmount(sign + String(cents / 100n) + '.' + String(cents % 100n).padStart(2, '0'))
}

const UNIT_LABELS: Record<string, string> = {
  CNY: '人民币（元）',
  USD: '美元',
  openrouter_limit_usd: 'OpenRouter 密钥限额（美元）',
  minimax_points: 'MiniMax 积分',
  workbuddy_intl_credits: 'WorkBuddy 国际积分',
  workbuddy_credits: 'WorkBuddy credits',
  lobster_credits: 'LobsterAI credits',
  trae_credits: 'Trae credits',
  qoder_credits: 'Qoder credits',
  qwen_tokens: '千问 tokens',
  codearts_points: 'CodeArts 积分',
  doubao_points: '豆包积分',
}

/** 单位分开显示，不跨单位求和；未知单位原样显示。 */
export function unitLabel(unit: string | null | undefined): string {
  if (!unit) return ''
  return UNIT_LABELS[unit] ?? unit
}

export function unitShort(unit: string | null | undefined): string {
  if (!unit) return ''
  return UNIT_LABELS[unit] ?? unit
}

interface DateParts {
  year: string
  month: string
  day: string
  hour: string
  minute: string
}

function dateParts(iso: string | null | undefined, timeZone?: string | null): DateParts | null {
  if (!iso) return null
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return null
  const build = (zone?: string) => {
    const formatter = new Intl.DateTimeFormat('en-GB', {
      timeZone: zone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    })
    const map: Record<string, string> = {}
    for (const part of formatter.formatToParts(date)) map[part.type] = part.value
    return map
  }
  let map: Record<string, string>
  try {
    map = build(timeZone ?? undefined)
  } catch {
    map = build(undefined)
  }
  return {
    year: map.year,
    month: map.month,
    day: map.day,
    hour: map.hour,
    minute: map.minute,
  }
}

export function formatDateTime(iso: string | null | undefined, timeZone?: string | null): string {
  const p = dateParts(iso, timeZone)
  if (!p) return '—'
  return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`
}

export function formatDate(iso: string | null | undefined, timeZone?: string | null): string {
  const p = dateParts(iso, timeZone)
  if (!p) return '—'
  return `${p.year}-${p.month}-${p.day}`
}

export function formatTime(iso: string | null | undefined, timeZone?: string | null): string {
  const p = dateParts(iso, timeZone)
  if (!p) return '—'
  return `${p.hour}:${p.minute}`
}

export function formatRelative(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return '—'
  const time = new Date(iso).getTime()
  if (Number.isNaN(time)) return '—'
  const diff = now - time
  if (diff < 0) return formatDateTime(iso)
  if (diff < 60_000) return '刚刚'
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`
  return formatDateTime(iso)
}

export function formatDuration(startedAt: string | null | undefined, finishedAt: string | null | undefined): string {
  if (!startedAt || !finishedAt) return '—'
  const start = new Date(startedAt).getTime()
  const end = new Date(finishedAt).getTime()
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return '—'
  const ms = end - start
  if (ms < 1000) return `${ms} ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`
  return `${Math.floor(ms / 60_000)} 分 ${Math.round((ms % 60_000) / 1000)} 秒`
}

/** 业务日期（YYYY-MM-DD）原样展示，不转时区。 */
export function formatBusinessDate(value: string | null | undefined): string {
  if (!value) return '—'
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : '—'
}

/**
 * 网关/用户接口的时间戳是 Unix 秒（整数），其余接口是 ISO 字符串。
 * 这里统一收敛，避免把秒当毫秒渲染成 1970 年。
 */
export function formatTimestamp(
  value: string | number | null | undefined,
  timeZone?: string | null,
): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'number') {
    if (!Number.isFinite(value) || value <= 0) return '—'
    return formatDateTime(new Date(value * 1000).toISOString(), timeZone)
  }
  if (/^\d+$/.test(value)) {
    const seconds = Number(value)
    if (!seconds) return '—'
    return formatDateTime(new Date(seconds * 1000).toISOString(), timeZone)
  }
  return formatDateTime(value, timeZone)
}

export function formatTimestampRelative(
  value: string | number | null | undefined,
  now: number = Date.now(),
): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'string' && !/^\d+$/.test(value)) return formatRelative(value, now)
  const seconds = Number(value)
  if (!seconds) return '—'
  return formatRelative(new Date(seconds * 1000).toISOString(), now)
}

export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return value.toLocaleString('en-US')
}

export function todayIsoIn(timeZone?: string | null): string {
  const p = dateParts(new Date().toISOString(), timeZone)
  if (!p) return new Date().toISOString().slice(0, 10)
  return `${p.year}-${p.month}-${p.day}`
}

export function truncate(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max)}…` : text
}

/**
 * 十进制字符串求和，避免浮点误差；只接受契约里的十进制形式。
 * 页面按单位分别调用，绝不跨单位相加。
 */
export function sumDecimals(values: Array<string | null | undefined>): string | null {
  const clean = values
    .filter((value): value is string => typeof value === 'string')
    .map((value) => value.trim())
    .filter((value) => /^-?\d+(\.\d+)?$/.test(value))
  if (clean.length === 0) return null
  const scale = Math.max(...clean.map((value) => (value.split('.')[1] ?? '').length))
  let total = 0n
  for (const value of clean) {
    const negative = value.startsWith('-')
    const body = negative ? value.slice(1) : value
    const [whole, fraction = ''] = body.split('.')
    const scaled = BigInt(whole + fraction.padEnd(scale, '0'))
    total += negative ? -scaled : scaled
  }
  if (scale === 0) return total.toString()
  const sign = total < 0n ? '-' : ''
  const digits = (total < 0n ? -total : total).toString().padStart(scale + 1, '0')
  return `${sign}${digits.slice(0, -scale)}.${digits.slice(-scale)}`
}

