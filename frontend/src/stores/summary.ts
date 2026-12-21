import { defineStore } from 'pinia'
import { ref } from 'vue'
import { getSummary } from '@/api/endpoints'
import { describeError } from '@/utils/status'
import type { Summary } from '@/api/types'

export const useSummaryStore = defineStore('summary', () => {
  const data = ref<Summary | null>(null)
  const loading = ref(false)
  const refreshing = ref(false)
  const error = ref<string | null>(null)

  async function load(date?: string, silent = false): Promise<void> {
    if (loading.value) return
    if (silent) refreshing.value = true
    else loading.value = true
    error.value = null
    try {
      data.value = await getSummary(date)
    } catch (err) {
      error.value = describeError(err)
      if (silent) {
        // 静默刷新失败时保留旧数据，仅记录错误
      }
    } finally {
      loading.value = false
      refreshing.value = false
    }
  }

  return { data, loading, refreshing, error, load }
})
