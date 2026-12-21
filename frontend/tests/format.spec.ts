import { describe, expect, it } from 'vitest'
import {
  formatAmount, formatBalance,
  formatBusinessDate,
  formatDate,
  formatDateTime,
  formatDuration,
  formatRelative,
  formatTime,
  sumDecimals,
  unitLabel,
} from '@/utils/format'

describe('金额展示', () => {
  it('null / 空值显示 —，绝不用 0 冒充未知', () => {
    expect(formatAmount(null)).toBe('—')
    expect(formatAmount(undefined)).toBe('—')
    expect(formatAmount('')).toBe('—')
  })

  it('0 是合法值，不是未知', () => {
    expect(formatAmount('0')).toBe('0')
    expect(formatAmount('0.00')).toBe('0.00')
  })

  it('整数按千分位分组，保留原始小数', () => {
    expect(formatAmount('1240')).toBe('1,240')
    expect(formatAmount('120.00')).toBe('120.00')
    expect(formatAmount('1234567.50')).toBe('1,234,567.50')
    expect(formatAmount('-980')).toBe('-980')
  })

  it('非数值字符串原样展示（不猜测）', () => {
    expect(formatAmount('unknown')).toBe('unknown')
  })
})

describe('按单位合计', () => {
  it('十进制字符串求和，避免浮点误差', () => {
    expect(sumDecimals(['1240', '800', '450'])).toBe('2490')
    expect(sumDecimals(['0.1', '0.2'])).toBe('0.3')
    expect(sumDecimals(['1.20', '2.3'])).toBe('3.50')
    expect(sumDecimals(['-1.5', '2'])).toBe('0.5')
  })

  it('没有可用数值时返回 null，不拿 0 冒充', () => {
    expect(sumDecimals([])).toBeNull()
    expect(sumDecimals([null, undefined, 'unknown'])).toBeNull()
  })
})

describe('单位', () => {
  it('不同平台单位分开命名', () => {
    expect(unitLabel('minimax_points')).toBe('MiniMax 积分')
    expect(unitLabel('workbuddy_credits')).toBe('WorkBuddy credits')
    expect(unitLabel('lobster_credits')).toBe('LobsterAI credits')
  })

  it('未知单位原样返回，空值返回空串', () => {
    expect(unitLabel('custom_unit')).toBe('custom_unit')
    expect(unitLabel(null)).toBe('')
  })
})

describe('时间展示', () => {
  it('UTC ISO 按指定时区格式化', () => {
    expect(formatDateTime('2026-12-16T02:20:00Z', 'Asia/Shanghai')).toBe('2026-12-16 10:20')
    expect(formatTime('2026-12-16T02:20:00Z', 'Asia/Shanghai')).toBe('10:20')
    expect(formatDate('2026-12-16T02:20:00Z', 'Asia/Shanghai')).toBe('2026-12-16')
    expect(formatDateTime('2026-12-15T23:20:00Z', 'Asia/Shanghai')).toBe('2026-12-16 07:20')
  })

  it('空值和非法值显示 —', () => {
    expect(formatDateTime(null)).toBe('—')
    expect(formatDateTime('not-a-date')).toBe('—')
    expect(formatTime(undefined)).toBe('—')
  })

  it('业务日期原样展示', () => {
    expect(formatBusinessDate('2026-12-16')).toBe('2026-12-16')
    expect(formatBusinessDate('2026/12/16')).toBe('—')
    expect(formatBusinessDate(null)).toBe('—')
  })

  it('相对时间', () => {
    const now = Date.parse('2026-12-16T02:00:00Z')
    expect(formatRelative('2026-12-16T01:59:40Z', now)).toBe('刚刚')
    expect(formatRelative('2026-12-16T01:55:00Z', now)).toBe('5 分钟前')
    expect(formatRelative('2026-12-15T23:00:00Z', now)).toBe('3 小时前')
    expect(formatRelative(null, now)).toBe('—')
  })

  it('耗时', () => {
    expect(formatDuration('2026-12-16T01:05:00Z', '2026-12-16T01:05:00.400Z')).toBe('400 ms')
    expect(formatDuration('2026-12-16T01:05:00Z', '2026-12-16T01:05:02Z')).toBe('2.0 s')
    expect(formatDuration('2026-12-16T01:05:00Z', null)).toBe('—')
  })
})

describe('余额精度', () => {
  it('按十进制四舍五入，保留未知值和整数', () => {
    expect(formatBalance('999.995')).toBe('1,000.00')
    expect(formatBalance('1.004999999')).toBe('1.00')
    expect(formatBalance('-0.004')).toBe('0.00')
    expect(formatBalance('25')).toBe('25')
    expect(formatBalance(null)).toBe('—')
  })
})
