import type { AccountVM } from './accountVm'

export interface AccountProviderGroup {
  platformId: string
  platformName: string
  platformRegion: string
  items: AccountVM[]
}

/**
 * 账号管理卡片视图按供应商分组：同供应商的账号放在同一组里，
 * 组按照供应商名称排序，组内保持后端返回顺序，避免整页卡片平铺难以查找。
 */
export function groupAccountsByProvider(accounts: AccountVM[]): AccountProviderGroup[] {
  const groups = new Map<string, AccountProviderGroup>()
  for (const account of accounts) {
    let group = groups.get(account.platformId)
    if (!group) {
      group = {
        platformId: account.platformId,
        platformName: account.platformName,
        platformRegion: account.platformRegion,
        items: [],
      }
      groups.set(account.platformId, group)
    }
    group.items.push(account)
  }
  return [...groups.values()].sort(
    (a, b) =>
      a.platformId.localeCompare(b.platformId) ||
      a.platformName.localeCompare(b.platformName),
  )
}

/** 表格视图同样按供应商聚拢，组内保持原有顺序。 */
export function sortAccountsByProvider(accounts: AccountVM[]): AccountVM[] {
  return groupAccountsByProvider(accounts).flatMap((group) => group.items)
}
