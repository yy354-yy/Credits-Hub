import { describe, expect, it } from 'vitest'
import {
  channelModelsFallback,
  channelModelsSourceLabel,
  channelModelsState,
  visibleGatewayChannels,
} from '@/utils/gatewayChannels'
import type { GatewayChannel } from '@/api/types'

function channel(overrides: Partial<GatewayChannel> = {}): GatewayChannel {
  return {
    channel: 'zhima',
    title: 'zhima',
    platform_id: 'zhima_cn',
    models: ['deepseek-v4.1-flash'],
    models_status: 'upstream',
    models_error: null,
    available: true,
    ...overrides,
  }
}

describe('visibleGatewayChannels', () => {
  it('展示后端返回的通道，仅防御 available=false', () => {
    const list = [
      channel({ channel: 'zhima', available: true }),
      channel({ channel: 'minimax', available: true, models_status: 'static' }),
      channel({ channel: 'broken', available: false }),
    ]
    expect(visibleGatewayChannels(list).map((item) => item.channel)).toEqual(['zhima', 'minimax'])
  })
})

describe('channelModelsState', () => {
  it('有模型且未声明不可用时为 ok', () => {
    expect(channelModelsState(channel())).toBe('ok')
  })

  it('空模型列表或 unavailable 时给出兜底文案', () => {
    const empty = channel({ models: [], models_status: 'unavailable', models_error: null })
    expect(channelModelsState(empty)).toBe('unavailable')
    expect(channelModelsFallback(empty)).toBe('暂未获取到模型列表')
    expect(channelModelsState(channel({ models: [], models_status: 'upstream' }))).toBe('unavailable')
  })

  it('models_error 作为兜底补充说明展示', () => {
    expect(
      channelModelsFallback(channel({ models: [], models_status: 'unavailable', models_error: '上游超时' })),
    ).toBe('暂未获取到模型列表（上游超时）')
  })

  it('静态/缓存模型正常展示并标注来源', () => {
    const staticChannel = channel({ models_status: 'static' })
    expect(channelModelsState(staticChannel)).toBe('ok')
    expect(channelModelsSourceLabel(staticChannel)).toBe('静态模型')
    expect(channelModelsSourceLabel(channel({ models_status: 'cached' }))).toBe('缓存模型')
    expect(channelModelsSourceLabel(channel({ models_status: 'upstream' }))).toBeNull()
  })
})
