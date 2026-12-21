# M12-B 前端重构 v2.0 阶段二报告

日期：2026-12-17
范围：仅 `frontend/**`；未改 `backend/`、`tests/`、`qa/`、`docs/`、根文档与 `dispatch/`。
依据：`C:/Users/Administrator/Desktop/11.md` §6.2、§7、§9.1，`frontend/REPORT-M12A.md`。

## 1. 交付内容

### 账号卡片 / 表格（详情页与全局页共用）
- 新增 `src/components/accounts/AccountCard.vue`：昵称、脱敏标识、认证状态、更多菜单；余额与单位分行、今日签到、今日奖励；最近同步、最早到期、自动签到；查询余额、签到、登录/重新授权、更多。
- 新增 `src/components/accounts/AccountTable.vue`：账号、认证、余额/单位、今日签到、自动签到、最近同步、操作列；支持选择、加载态、反馈行、粘性表头。
- 统一账号视图模型 `src/utils/accountVm.ts`：认证映射 `UNBOUND / AUTH_PENDING / USER_ACTION_REQUIRED / VERIFYING / ACTIVE / REAUTH_REQUIRED / FORBIDDEN / CANCELLED / TIMEOUT / FAILED`；未授权显示历史快照并标「历史数据」，无快照显示「—」，只有后端真实 0 才显示 0；停用显示「已停用」。
- 新增 `src/components/accounts/AccountMoreMenu.vue`：修改昵称、任务配置、额度明细、日志、停用/启用、解除授权、删除；危险操作均二次确认。
- 解除授权文案明确为「解除本站绑定并清理本站保存的凭据；不会注销第三方官方登录」；删除文案为「停止调度、清理本站授权、账号不再出现，历史按后端保留」。
- 新增 `src/components/accounts/RenameAccountDialog.vue`（1–40 字符，首尾空格去掉）。

### 新增账号与授权抽屉
- 新增 `src/components/accounts/AccountCreateDrawer.vue`：
  - 桌面 520px，`max-width: calc(100vw - 32px)`；移动端全屏；固定头尾、焦点管理、Esc 仅在空闲时关闭。
  - 授权进行中关闭时提供「保留待完成 / 取消授权」；「保留待完成」不重复创建。
  - 全局页可选供应商；详情页供应商预填且只读。
  - 昵称前端 1–40 校验，后端错误原样展示；先 `POST /accounts`，再用返回的 `account_id` 发起授权；授权失败保留账号可重试。
  - 只展示后端真实支持的 WorkBuddy CN 官方 CLI 登录态读取（`POST /accounts/{id}/authorization/cli`，202 后轮询 `authorization/status` 与校验任务）；其他平台说明「待接入」；本阶段不提供 PAT 输入。
  - 409 文案映射 `CLI_AUTH_MISSING / CLI_AUTH_INVALID / CLI_AUTH_REJECTED`；只有后端确认才显示已授权；授权成功不自动查询余额、不自动签到、不自动启用。
- 新增 `src/composables/useAccountActions.ts`：详情页与账号页共享 busy/feedback；202 只提示已排队，最终以任务终态为准。

### 全局账号页 `/accounts`
- 重写 `src/views/AccountsView.vue`：默认密集表格；列：供应商/区域、昵称/脱敏标识、授权状态、余额/单位、今日签到、自动签到、最近同步、操作。
- 筛选：供应商/授权状态走服务端参数，任务/昵称/启停为当前页客户端筛选并明示作用范围；`platform/auth/task/q/enabled/limit` 同步到路由查询，cursor 不写入 URL。
- 真实 cursor 分页（上一页/下一页、20/50）；后端无总数，不伪造总条数。
- 供应商列跳 `/providers/:id`；账号点击跳详情并通过 `?account=<id>` 翻页定位、高亮、滚动。
- 批量只对当前页勾选账号，展示可执行数与跳过原因，明确「不提供全部结果批量」。
- 卡片/表格偏好写入 `localStorage`（`hub.accounts-view`），默认表格；≤900px 强制卡片堆叠。
- 供应商详情 `src/views/providers/ProviderDetailView.vue` 同步复用卡片/表格、筛选、定位、新增抽屉与危险操作确认。

### 其他
- `src/utils/accountFilters.ts`：路由筛选、认证筛选映射、客户端匹配、批量计划。
- `src/stores/accounts.ts`：状态合并、schedule 读取与单条更新。
- `src/stores/ui.ts`：账号视图偏好；默认表格。
- `src/components/icons/paths.ts`：补充本地 SVG 图标。
- `src/components/ScheduleEditor.vue`：保存后回传 schedule，页面即时更新。
- 新增 `public/favicon.svg`：修复本地 favicon 404 控制台错误。

## 2. 后端约束与未联通项（没有伪造能力）

1. `GET /accounts` 无 total，只能做真实 cursor 分页与「本页全选」；跨页「全部结果批量」不做。
2. 无 `GET /accounts/{id}`，详情页只用列表数据与操作返回，不假设单账号接口。
3. 无 `allowed_auth_modes`，只展示 WorkBuddy CN 的 CLI 通道；其他平台「待接入」。
4. 本阶段无通用浏览器授权会话入口；不提供 PAT 输入、不嵌 iframe、不展示未验证登录 URL。
5. `/jobs` 无 `account_id` 参数，执行记录只能按已加载数据过滤。
6. `/balances` 无 platform 参数，额度明细按账号/已加载数据处理。
7. 后端删除为归档软删除：停止调度、禁用、删除 credentials，账号不再出现在列表；历史按后端保留。
8. `status` 过滤对归档账号无效（归档不再返回）；停用账号通过 `enabled=false` 显示「已停用」。

## 3. 验证

### 构建与单测
- `npm run build`：通过（`vue-tsc --noEmit` + `vite build`，140 modules）。
- `npm run test -- --run`：10 个测试文件、92 个用例全部通过（新增 `accountVm.spec.ts` 10 个、`accountFilters.spec.ts` 11 个）。

### 真实后端 + 无头 Chrome（CDP）
- 主流程 `verification/m12b/cdp-m12b.json`：**44/44 通过**，0 个预期外控制台错误。
- 专项 `verification/m12b/cdp-m12b-unbound.json`：**7/7 通过**。
- 覆盖：默认表格、列结构、筛选写入/刷新恢复、昵称搜索、客户端空态说明、本页全选与范围提示、视图偏好、分页 50、供应商跳转、账号定位高亮、详情卡片切换、抽屉 520 / Esc / 焦点、昵称校验、供应商选择、真实授权 202 校验、授权中关闭提示、保留待完成、解除授权与删除确认、390 卡片堆叠与无横向溢出、移动端全屏抽屉、未授权「登录授权」与余额「—」、详情页供应商只读、41 字符拦截、临时账号清理。
- 本机 WorkBuddy CLI 登录态存在，真实后端本次返回 **202 + 等待后端校验**，没有复现 `CLI_AUTH_MISSING`；409 中文映射与 API 行为由现有 `tests/status.spec.ts`（4 条）与 `tests/mock.spec.ts`（CLI 授权缺失/不支持）覆盖，未通过删除本机 CLI 登录态来强行制造 409。
- 未触发真实签到、余额写入或第三方登录注销；临时账号的校验任务在删除时被取消（attempts=0）。

### 截图（`frontend/verification/m12b/`）
- `accounts-table-1440.png`
- `accounts-1024.png`
- `accounts-mobile-390.png`
- `account-unbound-1440.png`
- `detail-account-locate-1440.png`
- `detail-accounts-card-1440.png`
- `drawer-create-1440.png`
- `drawer-auth-verifying-1440.png`
- `drawer-close-prompt-1440.png`
- `drawer-detail-prefill-1440.png`
- `drawer-mobile-390.png`
- `confirm-revoke-1440.png`
- `confirm-delete-1440.png`
- `cdp-m12b.json` / `cdp-m12b.txt` / `cdp-m12b-unbound.json`

## 4. 回滚

项目根不是 git 仓库，按文件回滚。本次改动的文件：
- 新增：`src/utils/accountVm.ts`、`src/utils/accountFilters.ts`、`src/composables/useAccountActions.ts`、`src/components/accounts/{AccountCard,AccountTable,AccountMoreMenu,RenameAccountDialog,AccountCreateDrawer}.vue`、`src/components/accounts/`、`tests/{accountVm,accountFilters}.spec.ts`、`public/favicon.svg`、`REPORT-M12B.md`、`verification/m12b/`。
- 修改：`src/stores/accounts.ts`、`src/stores/ui.ts`、`src/views/AccountsView.vue`、`src/views/providers/ProviderDetailView.vue`、`src/components/icons/paths.ts`、`src/components/ScheduleEditor.vue`。

回滚时删除上述新增文件，并从 M12-A 备份恢复 6 个修改文件；`public/favicon.svg` 可直接删除（仅消除 favicon 404）。
