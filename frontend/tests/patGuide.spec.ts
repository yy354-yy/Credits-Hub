import { describe, expect, it } from 'vitest'
import { patGuideFor } from '../src/utils/patGuide'

describe('patGuideFor', () => {
  it('Qoder CN 给出官方服务集成页和创建令牌的步骤', () => {
    const guide = patGuideFor('qoder_cn')
    expect(guide).not.toBeNull()
    expect(guide!.url).toBe('https://qoder.cn/account/integrations')
    expect(guide!.openLabel).toContain('Qoder')
    expect(guide!.steps.length).toBeGreaterThanOrEqual(3)
    const text = guide!.steps.join(' ')
    expect(text).toContain('服务集成')
    expect(text).toContain('个人访问令牌')
  })

  it('Qoder 国际版只给步骤，不给没核实过的链接', () => {
    const guide = patGuideFor('qoder_intl')
    expect(guide).not.toBeNull()
    expect(guide!.url).toBeNull()
    expect(guide!.steps.join(' ')).toContain('Integrations')
  })

  it('其他平台没有 PAT 向导', () => {
    expect(patGuideFor('minimax_cn')).toBeNull()
    expect(patGuideFor('trae_cn')).toBeNull()
    expect(patGuideFor(null)).toBeNull()
    expect(patGuideFor(undefined)).toBeNull()
  })
})
