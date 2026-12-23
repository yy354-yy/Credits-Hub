import type { GatewayChannel } from '@/api/types'

/** 网关通道展示名；与后端 channel / Key.channels 的取值保持一致。 */
export const GATEWAY_CHANNEL_NAMES: Record<string, string> = {
  workbuddy: 'WorkBuddy 国内版',
  workbuddy_intl: 'WorkBuddy 国际版',
  minimax: 'MiniMax',
  zhima: '芝麻',
  traecode: 'TRAE 代码版',
  traework: 'TRAE 工作版',
}

export function gatewayChannelLabel(channel: string, fallback?: string | null): string {
  return GATEWAY_CHANNEL_NAMES[channel] ?? fallback ?? channel
}

/**
 * 通道状态页只展示可用通道。
 * 最终契约：GET /gateway/channels 后端已过滤为「可代理且可用」，前端展示全部返回项；
 * 这里只对显式 available=false 做防御性过滤，兼容旧响应。
 */
export function visibleGatewayChannels(channels: GatewayChannel[]): GatewayChannel[] {
  return channels.filter((channel) => channel.available !== false)
}

export type ChannelModelsState = 'ok' | 'unavailable'

/** 模型列表拿不到（models 为空或后端 models_status=unavailable）时走兜底文案。 */
export function channelModelsState(channel: GatewayChannel): ChannelModelsState {
  if (channel.models_status === 'unavailable') return 'unavailable'
  return channel.models.length > 0 ? 'ok' : 'unavailable'
}

export function channelModelsFallback(channel: GatewayChannel): string {
  const reason = channel.models_error?.trim()
  return reason ? `暂未获取到模型列表（${reason}）` : '暂未获取到模型列表'
}

/** 模型来源标注：上游实时/缓存/静态；上游或未知来源不额外标注。 */
export function channelModelsSourceLabel(channel: GatewayChannel): string | null {
  if (channel.models_status === 'static') return '静态模型'
  if (channel.models_status === 'cached') return '缓存模型'
  return null
}
