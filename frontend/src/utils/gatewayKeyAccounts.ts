import type { GatewayKey, GatewayKeyAccount } from '@/api/types'
import { gatewayChannelLabel } from './gatewayChannels'

/** 去掉空项并保持首次出现顺序。 */
export function dedupeIds(ids: readonly string[] | null | undefined): string[] {
  const seen = new Set<string>()
  const out: string[] = []
  for (const raw of ids ?? []) {
    const id = String(raw ?? '').trim()
    if (!id || seen.has(id)) continue
    seen.add(id)
    out.push(id)
  }
  return out
}

/** Key.channels 是逗号分隔字符串；空串/空数组表示全部通道。 */
export function parseGatewayKeyChannels(channels: string | null | undefined): string[] {
  return dedupeIds((channels ?? '').split(','))
}

/** Key.account_ids 缺省（旧后端）按空数组 = 全部账号处理。 */
export function keyAccountIds(key: Pick<GatewayKey, 'account_ids'>): string[] {
  return Array.isArray(key.account_ids) ? dedupeIds(key.account_ids) : []
}

export interface GatewayAccountPlatformGroup {
  platformId: string
  accounts: GatewayKeyAccount[]
}

export interface GatewayAccountChannelGroup {
  channel: string
  label: string
  platforms: GatewayAccountPlatformGroup[]
}

/**
 * 按渠道分组、渠道内再按供应商（platform_id）分组。
 * 传入 channels 时按该顺序输出（没有账号的渠道也保留空分组，方便界面提示）；
 * 后端理论上已按 channels 过滤，这里仍做一层防御，避免串渠道。
 */
export function groupGatewayAccounts(
  accounts: readonly GatewayKeyAccount[],
  channels: readonly string[],
): GatewayAccountChannelGroup[] {
  const order = dedupeIds(channels)
  const allowed = order.length ? new Set(order) : null
  const byChannel = new Map<string, GatewayKeyAccount[]>()
  const extraChannels: string[] = []

  for (const account of accounts) {
    if (!account || !account.id) continue
    const channel = account.channel || ''
    if (allowed && !allowed.has(channel)) continue
    if (!byChannel.has(channel)) {
      byChannel.set(channel, [])
      if (!order.includes(channel)) extraChannels.push(channel)
    }
    byChannel.get(channel)!.push(account)
  }

  const channelsOut = order.length ? order : extraChannels
  return channelsOut.map((channel) => {
    const list = [...(byChannel.get(channel) ?? [])].sort((a, b) =>
      (a.label || a.id).localeCompare(b.label || b.id, 'zh-CN'),
    )
    const platformBuckets = new Map<string, GatewayKeyAccount[]>()
    for (const account of list) {
      const platformId = account.platform_id || ''
      if (!platformBuckets.has(platformId)) platformBuckets.set(platformId, [])
      platformBuckets.get(platformId)!.push(account)
    }
    return {
      channel,
      label: gatewayChannelLabel(channel),
      platforms: [...platformBuckets.entries()].map(([platformId, platformAccounts]) => ({
        platformId,
        accounts: platformAccounts,
      })),
    }
  })
}

export interface ResolvedGatewayKeyAccount {
  id: string
  label: string | null
  missing: boolean
}

export interface ResolvedGatewayKeyAccounts {
  /** true = 未指定账号（空数组）=> 全部账号 */
  all: boolean
  entries: ResolvedGatewayKeyAccount[]
  labels: string[]
  missingIds: string[]
}

/** 把 Key.account_ids 解析成可展示的账号 label；查不到的标记为失效（missing）。 */
export function resolveKeyAccounts(
  accountIds: readonly string[] | null | undefined,
  accountsById: Readonly<Record<string, GatewayKeyAccount | undefined>>,
): ResolvedGatewayKeyAccounts {
  const ids = dedupeIds(accountIds)
  if (ids.length === 0) {
    return { all: true, entries: [], labels: [], missingIds: [] }
  }
  const entries: ResolvedGatewayKeyAccount[] = ids.map((id) => {
    const account = accountsById[id]
    return {
      id,
      label: account?.label?.trim() || (account ? account.id : null),
      missing: !account,
    }
  })
  return {
    all: false,
    entries,
    labels: entries.map((entry) => entry.label ?? entry.id),
    missingIds: entries.filter((entry) => entry.missing).map((entry) => entry.id),
  }
}

/** 账号自身状态提示（停用/授权非 VALID）；正常返回 null。 */
export function accountStatusHint(account: GatewayKeyAccount): string | null {
  if (account.enabled === 0 || account.enabled === false) return '已停用'
  const status = String(account.auth_status ?? '').trim()
  if (!status) return null
  const upper = status.toUpperCase()
  if (upper === 'VALID' || upper === 'OK' || upper === 'ACTIVE') return null
  return status
}

/** 已选账号里不在当前可选列表中的 id（失效/不属于所选渠道）。 */
export function invalidSelectedAccountIds(
  selectedIds: readonly string[] | null | undefined,
  accounts: readonly GatewayKeyAccount[],
): string[] {
  const known = new Set(accounts.map((account) => account.id))
  return dedupeIds(selectedIds).filter((id) => !known.has(id))
}
