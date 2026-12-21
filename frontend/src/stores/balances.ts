import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { getBalances } from '@/api/endpoints'
import { describeError } from '@/utils/status'
import type { BalanceView } from '@/api/types'

/** 账号余额快照：账号行与记录页额度历史共用。 */
export const useBalancesStore = defineStore('balances', () => {
  const items = ref<BalanceView[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  const loaded = ref(false)

  const byAccount = computed(() => {
    const map = new Map<string, BalanceView>()
    for (const item of items.value) map.set(item.account_id, item)
    return map
  })

  async function load(force = false): Promise<void> {
    if (loading.value) return
    if (loaded.value && !force) return
    loading.value = true
    error.value = null
    try {
      const data = await getBalances()
      items.value = data.items
      loaded.value = true
    } catch (err) {
      error.value = describeError(err)
    } finally {
      loading.value = false
    }
  }

  function replace(balance: BalanceView): void {
    const index = items.value.findIndex((item) => item.account_id === balance.account_id)
    if (index >= 0) {
      items.value = items.value.map((item) => (item.account_id === balance.account_id ? balance : item))
    } else {
      items.value = [...items.value, balance]
    }
  }

  return { items, loading, error, loaded, byAccount, load, replace }
})
