import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { startPoller } from '@/utils/polling'

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('任务轮询', () => {
  it('到达终态（tick 返回 true）后停止，不再请求', async () => {
    const tick = vi
      .fn()
      .mockResolvedValueOnce(false)
      .mockResolvedValueOnce(false)
      .mockResolvedValueOnce(true)
    const poller = startPoller({ tick, intervalMs: 2000 })

    await vi.advanceTimersByTimeAsync(0)
    expect(tick).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(2000)
    expect(tick).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(2000)
    expect(tick).toHaveBeenCalledTimes(3)
    expect(poller.stopped).toBe(true)

    await vi.advanceTimersByTimeAsync(10_000)
    expect(tick).toHaveBeenCalledTimes(3)
  })

  it('页面隐藏时跳过 tick，恢复可见后继续', async () => {
    let hidden = true
    const tick = vi.fn().mockResolvedValue(false)
    startPoller({ tick, intervalMs: 2000, isHidden: () => hidden })

    await vi.advanceTimersByTimeAsync(0)
    expect(tick).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(4000)
    expect(tick).not.toHaveBeenCalled()

    hidden = false
    await vi.advanceTimersByTimeAsync(2000)
    expect(tick).toHaveBeenCalledTimes(1)
  })

  it('stop() 后不再请求；poke() 立即触发一次', async () => {
    const tick = vi.fn().mockResolvedValue(false)
    const poller = startPoller({ tick, intervalMs: 2000 })

    await vi.advanceTimersByTimeAsync(0)
    expect(tick).toHaveBeenCalledTimes(1)

    poller.poke()
    await vi.advanceTimersByTimeAsync(0)
    expect(tick).toHaveBeenCalledTimes(2)

    poller.stop()
    await vi.advanceTimersByTimeAsync(10_000)
    expect(tick).toHaveBeenCalledTimes(2)
    expect(poller.stopped).toBe(true)
  })

  it('tick 抛错不停止轮询，错误交给 onError', async () => {
    const onError = vi.fn()
    const tick = vi.fn().mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce(false)
    startPoller({ tick, intervalMs: 2000, onError })

    await vi.advanceTimersByTimeAsync(0)
    expect(onError).toHaveBeenCalledTimes(1)

    await vi.advanceTimersByTimeAsync(2000)
    expect(tick).toHaveBeenCalledTimes(2)
  })
})
