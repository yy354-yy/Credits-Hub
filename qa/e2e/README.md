# qa/e2e｜Playwright 用例（待前端/后端就位）

依赖与配置在 `qa/package.json`、`qa/playwright.config.ts`，**不修改 frontend 依赖**。

## 计划用例（对应 T24/A07）

1. `login.spec.ts`：未登录跳 `/login`；错误口令统一 401 提示；登录后落到总览；CSRF 生效；登出后 401。
2. `pages.spec.ts`：六页导航可达（`/`、`/accounts`、`/balances`、`/schedule`、`/runs`、`/settings`），四尺寸无横向溢出/遮挡，侧栏移动端抽屉可用。
3. `states.spec.ts`：状态映射图标+中文（SUCCESS/ALREADY/INELIGIBLE/INACTIVE/AUTH_REQUIRED/WAIT_WINDOW/NEEDS_HUMAN/RECONCILE/DRIFT/FAILED/RETRY_WAIT/EXPIRED/CANCELLED/QUEUED/RUNNING）；模拟标识常驻；余额 null 显示 `—`；stale 灰显+时间。
4. `jobs.spec.ts`：点击立即签到返回 202，不立即 toast 成功；轮询到终态才给结论；页面隐藏停止轮询（`visibilitychange`）；取消仅对 QUEUED 语义正确。
5. `errors.spec.ts`：空数据、加载 skeleton、401、429/5xx 不自动重试、错误可重试；无控制台错误（收集 `console`/`pageerror`）。

## 截图约定

`qa/screenshots/<project>-<page>.png`，project 名为 `desktop-1920`、`desktop-1440`、`tablet-1024`、`mobile-390` 之一，例如 `desktop-1440-runs.png`。用例内显式 `page.screenshot({ fullPage: true })`，失败另保留 trace。

## 当前阻塞

- 前端页面尚未交付完整；
- 未执行 `npm ci` / `playwright install`（本轮禁止联网）；
- 后端未就位，登录/202→终态无法联调。

因此本目录**暂不放占位测试**，避免 `npm test` 以“0 用例/跳过”冒充通过。
