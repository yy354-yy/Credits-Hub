# M21b 前端：TRAE / Qoder / MiniMax 登录与账号界面

日期：2026-12-17
边界：只改 `frontend/**`；未新增依赖（组件测试复用已安装的 `@vitejs/plugin-vue` + Vue 自带 `server-renderer`）。
契约：`dispatch/M21-provider-contract.md`（M21 增量附录）。

## 1. 结论

- 登录入口完全按 `GET /platforms.login_methods` 渲染：`QR / DEVICE_CODE / PAT / IMPORT`，不再按平台名硬编码。
- 四种方式状态机：PENDING（倒计时）/ AUTHORIZED / EXPIRED / FAILED / CANCELED；关闭未完成抽屉先确认，取消调用 `DELETE /auth/sessions/{id}`，不建账号。
- PAT 失败保留输入并直接显示后端 `safe_reason`；IMPORT 文本/文件原样提交，前端不解析 JSON。
- 未接入平台（`capabilities=[]` 或 `live_enabled=false`）统一显示「尚未接入」，添加账号/刷新余额按钮禁用。
- `BALANCE_READ` / 签到能力按平台能力隐藏余额列、余额入口与签到按钮；供应商详情同步隐藏「额度明细」页签与「刷新余额」按钮。
- 所有写请求有 loading 态并禁用按钮，防连点重复建任务/会话。
- 构建通过；M21b 新增 22 条测试（95 → 117），加上 M21c 首页审计新增 18 条，全量 135 条。
- 禁用模拟开关检查：`grep -r "VITE_ENABLE_SIM\|src/mock\|SIMULATION" src` 为空。

## 2. 改动文件

### API / 类型
- `src/api/types.ts`
  - 新增 `LoginMethod`、`Platform.login_methods?`。
  - `AuthSessionStart` 扩展为完整会话形状：`state` 不再固定 `PENDING`，新增 `account / user_code / verify_url / safe_reason`；`AuthSession` 增加 `user_code / verify_url`。
- `src/api/endpoints.ts`
  - `createAuthSession(platformId, region, method?, payload?, accountId?)`，请求体按 M21 §2：`{platform_id, region, method, payload}`；给已有账号重登录时附加 `account_id`，后端更新该账号凭据而不新建。

### 纯逻辑（可测试）
- `src/utils/loginMethods.ts`（新增）
  - `supportedLoginMethods`：读 `login_methods`、去重、过滤未知值；未接入/仅人工/空能力 → `[]`；字段缺失（后端早于 M21）→ 兼容 `['QR']`。
  - `buildLoginPayload`：PAT 去首尾空白；IMPORT 整段原文提交、绝不 `JSON.parse`；空值前端拦截。
  - 主按钮/重试文案、`needsCredentialInput`。
- `src/utils/authSession.ts`
  - `remainingSeconds / formatCountdown / countdownLabel`（只认后端 `expires_at`，不伪造）。
  - `sessionSafeReason(state, safe_reason)`：优先人话 safe_reason，缺省中文兜底。
- `src/utils/statusMap.ts`
  - `isLivePlatform` 增加 capabilities 判断：`capabilities=[]` 或只有 `MANUAL_ONLY` 即尚未接入（即使后端误置 `live_enabled=true` 也不会点出 422）。
- `src/utils/accountVm.ts`
  - `AccountVM.showBalance / showCheckin` 由平台能力计算。

### 组件
- `src/components/accounts/AccountCreateDrawer.vue`（重写登录流程，样式沿用珍珠黑抽屉）
  - 平台/登录方式/昵称；按方式渲染 DEVICE_CODE 验证码、PAT 密码框、IMPORT 文本域+文件选择。
  - 会话 start/poll/expire/cancel/restart；PENDING 倒计时；关闭确认；AUTHORIZED 后刷新账号并自动关闭。
  - 请求期间禁用主按钮与关闭；PAT/IMPORT 校验中不允许关闭（避免“关闭了但后端已建号”的歧义）。
  - 「给已有账号重新登录」在非 QR 方式发起会话时带 `account_id`；QR 仍走既有 `POST /accounts/{id}/login`，WorkBuddy 流程不变。
- `src/components/accounts/DeviceCodeBox.vue`（新增）：大号等宽验证码、复制、官方授权页（仅 https）、过期「重新获取」。
- `src/components/accounts/PatInput.vue`（新增）：密码框、显隐、自动填充关闭、失败保留输入提示。
- `src/components/accounts/ImportInput.vue`（新增）：文本域 + 2 MB 上限文件选择，前端只读文本、不解析不提交其它字段。
- `src/components/accounts/AccountCard.vue / AccountTable.vue / AccountMoreMenu.vue`
  - 按 `showBalance / showCheckin` 隐藏余额区块、余额列、签到列、查询余额/签到按钮、查看额度明细菜单；表格 colspan 随列数动态计算。
- `src/components/icons/paths.ts`：新增 `eye-off`、`upload` 图标。
- `src/views/providers/ProviderDetailView.vue`
  - 头部显示「登录方式」（来自 `login_methods`）；未接入原因统一「尚未接入」；无 `BALANCE_READ` 隐藏「额度明细」页签和「刷新余额」按钮；说明区展示登录方式与已确认登录方式。
- `vitest.config.ts`：加入已安装的 `@vitejs/plugin-vue`，用于新增组件的 SSR 渲染测试（SSR 不需要 jsdom 等新依赖）。

### 测试（新增 22 条，原 95 → 117）
- `tests/loginMethods.spec.ts`（10）：按 login_methods 渲染、空数组不猜 QR、缺失字段兼容 QR、未接入无入口、payload 形状、文案。
- `tests/loginPanels.spec.ts`（6）：三个新组件 SSR DOM 断言（验证码/复制/https 链接/重新获取、PAT 密码框与保留提示、IMPORT 原样文本与文件选择）。
- `tests/authSession.spec.ts`（+2）：倒计时与 safe_reason 兜底。
- `tests/statusMap.spec.ts`（+1）：`capabilities=[]` → 尚未接入。
- `tests/accountVm.spec.ts`（+1）：按平台能力显示/隐藏余额与签到。
- `tests/endpoints.spec.ts`（+2）：`POST /auth/sessions` 的 method/payload 请求体；已有账号重登录带 `account_id`、新建不带。

## 3. 验证

### 构建 / 测试
- `npm run build`：通过（vue-tsc + vite build，最终 04:08 复跑，含 M21c 已完成的首页改动）。
- `npx vitest run`：14 个测试文件、135 条全绿（04:13 复跑；其中 18 条为 M21c 首页审计新增，M21b 自身新增 22 条：10+6+2+1+1+2）。
- 与 M21c 的写边界无重叠：本包只改 `api/**`、`utils/**`、`components/accounts/**`、`components/providers/**`、`views/providers/**`、`evidence/**`、`tests/**` 与 `vitest.config.ts`，未改 `OverviewView.vue` / `components/overview/**` / `styles/**`。并发期间 M21c 的临时诊断文件 `_realdata.check.spec.ts` 曾使全量报 1 条失败，该文件已由其移除；最终全绿。

### 真实后端联调（当前后端尚未实现 M21a）
只读登录本地 8080 后 `GET /platforms` 快照：8 个平台，`workbuddy_cn` live 且能力完整，`trae_cn / qoder_cn / minimax_cn` 仍 `live_enabled=false, capabilities=[], login_methods=null`。
因此本次真实验证覆盖：
- 三个新平台详情均显示「尚未接入」，添加按钮 `disabled=true`、`title=该平台尚未接入真实接口`，页签中无「额度明细」。DOM 与截图见 `verification/m21b/`。
- WorkBuddy 既有 QR 扫码入口未回退：后端 `login_methods=null` 时按兼容分支渲染「扫码登录」，抽屉主按钮「创建并登录」可点。DOM 快照见 `verification/m21b/evidence.json`。
- DEVICE_CODE/PAT/IMPORT 的真实后端流程**尚未联调**：M21a 未交付 `login_methods` 与新会话字段。当前用组件 SSR DOM 证据 + 纯函数/请求体测试覆盖；后端就绪后按契约直接生效，前端无需改形状。

### 响应式（真实浏览器 CDP，Edge headless）
`verification/m21b/evidence.json` 记录：375/768 下 `documentElement.scrollWidth == innerWidth`，无横向滚动。
- 768 WorkBuddy 抽屉：nav 右边界 232，抽屉左边界 248（不遮导航）。
- 375：抽屉全宽，侧栏本来就移出画布（`nav.right=0`），无溢出。
截图：`verification/m21b/*.png`。

## 4. DOM 证据

- `evidence/M21B/device-code-panel.html`：TRAE 验证码大号等宽 + 复制 + https 打开授权页 + 剩余时间。
- `evidence/M21B/pat-panel.html`：Qoder 密码框、`autocomplete=off`、失败保留提示。
- `evidence/M21B/import-panel.html`：MiniMax 文本域原样内容 + 文件选择 + 不解析提示。
- 生成脚本：`evidence/M21B/dom-render.mjs`（只渲染组件，不注入假 API）。

## 5. 总控裁定（2026-12-17，已写入 M21 契约）

1. **已有账号重登录**：`POST /auth/sessions` 可带 `account_id`，后端把新凭据写到该账号、不新建；同平台同 uid 也必须去重。前端已在 PAT/IMPORT/DEVICE_CODE 重登录时带上，QR 仍走既有 `POST /accounts/{id}/login`。
2. **PAT/IMPORT 校验中不可取消**：后端同步校验，取消无意义；契约已写明校验中不接受取消。前端保持禁止关闭；仅异步方式（QR/DEVICE_CODE）允许取消会话。
3. **链接只允许 https**：平台返回 `http://` 由后端按非法处理（不返回该字段，`safe_reason` 说明），前端永不渲染 http 链接。
4. **`expires_at`**：PENDING 必须返回，AUTHORIZED/FAILED/EXPIRED 不要求；前端缺失时只显示状态、不倒计时。
5. **WorkBuddy `login_methods`**：M21a 落地后由后端显式返回 `["QR"]`；当前缺失时的 `['QR']` 兼容分支保留，等总控通知删除。
6. **Qoder capabilities**：只有 usage 能取到数值才声明 `BALANCE_READ`，否则余额列隐藏、不显示 0 或估算值；最终以 `GET /platforms` 为准。

## 6. 待办：M21a 上线后的真实联调

截至 2026-12-17 04:12，本地 8080 `GET /platforms` 仍是 `login_methods=null`，`trae_cn / qoder_cn / minimax_cn` 仍 `live_enabled=false, capabilities=[]`，M21a 尚未上线。上线后需补：
- 三个平台各走一遍真实登录：TRAE/Qoder/MiniMax 用 IMPORT（粘贴与文件两种入口）；无效令牌验 `FAILED`、`safe_reason` 人话且输入不清空；WorkBuddy 扫码回归。
- 有效凭据验 `AUTHORIZED`、账号创建/绑定，以及带 `account_id` 的重登录不重复建号；若后端最终声明 `DEVICE_CODE/PAT` 再补测。
- 结果与截图追加到本报告。在此之前，真实登录链路仍属「未验证」，不声称通过。
