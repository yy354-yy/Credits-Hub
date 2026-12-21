import { defineStore } from 'pinia'
import { ref } from 'vue'
import {
  createAccount,
  deleteAccount,
  getAccounts,
  getAuthorizationStatus,
  getSchedule,
  patchAccount,
} from '@/api/endpoints'
import { describeError } from '@/utils/status'
import type { Account, AuthorizationStatus, Schedule } from '@/api/types'

export const useAccountsStore = defineStore('accounts', () => {
  const items = ref<Account[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  const loaded = ref(false)
  /**
   * 授权方式/到期信息（CONTRACT §11.2）。后端未升级时状态端点 404：
   * 这里静默降级为“无附加信息”，不让账号页报错或崩溃。
   */
  const statuses = ref<Record<string, AuthorizationStatus>>({})
  const statusesUnavailable = ref(false)
  const statusLoading = ref(false)
  /** 单账号调度：账号卡片/表格的“自动签到”列，详情页与全局页共用。 */
  const schedules = ref<Record<string, Schedule>>({})
  const scheduleLoading = ref<string[]>([])

  async function load(force = false): Promise<void> {
    if (loading.value) return
    if (loaded.value && !force) return
    loading.value = true
    error.value = null
    try {
      const all: Account[] = []
      let cursor: string | undefined
      // 列表最大 limit=100；按 cursor 取全量，避免静默漏账号
      for (let page = 0; page < 10; page += 1) {
        const data = await getAccounts({ limit: 100, cursor })
        all.push(...data.items)
        if (!data.next_cursor) break
        cursor = data.next_cursor
      }
      items.value = all
      loaded.value = true
    } catch (err) {
      error.value = describeError(err)
    } finally {
      loading.value = false
    }
  }

  /**
   * 拉取每个已配置账号的授权方式/到期信息。
   * 全量 404（后端还是 v1）时只标记为不可用，不写 error、不弹提示。
   */
  async function loadStatuses(force = false, onlyIds?: string[]): Promise<void> {
    if (statusLoading.value) return
    if (statusesUnavailable.value && !force) return
    const wanted = onlyIds ? new Set(onlyIds) : null
    const relevant = items.value.filter(
      (account) =>
        account.auth_status !== 'UNCONFIGURED' && (!wanted || wanted.has(account.id)),
    )
    if (relevant.length === 0) {
      statuses.value = {}
      statusesUnavailable.value = false
      return
    }
    statusLoading.value = true
    try {
      const results = await Promise.allSettled(
        relevant.map((account) => getAuthorizationStatus(account.id)),
      )
      const next: Record<string, AuthorizationStatus> = {}
      let missing = 0
      results.forEach((result, index) => {
        if (result.status === 'fulfilled') {
          next[relevant[index].id] = result.value
        } else if ((result.reason as { status?: number } | null)?.status === 404) {
          missing += 1
        }
      })
      statuses.value = next
      statusesUnavailable.value = missing === results.length
    } finally {
      statusLoading.value = false
    }
  }

  function replace(account: Account) {
    const index = items.value.findIndex((item) => item.id === account.id)
    if (index >= 0) {
      items.value = items.value.map((item) => (item.id === account.id ? account : item))
    } else {
      items.value = [account, ...items.value]
    }
  }

  /** 服务端分页拿到的账号并入单一事实来源；页面只保存 ID 顺序。 */
  function merge(incoming: Account[]) {
    if (incoming.length === 0) return
    const next = new Map(items.value.map((item) => [item.id, item]))
    for (const account of incoming) next.set(account.id, account)
    items.value = [...next.values()]
  }

  /** 调度没有批量端点，按当前页账号按需读取；失败保留“未知”，不猜开关。 */
  async function loadSchedules(list: Account[], force = false): Promise<void> {
    const pending = list.filter(
      (account) =>
        (force || !schedules.value[account.id]) &&
        !scheduleLoading.value.includes(account.id),
    )
    if (pending.length === 0) return
    const ids = pending.map((account) => account.id)
    scheduleLoading.value = [...scheduleLoading.value, ...ids]
    try {
      const results = await Promise.allSettled(ids.map((id) => getSchedule(id)))
      const next = { ...schedules.value }
      for (const result of results) {
        if (result.status === 'fulfilled') next[result.value.account_id] = result.value
      }
      schedules.value = next
    } finally {
      scheduleLoading.value = scheduleLoading.value.filter((id) => !ids.includes(id))
    }
  }

  function setSchedule(schedule: Schedule) {
    schedules.value = { ...schedules.value, [schedule.account_id]: schedule }
  }

  function removeLocal(id: string) {
    items.value = items.value.filter((item) => item.id !== id)
  }

  async function add(platformId: string, label: string): Promise<Account> {
    const account = await createAccount(platformId, label)
    replace(account)
    return account
  }

  async function update(
    id: string,
    patch: Partial<Pick<Account, 'label' | 'enabled' | 'live_enabled'>>,
  ): Promise<Account> {
    const account = await patchAccount(id, patch)
    replace(account)
    return account
  }

  async function archive(id: string): Promise<void> {
    await deleteAccount(id)
    removeLocal(id)
  }

  function byPlatform(platformId: string): Account[] {
    return items.value.filter((account) => account.platform_id === platformId)
  }

  function find(id: string | null | undefined): Account | null {
    if (!id) return null
    return items.value.find((account) => account.id === id) ?? null
  }

  return {
    items,
    loading,
    error,
    loaded,
    statuses,
    statusesUnavailable,
    statusLoading,
    schedules,
    scheduleLoading,
    load,
    loadStatuses,
    loadSchedules,
    setSchedule,
    replace,
    merge,
    removeLocal,
    add,
    update,
    archive,
    byPlatform,
    find,
  }
})
