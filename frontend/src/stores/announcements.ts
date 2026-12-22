import { defineStore } from 'pinia'
import { ref } from 'vue'
import { getActiveAnnouncements } from '@/api/endpoints'
import type { Announcement } from '@/api/types'

export const useAnnouncementsStore = defineStore('announcements', () => {
  const active = ref<Announcement[]>([])
  const loading = ref(false)
  const loaded = ref(false)

  async function loadActive(force = false): Promise<void> {
    if (loading.value) return
    if (loaded.value && !force) return
    loading.value = true
    try {
      const data = await getActiveAnnouncements()
      active.value = data.items
      loaded.value = true
    } catch {
      // 公告是辅助信息：接口暂不可用时静默，不影响主页面。
    } finally {
      loading.value = false
    }
  }

  return { active, loading, loaded, loadActive }
})
