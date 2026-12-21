# M21g 前端：MiniMax 设备码登录面板（DEVICE_CODE）

日期：2026-12-17　范围：仅 `frontend/`（未改 backend/、qa/、data/）

## 实现

- `src/components/accounts/DeviceCodeBox.vue`：设备码大号等宽展示 + 「复制设备码」；「打开 MiniMax 授权页」按钮只渲染 https `auth_url`（组件内再次 `safeAuthUrl`），`target=_blank`、`rel="noopener noreferrer"`；文案「在打开的页面确认授权后，这里会自动完成，不需要回来粘贴任何东西。」；PENDING 时显示「取消登录」，过期/失败显示「重新获取授权码」。
- `src/components/accounts/AccountCreateDrawer.vue`：
  - DEVICE_CODE 优先使用 `auth_url`，兼容旧 `verify_url`；倒计时仍只来自 `expires_at`，轮询间隔用 `poll_after_ms`（1–10s 夹取）。
  - PENDING 显式取消：`DELETE /auth/sessions/{id}`；204 或 409 都按已取消处理且不关闭抽屉，其它错误保留提示并停留在等待态。
  - AUTHORIZED：显示后端返回的账号 label，刷新账号列表/状态并新增 `platforms.load(true)` 刷新供应商详情。
  - EXPIRED/CANCELED 为中性提示；FAILED 展示 `safe_reason` 中文并给重试。
  - 请求体按契约：`{platform_id, region, method}`，空 payload 不再提交；PAT/IMPORT 仍带 `payload`。
- `src/utils/loginMethods.ts`：DEVICE_CODE 中文名「设备码授权」、重启文案「重新获取授权码」；`supportedLoginMethods` 保持后端顺序，MiniMax `["DEVICE_CODE","IMPORT"]` 时 DEVICE_CODE 为默认第一项（供应商详情页据此渲染）。
- `src/utils/authSession.ts`：新增 `terminalSessionView`，覆盖 PENDING/AUTHORIZED/FAILED/CANCELED/EXPIRED 的 label、tone、message、canRetry。

## 验证

- `npx vitest run`：15 文件 **151 passed**（新增/更新 DEVICE_CODE 面板 3 条、四态 1 条、顺序与文案断言）。
- `npm run build`：通过（vue-tsc + vite build）。
- 真实后端联调未做：按总控要求等后端合并后拉真实响应核对（重点：`auth_url` 字段名、`poll_after_ms`、FAILED 的 `safe_reason`、取消 409）。
