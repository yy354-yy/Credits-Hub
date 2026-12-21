/**
 * PAT 类平台的「去哪儿拿令牌」向导。
 *
 * Qoder 的个人访问令牌不在 API 文档里，而在账号后台的「服务集成」页
 * （业主 2026-12-18 实测：https://qoder.cn/account/integrations ，未登录会 302 到登录页）。
 * 所以这里按平台给一串可照做的步骤 + 一个跳转按钮，别让人自己猜路径。
 */
export interface PatGuide {
  /** 官方页面的 https 地址；没核实过的平台留 null，只给步骤。 */
  url: string | null
  openLabel: string
  steps: string[]
}

const QODER_CN_STEPS = [
  '用要接管的那个 Qoder 账号登录 qoder.cn（没登录会先跳到登录页）。',
  '进「账号 → 服务集成」，也就是下面的按钮打开的那个页面。',
  '点「创建个人访问令牌」，起个能认出来的名字，例如 AICreditsHub。',
  '复制生成的令牌（通常只显示一次），粘到下面的输入框。',
]

const QODER_INTL_STEPS = [
  '登录 Qoder 账号后台（国际版站点）。',
  '在账号设置里找「Integrations / 服务集成」页面。',
  '创建 Personal Access Token，复制后粘到下面的输入框。',
  '国际版页面地址没有核实过，所以这里不给跳转链接，避免指到国内站。',
]

export function patGuideFor(platformId: string | null | undefined): PatGuide | null {
  if (platformId === 'qoder_cn') {
    return {
      url: 'https://qoder.cn/account/integrations',
      openLabel: '打开 Qoder 服务集成页',
      steps: QODER_CN_STEPS,
    }
  }
  if (platformId === 'qoder_intl') {
    return { url: null, openLabel: '', steps: QODER_INTL_STEPS }
  }
  return null
}
