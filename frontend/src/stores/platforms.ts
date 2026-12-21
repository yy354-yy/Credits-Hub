import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { getPlatforms } from '@/api/endpoints'
import { describeError } from '@/utils/status'
import type { Platform } from '@/api/types'

export const usePlatformsStore = defineStore('platforms', () => {
  const items = ref<Platform[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  const loaded = ref(false)

  const byId = computed(() => {
    const map = new Map<string, Platform>()
    for (const platform of items.value) map.set(platform.platform_id, platform)
    return map
  })

  async function load(force = false): Promise<void> {
    if (loading.value) return
    if (loaded.value && !force) return
    loading.value = true
    error.value = null
    try {
      const data = await getPlatforms()
      // Keep the adapter available for development without offering an unverified login.
      items.value = data.items.map(platform => platform.platform_id === 'minimax_intl'
        ? { ...platform, live_enabled: false, manual_only: false, capabilities: [], login_methods: [],
            disabled_reason: '国际版账号绑定尚未验证，未确认免费签到活动' }
        : platform)
      loaded.value = true
    } catch (err) {
      error.value = describeError(err)
    } finally {
      loading.value = false
    }
  }

  function find(platformId: string | null | undefined): Platform | null {
    if (!platformId) return null
    return byId.value.get(platformId) ?? null
  }

  return { items, loading, error, loaded, byId, load, find }
})
