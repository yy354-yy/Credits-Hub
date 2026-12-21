# M12-C 前端登录会话与余额口径报告

日期：2026-12-17
范围：仅 `frontend/**`；未改 `backend/`、`tests/`、`qa/`、`docs/`、根文档与 `dispatch/`。
依据：冻结版 CONTRACT §12（`auth/sessions`、`accounts/{id}/login`、`accounts/{id}/token/refresh`）、M12 余额口径更新、`frontend/REPORT-M12B.md`。

## 1. 交付内容

### 1.1 CONTRACT §12 登录会话
- 新增 `src/utils/authSession.ts`：会话状态元数据、区域归一化、`https` 授权地址校验、`poll_after_ms` 限幅（1000–10000ms）、过期判断、404/405 版本不支持判断、错误文案映射。
- `src/api/types.ts` 增加 `AuthSessionState / AuthSessionRegion / AuthSessionAccount / AuthSessionStart / AuthSession / TokenRefreshResponse`。
- `src/api/endpoints.ts` 增加：
  - `POST /auth/sessions`，请求体仅 `{ platform_id, region }`。
  - `GET /auth/sessions/{id}`。
  - `DELETE /auth/sessions/{id}`。
  - `POST /accounts/{id}/login`。
  - `POST /accounts/{id}/token/refresh`。
- 重写 `src/components/accounts/AccountCreateDrawer.vue` 的授权流程：
  - 「创建并登录」先建会话，`AUTHORIZED` 后才把后端返回的账号加入列表；不再预创建账号再补授权。
  - 昵称可选，授权成功后用 `PATCH /accounts/{id}` 更新；失败不回滚已由后端建立的账号。
  - 已有账号「重新授权 / 登录」走 `POST /accounts/{id}/login`，复用同一抽屉与轮询逻辑。
  - 只展示后端返回的官方授权地址：本地生成二维码、完整链接、复制与「在浏览器打开」；明确提示「页面提示无法访问 127.0.0.1 是正常的」。不嵌 iframe、不渲染未校验 URL、不接触 Token。
  - `PENDING` 使用后端 `poll_after_ms` 轮询；终态 `AUTHORIZED / EXPIRED / FAILED / CANCELED` 停止轮询。
  - `AUTHORIZED` 显示「已登录」，刷新账号与认证状态，短暂停留后自动关闭；授权成功不自动签到、不自动启用。
  - `PENDING` 关闭时提示「继续等待 / 取消登录」；取消或关闭会 `DELETE` 会话，不创建账号。
  - 超时显示「登录超时，请重试」；失败展示脱敏 `safe_reason`；已取消显示可重新发起。
  - 旧后端返回 404/405 时显示「登录服务未就绪」及禁用按钮，明确不会读取本机 CLI 登录态、不会创建账号、不会伪造成功，也不提供任何回落入口。
- `src/views/AccountsView.vue`、`src/views/providers/ProviderDetailView.vue`、`src/views/OverviewView.vue` 的登录/重新授权入口统一打开该抽屉；旧 CLI 登录调用已从 UI 与账号操作中移除。

### 1.2 账号行「立即续期」
- `AccountMoreMenu.vue` 对 WorkBuddy CN、`ACTIVE` 账号显示「立即续期」。
- `useAccountActions.ts` 调用 `POST /accounts/{id}/token/refresh`：成功提示新到期时间并刷新状态；409 `AUTH_REQUIRED` 提示重新登录；404/405 降级为「后端版本不支持」；不伪造续期成功。
- 自动续期仍由后端 keepalive 负责，前端只提供手动入口。

### 1.3 余额口径
- `GET /balances` 返回 `remaining=2200`、空 `buckets` 时，账号视图显示总余额「2,200」而不是「—」；只有后端真实 0 才显示 0。
- 新增单测固定该口径。

### 1.4 文案与入口收口
- 删除供应商详情「本阶段待接入」占位，改为「后端字段与入口状态」，说明 404/405 降级与安全边界。
- 登录页、账号空态、新建账号、演示令牌弹窗统一改为「官方登录会话」表述。
- 非人工平台统一使用通用登录会话入口，不再显示「授权入口待接入」。
- 新增 `qrcode` 依赖，仅在前端本地把 `auth_url` 转成 data URL 二维码，不请求外部二维码服务。
- 旧 CLI endpoint 仅保留未接线的 API 调试代码，账号页、总览、供应商详情均无入口；CDP 404 场景实测 CLI 请求 0 次。

## 2. 接口映射与状态处理

| 场景 | 请求 | 前端处理 |
| --- | --- | --- |
| 新建账号并登录 | `POST /auth/sessions` `{platform_id, region}` | `201 PENDING` 展示官方链接，按 `poll_after_ms` 轮询 |
| 等待授权 | `GET /auth/sessions/{id}` | `PENDING` 继续；`AUTHORIZED` 取 `account` 刷新并关闭；`EXPIRED/FAILED/CANCELED` 停止并提示 |
| 取消/关闭待完成 | `DELETE /auth/sessions/{id}` | 先确认，成功关闭；失败保留抽屉并提示 |
| 已有账号重新登录 | `POST /accounts/{id}/login` | 同会话状态机，不新建账号 |
| 手动续期 | `POST /accounts/{id}/token/refresh` | `200 {refreshed:true}` 刷新；`409 AUTH_REQUIRED` 提示重登 |
| 旧后端 | 404 / 405 | 「登录服务未就绪」禁用态，不启用任何 CLI 回落、不创建账号、不伪造成功 |

- 所有会话轮询可被关闭/切换账号中止，避免旧会话结果覆盖新会话。
- `safe_reason` 只做文本展示；`auth_url` 仅接受绝对 `https:` 地址。
- Token 不进入浏览器存储或页面文本，前端只保存会话 ID/状态/授权链接。

## 3. 验证

### 3.1 构建与单测
- `npm run build`：通过（`vue-tsc --noEmit` + `vite build`，191 modules）。
- `npm run test -- --run`：11 个测试文件、**102 个用例全部通过**。
- 新增 `tests/authSession.spec.ts`（8 条）：区域、URL 安全、轮询限幅、过期、404/405、409、状态文案、续期文案。
- `tests/accountVm.spec.ts` 增加空 buckets 总余额与非 WorkBuddy 通用登录入口断言。

### 3.2 真实后端
- 02:13 后端 `POST /api/v1/auth/sessions` 实测 **405** 时，真实后端降级 **6/6**：登录、空 buckets 总余额「2,200」、续期版本不支持、新建抽屉版本不支持、无「待接入」、已有账号重新登录版本不支持。
- 02:25 后复测，后端已切换到 §12：新建抽屉可发起真实会话并进入等待/取消流程，不再是 405；当前真实账号列表有 2 个 WorkBuddy CN 账号，均显示 ACTIVE，账号行「重新授权」走 `POST /accounts/{id}/login`。
- 本轮真实联调（不扫码，仅 1 个会话）：`POST /auth/sessions` 返回 **201**，`auth_url` 主机为 `copilot.tencent.com`，前端本地生成二维码并进入 PENDING；关闭抽屉先确认，`DELETE /auth/sessions/{id}` 返回 **204**；未新增账号，账号列表仍为 2 个；控制台错误与未捕获异常均为 0。
- 404/405 的「登录服务未就绪」禁用态用 CDP 网络替身单独验证（6/6），不会回落到 CLI、不会创建账号。
- 未打开官方授权页、未扫码、未提交第三方账号密码、未完成真实授权；真实成功态和「连续加两个不同账号」的最终验证需要业主扫码。

### 3.3 CONTRACT 契约替身 CDP（15/15）
用 CDP `Fetch` 在网络层返回契约响应，仅用于验证前端状态机，不写入应用假数据：
- PENDING 展示本地生成二维码、完整授权链接、复制与「在浏览器打开」，并提示 127.0.0.1 不可访问属正常；AUTHORIZED 显示「已登录」、刷新账号并自动关闭。
- 新建会话请求体只有 `{platform_id:'workbuddy_cn',region:'CN'}`；重新登录只调用账号登录端点，不提交多余请求体。
- 已有账号重新登录成功态与自动关闭。
- EXPIRED 显示「登录超时，请重试」。
- `expires_at` 到点本地立即超时（实测约 1.9s），即使后端 `poll_after_ms=10000` 也不等待下一次轮询。
- PENDING 关闭提示「继续等待 / 取消登录」。
- 取消登录实际发出 `DELETE`，且未创建账号。

本次 CDP 合计 30 项：契约替身 22（成功 8、状态 7、未就绪 6、移动端 1）+ 真实后端联调 8，全部通过。

### 3.4 响应式
- 390×844：抽屉全宽，二维码、完整链接、复制与「在浏览器打开」均无横向溢出；连续 3 次复测通过。

### 3.5 截图（`frontend/verification/m12c/`）
- `refresh-unsupported.png`
- `create-session-unsupported.png`
- `relogin-session-unsupported.png`
- `create-session-pending.png`
- `create-session-authorized.png`
- `relogin-pending.png`
- `create-session-expired.png`
- `create-session-close-prompt.png`
- `create-session-not-ready.png`
- `create-session-live-pending.png`
- `create-session-live-close-prompt.png`
- `mobile-390-pending.png`

## 4. 未联通项与边界

1. 验收期间后端已切换到 §12，并完成真实会话创建/取消联调（未扫码）；真实成功态仍需账号持有人扫码，前端契约不变。
2. 验证中 `YY-微信账号` 的手动续期曾返回 409 `AUTH_REQUIRED` 并被后端置为 `EXPIRED`；当前账号页已显示恢复为 ACTIVE。前端全程按契约提示，未伪造续期成功。
3. 未在 mock 中伪造成功登录；mock 仅保留既有能力，避免演示数据被误认为真实授权。
4. 不读取或保存第三方 Token/Cookie；不嵌入 iframe；不自动打开弹窗，官方授权链接由用户点击或复制。
5. 授权成功只刷新账号与状态，不自动签到、不自动查询余额、不自动启用。
6. 平台能力、区域由后端决定；前端只提交 `platform_id + region`。

## 5. 回滚

项目根不是 git 仓库，按文件回滚。本次改动：
- 新增：`src/utils/authSession.ts`、`tests/authSession.spec.ts`、`REPORT-M12C.md`、`verification/m12c/`。
- 修改：`src/api/types.ts`、`src/api/endpoints.ts`、`src/components/accounts/{AccountCreateDrawer,AccountCard,AccountTable,AccountMoreMenu}.vue`、`src/composables/useAccountActions.ts`、`src/utils/accountVm.ts`、`src/views/{AccountsView,OverviewView,LoginView}.vue`、`src/views/providers/ProviderDetailView.vue`、`src/components/{AuthTokenDialog,NewAccountDialog}.vue`、`tests/accountVm.spec.ts`、`package.json`、`package-lock.json`。
- 回滚时删除新增文件，并从 M12-B 备份恢复上述修改文件。
