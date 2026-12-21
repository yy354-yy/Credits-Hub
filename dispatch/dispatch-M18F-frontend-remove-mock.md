# M18-F 前端：移除全部模拟模式与 mock 数据，只走真实接口

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`frontend/**`。不改后端、qa、docs、根文档、CONTRACT。

业主明确指令（2026-12-17）：所有模拟代码不要了，全部接真实接口。

## 必须删除

1. `frontend/src/mock/**` 整个目录（含 mock 数据、mock handlers、SIMULATION 造数）。
2. `VITE_API_MOCK`、`VITE_ENABLE_SIM` 环境开关与 `env.d.ts` 声明；`main.ts` 里的 mock 挂载分支。
3. `JobMode` 中的 `SIMULATION`（类型、`endpoints.ts` 默认参数、`useAccountActions.ts` 的 `taskModeFor` 与 362 行分支、`accountVm.ts` 的 `taskMode`）。
4. `utils/status.ts` 里「演练」标签与 MOCK_TOKEN 相关展示分支。
5. 任何「模拟/演练/演示数据」用户可见文案。

## 必须改成

- 触发签到/余额一律 `mode: 'LIVE'`。
- 平台列表：只有真实接入的平台（当前为 WorkBuddy CN）显示为可用；其余平台显示「尚未接入」且禁用触发，不伪造余额/任务。
- 账号无有效凭据：显示「未授权，请登录」，引导扫码授权抽屉。
- 测试：删除依赖 mock 的用例；需要数据的测试用 fetch/axios stub 桩真实响应（不是产品 mock 目录）。

## 验证

`cd frontend && npm run build && npm run test` 全绿；`grep -rn "VITE_API_MOCK\|VITE_ENABLE_SIM\|SIMULATION\|src/mock" frontend/src` 应为空。回报：删除清单、构建与用例数字、残留 grep、以及 WorkBuddy 账号页真实数据的一次截图说明（不要触发真实签到写操作，余额查询可以）。
