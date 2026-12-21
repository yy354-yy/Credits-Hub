import { describe, expect, it } from 'vitest'
import { emptyScheduleForm, isTimeValue, validateSchedule } from '@/utils/schedule'

describe('调度表单校验', () => {
  it('默认表单合法', () => {
    expect(validateSchedule(emptyScheduleForm())).toEqual({})
  })

  it('时区为空或时间格式不对时逐字段报错', () => {
    const errors = validateSchedule({
      ...emptyScheduleForm(),
      timezone: '  ',
      local_time: '9:5',
      window_start: '24:00',
      window_end: '7:00',
    })
    expect(errors.timezone).toBe('时区不能为空')
    expect(errors.local_time).toContain('HH:MM')
    expect(errors.window_start).toContain('HH:MM')
    expect(errors.window_end).toContain('HH:MM')
  })

  it('时间窗开始必须早于结束', () => {
    const errors = validateSchedule({ ...emptyScheduleForm(), window_start: '23:00', window_end: '08:00' })
    expect(errors.window_end).toContain('早于结束')
  })

  it('兜底时间不得早于主时间', () => {
    const errors = validateSchedule({ ...emptyScheduleForm(), local_time: '13:00', fallback_time: '12:00' })
    expect(errors.fallback_time).toContain('不得早于主时间')
  })

  it('兜底时间可以留空', () => {
    expect(validateSchedule({ ...emptyScheduleForm(), fallback_time: null })).toEqual({})
    expect(validateSchedule({ ...emptyScheduleForm(), fallback_time: '' })).toEqual({})
  })

  it('HH:MM 判定只接受 24 小时制补零写法', () => {
    expect(isTimeValue('00:00')).toBe(true)
    expect(isTimeValue('23:59')).toBe(true)
    expect(isTimeValue('7:30')).toBe(false)
    expect(isTimeValue('24:00')).toBe(false)
    expect(isTimeValue('10:60')).toBe(false)
  })
})
