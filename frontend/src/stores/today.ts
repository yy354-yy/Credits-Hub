import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { getJobs } from '@/api/endpoints'
import { describeError } from '@/utils/status'
import type { Job, Page } from '@/api/types'

/**
 * 今日任务快照：总览和账号页都要判断“今天签了没”。
 * 只读，不在这里发写请求；写操作由页面发起后再 upsert 终态。
 */
const MAX_PAGES = 50

export const useTodayStore = defineStore('today', () => {
  const date = ref<string | null>(null)
  const jobs = ref<Job[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  const loaded = ref(false)

  /** 每个账号今天最新的一条签到任务。 */
  const checkinByAccount = computed(() => {
    const map = new Map<string, Job>()
    for (const job of jobs.value) {
      if (job.operation !== 'CHECKIN') continue
      const previous = map.get(job.account_id)
      if (!previous || new Date(job.created_at).getTime() > new Date(previous.created_at).getTime()) {
        map.set(job.account_id, job)
      }
    }
    return map
  })

  /**
   * 拉取今日任务。
   *
   * `expected` 来自后端 summary.checkin.expected（今天可签到的账号数）：
   * - 明确为 0 时直接空结果，不必再请求 /jobs；
   * - >0 时按 /jobs 返回的 total 判断是否继续翻页（后端 M21d 起返回 total），
   *   不再用固定的 5 页 × 100 条截断；total 缺失时才翻到游标结束。
   * MAX_PAGES 只是防游标异常的安全上限，正常不会碰到。
   */
  async function load(businessDate: string, force = false, expected?: number): Promise<void> {
    if (loading.value) return
    if (loaded.value && date.value === businessDate && !force) return
    loading.value = true
    error.value = null
    try {
      if (expected === 0) {
        jobs.value = []
        date.value = businessDate
        loaded.value = true
        return
      }
      const all: Job[] = []
      let cursor: string | undefined
      for (let page = 0; page < MAX_PAGES; page += 1) {
        const data = await getJobs({ date: businessDate, limit: 100, cursor })
        all.push(...data.items)
        const page = data as Page<Job> & { total?: number }
        const total = typeof page.total === 'number' ? page.total : null
        if (!data.next_cursor) break
        if (total !== null && all.length >= total) break
        cursor = data.next_cursor
      }
      jobs.value = all
      date.value = businessDate
      loaded.value = true
    } catch (err) {
      error.value = describeError(err)
    } finally {
      loading.value = false
    }
  }

  function upsert(job: Job): void {
    const index = jobs.value.findIndex((item) => item.id === job.id)
    if (index >= 0) {
      jobs.value = jobs.value.map((item) => (item.id === job.id ? job : item))
    } else {
      jobs.value = [job, ...jobs.value]
    }
  }

  function reset(): void {
    jobs.value = []
    date.value = null
    loaded.value = false
    error.value = null
  }

  return { date, jobs, loading, error, loaded, checkinByAccount, load, upsert, reset }
})
