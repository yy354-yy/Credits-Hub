/**
 * 轮询：任务详情 2s、列表/总览 30s。
 * - 页面隐藏时跳过 tick（visibilitychange 由 usePoller 处理）
 * - tick 返回 true 表示到达终态，停止轮询
 * - 并发保护：上一 tick 未结束不重复进入
 */

export interface PollerOptions {
  /** 返回 true 时停止轮询 */
  tick: () => Promise<boolean> | boolean
  intervalMs: number
  isHidden?: () => boolean
  onError?: (error: unknown) => void
  schedule?: (fn: () => void, ms: number) => number
  clear?: (id: number) => void
}

export interface Poller {
  stop: () => void
  poke: () => void
  readonly stopped: boolean
}

export function startPoller(options: PollerOptions): Poller {
  const schedule =
    options.schedule ?? ((fn: () => void, ms: number) => setTimeout(fn, ms) as unknown as number)
  const clear = options.clear ?? ((id: number) => clearTimeout(id as unknown as ReturnType<typeof setTimeout>))

  let stopped = false
  let running = false
  let timer: number | null = null

  const cancelTimer = () => {
    if (timer !== null) {
      clear(timer)
      timer = null
    }
  }

  const queue = (delay = options.intervalMs) => {
    if (stopped) return
    cancelTimer()
    timer = schedule(run, delay)
  }

  const stop = () => {
    stopped = true
    cancelTimer()
  }

  const run = async () => {
    if (stopped) return
    if (options.isHidden?.()) {
      queue()
      return
    }
    if (running) return
    running = true
    let done = false
    try {
      done = await options.tick()
    } catch (error) {
      options.onError?.(error)
    } finally {
      running = false
    }
    if (stopped) return
    if (done) {
      stop()
      return
    }
    queue()
  }

  const poke = () => {
    if (stopped) return
    queue(0)
  }

  queue(0)

  return {
    stop,
    poke,
    get stopped() {
      return stopped
    },
  }
}
