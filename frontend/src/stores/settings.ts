import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { getSettings, putSettings, testNotification } from '@/api/endpoints'
import { describeError } from '@/utils/status'
import type { Settings, SettingsUpdate } from '@/api/types'

export const useSettingsStore = defineStore('settings', () => {
  const data = ref<Settings | null>(null)
  const loading = ref(false)
  const saving = ref(false)
  const error = ref<string | null>(null)
  const loaded = ref(false)

  const paused = computed(() => data.value?.paused ?? false)

  async function load(force = false): Promise<void> {
    if (loading.value) return
    if (loaded.value && !force) return
    loading.value = true
    error.value = null
    try {
      data.value = await getSettings()
      loaded.value = true
    } catch (err) {
      error.value = describeError(err)
    } finally {
      loading.value = false
    }
  }

  async function save(update: SettingsUpdate): Promise<Settings> {
    saving.value = true
    try {
      const next = await putSettings(update)
      data.value = next
      return next
    } finally {
      saving.value = false
    }
  }

  async function setPaused(paused: boolean): Promise<void> {
    const next = await save({ paused })
    data.value = next
  }

  function test(): Promise<{ outbox_id: string }> {
    return testNotification()
  }

  return { data, loading, saving, error, loaded, paused, load, save, setPaused, test }
})
