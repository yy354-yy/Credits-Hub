import { describe, expect, it } from 'vitest'
import { groupAccountsByProvider, sortAccountsByProvider } from '@/utils/accountGroups'
import type { AccountVM } from '@/utils/accountVm'

function vm(id: string, platformId: string, platformName: string, platformRegion = '国内版'): AccountVM {
  return { id, platformId, platformName, platformRegion } as AccountVM
}

describe('groupAccountsByProvider', () => {
  it('按供应商分组并保持组内顺序', () => {
    const list = [
      vm('a1', 'zhima_cn', '芝麻 Copilot CN'),
      vm('b1', 'minimax_cn', 'MiniMax Code CN'),
      vm('a2', 'zhima_cn', '芝麻 Copilot CN'),
    ]
    const groups = groupAccountsByProvider(list)
    expect(groups.map((item) => item.platformId)).toEqual(['minimax_cn', 'zhima_cn'])
    expect(groups[1].items.map((item) => item.id)).toEqual(['a1', 'a2'])
  })

  it('空列表返回空分组', () => {
    expect(groupAccountsByProvider([])).toEqual([])
  })
})

describe('sortAccountsByProvider', () => {
  it('表格视图按供应商聚拢', () => {
    const list = [
      vm('z1', 'zhima_cn', '芝麻 Copilot CN'),
      vm('m1', 'minimax_cn', 'MiniMax Code CN'),
      vm('z2', 'zhima_cn', '芝麻 Copilot CN'),
    ]
    expect(sortAccountsByProvider(list).map((item) => item.id)).toEqual(['m1', 'z1', 'z2'])
  })
})
