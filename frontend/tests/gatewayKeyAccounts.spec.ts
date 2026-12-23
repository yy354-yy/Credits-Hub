import { describe, expect, it } from 'vitest'
import {
  accountStatusHint,
  dedupeIds,
  groupGatewayAccounts,
  invalidSelectedAccountIds,
  keyAccountIds,
  parseGatewayKeyChannels,
  resolveKeyAccounts,
} from '@/utils/gatewayKeyAccounts'
import type { GatewayKeyAccount } from '@/api/types'

function account(overrides: Partial<GatewayKeyAccount> = {}): GatewayKeyAccount {
  return {
    id: 'acct-1',
    label: '主账号',
    platform_id: 'minimax_cn',
    channel: 'minimax',
    owner_user_id: 1,
    shared: false,
    enabled: 1,
    auth_status: 'VALID',
    ...overrides,
  }
}

describe('Key 通道与账号解析', () => {
  it('通道字符串按逗号拆分、去空白去重', () => {
    expect(parseGatewayKeyChannels(' minimax, traecode ,,minimax ')).toEqual(['minimax', 'traecode'])
    expect(parseGatewayKeyChannels('')).toEqual([])
  })

  it('account_ids 缺省/空数组都按空处理（= 全部账号），并去重保序', () => {
    expect(keyAccountIds({})).toEqual([])
    expect(keyAccountIds({ account_ids: [] })).toEqual([])
    expect(keyAccountIds({ account_ids: ['b', 'a', 'b'] })).toEqual(['b', 'a'])
    expect(dedupeIds(['a', ' a ', '', 'b'])).toEqual(['a', 'b'])
  })
})

describe('groupGatewayAccounts', () => {
  it('按渠道顺序分组，渠道内再按 platform_id 分供应商，账号按 label 排序', () => {
    const groups = groupGatewayAccounts(
      [
        account({ id: 'm2', label: 'B 账号', channel: 'minimax', platform_id: 'minimax_cn' }),
        account({ id: 'm1', label: 'A 账号', channel: 'minimax', platform_id: 'minimax_cn' }),
        account({ id: 't1', label: 'TRAE 账号', channel: 'traecode', platform_id: 'trae_cn' }),
      ],
      ['traecode', 'minimax', 'zhima'],
    )
    expect(groups.map((group) => group.channel)).toEqual(['traecode', 'minimax', 'zhima'])
    expect(groups[0].label).toBe('TRAE 代码版')
    expect(groups[0].platforms.map((platform) => platform.platformId)).toEqual(['trae_cn'])
    expect(groups[1].platforms[0].accounts.map((item) => item.id)).toEqual(['m1', 'm2'])
    // 所选渠道下没有账号时保留空分组，供界面提示
    expect(groups[2].platforms).toEqual([])
  })

  it('忽略不在所选渠道内的账号（防御后端未过滤）', () => {
    const groups = groupGatewayAccounts(
      [
        account({ id: 'm1', channel: 'minimax' }),
        account({ id: 'w1', channel: 'workbuddy', platform_id: 'workbuddy_cn' }),
      ],
      ['minimax'],
    )
    expect(groups).toHaveLength(1)
    expect(groups[0].platforms[0].accounts.map((item) => item.id)).toEqual(['m1'])
  })

  it('未传 channels 时按账号自身渠道分组', () => {
    const groups = groupGatewayAccounts(
      [
        account({ id: 'm1', channel: 'minimax' }),
        account({ id: 'z1', channel: 'zhima', platform_id: 'zhima_cn' }),
      ],
      [],
    )
    expect(groups.map((group) => group.channel)).toEqual(['minimax', 'zhima'])
  })
})

describe('resolveKeyAccounts', () => {
  const directory = {
    'acct-1': account({ id: 'acct-1', label: '主账号' }),
    'acct-2': account({ id: 'acct-2', label: '备用账号', channel: 'zhima', platform_id: 'zhima_cn' }),
  }

  it('空数组表示全部账号', () => {
    const resolved = resolveKeyAccounts([], directory)
    expect(resolved.all).toBe(true)
    expect(resolved.entries).toEqual([])
    expect(resolved.labels).toEqual([])
  })

  it('按 id 匹配 label，查不到的标记失效并保留 id', () => {
    const resolved = resolveKeyAccounts(['acct-2', 'ghost'], directory)
    expect(resolved.all).toBe(false)
    expect(resolved.labels).toEqual(['备用账号', 'ghost'])
    expect(resolved.missingIds).toEqual(['ghost'])
    expect(resolved.entries.find((entry) => entry.id === 'ghost')?.missing).toBe(true)
  })
})

describe('invalidSelectedAccountIds 与账号状态', () => {
  it('识别失效或不属于当前渠道的已选账号', () => {
    const accounts = [account({ id: 'acct-1' }), account({ id: 'acct-2' })]
    expect(invalidSelectedAccountIds(['acct-1', 'ghost', 'acct-2'], accounts)).toEqual(['ghost'])
    expect(invalidSelectedAccountIds([], accounts)).toEqual([])
  })

  it('停用账号、非 VALID 授权给出提示；正常账号不提示', () => {
    expect(accountStatusHint(account())).toBeNull()
    expect(accountStatusHint(account({ enabled: 0 }))).toBe('已停用')
    expect(accountStatusHint(account({ enabled: false }))).toBe('已停用')
    expect(accountStatusHint(account({ auth_status: 'EXPIRED' }))).toBe('EXPIRED')
  })
})
