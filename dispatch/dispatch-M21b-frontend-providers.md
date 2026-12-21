# M21 前端：三个新供应商的登录与账号界面

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`frontend/**`（`src/api/**` 也归你）。不改后端/qa/docs/根文档；不装新依赖除非必要（需要就说明理由）。
**先读 `dispatch/M21-provider-contract.md`。** 后端不一定已实现完，按契约里的字段写，后端就绪后联调。

## 要做

1. 平台登录入口按 `GET /platforms` 的 `login_methods` 渲染，不硬编码：
   - `QR`：沿用现有 WorkBuddy 扫码抽屉（不要回退）。
   - `DEVICE_CODE`（TRAE）：展示验证码 `user_code`（大号等宽、可一键复制）+ `verify_url` 按钮「打开授权页」；轮询会话状态；过期可「重新获取」。
   - `PAT`（Qoder）：密码框 + 「校验并添加」；错误直接显示 `safe_reason`（如「令牌无效或已过期」），不要把框清空。
   - `IMPORT`（MiniMax）：文本域粘贴 JSON + 文件选择；前端不解析，原样提交；成功/失败都要有明确反馈。
2. 平台详情/账号列表：未接入平台（`capabilities=[]`）显示「尚未接入」，按钮禁用，不能点出 422。
3. 会话状态机完整：PENDING（带倒计时）/AUTHORIZED/EXPIRED/FAILED/CANCELED；关闭抽屉要确认、取消后不建账号。
4. 所有请求有 loading 态，按钮在请求期间禁用（防连点重复建任务）；错误用 `safe_reason` 人话，不显示英文码。
5. 签到/查余额按钮按平台能力显示/隐藏；没有 `BALANCE_READ` 的平台不显示余额。

## 质量门槛

- `npm run build` 通过；`npx vitest run` 全绿（当前 95 条），新增组件要有测试。
- 禁止任何 mock/模拟开关/假数据；`grep -r "VITE_ENABLE_SIM\|src/mock\|SIMULATION" src` 必须为空。
- 窄屏（375/768）不横向滚动，抽屉不遮导航。

## 回报

改的文件、build/vitest 数字、每个平台登录流程的截图或 DOM 证据、以及契约里说不清而你需要我裁定的点。
