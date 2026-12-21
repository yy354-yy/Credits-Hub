# M10-C 前端：真实授权（CLI 登录态）入口与状态展示

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`frontend/**`。不改 `backend/`、`tests/`、`qa/`、`docs/`、根文档。

## 背景（已冻结，见 `CONTRACT.md` §11）

总部已实测打通 WorkBuddy CN 真实签到：凭据来自本机 CodeBuddy CLI 登录态（`codebuddy` → `/login`），
后端新增端点 `POST /api/v1/accounts/{account_id}/authorization/cli`（CSRF 必需，`202 {validate_job_id}`），
以及 `GET /api/v1/accounts/{account_id}/authorization/status` 的新字段：
`mode`（`MOCK_TOKEN`/`SESSION_JSON`/`CLI_AUTH`）、`external_account{masked_uid,nickname}`、`expires_at`、`last_probe_result`。

## 要做的

1. 账号页「模拟授权」按钮旁（或同一操作列）增加**「读取 CLI 登录态」**入口，仅对 `platform_id=workbuddy_cn` 显示：
   - 点击调用上面的端点；成功后提示「已读取本机 CodeBuddy CLI 登录态，正在校验」并刷新列表；
   - `409 CLI_AUTH_MISSING` → 明确提示：先在本机终端运行 `codebuddy`，输入 `/login` 完成登录；
   - `409 CLI_AUTH_INVALID` / `CLI_AUTH_REJECTED` → 如实显示，不假装成功。
2. 授权方式展示：账号表「授权」列或行内说明里展示 `mode`（模拟令牌 / 浏览器会话 / CLI 登录态）与脱敏外部账号；`expires_at` 到期前给出提示文案。
3. 弹窗文案保持「这是模拟授权，不是真实平台登录」仅用于模拟通道；CLI 通道文案改为「读取本机官方 CLI 已完成的登录态，不接触密码与验证码」。
4. 不新增任何外链跳转；不缓存 token；不展示任何凭据值。
5. 响应式：390 宽不得横向溢出。

## 验证与回报

- `cd frontend && npm run build`（含 vue-tsc）与 `npm run test` 全绿，重建 `dist/`。
- 回报改动文件、双宽度结论、后端未就绪时的降级行为（端点 404/409 时不得崩）。
- 只回报给额度总控。
