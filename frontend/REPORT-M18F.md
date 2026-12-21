# M18-F 删除模拟模式，只走真实接口

日期：2026-12-17

## 删除清单

- `src/mock/**`：整目录删除。
- `tests/mock.spec.ts`：删除依赖产品 mock 的用例。
- `src/components/AuthTokenDialog.vue`：旧一次性令牌/模拟令牌组件删除。
- `src/env.d.ts`：移除 `VITE_API_MOCK`、`VITE_ENABLE_SIM` 声明。
- `.env.example`：移除两个模拟环境变量示例。
- `src/main.ts`：移除运行时动态挂载 mock。
- `src/api/types.ts`：`JobMode` 只保留 `LIVE`；删除 `AuthMode`、`AuthorizationStart`、`AuthorizationTokenResponse`、`CliAuthorizationResponse`、`ModeSupport` 与账号 `mode_support`。
- `src/api/endpoints.ts`：删除一次性令牌与 CLI 授权请求；`postCheckin` / `postBalance` 只接收账号 ID，内部固定 `mode: 'LIVE'`。
- `src/utils/status.ts`：删除 `MODE_LABEL`、`modeLabel`（演练）、`AUTH_MODE_LABEL`、`MOCK_TOKEN` 展示分支和 `allowSim` 参数。
- `src/utils/statusMap.ts`：删除 `PARTIAL`/`DISABLED` 可用性；未接入平台统一 `NOT_IMPLEMENTED`，文案统一为「尚未接入」。
- `src/utils/accountVm.ts`：删除 `taskMode`；未接入平台不可添加、登录、签到、查余额。
- `src/composables/useAccountActions.ts`：删除 `taskModeFor`，单账号/批量任务固定真实模式。
- `src/views/OverviewView.vue`、`RecordsView.vue`、`AccountsView.vue`、`ProviderDetailView.vue`：移除模拟任务分支与「模拟演练」确认文案；总览只统计真实接入平台。
- `src/components/accounts/AccountCreateDrawer.vue`：未接入平台选项禁用，创建账号/创建登录会话均有真实接入守卫。
- `src/components/providers/ProviderCard.vue`：未接入平台不显示「仅查询」，签到列显示「—」。
- `src/views/providers/ProviderCatalogView.vue`、`ProviderDetailView.vue`：移除演示开关；未接入平台不展示后端原始「仅模拟」原因，统一为「尚未接入真实接口」。
- `src/components/AppTopbar.vue`、`LoginView.vue`、`SettingsView.vue`、`TaskDrawer.vue`：删除「演示数据」「本地自测」「运行方式」等模拟相关界面与样式。

## 行为结果

- 签到、余额请求体固定为 `mode: 'LIVE'`，调用方无法传模式。
- 后端 `live_enabled != true` 或 `manual_only` 的平台：显示「尚未接入」，添加账号、登录、签到、余额按钮禁用，不会生成余额或任务。
- 无凭据账号显示「未授权，请登录」，仍可从该账号进入真实登录授权流程。
- 未接入平台的详情页不再展示后端返回的「仅模拟」原因。
- 未改动 QR 登录、§12 会话状态、CSRF、刷新恢复等既有真实链路。

## 验证

- `npm run build`：通过（vue-tsc + vite build）。
- `npm run test`：11 个测试文件、95 个用例全部通过；新增 `tests/endpoints.spec.ts` 用 fetch 桩断言签到/余额请求体包含 `"mode":"LIVE"`。
- 残留检查（大小写敏感）：`VITE_API_MOCK|VITE_ENABLE_SIM|SIMULATION|src/mock` 在 `frontend/src` 为空。
- 更宽检查：`mock|simulation|模拟|演练|演示|VITE_` 在 `frontend/src` 为空。
- 真实页面：登录真实后端（`admin`），账号页仅 2 个 WorkBuddy CN 账号；截图 `frontend/evidence/M18F-workbuddy-accounts.png`。
- 未执行真实签到写入；截图仅做余额/账号只读展示。
- 未接入平台运行时核对：MiniMax Code CN 显示「尚未接入」，刷新余额与添加账号按钮均 disabled，页面无「仅模拟」文案。
