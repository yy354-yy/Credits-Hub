# 返工 R3：模拟授权入口不可发现

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`frontend/**`。不改 `backend/`、`tests/`、`qa/`、`docs/`、`CONTRACT.md`、根文档，不部署、不推送、不外发。

## 现象（业主本机实测反馈）

业主新建账号后想授权，反馈「没有授权的入口」。实际入口在 `AccountsView.vue` 每行操作列的「更多」`<details>` 下拉里（校验授权 / 模拟授权 / 撤销授权）。对 `auth_status=UNCONFIGURED` 的账号，用户看不到任何显式授权按钮，只能靠猜下拉，实际卡住。

## 要求

1. 账号表操作列：对 `auth_status === 'UNCONFIGURED'` 的账号，直接显示「模拟授权」按钮（复用现有 `AuthTokenDialog` 与 `openAuth()`），点击后行为与「更多 → 模拟授权」一致。
2. 「更多」菜单保留其余操作；已授权账号的「模拟授权」（重新授权）可以继续留在菜单内。
3. 新建账号成功后的提示（`NewAccountDialog.vue`）与账号页提示条，补上明确顺序：**先打开该行「启用」开关，再点「模拟授权」**；并说明「校验任务若长时间排队，通常是账号未启用」。
4. 不改 API、不改字段、不改状态枚举；不引入外网资源；保持现有令牌一次性录入、明文不保留的行为。
5. 响应式：390 宽下新增按钮不得撑出横向溢出（现有 `.table-wrap` 容器内横滚要保持）。

## 验证与回报

- `cd frontend && npm run build`（含 vue-tsc）与 `npm run test`（当前基线 44 passed）全绿，回报真实输出。
- 回报改动文件、`dist/` 是否重建、以及 1440/390 两个宽度下账号页的按钮可见性结论（可截图或 DOM 断言）。
- 只回报给额度总控；未测项写进 `frontend/REPORT.md` 追加小节。
