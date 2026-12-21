import { defineStore } from 'pinia'
import { ref } from 'vue'
import { getJobs } from '@/api/endpoints'
import { describeError } from '@/utils/status'
import type { Job, JobFilters } from '@/api/types'

/**
 * 运行记录列表：cursor 分页，上一页靠 cursor 栈，不猜偏移。
 */
export const useJobsStore = defineStore('jobs', () => {
  const items = ref<Job[]>([])
  const nextCursor = ref<string | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)
  const filters = ref<JobFilters>({ limit: 20 })
  const cursorStack = ref<string[]>([])
  const page = ref(1)

  async function load(
    options: { reset?: boolean; filters?: JobFilters; silent?: boolean } = {},
  ): Promise<void> {
    if (options.filters) {
      filters.value = { ...options.filters, limit: 20 }
    }
    if (options.reset) {
      cursorStack.value = []
      page.value = 1
      nextCursor.value = null
    }
    if (!options.silent || items.value.length === 0) loading.value = true
    error.value = null
    try {
      const cursor = options.reset || cursorStack.value.length === 0 ? undefined : cursorStack.value[cursorStack.value.length - 1]
      const data = await getJobs({ ...filters.value, cursor })
      items.value = data.items
      nextCursor.value = data.next_cursor
    } catch (err) {
      error.value = describeError(err)
    } finally {
      loading.value = false
    }
  }

  async function nextPage(): Promise<void> {
    if (!nextCursor.value || loading.value) return
    const currentCursor = cursorStack.value[cursorStack.value.length - 1]
    const data = await getJobs({ ...filters.value, cursor: nextCursor.value })
    if (currentCursor === undefined) cursorStack.value = ['']
    else cursorStack.value = [...cursorStack.value, nextCursor.value]
    items.value = data.items
    nextCursor.value = data.next_cursor
    page.value += 1
  }

  async function prevPage(): Promise<void> {
    if (page.value <= 1 || loading.value) return
    cursorStack.value = cursorStack.value.slice(0, -1)
    const cursor = cursorStack.value[cursorStack.value.length - 1]
    const data = await getJobs({ ...filters.value, cursor: cursor || undefined })
    items.value = data.items
    nextCursor.value = data.next_cursor
    page.value -= 1
  }

  function reset() {
    items.value = []
    nextCursor.value = null
    cursorStack.value = []
    page.value = 1
    error.value = null
  }

  return { items, nextCursor, loading, error, filters, page, load, nextPage, prevPage, reset }
})
