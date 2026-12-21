import { defineConfig } from '@playwright/test';

/**
 * AI Credits Hub 验收 E2E 配置（只属于 qa/，不修改 frontend 依赖）。
 *
 * 前置（当前未执行，需等后端/前端就位且允许安装依赖）：
 *   cd qa
 *   npm ci                 # 首次需网络，本轮派单禁止联网，尚未执行
 *   npx playwright install chromium
 *   npm test               # 需要后端已在 QA_BASE_URL 运行
 *
 * 运行口径：
 *   - baseURL 默认 http://127.0.0.1:8080（后端挂载静态资源）；
 *     也可用 QA_BASE_URL=http://127.0.0.1:5173 对 Vite 开发服务器跑。
 *   - 单管理员、有状态后端：fullyParallel=false，workers=1，避免互相干扰。
 *   - 四尺寸按 CONTRACT §9 / docs/07 §5：1920、1440、1024、390。
 *   - 截图统一落在 qa/screenshots/（由用例显式截图），失败保留 trace。
 */
const baseURL = process.env.QA_BASE_URL || 'http://127.0.0.1:8080';

export default defineConfig({
  testDir: './e2e',
  outputDir: './test-results',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [
    ['list'],
    ['html', { outputFolder: './playwright-report', open: 'never' }],
    ['json', { outputFile: './logs/playwright-report.json' }],
  ],
  use: {
    baseURL,
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
    actionTimeout: 10_000,
    navigationTimeout: 20_000,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
    ignoreHTTPSErrors: false,
  },
  projects: [
    { name: 'desktop-1920', use: { viewport: { width: 1920, height: 1080 } } },
    { name: 'desktop-1440', use: { viewport: { width: 1440, height: 900 } } },
    { name: 'tablet-1024', use: { viewport: { width: 1024, height: 768 } } },
    { name: 'mobile-390', use: { viewport: { width: 390, height: 844 } } },
  ],
});
